from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, JsonValue


class ErrorDetail(BaseModel):
    """返回给 API 客户端的错误码和安全提示信息。"""

    code: str
    message: str
    details: dict[str, JsonValue] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    """已处理 API 错误的统一错误响应结构。"""

    error: ErrorDetail


class ApiError(Exception):
    """包含 HTTP 状态码和稳定错误码的预期 API 错误。"""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, JsonValue] | None = None,
    ) -> None:
        """
        构造带有 HTTP 状态码与稳定错误码的 API 异常。

        把 message 传给 Exception 基类作为异常文本，并保存状态码、错误码、提示消息与
        详情字典供统一异常处理器使用；details 为 None 时以空字典代替，避免下游
        拼接错误详情时出现空值。该异常仅用于可预期、可安全返回给客户端的错误。

        Args:
            status_code (int): 响应使用的 HTTP 状态码。
            code (str): 供客户端识别的稳定错误码。
            message (str): 可安全展示给客户端的提示消息。
            details (dict[str, JsonValue] | None): 附加错误详情；None 时按空字典处理。

        Returns:
            None: 无返回值。
        """
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
    """
    把 ApiError 序列化为统一的错误响应。

    用异常上的错误码、消息与详情构造 ErrorDetail 和 ErrorResponse，再以异常的
    status_code 返回经 model_dump(mode="json") 序列化后的 JSONResponse；请求对象
    在本处理中不需要使用，仅作为 FastAPI 异常处理器的签名占位。

    Args:
        _request (Request): 触发异常的请求，此处未使用。
        exc (ApiError): 待转换的预期 API 错误，提供状态码与错误内容。

    Returns:
        JSONResponse: 状态码取自异常、正文为统一错误结构的响应。
    """
    response = ErrorResponse(
        error=ErrorDetail(
            code=exc.code,
            message=exc.message,
            details=exc.details,
        )
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=response.model_dump(mode="json"),
    )


async def validation_error_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    """
    把请求校验异常转换为 422 统一错误响应。

    固定使用 VALIDATION_ERROR 错误码和通用提示消息，把 exc.errors() 经过
    jsonable_encoder 编码后放入 details.errors，便于客户端定位具体字段；
    最终以 422 状态码返回统一的 ErrorResponse 结构。

    Args:
        request (Request): 触发校验异常的请求，此处未使用。
        exc (RequestValidationError): FastAPI 抛出的请求参数校验异常。

    Returns:
        JSONResponse: 状态码 422、含 VALIDATION_ERROR 详情的响应。
    """
    errors = exc.errors()
    if request.url.path in {"/api/v1/settings/llm", "/api/v1/settings/llm/test"}:
        # 缺少字段时，Pydantic 的 input 可能包含整个带密钥的请求体。
        errors = [{k: issue[k] for k in ("loc", "type", "msg")} for issue in errors]
    response = ErrorResponse(
        error=ErrorDetail(
            code="VALIDATION_ERROR",
            message="请求参数校验失败。",
            details={"errors": jsonable_encoder(errors)},
        )
    )
    return JSONResponse(
        status_code=422,
        content=response.model_dump(mode="json"),
    )
