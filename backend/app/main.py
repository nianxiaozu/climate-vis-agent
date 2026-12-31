import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError

from app.agent.model import create_chat_model
from app.agent.runner import ClimateAgent
from app.agent.settings import ModelSettings
from app.api.agent import router as agent_router
from app.api.analysis import analysis_error_handler
from app.api.analysis import router as analysis_router
from app.api.avatar import router as avatar_router
from app.api.datasets import STORAGE_ERRORS, storage_error_handler
from app.api.datasets import router as datasets_router
from app.api.health import router as health_router
from app.api.settings import router as settings_router
from app.core.config import DATA_DIR
from app.core.errors import (
    ApiError,
    api_error_handler,
    validation_error_handler,
)
from app.services.analysis import AnalysisError
from app.services.conversation_store import ConversationStore
from core.log import logger


CHAT_DB_PATH = DATA_DIR / "agent" / "history.sqlite3"


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
    """
    初始化应用级 Agent 与会话存储并记录启动和关闭日志。

    进入上下文时调用 create_chat_model 创建模型，仅在模型可用时构造 ClimateAgent 并
    挂到 application.state.climate_agent；随后创建 ConversationStore 并初始化数据库，
    再记录带应用标题与版本的启动日志。yield 处把控制权交给请求处理阶段，退出时
    记录关闭日志；模型不可用时 Agent 保持为 None，由聊天端点报告未配置。

    Args:
        application (FastAPI): 正在启动的 FastAPI 应用，用于挂载状态和读取标题、版本。

    Returns:
        AsyncGenerator[None, None]: 供 asynccontextmanager 使用的异步生成器，仅在 yield 处交出控制权，无产出值。
    """
    application.state.settings_path = CHAT_DB_PATH.with_name("llm-settings.json")
    application.state.model_settings = ModelSettings.load(application.state.settings_path)
    model = create_chat_model(application.state.model_settings)
    application.state.climate_agent = ClimateAgent(model) if model else None
    application.state.conversation_store = ConversationStore(CHAT_DB_PATH)
    application.state.conversation_store.initialize()
    logger.info(
        "应用启动 title={} version={}",
        application.title,
        application.version,
    )
    yield
    logger.info("应用关闭 title={}", application.title)


app = FastAPI(
    title="Climate Vis Agent",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(AnalysisError, analysis_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
for error_type in STORAGE_ERRORS:
    app.add_exception_handler(error_type, storage_error_handler)
app.include_router(health_router)
app.include_router(settings_router)
app.include_router(avatar_router)
app.include_router(datasets_router)
app.include_router(analysis_router)
app.include_router(agent_router)


@app.middleware("http")
async def log_http_request(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """
    为每次 HTTP 请求生成 request_id，并记录方法、路径、状态码和耗时。

    生成 12 位十六进制标识并绑定到日志上下文，先记录请求开始；调用后续处理链时若
    抛出异常，会记录带异常栈与耗时的日志后原样抛出。正常响应会写入 X-Request-ID
    响应头，并按状态码选择 ERROR（5xx）、WARNING（4xx）或 INFO 级别记录完成日志。

    Args:
        request (Request): 当前 HTTP 请求，提供方法、路径与日志上下文。
        call_next (Callable[[Request], Awaitable[Response]]): 调用后续中间件与路由处理的回调。

    Returns:
        Response: 下游处理链返回的响应，附加 X-Request-ID 头后原样返回。
    """
    request_id = uuid4().hex[:12]
    started_at = time.perf_counter()
    with logger.contextualize(request_id=request_id):
        logger.debug(
            "请求开始 method={} path={}",
            request.method,
            request.url.path,
        )
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = (time.perf_counter() - started_at) * 1000
            logger.exception(
                "请求处理异常 method={} path={} duration_ms={:.2f}",
                request.method,
                request.url.path,
                duration_ms,
            )
            raise

        duration_ms = (time.perf_counter() - started_at) * 1000
        response.headers["X-Request-ID"] = request_id
        if response.status_code >= 500:
            log_level = "ERROR"
        elif response.status_code >= 400:
            log_level = "WARNING"
        else:
            log_level = "INFO"
        logger.log(
            log_level,
            "请求完成 method={} path={} status_code={} duration_ms={:.2f}",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response
