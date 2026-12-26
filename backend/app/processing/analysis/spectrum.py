"""使用实际采样间隔计算单边功率谱密度。"""

import numpy as np
import xarray as xr
from scipy.signal import periodogram

from app.processing.analysis.series import Series, SeriesError


def spectrum_values(values: np.ndarray, dt: float) -> tuple[np.ndarray, np.ndarray]:
    freq, power = periodogram(
        values, fs=1 / dt, detrend=False, scaling="density", axis=-1
    )
    return freq[1:], power[..., 1:]


def power_spectrum(series: Series) -> xr.Dataset:
    assert series.dt is not None
    freq, power = spectrum_values(series.values, series.dt)
    if not np.isfinite(freq).all() or np.isinf(power).any():
        raise SeriesError("INVALID_ANALYSIS_RESULT", "功率谱计算超出可表示的数值范围。")
    axes = [f"axis_{index}" for index in range(series.data.ndim - 1)]
    return xr.Dataset({"power": ((*axes, "freq"), power)}, coords={"freq": freq})
