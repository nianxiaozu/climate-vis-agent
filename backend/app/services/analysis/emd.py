"""执行 EMD 或 EEMD 分解并组装时序分析响应。"""

import xarray as xr

from app.processing.analysis.emd import decompose
from app.processing.analysis.series import Series
from app.processing.serialization import coordinate_values
from app.schemas.analysis import EmdRequest, EmdResponse
from app.services.analysis.errors import AnalysisError
from app.services.analysis.runner import AnalysisSpec, run_analysis
from app.services.dataset_store import DatasetStore

MAX_EEMD_TRIAL_SAMPLES = 20_000_000
EMD = AnalysisSpec(
    tool="emd",
    result_version=1,
    estimate_result_values=lambda data: 2 * data.size,
    requires_regular_sampling=False,
    min_samples=2,
    center=False,
    libraries=("scipy", "easyclimate", "emd-signal"),
)


def get_emd(
    store: DatasetStore, dataset_id: str, request: EmdRequest, *, preprocess_key: str | None = None,
) -> EmdResponse:
    """
    执行 EMD 或 EEMD 分解并组装时序分析响应。

    通过 run_analysis 以 EMD 规格准备数据：允许不规则采样、最少 2 个样本、不去均值以
    保留原始信号水平，并按 2 倍数据规模预估结果大小；仅 EMD 或指定了噪声种子的 EEMD
    读写派生缓存，未指定种子的随机 EEMD 每次重新计算。计算回调先按 trials 与样本数的
    乘积检查 MAX_EEMD_TRIAL_SAMPLES 上限，再调用 decompose。最后从结果中取出 input
    与各分量，结合公共元数据、时间坐标、单位与噪声宽度组装 EmdResponse。

    Args:
        store (DatasetStore): 数据集存储，提供带锁的打开与缓存节点目录。
        dataset_id (str): 待分解的数据集 ID。
        request (EmdRequest): 变量选择、分解方法、试验次数、噪声种子等请求参数。
        preprocess_key (str | None): 输入预处理结果的缓存键。

    Returns:
        EmdResponse: 分解方法、时间轴、单位、原序列、各分量与噪声宽度。
    """
    def calculate(series: Series) -> xr.Dataset:
        """
        在序列上执行分解，并在 EEMD 时先校验试验规模上限。

        按 trials 与样本数的乘积判断是否超过 MAX_EEMD_TRIAL_SAMPLES，超限时抛出携带
        trials、samples 与 limit 详情的 ANALYSIS_TOO_LARGE 错误；否则调用 decompose
        并传入原始请求，返回含 input 与各分量的数据集。

        Args:
            series (Series): 由 run_analysis 准备的一维序列。

        Returns:
            xr.Dataset: 分解结果，含 input、各分量及 component_order、noise_width 属性。
        """
        if request.method == "eemd" and request.trials * series.offsets.size > MAX_EEMD_TRIAL_SAMPLES:
            raise AnalysisError(
                "ANALYSIS_TOO_LARGE",
                "EEMD 分解规模超限，请减少分解次数或缩小时间范围。",
                details={"trials": request.trials, "samples": series.offsets.size, "limit": MAX_EEMD_TRIAL_SAMPLES},
            )
        return decompose(series, request)

    with run_analysis(
        store,
        dataset_id,
        request,
        spec=EMD,
        missing=request.missing,
        calculate=calculate,
        preprocess_key=preprocess_key,
        use_cache=request.method == "emd" or request.noise_seed is not None,
    ) as run:
        result = run.result
        source = result["input"]
        unit = run.source.attrs.get("units")
        return EmdResponse(
            **run.metadata.model_dump(),
            method=request.method,
            time=coordinate_values(source, "time"),
            unit=str(unit) if unit else None,
            input=source.values.tolist(),
            components={name: result[name].values.tolist() for name in result.attrs["component_order"]},
            variance_contributions=result.attrs["variance_contributions"],
            noise_width=result.attrs["noise_width"],
        )
