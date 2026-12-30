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
        if self.lat_dim == self.lon_dim:
            raise ValueError("纬度和经度须使用不同的维度")
        return self

    @property
    def axes(self) -> tuple[str, str]:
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
        if self.method == "5or9" and self.n not in (5, 9):
            raise ValueError("5 点或 9 点平滑的 n 须为 5 或 9")
        return self


class MaskParams(SpatialParams):
    lon1: float
    lon2: float
    lat1: Latitude
    lat2: Latitude


def _coordinate(data: xr.DataArray, dim: str) -> xr.DataArray:
    require_dim(data, dim)
    if dim not in data.coords:
        raise invalid_params("该操作需要真实的经纬度坐标。", dim=dim)
    coord = data.coords[dim]
    if coord.dims != (dim,) or coord.dtype.kind not in "iuf" or not np.isfinite(coord).all().item():
        raise invalid_params("经纬度坐标须是一维有限数值。", dim=dim)
    return coord


def _area_weights(data: xr.DataArray, args: SpatialParams) -> xr.DataArray:
    lat = _coordinate(data, args.lat_dim)
    require_dim(data, args.lon_dim)
    if ((lat < -90) | (lat > 90)).any().item():
        raise invalid_params("纬度须在 -90° 到 90° 之间。", dim=args.lat_dim)
    return np.cos(np.deg2rad(lat))


def weighted_mean(data: xr.DataArray, args: SpatialParams) -> xr.DataArray:
    """规则等间距经纬度网格的 cos(lat) 加权平均。"""
    return finish(data.weighted(_area_weights(data, args)).mean(dim=args.axes), data)


def weighted_std(data: xr.DataArray, args: SpatialParams) -> xr.DataArray:
    """规则等间距经纬度网格的 cos(lat) 加权标准差。"""
    return finish(data.weighted(_area_weights(data, args)).std(dim=args.axes), data)


def std_field(data: xr.DataArray, args: DimParams) -> xr.DataArray:
    require_dim(data, args.dim)
    return finish(data.std(dim=args.dim), data)


def anomaly(data: xr.DataArray, args: DimParams) -> xr.DataArray:
    require_dim(data, args.dim)
    return finish(data - data.mean(dim=args.dim), data)


def regrid_size(data: xr.DataArray, args: RegridParams) -> tuple[int, int]:
    """返回预计输出值数，以及中间网格和保守权重的计算规模。"""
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
    """在源网格的经度区间内插值，按请求顺序返回原始目标坐标。"""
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
    data = selection.data
    if selection.reduce_dims:
        return data.mean(dim=selection.reduce_dims, keep_attrs=True)
    return data


def compute_climatology(selection: ResolvedSelection) -> xr.DataArray:
    """对已选取数据沿 time 维求无权重平均（气候态），保留原变量属性。"""
    return _spatial_time_series(selection).mean(dim=selection.dimensions["time"], keep_attrs=True)


def compute_spatial_std(selection: ResolvedSelection) -> xr.DataArray:
    """沿时间轴计算每个格点的总体标准差。"""
    return std_field(_spatial_time_series(selection), DimParams(dim=selection.dimensions["time"]))


def compute_spatial_difference(
    target: ResolvedSelection, baseline: ResolvedSelection,
) -> xr.DataArray:
    climate = compute_climatology(target)
    return finish(climate - compute_climatology(baseline), climate)


def compute_regional_mean(
    selection: ResolvedSelection, climatology: xr.DataArray
) -> tuple[xr.DataArray, float | None]:
    """逐时间步对 lat/lon 求无权重平均，并给出全场平均标量。"""
    spatial_dims = [selection.dimensions["lat"], selection.dimensions["lon"]]
    series = selection.data.mean(dim=spatial_dims, keep_attrs=True)
    # 缺测分布不同时，先按时间平均再按空间平均与相反顺序的结果可能不同。
    overall = float(climatology.mean(dim=spatial_dims).values)
    return series, overall if isfinite(overall) else None
