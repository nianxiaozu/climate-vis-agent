from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.api.datasets import router as datasets_router
from app.api.health import router as health_router
from app.core.errors import (
    ApiError,
    api_error_handler,
    validation_error_handler,
)

app = FastAPI(title="Climate Vis Agent", version="0.1.0")
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.include_router(health_router)
app.include_router(datasets_router)
