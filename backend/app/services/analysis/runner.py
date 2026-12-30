"""共用数据选择、序列准备、资源限制和派生缓存。"""

from collections.abc import Callable, Generator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from importlib.metadata import version

import xarray as xr

from app.core.errors import ApiError
from app.processing.analysis.series import (
    MIN_SAMPLES,
    MissingPolicy,
    Series,
    SeriesError,
    prepare_series,
    raw_series,
    select_series,
)
from app.processing.selection import resolve_selection
from app.processing.serialization import to_json_safe
from app.schemas.analysis import AnalysisRequest, AnalysisResponse
from app.services.analysis.errors import AnalysisError
from app.services.dataset_store import DatasetStore
from app.services.derived_cache import DerivedCache
from app.services.nodes import DatasetNodeReadError
from app.services.preprocess_service import open_preprocessed_output
from config.app_config import app_config

ANALYSIS_VERSION = 2
MAX_INPUT_VALUES = 20_000_000
EASYCLIMATE_LIBRARIES = ("scipy", "easyclimate", "easyclimate-backend")


@dataclass(frozen=True, kw_only=True)
class AnalysisSpec:
    tool: str
    estimate_result_values: Callable[[xr.DataArray], int] | None = None
    requires_1d: bool = True
    requires_regular_sampling: bool = True
    min_samples: int = MIN_SAMPLES
    max_samples: int | None = None
    libraries: tuple[str, ...] = ("scipy",)
    raw: bool = False


@dataclass(frozen=True)
class AnalysisRun:
    source: xr.DataArray
    result: xr.Dataset
    metadata: AnalysisResponse


def _check_size(count: int, limit: int, code: str = "ANALYSIS_TOO_LARGE") -> None:
    if count > limit:
        raise AnalysisError(
            code,
            "分析规模超限，请缩小选择范围或先归约。",
            details={"count": count, "limit": limit},
        )


@contextmanager
def run_analysis(
    store: DatasetStore,
    dataset_id: str,
    request: AnalysisRequest,
    *,
    spec: AnalysisSpec,
    missing: MissingPolicy,
    calculate: Callable[[Series], xr.Dataset],
    preprocess_key: str | None = None,
) -> Generator[AnalysisRun, None, None]:
    """在数据集打开期间运行工具，调用方可用源坐标构建结果。"""
    operation = f"analysis_{spec.tool}"
    options = request.model_dump(mode="json", exclude={"selection"})
    libraries = {name: version(name) for name in spec.libraries}
    output_limit = app_config.max_result_values

    def check_result(result: xr.Dataset) -> None:
        _check_size(
            sum(variable.size for variable in result.variables.values()),
            output_limit,
            "ANALYSIS_RESULT_TOO_LARGE",
        )

    with store.open_dataset(dataset_id) as opened, ExitStack() as inputs:
        source = opened.dataset
        if preprocess_key is not None:
            try:
                source = inputs.enter_context(open_preprocessed_output(opened.node_dir, preprocess_key))
            except DatasetNodeReadError as exc:
                raise AnalysisError("INPUT_RESULT_UNAVAILABLE", "预处理结果无法读取，请重新执行预处理。") from exc
        try:
            selected = resolve_selection(source, request.selection)
        except ApiError as exc:
            raise AnalysisError(exc.code, exc.message, details=exc.details) from exc

        time_dim = selected.dimensions.get("time")
        if time_dim is None:
            raise AnalysisError(
                "MISSING_ROLE_DIMENSION",
                "请在 selection.dimensions.time 指定时间维度。",
                details={"field": "selection.dimensions.time"},
            )

        try:
            _check_size(selected.data.size, MAX_INPUT_VALUES)
            data = select_series(selected.data, time_dim, selected.reduce_dims)
            samples = data.sizes[time_dim]
            if spec.requires_1d and data.ndim != 1:
                raise AnalysisError(
                    "ANALYSIS_REQUIRES_1D",
                    "此方法需要一维时间序列，请明确指定其他维度的平均范围。",
                    details={"remaining_dims": [dim for dim in data.dims if dim != time_dim]},
                )
            if missing == "drop" and spec.requires_regular_sampling:
                raise AnalysisError(
                    "INVALID_MISSING_POLICY", "仅一维 REDFIT 支持丢弃缺测时间点。"
                )
            if samples < spec.min_samples:
                raise AnalysisError(
                    "INSUFFICIENT_SAMPLES",
                    f"分析至少需要 {spec.min_samples} 个时间样本。",
                )
            cache = DerivedCache(
                opened.node_dir,
                selected,
                extra_parameters={
                    "tool": spec.tool,
                    "analysis_version": ANALYSIS_VERSION,
                    "options": options,
                    "libraries": libraries,
                    **({"preprocess_key": preprocess_key} if preprocess_key is not None else {}),
                },
            )
            cached = cache.read_dataset(operation, validate=check_result)
            if cached is None:
                loaded = data.load()
                series = (
                    raw_series(loaded)
                    if spec.raw
                    else prepare_series(
                        loaded,
                        missing=missing,
                        regular=spec.requires_regular_sampling,
                        min_samples=spec.min_samples,
                    )
                )
                if spec.max_samples is not None:
                    _check_size(series.offsets.size, spec.max_samples)
                if spec.estimate_result_values is not None:
                    _check_size(
                        spec.estimate_result_values(series.data),
                        output_limit,
                        "ANALYSIS_RESULT_TOO_LARGE",
                    )
                result = calculate(series)
                result.attrs.update(
                    time_unit=series.time_unit,
                    sampling_interval=series.dt,
                    sample_count=series.offsets.size,
                    time_range=to_json_safe(series.time.values[[0, -1]]),
                )
                check_result(result)
                result = cache.write(operation, result, filename=opened.filename)
            else:
                result, _ = cached
        except SeriesError as exc:
            raise AnalysisError(exc.code, str(exc)) from exc

        yield AnalysisRun(
            source=data,
            result=result,
            metadata=AnalysisResponse(
                variable=selected.variable,
                time_unit=result.attrs["time_unit"],
                sampling_interval=result.attrs["sampling_interval"],
                sample_count=result.attrs["sample_count"],
                time_range=result.attrs["time_range"],
                cache_hit=cached is not None,
                cache_key=cache.key,
            ),
        )
