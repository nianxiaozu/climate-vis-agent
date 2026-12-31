"""功率谱方法的选择、执行约束以及类型化结果。"""

import xarray as xr

from app.processing.analysis.series import Series
from app.processing.analysis.spectrum import LEVELS, power_spectrum
from app.processing.serialization import coordinate_values, to_json_safe
from app.schemas.analysis import PowerSpectrumRequest, PowerSpectrumResponse
from app.services.analysis.redfit_process import run_redfit
from app.services.analysis.runner import (
    EASYCLIMATE_LIBRARIES,
    AnalysisSpec,
    run_analysis,
)
from app.services.dataset_store import DatasetStore
from config.app_config import app_config


PERIODOGRAM = AnalysisSpec(
    tool="power_spectrum",
    requires_1d=False,
)
REDFIT = AnalysisSpec(
    tool="power_spectrum",
    requires_regular_sampling=False,
    min_samples=16,
    max_samples=5120,
    libraries=EASYCLIMATE_LIBRARIES,
)


def get_power_spectrum(
    store: DatasetStore, dataset_id: str, request: PowerSpectrumRequest, *, preprocess_key: str | None = None
) -> PowerSpectrumResponse:
    """
    按请求方法计算功率谱并整理成带坐标与阈值的响应。

    根据 method 选择 REDFIT 或周期图：分别使用对应的执行约束，且计算回调调用
    run_redfit 或带输出上限的 power_spectrum。结果以频率为最后一维，若源数据已有
    freq 维则逐次加下划线生成不冲突的频率维名；其余维坐标优先取自源坐标，缺失时
    退化为序号。90/95/99 三组阈值统一转为 JSON 安全值，只有 REDFIT 额外返回与
    请求显著性水平对应的阈值曲线和显著性水平。

    Args:
        store (DatasetStore): 数据集存储，用于打开并锁定目标数据集。
        dataset_id (str): 待分析的数据集 ID。
        request (PowerSpectrumRequest): 谱方法、缺测策略、频率范围与窗函数等请求参数。
        preprocess_key (str | None): 预处理结果的缓存键，非空时改用预处理输出作为数据源。

    Returns:
        PowerSpectrumResponse: 含频率、功率、维度与坐标、显著性阈值及公共元数据的响应。
    """

    is_redfit = request.method == "redfit"

    def calculate(series: Series) -> xr.Dataset:
        """
        按所选方法执行功率谱计算。

        作为 run_analysis 的计算回调，REDFIT 走独立子进程 run_redfit；周期图则调用
        power_spectrum，并传入应用配置的结果值上限以约束输出规模。

        Args:
            series (Series): 已按时间维整理并按缺测策略处理的序列。

        Returns:
            xr.Dataset: 含 freq 频率坐标、power 与各显著性阈值变量的数据集。
        """
        if is_redfit:
            return run_redfit(series, request)
        return power_spectrum(series, request, app_config.max_result_values)

    with run_analysis(
        store,
        dataset_id,
        request,
        spec=REDFIT if is_redfit else PERIODOGRAM,
        missing=request.missing,
        calculate=calculate,
        preprocess_key=preprocess_key,
    ) as run:
        data, result = run.source, run.result
        dims = list(data.dims[:-1])
        freq_dim = "freq"
        while freq_dim in dims:
            freq_dim = f"_{freq_dim}"
        freq = result.freq.values.tolist()
        thresholds = {
            str(level): to_json_safe(result[f"threshold_{level}"].values)
            for level in LEVELS
        }
        coordinates = {
            dim: coordinate_values(data, dim)
            if dim in data.coords
            else list(range(data.sizes[dim]))
            for dim in dims
        }
        return PowerSpectrumResponse(
            **run.metadata.model_dump(),
            method=request.method,
            freq=freq,
            power=to_json_safe(result.power.values),
            dims=[*dims, freq_dim],
            coordinates={**coordinates, freq_dim: freq},
            thresholds=thresholds,
            hifac=result.attrs["hifac"],
            mctest=request.mctest,
            significance=thresholds[str(round(100 * request.significance_level))]
            if is_redfit
            else None,
            significance_level=request.significance_level if is_redfit else None,
        )
