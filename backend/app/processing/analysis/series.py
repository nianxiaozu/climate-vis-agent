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
        return self.data.values

    @property
    def time(self) -> xr.DataArray:
        return self.data.coords[self.data.dims[-1]]


def select_series(
    data: xr.DataArray, time_dim: str, reduce_dims: tuple[str, ...]
) -> xr.DataArray:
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
    """稳定的月内位置（含月末）按日历月计，其他日期用实际经过的天。"""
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
) -> Series:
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
    """保留原始数值与缺测的序列，供描述统计等不需要去均值/插值的分析使用。"""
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
