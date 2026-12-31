"""读取工作台和 Agent 共用的本地状态。"""

from typing import Annotated

from fastapi import Depends
from starlette.requests import HTTPConnection

from app.services.conversation_store import ConversationStore


def get_conversation_store(request: HTTPConnection) -> ConversationStore:
    """
    从应用状态取出共享的会话存储实例。

    作为 FastAPI 依赖项供工作台和 Agent 端点注入，读取
    request.app.state.conversation_store；该实例在应用 lifespan 中创建并初始化，
    因此所有请求共用同一份 SQLite 会话数据与会话锁。

    Args:
        request (HTTPConnection): 当前 HTTP 或 WebSocket 连接，用于访问应用状态。

    Returns:
        ConversationStore: 应用级共享的会话存储实例。
    """
    return request.app.state.conversation_store


Conversations = Annotated[ConversationStore, Depends(get_conversation_store)]
