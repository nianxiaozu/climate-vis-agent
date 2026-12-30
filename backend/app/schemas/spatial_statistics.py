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
        if self.method == "lag-correlation" and len(set(self.lags)) != len(self.lags):
            raise ValueError("滞后步数不能重复。")
        return self

    @property
    def needs_reference(self) -> bool:
        return self.method in {
            "linear-regression", "theil-sen", "correlation", "lag-correlation", "pattern-correlation",
        }


class SpatialStatisticsRequest(SpatialStatisticsOptions):
    selection: VariableDataRequest
    reference: SpatialReference | None = None

    @model_validator(mode="after")
    def check_reference(self) -> "SpatialStatisticsRequest":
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
