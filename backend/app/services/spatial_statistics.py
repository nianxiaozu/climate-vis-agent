"""空间统计的输入对齐、规模限制、缓存和响应。"""

from contextlib import ExitStack
from importlib.metadata import version

import numpy as np
import xarray as xr

from app.processing.analysis.series import Series, SeriesError, raw_series
from app.processing.selection import ResolvedSelection, resolve_selection
from app.processing.serialization import coordinate_values, text_attribute, to_json_safe
from app.schemas.spatial_statistics import SpatialLayer, SpatialStatisticsRequest, SpatialStatisticsResponse
from app.services.analysis.errors import AnalysisError
from app.services.analysis.runner import MAX_INPUT_VALUES
from app.services.dataset_store import DatasetStore
from app.services.derived_cache import DerivedCache
from app.services.nodes import DatasetNodeReadError
from app.services.preprocess_service import open_preprocessed_output
from config.app_config import app_config

SPATIAL_ANALYSIS_VERSION = 1
MAX_PAIR_OPERATIONS = 100_000_000


def _array(selected: ResolvedSelection, roles: tuple[str, ...], *, pattern: bool = False) -> xr.DataArray:
    data = selected.data
    if data.dtype.kind not in "iuf":
        raise AnalysisError("UNSUPPORTED_VARIABLE_TYPE", "空间分析需要实数变量。")
    if data.size > MAX_INPUT_VALUES:
        raise AnalysisError("ANALYSIS_TOO_LARGE", "输入规模超限，请缩小数据范围。")
    mapping = selected.dimensions
    if any(role not in mapping for role in roles):
        raise AnalysisError("MISSING_ROLE_DIMENSION", f"请映射所需的维度角色（{'、'.join(roles)}）。")
    dims = [mapping[role] for role in roles]
    reduce_dims = list(selected.reduce_dims)
    if pattern and "time" in mapping and mapping["time"] not in reduce_dims:
        reduce_dims.append(mapping["time"])
    if set(dims) & set(reduce_dims):
        raise AnalysisError("INVALID_REDUCE_DIMS", "保留的分析维度不能参与平均。")
    if set(data.dims) - set(dims) - set(reduce_dims):
        raise AnalysisError("INVALID_DIMENSION_MAPPING", "请映射分析维度或归约其余维度。")
    coords = {}
    for role, dim in zip(roles, dims):
        if dim not in data.coords or data[dim].dims != (dim,) or not data.sizes[dim]:
            raise AnalysisError("MISSING_COORDINATE", f"{role} 需要非空的一维坐标。")
        coordinate = data[dim]
        if not coordinate.to_index().is_unique:
            raise AnalysisError("INVALID_COORDINATE", f"{role} 坐标不能重复。")
        if role != "time" and (
            coordinate.dtype.kind not in "iuf" or not np.isfinite(coordinate.values).all()
            or (role == "lat" and np.abs(coordinate.values).max() > 90)
        ):
            raise AnalysisError("INVALID_COORDINATE", f"{role} 需要有效的经纬度坐标。")
        coords[role] = (role, coordinate.values, dict(coordinate.attrs))
    data = data.astype(np.float64).where(np.isfinite(data))
    if reduce_dims:
        data = data.mean(reduce_dims, skipna=True, keep_attrs=True)
    return xr.DataArray(data.transpose(*dims).data, dims=roles, coords=coords, attrs=data.attrs)


def _time_series(data: xr.DataArray) -> Series:
    try:
        return raw_series(data.transpose(..., "time"))
    except SeriesError as exc:
        raise AnalysisError(exc.code, str(exc)) from exc


def _align_time(field: xr.DataArray, reference: xr.DataArray) -> tuple[xr.DataArray, xr.DataArray]:
    first_unit = text_attribute(field.time, "units")
    second_unit = text_attribute(reference.time, "units")
    numeric = field.time.dtype.kind in "iuf" and reference.time.dtype.kind in "iuf"
    if numeric and first_unit and second_unit and first_unit != second_unit:
        raise AnalysisError("INCOMPATIBLE_TIME_COORDINATES", "数值时间轴的单位需要一致。")
    try:
        return xr.align(field, reference, join="inner")
    except (ValueError, TypeError) as exc:
        raise AnalysisError("INCOMPATIBLE_TIME_COORDINATES", "两个时间轴的坐标类型或日历不兼容。") from exc


def _output_limit(count: int) -> None:
    if count > app_config.max_result_values:
        raise AnalysisError("ANALYSIS_RESULT_TOO_LARGE", "空间分析结果超限，请缩小空间范围或减少模态、滞后步数。")


def _check_result(result: xr.Dataset) -> None:
    _output_limit(sum(variable.size for variable in result.data_vars.values()))


def _compute(
    field: xr.DataArray, reference: xr.DataArray | None, request: SpatialStatisticsRequest,
) -> xr.Dataset:
    from app.processing.analysis import spatial_statistics as stats

    method = request.method
    if method == "pattern-correlation":
        assert reference is not None
        _output_limit(min(field.size, reference.size) * 2 + 1)
        return stats.pattern(field.load(), reference.load())
    if reference is not None:
        # 校验各自的轴，避免排序或对齐掩盖无效坐标。
        _time_series(field)
        _time_series(reference)
        field, reference = _align_time(field, reference)
    size = field.sizes["time"]
    minimum = {"eof": 2, "kurtosis": 4, "trend": 6}.get(method, 3)
    if size < minimum:
        raise AnalysisError("INSUFFICIENT_SAMPLES", f"所选方法至少需要 {minimum} 个时间样本。")
    axis = _time_series(field)
    field = axis.data.transpose("time", "lat", "lon")
    if reference is not None:
        reference = reference.sel(time=field.time).load()
    cells = field.sizes["lat"] * field.sizes["lon"]
    map_count = {
        "trend": 3, "linear-regression": 4, "theil-sen": 4, "correlation": 2,
        "lag-correlation": len(request.lags) * 2, "skewness": 2, "kurtosis": 1,
    }.get(method, min(request.modes, size - 1, cells))
    _output_limit(cells * map_count + ((size + 2) * map_count if method == "eof" else 0))
    if method == "theil-sen" and cells * size * (size - 1) // 2 > MAX_PAIR_OPERATIONS:
        raise AnalysisError("ANALYSIS_TOO_LARGE", "Theil–Sen 成对斜率计算规模超限，请缩小时间或空间范围。")
    if method == "lag-correlation" and (axis.dt is None or max(map(abs, request.lags)) > size - 3):
        raise AnalysisError("INVALID_LAG", "滞后相关需要等间隔时间轴，每个滞后至少保留三个对齐样本。")
    field = field.load()
    if not bool(field.notnull().any()):
        raise AnalysisError("NO_USABLE_FIELD", "所选空间场没有有效数据。")
    if method == "eof":
        result = stats.eof(field, request.modes, request.latitude_weighted)
    elif method == "trend":
        elapsed = field.time.copy(data=axis.offsets)
        result = stats.trend(field, elapsed, request.significance_level)
    elif method in {"linear-regression", "theil-sen"}:
        assert reference is not None
        result = stats.regression(field, reference, robust=method == "theil-sen", alpha=request.significance_level)
    elif method in {"correlation", "lag-correlation"}:
        assert reference is not None
        lags = request.lags if method == "lag-correlation" else None
        result = stats.correlation(field, reference, lags)
    else:
        result = stats.moments(field, skewness=method == "skewness")
    return result.assign_coords(time=field.time).assign_attrs(time_unit=axis.time_unit)


def _response(
    result: xr.Dataset, request: SpatialStatisticsRequest, selected: ResolvedSelection,
    other: ResolvedSelection | None, cache: DerivedCache, hit: bool,
) -> SpatialStatisticsResponse:
    method = request.method
    units = text_attribute(selected.data, "units")
    reference_units = text_attribute(other.data, "units") if other is not None else None
    time_unit = result.attrs.get("time_unit")
    alpha = request.significance_level

    def layer(key, label, unit=None, *, values=None, p=None, **extra):
        values = result[key] if values is None else values
        significant = None if p is None else to_json_safe(
            ((p <= alpha) & values.notnull()).transpose("lat", "lon").values,
        )
        return SpatialLayer(
            key=key, label=label, units=unit, values=to_json_safe(values.transpose("lat", "lon").values),
            significant=significant, **extra,
        )

    correlation_score = None
    paired_cells = None
    if method == "eof":
        layers = []
        for index in result.mode.values:
            mode = result.sel(mode=index)
            layers.append(layer(
                f"eof-{index}", f"EOF {index}", values=mode["EOF"],
                coefficients=to_json_safe(mode["PC"].transpose("time").values),
                explained_variance=to_json_safe(mode["explained_variance"].item()),
                explained_variance_ratio=to_json_safe(mode["explained_variance_ratio"].item()),
            ))
    elif method == "trend":
        layers = [
            layer("slope", "线性趋势", f"{units or '变量单位'}/{time_unit}", p=result.mk_p),
            layer("mk_p", "MK 趋势 p 值"),
            layer("change", "顺序 MK 候选突变时间步", "时间步"),
        ]
    elif method in {"linear-regression", "theil-sen"}:
        slope_units = f"{units or '场变量单位'}/{reference_units or '参考变量单位'}"
        p = result.get("pvalue")
        layers = [layer("slope", "回归斜率", slope_units, p=p), layer("intercept", "截距", units)]
        if p is not None:
            layers.extend([layer("rvalue", "相关系数"), layer("pvalue", "回归 p 值")])
        else:
            layers.extend([
                layer("low_slope", "斜率置信区间下限", slope_units),
                layer("high_slope", "斜率置信区间上限", slope_units),
            ])
    elif method == "correlation":
        layers = [layer("corr", "Pearson 相关", p=result.pvalue), layer("pvalue", "相关 p 值")]
    elif method == "lag-correlation":
        layers = []
        for lag in result.leadlag.values:
            part = result.sel(leadlag=lag)
            layers.append(layer(f"lag-{lag}", f"滞后 {int(lag):+d} 步", values=part["corr"], p=part["pvalue"]))
    elif method == "pattern-correlation":
        layers = [layer("target", "目标型态", units), layer("reference", "参考型态", reference_units)]
        correlation_score = to_json_safe(result.pattern_correlation.item())
        paired_cells = int(result.attrs["paired_cells"])
    elif method == "skewness":
        layers = [layer("skewness", "偏度"), layer("pvalue", "正态性检验 p 值")]
    else:
        layers = [layer("kurtosis", "峰度（正态分布为 3）")]

    return SpatialStatisticsResponse(
        method=method, variable=selected.variable, reference_variable=other.variable if other is not None else None,
        lat=coordinate_values(result, "lat"), lon=coordinate_values(result, "lon"),
        time=coordinate_values(result, "time") if "time" in result.coords else [],
        time_unit=time_unit, coefficient_units=units if method == "eof" else None,
        layers=layers, significance_level=alpha,
        pattern_correlation=correlation_score, paired_cells=paired_cells,
        cache_hit=hit, cache_key=cache.key,
    )


def get_spatial_statistics(
    store: DatasetStore, dataset_id: str, request: SpatialStatisticsRequest,
    *, preprocess_key: str | None = None,
) -> SpatialStatisticsResponse:
    reference_id = request.reference.dataset_id if request.reference else dataset_id
    is_pattern = request.method == "pattern-correlation"
    with ExitStack() as stack:
        # 同数据集只打开一次。跨文件按稳定顺序获取 DatasetStore 的锁。
        opened = {key: stack.enter_context(store.open_dataset(key)) for key in sorted({dataset_id, reference_id})}
        source = opened[dataset_id]
        target = source.dataset
        if preprocess_key is not None:
            try:
                target = stack.enter_context(open_preprocessed_output(source.node_dir, preprocess_key))
            except DatasetNodeReadError as exc:
                raise AnalysisError("INPUT_RESULT_UNAVAILABLE", "预处理结果无法读取，请重新执行预处理。") from exc
        selected = resolve_selection(target, request.selection, spatial=not is_pattern)
        other = None
        if request.reference:
            other = resolve_selection(opened[reference_id].dataset, request.reference.selection)
        options = request.model_dump(mode="json", exclude={"selection"})
        if other is not None:
            options["reference"] = {
                "dataset_id": reference_id, "variable": other.variable, "dimensions": other.dimensions,
                "ranges": other.ranges, "reduce_dims": sorted(other.reduce_dims),
            }
        cache = DerivedCache(source.node_dir, selected, extra_parameters={
            "spatial_analysis": SPATIAL_ANALYSIS_VERSION, "options": options,
            "libraries": {name: version(name) for name in ("easyclimate", "xeofs", "scipy", "numba")},
            **({"preprocess_key": preprocess_key} if preprocess_key is not None else {}),
        })
        operation = f"spatial_{request.method}"
        cached = cache.read_dataset(operation, validate=_check_result)
        if cached is None:
            roles = ("lat", "lon") if is_pattern else ("time", "lat", "lon")
            field = _array(selected, roles, pattern=is_pattern)
            reference = _array(other, roles if is_pattern else ("time",), pattern=is_pattern) if other is not None else None
            result = _compute(field, reference, request)
            _check_result(result)
            result = cache.write(operation, result, filename=source.filename)
        else:
            result, _ = cached
        return _response(result, request, selected, other, cache, cached is not None)
