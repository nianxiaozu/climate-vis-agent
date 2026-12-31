"""时序分析 HTTP 请求体与响应体。"""

from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    PositiveFloat,
)

from app.schemas.datasets import RangeBound, VariableDataRequest

ConfidenceLevel = Literal[0.9, 0.95, 0.99]
PeriodMethod = Literal["spectral_peak", "autocorrelation"]
EmdMethod = Literal["emd", "eemd"]
EmdTimeStep = Literal["ns", "us", "ms", "s", "m", "h", "D", "W", "M", "Y"]
EmdSpline = Literal[
    "cubic", "akima", "pchip", "cubic_hermite", "slinear", "quadratic", "linear"
]


def _ordered_period_range(value: tuple[float, float]) -> tuple[float, float]:
    """
    校验周期范围的下限严格小于上限。

    用作 PeriodRange 的 AfterValidator，保证注解中两个正浮点数构成有效区间；
    顺序不满足时抛出 ValueError 交由 Pydantic 转成校验错误，否则原样返回。

    Args:
        value (tuple[float, float]): 待校验的周期下限与上限。

    Returns:
        tuple[float, float]: 顺序合法的周期范围。
    """
    if value[0] >= value[1]:
        raise ValueError("周期下限必须小于上限。")
    return value


PeriodRange = Annotated[
    tuple[PositiveFloat, PositiveFloat], AfterValidator(_ordered_period_range)
]


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    selection: VariableDataRequest


class PowerSpectrumRequest(AnalysisRequest):
    method: Literal["periodogram", "redfit"] = "periodogram"
    missing: Literal["error", "linear", "drop"] = "error"
    significance_level: ConfidenceLevel = 0.95  # type: ignore
    mctest: bool = False
    nsim: int = Field(default=1000, strict=True, ge=1)
    ofac: float = Field(default=1.0, ge=1)
    hifac: PositiveFloat = 1.0
    n50: int = Field(default=1, strict=True, ge=1)
    iwin: Literal["rectangular", "welch", "hanning", "triangular", "blackmanharris"] = (
        "rectangular"
    )
    period_range: PeriodRange | None = None


class RegularAnalysisRequest(AnalysisRequest):
    missing: Literal["error", "linear"] = "error"


class EmdOptions(BaseModel):
    method: EmdMethod = "emd"
    missing: Literal["error", "linear"] = Field(default="error", description="缺测处理方式，linear 表示线性插值。")
    time_step: EmdTimeStep = Field(default="Y", description="日期坐标转换单位，例如 Y 为年、M 为月、D 为日。")
    spline_kind: EmdSpline = "cubic"
    max_imf: Annotated[int, Field(strict=True, gt=0)] | Literal[-1] = Field(
        default=-1,
        description="最大 IMF 数量，-1 表示全部。EEMD 计算后截取，单独提取的趋势始终保留。",
    )
    trials: int = Field(default=200, strict=True, ge=1, description="EEMD 集合中的分解次数。")
    separate_trends: bool = Field(default=False, description="EEMD 是否单独提取集合趋势。")
    noise_width: float | None = Field(
        default=None, ge=0, description="EEMD 噪声宽度。留空时使用 0.2 × 标准差 ÷ 极差。"
    )
    noise_seed: int | None = Field(
        default=None, strict=True, ge=0, le=2**32 - 1, description="EEMD 噪声种子。留空时使用随机种子。"
    )


class EmdRequest(AnalysisRequest, EmdOptions):
    pass


class WaveletRequest(RegularAnalysisRequest):
    mother: Literal["morlet", "paul", "dog"] = Field(
        default="morlet", description="母小波函数。"
    )
    sigtest_wavelet: Literal["regular chi-square test"] = Field(
        default="regular chi-square test",
        description="局部小波功率的显著性检验方法（逐点 [period][time]，仅支持常规卡方检验）。",
    )
    sigtest_global: Literal[
        "regular chi-square test", "time-average test", "scale-average test"
    ] = Field(default="time-average test", description="全局小波谱的显著性检验方法。")
    significance_level: ConfidenceLevel = Field(  # type: ignore
        default=0.95, description="显著性水平。"
    )
    dj: float = Field(
        default=0.25,
        description="对数尺度间距。间距越小，尺度分辨率越高，但计算速度会更慢。",
    )
    pad: float = Field(
        default=1.0, description="小波变换的填充因子，用于处理边界效应。"
    )
    period_range: tuple[int, int] | None = Field(
        default=None, description="关注的周期范围。"
    )


class PeriodRequest(RegularAnalysisRequest):
    method: PeriodMethod | Literal["both"] = "spectral_peak"
    period_range: PeriodRange | None = None
    significance_level: ConfidenceLevel = 0.95  # type: ignore
    seed: Annotated[int, Field(strict=True, ge=0, le=2**32 - 1)] = 0


class AnalysisResponse(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    variable: str
    time_unit: str
    sampling_interval: float | None
    sample_count: int
    time_range: tuple[RangeBound, RangeBound] = Field(
        description="实际分析序列的首尾时间坐标"
    )
    cache_hit: bool
    cache_key: str


class PowerSpectrumResponse(AnalysisResponse):
    """thresholds 含 90、95、99 三组逐频率阈值，形状与 power 相同。"""

    method: Literal["periodogram", "redfit"]
    freq: list[float]
    power: JsonValue
    dims: list[str]
    coordinates: dict[str, list[JsonValue]]
    thresholds: dict[str, JsonValue]
    mctest: bool
    hifac: float
    significance: list[float] | None = None
    significance_level: ConfidenceLevel | None = None  # type: ignore


class WaveletResponse(AnalysisResponse):
    """矩阵顺序为 [period][time]；significance 为功率除以局地 AR(1) 阈值。"""

    time: list[JsonValue]
    period: list[float]
    power: list[list[float]]
    significance: list[list[float]]
    coi: list[float]
    mother: Literal["morlet", "paul", "dog"]
    significance_level: ConfidenceLevel  # type: ignore
    lag1: float
    global_ws: list[float]
    global_signif: list[float]


class EmdVarianceContribution(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    original_ratio: float | None = Field(description="分量方差除以原始序列方差")
    normalized_ratio: float | None = Field(description="分量方差除以全部分量与趋势的方差和")


class EmdResponse(AnalysisResponse):
    method: EmdMethod
    time: list[RangeBound]
    unit: str | None
    input: list[float]
    components: dict[str, list[float]]
    variance_contributions: dict[str, EmdVarianceContribution]
    noise_width: float | None


class PeriodSignificance(BaseModel):
    """对选峰时搜索的全部频率或滞后进行 AR(1) 模拟检验。"""

    model: Literal["ar1_monte_carlo"] = "ar1_monte_carlo"
    p_value: float
    level: ConfidenceLevel  # type: ignore
    significant: bool
    simulations: int
    seed: int
    lag1: float


class PeriodPeak(BaseModel):
    period: float
    statistic: float
    p_value: float


class PeriodResponse(AnalysisResponse):
    """每种方法的显著峰；单方法调用还返回最强候选及其显著性。"""

    method: PeriodMethod | Literal["both"]
    period_range: tuple[float, float]
    significance_level: ConfidenceLevel  # type: ignore
    peaks: dict[PeriodMethod, list[PeriodPeak]]
    period: float | None
    significance: PeriodSignificance | None


class SummaryRequest(AnalysisRequest):
    """描述统计请求：可选分位数与直方图分段数。"""

    quantiles: list[Annotated[float, Field(ge=0, le=1)]] = Field(
        default_factory=lambda: [0.05, 0.25, 0.5, 0.75, 0.95],
        max_length=9,
    )
    bins: int = Field(default=20, ge=2, le=200)


class Histogram(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    edges: list[float]
    counts: list[int]


class SummaryResponse(AnalysisResponse):
    """描述统计结果：均值、离散度、分位数与直方图。"""

    unit: str | None
    total_count: int
    valid_count: int
    missing_count: int
    mean: float | None
    std: float | None
    variance: float | None
    minimum: float | None
    maximum: float | None
    range: float | None
    skewness: float | None
    kurtosis: float | None
    quantiles: dict[str, float | None]
    histogram: Histogram
