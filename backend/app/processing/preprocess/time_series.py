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
        """
        校验标准化方法的分位点与取值范围约束。

        作为 Pydantic 后置校验器，minmax 方法要求 feature_range 下限小于上限，
        robust 方法要求 q_low 小于 q_high，违反时抛出 ValueError；其他方法不检查。

        Args:
            无。

        Returns:
            StandardizeParams: 校验通过后的当前模型实例。
        """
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
        """
        校验滤波周期、采样频率与窗口长度的相容性。

        作为后置校验器，带通需两个严格递增的周期，低通/高通只需一个；按 butter 的
        采样频率或 lanczos 的单位采样频率检查截止频率低于奈奎斯特频率，且 Lanczos
        窗口长度须为奇数，违反时抛出 ValueError。

        Args:
            无。

        Returns:
            FilterParams: 校验通过后的当前模型实例。
        """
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
    """
    沿指定维度拟合并扣除多项式趋势。

    先确认维度存在且阶数小于样本数，再用 data.polyfit 求各点系数、xr.polyval
    在坐标上重建趋势并从原数据中减去；坐标无法用于拟合时把相关异常转为参数无效
    错误，最后经 finish 恢复名称与属性。

    Args:
        data (xr.DataArray): 待去趋势的输入数据。
        args (DetrendParams): 指定维度与多项式阶数的参数。

    Returns:
        xr.DataArray: 扣除拟合趋势后的残差数据。
    """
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
    """
    按日期时间周期分组扣除季节循环。

    要求指定维度为日期时间坐标，再以 dim.cycle（如 time.month）分组求各组平均值，
    从分组数据中减去该气候态得到距平；分组无效时把相关异常转为参数无效错误，
    结果经 finish 恢复名称与属性。

    Args:
        data (xr.DataArray): 待去除季节循环的输入数据。
        args (DeseasonalizeParams): 指定日期维度与分组周期的参数。

    Returns:
        xr.DataArray: 与输入同形状的去除季节循环后的数据。
    """
    require_datetime(data, args.dim)
    try:
        grouping = data.groupby(f"{args.dim}.{args.cycle}")
        climatology = grouping.mean(dim=args.dim)
    except (AttributeError, KeyError, ValueError) as exc:
        raise invalid_params("无法按指定周期分组。", dim=args.dim, cycle=args.cycle) from exc
    return finish(grouping - climatology, data)


def standardize(data: xr.DataArray, args: StandardizeParams) -> xr.DataArray:
    """
    按指定方法沿维度对时间序列做标准化或归一化。

    先确认维度存在，zscore 方法还要求 ddof 小于样本数；随后按 method 分派到
    EasyClimate 的 zscore、minmax、robust 或减均值函数，分别使用对应参数，最后
    经 finish 恢复名称与属性并把单位标为无量纲 1。

    Args:
        data (xr.DataArray): 待标准化的输入数据。
        args (StandardizeParams): 方法、维度与各方法专属参数（如 ddof、分位点、目标范围）。

    Returns:
        xr.DataArray: 标准化后的数据，units 属性为 1。
    """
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
    """
    按指定通带类型执行巴特沃斯滤波。

    根据阶数与通带类型计算所需最少样本数，不足时提前报错；把周期按采样频率换算为
    以采样步为单位的值后，分派到 EasyClimate 的低通、高通或带通函数（采样频率固定
    为 1）。底层抛出的 ValueError 会转为带样本数信息的参数无效错误。

    Args:
        data (xr.DataArray): 待滤波的输入数据。
        args (FilterParams): 通带类型、周期、采样频率、阶数与维度等参数。

    Returns:
        xr.DataArray: 巴特沃斯滤波结果，尚未恢复名称与属性。
    """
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
    """
    按指定方法对时间序列执行滤波。

    确认维度存在后，butter 方法交给 _butterworth 并立即恢复名称与属性；其余按
    Lanczos 处理，先检查窗口长度不超过样本数，再把周期统一为标量或列表并分派到
    低通、高通或带通函数，最后经 finish 恢复名称与属性。

    Args:
        data (xr.DataArray): 待滤波的输入数据。
        args (FilterParams): 滤波方法、通带类型、周期、窗口长度、阶数与维度等参数。

    Returns:
        xr.DataArray: 滤波后的数据。
    """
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
    """
    沿指定维度做滑动窗口平均。

    确认维度存在且窗口不超过样本数后，用 rolling 按给定窗口与 center 设置求均值，
    再经 finish 恢复名称与属性；窗口两端不足窗口长度的位置由 xarray 置为缺测。

    Args:
        data (xr.DataArray): 待平滑的输入数据。
        args (SmoothParams): 指定维度、窗口大小及是否居中对齐的参数。

    Returns:
        xr.DataArray: 滑动平均后的数据。
    """
    require_dim(data, args.dim)
    if args.window > data.sizes[args.dim]:
        raise invalid_params("平滑窗口不能超过样本数。", dim=args.dim)
    result = data.rolling({args.dim: args.window}, center=args.center).mean()
    return finish(result, data)


def _interpolation_positions(data: xr.DataArray, dim: str, step: float) -> np.ndarray:
    """
    计算插值位置，确保坐标按指定步长对齐。

    校验坐标是一维有限、严格递增的数值，再以首坐标为基准除以步长并四舍五入得到
    各样本的网格位置；整数坐标超出浮点可表示精度时报错，浮点坐标按 dtype 精度
    设置容差以容许舍入误差。任何样本无法对齐或位置不严格递增时抛出参数无效错误，
    因此每个样本都对应唯一的网格位置。

    Args:
        data (xr.DataArray): 输入数据。
        dim (str): 插值维度。
        step (float): 坐标步长。

    Returns:
        np.ndarray: 各样本对应的浮点网格位置数组。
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
    """
    估算缺失值插值的输出值数与计算规模。

    确认维度存在；未指定 coordinate_step 时输出与工作规模都取当前数据值数，
    指定时按网格位置末值加一得到目标轴长度，乘其他维度规模得到输出规模，并取
    目标轴长度与输出规模的较大者作为工作规模。供管线在执行前检查规模上限。

    Args:
        data (xr.DataArray): 待插值的输入数据。
        args (InterpParams): 插值维度、方法与可选坐标步长等参数。

    Returns:
        tuple[int, int]: 依次为预计输出值数和计算规模。
    """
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

    由网格位置确定目标轴长度，样本已占满各位置时原样返回；否则按首坐标与步长生成
    完整网格，整数坐标且步长为整数时保持整数 dtype，并把原有坐标值写回对应位置，
    避免 reindex 的标签匹配受重新计算的舍入误差影响。若网格不再有限或严格递增，
    抛出参数无效错误；最后通过 reindex 在缺失位置填入缺测值。

    Args:
        data (xr.DataArray): 输入数据。
        dim (str): 插值维度。
        step (float): 坐标步长。

    Returns:
        xr.DataArray: 补齐坐标后的数据，缺失位置为缺测值。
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
    """
    按指定方法沿维度插值填补缺失值。

    确认维度存在；指定 coordinate_step 时先补齐插值轴，再用 interpolate_na 沿该维度
    按所选方法（线性、最近、三次或二次）填补缺测。底层 ValueError 会转成参数无效
    错误，最后经 finish 以原数据恢复名称与属性。

    Args:
        data (xr.DataArray): 待插值的输入数据。
        args (InterpParams): 插值维度、方法与可选坐标步长等参数。

    Returns:
        xr.DataArray: 填补缺测值后的数据。
    """
    require_dim(data, args.dim)
    source = data
    if args.coordinate_step is not None:
        source = _complete_interpolation_axis(data, args.dim, args.coordinate_step)
    try:
        result = source.interpolate_na(dim=args.dim, method=args.method)
    except ValueError as exc:
        raise invalid_params("坐标或有效样本不足以执行指定插值。", dim=args.dim) from exc
    return finish(result, data)
