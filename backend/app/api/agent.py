"""同步 Agent 聊天和会话历史接口。"""

from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.agent.model import ModelError, ModelTimeout
from app.agent.runner import HISTORY_TURN_LIMIT, ClimateAgent
from app.api.datasets import Store
from app.core.errors import ApiError, ErrorDetail, ErrorResponse
from app.schemas.agent import ChatRequest, ChatResponse, Conversation, ConversationHistory, ConversationTurn
from app.services.conversation_store import ConversationBusy, ConversationNotFound, ConversationStore
from app.services.dataset_store import DatasetNotFoundError, DatasetStore


router = APIRouter(prefix="/api/v1/agent", tags=["agent"])


def get_climate_agent(request: Request) -> ClimateAgent | None:
    return request.app.state.climate_agent


def get_conversation_store(request: Request) -> ConversationStore:
    return request.app.state.conversation_store


Conversations = Annotated[ConversationStore, Depends(get_conversation_store)]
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


def _run_chat(
    agent: ClimateAgent | None, request: ChatRequest, store: DatasetStore,
    history: Sequence[ConversationTurn] = (),
) -> ChatResponse:
    if agent is None:
        raise ApiError(status_code=503, code="AGENT_NOT_CONFIGURED", message="Agent 尚未配置模型。")
    try:
        return agent.chat(request, store, history)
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
    if conversation_id is None:
        return _run_chat(agent, request, store)
    try:
        with conversations.lock_conversation(conversation_id, allow_missing=request.create_conversation):
            history = conversations.recent_answered(conversation_id, HISTORY_TURN_LIMIT)
            filename = _dataset_filename(request, store)
            try:
                response = _run_chat(agent, request, store, history)
            except ApiError as exc:
                conversations.save_turn(
                    conversation_id, request, filename,
                    error=ErrorDetail(code=exc.code, message=exc.message, details=exc.details),
                )
                raise
            conversations.save_turn(conversation_id, request, filename, response=response)
            return response
    except ConversationNotFound as exc:
        raise _missing_conversation() from exc
    except ConversationBusy as exc:
        raise _busy_conversation() from exc
