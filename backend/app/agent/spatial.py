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
    for field in store.get_metadata(dataset_id).variables:
        if field.name == variable:
            return dict(zip(field.dimensions, field.shape))
    raise AnalysisError("VARIABLE_NOT_FOUND", "数据集中没有指定的变量。", details={"variable": variable})
