"""时序分析 HTTP 请求体与响应体。"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.schemas.datasets import VariableDataRequest

ConfidenceLevel = Literal[0.9, 0.95, 0.99]
PeriodMethod = Literal["spectral_peak", "autocorrelation"]


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    selection: VariableDataRequest


class PowerSpectrumRequest(AnalysisRequest):
    method: Literal["periodogram", "redfit"] = "periodogram"
    missing: Literal["error", "linear", "drop"] = "error"
    significance_level: ConfidenceLevel = 0.95 # type: ignore


class RegularAnalysisRequest(AnalysisRequest):
    missing: Literal["error", "linear"] = "error"


class WaveletRequest(RegularAnalysisRequest):
    significance_level: ConfidenceLevel = 0.95 # type: ignore


class PeriodRequest(RegularAnalysisRequest):
    method: PeriodMethod = "spectral_peak"
    significance_level: ConfidenceLevel = 0.95 # type: ignore
    seed: Annotated[int, Field(strict=True, ge=0, le=2**32 - 1)] = 0


class AnalysisResponse(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    variable: str
    time_unit: str
    sampling_interval: float | None
    sample_count: int
    cache_hit: bool
    cache_key: str


class PowerSpectrumResponse(AnalysisResponse):
    """power 的末轴为频率；REDFIT 的 significance 为同频率的功率阈值。"""

    method: Literal["periodogram", "redfit"]
    freq: list[float]
    power: JsonValue
    dims: list[str]
    coordinates: dict[str, list[JsonValue]]
    significance: list[float] | None = None
    significance_level: ConfidenceLevel | None = None # type: ignore


class WaveletResponse(AnalysisResponse):
    """矩阵顺序为 [period][time]；significance 为功率除以局地 AR(1) 阈值。"""

    time: list[JsonValue]
    period: list[float]
    power: list[list[float]]
    significance: list[list[float]]
    coi: list[float]
    mother: Literal["morlet"] = "morlet"
    significance_level: ConfidenceLevel # type: ignore
    lag1: float


class PeriodSignificance(BaseModel):
    """对选峰时搜索的全部频率或滞后进行 AR(1) 模拟检验。"""

    model: Literal["ar1_monte_carlo"] = "ar1_monte_carlo"
    p_value: float
    level: ConfidenceLevel # type: ignore
    significant: bool
    simulations: int
    seed: int
    lag1: float


class PeriodResponse(AnalysisResponse):
    """没有候选谱峰或正自相关峰时，period 和 significance 均为 null。"""

    period: float | None
    significance: PeriodSignificance | None
    method: PeriodMethod
