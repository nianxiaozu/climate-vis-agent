"""EasyClimate 空间统计与缺测处理。内部使用统一的 time / lat / lon 坐标。"""

import numpy as np
import xarray as xr
from easyclimate.core.eof import calc_EOF_analysis, get_EOF_model
from easyclimate.core.mk_test import original_test
from easyclimate.core.stat import (
    calc_corr_spatial,
    calc_kurtosis_spatial,
    calc_leadlag_corr_spatial,
    calc_linregress_spatial,
    calc_pattern_corr,
    calc_skewness_spatial,
    calc_theilslopes_spatial,
)
from numba import njit
from scipy import stats

from app.services.analysis.errors import AnalysisError


def eof(data: xr.DataArray, modes: int, weighted: bool) -> xr.Dataset:
    complete = data.notnull().all("time")
    # xeofs 接受固定空间掩膜，不接受随时间变化的缺测。
    active = complete & (data.max("time") > data.min("time"))
    if weighted:
        active = active & (np.abs(data.lat) < 90)
    count = int(active.sum().item())
    if not count:
        raise AnalysisError("NO_USABLE_FIELD", "EOF 需要至少一个完整且随时间变化的格点。")
    model = get_EOF_model(
        data.where(active), "lat", "lon",
        n_modes=min(modes, count, data.sizes["time"] - 1),
        center=True, use_coslat=weighted, random_state=0,
    )
    result = calc_EOF_analysis(model, PC_normalized=False)
    singular = result["singular_values"]
    tolerance = float(singular.max()) * np.finfo(float).eps * max(count, data.sizes["time"])
    keep = np.flatnonzero(singular.values > tolerance)
    if not keep.size:
        raise AnalysisError("NO_USABLE_FIELD", "EOF 无法提取有效的空间模态。")
    return result.drop_vars("singular_values").isel(mode=keep)


def _pointwise(
    data: xr.DataArray, reference: xr.DataArray, *, robust: bool, alpha: float,
) -> xr.Dataset:
    """完整格点批量调用 EasyClimate，部分缺测格点按共同有效样本回归。"""
    names = ("slope", "intercept", "low_slope", "high_slope") if robust else (
        "slope", "intercept", "rvalue", "pvalue",
    )
    points = data.stack(cell=("lat", "lon")).transpose("cell", "time")
    y = points.values
    x = reference.values
    result = np.full((len(names), y.shape[0]), np.nan)
    finite = np.isfinite(y)
    complete = finite.all(axis=1)
    x_varies = np.min(x) < np.max(x)
    if x_varies and complete.any():
        field = points.isel(cell=np.flatnonzero(complete))
        if robust:
            computed = calc_theilslopes_spatial(field, dim="time", x=reference, alpha=1 - alpha)
        else:
            computed = calc_linregress_spatial(field, dim="time", x=reference)
        result[:, complete] = np.stack([computed[name].values for name in names])
    if x_varies:
        for index in np.flatnonzero(~complete & (finite.sum(axis=1) >= 3)):
            valid = finite[index]
            xx, yy = x[valid], y[index, valid]
            if np.min(xx) == np.max(xx):
                continue
            if robust:
                result[:, index] = stats.theilslopes(yy, xx, alpha=1 - alpha)
            else:
                fit = stats.linregress(xx, yy)
                result[:, index] = [getattr(fit, name) for name in names]
    return xr.Dataset({
        name: points.isel(time=0, drop=True).copy(data=values).unstack("cell")
        for name, values in zip(names, result)
    })


def regression(
    data: xr.DataArray, reference: xr.DataArray, *, robust: bool, alpha: float,
) -> xr.Dataset:
    valid = np.flatnonzero(np.isfinite(reference.values))
    if valid.size < 3 or np.ptp(reference.values[valid]) == 0:
        raise AnalysisError("INVALID_REFERENCE_SERIES", "参考序列至少需要三个有效样本，且必须有变化。")
    return _pointwise(data.isel(time=valid), reference.isel(time=valid), robust=robust, alpha=alpha)


@njit
def _sequential_mk(values: np.ndarray) -> tuple[np.ndarray, int, float]:
    """用树状数组累计秩，每个前缀均保留并列值方差修正。"""
    order = np.argsort(values)
    ranks = np.zeros(values.size, dtype=np.int32)
    rank = 1
    for index in range(values.size):
        if index and values[order[index]] != values[order[index - 1]]:
            rank += 1
        ranks[order[index]] = rank
    tree = np.zeros(rank + 1, dtype=np.int32)
    repeats = np.zeros_like(tree)
    score = 0
    ties = 0
    result = np.zeros(values.size)
    variance = 0.0
    for index, rank in enumerate(ranks):
        equal = repeats[rank]
        inclusive = 0
        node = rank
        while node:
            inclusive += tree[node]
            node -= node & -node
        score += 2 * inclusive - equal - index
        ties += 6 * equal * (equal + 2)
        repeats[rank] += 1
        node = rank
        while node < tree.size:
            tree[node] += 1
            node += node & -node
        n = index + 1
        variance = (n * (n - 1) * (2 * n + 5) - ties) / 18
        if variance > 0:
            result[index] = score / np.sqrt(variance)
    return result, score, variance


@njit
def _mk_statistics(values: np.ndarray, critical: float) -> tuple[float, float]:
    valid = np.flatnonzero(np.isfinite(values))
    if valid.size < 3:
        return np.nan, np.nan
    sample = values[valid]
    forward, score, variance = _sequential_mk(sample)
    z = np.sign(score) * (abs(score) - 1) / np.sqrt(variance) if score and variance else 0.0
    if valid.size < 6 or variance == 0:
        return z, np.nan
    backward_stats, _, _ = _sequential_mk(sample[::-1])
    backward = -backward_stats[::-1]
    difference = forward - backward
    crossings = np.flatnonzero(
        (difference[:-1] * difference[1:] <= 0) & (difference[:-1] != difference[1:])
    )
    crossings = crossings[(crossings >= 2) & (crossings < sample.size - 3)]
    if not crossings.size:
        return z, np.nan
    fraction = difference[crossings] / (difference[crossings] - difference[crossings + 1])
    height = forward[crossings] + fraction * (forward[crossings + 1] - forward[crossings])
    inside = np.abs(height) <= critical
    if not inside.any():
        return z, np.nan
    # 多个交点时，选置信带内离零最远的交点，映射回原时间轴。
    best = int(np.argmax(np.where(inside, np.abs(height), -1)))
    return z, float(valid[crossings[best] + int(fraction[best] > 0.5)] + 1)


def trend(data: xr.DataArray, elapsed: xr.DataArray, alpha: float) -> xr.Dataset:
    fit = _pointwise(data, elapsed, robust=False, alpha=alpha)
    z, fit["change"] = xr.apply_ufunc(
        _mk_statistics, data,
        input_core_dims=[["time"]], output_core_dims=[[], []],
        output_dtypes=[float, float], vectorize=True, kwargs={"critical": stats.norm.isf(alpha / 2)},
    )
    # 原始 MK 包装器还会估计 Sen 斜率，较大网格直接用同一检验的连续性修正 Z。
    if data.size * (data.sizes["time"] - 1) // 2 <= 2_000_000:
        points = data.stack(cell=("lat", "lon"))
        valid = np.flatnonzero((points.count("time") >= 3).values)
        p = np.full(points.sizes["cell"], np.nan)
        if valid.size:
            p[valid] = original_test(points.isel(cell=valid), dim="time", alpha=alpha)["p"].values
        fit["mk_p"] = points.isel(time=0, drop=True).copy(data=p).unstack("cell")
    else:
        fit["mk_p"] = 2 * xr.apply_ufunc(stats.norm.sf, abs(z))
    return fit[["slope", "mk_p", "change"]]


def correlation(data: xr.DataArray, reference: xr.DataArray, lags: list[int] | None) -> xr.Dataset:
    valid = reference.values[np.isfinite(reference.values)]
    if valid.size < 3 or np.ptp(valid) == 0:
        raise AnalysisError("INVALID_REFERENCE_SERIES", "参考序列至少需要三个有效样本，且必须有变化。")
    if lags is None:
        result = calc_corr_spatial(data, x=reference, method="scipy")
        return result[["corr", "pvalue"]].where((data.notnull() & reference.notnull()).sum("time") >= 3)
    result = calc_leadlag_corr_spatial(data, x=reference, leadlag_array=lags, method="scipy")
    counts = xr.concat(
        [(data.notnull() & reference.shift(time=lag).notnull()).sum("time") for lag in lags],
        dim=xr.IndexVariable("leadlag", lags),
    )
    return result[["corr", "pvalue"]].where(counts >= 3)


def moments(data: xr.DataArray, skewness: bool) -> xr.Dataset:
    key = "skewness" if skewness else "kurtosis"
    if skewness:
        result = calc_skewness_spatial(data, dim="time")[[key, "pvalue"]]
    else:
        result = calc_kurtosis_spatial(data, dim="time").to_dataset(name=key)
    counts = data.count("time")
    if bool((counts < data.sizes["time"]).any()):
        options = {"nan_policy": "omit"}
        if not skewness:
            options["fisher"] = False
        other = xr.apply_ufunc(
            stats.skew if skewness else stats.kurtosis, data, input_core_dims=[["time"]],
            kwargs=options, vectorize=True,
        )
        result[key] = result[key].where(counts == data.sizes["time"], other)
    return result.where(counts >= (3 if skewness else 4))


def pattern(data: xr.DataArray, reference: xr.DataArray) -> xr.Dataset:
    first, second = xr.align(data, reference, join="inner")
    valid = first.notnull() & second.notnull()
    count = int(valid.sum().item())
    if count < 2:
        raise AnalysisError("INSUFFICIENT_SPATIAL_OVERLAP", "两个场需要至少两个坐标重合的有效格点。")
    first, second = first.where(valid, 0), second.where(valid, 0)
    first_scale = float(np.abs(first).max())
    second_scale = float(np.abs(second).max())
    if first_scale == 0 or second_scale == 0:
        raise AnalysisError("NO_USABLE_FIELD", "空间型态的有效格点不能全部为零。")
    score = calc_pattern_corr(first / first_scale, second / second_scale)
    return xr.Dataset(
        {"target": first.where(valid), "reference": second.where(valid), "pattern_correlation": score.clip(-1, 1)},
        attrs={"paired_cells": count},
    )
