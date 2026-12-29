from collections.abc import Callable
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from app.core.errors import ErrorDetail
from app.schemas.agent import ChatRequest, ChatResponse, PlotCheckpoint, ResumePlotRequest, ToolCallRecord, ToolResult


class ChatCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["chat"]
    request: ChatRequest


class ResumePlotCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["resume_plot"]
    conversation_id: UUID
    turn_id: int = Field(gt=0, le=9223372036854775807, strict=True)
    request: ResumePlotRequest


AgentCommand = Annotated[ChatCommand | ResumePlotCommand, Field(discriminator="type")]
agent_command_adapter = TypeAdapter(AgentCommand)


class ModelStarted(BaseModel):
    type: Literal["model_started"] = "model_started"


class TextDelta(BaseModel):
    type: Literal["answer_delta", "reasoning_delta"]
    text: str


class ToolStarted(BaseModel):
    type: Literal["tool_started"] = "tool_started"
    call: ToolCallRecord


class ToolFinished(BaseModel):
    type: Literal["tool_finished"] = "tool_finished"
    call: ToolCallRecord
    result: ToolResult | None = None
    checkpoint: PlotCheckpoint | None = None


class StreamCompleted(BaseModel):
    type: Literal["completed"] = "completed"
    response: ChatResponse


class StreamError(BaseModel):
    type: Literal["error"] = "error"
    status: int
    error: ErrorDetail


StreamProgress = ModelStarted | TextDelta | ToolStarted | ToolFinished
StreamEvent = StreamProgress | StreamCompleted | StreamError
PublishProgress = Callable[[StreamProgress], None]
