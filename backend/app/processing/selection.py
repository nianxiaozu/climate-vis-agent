"""把 API 选择解析为一次已切片的 DataArray 和可复用的规范化参数。"""

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Any

import cftime
import numpy as np
import pandas as pd
import xarray as xr

from app.core.errors import ApiError
from app.processing.serialization import to_json_safe
from app.schemas.datasets import RangeBound, Selection, VariableDataRequest

ROLE_KEYS = ("time", "lat", "lon")


def merge_dimension_mapping(
    current: dict[str, str | None], overrides: dict[str, str | None]
) -> dict[str, str | None]:
    """更新手动指定的角色，移除与新指定维度冲突的旧角色。"""
    used = {dim for dim in overrides.values() if dim is not None}
    return {**{role: dim for role, dim in current.items() if dim not in used}, **overrides}


@dataclass(frozen=True)
class ResolvedSelection:
    variable: str
    data: xr.DataArray
    dimensions: dict[str, str]
    ranges: dict[str, list[RangeBound]]
    reduce_dims: tuple[str, ...]


def _error(code: str, message: str, field: str, **details: Any) -> ApiError:
    return ApiError(
        status_code=422, code=code, message=message, details={"field": field, **details}
    )


def _invalid_range(field: str, reason: str, **details: Any) -> ApiError:
    return _error("INVALID_RANGE", "范围参数无效。", field, reason=reason, **details)


# 拒绝相对时间、歧义日期以及超出支持精度的小数秒。
_ISO_TIME = re.compile(
    r"([+-]?\d{4,})-(\d{2})-(\d{2})"
    r"(?:[T ](\d{2}:\d{2}(?::\d{2}(?:\.(\d{1,9}))?)?(?:Z|[+-]\d{2}:?\d{2})?))?"
)


def _parse_cf_time(match: re.Match, sample: cftime.datetime) -> cftime.datetime:
    # 仅解析日期各分量，日期是否合法交给原始日历判断（360_day 有 2 月 30 日）。
    year, month, day, clock, fraction = match.groups()
    if fraction and len(fraction) > 6:
        raise ValueError("cftime 支持微秒精度")
    t = time.fromisoformat(clock) if clock else time()
    result = sample.replace(
        year=int(year),
        month=int(month),
        day=int(day),
        hour=t.hour,
        minute=t.minute,
        second=t.second,
        microsecond=t.microsecond,
    )
    offset = t.utcoffset()
    return result - offset if offset else result


def _parse_bound(bound: RangeBound, sample: Any, field: str, available: list) -> Any:
    if isinstance(sample, (int, float, np.number)):
        if isinstance(bound, str):
            raise _invalid_range(field, "expected_numeric_bound", available_range=available)
        return int(bound) if isinstance(bound, float) and bound.is_integer() else bound

    if not isinstance(bound, str):
        raise _invalid_range(field, "expected_iso_time_string", available_range=available)
    value = bound.strip()
    try:
        match = _ISO_TIME.fullmatch(value)
        if not match:
            raise ValueError(value)
        if isinstance(sample, cftime.datetime):
            return _parse_cf_time(match, sample)
        # 使用索引的时间类型检测溢出，直接构造 np.datetime64 可能静默回绕。
        parsed = pd.Timestamp(value)
        if parsed.tzinfo:
            parsed = parsed.tz_convert(timezone.utc).tz_localize(None)
        return parsed if isinstance(sample, datetime) else parsed.date()
    except (ValueError, OverflowError) as exc:
        raise _invalid_range(
            field, "invalid_iso_time_string", given=bound, available_range=available
        ) from exc


def _range_values(start: Any, end: Any) -> list[RangeBound]:
    return [
        int(value) if isinstance(value, float) and value.is_integer() else value
        for value in (to_json_safe(start), to_json_safe(end))
    ]


def _slice_range(
    data: xr.DataArray, dimension: str, role: str, bounds: tuple[RangeBound, RangeBound]
) -> tuple[xr.DataArray, list[RangeBound]]:
    field = "time_range" if role == "time" else f"spatial_range.{role}"
    if dimension not in data.indexes:
        raise _error(
            "MISSING_COORDINATE",
            "按范围筛选所需的一维坐标不存在。",
            field,
            dimension=dimension,
            available_coordinates=sorted(data.coords),
        )

    index = data.indexes[dimension]
    numeric = index.dtype.kind in "iuf"
    if not numeric and role != "time":
        raise _invalid_range(field, "coordinate_must_be_numeric", dimension=dimension)
    mask = np.isfinite(index) if numeric else index.notna()
    valid = index[mask]
    if valid.empty:
        raise _invalid_range(field, "coordinate_has_no_valid_values", dimension=dimension)
    if not numeric and not isinstance(valid[0], (date, np.datetime64, cftime.datetime)):
        raise _invalid_range(field, "unsupported_coordinate_type", dimension=dimension)

    low, high = valid.min(), valid.max()
    available = to_json_safe([low, high])
    start, end = (_parse_bound(b, low, field, available) for b in bounds)
    given = _range_values(start, end)
    if start > end:
        raise _invalid_range(field, "start_after_end", given=given, available_range=available)
    start, end = max(start, low), min(end, high)
    if start > end:
        raise _invalid_range(
            field, "no_coordinate_value_in_range", given=given, available_range=available
        )

    if len(valid) != len(index):
        data = data.isel({dimension: mask})
    if not valid.is_monotonic_increasing:
        data = data.sortby(dimension)
    sliced = data.sel({dimension: slice(start, end)})
    if not sliced.sizes[dimension]:
        raise _invalid_range(
            field, "no_coordinate_value_in_range", given=given, available_range=available
        )
    return sliced, _range_values(start, end)


def _validate_mapping(
    request: Selection, dims: list[str], required: list[str]
) -> dict[str, str]:
    mapping = {}
    invalid = request.dimensions.keys() - set(ROLE_KEYS)
    if invalid:
        raise _error(
            "INVALID_DIMENSION_MAPPING",
            "维度角色不受支持。",
            "dimensions",
            invalid_keys=sorted(invalid),
            allowed_roles=list(ROLE_KEYS),
            available_dimensions=dims,
        )
    for role, dimension in request.dimensions.items():
        if dimension is None:
            continue
        if not dimension.strip() or dimension not in dims:
            raise _error(
                "INVALID_DIMENSION_MAPPING",
                "维度名无效或不存在。",
                f"dimensions.{role}",
                mapped_dimension=dimension,
                available_dimensions=dims,
            )
        if dimension in mapping.values():
            raise _error(
                "INVALID_DIMENSION_MAPPING",
                "多个角色不能映射到同一维度。",
                "dimensions",
                dimension=dimension,
                available_dimensions=dims,
            )
        mapping[role] = dimension

    for role in required:
        if role not in mapping:
            raise _error(
                "MISSING_ROLE_DIMENSION",
                "缺少必要的维度角色映射。",
                f"dimensions.{role}",
                required_roles=required,
                available_dimensions=dims,
            )
    return mapping


def resolve_selection(
    dataset: xr.Dataset, request: Selection, *, spatial: bool = False
) -> ResolvedSelection:
    """空间统计要求归约后的三维角色完整覆盖，普通切片仅要求筛选用到的角色。"""
    variable = request.variable
    if variable not in dataset.data_vars:
        raise _error(
            "VARIABLE_NOT_FOUND",
            "选择的数据变量不存在或是坐标变量。",
            "variable",
            requested=variable,
            available_variables=sorted(dataset.data_vars),
            is_coordinate=variable in dataset.coords,
        )
    data = dataset[variable]
    dims = list(data.dims)
    spatial_ranges = request.spatial_range or {}
    invalid = spatial_ranges.keys() - {"lat", "lon"}
    if invalid:
        raise _invalid_range(
            "spatial_range", "invalid_spatial_range_keys", invalid_keys=sorted(invalid)
        )
    bounds = {"time": request.time_range, **spatial_ranges}
    filters = {role: pair for role, pair in bounds.items() if pair is not None}
    required = list(ROLE_KEYS) if spatial else list(filters)
    mapping = _validate_mapping(request, dims, required)
    reduce_dims = ()
    if isinstance(request, VariableDataRequest) and request.reduce_dims:
        reduce_dims = tuple(request.reduce_dims)
        duplicates = [dim for dim, count in Counter(reduce_dims).items() if count > 1]
        unknown = sorted(set(reduce_dims) - set(dims))
        if spatial:
            unknown = sorted(set(unknown) | (set(reduce_dims) & set(mapping.values())))
        if duplicates or unknown:
            raise _error(
                "INVALID_REDUCE_DIMS",
                "平均维度无效或重复。",
                "reduce_dims",
                duplicate_dimensions=duplicates,
                invalid_dimensions=unknown,
                available_dimensions=dims,
            )

    if spatial and (unmapped := set(dims) - set(mapping.values()) - set(reduce_dims)):
        raise _error(
            "INVALID_DIMENSION_MAPPING",
            "变量归约后的维度必须恰好由三个角色覆盖。",
            "dimensions",
            unmapped_dimensions=sorted(unmapped),
            available_dimensions=dims,
        )

    if (spatial or reduce_dims) and data.dtype.kind not in "iuf":
        raise _error(
            "UNSUPPORTED_VARIABLE_TYPE",
            "仅实数变量支持平均计算。",
            "variable",
            variable=variable,
            dtype=str(data.dtype),
        )
    ranges = {}
    for role, pair in filters.items():
        data, ranges[role] = _slice_range(data, mapping[role], role, pair)
    return ResolvedSelection(variable, data, mapping, ranges, reduce_dims)
