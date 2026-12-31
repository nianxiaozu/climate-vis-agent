"""校验并按顺序执行预处理管线。"""

from collections.abc import Callable
from dataclasses import dataclass
from math import prod

import xarray as xr
from pydantic import ValidationError

from app.core.errors import ApiError
from app.processing.preprocess.base import Params, invalid_params
from app.processing.preprocess.spatial_field import (
    DimParams,
    MaskParams,
    RegridParams,
    SpatialParams,
    SpatialSmoothParams,
    anomaly,
    mask,
    regrid,
    regrid_size,
    spatial_smooth,
    std_field,
    weighted_mean,
    weighted_std,
)
from app.processing.preprocess.time_series import (
    DeseasonalizeParams,
    DetrendParams,
    FilterParams,
    InterpParams,
    SmoothParams,
    StandardizeParams,
    deseasonalize,
    detrend,
    filter_data,
    interp,
    interp_size,
    smooth,
    standardize,
)
from app.processing.serialization import to_json_safe
from app.schemas.preprocess import OperationSpec


@dataclass(frozen=True)
class PreparedOperation:
    spec: OperationSpec
    compute: Callable[[xr.DataArray], xr.DataArray]
    estimate: Callable[[xr.DataArray], tuple[int, int]] | None


def _operator[P: Params](
    params_model: type[P],
    compute: Callable[[xr.DataArray, P], xr.DataArray],
    *,
    estimate: Callable[[xr.DataArray, P], tuple[int, int]] | None = None,
) -> Callable[[OperationSpec], PreparedOperation]:
    def prepare(spec: OperationSpec) -> PreparedOperation:
        params = params_model.model_validate(spec.params)
        return PreparedOperation(
            spec=OperationSpec(op=spec.op, params=params.model_dump(mode="json", exclude_none=True)),
            compute=lambda data: compute(data, params),
            estimate=(lambda data: estimate(data, params)) if estimate is not None else None,
        )

    return prepare


OPERATORS = {
    "detrend": _operator(DetrendParams, detrend),
    "standardize": _operator(StandardizeParams, standardize),
    "deseasonalize": _operator(DeseasonalizeParams, deseasonalize),
    "filter": _operator(FilterParams, filter_data),
    "smooth": _operator(SmoothParams, smooth),
    "interp": _operator(InterpParams, interp, estimate=interp_size),
    "weighted_mean": _operator(SpatialParams, weighted_mean),
    "weighted_std": _operator(SpatialParams, weighted_std),
    "std_field": _operator(DimParams, std_field),
    "anomaly": _operator(DimParams, anomaly),
    "regrid": _operator(RegridParams, regrid, estimate=regrid_size),
    "spatial_smooth": _operator(SpatialSmoothParams, spatial_smooth),
    "mask": _operator(MaskParams, mask),
}


def _step_error(exc: ApiError, index: int, op: str) -> ApiError:
    return ApiError(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details={**exc.details, "field": "operations", "operation_index": index, "op": op},
    )


def prepare_operations(operations: list[OperationSpec]) -> list[PreparedOperation]:
    """先校验整条管线，将补齐默认值后的参数用于缓存键和计算。"""
    prepared = []
    for index, spec in enumerate(operations):
        prepare = OPERATORS.get(spec.op)
        if prepare is None:
            raise ApiError(
                status_code=422,
                code="UNKNOWN_OPERATION",
                message=f"未知的预处理操作：{spec.op}。",
                details={
                    "field": "operations",
                    "operation_index": index,
                    "op": spec.op,
                    "available_operations": sorted(OPERATORS),
                },
            )
        try:
            prepared.append(prepare(spec))
        except ValidationError as exc:
            error = invalid_params(
                f"预处理操作 {spec.op} 的参数无效。",
                errors=to_json_safe(exc.errors(include_context=False, include_input=False)),
            )
            raise _step_error(error, index, spec.op) from exc
    return prepared


def check_output_size(count: int, limit: int) -> None:
    if count > limit:
        raise ApiError(
            status_code=422,
            code="RESULT_TOO_LARGE",
            message=f"结果超过 {limit} 个数据值，请缩小范围。",
            details={"count": count, "limit": limit},
        )


def _check_work_size(count: int, limit: int) -> None:
    if count > limit:
        raise ApiError(
            status_code=422,
            code="PREPROCESS_TOO_LARGE",
            message=f"预处理规模超过 {limit} 个值，请缩小输入范围或目标网格。",
            details={"count": count, "limit": limit},
        )


def apply_operations(
    data: xr.DataArray,
    operations: list[PreparedOperation],
    *,
    work_limit: int,
    output_limit: int,
) -> xr.DataArray:
    _check_work_size(prod(data.sizes.values()), work_limit)
    result = data
    for index, operation in enumerate(operations):
        try:
            if result.dtype.kind not in "iuf" and operation.spec.op != "mask":
                raise invalid_params("该预处理操作需要实数变量。")
            if operation.estimate is not None:
                output, work = operation.estimate(result)
                _check_work_size(work, work_limit)
                if index == len(operations) - 1:
                    check_output_size(output, output_limit)
            if index == 0:
                # 部分归约依赖完整的轴，先检查计算规模再从 Zarr 读取值。
                result = result.load()
            result = operation.compute(result)
            _check_work_size(prod(result.sizes.values()), work_limit)
        except ApiError as exc:
            raise _step_error(exc, index, operation.spec.op) from exc

    check_output_size(prod(result.sizes.values()), output_limit)
    return result
