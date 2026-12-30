"""描述统计：均值、离散度、分位数与直方图。"""

import numpy as np
import xarray as xr
from scipy.stats import kurtosis, skew

from app.processing.analysis.series import Series, SeriesError
from app.processing.serialization import text_attribute
from app.schemas.analysis import SummaryRequest


def _interpolate(lower: float, upper: float, fraction: float) -> float:
    if lower < 0 < upper:
        # 跨零时先加权，避免两端之差溢出。
        return lower * (1 - fraction) + upper * fraction
    if fraction < 0.5:
        return lower + (upper - lower) * fraction
    return upper - (upper - lower) * (1 - fraction)


def _quantiles(valid: np.ndarray, probabilities: list[float]) -> list[float]:
    if not probabilities:
        return []
    positions = np.asarray(probabilities) * (valid.size - 1)
    lower = np.floor(positions).astype(np.intp)
    upper = np.ceil(positions).astype(np.intp)
    valid.partition(np.union1d(lower, upper))
    return [
        _interpolate(valid[lo].item(), valid[hi].item(), float(pos - lo))
        for pos, lo, hi in zip(positions, lower, upper)
    ]


def _histogram(valid: np.ndarray, lower: float, upper: float, bins: int) -> tuple[np.ndarray, np.ndarray]:
    if lower == upper:
        padding = max(0.5, abs(lower) * 0.01)
        limit = float(np.finfo(np.float64).max)
        lower, upper = max(-limit, lower - padding), min(limit, upper + padding)
    # 极窄区间中浮点边界可能重合，合并零宽分箱。
    edges = np.unique([_interpolate(lower, upper, index / bins) for index in range(bins + 1)])
    return np.histogram(valid, bins=edges)


def _moments(valid: np.ndarray, minimum: float, maximum: float) -> dict[str, float]:
    count = valid.size
    if count == 1:
        return dict(mean=float(minimum), std=np.nan, variance=np.nan, skewness=np.nan, kurtosis=np.nan)
    if minimum == maximum:
        return dict(mean=float(minimum), std=0.0, variance=0.0, skewness=np.nan, kurtosis=np.nan)

    bounds = np.asarray([minimum, maximum], dtype=np.float64)
    exponent = int(np.frexp(np.abs(bounds).max())[1])
    normalized = np.ldexp(valid, -exponent, dtype=np.float64)
    lo, hi = np.ldexp(bounds, -exponent)
    mean = float(np.ldexp(np.clip(normalized.mean(), lo, hi), exponent))

    # 先平移再求中心矩，保留相邻浮点值的微小差异。
    if valid.dtype.kind in "iu" and maximum - minimum <= np.iinfo(valid.dtype).max:
        # 窄范围的大整数先在原精度上做差，再转浮点。
        np.ldexp(valid - minimum, -exponent, dtype=np.float64, out=normalized)
    else:
        normalized -= normalized[0]
    normalized -= normalized.mean()
    variance = float(np.mean(normalized**2) * (count / (count - 1)))
    with np.errstate(over="ignore"):
        std = float(np.ldexp(np.sqrt(variance), exponent))
        variance = float(np.ldexp(variance, 2 * exponent))
    return dict(
        mean=mean,
        std=std,
        variance=variance,
        skewness=float(skew(normalized, bias=False)) if count > 2 else np.nan,
        kurtosis=float(kurtosis(normalized, bias=False)) if count > 3 else np.nan,
    )


def descriptive_summary(series: Series, request: SummaryRequest) -> xr.Dataset:
    """在原始（未经去均值/插值）序列上计算描述统计，缺测按缺失计数。"""
    values = series.values.reshape(-1)
    valid = values[np.isfinite(values)]
    count = valid.size
    if count == 0:
        raise SeriesError("NO_USABLE_SERIES", "所选数据没有有效的数值样本。")
    minimum, maximum = valid.min().item(), valid.max().item()
    moments = _moments(valid, minimum, maximum)
    counts, edges = _histogram(valid, float(minimum), float(maximum), request.bins)
    quantile_values = _quantiles(valid, request.quantiles)
    return xr.Dataset(
        {
            **{name: ((), value) for name, value in moments.items()},
            "minimum": ((), float(minimum)),
            "maximum": ((), float(maximum)),
            "range": ((), float(maximum - minimum)),
            "quantile_values": (("quantile",), np.asarray(quantile_values, dtype=np.float64)),
            "histogram_counts": (("bin",), counts),
            "histogram_edges": (("edge",), edges),
        },
        coords={"quantile": np.asarray(request.quantiles, dtype=np.float64)},
        attrs={
            "unit": text_attribute(series.data, "units"),
            "total_count": int(values.size),
            "valid_count": int(count),
        },
    )
