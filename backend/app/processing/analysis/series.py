"""沿显式时间轴准备一维或逐点序列。"""

from dataclasses import dataclass
from typing import Literal

import cftime
import numpy as np
import pandas as pd
import xarray as xr

MissingPolicy = Literal["error", "linear", "drop"]
MIN_SAMPLES = 8


class SeriesError(ValueError):
    """序列或算法前提不满足，由 service 转成相应 API 错误。"""

    def __init__(self, code: str, message: str) -> None:
        """
        构造带稳定错误码的序列异常。

        把 message 交给 ValueError 完成初始化，同时保存 code，供 service 层转换为对应的 API
        错误；不改写消息内容，也不附加额外状态。

        Args:
            code (str): 稳定的错误码。
            message (str): 面向调用方的错误提示。

        Returns:
            None: 无返回值。
        """
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Series:
    data: xr.DataArray
    offsets: np.ndarray
    time_unit: str
    dt: float | None

    @property
    def values(self) -> np.ndarray:
        """
        返回序列底层的数值数组。

        直接暴露 data.values 供逐点或向量化计算使用，不做拷贝、不改变维度顺序；最后一维
        为时间维，调用方就地修改会影响 Series 中的数据。

        Args:
            无。

        Returns:
            np.ndarray: data 中的数值数组。
        """
        return self.data.values

    @property
    def time(self) -> xr.DataArray:
        """
        返回序列最后一维对应的时间坐标。

        依据 data.dims 的最后一个维度名从 data.coords 取坐标，避免依赖固定的 "time" 名称；
        常用于读取实际分析区间的首尾时间或时间单位。

        Args:
            无。

        Returns:
            xr.DataArray: 时间维度的一维坐标。
        """
        return self.data.coords[self.data.dims[-1]]


def select_series(
    data: xr.DataArray, time_dim: str, reduce_dims: tuple[str, ...]
) -> xr.DataArray:
    """
    校验并整理时序分析数据，使时间维位于最后一维。

    time_dim 必须有实际的一维坐标，变量必须是实数类型，且时间维不能参与平均；指定
    reduce_dims 时先用 np.isfinite 掩蔽非有限值，再沿这些维以 skipna 求平均。随后挤压除
    时间维外长度为 1 的维，并转置为 (..., time_dim)。前提不满足时抛 SeriesError
    （MISSING_TIME_COORDINATE、UNSUPPORTED_VARIABLE_TYPE、INVALID_REDUCE_DIMS）。

    Args:
        data (xr.DataArray): 待整理的数据数组。
        time_dim (str): 时间维度名。
        reduce_dims (tuple[str, ...]): 需要求平均以归约的维度名。

    Returns:
        xr.DataArray: 已按需归约、压缩且以时间维为末维的数据数组。
    """
    if time_dim not in data.coords or data[time_dim].dims != (time_dim,):
        raise SeriesError(
            "MISSING_TIME_COORDINATE", "分析所选时间维度需要实际的一维坐标。"
        )
    if data.dtype.kind not in "iuf":
        raise SeriesError("UNSUPPORTED_VARIABLE_TYPE", "时序分析需要实数变量。")
    if time_dim in reduce_dims:
        raise SeriesError("INVALID_REDUCE_DIMS", "时间维度不能参与平均。")
    if reduce_dims:
        data = data.where(np.isfinite(data)).mean(dim=list(reduce_dims), skipna=True)
    singleton_dims = [
        dim for dim in data.dims if dim != time_dim and data.sizes[dim] == 1
    ]
    return data.squeeze(singleton_dims, drop=True).transpose(..., time_dim)


def _calendar_offsets(dates, elapsed_days: np.ndarray) -> tuple[np.ndarray, str]:
    """
    为规则日历采样选择合适的时间偏移与单位。

    依据日期的年、月、日、每月天数及时分秒（含纳秒）判断是否满足等月间隔、月内位置稳定
    （同一日或均为月末）且时钟一致；满足时以公历月序号之差为偏移，步长为 12 的整数倍时
    换算为年（"year"），否则为月（"month"）。单元素序列或任一条件不满足时回退到以天为单位
    的实际经过天数（"day"）；日期合法性由原日历自行判断。

    Args:
        dates (pd.DatetimeIndex | np.ndarray): 日期索引或 CF 日历日期序列，元素含年月日与
            时间分量及 daysinmonth。
        elapsed_days (np.ndarray): 相对首个日期的实际经过天数。

    Returns:
        tuple[np.ndarray, str]: 起点为零的时间偏移数组与偏移单位（"year"、"month" 或 "day"）。
    """
    if len(dates) == 1:
        return elapsed_days, "day"
    months = np.array([date.year * 12 + date.month for date in dates])
    same_day = all(date.day == dates[0].day for date in dates)
    month_end = all(date.day == date.daysinmonth for date in dates)
    steps = np.diff(months)
    same_clock = all(
        (
            date.hour,
            date.minute,
            date.second,
            date.microsecond,
            getattr(date, "nanosecond", 0),
        )
        == (
            dates[0].hour,
            dates[0].minute,
            dates[0].second,
            dates[0].microsecond,
            getattr(dates[0], "nanosecond", 0),
        )
        for date in dates
    )
    if (
        steps[0]
        and np.all(steps == steps[0])
        and (same_day or month_end)
        and same_clock
    ):
        offsets = months - months[0]
        if steps[0] % 12 == 0:
            return offsets / 12, "year"
        return offsets.astype(float), "month"
    return elapsed_days, "day"


def _time_offsets(time: xr.DataArray) -> tuple[np.ndarray, str]:
    """
    把时间坐标转换为数值偏移并确定时间单位。

    按坐标 dtype 分派：datetime64 且无 NaT 时把以天计的差值交给 _calendar_offsets；object 型
    且全为 cftime.datetime 时按秒差换算天数后同样交给 _calendar_offsets；有限整数或浮点数值
    时先按原精度做差再转浮点（避免大整数丢间隔），单位取 time.attrs 的 units，缺省为
    "coordinate"。其他情形抛 SeriesError("INVALID_TIME_COORDINATE")。

    Args:
        time (xr.DataArray): 一维时间坐标。

    Returns:
        tuple[np.ndarray, str]: 相对首个坐标的偏移数组与时间单位字符串。
    """
    values = time.values
    if values.dtype.kind == "M" and not np.isnat(values).any():
        return _calendar_offsets(
            pd.DatetimeIndex(values), (values - values[0]) / np.timedelta64(1, "D")
        )
    if values.dtype.kind == "O" and all(
        isinstance(value, cftime.datetime) for value in values
    ):
        days = np.array(
            [(value - values[0]).total_seconds() / 86400 for value in values]
        )
        return _calendar_offsets(values, days)
    if values.dtype.kind in "iuf" and np.isfinite(values).all():
        # 整数先按原精度做差，避免大整数时间标签转为浮点后丢失间隔。
        if values.dtype.kind in "iu":
            offsets = np.fromiter(
                (int(v) - int(values[0]) for v in values), dtype=float
            )
        else:
            offsets = values.astype(float) - float(values[0])
        return offsets, str(time.attrs.get("units") or "coordinate")
    raise SeriesError("INVALID_TIME_COORDINATE", "时间坐标必须为有限数值或有效日期。")


def _ordered_offsets(time: xr.DataArray) -> tuple[np.ndarray, str]:
    """
    获取时间偏移并确认时间轴严格单调。

    调用 _time_offsets 得到偏移与单位，检查相邻增量全部有限且同号（全正或全负），不允许
    重复或方向变化；不满足时抛 SeriesError("INVALID_TIME_COORDINATE")。允许降序时间轴，
    由 prepare_series 或 raw_series 在后续统一翻转。

    Args:
        time (xr.DataArray): 一维时间坐标。

    Returns:
        tuple[np.ndarray, str]: 已验证严格单调的偏移数组与时间单位字符串。
    """
    offsets, unit = _time_offsets(time)
    steps = np.diff(offsets)
    if not np.isfinite(steps).all() or not (np.all(steps > 0) or np.all(steps < 0)):
        raise SeriesError(
            "INVALID_TIME_COORDINATE", "时间坐标必须严格单调，且不能重复。"
        )
    return offsets, unit


def _fill_gaps(
    rows: np.ndarray,
    offsets: np.ndarray,
    source: xr.DataArray,
    finite: np.ndarray,
    window: slice,
    active: np.ndarray,
    missing: MissingPolicy,
) -> None:
    """
    按缺测策略就地填充或拒绝共同时间窗口内的缺测值。

    先找出有效序列（active）在 window 内存在缺测的行，没有则直接返回。"error" 策略抛
    SeriesError；"linear" 策略用 np.interp 线性插值，若窗口边界缺测，则从原始 source 重新
    取时间偏移与整段数值，以便借用共同范围外的有效值（频谱计算仍只使用共同范围）；降序
    时间轴先取反偏移再插值。结果直接写入 rows，不返回新数组；"drop" 策略不在此处理。

    Args:
        rows (np.ndarray): 形状为 (序列数, 共同窗口样本数) 的可写数组，填充结果就地写回。
        offsets (np.ndarray): 共同窗口内的时间偏移。
        source (xr.DataArray): 裁剪前的原始数据，用于边界缺测时提供范围外有效值。
        finite (np.ndarray): 原始数据逐点的有限值布尔标记，形状为 (序列数, 原始样本数)。
        window (slice): 共同有效范围在原始时间轴上的切片。
        active (np.ndarray): 每条序列是否存在有效样本的布尔数组。
        missing (MissingPolicy): 缺测处理策略，"error" 或 "linear"。

    Returns:
        None: 无返回值。
    """
    present = finite[:, window]
    needs_fill = np.flatnonzero(active & ~present.all(axis=1))
    if not needs_fill.size:
        return
    if missing == "error":
        raise SeriesError("MISSING_SERIES_VALUES", "序列含缺测值，请选择处理策略。")

    # 逐点分析的共同边界可能是某条较长序列的内部缺测。
    # 插值可借用共同范围外的有效值，频谱计算仍只使用共同范围。
    if (~present[needs_fill, 0] | ~present[needs_fill, -1]).any():
        source_offsets, _ = _ordered_offsets(source[source.dims[-1]])
        source_rows = source.values.reshape(-1, source_offsets.size)
        offsets = source_offsets[window]
    else:
        source_offsets, source_rows, finite = offsets, rows, present

    if source_offsets[-1] < source_offsets[0]:
        source_offsets, offsets = -source_offsets, -offsets
    for index in needs_fill:
        valid = finite[index]
        gaps = ~present[index]
        rows[index, gaps] = np.interp(
            offsets[gaps], source_offsets[valid], source_rows[index, valid]
        )


def prepare_series(
    data: xr.DataArray,
    *,
    missing: MissingPolicy,
    regular: bool,
    min_samples: int = MIN_SAMPLES,
    center: bool = True,
) -> Series:
    """
    把已切片数据整理成去均值、可等间隔分析的 Series。

    以最后一维为时间维并检查最少样本数；"drop" 仅允许一维且非 regular 的情形。用有限值
    掩膜标记有效序列，取所有非空序列有效首尾范围的交集作为共同窗口，再计算时间偏移与
    单位；"drop" 时按有效时间点筛选并复查样本数。由相邻偏移的中位数判定等间隔，regular
    为真却不等间隔时抛错，dt 记中位数或 None。缺测交由 _fill_gaps 处理，无效序列置 nan；
    降序轴整体翻转、偏移归零，再逐行去掉首值并去均值，方差非正或非有限的行置 nan，
    全部不可用时抛 SeriesError。异常还可能为 INSUFFICIENT_SAMPLES、
    INVALID_MISSING_POLICY、IRREGULAR_SAMPLING 或 INVALID_TIME_COORDINATE。

    Args:
        data (xr.DataArray): 时间维在最后一维的输入数据。
        missing (MissingPolicy): "error"、"linear" 或 "drop" 缺测策略。
        regular (bool): 是否要求等间隔采样。
        min_samples (int): 允许的最少时间样本数，默认 MIN_SAMPLES。
        center (bool): 是否去均值并筛除零方差序列。分解算法可保留原始水平。

    Returns:
        Series: 规范化数值、从零开始的时间偏移、时间单位与采样间隔（非等间隔为 None）。
    """
    time_dim = data.dims[-1]
    count = data.sizes[time_dim]
    if count < min_samples:
        raise SeriesError(
            "INSUFFICIENT_SAMPLES", f"分析至少需要 {min_samples} 个时间样本。"
        )
    if missing == "drop" and (regular or data.ndim != 1):
        raise SeriesError(
            "INVALID_MISSING_POLICY", "仅一维 REDFIT 支持丢弃缺测时间点。"
        )

    source = data
    finite = np.isfinite(data.values).reshape(-1, count)
    active = finite.any(axis=1)
    if not active.any():
        raise SeriesError("NO_USABLE_SERIES", "所选数据没有有效的时间样本。")

    # 逐点功率谱的各位置共享频率网格，取各非空序列有效首尾范围的交集。
    start = int(finite.argmax(axis=1)[active].max())
    stop = count - int(finite[:, ::-1].argmax(axis=1)[active].max())
    if stop - start < min_samples:
        raise SeriesError(
            "INSUFFICIENT_SAMPLES", f"裁掉首尾缺测后，分析至少需要 {min_samples} 个时间样本。"
        )
    window = slice(start, stop)
    data = data.isel({time_dim: window})
    offsets, time_unit = _ordered_offsets(data[time_dim])
    if missing == "drop":
        valid = finite[0, window]
        data, offsets = data.isel({time_dim: valid}), offsets[valid]
        if offsets.size < min_samples:
            raise SeriesError(
                "INSUFFICIENT_SAMPLES", f"分析至少需要 {min_samples} 个有效样本。"
            )

    steps = np.abs(np.diff(offsets))
    median = float(np.median(steps))
    dt = median if np.allclose(steps, median, rtol=1e-6, atol=0) else None
    if regular and dt is None:
        raise SeriesError("IRREGULAR_SAMPLING", "所选方法需要等间隔采样。")

    values = np.array(data.values, dtype=np.float64, order="C", copy=True)
    rows = values.reshape(-1, values.shape[-1])
    if missing != "drop":
        _fill_gaps(rows, offsets, source, finite, window, active, missing)
    rows[~active] = np.nan

    if offsets[-1] < offsets[0]:
        data = data.isel({time_dim: slice(None, None, -1)})
        offsets, values, rows = offsets[::-1], values[..., ::-1], rows[:, ::-1]
    offsets = offsets - offsets[0]
    if not center:
        return Series(data.copy(data=values), offsets, time_unit, dt)

    # 先去掉首值再去均值，常数序列精确为零，且保留小幅波动。
    rows -= rows[:, :1].copy()
    rows -= rows.mean(axis=-1, keepdims=True)
    variance = np.mean(rows**2, axis=-1)
    usable = np.isfinite(variance) & (variance > 0)
    if not usable.any():
        raise SeriesError("NO_USABLE_SERIES", "所选数据没有方差为正的有效序列。")
    rows[~usable] = np.nan
    return Series(data.copy(data=values), offsets, time_unit, dt)


def raw_series(data: xr.DataArray) -> Series:
    """
    保留原始数值与缺测的序列，供描述统计等不需要去均值/插值的分析使用。

    以最后一维为时间维，调用 _ordered_offsets 得到偏移和时间单位，按相邻偏移的中位数判断
    等间隔并给出 dt；降序时间轴翻转后把偏移归零。不做去均值、插值、缺测剔除或方差筛选，
    时间轴不合法（非有限、非单调或类型不支持）时抛 SeriesError。

    Args:
        data (xr.DataArray): 时间维在最后一维的原始数据。

    Returns:
        Series: 含原始数据、归一化时间偏移、时间单位与采样间隔（非等间隔为 None）的序列。
    """
    time_dim = data.dims[-1]
    offsets, time_unit = _ordered_offsets(data[time_dim])
    steps = np.abs(np.diff(offsets))
    median = float(np.median(steps)) if steps.size else None
    dt = median if median is not None and np.allclose(steps, median, rtol=1e-6, atol=0) else None
    if offsets[-1] < offsets[0]:
        data = data.isel({time_dim: slice(None, None, -1)})
        offsets = offsets[::-1]
    offsets = offsets - offsets[0]
    return Series(data, offsets, time_unit, dt)
