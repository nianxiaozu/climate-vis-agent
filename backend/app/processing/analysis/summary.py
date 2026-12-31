"""描述统计：均值、离散度、分位数与直方图。"""

import numpy as np
import xarray as xr
from scipy.stats import kurtosis, skew

from app.processing.analysis.series import Series, SeriesError
from app.processing.serialization import text_attribute
from app.schemas.analysis import SummaryRequest


def _interpolate(lower: float, upper: float, fraction: float) -> float:
    """
    在两个端点间按给定比例做数值稳定的线性插值。

    跨零时先分别加权再相加，避免 upper - lower 溢出；其余情况按 fraction 靠近哪一端，
    选择从 lower 或 upper 起算的等价公式以减小端点差带来的精度损失。用于分位数取值与
    直方图分箱边界。

    Args:
        lower (float): 区间下端点。
        upper (float): 区间上端点。
        fraction (float): 插值比例，0 对应 lower、1 对应 upper。

    Returns:
        float: 线性插值结果。
    """
    if lower < 0 < upper:
        # 跨零时先加权，避免两端之差溢出。
        return lower * (1 - fraction) + upper * fraction
    if fraction < 0.5:
        return lower + (upper - lower) * fraction
    return upper - (upper - lower) * (1 - fraction)


def _quantiles(valid: np.ndarray, probabilities: list[float]) -> list[float]:
    """
    按线性插值位置计算一组分位数。

    概率列表为空时直接返回空列表；以 probabilities * (valid.size - 1) 得到位置，取 floor
    与 ceil 下标，用 valid.partition 只把所需次序统计量排到正确位置（会就地改变 valid
    的元素顺序），再对每个位置调用 _interpolate 在相邻值之间插值。

    Args:
        valid (np.ndarray): 已剔除缺测的一维有效样本数组，会被原地分区重排。
        probabilities (list[float]): 取值在 [0, 1] 的分位数概率列表。

    Returns:
        list[float]: 与概率顺序对应的分位数值列表。
    """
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
    """
    构造稳定的分箱边界并统计直方图。

    最小最大值相等时按 0.5 或数值的 1% 扩展区间，并夹在浮点最大值范围内，避免零宽
    区间；边界由 _interpolate 生成后经 np.unique 合并极窄区间里重合的浮点边界，再调用
    np.histogram 统计各箱计数，因此实际箱数可能少于 bins。

    Args:
        valid (np.ndarray): 已剔除缺测的有效样本数组。
        lower (float): 有效样本最小值。
        upper (float): 有效样本最大值。
        bins (int): 期望的分箱数。

    Returns:
        tuple[np.ndarray, np.ndarray]: 依次为各箱计数数组与分箱边界数组。
    """
    if lower == upper:
        padding = max(0.5, abs(lower) * 0.01)
        limit = float(np.finfo(np.float64).max)
        lower, upper = max(-limit, lower - padding), min(limit, upper + padding)
    # 极窄区间中浮点边界可能重合，合并零宽分箱。
    edges = np.unique([_interpolate(lower, upper, index / bins) for index in range(bins + 1)])
    return np.histogram(valid, bins=edges)


def _moments(valid: np.ndarray, minimum: float, maximum: float) -> dict[str, float]:
    """
    以数值稳定方式计算样本的均值、离散度与高阶矩。

    单样本或常数样本直接返回均值及 nan / 0 的离散度与高阶矩；否则按二进制指数缩放
    valid 与边界后求均值并夹回 [lo, hi]，再用 np.ldexp 还原。中心矩先平移再求方差
    （整数且范围窄时先在原精度做差），乘 count / (count - 1) 得无偏估计，std 与
    variance 按指数还原；样本数大于 2、大于 3 时分别计算偏度与峰度（bias=False），
    否则为 nan。归一化只作用于内部副本，不修改传入的 valid。

    Args:
        valid (np.ndarray): 已剔除缺测的有效样本数组。
        minimum (float): 有效样本最小值。
        maximum (float): 有效样本最大值。

    Returns:
        dict[str, float]: 含 mean、std、variance、skewness、kurtosis 的统计量字典。
    """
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
    """
    在原始（未经去均值/插值）序列上计算描述统计，缺测按缺失计数。

    展平全部数值后只保留有限值，无有效样本时抛 SeriesError；据最小值与最大值依次调用
    _moments、_histogram、_quantiles（后者会重排数组，故直方图须先算），输出各标量
    统计量、极差、分位数值、直方图计数与边界，并给出 quantile 坐标。属性含单位
    （text_attribute 读取 units）、总样本数与有效样本数，缺测仅体现为两者之差。

    Args:
        series (Series): 由 raw_series 得到的、保留原始数值与缺测的序列。
        request (SummaryRequest): 描述统计请求，含分位数概率列表与直方图分箱数。

    Returns:
        xr.Dataset: 描述统计量、分位数、直方图及其坐标，以及单位与样本计数属性。
    """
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
