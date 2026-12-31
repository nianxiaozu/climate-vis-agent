"""调用 Easyclimate 分解一维时序，保留输入值与时间坐标。"""

import numpy as np
import xarray as xr

from app.processing.analysis.series import Series, SeriesError
from app.schemas.analysis import EmdRequest, EmdTimeStep

NOISE_RATIO = 0.2


def _numeric_time(series: Series, time_step: EmdTimeStep) -> np.ndarray:
    """
    把时间坐标转换为 EasyClimate 分解所需的数值时间轴。

    datetime64 坐标交给 easyclimate.core.utility.datetime_to_numeric 按指定单位换算；
    普通数值坐标直接复用 series.offsets（从起点算起的偏移）。CF 日历等 object 坐标
    可能是公历中不存在的日期，不能转成 datetime64：Y 取年份、M 取年月序号，其余单位
    按 timedelta64 折算为相对首个日期的单位数。

    Args:
        series (Series): 已准备好的一维序列，提供时间坐标与 offsets。
        time_step (EmdTimeStep): 时间单位，决定数值化方式与换算比例。

    Returns:
        np.ndarray: 与序列等长的数值时间轴。
    """
    time = series.time.values
    if time.dtype.kind == "M":
        from easyclimate.core.utility import datetime_to_numeric

        return datetime_to_numeric(time, unit=time_step)
    if time.dtype.kind != "O":
        return series.offsets

    # CF 日历可能含公历中不存在的日期，不能转换成 datetime64。
    if time_step == "Y":
        return np.array([date.year for date in time])
    if time_step == "M":
        return np.array([12 * date.year + date.month for date in time])
    unit_seconds = np.timedelta64(1, time_step) / np.timedelta64(1, "s")
    return np.array([(date - time[0]).total_seconds() / unit_seconds for date in time])


def _default_noise_width(values: np.ndarray) -> float:
    """
    按序列标准差与极差估计 EEMD 的默认相对噪声宽度。

    极差为零时直接返回 0.0；否则以 NOISE_RATIO × 标准差 ÷ 极差计算宽度。计算过程
    抑制浮点上溢与无效值告警，若极差或结果不是有限数，则抛出 INVALID_EMD_NOISE_WIDTH
    错误，避免把无法估计的噪声宽度传给分解算法。

    Args:
        values (np.ndarray): 输入序列的数值。

    Returns:
        float: 相对噪声宽度；常数序列为 0.0。
    """
    with np.errstate(over="ignore", invalid="ignore"):
        span = np.ptp(values)
        if span == 0:
            return 0.0
        width = float(NOISE_RATIO * values.std() / span)
    if not np.isfinite(span) or not np.isfinite(width):
        raise SeriesError("INVALID_EMD_NOISE_WIDTH", "无法从所选序列计算噪声宽度。")
    return width


def _variance_ratio(numerator: float, denominator: float) -> float | None:
    if denominator == 0:
        return None
    ratio = numerator / denominator
    return ratio if np.isfinite(ratio) else None


def _variance_contributions(
    result: xr.Dataset, components: list[str],
) -> dict[str, dict[str, float | None]]:
    """计算已选分量的方差占比，归一化分母包含完整分解中的每个分量。"""
    amplitudes = [float(np.abs(data.values).max()) for data in result.data_vars.values()]
    if not np.isfinite(amplitudes).all():
        raise SeriesError("INVALID_ANALYSIS_RESULT", "EMD 分解产生了非有限数值。")

    # 使用同一二进制指数缩放所有序列，避免平方时溢出，且不改变方差之比。
    exponent = int(np.frexp(max(amplitudes))[1])
    variances = {}
    for name, data in result.data_vars.items():
        scaled = np.ldexp(data.values, -exponent)
        variances[name] = float(np.var(scaled - scaled[0]))

    original_variance = variances.pop("input")
    total_variance = sum(variances.values())
    return {
        name: {
            "original_ratio": _variance_ratio(variances[name], original_variance),
            "normalized_ratio": _variance_ratio(variances[name], total_variance),
        }
        for name in components
    }


def decompose(series: Series, request: EmdRequest) -> xr.Dataset:
    """
    按 EMD 或 EEMD 分解一维序列，并返回原序列与按顺序列出的各分量。

    先把时间坐标数值化，EEMD 还要求时间轴严格递增（否则 INVALID_EMD_TIME_STEP），并在
    未指定噪声宽度时用 _default_noise_width 估计。随后按 method 调用 EasyClimate 的
    filter_emd 或 filter_eemd；全零序列且要求分离趋势时直接构造零趋势结果以绕开 PyEMD
    限制，底层 ValueError、FloatingPointError 与 IndexError 统一转为 EMD_CALCULATION_FAILED。
    之后收集除 input 外的分量，EEMD 分离趋势时把末个分量重命名为 trend，按 max_imf
    截取 IMF 且始终保留趋势。按完整分解计算方差占比后恢复原始时间坐标，记录分量顺序、
    方差占比和噪声宽度供服务层组装响应。

    Args:
        series (Series): 已准备好的一维序列，提供数值、原始时间坐标与 offsets。
        request (EmdRequest): 分解方法、时间步长、样条类型、IMF 数量、试验次数、趋势与噪声参数。

    Returns:
        xr.Dataset: 含 input、保留的分量及其方差占比的数据集。
    """
    from easyclimate.filter import filter_eemd, filter_emd

    time = _numeric_time(series, request.time_step)
    eemd = request.method == "eemd"
    if eemd and not np.all(time[1:] > time[:-1]):
        raise SeriesError("INVALID_EMD_TIME_STEP", "所选 time_step 无法区分相邻时间点，请选择更细的单位。")

    values = series.values
    data = xr.DataArray(values, dims="time", coords={"time": time})
    noise_width = request.noise_width if eemd else None
    if eemd and noise_width is None:
        noise_width = _default_noise_width(values)

    try:
        if not eemd:
            result = filter_emd(
                data,
                time_step=request.time_step,
                time_array=time,
                spline_kind=request.spline_kind,
                max_imf=request.max_imf,
            )
        elif request.separate_trends and not values.any():
            # PyEMD 无法为全零输入提取趋势。它的唯一趋势就是零序列。
            result = xr.Dataset({"input": data, "eimf0": data})
        else:
            assert noise_width is not None
            result = filter_eemd(
                data,
                time_step=request.time_step,
                time_array=time,
                spline_kind=request.spline_kind,
                trials=request.trials,
                separate_trends=request.separate_trends,
                noise_width=noise_width,
                noise_seed=request.noise_seed,
            )
    except (ValueError, FloatingPointError, IndexError) as exc:
        raise SeriesError("EMD_CALCULATION_FAILED", "无法完成分解，请检查序列或调整分解参数。") from exc

    components = [name for name in result.data_vars if name != "input"]
    trend = components.pop() if eemd and request.separate_trends and components else None
    if eemd and request.max_imf > 0:
        components = components[:request.max_imf]
    if trend is not None:
        result = result.rename({trend: "trend"})
        components.append("trend")

    contributions = _variance_contributions(result, components)
    result = result[["input", *components]].assign_coords(
        time=("time", series.time.values, series.time.attrs),
    )
    result.attrs.update(
        component_order=components,
        variance_contributions=contributions,
        noise_width=noise_width,
    )
    return result
