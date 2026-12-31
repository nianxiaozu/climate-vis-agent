"""预处理算子共用的参数模型和数据约束。"""

import xarray as xr
from pydantic import BaseModel, ConfigDict, JsonValue

from app.core.errors import ApiError


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def invalid_params(message: str, **details: JsonValue) -> ApiError:
    """
    构造预处理参数无效的 422 API 错误。

    固定使用 INVALID_PREPROCESS_PARAMS 错误码，把给定消息与任意附加字段写入
    details，供各算子在参数或坐标不满足要求时统一报错。

    Args:
        message (str): 面向调用方的错误说明。
        details (JsonValue): 以关键字形式附加到 details 的上下文信息，如维度名或可用维度列表。

    Returns:
        ApiError: 可直接抛出或由调用方继续包装的 API 错误。
    """
    return ApiError(
        status_code=422, code="INVALID_PREPROCESS_PARAMS", message=message, details=details
    )


def require_dim(data: xr.DataArray, dim: str) -> None:
    """
    确认数据中存在指定维度。

    维度缺失时抛出参数无效错误，并在 details 中给出该维度名与数据的全部维度列表。

    Args:
        data (xr.DataArray): 待检查的数据。
        dim (str): 需要存在的维度名。

    Returns:
        None: 无返回值。
    """
    if dim not in data.dims:
        raise invalid_params("指定的维度不存在。", dim=dim, available_dimensions=list(data.dims))


def require_datetime(data: xr.DataArray, dim: str) -> None:
    """
    确认指定维度存在且带有日期时间坐标。

    先复用维度检查，再通过坐标是否具备 dt 访问器判断其是否为日期时间类型；
    不满足时抛出参数无效错误并带上维度名。

    Args:
        data (xr.DataArray): 待检查的数据。
        dim (str): 需要为日期时间坐标的维度名。

    Returns:
        None: 无返回值。
    """
    require_dim(data, dim)
    if not hasattr(data[dim], "dt"):
        raise invalid_params("该操作需要日期时间坐标。", dim=dim)


def finish(result: xr.DataArray, source: xr.DataArray, **attributes: str) -> xr.DataArray:
    """
    保留变量名和来源属性，并允许算子明确更新结果的单位和描述。

    将结果重命名为源数据的变量名，按源属性、结果自身属性、附加属性的顺序合并
    attrs，因此附加的同名属性优先级最高；预处理算子通常在返回前调用此函数。

    Args:
        result (xr.DataArray): 算子计算得到的结果数据。
        source (xr.DataArray): 计算前的原始输入数据，提供名称与属性。
        attributes (str): 以关键字形式写入或覆盖的属性值，如 units、long_name。

    Returns:
        xr.DataArray: 恢复名称与属性后的结果数据。
    """
    return result.rename(source.name).assign_attrs({**source.attrs, **result.attrs, **attributes})
