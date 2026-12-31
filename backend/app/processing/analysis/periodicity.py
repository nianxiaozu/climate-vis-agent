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
    """
    按指定方法提取候选周期峰及其峰强度。

    "spectral_peak" 用 spectrum_values 取非零频率的单边周期图功率，在功率末尾追加负无穷后
    调用 find_peaks 找峰，以频率倒数为周期、功率为得分；"autocorrelation" 则在自相关前半段
    （至 values.size // 2 + 2）找高度为正的峰，以滞后乘 dt 为周期、自相关值为得分。
    最后按 period_range 过滤，边界允许浮点舍入误差，使恰好落在边界的峰不被误删。

    Args:
        values (np.ndarray): 已归一化、去均值的一维序列。
        dt (float): 相邻样本的时间间隔。
        method (PeriodMethod): 选峰方式，"spectral_peak" 或 "autocorrelation"。
        period_range (tuple[float, float]): 允许的周期下限与上限。

    Returns:
        tuple[np.ndarray, np.ndarray]: 范围内的周期数组与对应的峰强度（功率或自相关值）数组。
    """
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
    """
    从显著峰中挑选按得分优先、彼此分离的候选下标。

    以 round(1 - significance_level, 10) 为 p 值上限筛选显著峰；按得分降序、周期升序依次
    考察，仅保留与已选周期距离大于 spacing 的峰。spacing 取周期范围的 1/20 并计入浮点容差，
    恰好等于最小间距的峰不会同时保留；最终按周期升序返回下标。

    Args:
        periods (np.ndarray): 候选周期数组。
        scores (np.ndarray): 与各周期对应的峰强度数组。
        p_values (np.ndarray): 与各周期对应的 AR(1) 检验 p 值数组。
        significance_level (float): 置信水平（如 0.95），其补数作为 p 值上限。
        period_range (tuple[float, float]): 选峰周期下限与上限，用于确定最小间距。

    Returns:
        list[int]: 筛选后候选峰在输入数组中的下标，按周期升序排列。
    """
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
    """
    识别显著周期并用 AR(1) 模拟检验选峰范围的显著性。

    把序列归一化为单位方差，周期范围缺省为 [2 * dt, n / 2 * dt]；按 request.method 选择一种
    或两种方法调用 _peaks。由 ar1_lag 估计滞后 1 相关，以 request.seed 为种子用 lfilter 生成
    SIMULATIONS 条平稳 AR(1) 替代序列（同样去均值、归一化），记录每种方法每次模拟的最大峰
    强度作为校正选峰范围的零假设；据该分布算得 p = (超出次数 + 1) / (SIMULATIONS + 1)。
    单方法请求还记录最强峰的周期与 p 值，各方法经 _separated_peaks 输出周期、统计量、p 值
    三列显著峰。结果含 period、p_value、各方法峰变量、peak_field 坐标以及 lag1、simulations、
    period_range 属性；"both" 模式下最佳周期与 p 值为 nan。要求 series.dt 非空。

    Args:
        series (Series): 已按时间轴准备好、去均值且等间隔采样的序列。
        request (PeriodRequest): 周期分析请求，含方法、周期范围、显著性水平与随机种子。

    Returns:
        xr.Dataset: 最佳周期与 p 值、各方法显著峰，以及滞后 1 相关、模拟次数和周期范围等属性。
    """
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
