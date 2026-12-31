"""Morlet 小波的执行约束及类型化结果。"""

import xarray as xr

from app.processing.analysis.series import Series
from app.processing.analysis.wavelet import DJ, morlet_wavelet, wavelet_octaves
from app.processing.serialization import coordinate_values
from app.schemas.analysis import WaveletRequest, WaveletResponse
from app.services.analysis.runner import (
    EASYCLIMATE_LIBRARIES,
    AnalysisSpec,
    run_analysis,
)
from app.services.dataset_store import DatasetStore


def _estimate_result_values(data: xr.DataArray) -> int:
    """
    预估小波分析结果的元素数，用于计算前的规模限制。

    按最后一维的时间样本数，使用 wavelet_octaves 和 DJ 估算尺度（周期）数量，
    再把矩阵类输出与时间、尺度方向的曲线类输出的元素数相加得到估计值。作为
    WAVELET 的 estimate_result_values 回调，在真正计算之前由 run_analysis 据此
    检查输出规模上限，避免生成过大的结果。

    Args:
        data (xr.DataArray): 已选取、时间维位于末轴的序列数组。

    Returns:
        int: 预估的结果元素总数。
    """
    samples = data.shape[-1]
    scales = 1 + int(wavelet_octaves(samples) / DJ)
    return 2 * samples * scales + 2 * samples + scales


WAVELET = AnalysisSpec(
    tool="wavelet",
    estimate_result_values=_estimate_result_values,
    libraries=EASYCLIMATE_LIBRARIES,
)


def get_wavelet(
    store: DatasetStore, dataset_id: str, request: WaveletRequest, *, preprocess_key: str | None = None
) -> WaveletResponse:
    """
    返回一维序列的小波分析结果并组装响应。

    以 WAVELET 约束与请求中的缺测策略运行 run_analysis，计算回调调用
    morlet_wavelet；随后从结果中取出 power 的时间坐标、周期、功率矩阵、局部
    显著性比值、影响锥、全局小波谱与全局显著性曲线，并回填请求中的母小波与
    显著性水平、结果属性中的 lag1 以及公共分析元数据。

    Args:
        store (DatasetStore): 数据集存储，用于打开并锁定目标数据集。
        dataset_id (str): 待分析的数据集 ID。
        request (WaveletRequest): 母小波、显著性水平、周期范围与数据选择等请求参数。
        preprocess_key (str | None): 预处理结果缓存键，非空时改用预处理输出作为数据源。

    Returns:
        WaveletResponse: 含时间、周期、功率矩阵、显著性比值、影响锥和全局谱的响应。
    """

    def calculate(series: Series) -> xr.Dataset:
        """
        在准备好的序列上执行小波变换。

        作为 run_analysis 的计算回调，把序列与外层请求参数原样交给 morlet_wavelet，
        由后者完成变换、显著性检验和全局谱计算。

        Args:
            series (Series): 已按时间维整理并按缺测策略处理的序列。

        Returns:
            xr.Dataset: 含 power、significance、coi、global_ws、global_signif 等变量的数据集。
        """
        return morlet_wavelet(series, request)

    with run_analysis(
        store,
        dataset_id,
        request,
        spec=WAVELET,
        missing=request.missing,
        calculate=calculate,
        preprocess_key=preprocess_key,
    ) as run:
        result = run.result
        return WaveletResponse(
            **run.metadata.model_dump(),
            time=coordinate_values(result["power"], "time"),
            period=result.period.values.tolist(),
            power=result.power.values.tolist(),
            significance=result.significance.values.tolist(),
            coi=result.coi.values.tolist(),
            mother=request.mother,
            significance_level=request.significance_level,
            lag1=result.attrs["lag1"],
            global_ws=result.global_ws.values.tolist(),
            global_signif=result.global_signif.values.tolist(),
        )
