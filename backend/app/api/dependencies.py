"""读取工作台和 Agent 共用的本地状态。"""

from typing import Annotated

from fastapi import Depends, Request

from app.services.conversation_store import ConversationStore


def get_conversation_store(request: Request) -> ConversationStore:
    return request.app.state.conversation_store


Conversations = Annotated[ConversationStore, Depends(get_conversation_store)]
