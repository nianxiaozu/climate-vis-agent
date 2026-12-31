from fastapi import APIRouter

from app.schemas.health import HealthResponse

router = APIRouter(prefix="/api/v1", tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="健康检查",
)
async def health_check() -> HealthResponse:
    """
    返回 API 进程的存活状态。

    直接构造 status 为 ok 的响应模型，仅表明应用能处理请求，不检查数据库、模型服务
    或数据集目录等外部依赖，也不会产生副作用。

    Args:
        无。

    Returns:
        HealthResponse: 固定为 ok 的健康状态响应。
    """
    return HealthResponse(status="ok")
