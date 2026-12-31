"""空间场预处理。逐点时间序列运算复用 time_series 中的算子。"""

from math import isfinite, prod
from typing import Annotated, Literal

import numpy as np
import xarray as xr
from pydantic import Field, model_validator

from app.processing.preprocess.base import Params, finish, invalid_params, require_dim
from app.processing.selection import ResolvedSelection


class SpatialParams(Params):
    lat_dim: str = "lat"
    lon_dim: str = "lon"

    @model_validator(mode="after")
    def check_axes(self) -> "SpatialParams":
        """
        校验经纬度维度名互不相同。

        作为 Pydantic 模型后置校验器运行，两个维度名相同时抛出 ValueError，
        否则原样返回模型实例供后续验证链使用。

        Args:
            无。

        Returns:
            SpatialParams: 校验通过后的当前模型实例。
        """
        if self.lat_dim == self.lon_dim:
            raise ValueError("纬度和经度须使用不同的维度")
        return self

    @property
    def axes(self) -> tuple[str, str]:
        """
        取得经纬度维度名组成的二元组。

        以属性形式暴露参数模型中的两个轴名，供加权归约、重网格和空间平滑等算子
        统一按顺序使用。

        Args:
            无。

        Returns:
            tuple[str, str]: 依次为纬度维度名和经度维度名。
        """
        return self.lat_dim, self.lon_dim


class DimParams(Params):
    """沿单个维度的归约或距平参数。"""

    dim: str = "time"


Latitude = Annotated[float, Field(ge=-90, le=90)]


class RegridParams(SpatialParams):
    method: Literal["linear", "nearest", "cubic", "conservative"] = "linear"
    target_lat: list[Latitude] = Field(min_length=1)
    target_lon: list[float] = Field(min_length=1)

    @model_validator(mode="after")
    def check_target(self) -> "RegridParams":
        """
        校验重网格目标坐标与方法约束。

        作为后置校验器检查目标纬度、经度列表内是否有重复坐标，并在保守重网格时
        要求两个目标轴各至少有两个坐标；违反约束时抛出 ValueError。

        Args:
            无。

        Returns:
            RegridParams: 校验通过后的当前模型实例。
        """
        if any(len(set(axis)) != len(axis) for axis in (self.target_lat, self.target_lon)):
            raise ValueError("目标网格坐标不能重复")
        if self.method == "conservative" and min(len(self.target_lat), len(self.target_lon)) < 2:
            raise ValueError("保守重网格要求目标经纬度各至少有两个坐标")
        return self


class SpatialSmoothParams(SpatialParams):
    method: Literal["gaussian", "rectangular", "5or9"] = "gaussian"
    n: int = Field(default_factory=lambda data: 5 if data["method"] == "5or9" else 3, ge=1)
    times: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def check_window(self) -> "SpatialSmoothParams":
        """
        校验 5 点或 9 点平滑的窗口参数。

        作为后置校验器，仅在 method 为 5or9 时要求 n 取 5 或 9，其他平滑方法
        不受此限制；不满足时抛出 ValueError。

        Args:
            无。

        Returns:
            SpatialSmoothParams: 校验通过后的当前模型实例。
        """
        if self.method == "5or9" and self.n not in (5, 9):
            raise ValueError("5 点或 9 点平滑的 n 须为 5 或 9")
        return self


class MaskParams(SpatialParams):
    lon1: float
    lon2: float
    lat1: Latitude
    lat2: Latitude


def _coordinate(data: xr.DataArray, dim: str) -> xr.DataArray:
    """
    取得并校验指定维度上的一维数值坐标。

    先要求维度存在，再检查该维度是否具备真实坐标、坐标是否仅依赖自身维度、
    dtype 是否为整数或浮点以及所有取值是否有限；任一条件不满足都抛出参数无效错误
    并带上维度名。空间权重和重网格等算子通过它获取可信的经纬度坐标。

    Args:
        data (xr.DataArray): 输入数据。
        dim (str): 需要读取坐标的维度名。

    Returns:
        xr.DataArray: 该维度上的一维有限数值坐标。
    """
    require_dim(data, dim)
    if dim not in data.coords:
        raise invalid_params("该操作需要真实的经纬度坐标。", dim=dim)
    coord = data.coords[dim]
    if coord.dims != (dim,) or coord.dtype.kind not in "iuf" or not np.isfinite(coord).all().item():
        raise invalid_params("经纬度坐标须是一维有限数值。", dim=dim)
    return coord


def _area_weights(data: xr.DataArray, args: SpatialParams) -> xr.DataArray:
    """
    按纬度余弦生成等间距网格的面积权重。

    读取纬度坐标后校验其落在 -90° 到 90° 之间，并额外要求经度维度存在；返回
    cos(lat) 形式的权重，供 xarray 的加权归约使用，不做额外归一化。

    Args:
        data (xr.DataArray): 输入数据，需带有经纬度维度与真实纬度坐标。
        args (SpatialParams): 指定纬度与经度维度名的空间参数。

    Returns:
        xr.DataArray: 与纬度坐标同形的一维余弦权重。
    """
    lat = _coordinate(data, args.lat_dim)
    require_dim(data, args.lon_dim)
    if ((lat < -90) | (lat > 90)).any().item():
        raise invalid_params("纬度须在 -90° 到 90° 之间。", dim=args.lat_dim)
    return np.cos(np.deg2rad(lat))


def weighted_mean(data: xr.DataArray, args: SpatialParams) -> xr.DataArray:
    """
    在规则等间距经纬度网格上计算 cos(lat) 加权的空间平均。

    使用纬度余弦权重对 args.axes 指定的两个维度一次性归约，缺测值交由 xarray 的
    加权平均按权重处理，结果经 finish 恢复变量名与来源属性。

    Args:
        data (xr.DataArray): 待归约的输入数据。
        args (SpatialParams): 指定纬度与经度维度名的空间参数。

    Returns:
        xr.DataArray: 沿经纬度加权平均后的数据。
    """
    return finish(data.weighted(_area_weights(data, args)).mean(dim=args.axes), data)


def weighted_std(data: xr.DataArray, args: SpatialParams) -> xr.DataArray:
    """
    在规则等间距经纬度网格上计算 cos(lat) 加权的空间标准差。

    使用纬度余弦权重对 args.axes 指定的两个维度一次性求标准差，缺测值交由 xarray
    的加权归约按权重处理，结果经 finish 恢复变量名与来源属性。

    Args:
        data (xr.DataArray): 待归约的输入数据。
        args (SpatialParams): 指定纬度与经度维度名的空间参数。

    Returns:
        xr.DataArray: 沿经纬度加权求标准差后的数据。
    """
    return finish(data.weighted(_area_weights(data, args)).std(dim=args.axes), data)


def std_field(data: xr.DataArray, args: DimParams) -> xr.DataArray:
    """
    计算指定维度上的标准差场。

    先确认维度存在，再用 xarray 的 std 沿该维度归约（默认样本自由度为 0），
    其余维度逐点保留，最后经 finish 恢复变量名与来源属性。分析服务用它沿时间轴
    生成每个格点的标准差场。

    Args:
        data (xr.DataArray): 待归约的输入数据。
        args (DimParams): 指定归约维度名的参数。

    Returns:
        xr.DataArray: 沿指定维度求标准差后的数据。
    """
    require_dim(data, args.dim)
    return finish(data.std(dim=args.dim), data)


def anomaly(data: xr.DataArray, args: DimParams) -> xr.DataArray:
    """
    计算数据相对指定维度平均值的距平。

    先确认维度存在，再沿该维度求均值并从原数据中逐点减去，得到每个位置的偏差；
    结果经 finish 恢复变量名与来源属性。

    Args:
        data (xr.DataArray): 待计算距平的输入数据。
        args (DimParams): 指定求均值并扣除的维度名参数。

    Returns:
        xr.DataArray: 与输入同形状的距平数据。
    """
    require_dim(data, args.dim)
    return finish(data - data.mean(dim=args.dim), data)


def regrid_size(data: xr.DataArray, args: RegridParams) -> tuple[int, int]:
    """
    估算重网格的输出值数与中间计算规模。

    确认两个空间轴存在后，用非空间维度规模乘目标网格点数得到输出规模；工作规模
    取输出规模与两个方向一维插值中间网格规模的较大者，保守重网格再累加两个方向
    的权重规模。供管线在执行前检查规模上限与最终输出限制。

    Args:
        data (xr.DataArray): 待重网格的输入数据。
        args (RegridParams): 插值方法、目标经纬度及空间维度名等参数。

    Returns:
        tuple[int, int]: 依次为预计输出值数和中间计算规模。
    """
    for dim in args.axes:
        require_dim(data, dim)
    other = prod(size for dim, size in data.sizes.items() if dim not in args.axes)
    src_lat, src_lon = (data.sizes[dim] for dim in args.axes)
    dst_lat, dst_lon = len(args.target_lat), len(args.target_lon)
    output = other * dst_lat * dst_lon
    work = max(output, other * max(src_lat * dst_lon, dst_lat * src_lon))
    if args.method == "conservative":
        work += src_lat * dst_lat + src_lon * dst_lon
    return output, work


def regrid(data: xr.DataArray, args: RegridParams) -> xr.DataArray:
    """
    在源网格的经度区间内插值，按请求顺序返回原始目标坐标。

    先校验源坐标互异且数量满足所选方法的最低要求，再把落在源经度区间外的目标
    经度折算到最近的等价经度，区间外仍按缺测处理；随后按 method 选择保守重网格
    或 xarray 插值，最后把经度坐标还原为请求值并恢复变量名与属性。算法抛出的
    ValueError 会被转成参数无效错误。

    Args:
        data (xr.DataArray): 待重网格的输入数据。
        args (RegridParams): 插值方法、目标经纬度及空间维度名等参数。

    Returns:
        xr.DataArray: 位于目标网格、经度坐标保持请求顺序与取值的数据。
    """
    lat, lon = (_coordinate(data, dim) for dim in args.axes)
    min_points = {"nearest": 1, "linear": 2, "cubic": 4, "conservative": 2}[args.method]
    for axis in (lat, lon):
        if np.unique(axis).size != axis.size or axis.size < min_points:
            raise invalid_params(
                "重网格的源轴需要足够多且互异的坐标。",
                dim=str(axis.name),
                min_samples=min_points,
            )

    requested_lon = np.asarray(args.target_lon)
    low, high = lon.min().item(), lon.max().item()
    center = (low + high) / 2
    # 将异于源网格表示法的目标经度移到最近的等价经度。区域外仍按缺测处理。
    target_lon = np.where(
        (requested_lon >= low) & (requested_lon <= high),
        requested_lon,
        requested_lon - 360 * np.round((requested_lon - center) / 360),
    )
    if np.unique(target_lon).size != target_lon.size:
        raise invalid_params("目标经度存在等价的重复坐标。", dim=args.lon_dim)

    target = {args.lat_dim: args.target_lat, args.lon_dim: target_lon}
    try:
        if args.method == "conservative":
            from xarray_regrid import Regridder

            grid = xr.Dataset(coords=target).sortby(list(args.axes))
            result = Regridder(data).conservative(grid, latitude_coord=args.lat_dim, time_dim=None)
            result = result.sel(target)
        else:
            result = data.interp(target, method=args.method)
    except ValueError as exc:
        raise invalid_params("参数或网格不满足所选重网格算法的要求。") from exc
    result = result.assign_coords({args.lon_dim: (args.lon_dim, requested_lon, lon.attrs)})
    return finish(result, data)


def spatial_smooth(data: xr.DataArray, args: SpatialSmoothParams) -> xr.DataArray:
    """
    按选定方法对空间场做平滑。

    确认经纬度维度存在后，延迟导入 EasyClimate 的平滑函数；gaussian 使用窗口 n，
    rectangular 使用 n 作为矩形尺寸并执行 times 次，其他方法（5or9）使用 n 与 times
    调用 5 点或 9 点平滑，最后经 finish 恢复变量名与来源属性。

    Args:
        data (xr.DataArray): 待平滑的输入数据。
        args (SpatialSmoothParams): 平滑方法、窗口参数、重复次数及空间维度名。

    Returns:
        xr.DataArray: 空间平滑后的数据。
    """
    for dim in args.axes:
        require_dim(data, dim)

    from easyclimate.filter.smooth import (
        calc_spatial_smooth_5or9_point,
        calc_spatial_smooth_gaussian,
        calc_spatial_smooth_rectangular,
    )

    kwargs = {"lon_dim": args.lon_dim, "lat_dim": args.lat_dim}
    if args.method == "gaussian":
        result = calc_spatial_smooth_gaussian(data, n=args.n, **kwargs)
    elif args.method == "rectangular":
        result = calc_spatial_smooth_rectangular(
            data, rectangle_shapes=args.n, times=args.times, **kwargs
        )
    else:
        result = calc_spatial_smooth_5or9_point(data, n=args.n, times=args.times, **kwargs)
    return finish(result, data)


def mask(data: xr.DataArray, args: MaskParams) -> xr.DataArray:
    """
    按经纬度矩形范围掩蔽空间场。

    确认经纬度维度存在后，调用 EasyClimate 生成自定义矩形框掩膜，再用 where 将框外
    位置置为缺测；框内数值保持不变，最后经 finish 恢复变量名与来源属性。该函数
    不要求输入为实数类型，管线允许它对非数值变量执行。

    Args:
        data (xr.DataArray): 待掩蔽的输入数据。
        args (MaskParams): 矩形框的经纬度边界及空间维度名。

    Returns:
        xr.DataArray: 框外位置为缺测的数据。
    """
    for dim in args.axes:
        require_dim(data, dim)

    from easyclimate.filter.mask import mask_custom_rectangular_box

    box = mask_custom_rectangular_box(
        data, args.lon1, args.lon2, args.lat1, args.lat2,
        lat_dim=args.lat_dim, lon_dim=args.lon_dim,
    )
    return finish(data.where(box), data)


# ---------------------------------------------------------------------------
# 空间统计（供分析服务复用，非预处理算子）
# ---------------------------------------------------------------------------


def _spatial_time_series(selection: ResolvedSelection) -> xr.DataArray:
    """
    把已解析的数据选择规约为空间统计所需的逐点序列。

    若选择指定了 reduce_dims，则沿这些维度求平均并保留属性；否则原样返回数据，
    供气候态、标准差场等分析函数复用。

    Args:
        selection (ResolvedSelection): 已解析的数据选择，含数据与待归约维度。

    Returns:
        xr.DataArray: 可用于后续时间维统计的数据。
    """
    data = selection.data
    if selection.reduce_dims:
        return data.mean(dim=selection.reduce_dims, keep_attrs=True)
    return data


def compute_climatology(selection: ResolvedSelection) -> xr.DataArray:
    """
    对已选取数据沿 time 维求无权重平均（气候态），保留原变量属性。

    先通过 _spatial_time_series 处理可能的额外归约维度，再按 dimensions 中 time
    角色映射的实际维度名求均值，并使用 keep_attrs=True 保留属性；供气候态、
    差值场和区域平均服务复用。

    Args:
        selection (ResolvedSelection): 已解析的数据选择，含数据、维度角色映射及待归约维度。

    Returns:
        xr.DataArray: 沿时间维平均后的气候态空间场。
    """
    return _spatial_time_series(selection).mean(dim=selection.dimensions["time"], keep_attrs=True)


def compute_spatial_std(selection: ResolvedSelection) -> xr.DataArray:
    """
    沿时间轴计算每个格点的总体标准差。

    先用 _spatial_time_series 处理额外归约维度，再把 time 角色映射的维度名包装为
    DimParams 交给 std_field，从而复用维度校验、标准差归约与结果属性恢复。

    Args:
        selection (ResolvedSelection): 已解析的数据选择，含数据、维度角色映射及待归约维度。

    Returns:
        xr.DataArray: 每个格点在时间轴上的标准差场。
    """
    return std_field(_spatial_time_series(selection), DimParams(dim=selection.dimensions["time"]))


def compute_spatial_difference(
    target: ResolvedSelection, baseline: ResolvedSelection,
) -> xr.DataArray:
    """
    计算目标时段与基准时段气候态的差值场。

    分别调用 compute_climatology 求两个选择的气候态并相减，再以目标气候态为来源
    经 finish 恢复变量名与属性；两个选择通常对应不同的时间范围。

    Args:
        target (ResolvedSelection): 目标时段的已解析数据选择。
        baseline (ResolvedSelection): 基准时段的已解析数据选择。

    Returns:
        xr.DataArray: 目标气候态减去基准气候态得到的差值场。
    """
    climate = compute_climatology(target)
    return finish(climate - compute_climatology(baseline), climate)


def compute_regional_mean(
    selection: ResolvedSelection, climatology: xr.DataArray
) -> tuple[xr.DataArray, float | None]:
    """
    逐时间步对 lat/lon 求无权重平均，并给出全场平均标量。

    按维度角色映射取得经纬度维度名，直接对 selection.data 沿两轴求均值得到逐时间
    序列；再由气候态场按空间平均得到标量，非有限值（如 NaN 或 inf）转为 None。
    缺测分布不同时，先时间平均再空间平均与相反顺序的结果可能不同。

    Args:
        selection (ResolvedSelection): 已解析的数据选择，含数据与维度角色映射。
        climatology (xr.DataArray): 已沿时间维求平均的气候态空间场。

    Returns:
        tuple[xr.DataArray, float | None]: 逐时间步空间平均序列，以及有限时的全场平均标量，否则为 None。
    """
    spatial_dims = [selection.dimensions["lat"], selection.dimensions["lon"]]
    series = selection.data.mean(dim=spatial_dims, keep_attrs=True)
    # 缺测分布不同时，先按时间平均再按空间平均与相反顺序的结果可能不同。
    overall = float(climatology.mean(dim=spatial_dims).values)
    return series, overall if isfinite(overall) else None
