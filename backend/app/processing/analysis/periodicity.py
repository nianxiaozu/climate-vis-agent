"""谱峰或正自相关峰，以及对选峰范围校正的 AR(1) 模拟检验。"""

from typing import Literal

import numpy as np
import xarray as xr
from scipy.signal import find_peaks, lfilter

from app.processing.analysis.correlation import ar1_lag, autocorrelation
from app.processing.analysis.series import Series
from app.processing.analysis.spectrum import spectrum_values

PeriodMethod = Literal["spectral_peak", "autocorrelation"]
SIMULATIONS = 199


def _peak(
    values: np.ndarray, dt: float, method: PeriodMethod
) -> tuple[float | None, float]:
    if method == "spectral_peak":
        freq, power = spectrum_values(values, dt)
        # 至少观测两个完整周期，排除最低的非零 Fourier 频点。
        peaks, _ = find_peaks(np.append(power, -np.inf))
        if not peaks.size:
            return None, 0.0
        index = peaks[np.argmax(power[peaks])]
        return float(1 / freq[index]), float(power[index])

    max_lag = values.size // 2
    acf = autocorrelation(values)[: max_lag + 2]
    peaks, _ = find_peaks(acf, height=0)
    if not peaks.size:
        return None, 0.0
    index = peaks[np.argmax(acf[peaks])]
    return float(index * dt), float(acf[index])


def dominant_period(series: Series, method: PeriodMethod, seed: int) -> xr.Dataset:
    assert series.dt is not None
    # 归一化后用单位方差的平稳 AR(1) 序列作为零假设。
    values = series.values / series.values.std()
    period, statistic = _peak(values, series.dt, method)
    rho = ar1_lag(values)
    p_value = np.nan
    if period is not None:
        random = np.random.default_rng(seed)
        exceedances = 0
        for _ in range(SIMULATIONS):
            surrogate, _ = lfilter(
                [np.sqrt(1 - rho**2)],
                [1, -rho],
                random.standard_normal(values.size),
                zi=[rho * random.standard_normal()],
            )
            surrogate -= surrogate.mean()
            surrogate /= surrogate.std()
            _, maximum = _peak(surrogate, series.dt, method)
            exceedances += maximum >= statistic
        p_value = (exceedances + 1) / (SIMULATIONS + 1)
    return xr.Dataset(
        {"period": np.nan if period is None else period, "p_value": p_value},
        attrs={"lag1": rho, "simulations": SIMULATIONS},
    )
