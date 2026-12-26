"""等间隔序列的单边功率谱密度和逐频率 AR(1) 显著性阈值。"""

import math
from collections.abc import Callable

import numpy as np
import xarray as xr
from scipy.signal import get_window, lfilter, periodogram, welch
from scipy.stats import chi2

from app.processing.analysis.correlation import ar1_lag
from app.processing.analysis.series import Series, SeriesError
from app.schemas.analysis import PowerSpectrumRequest

LEVELS = (90, 95, 99)


def spectrum_values(values: np.ndarray, dt: float) -> tuple[np.ndarray, np.ndarray]:
    freq, power = periodogram(
        values, fs=1 / dt, detrend=False, scaling="density", axis=-1
    )
    return freq[1:], power[..., 1:]


def effective_hifac(request: PowerSpectrumRequest, dt: float) -> float:
    factor = 2 * dt / request.period_range[0] if request.period_range else request.hifac
    return min(1.0, factor) if request.method == "periodogram" else factor


def frequency_band(freq: np.ndarray, low: float, high: float) -> slice:
    # REDFIT 输出单精度频率，保留落在边界舍入误差内的频点。
    tol = 2 * np.finfo(freq.dtype).eps
    start = max(
        np.searchsorted(freq, 0, side="right"), np.searchsorted(freq, low * (1 - tol))
    )
    stop = np.searchsorted(freq, high * (1 + tol), side="right")
    if start >= stop:
        raise SeriesError("EMPTY_FREQUENCY_BAND", "所选周期范围内没有可分析的频点。")
    return slice(start, stop)


def _window(name: str, size: int) -> np.ndarray:
    if name == "welch":
        return 1 - ((np.arange(size) - (size - 1) / 2) / ((size + 1) / 2)) ** 2
    names = {
        "rectangular": "boxcar",
        "hanning": "hann",
        "triangular": "triang",
        "blackmanharris": "blackmanharris",
    }
    return get_window(names[name], size)


def _chi_square_thresholds(
    freq: np.ndarray,
    dt: float,
    window: np.ndarray,
    segments: int,
    includes_nyquist: bool,
    lags: np.ndarray,
    variances: np.ndarray,
) -> np.ndarray:
    # 相邻重叠窗的相关性会降低独立分段的有效自由度。
    hop = window.size // 2
    overlap = np.dot(window[hop:], window[:-hop]) / np.dot(window, window)
    dof = np.full(freq.size, 2 * segments / (1 + 2 * (1 - 1 / segments) * overlap**2))
    sides = np.full(freq.size, 2.0)
    if includes_nyquist:
        # 奈奎斯特频点仅有实部，单边谱在此也无需加倍。
        dof[-1] /= 2
        sides[-1] = 1
    quantiles = np.array(LEVELS)[:, None] / 100
    factors = sides * dt * chi2.ppf(quantiles, dof) / dof
    rho = lags[:, None]
    cosine = np.cos(2 * np.pi * freq * dt)
    background = variances[:, None] * (1 - rho**2) / (1 + rho**2 - 2 * rho * cosine)
    return background[None, :, :] * factors[:, None, :]


def _monte_carlo_quantiles(
    density: Callable[[np.ndarray], np.ndarray],
    rho: float,
    samples: int,
    bins: int,
    nsim: int,
    batch: int,
) -> np.ndarray:
    # 从平稳分布取首值，随后按 AR(1) 递推。每次模拟与观测使用同一去均值和谱估计过程。
    rng = np.random.default_rng(0)
    simulated = np.empty((nsim, bins))
    for first in range(0, nsim, batch):
        count = min(batch, nsim - first)
        noise = rng.standard_normal((count, samples))
        noise[:, 1:] *= np.sqrt(1 - rho**2)
        draws = lfilter([1], [1, -rho], noise)
        draws -= draws.mean(axis=-1, keepdims=True)
        simulated[first : first + count] = density(draws)
    return np.quantile(simulated, np.array(LEVELS) / 100, axis=0, overwrite_input=True)


def power_spectrum(
    series: Series, request: PowerSpectrumRequest, output_limit: int
) -> xr.Dataset:
    dt = series.dt
    assert dt is not None
    samples = series.offsets.size
    rows = series.values.reshape(-1, samples)
    segments = request.n50
    size = samples if segments == 1 else 2 * (samples // (segments + 1))
    if size < 4:
        raise SeriesError("INVALID_SEGMENTS", "分段过多，每段至少需要 4 个样本。")
    hop = size // 2
    used = size + (segments - 1) * hop
    fft_size = size * request.ofac
    if rows.shape[0] * segments * fft_size > 20_000_000:
        raise SeriesError(
            "ANALYSIS_TOO_LARGE", "频率网格过大，请减小 ofac 或缩小选择范围。"
        )
    nfft = math.ceil(fft_size)
    hifac = effective_hifac(request, dt)
    freq = np.fft.rfftfreq(nfft, dt)
    band = frequency_band(
        freq,
        1 / request.period_range[1] if request.period_range else 0,
        hifac / (2 * dt),
    )
    freq = freq[band]
    if (4 * len(rows) + 1) * freq.size > output_limit:
        raise SeriesError(
            "ANALYSIS_RESULT_TOO_LARGE",
            "功率和显著性阈值过多，请缩小周期范围或先归约。",
        )
    usable = np.flatnonzero(np.isfinite(rows[:, 0]))
    if request.mctest and (
        usable.size * request.nsim * segments * nfft > 100_000_000
        or request.nsim * freq.size > 8_000_000
    ):
        raise SeriesError(
            "ANALYSIS_TOO_LARGE", "模拟规模过大，请减少模拟次数、降低 ofac 或先归约。"
        )

    window = _window(request.iwin, size)

    def density(values: np.ndarray) -> np.ndarray:
        _, psd = welch(
            values[..., :used],
            fs=1 / dt,
            window=window,
            nperseg=size,
            noverlap=size - hop,
            nfft=nfft,
            detrend=False,
            scaling="density",
        )
        return psd[..., band]

    power = density(rows)
    variances = np.einsum("ij,ij->i", rows, rows) / samples
    lags = np.full(len(rows), np.nan)
    for index in usable:
        lags[index] = ar1_lag(rows[index])
    if request.mctest:
        thresholds = np.full((len(LEVELS), *power.shape), np.nan)
        batch = max(1, min(128, 1_000_000 // (segments * nfft)))
        for index in usable:
            thresholds[:, index] = variances[index] * _monte_carlo_quantiles(
                density,
                lags[index],
                samples,
                freq.size,
                request.nsim,
                batch,
            )
    else:
        includes_nyquist = nfft % 2 == 0 and band.stop == nfft // 2 + 1
        thresholds = _chi_square_thresholds(
            freq, dt, window, segments, includes_nyquist, lags, variances
        )

    if (
        not np.isfinite(freq).all()
        or not np.isfinite(power[usable]).all()
        or not np.isfinite(thresholds[:, usable]).all()
    ):
        raise SeriesError("INVALID_ANALYSIS_RESULT", "功率谱计算超出可表示的数值范围。")
    dims = (*[f"axis_{i}" for i in range(series.data.ndim - 1)], "freq")
    shape = (*series.values.shape[:-1], freq.size)
    return xr.Dataset(
        {
            "power": (dims, power.reshape(shape)),
            **{
                f"threshold_{level}": (dims, curve.reshape(shape))
                for level, curve in zip(LEVELS, thresholds)
            },
        },
        coords={"freq": freq},
        attrs={"hifac": hifac},
    )
