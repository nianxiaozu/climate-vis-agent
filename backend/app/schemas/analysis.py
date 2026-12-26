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
    # 母小波函数
    mother: Literal["morlet", "paul", "dog"] = "morlet"
    # 局部小波功率的显著性检验方法（逐点 [period][time]，仅支持常规卡方检验）
    sigtest_wavelet: Literal["regular chi-square test"] = "regular chi-square test"
    # 全局小波谱的显著性检验方法
    sigtest_global: Literal["regular chi-square test", "time-average test", "scale-average test"] = "time-average test"
    # 显著性水平
    significance_level: ConfidenceLevel = 0.95 # type: ignore
    # 对数尺度间距。间距越小，刻度分辨率越高，但计算速度会更慢。
    dj: float = 0.25
    # 小波变换的填充因子，用于处理边界效应。
    pad: float = 1.0
    # 关注的周期范围
    period_range: tuple[int, int] | None = None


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
    mother: Literal["morlet", "paul", "dog"]
    significance_level: ConfidenceLevel # type: ignore
    lag1: float
    global_ws: list[float]
    global_signif: list[float]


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
