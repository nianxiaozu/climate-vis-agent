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
    """
    计算序列的单边功率谱密度并去掉零频。

    调用 scipy.signal.periodogram，采样频率取 1 / dt、detrend=False、scaling="density"，
    沿最后一维计算，因此也支持多行序列；返回时丢弃 freq 与 power 的第 0 个零频频点，
    供谱峰识别使用。

    Args:
        values (np.ndarray): 已去均值的一维或多行实值序列。
        dt (float): 相邻样本的时间间隔。

    Returns:
        tuple[np.ndarray, np.ndarray]: 非零频率数组与对应功率谱密度数组（末维为频率）。
    """
    freq, power = periodogram(
        values, fs=1 / dt, detrend=False, scaling="density", axis=-1
    )
    return freq[1:], power[..., 1:]


def effective_hifac(request: PowerSpectrumRequest, dt: float) -> float:
    """
    把周期范围或请求中的 hifac 换算为实际最高频率倍率。

    指定 period_range 时按最小周期得到 2 * dt / period_range[0]，否则取 request.hifac；
    "periodogram" 方法把倍率限制在 1.0 以内（不超过奈奎斯特频率），"redfit" 允许超过
    1.0。周期图与 REDFIT 两条路径共用该函数确定频率上限或传给 Fortran 程序。

    Args:
        request (PowerSpectrumRequest): 功率谱请求，含 method、hifac 与可选的 period_range。
        dt (float): 采样间隔，REDFIT 路径传平均间隔。

    Returns:
        float: 实际使用的最高频率倍率。
    """
    factor = 2 * dt / request.period_range[0] if request.period_range else request.hifac
    return min(1.0, factor) if request.method == "periodogram" else factor


def frequency_band(freq: np.ndarray, low: float, high: float) -> slice:
    """
    返回落在目标频率区间内的频点切片。

    假设 freq 升序，用 searchsorted 跳过零频并定位 low、high 的边界；考虑 REDFIT 输出的
    单精度频率，按 freq.dtype 的浮点 eps 容差放宽边界，使舍入误差内的频点也被保留。
    区间为空时抛 SeriesError("EMPTY_FREQUENCY_BAND")。

    Args:
        freq (np.ndarray): 升序频率数组。
        low (float): 目标频率下限。
        high (float): 目标频率上限。

    Returns:
        slice: 可用于索引 freq 与谱数组的半开区间切片。
    """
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
    """
    按名称生成指定长度的谱分析窗函数。

    "welch" 返回抛物型（Welch）窗的解析表达式；其余名称经映射转换为
    scipy.signal.get_window 的窗名（rectangular→boxcar、hanning→hann、
    triangular→triang、blackmanharris 同名）。名称需为请求中允许的取值，不做额外校验。

    Args:
        name (str): 窗函数名称。
        size (int): 窗长度，即每段样本数。

    Returns:
        np.ndarray: 长度为 size 的窗系数数组。
    """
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
    """
    按卡方分布与 AR(1) 红噪声背景计算逐频率显著性阈值。

    用窗后半段与前半段的内积估计 50% 重叠分段的相关性，据此缩减有效自由度；包含
    奈奎斯特频点时该点自由度减半且单边谱不再加倍。对 LEVELS 中各置信水平取卡方分位数，
    得到与 dt、自由度相关的缩放因子，再乘以每条序列的 AR(1) 理论红噪声谱
    variances * (1 - rho²) / (1 + rho² - 2 * rho * cos(2π f dt))。输出形状为
    (水平数, 序列数, 频点数)，lags 为 nan 的无效序列其阈值也为 nan。

    Args:
        freq (np.ndarray): 目标频段的频率数组。
        dt (float): 采样间隔。
        window (np.ndarray): 谱估计使用的窗函数，用于计算重叠相关。
        segments (int): 分段数，决定有效自由度。
        includes_nyquist (bool): 频段是否包含奈奎斯特频点。
        lags (np.ndarray): 每条序列的 AR(1) 滞后 1 相关，无效序列为 nan。
        variances (np.ndarray): 每条序列的方差。

    Returns:
        np.ndarray: 各置信水平、各序列、各频点的功率阈值数组。
    """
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
    """
    用 AR(1) 蒙特卡洛模拟估计逐频点功率谱的分位数阈值。

    固定随机种子 0，按 batch 分批生成标准正态噪声：首值留在平稳分布中，其余样本乘
    sqrt(1 - rho²)，再经 lfilter([1], [1, -rho], ...) 递推为 AR(1) 序列；每批去均值后
    调用传入的 density，使模拟与观测使用完全相同的去均值和谱估计过程。最后沿模拟轴取
    LEVELS 对应的分位数，overwrite_input=True 允许复用临时数组以节省内存。

    Args:
        density (Callable[[np.ndarray], np.ndarray]): 功率谱密度估计函数，输入一批模拟
            序列，输出逐频点功率。
        rho (float): AR(1) 滞后 1 相关系数。
        samples (int): 每条模拟序列的样本数。
        bins (int): 参与输出的频点数。
        nsim (int): 模拟次数。
        batch (int): 每批模拟的序列条数。

    Returns:
        np.ndarray: 形状为 (len(LEVELS), bins) 的各置信水平分位数阈值。
    """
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
    """
    计算等间隔序列的 Welch 功率谱及显著性阈值。

    由 n50、ofac、hifac 与可选 period_range 确定分段长度、FFT 长度和目标频段，并限制
    频率网格、输出值数与 mctest 模拟规模，超出时抛 SeriesError。用 _window 生成窗，
    在内部定义 density 逐行估计功率；再计算每条序列的方差与 AR(1) 滞后相关：mctest
    时对有效行调用 _monte_carlo_quantiles，否则用 _chi_square_thresholds 得理论阈值。
    检查频率、功率与阈值均为有限值后，按原始非时间维生成 axis_i 维与 freq 坐标，返回
    power 及 threshold_90/95/99，并附 hifac 属性。要求 series.dt 非空。

    Args:
        series (Series): 已去均值、等间隔采样且时间轴就绪的序列。
        request (PowerSpectrumRequest): 功率谱参数，含分段、窗、过采样、周期范围与
            蒙特卡洛检验选项。
        output_limit (int): 允许输出的最大数值个数，用于提前拒绝过大结果。

    Returns:
        xr.Dataset: 功率谱与各置信水平阈值曲线，带 freq 坐标和 hifac 属性。
    """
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
        """
        用 Welch 方法估计一批序列在目标频段内的功率谱密度。

        截取 used 个样本，以闭包中固定的窗长、50% 重叠和 nfft 调用 welch
        （detrend=False、scaling="density"），再按外层 band 切片只保留目标频率；
        观测与蒙特卡洛模拟因此共用同一谱估计过程。

        Args:
            values (np.ndarray): 一维或多行时间序列，最后一维为时间。

        Returns:
            np.ndarray: 最后一维为目标频段的功率谱密度数组。
        """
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
