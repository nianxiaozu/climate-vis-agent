"""
单变量计算服务：加载原始 DataNode、校验选择、管理独立派生结果 DataNode。

派生结果目录结构（node_dir 为 DatasetStore.output_dir / dataset_id）：
    node_dir/derived/{operation}_{cache_key}/
        metadata.json      # DataNode 元数据：result.zarr 路径 + provenance 说明
        result.zarr/       # xarray/easyclimate Zarr；读取时用 open_datanode
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import xarray as xr

from app.processing.spatial import (
    ROLE_KEYS,
    ResolvedSelection,
    build_cache_key,
    build_provenance,
    compute_climatology,
    compute_regional_mean,
    compute_variable_data,
    coordinate_values,
    resolve_selection,
    selected_time_count,
    text_attribute,
    to_json_safe,
)
from app.schemas.datasets import (
    ClimatologyResponse,
    RegionalMeanResponse,
    Selection,
    VariableDataRequest,
    VariableDataResponse,
)
from app.services.dataset_store import DatasetNodeReadError, DatasetStore
from core.log import logger

_RESERVED_RESPONSE_FIELDS = frozenset(
    {"variable", "dimensions", "dims", "coordinates", "values", "units", "long_name", "shape", "cache_hit"}
)


@contextmanager
def _analysis_context(
    store: DatasetStore, dataset_id: str
) -> Iterator[tuple[xr.Dataset, Path]]:
    """确保原始 DataNode 存在，在 store._build_lock 内打开它；退出时关闭句柄。"""
    store.get_metadata(dataset_id)
    safe_id = store._safe_dataset_id(dataset_id)
    with store._build_lock:
        node_dir = store.output_dir / safe_id
        if not store._node_is_available(node_dir):
            raise DatasetNodeReadError(str(node_dir))
        try:
            import easyclimate as ecl

            node = ecl.open_datanode(str(node_dir))
            dataset = node["dataset"] if "dataset" in node else None
            filename = node["filename"] if "filename" in node else None
            if not isinstance(dataset, xr.Dataset) or not isinstance(filename, str):
                raise DatasetNodeReadError(str(node_dir))
        except DatasetNodeReadError:
            raise
        except Exception as exc:
            raise DatasetNodeReadError(str(node_dir)) from exc
        try:
            yield dataset, node_dir
        finally:
            try:
                dataset.close()
            except Exception:
                pass


def _entry_dir(node_dir: Path, operation: str, cache_key: str) -> Path:
    return node_dir / "derived" / f"{operation}_{cache_key}"


def _read_derived(entry_dir: Path, variable: str) -> tuple[xr.DataArray, dict[str, Any]] | None:
    """读取派生结果 DataNode；不存在返回 None，读取数据并释放 Zarr 句柄。"""
    if not (entry_dir / "metadata.json").is_file():
        return None
    try:
        import easyclimate as ecl

        node = ecl.open_datanode(str(entry_dir))
        dataset = node["result"] if "result" in node else None
        metadata = node["metadata"] if "metadata" in node else None
        if not isinstance(dataset, xr.Dataset) or variable not in dataset.data_vars or not isinstance(metadata, dict):
            raise DatasetNodeReadError(str(entry_dir))
        try:
            return dataset[variable].load(), metadata
        finally:
            dataset.close()
    except DatasetNodeReadError:
        raise
    except Exception as exc:
        logger.exception("读取派生缓存失败 entry_dir={}", entry_dir)
        raise DatasetNodeReadError(str(entry_dir)) from exc


def _write_derived(
    entry_dir: Path,
    arrays: dict[str, xr.DataArray],
    metadata: dict[str, Any],
) -> None:
    """把一个或多个 xarray 结果写成独立 DataNode（metadata.json + *.zarr）。"""
    import easyclimate as ecl

    entry_dir.parent.mkdir(parents=True, exist_ok=True)
    if entry_dir.exists():
        shutil.rmtree(entry_dir)
    node = ecl.DataNode(name=entry_dir.name)
    try:
        for name, array in arrays.items():
            # 派生结果必须落成 Zarr；先 compute 消除 dask 切片产生的不规则 chunks
            # （末块大于首块时 xarray/zarr 会拒绝写入，如 time_range 截断后的序列）。
            computed = array.compute().copy(deep=False)
            computed.encoding = {}
            for coordinate in computed.coords.values():
                coordinate.encoding = {}
            node[name] = computed
        node["metadata"] = metadata
        node.to_zarr(entry_dir)
    except Exception as exc:
        logger.exception("写入派生缓存失败 entry_dir={}", entry_dir)
        shutil.rmtree(entry_dir, ignore_errors=True)
        raise DatasetNodeReadError(str(entry_dir)) from exc


def _variable_data_response(
    result: xr.DataArray, resolved: ResolvedSelection, cache_hit: bool
) -> VariableDataResponse:
    dims = [str(dim) for dim in result.dims]
    coordinates = {dim: coordinate_values(result, dim) for dim in dims}
    payload: dict[str, Any] = {
        "variable": resolved.variable,
        "dimensions": {role: resolved.dimensions[role] for role in ROLE_KEYS if role in resolved.dimensions},
        "dims": dims,
        "coordinates": coordinates,
        "values": to_json_safe(result.values),
        "units": text_attribute(result, "units"),
        "long_name": text_attribute(result, "long_name"),
        "shape": [int(size) for size in result.shape],
        "cache_hit": cache_hit,
    }
    # 顶层坐标键：实际维度名与角色别名；与固定响应字段冲突时仅保留在 coordinates。
    for dim in dims:
        if dim not in _RESERVED_RESPONSE_FIELDS:
            payload[dim] = coordinates[dim]
    for role, dim in resolved.dimensions.items():
        if dim in coordinates and role not in _RESERVED_RESPONSE_FIELDS and role not in payload:
            payload[role] = coordinates[dim]
    return VariableDataResponse(**payload)


def _climatology_response(
    result: xr.DataArray,
    resolved: ResolvedSelection,
    cache_key: str,
    time_count: int,
    cache_hit: bool,
) -> ClimatologyResponse:
    lat_dim = resolved.dimensions["lat"]
    lon_dim = resolved.dimensions["lon"]
    field = result.transpose(lat_dim, lon_dim)
    return ClimatologyResponse(
        lat=coordinate_values(field, lat_dim),
        lon=coordinate_values(field, lon_dim),
        values=to_json_safe(field.values),
        time_count=int(time_count),
        units=text_attribute(result, "units"),
        long_name=text_attribute(result, "long_name"),
        cache_hit=cache_hit,
        cache_key=cache_key,
    )


def _regional_mean_response(
    series: xr.DataArray,
    resolved: ResolvedSelection,
    overall_mean: Any,
    climatology_cache_hit: bool,
    cache_hit: bool,
) -> RegionalMeanResponse:
    values = to_json_safe(series.values)
    if not isinstance(values, list):
        raise DatasetNodeReadError("区域平均时间序列不是一维数组。")
    return RegionalMeanResponse(
        time=coordinate_values(series, resolved.dimensions["time"]),
        values=values,
        overall_mean=to_json_safe(overall_mean),
        units=text_attribute(series, "units"),
        long_name=text_attribute(series, "long_name"),
        climatology_cache_hit=climatology_cache_hit,
        cache_hit=cache_hit,
    )


def get_variable_data(
    store: DatasetStore, dataset_id: str, request: VariableDataRequest
) -> VariableDataResponse:
    with _analysis_context(store, dataset_id) as (dataset, node_dir):
        resolved = resolve_selection(dataset, request, allow_reduce_dims=True)
        cache_key = build_cache_key(resolved)
        if not resolved.reduce_dims:
            # 纯切片不产生新的派生数据，直接计算且不读写派生缓存
            result = compute_variable_data(dataset, resolved)
            cache_hit = False
        else:
            entry_dir = _entry_dir(node_dir, "variable_data", cache_key)
            cached = _read_derived(entry_dir, resolved.variable)
            if cached is not None:
                result, _ = cached
                cache_hit = True
            else:
                result = compute_variable_data(dataset, resolved)
                metadata = build_provenance(
                    resolved, "variable_data", method="slice_and_optional_mean"
                )
                _write_derived(entry_dir, {"result": result}, metadata)
                cache_hit = False
        logger.info(
            "变量数据完成 dataset_id={} variable={} cache_key={} cache_hit={}",
            dataset_id, resolved.variable, cache_key, cache_hit,
        )
        return _variable_data_response(result, resolved, cache_hit)


def get_climatology(
    store: DatasetStore, dataset_id: str, selection: Selection
) -> ClimatologyResponse:
    with _analysis_context(store, dataset_id) as (dataset, node_dir):
        resolved = resolve_selection(dataset, selection, required_roles=ROLE_KEYS, exact_dims=True)
        cache_key = build_cache_key(resolved)
        entry_dir = _entry_dir(node_dir, "climatology", cache_key)
        cached = _read_derived(entry_dir, resolved.variable)
        if cached is not None:
            result, metadata = cached
            cache_hit = True
        else:
            result = compute_climatology(dataset, resolved)
            metadata = build_provenance(
                resolved, "climatology",
                method="arithmetic_mean_over_time",
                time_count=selected_time_count(dataset, resolved),
                time_weighting="equal",
                spatial_weighting="none",
            )
            _write_derived(entry_dir, {"result": result}, metadata)
            cache_hit = False
        time_count = metadata.get("time_count")
        if not isinstance(time_count, int):
            raise DatasetNodeReadError(str(entry_dir))
        logger.info(
            "气候态完成 dataset_id={} variable={} cache_key={} cache_hit={}",
            dataset_id, resolved.variable, cache_key, cache_hit,
        )
        return _climatology_response(result, resolved, cache_key, time_count, cache_hit)


def get_regional_mean(
    store: DatasetStore, dataset_id: str, selection: Selection
) -> RegionalMeanResponse:
    with _analysis_context(store, dataset_id) as (dataset, node_dir):
        resolved = resolve_selection(dataset, selection, required_roles=ROLE_KEYS, exact_dims=True)
        cache_key = build_cache_key(resolved)
        clim_dir = _entry_dir(node_dir, "climatology", cache_key)
        clim_cached = _read_derived(clim_dir, resolved.variable)
        if clim_cached is not None:
            climatology = clim_cached[0]
            climatology_cache_hit = True
        else:
            climatology = compute_climatology(dataset, resolved)
            metadata = build_provenance(
                resolved, "climatology",
                method="arithmetic_mean_over_time",
                time_count=selected_time_count(dataset, resolved),
                time_weighting="equal",
                spatial_weighting="none",
            )
            _write_derived(clim_dir, {"result": climatology}, metadata)
            climatology_cache_hit = False

        entry_dir = _entry_dir(node_dir, "regional_mean", cache_key)
        cached = _read_derived(entry_dir, resolved.variable)
        if cached is not None:
            series, metadata = cached
            overall = metadata.get("overall_mean")
            cache_hit = True
        else:
            series, overall = compute_regional_mean(dataset, resolved, climatology=climatology)
            metadata = build_provenance(
                resolved, "regional_mean",
                method="unweighted_spatial_mean",
                spatial_weighting="none",
                climatology_cache_key=cache_key,
                overall_mean=overall,
            )
            _write_derived(entry_dir, {"result": series}, metadata)
            cache_hit = False
        logger.info(
            "区域平均完成 dataset_id={} variable={} cache_key={} climatology_cache_hit={} cache_hit={}",
            dataset_id, resolved.variable, cache_key, climatology_cache_hit, cache_hit,
        )
        return _regional_mean_response(
            series, resolved, overall, climatology_cache_hit, cache_hit
        )
