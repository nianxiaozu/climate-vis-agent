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
    EmdResult,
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
    EmdOptions,
    EmdRequest,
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
from app.services.analysis import AnalysisError, get_emd, get_period, get_power_spectrum, get_summary, get_wavelet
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
        """
        返回当前上下文中的数据集标识，缺失时报错。

        供各工具在读取元数据或执行计算前统一校验数据集是否已选择，
        dataset_id 为 None 时抛出 MISSING_DATASET 的 AnalysisError。

        Args:
            无。

        Returns:
            str: 当前数据集标识。
        """
        if self.dataset_id is None:
            raise AnalysisError("MISSING_DATASET", "请先选择要分析的数据集。")
        return self.dataset_id

    def require_selection(self) -> VariableDataRequest:
        """
        返回当前工作台的变量选择，缺失时报错。

        用于统一取得 VariableDataRequest；selection 为 None 时抛出 MISSING_SELECTION 的 AnalysisError，
        提示用户先选择要分析的变量。

        Args:
            无。

        Returns:
            VariableDataRequest: 当前工作台的变量数据选择。
        """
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
        """
        校验小波分析的周期范围下限必须小于上限。

        作为 pydantic 字段校验器作用于 period_range；值为 None 时原样通过，
        否则下限大于或等于上限时抛出 ValueError，由参数校验转换为工具错误信息。

        Args:
            value (tuple[int, int] | None): 待校验的最短与最长周期；None 表示不限定周期范围。

        Returns:
            tuple[int, int] | None: 通过校验的周期范围或 None。
        """
        if value is not None and value[0] >= value[1]:
            raise ValueError("周期下限必须小于上限。")
        return value


class EmdArguments(AnalysisArguments, EmdOptions):
    pass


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
    """
    把变量元数据整理成受限的字段描述列表。

    先按名称是否为 preferred 排序，让当前变量或时间坐标排在前面，再最多取 20 条；
    每条只保留名称、维度、形状、dtype 以及截短到 120 字的 units 与 calendar，
    避免把完整属性字典和过多字段发送给模型。

    Args:
        fields (list[VariableMetadata]): 变量或坐标的元数据列表。
        preferred (str | None): 需要优先展示的字段名；为 None 时保持原有顺序。

    Returns:
        list[DatasetField]: 可直接写入数据集检视结果的字段描述列表。
    """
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
    """
    检视当前数据集的变量、坐标、维度、形状与单位信息。

    这是 LangChain 工具，先断言已注入 tool_call_id 并要求上下文已选择数据集，
    再读取元数据生成 DatasetInspection：统计变量与坐标数量，用 describe_fields 优先展示当前选择变量和时间坐标。
    返回供模型阅读的 JSON 文本，以及保存在 ToolMessage.artifact 中的 DatasetInspectionResult，
    后者携带调用 ID 与数据集标识供前端和会话历史使用。

    Args:
        runtime (ToolRuntime[ToolContext, MessagesState]): 由 ToolNode 注入的运行时，提供上下文、状态和调用 ID。

    Returns:
        tuple[str, DatasetInspectionResult]: 检视结果的 JSON 文本与结构化结果对象。
    """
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
    """
    按 result_id 找回属于当前数据集的预处理结果。

    先查上下文的 previous_preprocessing 映射（来自历史轮次），再倒序扫描当前状态消息中的
    ToolExecution artifact，用本轮刚产生的同名 result_id 结果覆盖它，以支持链式调用。
    找不到或结果所属数据集与当前数据集不一致时抛出 INPUT_RESULT_NOT_FOUND，提示先成功执行预处理。

    Args:
        runtime (ToolRuntime[ToolContext, MessagesState]): 工具运行时，提供上下文与当前消息状态。
        input_result_id (str): 待引用的预处理结果编号。

    Returns:
        PreprocessingResult: 与当前数据集匹配的预处理结果。
    """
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
    """
    为分析工具准备变量切片请求与预处理缓存键。

    未引用预处理结果时直接取工作台选择，并在给出 reduce_dims 时覆盖其归约维度；
    引用结果时先找回预处理结果，未指定归约维度时沿用当前选择的设置（变量需相同），
    需要一维序列时再自动平均除时间轴外所有长度大于 1 的维度。
    因为预处理已完成范围切片，这里只重设变量、维度映射与归约维度，不再传时间与空间范围。

    Args:
        runtime (ToolRuntime[ToolContext, MessagesState]): 工具运行时，提供上下文与消息状态。
        input_result_id (str | None): 预处理结果编号；为 None 时使用工作台当前选择。
        reduce_dims (list[str] | None): 显式指定要平均的维度；为 None 时按上述规则推断。
        requires_1d (bool): 仅关键字参数，后续分析是否要求一维序列。

    Returns:
        tuple[VariableDataRequest, str | None]: 变量数据请求与可选的预处理缓存键。
    """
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
    """
    识别时间序列中的周期，返回模型可读的摘要与完整结果。

    工具要求上下文已选择数据集；通过 _analysis_input 取得强制一维的请求，
    再用 PeriodRequest 调用 get_period。发给模型的 JSON 排除缓存字段，
    引用预处理结果时补充 input_result_id 与实际归约维度；PeriodResult 作为 artifact 保留完整数据。
    需要一维等间隔时间序列，周期单位与分析时间轴一致。

    Args:
        runtime (ToolRuntime[ToolContext, MessagesState]): 由 ToolNode 注入的工具运行时。
        input_result_id (str | None): 可选的预处理结果编号，省略时分析当前原变量。
        reduce_dims (list[str] | None): 可选的要平均的实际维度名。
        options (Any): 其余 PeriodArguments 选项，如 method、period_range、significance_level。

    Returns:
        tuple[str, PeriodResult]: 周期结果的 JSON 文本与结构化周期结果。
    """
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
    """
    计算一维序列的描述统计、分位数与直方图并生成摘要。

    工具先校验数据集，通过 _analysis_input 取得强制一维的请求，再调用 get_summary 构造 SummaryResult；
    发给模型的文本是 analysis_summary 的 JSON，完整统计结果保存在 artifact 中。
    支持分析原始选择或引用预处理结果，允许不规则采样并单独计数缺测，分位数与分箱数由 options 控制。

    Args:
        runtime (ToolRuntime[ToolContext, MessagesState]): 由 ToolNode 注入的工具运行时。
        input_result_id (str | None): 可选的预处理结果编号，省略时分析当前原变量。
        reduce_dims (list[str] | None): 可选的要平均的实际维度名。
        options (Any): 其余 SummaryArguments 选项，如 quantiles、bins。

    Returns:
        tuple[str, SummaryResult]: 统计摘要 JSON 文本与结构化统计结果。
    """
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
    """
    解析空间双变量分析所需的参考变量选择与文件名。

    方法不需要参考变量时，若仍传入 reference 或 filename 则报 INVALID_TOOL_ARGUMENTS，否则返回两个 None。
    需要参考时，指定 filename 就从聊天上下文的参考数据集中按名称或编号定位并改用其选择与数据集；
    未指定 reference 时要求上下文中恰好有一个已选变量的参考文件，否则报 MISSING_REFERENCE_SELECTION。
    随后合并基础选择与显式参考选择，按方法选 time 或 lat/lon 角色，
    仅在同一数据集时复用工作台保存的映射，并调用 prepare_selection 检查实际轴与维度后构造 SpatialReference。

    Args:
        context (ToolContext): 工具上下文，含当前选择、参考数据集与保存的维度映射。
        dataset_id (str): 当前目标数据集标识，用于判断是否跨文件比较。
        options (SpatialStatisticsOptions): 已解析的空间分析选项，通过 needs_reference 与 method 决定行为。
        reference (VariableDataRequest | None): 用户显式指定的同文件参考变量选择。
        filename (str | None): 用户指定的跨文件参考数据集文件名或编号。

    Returns:
        tuple[SpatialReference | None, str | None]: 参考变量引用与参考文件名；不需要参考时为 (None, None)。
    """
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
    """
    执行空间统计分析并返回摘要与完整结果。

    支持 EOF、空间趋势与 MK 检验、线性回归、Theil–Sen、相关及滞后相关、型态相关、偏度与峰度等方法。
    先解析选项并确定维度角色：型态相关需 lat/lon，其余方法需 time/lat/lon。
    引用预处理结果时校验 target 变量一致、以结果维度构造基础选择并取得缓存键；否则用工作台选择与变量轴信息。
    经 combine_selection、prepare_selection 与 _spatial_reference 得到目标与参考选择，
    再用 SpatialStatisticsRequest 调用 get_spatial_statistics；发给模型的是 analysis_summary 的 JSON，
    SpatialResult 保留完整图层数据及参考文件名。

    Args:
        runtime (ToolRuntime[ToolContext, MessagesState]): 由 ToolNode 注入的工具运行时。
        target (VariableDataRequest | None): 用户明确指定的目标变量、维度或范围。
        reference (VariableDataRequest | None): 同文件比较时的参考变量选择。
        reference_dataset (str | None): 跨文件比较时聊天上下文中的参考文件名或编号。
        input_result_id (str | None): 可选的预处理结果编号。
        reduce_dims (list[str] | None): 可选的要平均的实际维度名。
        options (Any): 其余 SpatialArguments 选项，如 method、modes、lags、significance_level。

    Returns:
        tuple[str, SpatialResult]: 空间分析摘要 JSON 文本与结构化空间结果。
    """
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
    """
    计算功率谱并输出摘要与完整结果。

    按 method 是否为 redfit 决定是否强制一维序列，通过 _analysis_input 取得选择和预处理缓存键，
    再构造 PowerSpectrumRequest 调用 get_power_spectrum。发给模型的文本是 analysis_summary 的 JSON，
    PowerSpectrumResult 保留完整频率、功率与阈值数据以及请求的周期范围。
    周期图支持逐格点计算，REDFIT 只允许一维序列。

    Args:
        runtime (ToolRuntime[ToolContext, MessagesState]): 由 ToolNode 注入的工具运行时。
        input_result_id (str | None): 可选的预处理结果编号，省略时分析当前原变量。
        reduce_dims (list[str] | None): 可选的要平均的实际维度名。
        options (Any): 其余 PowerSpectrumArguments 选项，如 method、missing、mctest、nsim。

    Returns:
        tuple[str, PowerSpectrumResult]: 功率谱摘要 JSON 文本与结构化功率谱结果。
    """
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
    """
    执行小波分析并输出摘要与完整结果。

    工具要求上下文已选择数据集，通过 _analysis_input 取得强制一维等间隔序列的请求，
    再用 WaveletRequest 调用 get_wavelet，并把请求的周期范围写入 WaveletResult。
    发给模型的文本是 analysis_summary 的 JSON，完整的小波功率与显著性数据保存在 artifact 中。

    Args:
        runtime (ToolRuntime[ToolContext, MessagesState]): 由 ToolNode 注入的工具运行时。
        input_result_id (str | None): 可选的预处理结果编号，省略时分析当前原变量。
        reduce_dims (list[str] | None): 可选的要平均的实际维度名。
        options (Any): 其余 WaveletArguments 选项，如 mother、period_range、missing、significance_level。

    Returns:
        tuple[str, WaveletResult]: 小波分析摘要 JSON 文本与结构化小波结果。
    """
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


@tool(args_schema=EmdArguments, response_format="content_and_artifact")
def emd_decomposition(
    runtime: ToolRuntime[ToolContext, MessagesState],
    input_result_id: str | None = None,
    reduce_dims: list[str] | None = None,
    **options: Any,
) -> tuple[str, EmdResult]:
    """分解一维序列为 EMD 或 EEMD 分量，返回各分量的原始方差占比和归一化方差占比。"""
    assert runtime.tool_call_id is not None
    context = runtime.context
    dataset_id = context.require_dataset()
    selection, preprocess_key = _analysis_input(runtime, input_result_id, reduce_dims, requires_1d=True)
    request = EmdRequest(selection=selection, **options)
    result = EmdResult(
        tool_call_id=runtime.tool_call_id, dataset_id=dataset_id, selection=request.selection,
        input_result_id=input_result_id,
        data=get_emd(context.store, dataset_id, request, preprocess_key=preprocess_key),
    )
    return json.dumps(analysis_summary(result), ensure_ascii=False), result


@tool(args_schema=PreprocessingArguments, response_format="content_and_artifact")
def preview_preprocessing(
    runtime: ToolRuntime[ToolContext, MessagesState], operations: list[PreprocessStep]
) -> tuple[str, PreprocessingResult]:
    """
    预览按顺序执行的时间序列预处理并生成可引用的结果编号。

    先去掉工作台选择中的 reduce_dims 转为 Selection，再逐个把操作转为 OperationSpec：
    操作未给 dim 时沿用已映射的时间轴，仍无法确定则抛出 MISSING_ROLE_DIMENSION 并指明操作序号与名称。
    调用 get_preprocess 完成去趋势、标准化、滑动平均或去季节循环，保留未操作的维度；
    结果用 uuid4 生成的 result_id 标识，供后续分析通过 input_result_id 链式引用，
    发给模型的文本为 analysis_summary 的 JSON。

    Args:
        runtime (ToolRuntime[ToolContext, MessagesState]): 由 ToolNode 注入的工具运行时。
        operations (list[PreprocessStep]): 按顺序执行的预处理操作及其参数与可选维度。

    Returns:
        tuple[str, PreprocessingResult]: 预处理摘要 JSON 文本与含 result_id 的结构化结果。
    """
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
    """
    执行一次绘图并生成给模型的文本与对应结果对象。

    从运行时上下文取出数据集存储、数据集标识、当前选择和保存的绘图维度映射，
    调用 plot_variable 完成变量选择与维度映射；结果若是等待用户确认映射的检查点，
    则返回中文提示文本，否则返回 plot_summary 的 JSON 文本。两种情况都把结果原样作为 artifact 返回。

    Args:
        runtime (ToolRuntime[ToolContext, MessagesState]): 由 ToolNode 注入的工具运行时。
        variable (str | None): 工作台未选变量时由用户指定的变量名。
        tool_name (PlotTool): 绘图工具名，决定保留时间轴还是经纬度轴。

    Returns:
        tuple[str, PlotResult | PlotCheckpoint]: 给模型的提示或摘要文本，以及绘图结果或映射检查点。
    """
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
    """
    绘制当前数据集的时间序列图。

    这是 LangChain 工具，直接委托 _render_plot 以 plot_time_series 工具名执行；
    保留时间轴，对其余维度做等权平均，维度不明确时由前端提示用户确认映射。

    Args:
        runtime (ToolRuntime[ToolContext, MessagesState]): 由 ToolNode 注入的工具运行时。
        variable (str | None): 工作台未选变量时由用户指定的变量名。

    Returns:
        tuple[str, PlotResult | PlotCheckpoint]: 绘图摘要文本与绘图结果或映射检查点。
    """
    return _render_plot(runtime, variable, "plot_time_series")


@tool(args_schema=PlotArguments, response_format="content_and_artifact")
def plot_spatial_field(
    runtime: ToolRuntime[ToolContext, MessagesState], variable: str | None = None
) -> tuple[str, PlotResult | PlotCheckpoint]:
    """
    绘制当前数据集的二维空间场图。

    这是 LangChain 工具，直接委托 _render_plot 以 plot_spatial_field 工具名执行；
    二维变量保留原有两轴，多维变量保留经纬度并平均其他维度，单点维度不计入二维场轴。

    Args:
        runtime (ToolRuntime[ToolContext, MessagesState]): 由 ToolNode 注入的工具运行时。
        variable (str | None): 工作台未选变量时由用户指定的变量名。

    Returns:
        tuple[str, PlotResult | PlotCheckpoint]: 绘图摘要文本与绘图结果或映射检查点。
    """
    return _render_plot(runtime, variable, "plot_spatial_field")


TOOLS = (
    inspect_dataset, identify_period, plot_time_series, plot_spatial_field,
    summarize_series, power_spectrum, wavelet_analysis, emd_decomposition, preview_preprocessing, spatial_analysis,
)


@dataclass(frozen=True)
class ToolExecution:
    record: ToolCallRecord
    result: ToolResult | None = None
    checkpoint: PlotCheckpoint | None = None


def _tool_error(record: ToolCallRecord, error: ErrorDetail) -> ToolMessage:
    """
    把失败的工具调用构造为带错误详情的 ToolMessage。

    消息状态设为 error、名称与调用 ID 取自记录，正文为包含 error.model_dump 的 JSON；
    artifact 中保存一份把错误详情回填进记录副本的 ToolExecution，便于前端和会话历史展示失败原因。

    Args:
        record (ToolCallRecord): 本次工具调用的记录，提供 id、name 与耗时。
        error (ErrorDetail): 结构化错误详情，含错误码与说明。

    Returns:
        ToolMessage: 状态为 error 且携带 ToolExecution artifact 的工具消息。
    """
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
    """
    为被拒绝的工具调用生成对应的错误消息。

    先断言调用 ID 与名称非空，并以 0 耗时建立调用记录；
    名称在 TOOLS 中已注册时视为参数格式或取值无效，返回 INVALID_TOOL_ARGUMENTS 错误，
    否则返回 UNKNOWN_TOOL 错误，两种情况都经 _tool_error 包装成 ToolMessage。

    Args:
        call_id (str | None): 模型返回的调用 ID，须非空。
        name (str | None): 模型返回的工具名称，须非空。

    Returns:
        ToolMessage: 说明拒绝原因并携带 ToolExecution artifact 的工具消息。
    """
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
    """
    包装 ToolNode 的工具执行以统一记录与发布调用结果。

    从请求运行时按 streaming 开关取 stream_writer，调用 _execute_tool_call 得到消息，
    若处于流式模式再通过 publish_tool_result 推送 tool_finished 事件，最后把消息交回 ToolNode。

    Args:
        request (ToolCallRequest): 本次工具调用请求，含调用信息与运行时。
        execute (Callable[[ToolCallRequest], ToolMessage | Command]): ToolNode 提供的实际执行回调。

    Returns:
        ToolMessage: 执行或失败后生成的工具消息。
    """
    publish = request.runtime.stream_writer if request.runtime.context.streaming else None
    message = _execute_tool_call(request, execute, publish)
    if publish:
        publish_tool_result(publish, message)
    return message


def publish_tool_result(publish: PublishProgress, message: ToolMessage) -> None:
    """
    推送工具执行完成的流式进度事件。

    从消息 artifact 中取出 ToolExecution，构造 ToolFinished 事件并携带调用记录、结果与绘图检查点，
    通过 publish 回调发送；完整结果仍留在消息 artifact 中，此处不返回数据。

    Args:
        publish (PublishProgress): 流式进度发布回调。
        message (ToolMessage): 已完成的工具消息，其 artifact 应为 ToolExecution。

    Returns:
        None: 无返回值。
    """
    execution = message.artifact
    publish(ToolFinished(call=execution.record, result=execution.result, checkpoint=execution.checkpoint))


def _execute_tool_call(
    request: ToolCallRequest,
    execute: Callable[[ToolCallRequest], ToolMessage | Command],
    publish: PublishProgress | None,
) -> ToolMessage:
    """
    执行单次工具调用，记录校验后的参数、耗时与完整结果。

    用 perf_counter 计时，工具缺失或参数中试图注入 runtime 时直接拒绝调用；
    否则把模型参数与注入的运行时一起交给输入 schema 校验，把 ValidationError 转换为 INVALID_TOOL_ARGUMENTS，
    并记录应用默认值后的参数用于展示。流式模式下先发布 tool_started 再执行回调，
    要求回调返回 ToolMessage；AnalysisError、ApiError 及数据集读取或缓存异常被转换为对应 ErrorDetail。
    最后把耗时写入 ToolCallRecord，出错时返回错误消息，正常时把结果或绘图检查点包进 ToolExecution
    写回消息 artifact，从而保留完整数组给前端与会话历史。

    Args:
        request (ToolCallRequest): 本次工具调用请求，含调用信息、工具定义与运行时。
        execute (Callable[[ToolCallRequest], ToolMessage | Command]): ToolNode 提供的实际执行回调。
        publish (PublishProgress | None): 流式进度回调；为 None 时不发布 tool_started 事件。

    Returns:
        ToolMessage: 成功或失败的工具消息，artifact 为 ToolExecution。
    """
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
