"""沿指定维度执行时间序列预处理。"""

from math import prod
from typing import Annotated, Literal

import numpy as np
import xarray as xr
from pydantic import Field, model_validator

from app.processing.preprocess.base import (
    Params,
    finish,
    invalid_params,
    require_datetime,
    require_dim,
)


class DetrendParams(Params):
    dim: str
    order: int = Field(default=1, ge=0)


class DeseasonalizeParams(Params):
    dim: str
    cycle: str = Field(default="month", min_length=1)


class StandardizeParams(Params):
    method: Literal["zscore", "minmax", "robust", "mean"] = "zscore"
    dim: str = "time"
    ddof: int = Field(default=1, ge=0)
    feature_range: tuple[float, float] = (0.0, 1.0)
    q_low: float = Field(default=0.25, ge=0.0, le=1.0)
    q_high: float = Field(default=0.75, ge=0.0, le=1.0)
    freq: Literal["monthly", "seasonly", "yearly"] = "monthly"

    @model_validator(mode="after")
    def check_bounds(self) -> "StandardizeParams":
        if self.method == "minmax" and self.feature_range[0] >= self.feature_range[1]:
            raise ValueError("feature_range 的下限须小于上限")
        if self.method == "robust" and self.q_low >= self.q_high:
            raise ValueError("q_low 须小于 q_high")
        return self


Period = Annotated[float, Field(gt=0)]


class FilterParams(Params):
    method: Literal["butter", "lanczos"] = "butter"
    pass_type: Literal["low", "high", "band"] = "low"
    dim: str = "time"
    period: Period | tuple[Period, Period]
    sampling_frequency: float = Field(default=1.0, gt=0)
    order: int = Field(default=3, ge=1)
    window_length: int = Field(default=21, ge=3)

    @model_validator(mode="after")
    def check_filter(self) -> "FilterParams":
        periods = self.period if isinstance(self.period, tuple) else (self.period,)
        if self.pass_type == "band":
            if len(periods) != 2 or periods[0] >= periods[-1]:
                raise ValueError("带通滤波需要严格递增的两个周期")
        elif len(periods) != 1:
            raise ValueError("低通和高通滤波需要单个周期")

        # Butterworth 的采样频率与周期使用相同时间单位。Lanczos 的周期按采样步计。
        frequency = self.sampling_frequency if self.method == "butter" else 1.0
        if 1 / min(periods) >= frequency / 2:
            raise ValueError("截止频率须低于奈奎斯特频率")
        if self.method == "lanczos" and self.window_length % 2 == 0:
            raise ValueError("Lanczos 窗口长度须为奇数")
        return self


class SmoothParams(Params):
    dim: str = "time"
    window: int = Field(ge=1)
    center: bool = True


class InterpParams(Params):
    dim: str = "time"
    method: Literal["linear", "nearest", "cubic", "quadratic"] = "linear"
    coordinate_step: float | None = Field(default=None, gt=0)


def detrend(data: xr.DataArray, args: DetrendParams) -> xr.DataArray:
    require_dim(data, args.dim)
    if args.order >= data.sizes[args.dim]:
        raise invalid_params("去趋势的阶数须小于该维度的样本数。", dim=args.dim)
    try:
        coefficients = data.polyfit(dim=args.dim, deg=args.order).polyfit_coefficients
        trend = xr.polyval(data[args.dim], coefficients)
    except (TypeError, ValueError) as exc:
        raise invalid_params("该坐标无法用于多项式拟合。", dim=args.dim) from exc
    return finish(data - trend, data)


def deseasonalize(data: xr.DataArray, args: DeseasonalizeParams) -> xr.DataArray:
    require_datetime(data, args.dim)
    try:
        grouping = data.groupby(f"{args.dim}.{args.cycle}")
        climatology = grouping.mean(dim=args.dim)
    except (AttributeError, KeyError, ValueError) as exc:
        raise invalid_params("无法按指定周期分组。", dim=args.dim, cycle=args.cycle) from exc
    return finish(grouping - climatology, data)


def standardize(data: xr.DataArray, args: StandardizeParams) -> xr.DataArray:
    require_dim(data, args.dim)
    if args.method == "zscore" and args.ddof >= data.sizes[args.dim]:
        raise invalid_params("ddof 须小于该维度的样本数。", dim=args.dim)

    from easyclimate.core.normalized import (
        timeseries_normalize_mean,
        timeseries_normalize_minmax,
        timeseries_normalize_robust,
        timeseries_normalize_zscore,
    )

    if args.method == "zscore":
        result = timeseries_normalize_zscore(data, dim=args.dim, ddof=args.ddof)
    elif args.method == "minmax":
        result = timeseries_normalize_minmax(data, dim=args.dim, feature_range=args.feature_range)
    elif args.method == "robust":
        result = timeseries_normalize_robust(
            data, dim=args.dim, q_low=args.q_low, q_high=args.q_high
        )
    else:
        result = timeseries_normalize_mean(data, dim=args.dim)
    return finish(result, data, units="1")


def _butterworth(data: xr.DataArray, args: FilterParams) -> xr.DataArray:
    sample_count = data.sizes[args.dim]
    poles = args.order * (2 if args.pass_type == "band" else 1)
    min_samples = 3 * (poles + 1) + 1
    if sample_count < min_samples:
        raise invalid_params(
            "样本数不足以执行该阶数的巴特沃斯滤波。",
            dim=args.dim,
            min_samples=min_samples,
        )

    from easyclimate.filter.butter_filter import (
        calc_butter_bandpass,
        calc_butter_highpass,
        calc_butter_lowpass,
    )

    filters = {
        "low": calc_butter_lowpass,
        "high": calc_butter_highpass,
        "band": calc_butter_bandpass,
    }
    # 以采样步为时间单位调用 EasyClimate，采样频率为 1，周期为原周期乘采样频率。
    period = args.period
    period_steps = (
        [value * args.sampling_frequency for value in period]
        if isinstance(period, tuple)
        else period * args.sampling_frequency
    )
    try:
        return filters[args.pass_type](data, 1, period_steps, N=args.order, dim=args.dim)
    except ValueError as exc:
        raise invalid_params(
            "无法执行巴特沃斯滤波，请检查样本数、阶数和截止周期。",
            dim=args.dim,
            sample_count=sample_count,
        ) from exc


def filter_data(data: xr.DataArray, args: FilterParams) -> xr.DataArray:
    require_dim(data, args.dim)
    if args.method == "butter":
        return finish(_butterworth(data, args), data)
    if args.window_length > data.sizes[args.dim]:
        raise invalid_params("Lanczos 窗口长度不能超过样本数。", dim=args.dim)

    from easyclimate.filter.lanczos_filter import (
        calc_lanczos_bandpass,
        calc_lanczos_highpass,
        calc_lanczos_lowpass,
    )

    filters = {
        "low": calc_lanczos_lowpass,
        "high": calc_lanczos_highpass,
        "band": calc_lanczos_bandpass,
    }
    period = list(args.period) if isinstance(args.period, tuple) else args.period
    result = filters[args.pass_type](data, args.window_length, period, dim=args.dim)
    return finish(result, data)


def smooth(data: xr.DataArray, args: SmoothParams) -> xr.DataArray:
    require_dim(data, args.dim)
    if args.window > data.sizes[args.dim]:
        raise invalid_params("平滑窗口不能超过样本数。", dim=args.dim)
    result = data.rolling({args.dim: args.window}, center=args.center).mean()
    return finish(result, data)


def _interpolation_positions(data: xr.DataArray, dim: str, step: float) -> np.ndarray:
    """
    计算插值位置，确保坐标按指定步长对齐。

    Args:
        data (xr.DataArray): 输入数据。
        dim (str): 插值维度。
        step (float): 坐标步长。

    Returns:
        np.ndarray: 插值位置数组。
    """
    coord = data.coords.get(dim)
    if coord is None or coord.dims != (dim,) or coord.dtype.kind not in "iuf":
        raise invalid_params("补齐坐标需要一维数值坐标。", dim=dim)
    values = coord.values
    if not values.size or not np.isfinite(values).all() or np.any(values[1:] <= values[:-1]):
        raise invalid_params("补齐坐标需要有限且严格递增的坐标。", dim=dim)

    points = values.astype(np.float64)
    precision = np.finfo(values.dtype if values.dtype.kind == "f" else np.float64).eps
    with np.errstate(over="ignore", invalid="ignore"):
        if values.dtype.kind in "iu" and not np.array_equal(points.astype(values.dtype), values):
            raise invalid_params("坐标超出了插值可表示的精度。", dim=dim)
        offsets = (points - points[0]) / step
        positions = np.rint(offsets)
        # 容许坐标的浮点舍入误差，同时保持每个样本的网格位置唯一。
        tolerance = np.clip(2 * precision * np.maximum(np.abs(points), abs(points[0])) / step, 1e-8, 0.01)
        aligned = np.abs(offsets - positions) <= tolerance
    if not aligned.all() or np.any(positions[1:] <= positions[:-1]):
        raise invalid_params("坐标无法按指定步长对齐，请检查步长与采样间隔。", dim=dim)
    return positions


def interp_size(data: xr.DataArray, args: InterpParams) -> tuple[int, int]:
    require_dim(data, args.dim)
    if args.coordinate_step is None:
        return data.size, data.size
    positions = _interpolation_positions(data, args.dim, args.coordinate_step)
    count = int(positions[-1]) + 1
    output = count * prod(size for dim, size in data.sizes.items() if dim != args.dim)
    return output, max(count, output)


def _complete_interpolation_axis(data: xr.DataArray, dim: str, step: float) -> xr.DataArray:
    """
    补齐插值轴，确保坐标按指定步长对齐。
    
    该函数会补齐插值轴，使得坐标按指定步长对齐，确保插值操作的准确性。
    Args:
        data (xr.DataArray): 输入数据。
        dim (str): 插值维度。
        step (float): 坐标步长。

    Returns:
        xr.DataArray: 补齐后的数据。
    """
    positions = _interpolation_positions(data, dim, step)
    count = int(positions[-1]) + 1
    if count == positions.size:
        return data

    values = data.coords[dim].values
    grid = float(values[0]) + np.arange(count, dtype=np.float64) * step
    if values.dtype.kind in "iu" and step.is_integer():
        grid = grid.astype(values.dtype)
    # reindex 通过精确的坐标标签匹配，原有坐标不能被重新计算后产生的舍入误差替换。
    grid[positions.astype(np.intp)] = values
    if not np.isfinite(grid).all() or np.any(grid[1:] <= grid[:-1]):
        raise invalid_params("指定步长超出了坐标可表示的精度。", dim=dim)
    return data.reindex({dim: grid})


def interp(data: xr.DataArray, args: InterpParams) -> xr.DataArray:
    require_dim(data, args.dim)
    source = data
    if args.coordinate_step is not None:
        source = _complete_interpolation_axis(data, args.dim, args.coordinate_step)
    try:
        result = source.interpolate_na(dim=args.dim, method=args.method)
    except ValueError as exc:
        raise invalid_params("坐标或有效样本不足以执行指定插值。", dim=args.dim) from exc
    return finish(result, data)
