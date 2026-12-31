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
    center: bool = True
    result_version: int | None = None


@dataclass(frozen=True)
class AnalysisRun:
    source: xr.DataArray
    result: xr.Dataset
    metadata: AnalysisResponse


def _check_size(count: int, limit: int, code: str = "ANALYSIS_TOO_LARGE") -> None:
    """
    在数值规模超过上限时抛出带明细的分析错误。

    供输入元素数、结果变量数、样本数和预估结果规模等处共用；超限错误携带 count 与
    limit 明细，便于调用方给出可操作的提示。code 可替换以区分输入、结果或模拟
    规模超限，未超限时不做任何处理。

    Args:
        count (int): 待检查的元素或数值个数。
        limit (int): 允许的最大个数。
        code (str): 超限时使用的稳定错误码，默认 ANALYSIS_TOO_LARGE。

    Returns:
        None: 无返回值。
    """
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
    use_cache: bool = True,
) -> Generator[AnalysisRun, None, None]:
    """
    为一次分析准备数据、执行计算并复用派生缓存，产出统一的分析运行结果。

    以 spec.tool 命名操作并收集请求选项、依赖库版本和输出上限；在数据集打开期间按需
    切换到预处理输出，解析选择并要求存在时间维。随后依次检查输入规模、一维要求、
    缺测策略与最小样本数，构造 DerivedCache 尝试读缓存；未命中时加载数据，按 raw
    标记选择 raw_series 或 prepare_series，再检查最大样本数与预估结果规模，调用
    calculate 得到结果并补上时间单位、采样间隔、样本数、时间范围等属性，校验后
    写入缓存。SeriesError 转换为 AnalysisError，最终在数据集仍打开的上下文中产出
    AnalysisRun，调用方可据此使用源坐标和元数据构造响应。

    Args:
        store (DatasetStore): 数据集存储，提供带锁的 open_dataset 上下文。
        dataset_id (str): 待分析的数据集 ID。
        request (AnalysisRequest): 含数据选择及具体工具参数的请求体。
        spec (AnalysisSpec): 工具名、维度与采样要求、样本数限制及依赖库等执行约束。
        missing (MissingPolicy): 缺测值处理策略，如 error、linear 或 drop。
        calculate (Callable[[Series], xr.Dataset]): 基于准备好的序列执行具体工具的计算回调。
        preprocess_key (str | None): 预处理结果缓存键，非空时从该结果读取数据源。
        use_cache (bool): 是否读写派生缓存。随机计算可跳过缓存。

    Returns:
        Generator[AnalysisRun, None, None]: 产出含源数据、结果与公共元数据的 AnalysisRun，供 with 语句使用。
    """
    operation = f"analysis_{spec.tool}"
    options = request.model_dump(mode="json", exclude={"selection"})
    libraries = {name: version(name) for name in spec.libraries}
    output_limit = app_config.max_result_values

    def check_result(result: xr.Dataset) -> None:
        """
        检查结果数据集的变量总元素数是否超过输出上限。

        作为缓存回读校验与计算后校验的共用回调，把各变量 size 求和后交给
        _check_size，并以 ANALYSIS_RESULT_TOO_LARGE 区分结果规模超限。

        Args:
            result (xr.Dataset): 待校验的分析结果数据集。

        Returns:
            None: 无返回值。
        """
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
                    **({"result_version": spec.result_version} if spec.result_version is not None else {}),
                    "options": options,
                    "libraries": libraries,
                    **({"preprocess_key": preprocess_key} if preprocess_key is not None else {}),
                },
            )
            cached = cache.read_dataset(operation, validate=check_result) if use_cache else None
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
                        center=spec.center,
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
                if use_cache:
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
