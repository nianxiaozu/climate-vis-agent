"""EasyClimate 的 Morlet 连续小波适配。"""

import numpy as np
import xarray as xr

from app.processing.analysis.correlation import ar1_lag
from app.processing.analysis.series import Series, SeriesError

DJ = 0.25


def wavelet_octaves(samples: int) -> int:
    return max(0, int(np.floor(np.log2(samples / 2))))


def morlet_wavelet(series: Series, significance_level: float) -> xr.Dataset:
    from easyclimate.filter import calc_timeseries_wavelet_transform

    assert series.dt is not None
    data = xr.DataArray(
        series.values, dims=["time"], coords={"time": series.time.values}
    )
    lag1 = ar1_lag(series.values)
    result = calc_timeseries_wavelet_transform(
        data,
        dt=series.dt,
        dj=DJ,
        j1_n_div_dj=wavelet_octaves(data.size),
        lag1=lag1,
        mother="morlet",
        mother_param=6,
        significance_level=significance_level,
    )
    result = result[["power", "sig", "coi"]].rename({"sig": "significance"})
    if not all(
        np.isfinite(result[key].values).all() for key in (*result.data_vars, "period")
    ):
        raise SeriesError("INVALID_ANALYSIS_RESULT", "小波计算产生了非有限数值。")
    result.attrs = {"lag1": lag1, "dj": DJ}
    return result
