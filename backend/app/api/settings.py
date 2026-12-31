"""读取和更新当前工作台的 LLM 设置。"""

from socket import gaierror
from ssl import SSLError

from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAIError
from fastapi import APIRouter, Request
from pydantic import BaseModel, HttpUrl, SecretStr

from app.agent.model import create_chat_model
from app.agent.runner import ClimateAgent
from app.agent.settings import DEFAULT_BASE_URL, ModelSettings
from app.core.errors import ApiError

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


class SettingsFields(BaseModel):
    model_name: str
    base_url: str
    reasoning_summary: bool


class SettingsView(SettingsFields):
    has_api_key: bool


class SettingsUpdate(SettingsFields):
    # 缺省保留当前密钥，空字符串表示清除。
    api_key: SecretStr | None = None


def public_settings(settings: ModelSettings) -> SettingsView:
    return SettingsView(
        model_name=settings.model_name,
        base_url=settings.base_url or DEFAULT_BASE_URL,
        reasoning_summary=settings.reasoning_summary,
        has_api_key=bool(settings.api_key.get_secret_value()),
    )


@router.get("/llm", summary="读取模型设置")
async def get_settings(request: Request) -> SettingsView:
    return public_settings(request.app.state.model_settings)


def resolve_settings(current: ModelSettings, body: SettingsUpdate) -> ModelSettings:
    name = body.model_name.strip()
    if not name:
        raise ApiError(status_code=422, code="INVALID_MODEL_NAME", message="请输入模型名称。")
    try:
        url = HttpUrl(body.base_url.strip())
    except ValueError:
        url = None
    if not url or url.username or url.password or url.query or url.fragment:
        raise ApiError(status_code=422, code="INVALID_BASE_URL", message="请输入有效的 HTTP(S) 接口地址，仅包含服务地址与路径。")

    base_url = str(url).rstrip("/")
    key = current.api_key if body.api_key is None else SecretStr(body.api_key.get_secret_value().strip())
    if body.api_key is None and key.get_secret_value() and base_url != (current.base_url or DEFAULT_BASE_URL).rstrip("/"):
        raise ApiError(status_code=422, code="API_KEY_REQUIRED", message="更换接口地址时，请重新输入密钥或选择清除密钥。")

    return ModelSettings(model_name=name, base_url=base_url, api_key=key, reasoning_summary=body.reasoning_summary)


@router.put("/llm", summary="保存并应用模型设置")
async def update_settings(request: Request, body: SettingsUpdate) -> SettingsView:
    state = request.app.state
    settings = resolve_settings(state.model_settings, body)
    try:
        agent = ClimateAgent(create_chat_model(settings))
    except ValueError:
        raise ApiError(status_code=422, code="INVALID_MODEL_SETTINGS", message="无法创建模型客户端，请检查配置。") from None
    try:
        settings.save(state.settings_path)
    except OSError:
        raise ApiError(status_code=500, code="SETTINGS_WRITE_FAILED", message="无法保存模型设置，请检查后端目录权限。") from None
    state.model_settings = settings
    state.climate_agent = agent
    return public_settings(settings)


def connection_failure(exc: APIConnectionError) -> str:
    cause = exc.__cause__
    while cause is not None:
        if isinstance(cause, gaierror):
            return "无法解析服务域名，请检查接口地址和 DNS。"
        if isinstance(cause, SSLError):
            return "TLS 连接失败，请检查服务证书和 HTTPS 配置。"
        if isinstance(cause, ConnectionRefusedError):
            return "服务拒绝连接，请检查服务是否启动及端口是否正确。"
        cause = cause.__cause__
    return "无法连接模型服务，请检查接口地址、端口和网络。"


def upstream_failure(exc: APIStatusError) -> str:
    reasons = {
        400: "服务拒绝了请求参数，请检查模型名称和 API 模式。",
        401: "身份验证失败，请检查 API 密钥。",
        403: "服务拒绝访问，请检查密钥的模型访问权限。",
        404: "找不到接口或模型，请检查基础地址和模型名称。",
        405: "接口不支持模型调用，请检查基础地址和 API 模式。",
        408: "模型服务处理请求超时。",
        422: "服务不支持当前请求参数，请检查模型与 API 模式是否兼容。",
        429: "已达到请求频率或配额限制。",
    }
    known_codes = {
        "model_not_found": "模型不存在或当前密钥没有访问权限。",
        "insufficient_quota": "服务配额已用尽，请检查账户余额或额度。",
        "invalid_api_key": "API 密钥无效，请检查或更换密钥。",
        "unsupported_parameter": "模型不支持请求中的参数，请检查所选 API 模式。",
    }
    reason = known_codes.get(exc.code) or reasons.get(exc.status_code)
    if not reason:
        reason = "模型服务发生内部错误。" if exc.status_code >= 500 else "模型服务拒绝了测试请求。"
    return f"上游 HTTP {exc.status_code}：{reason}"


@router.post("/llm/test", summary="使用未保存的配置测试模型")
def test_connection(request: Request, body: SettingsUpdate) -> dict[str, str]:
    settings = resolve_settings(request.app.state.model_settings, body)
    try:
        model = create_chat_model(settings, timeout=20, max_retries=0)
        if model is None:
            raise ValueError("Model configuration is incomplete")
    except ValueError:
        raise ApiError(status_code=422, code="INVALID_MODEL_SETTINGS", message="无法创建模型客户端，请检查配置。") from None

    try:
        reply = model.invoke("Reply with OK.")
    except APITimeoutError:
        raise ApiError(status_code=504, code="MODEL_TIMEOUT", message="等待模型服务响应超时（20 秒）。") from None
    except APIConnectionError as exc:
        raise ApiError(status_code=502, code="MODEL_CONNECTION_ERROR", message=connection_failure(exc)) from None
    except APIStatusError as exc:
        raise ApiError(status_code=502, code="MODEL_REQUEST_REJECTED", message=upstream_failure(exc)) from None
    except (OpenAIError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        raise ApiError(status_code=502, code="INVALID_MODEL_RESPONSE", message="模型服务返回了无法解析的响应，请检查接口地址与 API 模式。") from None
    if not reply.text.strip():
        raise ApiError(status_code=502, code="EMPTY_MODEL_RESPONSE", message="模型服务返回了空回复。")
    return {"message": "连接成功，模型已返回回复。"}
