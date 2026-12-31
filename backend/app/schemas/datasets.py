from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictFloat, StrictInt, model_validator

Number: TypeAlias = StrictInt | StrictFloat
RangeBound: TypeAlias = Number | str
DimensionRole = Literal["time", "lat", "lon"]
DimensionMapping = dict[DimensionRole, str | None]


class SaveDimensionMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dimensions: DimensionMapping


class SavedDimensionMapping(BaseModel):
    dimensions: DimensionMapping | None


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


class VariablePreviewResponse(BaseModel):
    """原始变量的完整形状和有界的边缘样本。"""

    shape: list[int]
    values: JsonValue


class Selection(BaseModel):
    """单个数据变量的计算选择；dimensions 仅允许 time / lat / lon 角色键。"""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    variable: str = Field(min_length=1)
    dimensions: dict[str, str | None] = Field(default_factory=dict)
    time_range: tuple[RangeBound, RangeBound] | None = None
    spatial_range: dict[str, tuple[Number, Number] | None] | None = None


class VariableDataRequest(Selection):
    """变量数据切片请求；可选对指定维度求平均。"""

    reduce_dims: list[str] | None = None


class SpatialFieldRequest(VariableDataRequest):
    method: Literal["climatology", "std", "difference"] = "climatology"
    baseline_time_range: tuple[RangeBound, RangeBound] | None = None

    @model_validator(mode="after")
    def check_baseline(self) -> "SpatialFieldRequest":
        """
        校验差值场请求与基准时段的对应关系。

        作为 Pydantic 后置校验器，要求 method 为 difference 当且仅当
        baseline_time_range 已提供，其他方法不得附带基准时段；不满足时抛出
        ValueError，否则原样返回模型实例。

        Args:
            无。

        Returns:
            SpatialFieldRequest: 校验通过后的当前模型实例。
        """
        if (self.method == "difference") != (self.baseline_time_range is not None):
            raise ValueError("差值场需要指定基准时段，其他方法无需基准时段。")
        return self


class VariableDataResponse(BaseModel):
    """变量数据切片结果；各输出维度坐标同时写入顶层字段和 coordinates。"""

    model_config = ConfigDict(extra="allow")

    variable: str
    dimensions: dict[str, str]
    dims: list[str]
    coordinates: dict[str, list[JsonValue]]
    values: JsonValue
    units: str | None = None
    long_name: str | None = None
    shape: list[int]
    cache_hit: bool


class ClimatologyResponse(BaseModel):
    """气候态空间场；values 按 [lat_idx][lon_idx] 组织。"""

    lat: list[JsonValue]
    lon: list[JsonValue]
    values: list[list[JsonValue]]
    time_count: int
    units: str | None = None
    long_name: str | None = None
    cache_hit: bool
    cache_key: str


class SpatialFieldResponse(ClimatologyResponse):
    baseline_time_range: list[RangeBound] | None = None


class RegionalMeanResponse(BaseModel):
    """空间平均时间序列及全时段区域平均标量。"""

    time: list[JsonValue]
    values: list[JsonValue]
    overall_mean: float | None = None
    units: str | None = None
    long_name: str | None = None
    climatology_cache_hit: bool
    cache_hit: bool
