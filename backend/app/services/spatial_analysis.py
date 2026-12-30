"""编排数据选择、派生结果复用与 API 响应构建。"""

from math import prod
from typing import Any

import xarray as xr

from app.core.errors import ApiError
from app.processing.selection import ResolvedSelection, resolve_selection
from app.processing.serialization import coordinate_values, text_attribute, to_json_safe
from app.processing.preprocess.spatial_field import (
    compute_climatology,
    compute_regional_mean,
    compute_spatial_difference,
    compute_spatial_std,
)
from app.schemas.datasets import (
    ClimatologyResponse,
    DimensionMapping,
    RegionalMeanResponse,
    Selection,
    SpatialFieldRequest,
    SpatialFieldResponse,
    VariableDataRequest,
    VariableDataResponse,
    VariablePreviewResponse,
)
from app.services.conversation_store import ConversationStore
from app.services.dataset_store import DatasetStore
from app.services.derived_cache import DerivedCache
from app.services.nodes import DatasetNodeReadError
from config.app_config import app_config


def save_dimension_mapping(
    store: DatasetStore,
    mappings: ConversationStore,
    dataset_id: str,
    variable: str,
    dimensions: DimensionMapping,
) -> None:
    with store.open_dataset(dataset_id) as opened:
        resolve_selection(opened.dataset, Selection(variable=variable, dimensions=dimensions))
        mappings.save_variable_mapping(dataset_id, variable, dimensions)


def _check_output(data: xr.DataArray, dims: list[str]) -> None:
    """按切片和降维后的输出形状判断，避免为过大的 JSON 响应加载数据。"""
    for dim in dims:
        if dim not in data.coords:
            raise ApiError(
                status_code=422,
                code="MISSING_COORDINATE",
                message="输出维度缺少坐标数组。",
                details={"field": "coordinates", "dimension": dim},
            )
    count = prod(data.sizes[dim] for dim in dims)
    limit = app_config.max_result_values
    if count > limit:
        raise ApiError(
            status_code=422,
            code="RESULT_TOO_LARGE",
            message=f"结果超过 {limit} 个数据值，请缩小范围或增加平均维度。",
            details={"field": "variable", "count": count, "limit": limit},
        )


def get_variable_data(
    store: DatasetStore, dataset_id: str, request: VariableDataRequest
) -> VariableDataResponse:
    with store.open_dataset(dataset_id) as opened:
        selected = resolve_selection(opened.dataset, request)
        result = selected.data
        dims = [dim for dim in result.dims if dim not in selected.reduce_dims]
        _check_output(result, dims)
        hit = False
        if selected.reduce_dims:
            cache = DerivedCache(opened.node_dir, selected)
            cached = cache.read("variable_data")
            if cached is None:
                average = result.mean(dim=selected.reduce_dims, keep_attrs=True)
                result = cache.write("variable_data", average, method="slice_and_optional_mean")
            else:
                result, _ = cached
                hit = True

        return VariableDataResponse(
            variable=selected.variable,
            dimensions=selected.dimensions,
            dims=dims,
            coordinates={dim: coordinate_values(result, dim) for dim in dims},
            values=to_json_safe(result.values),
            units=text_attribute(result, "units"),
            long_name=text_attribute(result, "long_name"),
            shape=list(result.shape),
            cache_hit=hit,
        )


def get_variable_preview(
    store: DatasetStore, dataset_id: str, variable: str
) -> VariablePreviewResponse:
    with store.open_dataset(dataset_id) as opened:
        data = resolve_selection(opened.dataset, Selection(variable=variable)).data.variable
        shape = list(data.shape)
        if data.size == 0:
            return VariablePreviewResponse(shape=shape, values=[])

        # 保留各维度；最多读取 2 × 6 × 6 个原始值，再将样本转换为 JSON。
        indexers: list[slice | list[int]] = []
        for axis, size in enumerate(shape):
            axes_left = data.ndim - axis
            edge = 3 if axes_left <= 2 else 1
            if axes_left > 3:
                indexers.append(slice(0, 1))
            elif size > 2 * edge:
                indexers.append([*range(edge), *range(size - edge, size)])
            else:
                indexers.append(slice(None))

        values = to_json_safe(data[tuple(indexers)].values)
        return VariablePreviewResponse(shape=shape, values=values)


def _get_climatology(
    selected: ResolvedSelection, cache: DerivedCache
) -> tuple[xr.DataArray, bool]:
    cached = cache.read("climatology")
    if cached is not None:
        return cached[0], True

    field = cache.write(
        "climatology",
        compute_climatology(selected),
        method="arithmetic_mean_over_time",
        time_count=selected.data.sizes[selected.dimensions["time"]],
        time_weighting="equal",
        spatial_weighting="none",
    )
    return field, False


def _field_payload(
    result: xr.DataArray, selected: ResolvedSelection, cache: DerivedCache, hit: bool,
) -> dict[str, Any]:
    lat, lon = selected.dimensions["lat"], selected.dimensions["lon"]
    field = result.transpose(lat, lon)
    return {
        "lat": coordinate_values(field, lat),
        "lon": coordinate_values(field, lon),
        "values": to_json_safe(field.values),
        "time_count": selected.data.sizes[selected.dimensions["time"]],
        "units": text_attribute(field, "units"),
        "long_name": text_attribute(field, "long_name"),
        "cache_hit": hit,
        "cache_key": cache.key,
    }


def get_climatology(
    store: DatasetStore, dataset_id: str, selection: Selection,
) -> ClimatologyResponse:
    with store.open_dataset(dataset_id) as opened:
        selected = resolve_selection(opened.dataset, selection, spatial=True)
        lat, lon = selected.dimensions["lat"], selected.dimensions["lon"]
        _check_output(selected.data, [lat, lon])
        cache = DerivedCache(opened.node_dir, selected)
        result, hit = _get_climatology(selected, cache)
        return ClimatologyResponse(**_field_payload(result, selected, cache, hit))


def _resolve_baseline(dataset: xr.Dataset, request: SpatialFieldRequest) -> ResolvedSelection:
    baseline_request = request.model_copy(update={"time_range": request.baseline_time_range})
    try:
        return resolve_selection(dataset, baseline_request, spatial=True)
    except ApiError as exc:
        if exc.details.get("field") != "time_range":
            raise
        raise ApiError(
            status_code=exc.status_code, code=exc.code, message="基准时段范围无效。",
            details={**exc.details, "field": "baseline_time_range"},
        ) from exc


def get_spatial_field(
    store: DatasetStore, dataset_id: str, request: SpatialFieldRequest,
) -> SpatialFieldResponse:
    with store.open_dataset(dataset_id) as opened:
        selected = resolve_selection(opened.dataset, request, spatial=True)
        _check_output(selected.data, [selected.dimensions["lat"], selected.dimensions["lon"]])
        if request.method == "climatology":
            cache = DerivedCache(opened.node_dir, selected)
            result, hit = _get_climatology(selected, cache)
            return SpatialFieldResponse(**_field_payload(result, selected, cache, hit))

        baseline = _resolve_baseline(opened.dataset, request) if request.method == "difference" else None
        baseline_range = baseline.ranges["time"] if baseline is not None else None
        cache = DerivedCache(
            opened.node_dir, selected,
            extra_parameters={"method": request.method, "baseline_time_range": baseline_range},
        )
        operation = f"spatial_field_{request.method}"
        cached = cache.read(operation)
        if cached is None:
            field = compute_spatial_difference(selected, baseline) if baseline else compute_spatial_std(selected)
            result = cache.write(operation, field)
        else:
            result, _ = cached
        return SpatialFieldResponse(
            **_field_payload(result, selected, cache, cached is not None),
            baseline_time_range=baseline_range,
        )


def get_regional_mean(
    store: DatasetStore, dataset_id: str, selection: Selection
) -> RegionalMeanResponse:
    with store.open_dataset(dataset_id) as opened:
        selected = resolve_selection(opened.dataset, selection, spatial=True)
        time = selected.dimensions["time"]
        _check_output(selected.data, [time])
        cache = DerivedCache(opened.node_dir, selected)
        cached = cache.read("regional_mean")
        if cached is not None:
            series, metadata = cached
            if "overall_mean" not in metadata:
                raise DatasetNodeReadError(cache.path("regional_mean"))
            overall = metadata["overall_mean"]
            # 同时展示气候态缓存状态，命中序列时只检查文件是否存在。
            climate_hit = cache.exists("climatology")
        else:
            field, climate_hit = _get_climatology(selected, cache)
            series, overall = compute_regional_mean(selected, field)
            series = cache.write(
                "regional_mean",
                series,
                method="unweighted_spatial_mean",
                spatial_weighting="none",
                climatology_cache_key=cache.key,
                overall_mean=overall,
            )

        return RegionalMeanResponse(
            time=coordinate_values(series, time),
            values=to_json_safe(series.values),
            overall_mean=overall,
            units=text_attribute(series, "units"),
            long_name=text_attribute(series, "long_name"),
            climatology_cache_hit=climate_hit,
            cache_hit=cached is not None,
        )
