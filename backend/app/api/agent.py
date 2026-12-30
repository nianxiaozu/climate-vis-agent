"""Agent 聊天、WebSocket 事件和会话历史接口。"""

from collections.abc import Sequence
from time import perf_counter
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, Path, Query, Response, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from starlette.requests import HTTPConnection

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
from app.schemas.agent_stream import (
    AgentCommand, ChatCommand, PublishProgress, StreamCompleted, StreamError, StreamEvent,
    ToolFinished, ToolStarted, agent_command_adapter,
)
from app.services.conversation_store import ConversationBusy, ConversationNotFound
from app.services.dataset_store import DatasetNotFoundError, DatasetStore
from app.services.files import NetCDFReadError
from app.services.nodes import DatasetNodeReadError, DatasetNodeWriteError
from core.log import logger


router = APIRouter(prefix="/api/v1/agent", tags=["agent"])


def get_climate_agent(request: HTTPConnection) -> ClimateAgent | None:
    return request.app.state.climate_agent


Agent = Annotated[ClimateAgent | None, Depends(get_climate_agent)]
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
    return _resume_plot(conversation_id, turn_id, request, store, conversations)


def _resume_plot(
    conversation_id: UUID, turn_id: int, request: ResumePlotRequest,
    store: DatasetStore, conversations: Conversations, publish: PublishProgress | None = None,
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

            if publish:
                call = next((call for call in response.tool_calls if call.id == call_id), None)
                if call is not None:
                    publish(ToolStarted(call=call))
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
            if publish:
                call = next((call for call in calls if call.id == call_id), None)
                if call is not None:
                    publish(ToolFinished(call=call, result=result))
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
    publish: PublishProgress | None = None,
) -> ChatResponse:
    if agent is None:
        raise ApiError(status_code=503, code="AGENT_NOT_CONFIGURED", message="Agent 尚未配置模型。")
    try:
        return agent.chat(request, store, history, saved_plot_mappings=saved_mappings, publish=publish)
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
    agent: Agent,
) -> ChatResponse:
    return _chat(request, store, conversations, agent)


def _chat(
    request: ChatRequest, store: DatasetStore, conversations: Conversations,
    agent: ClimateAgent | None, publish: PublishProgress | None = None,
) -> ChatResponse:
    conversation_id = request.conversation_id
    saved_mappings = conversations.plot_mappings(request.context.dataset_id)
    selection = request.context.selection
    if selection is not None and selection.variable in saved_mappings:
        dimensions = merge_dimension_mapping(selection.dimensions, saved_mappings[selection.variable])
        selection = selection.model_copy(update={"dimensions": dimensions})
        request = request.model_copy(update={"context": request.context.model_copy(update={"selection": selection})})
    if conversation_id is None:
        return _run_chat(agent, request, store, saved_mappings, publish=publish)
    try:
        with conversations.lock_conversation(conversation_id, allow_missing=request.create_conversation):
            history = conversations.recent_answered(conversation_id, HISTORY_TURN_LIMIT)
            filename = _dataset_filename(request, store)
            try:
                response = _run_chat(agent, request, store, saved_mappings, history, publish)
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


async def _stream_command(
    websocket: WebSocket, command: AgentCommand, store: DatasetStore,
    conversations: Conversations, agent: ClimateAgent | None,
) -> bool:
    outbound, inbound = anyio.create_memory_object_stream[str](16)

    def publish(event: StreamEvent) -> None:
        try:
            anyio.from_thread.run(outbound.send, event.model_dump_json())
        except (anyio.BrokenResourceError, anyio.ClosedResourceError):
            # 已断开的浏览器不再接收事件，本轮仍可以写入会话历史。
            pass

    def execute() -> None:
        try:
            if isinstance(command, ChatCommand):
                response = _chat(command.request, store, conversations, agent, publish)
            else:
                response = _resume_plot(
                    command.conversation_id, command.turn_id, command.request, store, conversations, publish,
                )
            publish(StreamCompleted(response=response))
        except ApiError as exc:
            publish(StreamError(status=exc.status_code, error=ErrorDetail(
                code=exc.code, message=exc.message, details=exc.details,
            )))
        except Exception:
            logger.exception("Agent WebSocket 请求处理失败")
            publish(StreamError(status=500, error=ErrorDetail(code="INTERNAL_ERROR", message="Agent 请求处理失败。")))

    async def worker() -> None:
        async with outbound:
            await anyio.to_thread.run_sync(execute)

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(worker)
        async with inbound:
            try:
                async for event in inbound:
                    await websocket.send_text(event)
            except (WebSocketDisconnect, OSError):
                return False
    return True


def _same_origin(websocket: WebSocket) -> bool:
    """检查 WebSocket 请求的来源是否与当前主机一致。"""
    origin = websocket.headers.get("origin")
    if origin is None:
        return True
    try:
        url = urlsplit(origin)
    except ValueError:
        return False
    return url.scheme in {"http", "https"} and url.netloc.lower() == websocket.headers.get("host", "").lower()


@router.websocket("/ws")
async def agent_websocket(websocket: WebSocket, store: Store, conversations: Conversations, agent: Agent) -> None:
    if not _same_origin(websocket):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
            try:
                command = agent_command_adapter.validate_json(message.get("text") or "")
            except ValidationError:
                await websocket.send_text(StreamError(status=422, error=ErrorDetail(
                    code="VALIDATION_ERROR", message="请求参数校验失败。",
                )).model_dump_json())
                continue
            if not await _stream_command(websocket, command, store, conversations, agent):
                return
    except (WebSocketDisconnect, OSError):
        return
