"""描述统计的执行约束及类型化结果。"""

import numpy as np
import xarray as xr

from app.processing.analysis.series import Series
from app.processing.analysis.summary import descriptive_summary
from app.schemas.analysis import Histogram, SummaryRequest, SummaryResponse
from app.services.analysis.runner import AnalysisSpec, run_analysis
from app.services.dataset_store import DatasetStore


SUMMARY = AnalysisSpec(
    tool="summary",
    raw=True,
    requires_1d=True,
    requires_regular_sampling=False,
    min_samples=1,
    libraries=("numpy", "scipy"),
)


def _finite_or_none(value: float) -> float | None:
    return float(value) if np.isfinite(value) else None


def get_summary(
    store: DatasetStore, dataset_id: str, request: SummaryRequest, *, preprocess_key: str | None = None,
) -> SummaryResponse:
    """在原始序列上计算均值、离散度、分位数与直方图。"""

    def calculate(series: Series) -> xr.Dataset:
        return descriptive_summary(series, request)

    with run_analysis(
        store,
        dataset_id,
        request,
        spec=SUMMARY,
        missing="error",
        calculate=calculate,
        preprocess_key=preprocess_key,
    ) as run:
        result = run.result
        total_count = int(result.attrs["total_count"])
        valid_count = int(result.attrs["valid_count"])
        return SummaryResponse(
            **run.metadata.model_dump(),
            unit=result.attrs["unit"],
            total_count=total_count,
            valid_count=valid_count,
            missing_count=total_count - valid_count,
            mean=_finite_or_none(float(result["mean"].item())),
            std=_finite_or_none(float(result["std"].item())),
            variance=_finite_or_none(float(result["variance"].item())),
            minimum=_finite_or_none(float(result["minimum"].item())),
            maximum=_finite_or_none(float(result["maximum"].item())),
            range=_finite_or_none(float(result["range"].item())),
            skewness=_finite_or_none(float(result["skewness"].item())),
            kurtosis=_finite_or_none(float(result["kurtosis"].item())),
            quantiles={
                str(q): _finite_or_none(float(value))
                for q, value in zip(result["quantile"].values, result["quantile_values"].values)
            },
            histogram=Histogram(
                edges=[float(edge) for edge in result["histogram_edges"].values],
                counts=[int(count) for count in result["histogram_counts"].values],
            ),
        )
