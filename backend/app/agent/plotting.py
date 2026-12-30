"""把 Agent 的绘图意图转为工作台使用的变量切片请求。"""

import re

import numpy as np

from app.processing.selection import merge_dimension_mapping
from app.schemas.agent import PlotCheckpoint, PlotResult, PlotSelection, PlotTool
from app.schemas.datasets import DimensionMapping, DimensionRole, VariableDataRequest, VariableMetadata
from app.services.analysis import AnalysisError
from app.services.dataset_store import DatasetStore
from app.services.spatial_analysis import get_variable_data


# 与工作台 dimensionMapping.ts 的默认别名一致。
ROLE_ALIASES: dict[DimensionRole, list[str]] = {
    "time": "time t date datetime year yr month mon day valid_time forecast_time timestamp ts".split(),
    "lat": "lat latitude y nav_lat yc ylat".split(),
    "lon": "lon longitude x nav_lon xc xlon".split(),
}
PLOT_ROLES: dict[PlotTool, tuple[DimensionRole, ...]] = {
    "plot_time_series": ("time",),
    "plot_spatial_field": ("lat", "lon"),
}


def infer_dimensions(dimensions: list[str]) -> dict[str, str]:
    normalized = {dim: re.sub(r"[\s-]+", "_", dim.strip().lower()) for dim in dimensions}
    mapping = {}
    for role, aliases in ROLE_ALIASES.items():
        candidates = [dim for dim, name in normalized.items() if name in aliases]
        exact = [dim for dim in candidates if normalized[dim] == role]
        if len(candidates) == 1:
            mapping[role] = candidates[0]
        elif len(exact) == 1:
            mapping[role] = exact[0]
    return mapping


def _numeric(field: VariableMetadata) -> bool:
    try:
        return np.dtype(field.dtype).kind in "iuf"
    except TypeError:
        return False


def _dimension_options(
    field: VariableMetadata,
    coordinates: dict[str, VariableMetadata],
) -> dict[DimensionRole, list[str]]:
    axes = [dim for dim, size in zip(field.dimensions, field.shape) if size and dim in coordinates]
    numeric_axes = [dim for dim in axes if _numeric(coordinates[dim])]
    return {role: axes if role == "time" else numeric_axes for role in ROLE_ALIASES}


def _matrix_axes(field: VariableMetadata, tool: PlotTool) -> list[str]:
    """与工作台一致，二维场使用原始两轴，单点维度不计入。"""
    if tool != "plot_spatial_field":
        return []
    if len(field.dimensions) == 2:
        return field.dimensions
    varying = [dim for dim, size in zip(field.dimensions, field.shape) if size != 1]
    return varying if len(varying) == 2 else []


def _can_map(options: dict[DimensionRole, list[str]]) -> bool:
    # 经纬度的候选集相同，时间轴的候选集包含这两者。
    counts = sorted(len(axes) for axes in options.values())
    return all(count >= needed for needed, count in enumerate(counts, start=1))


def _mapped_roles(
    dimensions: dict[str, str | None], options: dict[DimensionRole, list[str]]
) -> dict[DimensionRole, str]:
    mapping = {}
    for role, axes in options.items():
        dim = dimensions.get(role)
        if dim is not None and dim in axes and dim not in mapping.values():
            mapping[role] = dim
    return mapping


def _choose_variable(
    fields: dict[str, VariableMetadata],
    coordinates: dict[str, VariableMetadata],
    tool: PlotTool,
    saved_mappings: dict[str, DimensionMapping],
) -> str:
    recognized = []
    mappable = []
    for field in fields.values():
        if not _numeric(field):
            continue
        axes = _matrix_axes(field, tool)
        if axes:
            if all(dim in coordinates for dim in axes):
                recognized.append(field.name)
            continue
        all_options = _dimension_options(field, coordinates)
        options = {role: all_options[role] for role in PLOT_ROLES[tool]}
        dimensions = merge_dimension_mapping(infer_dimensions(field.dimensions), saved_mappings.get(field.name, {}))
        if len(_mapped_roles(dimensions, options)) == len(options):
            recognized.append(field.name)
        elif _can_map(options):
            mappable.append(field.name)

    candidates = recognized or mappable
    if not candidates:
        raise AnalysisError("NO_PLOTTABLE_VARIABLE", "找不到具有所需一维坐标的数值变量。")
    if len(candidates) > 1:
        raise AnalysisError(
            "AMBIGUOUS_PLOT_VARIABLE", "有多个变量可以绘制，请指定变量。",
            details={"variables": candidates[:20], "count": len(candidates)},
        )
    return candidates[0]


def plot_summary(result: PlotResult) -> dict:
    """仅将实际使用的变量、坐标角色和输出形状发给模型。"""
    return {
        "tool": result.tool,
        "variable": result.data.variable,
        "units": result.data.units,
        "dimensions": result.data.dims,
        "shape": result.data.shape,
        "reduce_dims": result.selection.reduce_dims,
    }


def plot_variable(
    store: DatasetStore,
    dataset_id: str,
    selection: VariableDataRequest | None,
    variable: str | None,
    tool_name: PlotTool,
    tool_call_id: str,
    *,
    saved_mappings: dict[str, DimensionMapping] | None = None,
) -> PlotResult | PlotCheckpoint:
    metadata = store.get_metadata(dataset_id)
    fields = {field.name: field for field in metadata.variables}
    coordinates = {
        field.name: field for field in metadata.coordinates if field.dimensions == [field.name]
    }
    saved_mappings = saved_mappings or {}
    if selection is not None and variable not in (None, selection.variable):
        raise AnalysisError("VARIABLE_SELECTION_CONFLICT", "请在工作台切换到要绘制的变量。")
    name = selection.variable if selection is not None else variable
    if name is None:
        name = _choose_variable(fields, coordinates, tool_name, saved_mappings)

    field = fields.get(name)
    if field is None:
        raise AnalysisError("VARIABLE_NOT_FOUND", "当前数据集中没有该数据变量。", details={"variable": name})
    if not _numeric(field):
        raise AnalysisError("UNSUPPORTED_VARIABLE_TYPE", "仅支持绘制实数变量。", details={"variable": name})

    if selection is None:
        selection = VariableDataRequest(variable=name, dimensions=infer_dimensions(field.dimensions))
    matrix_axes = _matrix_axes(field, tool_name)
    plot_roles = () if matrix_axes else PLOT_ROLES[tool_name]
    bounds = {"time": selection.time_range, **(selection.spatial_range or {})}
    filter_roles = (role for role in ROLE_ALIASES if bounds.get(role) is not None)
    roles = list(dict.fromkeys((*plot_roles, *filter_roles)))
    options = _dimension_options(field, coordinates)
    necessary = {role: options[role] for role in roles}
    if not _can_map(necessary):
        raise AnalysisError(
            "NO_PLOTTABLE_DIMENSIONS", "该变量没有足够的独立一维坐标来绘制此图。",
            details={"variable": name, "required_roles": list(roles)},
        )

    dimensions = merge_dimension_mapping(selection.dimensions, saved_mappings.get(name, {}))
    mapping = _mapped_roles(dimensions, {**necessary, **options})
    if any(role not in mapping for role in roles):
        return PlotCheckpoint(
            tool_call_id=tool_call_id, tool=tool_name, dataset_id=dataset_id,
            selection=selection.model_copy(update={
                "dimensions": {**mapping, **{role: mapping.get(role) for role in roles}},
            }),
            dimension_options=necessary,
            required_roles=roles,
        )

    kept_dims = set(matrix_axes) or {mapping[role] for role in plot_roles}
    request = selection.model_copy(update={
        "dimensions": mapping,
        "reduce_dims": [dim for dim in field.dimensions if dim not in kept_dims],
    })
    return PlotResult(
        tool_call_id=tool_call_id,
        tool=tool_name,
        dataset_id=dataset_id,
        selection=request,
        dimension_options={role: axes for role, axes in options.items() if axes},
        required_roles=roles,
        data=get_variable_data(store, dataset_id, request),
    )


def resume_plot(
    store: DatasetStore, checkpoint: PlotSelection, dimensions: DimensionMapping
) -> PlotResult:
    options = checkpoint.dimension_options
    required = options.keys() if checkpoint.required_roles is None else checkpoint.required_roles
    selected = [dim for dim in dimensions.values() if dim is not None]
    if (
        not dimensions.keys() <= options.keys()
        or any(not dimensions.get(role) for role in required)
        or len(set(selected)) != len(selected)
        or any(dim is not None and dim not in options[role] for role, dim in dimensions.items())
    ):
        raise AnalysisError("INVALID_PLOT_MAPPING", "请选择有效的维度，每个角色使用不同的维度。")

    mapping = merge_dimension_mapping(checkpoint.selection.dimensions, dimensions)
    result = plot_variable(
        store, checkpoint.dataset_id, checkpoint.selection.model_copy(update={"dimensions": mapping}),
        None, checkpoint.tool, checkpoint.tool_call_id,
    )
    if isinstance(result, PlotCheckpoint):
        raise AnalysisError("INVALID_PLOT_MAPPING", "当前维度映射无法绘图，请检查数据集。")
    return result
