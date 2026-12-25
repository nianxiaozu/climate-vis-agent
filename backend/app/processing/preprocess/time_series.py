"""沿指定维度执行时间序列预处理。"""

from typing import Annotated, Literal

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


def interp(data: xr.DataArray, args: InterpParams) -> xr.DataArray:
    require_dim(data, args.dim)
    try:
        result = data.interpolate_na(dim=args.dim, method=args.method)
    except ValueError as exc:
        raise invalid_params("坐标或有效样本不足以执行指定插值。", dim=args.dim) from exc
    return finish(result, data)
