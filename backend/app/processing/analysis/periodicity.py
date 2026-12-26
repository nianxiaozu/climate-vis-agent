"""谱峰或正自相关峰，以及对选峰范围校正的 AR(1) 模拟检验。"""

import numpy as np
import xarray as xr
from scipy.signal import find_peaks, lfilter

from app.processing.analysis.correlation import ar1_lag, autocorrelation
from app.processing.analysis.series import Series
from app.processing.analysis.spectrum import spectrum_values
from app.schemas.analysis import PeriodMethod, PeriodRequest

PERIOD_METHODS: tuple[PeriodMethod, ...] = ("spectral_peak", "autocorrelation")
SIMULATIONS = 199


def _peaks(
    values: np.ndarray, dt: float, method: PeriodMethod, period_range: tuple[float, float]
) -> tuple[np.ndarray, np.ndarray]:
    if method == "spectral_peak":
        freq, power = spectrum_values(values, dt)
        # 至少观测两个完整周期，排除最低的非零 Fourier 频点。
        peaks, _ = find_peaks(np.append(power, -np.inf))
        periods, scores = 1 / freq[peaks], power[peaks]
    else:
        max_lag = values.size // 2
        acf = autocorrelation(values)[: max_lag + 2]
        peaks, _ = find_peaks(acf, height=0)
        periods, scores = peaks * dt, acf[peaks]

    low, high = period_range
    rounding = 2 * np.finfo(float).eps
    in_range = (periods >= low * (1 - rounding)) & (periods <= high * (1 + rounding))
    return periods[in_range], scores[in_range]


def _separated_peaks(
    periods: np.ndarray,
    scores: np.ndarray,
    p_values: np.ndarray,
    significance_level: float,
    period_range: tuple[float, float],
) -> list[int]:
    low, high = period_range
    # 将舍入误差计入边界，恰好等于最小间距的峰不同时保留。
    spacing = (high - low) / 20 + 2 * np.finfo(float).eps * high
    significant = np.flatnonzero(p_values <= round(1 - significance_level, 10))
    selected: list[int] = []
    for index in sorted(significant, key=lambda i: (-scores[i], periods[i])):
        if all(abs(periods[index] - periods[other]) > spacing for other in selected):
            selected.append(int(index))
    return sorted(selected, key=lambda i: periods[i])


def identify_periods(series: Series, request: PeriodRequest) -> xr.Dataset:
    assert series.dt is not None
    # 归一化后用单位方差的平稳 AR(1) 序列作为零假设。
    values = series.values / series.values.std()
    period_range = request.period_range or (2 * series.dt, (values.size / 2) * series.dt)
    methods = PERIOD_METHODS if request.method == "both" else (request.method,)
    observed = {method: _peaks(values, series.dt, method, period_range) for method in methods}
    rho = ar1_lag(values)
    maxima = {method: np.empty(SIMULATIONS) for method, (periods, _) in observed.items() if periods.size}
    if maxima:
        random = np.random.default_rng(request.seed)
        for index in range(SIMULATIONS):
            surrogate, _ = lfilter(
                [np.sqrt(1 - rho**2)],
                [1, -rho],
                random.standard_normal(values.size),
                zi=[rho * random.standard_normal()],
            )
            surrogate -= surrogate.mean()
            surrogate /= surrogate.std()
            for method, scores in maxima.items():
                _, simulated = _peaks(surrogate, series.dt, method, period_range)
                scores[index] = simulated.max(initial=0.0)

    candidates = {}
    best_period = best_p_value = np.nan
    for method, (periods, scores) in observed.items():
        null_maxima = np.sort(maxima.get(method, []))
        exceedances = null_maxima.size - np.searchsorted(null_maxima, scores)
        p_values = (exceedances + 1) / (SIMULATIONS + 1)
        if request.method == method and scores.size:
            best = scores.argmax()
            best_period, best_p_value = periods[best], p_values[best]
        selected = _separated_peaks(periods, scores, p_values, request.significance_level, period_range)
        candidates[f"{method}_peaks"] = (
            (f"{method}_peak", "peak_field"),
            np.column_stack((periods[selected], scores[selected], p_values[selected])),
        )
    return xr.Dataset(
        {"period": best_period, "p_value": best_p_value, **candidates},
        coords={"peak_field": ["period", "statistic", "p_value"]},
        attrs={"lag1": rho, "simulations": SIMULATIONS, "period_range": list(period_range)},
    )
