"""主周期识别的执行约束及类型化结果。"""

import numpy as np
import xarray as xr

from app.processing.analysis.periodicity import dominant_period
from app.processing.analysis.series import Series
from app.schemas.analysis import PeriodRequest, PeriodResponse, PeriodSignificance
from app.services.analysis.runner import AnalysisSpec, run_analysis
from app.services.dataset_store import DatasetStore


PERIOD = AnalysisSpec(
    tool="period",
    estimate_result_values=lambda _data: 2,  # 周期与 p 值两个标量。
    max_samples=16_384,
)


def get_period(
    store: DatasetStore, dataset_id: str, request: PeriodRequest
) -> PeriodResponse:
    """从谱峰或自相关峰识别主周期，并返回 AR(1) 检验结果。"""

    def calculate(series: Series) -> xr.Dataset:
        return dominant_period(series, request.method, request.seed)

    with run_analysis(
        store,
        dataset_id,
        request,
        spec=PERIOD,
        missing=request.missing,
        calculate=calculate,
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
            period=period if significance else None,
            significance=significance,
            method=request.method,
        )
