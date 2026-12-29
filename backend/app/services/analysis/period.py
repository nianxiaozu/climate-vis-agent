"""主周期识别的执行约束及类型化结果。"""

import numpy as np
import xarray as xr

from app.processing.analysis.periodicity import PERIOD_METHODS, identify_periods
from app.processing.analysis.series import Series
from app.schemas.analysis import PeriodPeak, PeriodRequest, PeriodResponse, PeriodSignificance
from app.services.analysis.runner import AnalysisSpec, run_analysis
from app.services.dataset_store import DatasetStore


PERIOD = AnalysisSpec(
    tool="period",
    max_samples=16_384,
)


def get_period(
    store: DatasetStore, dataset_id: str, request: PeriodRequest, *, preprocess_key: str | None = None
) -> PeriodResponse:
    """从目标范围内的谱峰和自相关峰识别显著周期。"""

    def calculate(series: Series) -> xr.Dataset:
        return identify_periods(series, request)

    with run_analysis(
        store,
        dataset_id,
        request,
        spec=PERIOD,
        missing=request.missing,
        calculate=calculate,
        preprocess_key=preprocess_key,
    ) as run:
        result = run.result
        significance = None
        period = float(result.period.item())
        if np.isfinite(period):
            p_value = float(result.p_value.item())
            significance = PeriodSignificance(
                p_value=p_value,
                level=request.significance_level,
                significant=p_value <= round(1 - request.significance_level, 10),
                simulations=result.attrs["simulations"],
                seed=request.seed,
                lag1=result.attrs["lag1"],
            )
        return PeriodResponse(
            **run.metadata.model_dump(),
            method=request.method,
            period_range=result.attrs["period_range"],
            significance_level=request.significance_level,
            peaks={
                method: [
                    PeriodPeak(period=period, statistic=score, p_value=p_value)
                    for period, score, p_value in result[f"{method}_peaks"].values.tolist()
                ]
                for method in PERIOD_METHODS
                if f"{method}_peaks" in result
            },
            period=period if significance else None,
            significance=significance,
        )
