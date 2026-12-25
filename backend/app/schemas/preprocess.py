"""预处理管线的请求与响应契约。"""

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.schemas.datasets import Selection, VariableDataResponse


class OperationSpec(BaseModel):
    """单个预处理操作：操作名 + 参数。"""

    model_config = ConfigDict(extra="forbid")

    op: str = Field(min_length=1)
    params: dict[str, JsonValue] = Field(default_factory=dict)


class PreprocessRequest(BaseModel):
    """预处理管线请求：一个数据选择 + 一串按顺序执行的操作。"""

    model_config = ConfigDict(extra="forbid")

    selection: Selection
    operations: list[OperationSpec] = Field(min_length=1)


class PreprocessResponse(VariableDataResponse):
    """预处理结果。 从 VariableDataResponse 继承而来，便于前端复用同一套图表渲染。"""

    operations: list[OperationSpec]
    cache_key: str
