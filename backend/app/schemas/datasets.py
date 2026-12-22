from pydantic import BaseModel, JsonValue


class DatasetItem(BaseModel):
    """已上传数据集在 `data/update` 中的标识与原始文件名。"""

    dataset_id: str
    filename: str


class VariableMetadata(BaseModel):
    """可安全转换为 JSON 的数据变量或坐标元数据。"""

    name: str
    dimensions: list[str]
    shape: list[int]
    dtype: str
    attributes: dict[str, JsonValue]


class DatasetMetadata(BaseModel):
    """从已打开的 NetCDF 数据集中提取的元数据。"""

    filename: str
    dimensions: dict[str, int]
    variables: list[VariableMetadata]
    coordinates: list[VariableMetadata]
    attributes: dict[str, JsonValue]
