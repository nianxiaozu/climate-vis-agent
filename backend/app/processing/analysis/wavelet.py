"""EasyClimate 的 Morlet 连续小波适配。"""

import numpy as np
import xarray as xr
import math
from typing import Literal
from app.processing.analysis.correlation import ar1_lag
from app.processing.analysis.series import Series, SeriesError
from app.schemas.analysis import WaveletRequest

DJ = 0.25


def wavelet_octaves(samples: int) -> int:
    """
    计算覆盖整段序列所需的小波倍频程层数。

    以 log2(samples / 2) 向下取整且至少为 0，用于未指定周期范围时提供 j1_n_div_dj
    的旧默认尺度层数；样本数很小时返回 0。

    Args:
        samples (int): 时间序列的样本数。

    Returns:
        int: 非负的倍频程层数。
    """
    return max(0, int(np.floor(np.log2(samples / 2))))


def wavelet_period_params(
    period_min: float,
    period_max: float,
    mother: Literal["morlet", "paul", "dog"] = "morlet",
) -> tuple[float, int]:
    """
    将目标周期范围转换为指定母小波的尺度参数。

    先校验周期均为有限值且满足 0 < min < max，否则抛 ValueError。按母小波取 Fourier
    因子：morlet（k0=6）为 4π / (k0 + sqrt(2 + k0²))，paul（m=4）为 4π / (2m + 1)，
    dog（m=2）为 2π * sqrt(2 / (2m + 1))；不支持的类型抛 ValueError。初始尺度
    s0 = period_min / fourier_factor，层数取 ceil(log2(period_max / period_min))，
    与请求中的 dj 无关。

    Args:
        period_min (float): 目标最小周期。
        period_max (float): 目标最大周期。
        mother (Literal["morlet", "paul", "dog"]): 母小波类型，默认 "morlet"。

    Returns:
        tuple[float, int]: 初始尺度 s0 与倍频程层数 j1_n_div_dj。
    """
    if not (
        math.isfinite(period_min)
        and math.isfinite(period_max)
        and 0 < period_min < period_max
    ):
        raise ValueError("周期范围必须满足 0 < min < max，且为有限值")

    match mother:
        case "morlet":
            k0 = 6.0
            fourier_factor = (
                4 * math.pi / (k0 + math.sqrt(2 + k0**2))
            )
        case "paul":
            m = 4
            fourier_factor = 4 * math.pi / (2 * m + 1)
        case "dog":
            m = 2
            fourier_factor = (
                2 * math.pi * math.sqrt(2 / (2 * m + 1))
            )
        case _:
            raise ValueError(f"不支持的母小波类型: {mother}")

    s0 = period_min / fourier_factor
    j1_n_div_dj = math.ceil(math.log2(period_max / period_min))

    return s0, j1_n_div_dj


def morlet_wavelet(series: Series, request: WaveletRequest) -> xr.Dataset:
    """
    调用 EasyClimate 完成连续小波变换并整理结果与元数据。

    要求 series.dt 非空，把序列值与时间坐标包装为一维 DataArray，并用 ar1_lag 估计
    滞后 1 相关。未指定 period_range 时沿用 s0 = 2 * dt、层数由 wavelet_octaves 给出的
    旧默认；指定时经 wavelet_period_params 换算。以请求中的 dj、pad、母小波和显著性
    检验设置调用 calc_timeseries_wavelet_transform，保留 power、sig（重命名为
    significance）、coi、global_ws、global_signif；若任一变量或 period 含非有限值，
    抛 SeriesError("INVALID_ANALYSIS_RESULT")，最后把请求参数与 lag1 写入 attrs。
    easyclimate.filter 在函数内延迟导入，避免模块加载时引入该依赖。

    Args:
        series (Series): 已去均值、等间隔采样的一维序列。
        request (WaveletRequest): 小波分析请求，含母小波、尺度间距、填充、周期范围与
            显著性检验设置。

    Returns:
        xr.Dataset: 小波功率、显著性、影响锥、全局谱与全局显著性，并附分析参数属性。
    """
    from easyclimate.filter import calc_timeseries_wavelet_transform

    assert series.dt is not None
    data = xr.DataArray(
        series.values, dims=["time"], coords={"time": series.time.values}
    )
    lag1 = ar1_lag(series.values)
    if request.period_range is None:
        # 未指定周期范围时回退到旧默认：s0 = 2*dt，覆盖整段序列的倍频程。
        s0 = 2 * series.dt
        j1_n_div_dj = wavelet_octaves(data.size)
    else:
        s0, j1_n_div_dj = wavelet_period_params(
            request.period_range[0],
            request.period_range[1],
            request.mother,
        )
    result = calc_timeseries_wavelet_transform(
        data,
        dt=series.dt,
        dj=request.dj,
        pad=request.pad,
        j1_n_div_dj=j1_n_div_dj,
        s0=s0,
        lag1=lag1,
        mother=request.mother,
        sigtest_wavelet=request.sigtest_wavelet,
        sigtest_global=request.sigtest_global,
        significance_level=request.significance_level,
    )
    result = result[["power", "sig", "coi", "global_ws", "global_signif"]].rename(
        {"sig": "significance"}
    )
    if not all(
        np.isfinite(result[key].values).all() for key in (*result.data_vars, "period")
    ):
        raise SeriesError("INVALID_ANALYSIS_RESULT", "小波计算产生了非有限数值。")
    result.attrs = {
        "lag1": lag1,
        "dj": request.dj,
        "pad": request.pad,
        "period_range": request.period_range,
        "mother": request.mother,
        "sigtest_wavelet": request.sigtest_wavelet,
        "sigtest_global": request.sigtest_global,
        "significance_level": request.significance_level,
    }
    return result
