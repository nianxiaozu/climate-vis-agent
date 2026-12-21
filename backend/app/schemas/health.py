from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """API 健康检查的响应模型。"""

    status: Literal["ok"]
