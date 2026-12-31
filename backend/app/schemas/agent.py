"""Agent 聊天请求、工具记录与历史结果。"""

import json
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator

from app.core.errors import ErrorDetail
from app.schemas.analysis import EmdResponse, PeriodResponse, PowerSpectrumResponse, SummaryResponse, WaveletResponse
from app.schemas.datasets import DimensionMapping, DimensionRole, Selection, VariableDataRequest, VariableDataResponse
from app.schemas.preprocess import PreprocessResponse
from app.schemas.spatial_statistics import SpatialReference, SpatialStatisticsResponse


PlotTool = Literal["plot_time_series", "plot_spatial_field"]


def unwrap_history_answer(text: str) -> str:
    """读取旧版历史信封里的正文，其他 Markdown 和 JSON 保持原样。"""
    candidate = text.strip()
    header, _, body = candidate.partition("\n")
    if header.startswith("```") and header[3:].strip().lower() in ("", "json") and body.endswith("```"):
        candidate = body[:-3].strip()
    if not candidate.startswith("{"):
        return text
    try:
        value = json.loads(candidate)
    except ValueError:
        return text
    if (
        isinstance(value, dict)
        and isinstance(value.get("answer"), str)
        and isinstance(value.get("historical_results"), list)
    ):
        return value["answer"]
    return text


class ChatReferenceDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    selection: VariableDataRequest | None = None


class ChatContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str | None = Field(default=None, pattern="^[0-9a-f]{32}$")
    selection: VariableDataRequest | None = None
    reference_datasets: list[ChatReferenceDataset] = Field(default_factory=list)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    context: ChatContext = Field(default_factory=ChatContext)
    conversation_id: UUID | None = None
    create_conversation: bool = False

    @model_validator(mode="after")
    def require_id_for_creation(self) -> "ChatRequest":
        """
        校验新建会话请求必须携带会话 ID。

        作为 Pydantic 后置校验器，在 create_conversation 为真而 conversation_id
        为空时抛出 ValueError，阻止以缺少 ID 的请求开启新会话；否则原样返回模型实例。

        Args:
            无。

        Returns:
            ChatRequest: 校验通过后的当前模型实例。
        """
        if self.create_conversation and self.conversation_id is None:
            raise ValueError("开始新会话时必须提供 conversation_id。")
        return self


class ToolCallRecord(BaseModel):
    id: str
    name: str
    arguments: dict[str, JsonValue] = Field(default_factory=dict)
    duration_ms: float
    error: ErrorDetail | None = None


class DatasetField(BaseModel):
    name: str
    dimensions: list[str]
    shape: list[int]
    dtype: str
    units: str | None
    calendar: str | None


class DatasetInspection(BaseModel):
    filename: str
    variable_count: int
    coordinate_count: int
    variables: list[DatasetField]
    coordinates: list[DatasetField]


class DatasetInspectionResult(BaseModel):
    tool_call_id: str
    tool: Literal["inspect_dataset"] = "inspect_dataset"
    dataset_id: str
    data: DatasetInspection


class AnalysisResult(BaseModel):
    tool_call_id: str
    dataset_id: str
    selection: VariableDataRequest
    input_result_id: str | None = None


class PeriodResult(AnalysisResult):
    tool: Literal["identify_period"] = "identify_period"
    data: PeriodResponse


class SummaryResult(AnalysisResult):
    tool: Literal["summarize_series"] = "summarize_series"
    data: SummaryResponse


class PowerSpectrumResult(AnalysisResult):
    tool: Literal["power_spectrum"] = "power_spectrum"
    period_range: tuple[float, float] | None
    data: PowerSpectrumResponse


class WaveletResult(AnalysisResult):
    tool: Literal["wavelet_analysis"] = "wavelet_analysis"
    period_range: tuple[int, int] | None
    data: WaveletResponse


class EmdResult(AnalysisResult):
    tool: Literal["emd_decomposition"] = "emd_decomposition"
    data: EmdResponse


class SpatialResult(AnalysisResult):
    tool: Literal["spatial_analysis"] = "spatial_analysis"
    reference: SpatialReference | None = None
    reference_filename: str | None = None
    data: SpatialStatisticsResponse


class PreprocessingResult(BaseModel):
    tool_call_id: str
    tool: Literal["preview_preprocessing"] = "preview_preprocessing"
    dataset_id: str
    selection: Selection
    data: PreprocessResponse
    result_id: str | None = None


class PlotSelection(BaseModel):
    tool_call_id: str
    tool: PlotTool
    dataset_id: str
    selection: VariableDataRequest
    dimension_options: dict[DimensionRole, list[str]] = Field(default_factory=dict)
    required_roles: list[DimensionRole] | None = None


class PlotResult(PlotSelection):
    data: VariableDataResponse


class PlotCheckpoint(PlotSelection):
    pass


class ResumePlotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_call_id: str = Field(min_length=1)
    dimensions: DimensionMapping = Field(min_length=1)
    replace: bool = False


ToolResult = Annotated[
    DatasetInspectionResult | PeriodResult | PlotResult | PowerSpectrumResult
    | EmdResult | SpatialResult | SummaryResult | WaveletResult | PreprocessingResult,
    Field(discriminator="tool"),
]


class ChatTimelineReply(BaseModel):
    type: Literal["reply"] = "reply"
    text: Annotated[str, AfterValidator(unwrap_history_answer)]


class ChatTimelineTool(BaseModel):
    type: Literal["tool"] = "tool"
    id: str


ChatTimelineEntry = Annotated[ChatTimelineReply | ChatTimelineTool, Field(discriminator="type")]


class ChatResponse(BaseModel):
    status: Literal["completed", "limit_reached", "awaiting_mapping"]
    answer: Annotated[str, AfterValidator(unwrap_history_answer)]
    reasoning_summary: str | None = None
    timeline: list[ChatTimelineEntry] = Field(default_factory=list)
    tool_calls: list[ToolCallRecord]
    results: list[ToolResult]
    plot_checkpoints: list[PlotCheckpoint] = Field(default_factory=list)
    turn_id: int | None = None


class Conversation(BaseModel):
    id: UUID
    title: str
    updated_at: datetime


class ConversationTurn(BaseModel):
    id: int
    message: str
    context: ChatContext
    filename: str | None
    created_at: datetime
    response: ChatResponse | None
    error: ErrorDetail | None


class ConversationHistory(BaseModel):
    turns: list[ConversationTurn]
    next_before: int | None
