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
    """
    为单个预处理算子构造参数校验与计算函数的绑定器。

    使用 params_model 校验 OperationSpec 的原始参数，将补齐默认值后的参数序列化回
    spec，以保证缓存键与实际计算使用同一组参数；返回的绑定器把计算函数和可选的规模
    估算函数都闭包绑定为该组参数。校验失败时由调用方处理 ValidationError。

    Args:
        params_model (type[P]): 用于校验算子参数的 Pydantic 模型类。
        compute (Callable[[xr.DataArray, P], xr.DataArray]): 执行该算子的计算函数。
        estimate (Callable[[xr.DataArray, P], tuple[int, int]] | None): 可选的规模估算函数，返回输出值数与计算规模；为 None 时不预估。

    Returns:
        Callable[[OperationSpec], PreparedOperation]: 接收操作规格并产出已准备操作的绑定器函数。
    """
    def prepare(spec: OperationSpec) -> PreparedOperation:
        """
        校验单个操作规格，并生成携带实际参数的计算与估算闭包。

        params 由模型校验后生成，spec 的 params 被替换为序列化且排除 None 的结果，
        使缓存键反映补齐的默认值；estimate 为空时 PreparedOperation 的估算函数为 None。

        Args:
            spec (OperationSpec): 待准备的操作规格，含算子名与原始参数。

        Returns:
            PreparedOperation: 已校验规格、计算函数及可选估算函数的组合。
        """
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
    """
    把预处理步骤的位置信息补充到已有 API 错误中。

    复制原错误的状态码、错误码与消息，并在 details 中写入 field、operation_index 和
    op，便于定位管线中出错的步骤；原 details 的其他字段会保留，但同名字段被覆盖。

    Args:
        exc (ApiError): 步骤内抛出的原始 API 错误。
        index (int): 出错操作在管线中的序号。
        op (str): 出错操作的名称。

    Returns:
        ApiError: 带有操作步骤定位信息的新错误对象。
    """
    return ApiError(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details={**exc.details, "field": "operations", "operation_index": index, "op": op},
    )


def prepare_operations(operations: list[OperationSpec]) -> list[PreparedOperation]:
    """
    先校验整条管线，将补齐默认值后的参数用于缓存键和计算。

    依次在 OPERATORS 中查找每个规格对应的绑定器并执行参数校验，未知算子直接抛出
    UNKNOWN_OPERATION 错误；模型校验失败时转换为参数无效错误，再附带操作序号与名称
    后重新抛出，以便调用方定位出错步骤。

    Args:
        operations (list[OperationSpec]): 待校验并准备的操作规格列表，按执行顺序排列。

    Returns:
        list[PreparedOperation]: 与输入顺序一致的已准备操作列表。
    """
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
    """
    检查最终结果的数据值数是否超过上限。

    用于管线结束前的输出规模限制，超出时抛出 RESULT_TOO_LARGE 的 422 错误，
    并在 details 中带上实际数量与上限。

    Args:
        count (int): 结果的数据值总数。
        limit (int): 允许的最大数据值数。

    Returns:
        None: 无返回值。
    """
    if count > limit:
        raise ApiError(
            status_code=422,
            code="RESULT_TOO_LARGE",
            message=f"结果超过 {limit} 个数据值，请缩小范围。",
            details={"count": count, "limit": limit},
        )


def _check_work_size(count: int, limit: int) -> None:
    """
    检查预处理中间结果的计算规模是否超过上限。

    供每一步执行前后及规模估算时复用，超出时抛出 PREPROCESS_TOO_LARGE 的 422 错误，
    details 中记录实际规模与上限。

    Args:
        count (int): 当前待检查的数据值数或估算规模。
        limit (int): 允许的最大计算规模。

    Returns:
        None: 无返回值。
    """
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
    """
    按给定顺序在输入数据上执行已准备的预处理操作。

    先检查输入规模，再逐步校验数值类型、对可预估规模的操作提前检查工作规模与最终
    输出规模，并在首个操作前加载数据以保证依赖完整轴的归约能正确执行；每步结束后
    重新检查规模，最后检查输出规模。任何 ApiError 都会被补充操作序号与名称后重新抛出，
    非数值数据仅允许 mask 操作。

    Args:
        data (xr.DataArray): 待预处理的输入数据。
        operations (list[PreparedOperation]): 已校验并按顺序排列的操作列表。
        work_limit (int): 中间计算规模上限。
        output_limit (int): 最终结果数据值数上限。

    Returns:
        xr.DataArray: 依次执行全部操作后的结果数据。
    """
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
