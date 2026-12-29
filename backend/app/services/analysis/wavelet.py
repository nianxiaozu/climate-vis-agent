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
    """返回一维序列的小波功率、局部显著性比值和影响锥。"""

    def calculate(series: Series) -> xr.Dataset:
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
