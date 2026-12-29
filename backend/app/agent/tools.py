"""LangChain 工具从运行上下文读取数据选择，直接调用科学服务。"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Annotated, Any, Literal

from langchain.messages import ToolMessage
from langchain.tools import InjectedToolArg, ToolRuntime, tool
from langgraph.graph import MessagesState
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field, JsonValue, PositiveInt, ValidationError, field_validator

from app.agent.plotting import plot_summary, plot_variable
from app.agent.result_summaries import analysis_summary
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
    WaveletRequest,
)
from app.schemas.datasets import DimensionMapping, Selection, VariableDataRequest, VariableMetadata
from app.schemas.preprocess import OperationSpec, PreprocessRequest
from app.services.analysis import AnalysisError, get_period, get_power_spectrum, get_wavelet
from app.services.dataset_store import DatasetNotFoundError, DatasetStore
from app.services.files import NetCDFReadError
from app.services.nodes import DatasetNodeReadError, DatasetNodeWriteError
from app.services.preprocess_service import get_preprocess


@dataclass(frozen=True)
class ToolContext:
    store: DatasetStore
    selection: VariableDataRequest | None
    dataset_id: str | None
    saved_plot_mappings: dict[str, DimensionMapping] = field(default_factory=dict)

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


class PeriodArguments(ToolArguments):
    method: PeriodMethod | Literal["both"] = "spectral_peak"
    period_range: PeriodRange | None = Field(
        default=None,
        description="最短和最长周期，单位与分析时间轴一致。单位不明确时先澄清。",
    )
    significance_level: ConfidenceLevel = Field( # type: ignore
        default=0.95, description="显著性水平，取值为 0.9，0.95，0.99。"
    )


class PlotArguments(ToolArguments):
    variable: str | None = Field(
        default=None, min_length=1, description="工作台未选变量时，可传入用户指定的变量名。"
    )


class PowerSpectrumArguments(ToolArguments):
    method: Literal["periodogram", "redfit"] = "periodogram"
    period_range: PeriodRange | None = Field(default=None, description="最短和最长周期，单位与所选时间轴一致。")
    missing: Literal["error", "linear", "drop"] = Field(default="error", description="drop 仅供 REDFIT。")
    mctest: bool = Field(default=False, description="是否使用蒙特卡洛显著性阈值。")
    nsim: int = Field(default=1000, strict=True, ge=1, description="红噪声模拟次数。")
    significance_level: ConfidenceLevel = 0.95 # type: ignore
    n50: int = Field(default=1, strict=True, ge=1, description="50% 重叠的分段数。")
    iwin: Literal["rectangular", "welch", "hanning", "triangular", "blackmanharris"] = "rectangular"


class WaveletArguments(ToolArguments):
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


@tool(args_schema=PeriodArguments, response_format="content_and_artifact")
def identify_period(
    runtime: ToolRuntime[ToolContext, MessagesState], **options: Any
) -> tuple[str, PeriodResult]:
    """在当前选择的一维、等间隔时间序列上识别周期并进行显著性检验。"""
    assert runtime.tool_call_id is not None
    context = runtime.context
    dataset_id = context.require_dataset()
    if context.selection is None:
        raise AnalysisError("MISSING_SELECTION", "请先选择要分析的变量及其时间维度。")

    request = PeriodRequest(selection=context.selection, **options)
    result = get_period(context.store, dataset_id, request)
    return result.model_dump_json(exclude={"cache_key", "cache_hit"}), PeriodResult(
        tool_call_id=runtime.tool_call_id,
        dataset_id=dataset_id,
        selection=context.selection,
        data=result,
    )


@tool(args_schema=PowerSpectrumArguments, response_format="content_and_artifact")
def power_spectrum(
    runtime: ToolRuntime[ToolContext, MessagesState], **options: Any
) -> tuple[str, PowerSpectrumResult]:
    """对当前选中的变量计算周期图或 REDFIT 功率谱及 AR(1) 显著性阈值。周期图支持逐格点计算，REDFIT 需要一维序列。"""
    assert runtime.tool_call_id is not None
    context = runtime.context
    dataset_id = context.require_dataset()
    request = PowerSpectrumRequest(selection=context.require_selection(), **options)
    result = PowerSpectrumResult(
        tool_call_id=runtime.tool_call_id, dataset_id=dataset_id, selection=request.selection,
        period_range=request.period_range, data=get_power_spectrum(context.store, dataset_id, request),
    )
    return json.dumps(analysis_summary(result), ensure_ascii=False), result


@tool(args_schema=WaveletArguments, response_format="content_and_artifact")
def wavelet_analysis(
    runtime: ToolRuntime[ToolContext, MessagesState], **options: Any
) -> tuple[str, WaveletResult]:
    """在当前选中的一维等间隔时间序列上执行连续小波分析，生成局部功率、影响锥和全局小波谱。"""
    assert runtime.tool_call_id is not None
    context = runtime.context
    dataset_id = context.require_dataset()
    request = WaveletRequest(selection=context.require_selection(), **options)
    result = WaveletResult(
        tool_call_id=runtime.tool_call_id, dataset_id=dataset_id, selection=request.selection,
        period_range=request.period_range, data=get_wavelet(context.store, dataset_id, request),
    )
    return json.dumps(analysis_summary(result), ensure_ascii=False), result


@tool(args_schema=PreprocessingArguments, response_format="content_and_artifact")
def preview_preprocessing(
    runtime: ToolRuntime[ToolContext, MessagesState], operations: list[PreprocessStep]
) -> tuple[str, PreprocessingResult]:
    """按给定顺序在当前变量上预览去趋势、标准化、滑动平均或去季节循环，保留未操作的维度。"""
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
    power_spectrum, wavelet_analysis, preview_preprocessing,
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
