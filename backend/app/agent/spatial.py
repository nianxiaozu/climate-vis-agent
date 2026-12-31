"""把聊天中的空间分析输入解析为工作台的变量选择。"""

from dataclasses import dataclass

from app.agent.plotting import infer_dimensions
from app.processing.selection import merge_dimension_mapping
from app.schemas.agent import ChatReferenceDataset
from app.schemas.datasets import DimensionMapping, VariableDataRequest
from app.services.analysis import AnalysisError
from app.services.dataset_store import DatasetNotFoundError, DatasetStore


@dataclass(frozen=True)
class AttachedDataset:
    dataset_id: str
    filename: str
    selection: VariableDataRequest | None


def attached_datasets(
    store: DatasetStore, entries: list[ChatReferenceDataset], current: str | None,
) -> tuple[AttachedDataset, ...]:
    """
    把聊天上下文中的参考数据集条目解析为可用的附加数据集。

    以当前数据集标识初始化去重集合，跳过与当前数据集或先前条目重复的 dataset_id；
    对每个条目通过 store.get_filename 取原始文件名，找不到的数据集被静默忽略，
    其余连同其变量选择一起封装成 AttachedDataset，最终返回不可变元组。

    Args:
        store (DatasetStore): 数据集存储，用于查询原始文件名。
        entries (list[ChatReferenceDataset]): 聊天上下文中添加的参考数据集条目。
        current (str | None): 当前目标数据集标识，用于排除自身。

    Returns:
        tuple[AttachedDataset, ...]: 去重且仍存在的数据集及其选择。
    """
    datasets = []
    seen = {current}
    for entry in entries:
        if entry.dataset_id in seen:
            continue
        seen.add(entry.dataset_id)
        try:
            filename = store.get_filename(entry.dataset_id)
        except DatasetNotFoundError:
            continue
        datasets.append(AttachedDataset(entry.dataset_id, filename, entry.selection))
    return tuple(datasets)


def select_reference_dataset(
    datasets: tuple[AttachedDataset, ...], identifier: str,
) -> AttachedDataset:
    """
    按数据集编号或文件名定位唯一的参考数据集。

    优先按 dataset_id 精确匹配；未命中则按文件名匹配，恰好一个结果时返回它。
    同名文件有多个时抛出 AMBIGUOUS_REFERENCE_DATASET 要求改用编号，
    完全没有匹配时抛出 REFERENCE_DATASET_NOT_IN_CONTEXT 提示先把文件加入聊天数据上下文。

    Args:
        datasets (tuple[AttachedDataset, ...]): 已解析的附加参考数据集。
        identifier (str): 用户给出的数据集编号或原始文件名。

    Returns:
        AttachedDataset: 唯一匹配的附加数据集。
    """
    exact = next((item for item in datasets if item.dataset_id == identifier), None)
    if exact:
        return exact
    matches = [item for item in datasets if item.filename == identifier]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise AnalysisError("AMBIGUOUS_REFERENCE_DATASET", "上下文内有同名参考数据集，请指定数据集编号。")
    raise AnalysisError("REFERENCE_DATASET_NOT_IN_CONTEXT", "请先把参考数据集添加到聊天侧栏的数据上下文。")


def combine_selection(
    base: VariableDataRequest | None, override: VariableDataRequest | None,
) -> VariableDataRequest:
    """
    把用户显式指定的变量选择叠加到基础选择上。

    没有 override 时要求 base 存在，否则抛出 MISSING_SELECTION，存在则原样返回；
    基础选择缺失或变量与 override 不同时直接采用 override（视为另选变量）。
    变量相同时只取 override 中显式设置的字段，并把 dimensions 与基础映射合并后生成副本，
    其余未设置的字段沿用基础选择。

    Args:
        base (VariableDataRequest | None): 工作台或上下文已有的变量选择。
        override (VariableDataRequest | None): 用户明确指定的变量、维度或范围。

    Returns:
        VariableDataRequest: 合并后的变量数据请求。
    """
    if override is None:
        if base is None:
            raise AnalysisError("MISSING_SELECTION", "请先选择分析所需的变量。")
        return base
    if base is None or base.variable != override.variable:
        return override
    updates = override.model_dump(exclude_unset=True)
    if "dimensions" in updates:
        updates["dimensions"] = merge_dimension_mapping(base.dimensions, override.dimensions)
    return base.model_copy(update=updates)


def prepare_selection(
    selection: VariableDataRequest, axes: dict[str, int], roles: tuple[str, ...],
    *, saved: DimensionMapping | None = None, reduce_dims: list[str] | None = None,
) -> VariableDataRequest:
    """
    补全维度角色映射并确定需要平均的维度，生成最终变量数据请求。

    依次合并由轴名推断的映射、工作台保存的映射与选择自带的映射；只要求时间轴时，
    若恰好只有一个长度大于 1 的轴则自动把它作为时间轴。缺少必要角色时抛出 MISSING_ROLE_DIMENSION，
    并在详情中给出变量、缺失角色与可用维度。未显式给出 reduce_dims 时沿用选择中的设置，
    再据保留角色计算要平均的其余维度：型态相关的 lat/lon 场景会额外保留时间轴交由服务求平均；
    一维分析或非型态相关空间场若仍有长度大于 1 的剩余维度则抛出 INVALID_REDUCE_DIMS，要求明确指定归约维度。

    Args:
        selection (VariableDataRequest): 待补全的变量数据请求。
        axes (dict[str, int]): 变量实际维度名到长度的映射。
        roles (tuple[str, ...]): 本次分析必需的维度角色。
        saved (DimensionMapping | None): 仅关键字参数，工作台保存的维度角色映射。
        reduce_dims (list[str] | None): 仅关键字参数，显式指定要平均的实际维度名。

    Returns:
        VariableDataRequest: 含完整角色映射与归约维度的请求副本。
    """
    mapping = merge_dimension_mapping(infer_dimensions(list(axes)), saved or {})
    mapping = merge_dimension_mapping(mapping, selection.dimensions)
    if roles == ("time",) and "time" not in mapping:
        varying = [axis for axis, size in axes.items() if size > 1]
        if len(varying) == 1:
            mapping["time"] = varying[0]
    missing = [role for role in roles if not mapping.get(role)]
    if missing:
        raise AnalysisError(
            "MISSING_ROLE_DIMENSION", "请指定目标场或参考变量的实际维度。",
            details={"variable": selection.variable, "missing_roles": missing, "available_dimensions": list(axes)},
        )
    if reduce_dims is None:
        reduce_dims = selection.reduce_dims
    if reduce_dims is None:
        kept = {mapping[role] for role in roles}
        if roles == ("lat", "lon") and mapping.get("time"):
            # 型态相关服务会对选定的时间范围求平均。
            kept.add(mapping["time"])
        extra = [axis for axis in axes if axis not in kept]
        if (roles == ("time",) or (roles == ("lat", "lon") and not mapping.get("time"))) and any(
            axes[axis] > 1 for axis in extra
        ):
            raise AnalysisError(
                "INVALID_REDUCE_DIMS", "请明确指定需要平均的维度，或选择维度匹配的变量。",
                details={"variable": selection.variable, "remaining_dims": extra},
            )
        reduce_dims = extra or None
    return selection.model_copy(update={"dimensions": mapping, "reduce_dims": reduce_dims})


def variable_axes(store: DatasetStore, dataset_id: str, variable: str) -> dict[str, int]:
    """
    查询指定变量的维度名及其长度。

    遍历数据集元数据中的变量，找到同名变量后把 dimensions 与 shape 按顺序配对成字典；
    未找到时抛出 VARIABLE_NOT_FOUND 并在详情中带回变量名。

    Args:
        store (DatasetStore): 数据集存储，用于读取元数据。
        dataset_id (str): 目标数据集标识。
        variable (str): 待查询的变量名。

    Returns:
        dict[str, int]: 维度名到轴长度的映射。
    """
    for field in store.get_metadata(dataset_id).variables:
        if field.name == variable:
            return dict(zip(field.dimensions, field.shape))
    raise AnalysisError("VARIABLE_NOT_FOUND", "数据集中没有指定的变量。", details={"variable": variable})
