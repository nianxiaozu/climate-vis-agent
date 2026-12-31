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
    """
    依据维度名别名推断 time、lat、lon 角色对应的实际维度名。

    先把维度名去空白、转小写并把空白与连字符替换为下划线，再与 ROLE_ALIASES 中的别名比对；
    某角色恰有一个候选时直接采用，多个候选时仅在与角色名完全相同的候选唯一时才采用，
    其余情况不写入结果，避免把不确定的维度误映射为坐标角色。

    Args:
        dimensions (list[str]): 变量的实际维度名列表。

    Returns:
        dict[str, str]: 角色名到实际维度名的映射，仅包含可以唯一确定的角色。
    """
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
    """
    判断变量的 dtype 是否为可用于绘图计算的数值类型。

    用 np.dtype 解析 dtype 并检查其 kind 是否属于整数、无符号整数和浮点数；
    dtype 无法被 numpy 识别而抛出 TypeError 时按非数值处理。

    Args:
        field (VariableMetadata): 待检查的变量或坐标元数据。

    Returns:
        bool: dtype 为整数或浮点类型时返回 True，否则返回 False。
    """
    try:
        return np.dtype(field.dtype).kind in "iuf"
    except TypeError:
        return False


def _dimension_options(
    field: VariableMetadata,
    coordinates: dict[str, VariableMetadata],
) -> dict[DimensionRole, list[str]]:
    """
    列出变量各维度角色可选的坐标维度名。

    先取变量中长度非零且存在对应一维坐标记录的维度作为 axes，再筛出数值型坐标得到 numeric_axes；
    时间角色允许使用全部 axes，而经纬度角色只使用数值型 axes，返回值覆盖 ROLE_ALIASES 中的所有角色。

    Args:
        field (VariableMetadata): 待绘图变量的元数据，使用其 dimensions 与 shape。
        coordinates (dict[str, VariableMetadata]): 数据集中一维坐标名到元数据的映射。

    Returns:
        dict[DimensionRole, list[str]]: 每个维度角色对应的候选实际维度名列表。
    """
    axes = [dim for dim, size in zip(field.dimensions, field.shape) if size and dim in coordinates]
    numeric_axes = [dim for dim in axes if _numeric(coordinates[dim])]
    return {role: axes if role == "time" else numeric_axes for role in ROLE_ALIASES}


def _matrix_axes(field: VariableMetadata, tool: PlotTool) -> list[str]:
    """
    求二维空间场绘图时应保留的原始两个维度。

    与工作台约定一致：只有 plot_spatial_field 工具才处理二维场，变量恰有两个维度时原样返回；
    多维变量则取 shape 中不为 1 的维度，仅在恰好剩下两个变化维度时返回它们，
    单点维度不计入；其他情况返回空列表，交由常规维度映射流程处理。

    Args:
        field (VariableMetadata): 待绘图变量的元数据。
        tool (PlotTool): 绘图工具名，用于区分时间序列与空间场。

    Returns:
        list[str]: 可直接作为二维场两轴的实际维度名；不适用时为空列表。
    """
    if tool != "plot_spatial_field":
        return []
    if len(field.dimensions) == 2:
        return field.dimensions
    varying = [dim for dim, size in zip(field.dimensions, field.shape) if size != 1]
    return varying if len(varying) == 2 else []


def _can_map(options: dict[DimensionRole, list[str]]) -> bool:
    """
    判断候选维度数量是否足以给每个角色分配互不相同的维度。

    把各角色的候选数量升序排列后逐一与 1、2、3 比较，等价于检查存在一组互异的维度可覆盖所需角色；
    时间轴候选集包含经纬度候选集，因此这一计数条件足以判断映射是否可能成立。

    Args:
        options (dict[DimensionRole, list[str]]): 各角色对应的候选维度名列表。

    Returns:
        bool: 候选数量满足逐个递增要求时返回 True，否则返回 False。
    """
    # 经纬度的候选集相同，时间轴的候选集包含这两者。
    counts = sorted(len(axes) for axes in options.values())
    return all(count >= needed for needed, count in enumerate(counts, start=1))


def _mapped_roles(
    dimensions: dict[str, str | None], options: dict[DimensionRole, list[str]]
) -> dict[DimensionRole, str]:
    """
    从已有维度映射中挑出合法且互不重复的角色映射。

    按 options 中各角色的顺序读取 dimensions，仅当该角色有值、值在候选列表中且尚未被其他角色占用时写入结果，
    从而避免同一实际维度被同时当作时间轴和经纬度。

    Args:
        dimensions (dict[str, str | None]): 角色到实际维度名的现有映射，值可为 None。
        options (dict[DimensionRole, list[str]]): 各角色允许使用的候选维度名列表。

    Returns:
        dict[DimensionRole, str]: 通过校验的角色到实际维度名的映射。
    """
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
    """
    在没有显式指定变量时挑选唯一可绘制的数值变量。

    遍历字段，跳过非数值变量；二维场变量若其两个轴都有一维坐标则记为可直接识别，其余变量按绘图工具
    所需的角色筛选候选，并用推断映射与工作台保存的映射合并后判断能否满足全部角色。
    优先返回已识别变量，否则退而选择仍具备足够候选维度、可由用户确认映射的变量；
    没有候选时抛出 NO_PLOTTABLE_VARIABLE，候选多于一个时抛出 AMBIGUOUS_PLOT_VARIABLE 并在详情中列出前 20 个变量。

    Args:
        fields (dict[str, VariableMetadata]): 变量名到变量元数据的映射。
        coordinates (dict[str, VariableMetadata]): 一维坐标名到元数据的映射。
        tool (PlotTool): 绘图工具名，决定所需维度角色及二维场判定。
        saved_mappings (dict[str, DimensionMapping]): 工作台按变量保存的维度角色映射。

    Returns:
        str: 唯一合适的变量名。
    """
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
    """
    生成绘图结果中供模型阅读的精简摘要。

    只保留实际使用的工具名、变量、单位、输出维度与形状以及被平均的维度，
    不把完整数组写入发给模型的文本，完整数据仍由前端和会话历史持有。

    Args:
        result (PlotResult): 已完成的绘图结果，读取其 selection 与 data。

    Returns:
        dict: 包含 tool、variable、units、dimensions、shape、reduce_dims 字段的摘要字典。
    """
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
    """
    把绘图意图解析为变量切片请求，并返回绘图结果或待确认映射的检查点。

    先从元数据整理变量与一维坐标，并在工作台选择与工具指定变量冲突时报错；未指定变量时自动挑选。
    校验变量存在且为数值类型，再依据二维场轴或绘图工具所需角色、以及请求中的时间与空间范围，
    合并出必须映射的角色并检查候选维度是否足够。角色尚未完全映射时返回 PlotCheckpoint，
    由前端提示用户选择维度；映射齐备后计算保留维度与需要平均的维度，调用 get_variable_data 取得数据并返回 PlotResult。

    Args:
        store (DatasetStore): 数据集存储，用于读取元数据与变量数据。
        dataset_id (str): 当前数据集标识。
        selection (VariableDataRequest | None): 工作台当前变量选择；为 None 时由工具自行构造。
        variable (str | None): 工具调用指定的变量名；与 selection 不一致时视为冲突。
        tool_name (PlotTool): 绘图工具名，决定所需角色及二维场处理。
        tool_call_id (str): 本次工具调用 ID，用于回填结果与检查点。
        saved_mappings (dict[str, DimensionMapping] | None): 仅关键字参数，工作台按变量保存的维度角色映射。

    Returns:
        PlotResult | PlotCheckpoint: 含变量数据的绘图结果，或需要用户确认维度映射的检查点。
    """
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
    """
    使用用户确认的维度映射恢复被中断的绘图流程。

    先校验提交的映射：角色必须来自检查点给出的可选项、必要角色不能留空、不同角色不能使用同一维度，
    且每个维度必须在该角色的候选列表中，任一条件不满足则抛出 INVALID_PLOT_MAPPING。
    随后把映射合并进检查点的选择并再次调用 plot_variable；若仍返回 PlotCheckpoint 说明映射无法绘图，同样报错。

    Args:
        store (DatasetStore): 数据集存储，供后续读取元数据与变量数据。
        checkpoint (PlotSelection): 绘图暂停时保存的检查点，含选择、候选维度与必要角色。
        dimensions (DimensionMapping): 用户确认的角色到实际维度名的映射。

    Returns:
        PlotResult: 恢复执行后得到的绘图结果。
    """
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
