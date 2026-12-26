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
    return max(0, int(np.floor(np.log2(samples / 2))))


def wavelet_period_params(
    period_min: float,
    period_max: float,
    mother: Literal["morlet", "paul", "dog"] = "morlet",
) -> tuple[float, int]:
    """将目标周期范围转换为指定母小波的尺度参数。"""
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
