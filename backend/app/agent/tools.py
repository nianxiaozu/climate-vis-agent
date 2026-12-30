"""LangChain 工具从运行上下文读取数据选择，直接调用科学服务。"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Annotated, Any, Literal
from uuid import uuid4

from langchain.messages import ToolMessage
from langchain.tools import InjectedToolArg, ToolRuntime, tool
from langgraph.graph import MessagesState
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field, JsonValue, PositiveInt, ValidationError, field_validator

from app.agent.plotting import plot_summary, plot_variable
from app.agent.result_summaries import analysis_summary
from app.agent.spatial import AttachedDataset, combine_selection, prepare_selection, select_reference_dataset, variable_axes
from app.core.errors import ApiError, ErrorDetail
from app.processing.preprocess.time_series import DeseasonalizeParams, DetrendParams, SmoothParams, StandardizeParams
from app.schemas.agent import (
    DatasetField,
    DatasetInspection,
    DatasetInspectionResult,
    PeriodResult,
    PlotCheckpoint,
    PlotResult,
    PlotTool,
    PowerSpectrumResult,
    PreprocessingResult,
    SpatialResult,
    SummaryResult,
    ToolCallRecord,
    ToolResult,
    WaveletResult,
)
from app.schemas.analysis import (
    ConfidenceLevel,
    PeriodMethod,
    PeriodRange,
    PeriodRequest,
    PowerSpectrumRequest,
    SummaryRequest,
    WaveletRequest,
)
from app.schemas.agent_stream import PublishProgress, ToolFinished, ToolStarted
from app.schemas.datasets import DimensionMapping, Selection, VariableDataRequest, VariableMetadata
from app.schemas.preprocess import OperationSpec, PreprocessRequest
from app.schemas.spatial_statistics import SpatialReference, SpatialStatisticsOptions, SpatialStatisticsRequest
from app.services.analysis import AnalysisError, get_period, get_power_spectrum, get_summary, get_wavelet
from app.services.dataset_store import DatasetNotFoundError, DatasetStore
from app.services.files import NetCDFReadError
from app.services.nodes import DatasetNodeReadError, DatasetNodeWriteError
from app.services.preprocess_service import get_preprocess
from app.services.spatial_statistics import get_spatial_statistics


@dataclass(frozen=True)
class ToolContext:
    store: DatasetStore
    selection: VariableDataRequest | None
    dataset_id: str | None
    saved_plot_mappings: dict[str, DimensionMapping] = field(default_factory=dict)
    previous_preprocessing: dict[str, PreprocessingResult] = field(default_factory=dict)
    reference_datasets: tuple[AttachedDataset, ...] = ()
    streaming: bool = False

    def require_dataset(self) -> str:
        if self.dataset_id is None:
            raise AnalysisError("MISSING_DATASET", "请先选择要分析的数据集。")
        return self.dataset_id

    def require_selection(self) -> VariableDataRequest:
        if self.selection is None:
            raise AnalysisError("MISSING_SELECTION", "请先在工作台选择要分析的变量。")
        return self.selection


class ToolArguments(BaseModel):
    # 传入多余字段时报错且拒接非有限数值
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    # ToolNode 注入此字段。LangChain 从发送给模型的工具 schema 中去掉该字段。
    runtime: Annotated[Any, InjectedToolArg] = Field(exclude=True)


class AnalysisArguments(ToolArguments):
    input_result_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{32}$",
        description="已完成的预处理工具返回的 result_id。分析当前原变量时省略。",
    )
    reduce_dims: list[Annotated[str, Field(min_length=1)]] | None = Field(
        default=None,
        description="等权平均的实际维度名，不能包含时间轴。空列表表示不平均。省略时沿用选择；链式一维分析可自动平均剩余维度。",
    )


class PeriodArguments(AnalysisArguments):
    method: PeriodMethod | Literal["both"] = "spectral_peak"
    period_range: PeriodRange | None = Field(
        default=None,
        description="最短和最长周期，单位与分析时间轴一致。单位不明确时先澄清。",
    )
    significance_level: ConfidenceLevel = Field( # type: ignore
        default=0.95, description="显著性水平，取值为 0.9，0.95，0.99。"
    )


class SummaryArguments(AnalysisArguments):
    quantiles: list[Annotated[float, Field(ge=0, le=1)]] = Field(
        default_factory=lambda: [0.05, 0.25, 0.5, 0.75, 0.95],
        max_length=9, description="要计算的分位数，取 0 到 1。空列表表示不计算分位数。",
    )
    bins: int = Field(default=20, ge=2, le=200, description="直方图的分箱数。")


class SpatialArguments(AnalysisArguments, SpatialStatisticsOptions):
    target: VariableDataRequest | None = Field(
        default=None, description="用户明确指定的目标变量、维度或范围。省略时使用当前选择。",
    )
    reference: VariableDataRequest | None = Field(
        default=None, description="参考变量及其维度或范围。回归和相关使用一维序列，型态相关使用经纬度场。",
    )
    reference_dataset: str | None = Field(
        default=None, min_length=1, description="跨文件时填写已添加到聊天上下文的参考文件名。同文件比较时省略。",
    )


class PlotArguments(ToolArguments):
    variable: str | None = Field(
        default=None, min_length=1, description="工作台未选变量时，可传入用户指定的变量名。"
    )


class PowerSpectrumArguments(AnalysisArguments):
    method: Literal["periodogram", "redfit"] = "periodogram"
    period_range: PeriodRange | None = Field(default=None, description="最短和最长周期，单位与所选时间轴一致。")
    missing: Literal["error", "linear", "drop"] = Field(default="error", description="drop 仅供 REDFIT。")
    mctest: bool = Field(default=False, description="是否使用蒙特卡洛显著性阈值。")
    nsim: int = Field(default=1000, strict=True, ge=1, description="红噪声模拟次数。")
    significance_level: ConfidenceLevel = 0.95 # type: ignore
    n50: int = Field(default=1, strict=True, ge=1, description="50% 重叠的分段数。")
    iwin: Literal["rectangular", "welch", "hanning", "triangular", "blackmanharris"] = "rectangular"


class WaveletArguments(AnalysisArguments):
    mother: Literal["morlet", "paul", "dog"] = "morlet"
    period_range: tuple[PositiveInt, PositiveInt] | None = Field(
        default=None, description="最短和最长周期，使用与所选时间轴相同单位的正整数。"
    )
    missing: Literal["error", "linear"] = "error"
    significance_level: ConfidenceLevel = 0.95 # type: ignore

    @field_validator("period_range")
    @classmethod
    def check_period_range(cls, value: tuple[int, int] | None) -> tuple[int, int] | None:
        if value is not None and value[0] >= value[1]:
            raise ValueError("周期下限必须小于上限。")
        return value


class DetrendStep(DetrendParams):
    op: Literal["detrend"]
    dim: str | None = None


class StandardizeStep(StandardizeParams):
    op: Literal["standardize"]
    dim: str | None = None


class SmoothStep(SmoothParams):
    op: Literal["smooth"]
    dim: str | None = None
    window: int = Field(default=3, ge=1, description="以样本数计的滑动平均窗口。")


class DeseasonalizeStep(DeseasonalizeParams):
    op: Literal["deseasonalize"]
    dim: str | None = None


PreprocessStep = Annotated[DetrendStep | StandardizeStep | SmoothStep | DeseasonalizeStep, Field(discriminator="op")]


class PreprocessingArguments(ToolArguments):
    operations: list[PreprocessStep] = Field(
        min_length=1, max_length=8,
        description="按顺序执行的操作。dim 是当前变量的实际维度名，省略时使用已映射的时间轴。",
    )


def describe_fields(
    fields: list[VariableMetadata], preferred: str | None
) -> list[DatasetField]:
    # 优先展示当前变量或时间坐标，同时限制发给模型的条目数。
    ordered = sorted(fields, key=lambda field: field.name != preferred)
    summary = []
    for field in ordered[:20]:
        units = field.attributes.get("units")
        calendar = field.attributes.get("calendar")
        summary.append(
            DatasetField(
                name=field.name,
                dimensions=field.dimensions,
                shape=field.shape,
                dtype=field.dtype,
                units=units[:120] if isinstance(units, str) else None,
                calendar=calendar[:120] if isinstance(calendar, str) else None,
            )
        )
    return summary


@tool(args_schema=ToolArguments, response_format="content_and_artifact")
def inspect_dataset(
    runtime: ToolRuntime[ToolContext, MessagesState],
) -> tuple[str, DatasetInspectionResult]:
    """查看当前数据集的变量、坐标、维度、形状和可用单位。"""
    assert runtime.tool_call_id is not None
    context = runtime.context
    dataset_id = context.require_dataset()
    selection = context.selection
    metadata = context.store.get_metadata(dataset_id)
    inspection = DatasetInspection(
        filename=metadata.filename,
        variable_count=len(metadata.variables),
        coordinate_count=len(metadata.coordinates),
        variables=describe_fields(
            metadata.variables, selection.variable if selection else None
        ),
        coordinates=describe_fields(
            metadata.coordinates,
            selection.dimensions.get("time") if selection else None,
        ),
    )
    return inspection.model_dump_json(), DatasetInspectionResult(
        tool_call_id=runtime.tool_call_id,
        dataset_id=dataset_id,
        data=inspection,
    )


def _preprocessing_result(
    runtime: ToolRuntime[ToolContext, MessagesState], input_result_id: str,
) -> PreprocessingResult:
    context = runtime.context
    upstream = context.previous_preprocessing.get(input_result_id)
    for message in reversed(runtime.state["messages"]):
        if not isinstance(message, ToolMessage) or not isinstance(message.artifact, ToolExecution):
            continue
        result = message.artifact.result
        if isinstance(result, PreprocessingResult) and result.result_id == input_result_id:
            upstream = result
            break
    if upstream is None or upstream.dataset_id != context.dataset_id:
        raise AnalysisError(
            "INPUT_RESULT_NOT_FOUND", "找不到当前数据集的预处理结果。请先成功执行预处理，再引用返回的结果编号。"
        )
    return upstream


def _analysis_input(
    runtime: ToolRuntime[ToolContext, MessagesState],
    input_result_id: str | None,
    reduce_dims: list[str] | None,
    *,
    requires_1d: bool,
) -> tuple[VariableDataRequest, str | None]:
    context = runtime.context
    if input_result_id is None:
        selection = context.require_selection()
        if reduce_dims is not None:
            selection = selection.model_copy(update={"reduce_dims": reduce_dims})
        return selection, None

    source = _preprocessing_result(runtime, input_result_id).data
    if reduce_dims is None and context.selection and context.selection.variable == source.variable:
        reduce_dims = context.selection.reduce_dims
    if reduce_dims is None and requires_1d:
        time_dim = source.dimensions.get("time")
        if time_dim is not None:
            reduce_dims = [dim for dim, size in zip(source.dims, source.shape) if dim != time_dim and size > 1]
    # 预处理已完成范围切片，后续仅映射坐标并在需要时归约。
    return VariableDataRequest(
        variable=source.variable, dimensions=source.dimensions, reduce_dims=reduce_dims,
    ), source.cache_key


@tool(args_schema=PeriodArguments, response_format="content_and_artifact")
def identify_period(
    runtime: ToolRuntime[ToolContext, MessagesState],
    input_result_id: str | None = None,
    reduce_dims: list[str] | None = None,
    **options: Any,
) -> tuple[str, PeriodResult]:
    """在原始选择或已完成的预处理结果上识别周期，需要一维等间隔时间序列。"""
    assert runtime.tool_call_id is not None
    context = runtime.context
    dataset_id = context.require_dataset()
    selection, preprocess_key = _analysis_input(runtime, input_result_id, reduce_dims, requires_1d=True)
    request = PeriodRequest(selection=selection, **options)
    data = get_period(context.store, dataset_id, request, preprocess_key=preprocess_key)
    summary = data.model_dump(mode="json", exclude={"cache_key", "cache_hit"})
    if input_result_id is not None:
        summary.update(input_result_id=input_result_id, reduce_dims=selection.reduce_dims)
    return json.dumps(summary, ensure_ascii=False), PeriodResult(
        tool_call_id=runtime.tool_call_id,
        dataset_id=dataset_id,
        selection=selection,
        input_result_id=input_result_id,
        data=data,
    )


@tool(args_schema=SummaryArguments, response_format="content_and_artifact")
def summarize_series(
    runtime: ToolRuntime[ToolContext, MessagesState],
    input_result_id: str | None = None,
    reduce_dims: list[str] | None = None,
    **options: Any,
) -> tuple[str, SummaryResult]:
    """计算一维序列的描述统计、分位数与直方图。支持原选择、预处理结果和不规则采样，单独计数缺测。"""
    assert runtime.tool_call_id is not None
    context = runtime.context
    dataset_id = context.require_dataset()
    selection, preprocess_key = _analysis_input(runtime, input_result_id, reduce_dims, requires_1d=True)
    request = SummaryRequest(selection=selection, **options)
    result = SummaryResult(
        tool_call_id=runtime.tool_call_id, dataset_id=dataset_id, selection=request.selection,
        input_result_id=input_result_id,
        data=get_summary(context.store, dataset_id, request, preprocess_key=preprocess_key),
    )
    return json.dumps(analysis_summary(result), ensure_ascii=False), result


def _spatial_reference(
    context: ToolContext, dataset_id: str, options: SpatialStatisticsOptions,
    reference: VariableDataRequest | None, filename: str | None,
) -> tuple[SpatialReference | None, str | None]:
    if not options.needs_reference:
        if reference is not None or filename is not None:
            raise AnalysisError("INVALID_TOOL_ARGUMENTS", "该空间分析方法无需参考变量。")
        return None, None
    configured = context.selection
    current = dataset_id
    if filename is not None:
        attached = select_reference_dataset(context.reference_datasets, filename)
        dataset_id, configured, filename = attached.dataset_id, attached.selection, attached.filename
    elif reference is None:
        attached = [item for item in context.reference_datasets if item.selection is not None]
        if len(attached) != 1:
            raise AnalysisError("MISSING_REFERENCE_SELECTION", "请指定同文件的参考变量，或选择侧栏中的参考数据集和变量。")
        dataset_id, configured, filename = attached[0].dataset_id, attached[0].selection, attached[0].filename
    selection = combine_selection(configured, reference)
    roles = ("lat", "lon") if options.method == "pattern-correlation" else ("time",)
    saved = context.saved_plot_mappings.get(selection.variable) if dataset_id == current else None
    selection = prepare_selection(selection, variable_axes(context.store, dataset_id, selection.variable), roles, saved=saved)
    return SpatialReference(dataset_id=dataset_id, selection=selection), filename


@tool(args_schema=SpatialArguments, response_format="content_and_artifact")
def spatial_analysis(
    runtime: ToolRuntime[ToolContext, MessagesState],
    target: VariableDataRequest | None = None,
    reference: VariableDataRequest | None = None,
    reference_dataset: str | None = None,
    input_result_id: str | None = None,
    reduce_dims: list[str] | None = None,
    **options: Any,
) -> tuple[str, SpatialResult]:
    """计算 EOF、空间趋势及 MK 检验、线性回归、Theil–Sen、相关或滞后相关、型态相关、偏度与峰度。"""
    assert runtime.tool_call_id is not None
    context = runtime.context
    dataset_id = context.require_dataset()
    parsed = SpatialStatisticsOptions(**options)
    roles = ("lat", "lon") if parsed.method == "pattern-correlation" else ("time", "lat", "lon")
    preprocess_key = None
    if input_result_id is not None:
        source = _preprocessing_result(runtime, input_result_id).data
        if target is not None and target.variable != source.variable:
            raise AnalysisError("VARIABLE_SELECTION_CONFLICT", "指定变量与引用的预处理结果不一致。")
        base = VariableDataRequest(variable=source.variable, dimensions=source.dimensions)
        if context.selection and context.selection.variable == source.variable:
            base = base.model_copy(update={"reduce_dims": context.selection.reduce_dims})
        selection = combine_selection(base, target)
        axes = dict(zip(source.dims, source.shape))
        saved = None
        preprocess_key = source.cache_key
    else:
        selection = combine_selection(context.selection, target)
        axes = variable_axes(context.store, dataset_id, selection.variable)
        saved = context.saved_plot_mappings.get(selection.variable)
    selection = prepare_selection(selection, axes, roles, saved=saved, reduce_dims=reduce_dims)
    other, filename = _spatial_reference(context, dataset_id, parsed, reference, reference_dataset)
    request = SpatialStatisticsRequest(selection=selection, reference=other, **parsed.model_dump())
    result = SpatialResult(
        tool_call_id=runtime.tool_call_id, dataset_id=dataset_id, selection=selection,
        input_result_id=input_result_id, reference=other, reference_filename=filename,
        data=get_spatial_statistics(context.store, dataset_id, request, preprocess_key=preprocess_key),
    )
    return json.dumps(analysis_summary(result), ensure_ascii=False), result


@tool(args_schema=PowerSpectrumArguments, response_format="content_and_artifact")
def power_spectrum(
    runtime: ToolRuntime[ToolContext, MessagesState],
    input_result_id: str | None = None,
    reduce_dims: list[str] | None = None,
    **options: Any,
) -> tuple[str, PowerSpectrumResult]:
    """对原始选择或已完成的预处理结果计算功率谱。周期图支持逐格点计算，REDFIT 需要一维序列。"""
    assert runtime.tool_call_id is not None
    context = runtime.context
    dataset_id = context.require_dataset()
    selection, preprocess_key = _analysis_input(
        runtime, input_result_id, reduce_dims, requires_1d=options.get("method") == "redfit",
    )
    request = PowerSpectrumRequest(selection=selection, **options)
    result = PowerSpectrumResult(
        tool_call_id=runtime.tool_call_id, dataset_id=dataset_id, selection=request.selection,
        period_range=request.period_range, input_result_id=input_result_id,
        data=get_power_spectrum(context.store, dataset_id, request, preprocess_key=preprocess_key),
    )
    return json.dumps(analysis_summary(result), ensure_ascii=False), result


@tool(args_schema=WaveletArguments, response_format="content_and_artifact")
def wavelet_analysis(
    runtime: ToolRuntime[ToolContext, MessagesState],
    input_result_id: str | None = None,
    reduce_dims: list[str] | None = None,
    **options: Any,
) -> tuple[str, WaveletResult]:
    """对原始选择或已完成的预处理结果执行小波分析，需要一维等间隔时间序列。"""
    assert runtime.tool_call_id is not None
    context = runtime.context
    dataset_id = context.require_dataset()
    selection, preprocess_key = _analysis_input(runtime, input_result_id, reduce_dims, requires_1d=True)
    request = WaveletRequest(selection=selection, **options)
    result = WaveletResult(
        tool_call_id=runtime.tool_call_id, dataset_id=dataset_id, selection=request.selection,
        period_range=request.period_range, input_result_id=input_result_id,
        data=get_wavelet(context.store, dataset_id, request, preprocess_key=preprocess_key),
    )
    return json.dumps(analysis_summary(result), ensure_ascii=False), result


@tool(args_schema=PreprocessingArguments, response_format="content_and_artifact")
def preview_preprocessing(
    runtime: ToolRuntime[ToolContext, MessagesState], operations: list[PreprocessStep]
) -> tuple[str, PreprocessingResult]:
    """在当前变量上按顺序预处理，保留未操作的维度，并返回供后续分析引用的 result_id。"""
    assert runtime.tool_call_id is not None
    context = runtime.context
    dataset_id = context.require_dataset()
    selection = Selection.model_validate(context.require_selection().model_dump(exclude={"reduce_dims"}))
    specs = []
    for index, step in enumerate(operations):
        dim = step.dim if step.dim is not None else selection.dimensions.get("time")
        if dim is None:
            raise AnalysisError(
                "MISSING_ROLE_DIMENSION", "请指定预处理维度或先在工作台设置时间维度映射。",
                details={"operation_index": index, "op": step.op},
            )
        params = step.model_dump(mode="json", exclude={"op", "dim"})
        specs.append(OperationSpec(op=step.op, params={**params, "dim": dim}))
    request = PreprocessRequest(selection=selection, operations=specs)
    result = PreprocessingResult(
        tool_call_id=runtime.tool_call_id, dataset_id=dataset_id, selection=selection,
        data=get_preprocess(context.store, dataset_id, request),
        result_id=uuid4().hex,
    )
    return json.dumps(analysis_summary(result), ensure_ascii=False), result


def _render_plot(
    runtime: ToolRuntime[ToolContext, MessagesState], variable: str | None, tool_name: PlotTool
) -> tuple[str, PlotResult | PlotCheckpoint]:
    assert runtime.tool_call_id is not None
    context = runtime.context
    result = plot_variable(
        context.store, context.require_dataset(), context.selection,
        variable, tool_name, runtime.tool_call_id, saved_mappings=context.saved_plot_mappings,
    )
    if isinstance(result, PlotCheckpoint):
        return "等待用户确认维度角色映射。", result
    return json.dumps(plot_summary(result), ensure_ascii=False), result


@tool(args_schema=PlotArguments, response_format="content_and_artifact")
def plot_time_series(
    runtime: ToolRuntime[ToolContext, MessagesState], variable: str | None = None
) -> tuple[str, PlotResult | PlotCheckpoint]:
    """绘制当前数据集的时间序列。保留时间轴，对其余维度做等权平均。"""
    return _render_plot(runtime, variable, "plot_time_series")


@tool(args_schema=PlotArguments, response_format="content_and_artifact")
def plot_spatial_field(
    runtime: ToolRuntime[ToolContext, MessagesState], variable: str | None = None
) -> tuple[str, PlotResult | PlotCheckpoint]:
    """绘制当前数据集的二维场。二维变量保留原有两轴，多维变量保留经纬度并平均其他维度。"""
    return _render_plot(runtime, variable, "plot_spatial_field")


TOOLS = (
    inspect_dataset, identify_period, plot_time_series, plot_spatial_field,
    summarize_series, power_spectrum, wavelet_analysis, preview_preprocessing, spatial_analysis,
)


@dataclass(frozen=True)
class ToolExecution:
    record: ToolCallRecord
    result: ToolResult | None = None
    checkpoint: PlotCheckpoint | None = None


def _tool_error(record: ToolCallRecord, error: ErrorDetail) -> ToolMessage:
    return ToolMessage(
        name=record.name,
        tool_call_id=record.id,
        status="error",
        content=json.dumps(
            {"error": error.model_dump(mode="json")}, ensure_ascii=False
        ),
        artifact=ToolExecution(record.model_copy(update={"error": error})),
    )


def rejected_tool_call(call_id: str | None, name: str | None) -> ToolMessage:
    assert call_id is not None and name is not None
    record = ToolCallRecord(id=call_id, name=name, duration_ms=0)
    if any(registered.name == name for registered in TOOLS):
        return _tool_error(
            record,
            ErrorDetail(
                code="INVALID_TOOL_ARGUMENTS", message="工具参数格式或取值无效。"
            ),
        )
    return _tool_error(
        record, ErrorDetail(code="UNKNOWN_TOOL", message="此工具不可用。")
    )


def record_tool_call(
    request: ToolCallRequest,
    execute: Callable[[ToolCallRequest], ToolMessage | Command],
) -> ToolMessage:
    publish = request.runtime.stream_writer if request.runtime.context.streaming else None
    message = _execute_tool_call(request, execute, publish)
    if publish:
        publish_tool_result(publish, message)
    return message


def publish_tool_result(publish: PublishProgress, message: ToolMessage) -> None:
    execution = message.artifact
    publish(ToolFinished(call=execution.record, result=execution.result, checkpoint=execution.checkpoint))


def _execute_tool_call(
    request: ToolCallRequest,
    execute: Callable[[ToolCallRequest], ToolMessage | Command],
    publish: PublishProgress | None,
) -> ToolMessage:
    """保留经过校验的参数与耗时，将完整结果保存在 ToolMessage.artifact 中。"""
    started = perf_counter()
    call = request.tool_call
    call_id = call["id"]
    assert call_id is not None
    if request.tool is None or "runtime" in call["args"]:
        return rejected_tool_call(call_id, call["name"])

    arguments: dict[str, JsonValue] = {}
    error = None
    try:
        # 记录 Pydantic 应用默认值后的参数。工具的执行和注入由 ToolNode 处理。
        try:
            parsed = request.tool.get_input_schema().model_validate(
                {**call["args"], "runtime": request.runtime}
            )
        except ValidationError as exc:
            raise AnalysisError(
                "INVALID_TOOL_ARGUMENTS", "工具参数格式或取值无效。"
            ) from exc
        arguments = parsed.model_dump(mode="json")
        if publish:
            publish(ToolStarted(call=ToolCallRecord(id=call_id, name=call["name"], arguments=arguments, duration_ms=0)))
        message = execute(request)
        if not isinstance(message, ToolMessage):
            raise TypeError("气候分析工具须返回 ToolMessage。")
    except (AnalysisError, ApiError) as exc:
        error = ErrorDetail(code=exc.code, message=str(exc), details=exc.details)
    except DatasetNotFoundError:
        error = ErrorDetail(code="DATASET_NOT_FOUND", message="当前数据集不存在。")
    except (NetCDFReadError, DatasetNodeReadError, DatasetNodeWriteError):
        error = ErrorDetail(
            code="DATASET_UNAVAILABLE", message="当前数据集无法读取或缓存。"
        )

    record = ToolCallRecord(
        id=call_id,
        name=call["name"],
        arguments=arguments,
        duration_ms=round((perf_counter() - started) * 1000, 2),
    )
    if error is not None:
        return _tool_error(record, error)
    artifact = message.artifact
    execution = (
        ToolExecution(record, checkpoint=artifact) if isinstance(artifact, PlotCheckpoint)
        else ToolExecution(record, result=artifact)
    )
    return message.model_copy(update={"artifact": execution})
