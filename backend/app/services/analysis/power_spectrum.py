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
    max_samples=1024,
    libraries=EASYCLIMATE_LIBRARIES,
)


def get_power_spectrum(
    store: DatasetStore, dataset_id: str, request: PowerSpectrumRequest, *, preprocess_key: str | None = None
) -> PowerSpectrumResponse:
    """运行周期图或 REDFIT，逐点功率以频率作为末轴。"""

    is_redfit = request.method == "redfit"

    def calculate(series: Series) -> xr.Dataset:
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
