from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.datasets import RangeBound, VariableDataRequest

SpatialMethod = Literal[
    "eof", "trend", "linear-regression", "theil-sen", "correlation",
    "lag-correlation", "pattern-correlation", "skewness", "kurtosis",
]


class SpatialReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    selection: VariableDataRequest


class SpatialStatisticsOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    method: SpatialMethod
    modes: int = Field(default=3, strict=True, ge=1, le=10)
    latitude_weighted: bool = True
    lags: list[Annotated[int, Field(strict=True, ge=-120, le=120)]] = Field(
        default_factory=lambda: [-1, 0, 1], min_length=1, max_length=13,
    )
    significance_level: Literal[0.01, 0.05, 0.1] = 0.05

    @model_validator(mode="after")
    def check_lags(self) -> "SpatialStatisticsOptions":
        """
        校验滞后相关分析的滞后步数不重复。

        作为 Pydantic 后置校验器，仅在 method 为 lag-correlation 时检查 lags
        是否存在重复值，重复则抛出 ValueError；其他方法不检查滞后列表。

        Args:
            无。

        Returns:
            SpatialStatisticsOptions: 校验通过后的当前模型实例。
        """
        if self.method == "lag-correlation" and len(set(self.lags)) != len(self.lags):
            raise ValueError("滞后步数不能重复。")
        return self

    @property
    def needs_reference(self) -> bool:
        """
        判断当前分析方法是否需要参考变量。

        以属性形式暴露判定结果：线性回归、Theil-Sen、相关、滞后相关和场相关这五类
        双变量方法需要参考数据，其余方法不需要。

        Args:
            无。

        Returns:
            bool: 需要参考变量时返回 True，否则返回 False。
        """
        return self.method in {
            "linear-regression", "theil-sen", "correlation", "lag-correlation", "pattern-correlation",
        }


class SpatialStatisticsRequest(SpatialStatisticsOptions):
    selection: VariableDataRequest
    reference: SpatialReference | None = None

    @model_validator(mode="after")
    def check_reference(self) -> "SpatialStatisticsRequest":
        """
        校验参考变量与分析方法是否匹配。

        作为后置校验器，比较 needs_reference 与 reference 是否已提供，两者不一致时
        抛出 ValueError，从而要求双变量分析提供参考、单变量方法不提供参考；
        通过时原样返回模型实例。

        Args:
            无。

        Returns:
            SpatialStatisticsRequest: 校验通过后的当前模型实例。
        """
        if self.needs_reference != (self.reference is not None):
            raise ValueError("请为双变量分析选择参考变量。")
        return self


class SpatialLayer(BaseModel):
    key: str
    label: str
    units: str | None
    values: list[list[float | None]]
    significant: list[list[bool]] | None = None
    explained_variance: float | None = None
    explained_variance_ratio: float | None = None
    coefficients: list[float | None] | None = None


class SpatialStatisticsResponse(BaseModel):
    method: SpatialMethod
    variable: str
    reference_variable: str | None
    lat: list[float]
    lon: list[float]
    time: list[RangeBound]
    time_unit: str | None
    coefficient_units: str | None
    layers: list[SpatialLayer]
    significance_level: float
    pattern_correlation: float | None = None
    paired_cells: int | None = None
    cache_hit: bool
    cache_key: str
