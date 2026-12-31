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
    """
    从应用状态取出已配置的 Agent 实例。

    作为 FastAPI 依赖项供 Agent 路由注入，直接读取 request.app.state.climate_agent；
    模型未配置时该属性为 None，由调用方决定如何报告服务不可用。

    Args:
        request (HTTPConnection): 当前 HTTP 或 WebSocket 连接，用于访问应用状态。

    Returns:
        ClimateAgent | None: 已配置的 Agent 实例；未配置模型时为 None。
    """
    return request.app.state.climate_agent


Agent = Annotated[ClimateAgent | None, Depends(get_climate_agent)]
NOT_FOUND = {404: {"model": ErrorResponse, "description": "会话不存在"}}
BUSY = {409: {"model": ErrorResponse, "description": "会话正在处理消息"}}


def _missing_conversation() -> ApiError:
    """
    构造会话不存在的 API 错误。

    供多处异常分支复用的错误工厂，固定返回 404 状态码与 CONVERSATION_NOT_FOUND 错误码，
    以便路由的 responses 声明与实际响应保持一致。

    Args:
        无。

    Returns:
        ApiError: 状态码 404、错误码 CONVERSATION_NOT_FOUND 的异常对象。
    """
    return ApiError(status_code=404, code="CONVERSATION_NOT_FOUND", message="会话不存在。")


def _busy_conversation() -> ApiError:
    """
    构造会话正在处理消息的 API 错误。

    统一该错误的状态码与错误码为 409 CONVERSATION_BUSY，提示客户端等待当前轮次完成，
    供删除会话、读取绘图确认等分支复用。

    Args:
        无。

    Returns:
        ApiError: 状态码 409、错误码 CONVERSATION_BUSY 的异常对象。
    """
    return ApiError(
        status_code=409, code="CONVERSATION_BUSY", message="请等待该会话中的消息处理完成。"
    )


@router.get("/conversations", summary="列出会话")
def list_conversations(conversations: Conversations) -> list[Conversation]:
    """
    列出全部会话。

    委托会话存储按更新时间倒序读取会话记录，返回给前端用于会话列表展示；
    不分页，也不读取具体轮次内容。

    Args:
        conversations (Conversations): 注入的会话存储依赖。

    Returns:
        list[Conversation]: 会话摘要列表，按更新时间从新到旧排列。
    """
    return conversations.list_conversations()


@router.delete(
    "/conversations/{conversation_id}", status_code=204,
    summary="删除会话及其历史", responses={**NOT_FOUND, **BUSY},
)
def delete_conversation(conversation_id: UUID, conversations: Conversations) -> Response:
    """
    删除指定会话及其全部轮次历史。

    调用会话存储的删除方法，并把 ConversationNotFound、ConversationBusy 分别转换为
    404 与 409 的 ApiError；成功时返回无正文的 204 响应。

    Args:
        conversation_id (UUID): 待删除会话的标识。
        conversations (Conversations): 注入的会话存储依赖。

    Returns:
        Response: 状态码 204、无正文的空响应。
    """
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
    """
    分页读取指定会话的历史轮次。

    把查询参数传给会话存储，由后者按轮次 id 倒序多取一条以判断是否还有更早的分页，
    并在返回时把轮次恢复为时间正序；会话不存在时抛出 404 的 ApiError。

    Args:
        conversation_id (UUID): 目标会话标识。
        conversations (Conversations): 注入的会话存储依赖。
        limit (int): 本页返回的轮次数上限，取值 1 到 100，默认 30。
        before (int | None): 只读取轮次 id 小于该值的记录；None 表示从最新轮次开始。

    Returns:
        ConversationHistory: 按时间正序排列的轮次列表，以及下一页的 next_before 游标。
    """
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
    """
    接收维度角色映射并继续完成指定轮次的绘图。

    作为同步 HTTP 端点，仅把路径参数、请求体与注入依赖转交给 _resume_plot，
    不推送 WebSocket 进度事件；异常由 _resume_plot 转换为统一 API 错误。

    Args:
        conversation_id (UUID): 目标会话标识。
        turn_id (int): 待续画的会话轮次编号，取值须为正数。
        request (ResumePlotRequest): 工具调用 id、维度角色映射及是否替换已有图表。
        store (Store): 注入的数据集存储依赖。
        conversations (Conversations): 注入的会话存储依赖。

    Returns:
        ChatResponse: 更新后的整轮响应，包含新绘图结果与剩余待确认检查点。
    """
    return _resume_plot(conversation_id, turn_id, request, store, conversations)


def _resume_plot(
    conversation_id: UUID, turn_id: int, request: ResumePlotRequest,
    store: DatasetStore, conversations: Conversations, publish: PublishProgress | None = None,
) -> ChatResponse:
    """
    按确认的维度角色映射续画图表并更新会话轮次。

    在会话锁内读取该轮响应，按 tool_call_id 找到待续画的检查点或已有图表结果
    （replace 为真时针对已有结果重画）；若非替换且已有结果使用相同映射则直接返回原响应。
    绘图前可发布 ToolStarted，计时累加到对应工具调用记录的 duration_ms，随后替换或
    追加结果、移除该检查点；没有剩余检查点且原状态为 awaiting_mapping 时改为 completed
    并更新答案，最后持久化确认结果并发布 ToolFinished。会话不存在、会话忙、数据集缺失
    或 DataNode 缓存异常会被转换为相应的 ApiError。

    Args:
        conversation_id (UUID): 目标会话标识。
        turn_id (int): 待续画的会话轮次编号。
        request (ResumePlotRequest): 工具调用 id、维度角色映射及是否替换已有图表。
        store (DatasetStore): 数据集存储，用于读取原绘图数据。
        conversations (Conversations): 注入的会话存储，负责加锁、读取、保存与映射记录。
        publish (PublishProgress | None): 进度事件发布回调；为 None 时不发布事件。

    Returns:
        ChatResponse: 更新后的整轮响应，含绘图结果、工具调用记录与剩余检查点；命中相同映射时返回原响应。
    """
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
    """
    调用 Agent 执行一次聊天并归一化模型层错误。

    agent 为 None 时抛出 503 AGENT_NOT_CONFIGURED；否则传入请求、数据集存储、历史轮次、
    已保存的绘图维度映射和进度回调，并把 ModelTimeout 与 ModelError 分别转换为
    504 和 502 的 ApiError，错误消息沿用异常文本。

    Args:
        agent (ClimateAgent | None): 已配置的 Agent 实例；None 表示模型未配置。
        request (ChatRequest): 聊天请求，含消息、上下文与会话信息。
        store (DatasetStore): 数据集存储，供 Agent 工具读取数据。
        saved_mappings (dict[str, DimensionMapping]): 按变量名索引的已确认绘图维度映射。
        history (Sequence[ConversationTurn]): 供 Agent 参考的近期会话轮次，默认为空元组。
        publish (PublishProgress | None): 进度事件发布回调，为 None 时不推送流式事件。

    Returns:
        ChatResponse: Agent 生成的聊天响应。
    """
    if agent is None:
        raise ApiError(status_code=503, code="AGENT_NOT_CONFIGURED", message="Agent 尚未配置模型。")
    try:
        return agent.chat(request, store, history, saved_plot_mappings=saved_mappings, publish=publish)
    except ModelTimeout as exc:
        raise ApiError(status_code=504, code="MODEL_TIMEOUT", message=str(exc)) from exc
    except ModelError as exc:
        raise ApiError(status_code=502, code="MODEL_ERROR", message=str(exc)) from exc


def _dataset_filename(request: ChatRequest, store: DatasetStore) -> str | None:
    """
    解析聊天上下文中数据集对应的原始文件名。

    用于在保存会话轮次时记录文件名；上下文未指定数据集或数据集已不存在时返回 None，
    数据集缺失异常在此被吞掉而不向上传播。

    Args:
        request (ChatRequest): 聊天请求，从其 context.dataset_id 取数据集标识。
        store (DatasetStore): 数据集存储，用于查询文件名。

    Returns:
        str | None: 原始文件名；无数据集或数据集不存在时为 None。
    """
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
    """
    同步 Agent 聊天端点。

    仅将请求体与注入依赖转交给 _chat，由后者处理维度映射合并、会话加锁与历史保存；
    不发布流式进度事件。模型不可用、超时或失败等错误由 _run_chat 抛出 ApiError。

    Args:
        request (ChatRequest): 聊天请求，含消息、上下文、会话标识与是否新建会话。
        store (Store): 注入的数据集存储依赖。
        conversations (Conversations): 注入的会话存储依赖。
        agent (Agent): 注入的 Agent 依赖，未配置模型时为 None。

    Returns:
        ChatResponse: 聊天响应；关联会话时附带本轮 turn_id。
    """
    return _chat(request, store, conversations, agent)


def _chat(
    request: ChatRequest, store: DatasetStore, conversations: Conversations,
    agent: ClimateAgent | None, publish: PublishProgress | None = None,
) -> ChatResponse:
    """
    执行一轮聊天，合并已保存的维度映射并按需持久化会话轮次。

    先读取当前数据集的已确认绘图映射，若请求中的变量存在映射则合并维度并重建请求对象；
    conversation_id 为 None 时直接调用 _run_chat 而不写历史。否则在会话锁内读取近期已
    回答轮次和数据集文件名，再执行聊天：ApiError 会被记为错误轮次后继续抛出，成功时
    保存响应并把返回的 turn_id 写入响应副本。allow_missing 由 create_conversation 决定，
    以便新会话首次使用时跳过存在性检查；会话不存在或忙时转换为 404/409 的 ApiError。

    Args:
        request (ChatRequest): 聊天请求，含消息、上下文、会话标识与是否新建会话。
        store (DatasetStore): 数据集存储，供查询文件名与 Agent 工具使用。
        conversations (Conversations): 注入的会话存储，负责映射读取、加锁与轮次保存。
        agent (ClimateAgent | None): 已配置的 Agent 实例；None 表示模型未配置。
        publish (PublishProgress | None): 进度事件发布回调，为 None 时不推送流式事件。

    Returns:
        ChatResponse: Agent 生成的聊天响应；关联会话时附带本轮 turn_id。
    """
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
    """
    在后台线程执行一条 WebSocket 命令并把流式事件转发给客户端。

    创建容量为 16 的内存对象流，publish 从工作线程以 JSON 字符串投递事件，execute 根据
    命令类型调用 _chat 或 _resume_plot 并发布 StreamCompleted，ApiError 与其他异常分别
    转成带真实状态码的 StreamError 和 500 INTERNAL_ERROR；worker 在任务组中运行 execute，
    主协程从流中读取事件发送。发送过程出现 WebSocketDisconnect 或 OSError 时返回 False，
    表示连接已断开但后台仍可完成会话历史写入，正常结束时返回 True。

    Args:
        websocket (WebSocket): 当前 WebSocket 连接，用于发送事件。
        command (AgentCommand): 已校验的命令，为 ChatCommand 或 ResumePlotCommand。
        store (DatasetStore): 数据集存储，供聊天与续画使用。
        conversations (Conversations): 注入的会话存储依赖。
        agent (ClimateAgent | None): 已配置的 Agent 实例；None 表示模型未配置。

    Returns:
        bool: 事件流正常发送完毕为 True；客户端断开或发送失败为 False。
    """
    outbound, inbound = anyio.create_memory_object_stream[str](16)

    def publish(event: StreamEvent) -> None:
        """
        把流式事件序列化后从工作线程写入内存对象流。

        使用 anyio.from_thread.run 跨线程投递事件的 JSON 字符串；浏览器已断开导致流被
        关闭或破坏时忽略异常，使本轮聊天仍可写入会话历史。

        Args:
            event (StreamEvent): 待发送的进度、完成或错误事件。

        Returns:
            None: 无返回值。
        """
        try:
            anyio.from_thread.run(outbound.send, event.model_dump_json())
        except (anyio.BrokenResourceError, anyio.ClosedResourceError):
            # 已断开的浏览器不再接收事件，本轮仍可以写入会话历史。
            pass

    def execute() -> None:
        """
        在工作线程中按命令类型执行请求并发布终态事件。

        聊天命令调用 _chat，续画命令调用 _resume_plot，成功时发布 StreamCompleted；
        ApiError 转成保留状态码与错误详情的 StreamError，其余异常记录日志并发布
        500 INTERNAL_ERROR，避免异常逃出任务组。

        Args:
            无。

        Returns:
            None: 无返回值。
        """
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
        """
        在任务组中运行同步执行体并随后关闭发送端。

        以 outbound 作为上下文管理器保证无论执行结果如何都会关闭流，从而让主协程的
        事件迭代结束；实际工作通过 anyio.to_thread.run_sync 交给线程执行。

        Args:
            无。

        Returns:
            None: 无返回值。
        """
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
    """
    校验 WebSocket 请求的来源是否与当前主机一致。

    缺少 Origin 头时视为同源请求直接放行；解析 Origin 失败则拒绝。仅接受 http/https
    协议，并把来源的 netloc 与 Host 头做不区分大小写的比较，用于抵御跨站 WebSocket 连接。

    Args:
        websocket (WebSocket): 当前 WebSocket 连接，用于读取请求头。

    Returns:
        bool: 来源一致或缺失 Origin 时为 True，否则为 False。
    """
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
    """
    处理 Agent WebSocket 连接并逐条执行命令。

    先用 _same_origin 校验来源，失败时以 1008 关闭码拒绝；接受连接后循环接收消息，
    disconnect 消息或连接异常时结束。文本消息经 agent_command_adapter 校验，失败则
    回送 422 VALIDATION_ERROR 并继续等待；合法命令交给 _stream_command，返回 False 时退出。

    Args:
        websocket (WebSocket): 当前 WebSocket 连接。
        store (Store): 注入的数据集存储依赖。
        conversations (Conversations): 注入的会话存储依赖。
        agent (Agent): 注入的 Agent 依赖，未配置模型时为 None。

    Returns:
        None: 无返回值。
    """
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
