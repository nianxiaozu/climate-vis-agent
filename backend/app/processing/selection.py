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
    """
    更新手动指定的角色，移除与新指定维度冲突的旧角色。

    先删除 current 中指向 overrides 已占用维度的旧角色，避免同一维度对应多个角色；再用
    overrides 覆盖同名角色，值为 None 表示撤销该角色的映射。用于合并自动推断或已保存的
    维度映射与用户手动指定项，返回新字典而不修改入参。

    Args:
        current (dict[str, str | None]): 当前的角色到维度名（或 None）的映射。
        overrides (dict[str, str | None]): 手动指定的角色映射，优先级更高且会清除冲突的
            旧角色。

    Returns:
        dict[str, str | None]: 合并后的角色映射。
    """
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
    """
    构造带字段信息的选择参数错误。

    统一使用 422 状态码，把 field 与任意附加详情合并进 ApiError.details，供 API 层转为
    统一错误响应；函数返回异常实例而不直接抛出，调用方以 raise 使用。

    Args:
        code (str): 稳定的错误码。
        message (str): 面向用户的错误提示。
        field (str): 出错的请求字段路径。
        **details (Any): 附加到 details 中的错误上下文字段。

    Returns:
        ApiError: 可直接抛出的 422 API 错误实例。
    """
    return ApiError(
        status_code=422, code=code, message=message, details={"field": field, **details}
    )


def _invalid_range(field: str, reason: str, **details: Any) -> ApiError:
    """
    构造范围参数无效的统一错误。

    固定使用 "INVALID_RANGE" 错误码与「范围参数无效。」提示，把机器可读的 reason 及
    附加详情一并交给 _error，便于调用方区分具体失败原因；返回异常实例而非直接抛出。

    Args:
        field (str): 出错的范围字段，如 "time_range" 或 "spatial_range.lat"。
        reason (str): 机器可读的失败原因标识。
        **details (Any): 附加错误上下文，如 given、available_range。

    Returns:
        ApiError: 可直接抛出的 422 API 错误实例。
    """
    return _error("INVALID_RANGE", "范围参数无效。", field, reason=reason, **details)


# 拒绝相对时间、歧义日期以及超出支持精度的小数秒。
_ISO_TIME = re.compile(
    r"([+-]?\d{4,})-(\d{2})-(\d{2})"
    r"(?:[T ](\d{2}:\d{2}(?::\d{2}(?:\.(\d{1,9}))?)?(?:Z|[+-]\d{2}:?\d{2})?))?"
)


def _parse_cf_time(match: re.Match, sample: cftime.datetime) -> cftime.datetime:
    """
    按样本日历把 ISO 时间字符串解析为 cftime 日期时间。

    只从正则匹配组读取年、月、日、时分秒与最多 9 位小数秒；小数秒超过 6 位时抛
    ValueError（cftime 仅支持微秒）。用 sample.replace 在原有日历上替换各分量，日期
    合法性交由该日历判断（如 360_day 的 2 月 30 日）；字符串带 UTC 偏移时减去偏移量，
    得到同一日历下的无偏移时间。解析异常由调用方 _parse_bound 转成 API 错误。

    Args:
        match (re.Match): _ISO_TIME 对时间字符串的完整匹配结果。
        sample (cftime.datetime): 同日历的样本日期，提供日历类型与替换基准。

    Returns:
        cftime.datetime: 与样本同日历、已处理时区偏移的日期时间。
    """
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
    """
    把范围端点转换为与坐标轴类型匹配的值。

    数值坐标只接受非字符串端点，浮点整数值会转成 int；字符串端点用于数值坐标或非字符串
    端点用于时间坐标时抛 _invalid_range（expected_numeric_bound 或 expected_iso_time_string）。
    时间端点须被 _ISO_TIME 完整匹配：cftime 坐标交给 _parse_cf_time，其余用 pd.Timestamp
    检测溢出（避免直接构造 np.datetime64 时静默回绕），带时区则转 UTC 并去掉时区，再按
    sample 类型返回 datetime 或 date。ValueError 与 OverflowError 统一转成带 given 和
    available_range 的 _invalid_range。

    Args:
        bound (RangeBound): 请求中的范围端点，数值或 ISO 时间字符串。
        sample (Any): 坐标轴的代表值（如最小值），用于判定数值、日期或 cftime 类型。
        field (str): 出错时写入错误的字段路径。
        available (list): JSON 安全的坐标轴有效范围，随错误一并返回。

    Returns:
        Any: 与坐标轴类型一致、可用于比较和切片的范围端点。
    """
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
    """
    把起止端点序列化为可复用的 JSON 安全范围值。

    用 to_json_safe 转换日期、numpy 标量等类型，并把整数值的浮点转回 int，使浮点 2.0
    与整数 2 在缓存键和响应中表示一致；返回长度为 2 的 [start, end] 列表。

    Args:
        start (Any): 已解析的范围起点。
        end (Any): 已解析的范围终点。

    Returns:
        list[RangeBound]: 规范化后的起止端点列表。
    """
    return [
        int(value) if isinstance(value, float) and value.is_integer() else value
        for value in (to_json_safe(start), to_json_safe(end))
    ]


def _slice_range(
    data: xr.DataArray, dimension: str, role: str, bounds: tuple[RangeBound, RangeBound]
) -> tuple[xr.DataArray, list[RangeBound]]:
    """
    按角色对应的坐标轴范围切片数据并返回规范化范围。

    字段名按 role 取 "time_range" 或 "spatial_range.<role>"；要求该维度存在一维 index，
    非数值坐标仅允许 time 角色，且首个有效值须为 date、np.datetime64 或 cftime.datetime。
    丢弃非有限值 / NaT 坐标、必要时按维度排序，以有效值的最小最大值作为可用范围；端点
    经 _parse_bound 解析后裁剪到可用范围，并检查顺序、交集以及切片结果是否为空。所有
    失败都抛带字段与可用范围的 ApiError。

    Args:
        data (xr.DataArray): 待切片的数据数组。
        dimension (str): 要切片的维度名。
        role (str): 维度角色（"time"、"lat" 或 "lon"），决定字段名与坐标类型限制。
        bounds (tuple[RangeBound, RangeBound]): 请求给出的起止端点。

    Returns:
        tuple[xr.DataArray, list[RangeBound]]: 切片后的数据与裁剪后、JSON 安全的实际
            起止端点。
    """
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
    """
    校验并提取请求中的维度角色映射。

    只允许 ROLE_KEYS 中的角色键，且维度名须非空并存在于 dims，同一维度不能分配给多个
    角色；值为 None 表示不映射并跳过。最后检查 required 列出的角色是否都已映射，任何
    失败都抛含可用维度列表的 ApiError（INVALID_DIMENSION_MAPPING 或
    MISSING_ROLE_DIMENSION）。

    Args:
        request (Selection): 含 dimensions 映射的选择请求。
        dims (list[str]): 数据变量实际拥有的维度名列表。
        required (list[str]): 本次调用必须映射的角色列表。

    Returns:
        dict[str, str]: 角色到维度名的有效映射。
    """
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
    """
    空间统计要求归约后的三维角色完整覆盖，普通切片仅要求筛选用到的角色。

    校验变量存在且为数据变量；spatial_range 只接受 lat / lon 键，并与 time_range 合并成
    筛选条件。spatial 模式要求 time / lat / lon 三个角色齐全，普通模式仅要求筛选用到的
    角色；再校验 VariableDataRequest 的 reduce_dims（重复、未知维度，空间模式下还不允许
    归约已映射角色），并确认空间模式归约后维度恰由三个角色覆盖。空间模式或存在归约时
    要求实数变量，随后逐项调用 _slice_range 得到切片与规范化范围，封装为 ResolvedSelection。
    所有失败都抛 ApiError。

    Args:
        dataset (xr.Dataset): 待选择的数据集。
        request (Selection): 变量、维度映射、时间与空间范围的选择请求，可含 reduce_dims。
        spatial (bool): 是否按空间统计的三维角色完整性要求校验，默认 False。

    Returns:
        ResolvedSelection: 变量名、切片后的数据、有效角色映射、实际范围与归约维度。
    """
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
