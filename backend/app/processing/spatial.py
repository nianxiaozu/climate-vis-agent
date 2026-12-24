"""对已选取的数据计算无权重平均。结果继续保留原变量的属性。"""

import math

import xarray as xr

from app.processing.selection import ResolvedSelection


def compute_climatology(selection: ResolvedSelection) -> xr.DataArray:
    return selection.data.mean(dim=selection.dimensions["time"], keep_attrs=True)


def compute_regional_mean(
    selection: ResolvedSelection, climatology: xr.DataArray
) -> tuple[xr.DataArray, float | None]:
    spatial_dims = [selection.dimensions["lat"], selection.dimensions["lon"]]
    series = selection.data.mean(dim=spatial_dims, keep_attrs=True)
    # 缺测分布不同时，先按时间平均再按空间平均与相反顺序的结果可能不同。
    overall = float(climatology.mean(dim=spatial_dims).values)
    return series, overall if math.isfinite(overall) else None
