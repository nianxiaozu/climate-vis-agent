"""功率谱方法的选择、执行约束以及类型化结果。"""

import xarray as xr

from app.processing.analysis.series import Series
from app.processing.analysis.spectrum import power_spectrum
from app.processing.serialization import coordinate_values, to_json_safe
from app.schemas.analysis import PowerSpectrumRequest, PowerSpectrumResponse
from app.services.analysis.redfit_process import run_redfit
from app.services.analysis.runner import (
    EASYCLIMATE_LIBRARIES,
    AnalysisSpec,
    run_analysis,
)
from app.services.dataset_store import DatasetStore


def _periodogram_size(data: xr.DataArray) -> int:
    samples = data.shape[-1]
    return (data.size // samples + 1) * (samples // 2)


def _redfit_size(data: xr.DataArray) -> int:
    return 3 * (data.shape[-1] // 2)


PERIODOGRAM = AnalysisSpec(
    tool="power_spectrum",
    estimate_result_values=_periodogram_size,
    requires_1d=False,
)
REDFIT = AnalysisSpec(
    tool="power_spectrum",
    estimate_result_values=_redfit_size,
    requires_regular_sampling=False,
    min_samples=16,
    max_samples=1024,
    libraries=EASYCLIMATE_LIBRARIES,
)


def get_power_spectrum(
    store: DatasetStore, dataset_id: str, request: PowerSpectrumRequest
) -> PowerSpectrumResponse:
    """运行周期图或 REDFIT，逐点功率以频率作为末轴。"""

    def calculate_redfit(series: Series) -> xr.Dataset:
        return run_redfit(series, request.significance_level)

    is_redfit = request.method == "redfit"
    with run_analysis(
        store,
        dataset_id,
        request,
        spec=REDFIT if is_redfit else PERIODOGRAM,
        missing=request.missing,
        calculate=calculate_redfit if is_redfit else power_spectrum,
    ) as run:
        data, result = run.source, run.result
        dims = list(data.dims[:-1])
        freq_dim = "freq"
        while freq_dim in dims:
            freq_dim = f"_{freq_dim}"
        freq = result.freq.values.tolist()
        significance = result["significance"].values.tolist() if is_redfit else None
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
            significance=significance,
            significance_level=request.significance_level
            if significance is not None
            else None,
        )
