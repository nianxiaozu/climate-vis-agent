"""预处理算子共用的参数模型和数据约束。"""

import xarray as xr
from pydantic import BaseModel, ConfigDict, JsonValue

from app.core.errors import ApiError


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def invalid_params(message: str, **details: JsonValue) -> ApiError:
    return ApiError(
        status_code=422, code="INVALID_PREPROCESS_PARAMS", message=message, details=details
    )


def require_dim(data: xr.DataArray, dim: str) -> None:
    if dim not in data.dims:
        raise invalid_params("指定的维度不存在。", dim=dim, available_dimensions=list(data.dims))


def require_datetime(data: xr.DataArray, dim: str) -> None:
    require_dim(data, dim)
    if not hasattr(data[dim], "dt"):
        raise invalid_params("该操作需要日期时间坐标。", dim=dim)


def finish(result: xr.DataArray, source: xr.DataArray, **attributes: str) -> xr.DataArray:
    """保留变量名和来源属性，并允许算子明确更新结果的单位和描述。"""
    return result.rename(source.name).assign_attrs({**source.attrs, **result.attrs, **attributes})
