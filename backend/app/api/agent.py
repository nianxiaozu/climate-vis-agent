"""同步 Agent 聊天接口。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.agent.model import ModelError, ModelTimeout
from app.agent.runner import ClimateAgent
from app.api.datasets import Store
from app.core.errors import ApiError, ErrorResponse
from app.schemas.agent import ChatRequest, ChatResponse


router = APIRouter(prefix="/api/v1/agent", tags=["agent"])


def get_climate_agent(request: Request) -> ClimateAgent:
    agent = request.app.state.climate_agent
    if agent is None:
        raise ApiError(status_code=503, code="AGENT_NOT_CONFIGURED", message="Agent 尚未配置模型。")
    return agent


@router.post(
    "/chat",
    summary="使用当前数据选择进行同步 Agent 聊天",
    responses={
        502: {"model": ErrorResponse, "description": "模型响应失败"},
        503: {"model": ErrorResponse, "description": "模型尚未配置"},
        504: {"model": ErrorResponse, "description": "模型响应超时"},
    },
)
def chat(
    request: ChatRequest, store: Store, agent: Annotated[ClimateAgent, Depends(get_climate_agent)]
) -> ChatResponse:
    try:
        return agent.chat(request, store)
    except ModelTimeout as exc:
        raise ApiError(status_code=504, code="MODEL_TIMEOUT", message=str(exc)) from exc
    except ModelError as exc:
        raise ApiError(status_code=502, code="MODEL_ERROR", message=str(exc)) from exc
