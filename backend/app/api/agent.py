"""同步 Agent 聊天和会话历史接口。"""

from collections.abc import Sequence
from time import perf_counter
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.agent.model import ModelError, ModelTimeout
from app.agent.plotting import resume_plot
from app.agent.runner import HISTORY_TURN_LIMIT, ClimateAgent
from app.api.datasets import Store
from app.api.dependencies import Conversations
from app.core.errors import ApiError, ErrorDetail, ErrorResponse
from app.processing.selection import merge_dimension_mapping
from app.schemas.agent import (
    ChatRequest, ChatResponse, Conversation, ConversationHistory, ConversationTurn,
    PlotResult, ResumePlotRequest,
)
from app.schemas.datasets import DimensionMapping
from app.services.conversation_store import ConversationBusy, ConversationNotFound
from app.services.dataset_store import DatasetNotFoundError, DatasetStore
from app.services.files import NetCDFReadError
from app.services.nodes import DatasetNodeReadError, DatasetNodeWriteError


router = APIRouter(prefix="/api/v1/agent", tags=["agent"])


def get_climate_agent(request: Request) -> ClimateAgent | None:
    return request.app.state.climate_agent


NOT_FOUND = {404: {"model": ErrorResponse, "description": "会话不存在"}}
BUSY = {409: {"model": ErrorResponse, "description": "会话正在处理消息"}}


def _missing_conversation() -> ApiError:
    return ApiError(status_code=404, code="CONVERSATION_NOT_FOUND", message="会话不存在。")


def _busy_conversation() -> ApiError:
    return ApiError(
        status_code=409, code="CONVERSATION_BUSY", message="请等待该会话中的消息处理完成。"
    )


@router.get("/conversations", summary="列出会话")
def list_conversations(conversations: Conversations) -> list[Conversation]:
    return conversations.list_conversations()


@router.delete(
    "/conversations/{conversation_id}", status_code=204,
    summary="删除会话及其历史", responses={**NOT_FOUND, **BUSY},
)
def delete_conversation(conversation_id: UUID, conversations: Conversations) -> Response:
    try:
        conversations.delete(conversation_id)
    except ConversationNotFound as exc:
        raise _missing_conversation() from exc
    except ConversationBusy as exc:
        raise _busy_conversation() from exc
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}/turns", summary="读取会话历史", responses=NOT_FOUND)
def conversation_history(
    conversation_id: UUID,
    conversations: Conversations,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    before: Annotated[int | None, Query(gt=0, le=9223372036854775807)] = None,
) -> ConversationHistory:
    try:
        return conversations.history(conversation_id, limit, before)
    except ConversationNotFound as exc:
        raise _missing_conversation() from exc


@router.post(
    "/conversations/{conversation_id}/turns/{turn_id}/resume-plot",
    summary="确认维度角色映射并继续绘图", responses={**NOT_FOUND, **BUSY},
)
def resume_conversation_plot(
    conversation_id: UUID,
    turn_id: Annotated[int, Path(gt=0, le=9223372036854775807)],
    request: ResumePlotRequest,
    store: Store,
    conversations: Conversations,
) -> ChatResponse:
    try:
        with conversations.lock_conversation(conversation_id):
            response = conversations.turn_response(conversation_id, turn_id)
            if response is None:
                raise ApiError(status_code=404, code="TURN_NOT_FOUND", message="找不到该轮对话。")

            call_id = request.tool_call_id
            checkpoint = next((item for item in response.plot_checkpoints if item.tool_call_id == call_id), None)
            existing = next((
                item for item in response.results if isinstance(item, PlotResult) and item.tool_call_id == call_id
            ), None)
            target = existing if request.replace else checkpoint
            if target is None:
                if not request.replace and existing is not None and all(
                    existing.selection.dimensions.get(role) == dim for role, dim in request.dimensions.items()
                ):
                    return response
                raise ApiError(status_code=404, code="PLOT_CHECKPOINT_NOT_FOUND", message="找不到待续画的图表。")

            started = perf_counter()
            result = resume_plot(store, target, request.dimensions)
            duration_ms = (perf_counter() - started) * 1000
            remaining = [item for item in response.plot_checkpoints if item.tool_call_id != call_id]
            calls = [
                call.model_copy(update={"duration_ms": round(call.duration_ms + duration_ms, 2)})
                if call.id == call_id else call
                for call in response.tool_calls
            ]
            results = [result if item.tool_call_id == call_id else item for item in response.results]
            if existing is None:
                results.append(result)
            updated = response.model_copy(update={
                "status": "completed" if response.status == "awaiting_mapping" and not remaining else response.status,
                "answer": response.answer if remaining else "已按确认的维度角色映射绘制图表。",
                "tool_calls": calls,
                "results": results,
                "plot_checkpoints": remaining,
            })
            conversations.save_plot_confirmation(conversation_id, turn_id, updated, result, request.dimensions)
            return updated
    except ConversationNotFound as exc:
        raise _missing_conversation() from exc
    except ConversationBusy as exc:
        raise _busy_conversation() from exc
    except DatasetNotFoundError as exc:
        raise ApiError(status_code=404, code="DATASET_NOT_FOUND", message="原绘图数据集不存在。") from exc
    except (NetCDFReadError, DatasetNodeReadError, DatasetNodeWriteError) as exc:
        raise ApiError(status_code=500, code="DATASET_UNAVAILABLE", message="原绘图数据集无法读取或缓存。") from exc


def _run_chat(
    agent: ClimateAgent | None, request: ChatRequest, store: DatasetStore,
    saved_mappings: dict[str, DimensionMapping], history: Sequence[ConversationTurn] = (),
) -> ChatResponse:
    if agent is None:
        raise ApiError(status_code=503, code="AGENT_NOT_CONFIGURED", message="Agent 尚未配置模型。")
    try:
        return agent.chat(request, store, history, saved_plot_mappings=saved_mappings)
    except ModelTimeout as exc:
        raise ApiError(status_code=504, code="MODEL_TIMEOUT", message=str(exc)) from exc
    except ModelError as exc:
        raise ApiError(status_code=502, code="MODEL_ERROR", message=str(exc)) from exc


def _dataset_filename(request: ChatRequest, store: DatasetStore) -> str | None:
    if request.context.dataset_id is None:
        return None
    try:
        return store.get_filename(request.context.dataset_id)
    except DatasetNotFoundError:
        return None


@router.post(
    "/chat",
    summary="使用当前数据选择进行同步 Agent 聊天",
    responses={
        **NOT_FOUND,
        **BUSY,
        502: {"model": ErrorResponse, "description": "模型响应失败"},
        503: {"model": ErrorResponse, "description": "模型尚未配置"},
        504: {"model": ErrorResponse, "description": "模型响应超时"},
    },
)
def chat(
    request: ChatRequest, store: Store, conversations: Conversations,
    agent: Annotated[ClimateAgent | None, Depends(get_climate_agent)],
) -> ChatResponse:
    conversation_id = request.conversation_id
    saved_mappings = conversations.plot_mappings(request.context.dataset_id)
    selection = request.context.selection
    if selection is not None and selection.variable in saved_mappings:
        dimensions = merge_dimension_mapping(selection.dimensions, saved_mappings[selection.variable])
        selection = selection.model_copy(update={"dimensions": dimensions})
        request = request.model_copy(update={"context": request.context.model_copy(update={"selection": selection})})
    if conversation_id is None:
        return _run_chat(agent, request, store, saved_mappings)
    try:
        with conversations.lock_conversation(conversation_id, allow_missing=request.create_conversation):
            history = conversations.recent_answered(conversation_id, HISTORY_TURN_LIMIT)
            filename = _dataset_filename(request, store)
            try:
                response = _run_chat(agent, request, store, saved_mappings, history)
            except ApiError as exc:
                conversations.save_turn(
                    conversation_id, request, filename,
                    error=ErrorDetail(code=exc.code, message=exc.message, details=exc.details),
                )
                raise
            turn_id = conversations.save_turn(conversation_id, request, filename, response=response)
            return response.model_copy(update={"turn_id": turn_id})
    except ConversationNotFound as exc:
        raise _missing_conversation() from exc
    except ConversationBusy as exc:
        raise _busy_conversation() from exc
