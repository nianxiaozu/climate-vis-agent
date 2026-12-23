"""
单个数据变量的 Selection 校验、切片与统计计算。

后端不假定 time/lat/lon 的实际维度名；调用方用角色映射描述它们。
切片优先交给 xarray 的 `.sel(slice(...))`，平均使用 `.mean(...)`。
派生缓存由 service 使用 xarray/easyclimate 的 Zarr/DataNode 接口落盘，
本模块只做纯计算与规范化。
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Any

import numpy as np
import xarray as xr

from app.core.errors import ApiError
from app.schemas.datasets import Selection
from core.log import logger

ROLE_KEYS = ("time", "lat", "lon")
SPATIAL_ROLES = ("lat", "lon")


@dataclass(frozen=True)
class NormalizedRange:
    """已解析并校验的闭区间；start/end 可直接作为 xarray slice 边界。"""

    dimension: str
    start: Any
    end: Any
    canonical_start: Any
    canonical_end: Any
    available_range: list[Any]


@dataclass(frozen=True)
class ResolvedSelection:
    """针对具体 Dataset 校验通过的选择；可直接复用于计算与服务层。"""

    variable: str
    data: xr.DataArray
    dimensions: dict[str, str]
    ranges: dict[str, NormalizedRange]
    reduce_dims: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# JSON 安全转换与响应辅助
# ---------------------------------------------------------------------------


def _is_cftime(value: Any) -> bool:
    return type(value).__module__.split(".", 1)[0] == "cftime"


def _api_error(code: str, message: str, details: dict[str, Any]) -> ApiError:
    return ApiError(status_code=422, code=code, message=message, details=details)


def _canonical_number(value: float | int) -> int | float:
    number = float(value)
    if number == 0:
        return 0
    return int(number) if number.is_integer() else number


def _format_datetime64(value: np.datetime64) -> str | None:
    item = np.datetime64(value).astype("datetime64[us]").item()
    if isinstance(item, (datetime, date, time)):
        return item.isoformat()
    return None


def to_json_safe(value: Any) -> Any:
    """递归转为严格 JSON 安全值：numpy -> Python，NaN/Inf -> None。"""
    if isinstance(value, np.ndarray):
        if np.issubdtype(value.dtype, np.datetime64):
            return [to_json_safe(item) for item in value]
        return to_json_safe(value.tolist())
    if isinstance(value, dict):
        return {str(key): to_json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json_safe(item) for item in value]
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, (float, np.floating)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, np.datetime64):
        return _format_datetime64(value)
    if isinstance(value, np.generic):
        return to_json_safe(value.item())
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if _is_cftime(value):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def coordinate_values(data: xr.DataArray, dimension: str) -> list[Any]:
    coordinate = data.coords.get(dimension)
    if coordinate is None:
        raise _api_error("MISSING_COORDINATE",
            "映射维度缺少坐标数组。",
            {"field": "coordinates", "dimension": dimension},
        )
    return to_json_safe(coordinate.values)


def text_attribute(data: xr.DataArray, name: str) -> str | None:
    value = data.attrs.get(name)
    if value is None:
        return None
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


# ---------------------------------------------------------------------------
# 范围解析（按坐标真实类型）
# ---------------------------------------------------------------------------


def _invalid_range(field: str, reason: str, **details: Any) -> ApiError:
    return _api_error("INVALID_RANGE", "范围参数无效。", {"field": field, "reason": reason, **details})


def _parse_iso(bound: Any, field: str) -> datetime:
    if not isinstance(bound, str):
        raise _invalid_range(field, "expected_iso_time_string", given=str(bound))
    try:
        parsed = datetime.fromisoformat(bound.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise _invalid_range(field, "invalid_iso_time_string", given=bound) from exc
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _coordinate_kind(values: np.ndarray) -> str:
    dtype = values.dtype
    if np.issubdtype(dtype, np.datetime64):
        return "datetime64"
    if np.issubdtype(dtype, np.number) and not np.issubdtype(dtype, np.bool_) and not np.issubdtype(dtype, np.complexfloating):
        return "numeric"
    if dtype.kind == "O":
        for item in values.tolist():
            if item is None or (isinstance(item, (float, np.floating)) and math.isnan(float(item))):
                continue
            if _is_cftime(item):
                return "cftime"
            if isinstance(item, datetime):
                return "datetime"
            if isinstance(item, date):
                return "date"
            break
    raise ValueError(str(dtype))


def _valid_values(values: np.ndarray, kind: str) -> list[Any]:
    if kind == "numeric":
        finite = values[np.isfinite(values.astype(float, copy=False))]
        return finite.tolist() if finite.size else []
    if kind == "datetime64":
        valid = values[~np.isnat(values)]
        return list(valid) if valid.size else []
    return [item for item in values.tolist() if item is not None]


def _canonical(kind: str, value: Any) -> Any:
    if kind == "numeric":
        return _canonical_number(value)
    if kind == "datetime64":
        return _format_datetime64(value)
    return value.isoformat()


def _parse_bound(kind: str, bound: Any, field: str, available_range: list[Any]) -> Any:
    extra = {"available_range": available_range}
    if kind == "numeric":
        if isinstance(bound, bool) or not isinstance(bound, (int, float)):
            raise _invalid_range(field, "expected_numeric_bound", given=str(bound), **extra)
        number = float(bound)
        if not math.isfinite(number):
            raise _invalid_range(field, "bound_must_be_finite", given=str(bound), **extra)
        return number
    if kind == "datetime64":
        if not isinstance(bound, str):
            raise _invalid_range(field, "expected_iso_time_string", given=str(bound), **extra)
        try:
            parsed = np.datetime64(bound)
        except (TypeError, ValueError) as exc:
            raise _invalid_range(field, "invalid_iso_time_string", given=bound, **extra) from exc
        if np.isnat(parsed):
            raise _invalid_range(field, "invalid_iso_time_string", given=bound, **extra)
        return parsed
    parsed = _parse_iso(bound, field)
    if kind == "date":
        return parsed.date()
    return parsed


def _parse_range(
    dataset: xr.Dataset,
    dimension: str,
    bounds: tuple[Any, Any],
    *,
    field: str,
    numeric_only: bool,
) -> NormalizedRange:
    coordinate = dataset.coords.get(dimension)
    if coordinate is None or coordinate.ndim != 1 or str(coordinate.dims[0]) != dimension:
        raise _api_error("MISSING_COORDINATE",
            "按范围筛选所需的一维坐标不存在。",
            {
                "field": field,
                "dimension": dimension,
                "available_coordinates": sorted(str(name) for name in dataset.coords),
            },
        )
    values = np.asarray(coordinate.values)
    try:
        kind = _coordinate_kind(values)
    except ValueError as exc:
        raise _invalid_range(field, "unsupported_coordinate_type", dimension=dimension, coordinate_dtype=str(values.dtype)) from exc
    if numeric_only and kind != "numeric":
        raise _invalid_range(field, "coordinate_must_be_numeric", dimension=dimension, coordinate_dtype=str(values.dtype))
    valid = _valid_values(values, kind)
    if not valid:
        raise _invalid_range(field, "coordinate_has_no_valid_values", dimension=dimension)
    if kind == "numeric":
        coordinate_min = min(valid)
        coordinate_max = max(valid)
    else:
        coordinate_min = min(valid)
        coordinate_max = max(valid)
    available_range = [_canonical(kind, coordinate_min), _canonical(kind, coordinate_max)]

    def parse_one(bound: Any) -> Any:
        if kind == "cftime":
            parsed = _parse_iso(bound, field)
            sample = next(item for item in values.tolist() if item is not None)
            try:
                return type(sample)(parsed.year, parsed.month, parsed.day, parsed.hour, parsed.minute, parsed.second, parsed.microsecond)
            except (TypeError, ValueError) as exc:
                raise _invalid_range(field, "invalid_calendar_time_bound", given=str(bound), available_range=available_range) from exc
        return _parse_bound(kind, bound, field, available_range)

    start = parse_one(bounds[0])
    end = parse_one(bounds[1])
    given = [_canonical(kind, start), _canonical(kind, end)]
    if start > end:
        raise _invalid_range(field, "start_after_end", given=given, available_range=available_range)
    if start < coordinate_min or end > coordinate_max:
        raise _invalid_range(field, "out_of_coordinate_bounds", given=given, available_range=available_range)
    return NormalizedRange(dimension, start, end, *given, available_range)


# ---------------------------------------------------------------------------
# Selection 校验
# ---------------------------------------------------------------------------


def resolve_selection(
    dataset: xr.Dataset,
    selection: Selection | ResolvedSelection | dict[str, Any],
    *,
    required_roles: tuple[str, ...] = (),
    exact_dims: bool = False,
    allow_reduce_dims: bool = False,
) -> ResolvedSelection:
    """校验变量、角色映射、范围与 reduce_dims；失败抛 ApiError(422)。"""
    if isinstance(selection, ResolvedSelection):
        return selection
    if isinstance(selection, dict):
        selection = Selection.model_validate(selection)

    variable = selection.variable
    if variable not in dataset.data_vars:
        raise _api_error("VARIABLE_NOT_FOUND",
            "选择的数据变量不存在或是坐标变量。",
            {
                "field": "variable",
                "requested": variable,
                "available_variables": sorted(str(name) for name in dataset.data_vars),
                "is_coordinate": variable in dataset.coords,
            },
        )
    data = dataset[variable]
    dims = [str(d) for d in data.dims]
    raw = dict(selection.dimensions or {})
    invalid_keys = sorted(set(raw) - set(ROLE_KEYS))
    if invalid_keys:
        raise _api_error("INVALID_DIMENSION_MAPPING", "维度角色映射包含不支持的角色键。", {"field": "dimensions", "invalid_keys": invalid_keys, "allowed_roles": list(ROLE_KEYS), "available_dimensions": dims})

    mapping: dict[str, str] = {}
    for role in ROLE_KEYS:
        value = raw.get(role)
        if value is None:
            continue
        if not isinstance(value, str) or not value.strip():
            raise _api_error("INVALID_DIMENSION_MAPPING", "角色映射值必须是非空维度名。", {"field": f"dimensions.{role}", "role": role, "available_dimensions": dims})
        if value not in dims:
            raise _api_error("INVALID_DIMENSION_MAPPING", "角色映射到了当前变量中不存在的维度。", {"field": f"dimensions.{role}", "role": role, "mapped_dimension": value, "available_dimensions": dims})
        conflict = next((other for other, dim in mapping.items() if dim == value), None)
        if conflict is not None:
            raise _api_error("INVALID_DIMENSION_MAPPING", "多个角色不能映射到同一个实际维度。", {"field": "dimensions", "roles": [conflict, role], "dimension": value, "available_dimensions": dims})
        mapping[role] = value

    for role in required_roles:
        if role not in mapping:
            raise _api_error("MISSING_ROLE_DIMENSION", "缺少必要的维度角色映射。", {"field": f"dimensions.{role}", "role": role, "required_roles": list(required_roles), "available_dimensions": dims, "dimensions": mapping})
    if exact_dims and set(dims) != set(mapping.values()):
        raise _api_error("INVALID_DIMENSION_MAPPING", "变量维度必须恰好由 time/lat/lon 角色覆盖。", {"field": "dimensions", "unmapped_dimensions": sorted(set(dims) - set(mapping.values())), "available_dimensions": dims, "mapped_dimensions": mapping})

    reduce_dims: tuple[str, ...] = ()
    raw_reduce = getattr(selection, "reduce_dims", None)
    if raw_reduce is not None:
        if not allow_reduce_dims:
            raise _api_error("INVALID_DIMENSION_MAPPING", "当前接口不支持 reduce_dims。", {"field": "reduce_dims", "available_dimensions": dims})
        duplicates = sorted({dim for dim in raw_reduce if raw_reduce.count(dim) > 1})
        invalid = [dim for dim in raw_reduce if dim not in dims]
        if duplicates or invalid:
            raise _api_error("INVALID_REDUCE_DIMS", "reduce_dims 包含无效或重复维度。", {"field": "reduce_dims", "duplicate_dimensions": duplicates, "invalid_dimensions": invalid, "available_dimensions": dims})
        reduce_dims = tuple(raw_reduce)

    ranges: dict[str, NormalizedRange] = {}
    if selection.time_range is not None:
        if "time" not in mapping:
            raise _api_error("MISSING_ROLE_DIMENSION", "使用 time_range 时必须提供 time 角色映射。", {"field": "dimensions.time", "role": "time", "reason": "time_range", "required_roles": ["time"], "available_dimensions": dims, "dimensions": mapping})
        ranges["time"] = _parse_range(dataset, mapping["time"], selection.time_range, field="time_range", numeric_only=False)
    if selection.spatial_range is not None:
        invalid_spatial = sorted(set(selection.spatial_range) - set(SPATIAL_ROLES))
        if invalid_spatial:
            raise _invalid_range("spatial_range", "invalid_spatial_range_keys", invalid_keys=invalid_spatial, allowed_keys=list(SPATIAL_ROLES))
        for role in SPATIAL_ROLES:
            bounds = selection.spatial_range.get(role)
            if bounds is None:
                continue
            if role not in mapping:
                raise _api_error("MISSING_ROLE_DIMENSION", "使用空间范围时必须提供对应角色映射。", {"field": f"dimensions.{role}", "role": role, "reason": f"spatial_range.{role}", "required_roles": [role], "available_dimensions": dims, "dimensions": mapping})
            ranges[role] = _parse_range(dataset, mapping[role], bounds, field=f"spatial_range.{role}", numeric_only=True)
    return ResolvedSelection(variable, data, mapping, ranges, reduce_dims)


# ---------------------------------------------------------------------------
# 切片、平均与缓存键/provenance
# ---------------------------------------------------------------------------


def _apply_slicing(data: xr.DataArray, resolved: ResolvedSelection) -> xr.DataArray:
    if not resolved.ranges:
        return data
    # 降序或无序坐标无法可靠地按 slice 标签选择：先升序排序，再按闭区间切片
    sorted_data = data.sortby([r.dimension for r in resolved.ranges.values()])
    result = sorted_data.sel(
        {r.dimension: slice(r.start, r.end) for r in resolved.ranges.values()}
    )
    for role, normalized in resolved.ranges.items():
        if result.sizes.get(normalized.dimension, 0) == 0:
            field = "time_range" if role == "time" else f"spatial_range.{role}"
            raise _invalid_range(
                field,
                "no_coordinate_value_in_range",
                given=[normalized.canonical_start, normalized.canonical_end],
                available_range=normalized.available_range,
                dimension=normalized.dimension,
            )
    return result


def _apply_reduction(data: xr.DataArray, resolved: ResolvedSelection) -> xr.DataArray:
    if not resolved.reduce_dims:
        return data
    return data.mean(dim=list(resolved.reduce_dims), keep_attrs=True)


def _get_dataset(source: Any) -> xr.Dataset:
    if isinstance(source, xr.Dataset):
        return source
    from easyclimate import DataNode

    if isinstance(source, DataNode) and "dataset" in source and isinstance(source["dataset"], xr.Dataset):
        return source["dataset"]
    raise TypeError("source 必须是 easyclimate.DataNode 或 xarray.Dataset。")


def compute_variable_data(source: Any, selection: Selection | ResolvedSelection) -> xr.DataArray:
    """按选择切片；可选 over reduce_dims 求平均。"""
    dataset = _get_dataset(source)
    resolved = resolve_selection(dataset, selection, allow_reduce_dims=True)
    result = _apply_reduction(_apply_slicing(resolved.data, resolved), resolved)
    result.name = resolved.variable
    logger.debug("变量数据计算完成 variable={} shape={}", resolved.variable, list(result.shape))
    return result


def selected_time_count(dataset: xr.Dataset, resolved: ResolvedSelection) -> int:
    """切片后保留的时间步数量。"""
    time_dim = resolved.dimensions["time"]
    return int(_apply_slicing(resolved.data, resolved).sizes[time_dim])


def _normalized_payload(resolved: ResolvedSelection) -> dict[str, Any]:
    time_range = None
    if "time" in resolved.ranges:
        r = resolved.ranges["time"]
        time_range = [r.canonical_start, r.canonical_end]
    spatial_range: dict[str, list[Any]] = {}
    for role in SPATIAL_ROLES:
        if role in resolved.ranges:
            r = resolved.ranges[role]
            spatial_range[role] = [r.canonical_start, r.canonical_end]
    payload: dict[str, Any] = {
        "variable": resolved.variable,
        "dimensions": {role: resolved.dimensions[role] for role in ROLE_KEYS if role in resolved.dimensions},
        "time_range": time_range,
        "spatial_range": spatial_range or None,
    }
    if resolved.reduce_dims:
        payload["reduce_dims"] = sorted(resolved.reduce_dims)
    return payload


def build_cache_key(resolved: ResolvedSelection) -> str:
    """规范化选择后取 SHA-256 前 32 位 hex。"""
    serialized = json.dumps({"cache_schema": 1, **_normalized_payload(resolved)}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:32]


def build_provenance(resolved: ResolvedSelection, operation: str, **extra: Any) -> dict[str, Any]:
    """写入派生结果 DataNode metadata 的可追溯说明（JSON 安全）。"""
    payload = {
        "schema_version": 1,
        "operation": operation,
        **_normalized_payload(resolved),
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }
    payload.update(extra)
    return to_json_safe(payload)


# ---------------------------------------------------------------------------
# 核心计算函数
# ---------------------------------------------------------------------------


def compute_climatology(source: Any, selection: Selection | ResolvedSelection) -> xr.DataArray:
    """按范围切片后对 time 角色维度求算术平均（keep_attrs=True）。"""
    dataset = _get_dataset(source)
    resolved = resolve_selection(dataset, selection, required_roles=ROLE_KEYS, exact_dims=True)
    sliced = _apply_slicing(resolved.data, resolved)
    time_dim = resolved.dimensions["time"]
    result = sliced.mean(dim=time_dim, keep_attrs=True)
    result.name = resolved.variable
    logger.debug("气候态计算完成 variable={} time_count={}", resolved.variable, int(sliced.sizes[time_dim]))
    return result


def compute_regional_mean(
    source: Any,
    selection: Selection | ResolvedSelection,
    *,
    climatology: xr.DataArray | None = None,
) -> tuple[xr.DataArray, float | None]:
    """逐时间步对 lat/lon 求无权重平均得到 1D 序列；返回 (序列, 全时段标量)。"""
    dataset = _get_dataset(source)
    resolved = resolve_selection(dataset, selection, required_roles=ROLE_KEYS, exact_dims=True)
    lat_dim = resolved.dimensions["lat"]
    lon_dim = resolved.dimensions["lon"]
    if climatology is None:
        climatology = compute_climatology(dataset, resolved)
    sliced = _apply_slicing(resolved.data, resolved)
    series = sliced.mean(dim=[lat_dim, lon_dim], keep_attrs=True)
    series.name = resolved.variable
    overall_raw = float(climatology.mean(dim=[lat_dim, lon_dim]).values)
    overall = overall_raw if math.isfinite(overall_raw) else None
    logger.debug("区域平均计算完成 variable={} time_count={} overall_mean={}", resolved.variable, int(series.sizes[resolved.dimensions["time"]]), overall)
    return series, overall
