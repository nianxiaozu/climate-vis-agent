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
    """
    对完整格点执行 EOF 分析并剔除数值上无效的模态。

    只保留时间上无缺测且随时间有变化的格点；加权时再排除 |lat| >= 90 的格点以配合余弦
    纬度权重，无有效格点时抛 AnalysisError。用 get_EOF_model（center=True、random_state=0）
    拟合，模态数取 min(modes, 有效格点数, 时间长度 - 1)，再依据奇异值与浮点容差筛掉退化
    模态，最后去掉 singular_values 变量。EasyClimate 的 xeofs 后端只接受固定空间掩膜。

    Args:
        data (xr.DataArray): 使用 time / lat / lon 坐标的三维场。
        modes (int): 请求的最大模态数。
        weighted (bool): 是否启用余弦纬度加权与极点过滤。

    Returns:
        xr.Dataset: 仅含有效模态的 EOF 分析结果，如 EOF、PC 与解释方差等变量。
    """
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
    """
    逐格点对参考序列做线性回归或 Theil–Sen 稳健回归。

    把 lat / lon 堆叠为 cell 后，完整格点批量调用 EasyClimate 的 calc_linregress_spatial
    或 calc_theilslopes_spatial；部分缺测但至少 3 个共同有效样本、且参考值有变化的格点，
    则用 scipy.stats.linregress 或 theilslopes 按共同有效样本逐一回归。参考序列无变化或
    有效样本不足时结果保留 nan。稳健模式输出 slope、intercept、low_slope、high_slope，
    普通模式输出 slope、intercept、rvalue、pvalue；alpha 决定置信度 1 - alpha。结果经
    unstack 还原为空间场。

    Args:
        data (xr.DataArray): time / lat / lon 三维场。
        reference (xr.DataArray): 与 data 的 time 轴对齐的一维参考序列。
        robust (bool): 是否使用 Theil–Sen 稳健回归及斜率置信区间。
        alpha (float): 显著性水平，用于稳健回归的置信区间。

    Returns:
        xr.Dataset: 按回归模式给出各统计量的空间场数据集。
    """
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
    """
    校验参考序列后执行逐点回归。

    只保留参考序列中有限的时间点，要求至少 3 个有效样本且极差非零，否则抛
    AnalysisError("INVALID_REFERENCE_SERIES")；随后把数据与参考序列同步裁剪，交给
    _pointwise 计算各空间格点的回归统计量。

    Args:
        data (xr.DataArray): time / lat / lon 三维场。
        reference (xr.DataArray): 与时间轴对齐的一维参考序列。
        robust (bool): 是否使用 Theil–Sen 稳健回归。
        alpha (float): 显著性水平，用于稳健回归的置信区间。

    Returns:
        xr.Dataset: 逐点回归统计量的空间场数据集。
    """
    valid = np.flatnonzero(np.isfinite(reference.values))
    if valid.size < 3 or np.ptp(reference.values[valid]) == 0:
        raise AnalysisError("INVALID_REFERENCE_SERIES", "参考序列至少需要三个有效样本，且必须有变化。")
    return _pointwise(data.isel(time=valid), reference.isel(time=valid), robust=robust, alpha=alpha)


@njit
def _sequential_mk(values: np.ndarray) -> tuple[np.ndarray, int, float]:
    """
    计算序列每个前缀的标准化 Mann–Kendall 顺序统计量。

    用 argsort 给出秩（并列值同秩），以树状数组累计已出现秩并统计重复次数，逐前缀更新
    得分；方差按 n(n-1)(2n+5)/18 并扣除并列值修正项，方差为正时把得分标准化写入结果，
    否则该前缀留零。函数由 njit 加速，同时返回全序列的最终得分与方差供连续性修正使用。

    Args:
        values (np.ndarray): 一维数值序列，调用方已剔除缺测。

    Returns:
        tuple[np.ndarray, int, float]: 每个前缀的标准化统计量数组、最终得分与最终方差。
    """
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
    """
    计算 Mann–Kendall 趋势 Z 值并估计候选突变时间步。

    剔除缺测后要求至少 3 个样本；对有效样本及其逆序分别调用 _sequential_mk 得到正序与
    反序标准化曲线，正序 Z 使用符号化连续性修正 (|score| - 1) / sqrt(variance)。样本少于
    6 或方差为零时突变步为 nan；由两条曲线的交点（限定在内部索引范围、线性插值求高度）
    筛选 |高度| <= critical 的候选，多个时取离零最远者，并映射回原时间轴得到 1 基时间步。
    函数由 njit 加速，供 xr.apply_ufunc 逐格点向量化调用。

    Args:
        values (np.ndarray): 单格点的时间序列，可含缺测。
        critical (float): 置信带临界值，来自正态分位点。

    Returns:
        tuple[float, float]: MK 趋势 Z 值与候选突变时间步，无有效交点时后者为 nan。
    """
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
    """
    计算空间场的线性趋势斜率、MK 检验 p 值与候选突变时间步。

    先用 _pointwise(data, elapsed) 得到逐点线性斜率；再以 xr.apply_ufunc 向量化调用
    _mk_statistics，critical 取 stats.norm.isf(alpha / 2)，同时得到 z 与 change。数据规模
    较小时用 EasyClimate 的 original_test 计算 mk_p，规模过大时由 z 的正态 survival
    function 近似（2 * sf(|z|)），避免成对比较开销；最终只返回 slope、mk_p、change。

    Args:
        data (xr.DataArray): time / lat / lon 三维场。
        elapsed (xr.DataArray): 与 time 对齐的时间偏移坐标。
        alpha (float): 显著性水平，用于置信带临界值与 original_test。

    Returns:
        xr.Dataset: 含 slope、mk_p、change 三个空间变量的数据集。
    """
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
    """
    计算空间场与参考序列的逐点相关或超前滞后相关。

    参考序列需至少 3 个有限样本且有变化，否则抛 AnalysisError("INVALID_REFERENCE_SERIES")。
    lags 为 None 时用 calc_corr_spatial 求 Pearson 相关，并按共同有效样本数至少 3 掩蔽；
    给定 lags 时用 calc_leadlag_corr_spatial，按每个滞后把 reference.shift(time=lag) 与
    data 的共同有效计数拼成 leadlag 维后同样掩蔽。两条路径都只保留 corr 与 pvalue。

    Args:
        data (xr.DataArray): time / lat / lon 三维场。
        reference (xr.DataArray): 与时间轴对齐的一维参考序列。
        lags (list[int] | None): 超前滞后步数列表，None 表示普通逐点相关。

    Returns:
        xr.Dataset: 相关与 p 值空间场，滞后模式下另含 leadlag 维。
    """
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
    """
    计算逐格点偏度或峰度并补齐含缺测格点。

    偏度经 calc_skewness_spatial 输出 skewness 与 pvalue；峰度经 calc_kurtosis_spatial
    转为同名数据集。存在缺测格点时用 xr.apply_ufunc 逐点调用 scipy.stats.skew /
    kurtosis 且 nan_policy="omit"（峰度另设 fisher=False）填充这些格点；最后按有效样本数
    掩蔽，偏度至少 3 个、峰度至少 4 个样本。

    Args:
        data (xr.DataArray): time / lat / lon 三维场。
        skewness (bool): True 计算偏度，False 计算峰度。

    Returns:
        xr.Dataset: 偏度或峰度空间场（偏度另含 pvalue），样本不足处为缺测。
    """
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
    """
    计算两个空间型态在有效重合格点上的型态相关。

    用 xr.align(..., join="inner") 对齐后取双方均非空的共同掩膜；至少需要 2 个有效重合
    格点，且各自绝对最大值不能为零，否则抛 AnalysisError。掩膜外置零、按绝对最大值分别
    缩放后交给 calc_pattern_corr，相关系数裁剪到 [-1, 1]；结果同时返回 target、reference
    （掩膜外为缺测）、pattern_correlation 及 paired_cells 属性。

    Args:
        data (xr.DataArray): 目标空间型态。
        reference (xr.DataArray): 参考空间型态。

    Returns:
        xr.Dataset: 两场有效格点值、型态相关系数与重合格点数属性。
    """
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
