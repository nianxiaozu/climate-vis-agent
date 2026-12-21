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
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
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
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    response = ErrorResponse(
        error=ErrorDetail(
            code="VALIDATION_ERROR",
            message="请求参数校验失败。",
            details={"errors": jsonable_encoder(exc.errors())},
        )
    )
    return JSONResponse(
        status_code=422,
        content=response.model_dump(mode="json"),
    )
