"""编排预处理管线：加载、选择、逐操作执行、缓存与响应构建。"""

import json
import re
from collections.abc import Generator
from contextlib import contextmanager
from math import prod
from pathlib import Path

import xarray as xr

from app.processing.preprocess import apply_operations, check_output_size, prepare_operations
from app.processing.selection import ResolvedSelection, resolve_selection
from app.processing.serialization import (
    coordinate_values,
    text_attribute,
    to_json_safe,
)
from app.schemas.datasets import DatasetItem
from app.schemas.preprocess import OperationSpec, PreprocessRequest, PreprocessResponse
from app.services.dataset_store import DatasetStore
from app.services.derived_cache import DerivedCache
from app.services.nodes import DatasetNodeReadError, open_node
from config.app_config import app_config


# 算法、参数默认值或结果语义改变时递增，避免回读旧结果。
PREPROCESS_VERSION = 3
PREPROCESS_OPERATION = "preprocess"


@contextmanager
def open_preprocessed_output(node_dir: Path, cache_key: str) -> Generator[xr.Dataset]:
    """打开已执行的预处理 DataNode，保留原坐标类型和属性。"""
    if re.fullmatch(r"[0-9a-f]{32}", cache_key) is None:
        raise DatasetNodeReadError(node_dir)
    with open_node(node_dir / "derived" / f"{PREPROCESS_OPERATION}_{cache_key}", "result") as (dataset, _):
        yield dataset


def _run_pipeline(
    store: DatasetStore, dataset_id: str, request: PreprocessRequest
) -> tuple[ResolvedSelection, xr.DataArray, bool, str, list[OperationSpec]]:
    """运行管线（或读派生缓存），返回 (选择, 结果, 是否命中, 缓存键, 规范化操作)。"""
    prepared = prepare_operations(request.operations)
    operations = [operation.spec for operation in prepared]
    output_limit = app_config.max_result_values

    def validate_cached(result: xr.DataArray) -> None:
        check_output_size(prod(result.sizes.values()), output_limit)

    with store.open_dataset(dataset_id) as opened:
        selected = resolve_selection(opened.dataset, request.selection)
        cache = DerivedCache(
            opened.node_dir,
            selected,
            extra_parameters={
                "preprocess_version": PREPROCESS_VERSION,
                "operations": [operation.model_dump(mode="json") for operation in operations],
            },
        )

        cached = cache.read(PREPROCESS_OPERATION, validate=validate_cached)
        if cached is not None:
            return selected, cached[0], True, cache.key, operations
        result = apply_operations(
            selected.data,
            prepared,
            work_limit=app_config.max_preprocess_values,
            output_limit=output_limit,
        )
        result = cache.write(PREPROCESS_OPERATION, result, method="pipeline")
        return selected, result, False, cache.key, operations


def get_preprocess(
    store: DatasetStore, dataset_id: str, request: PreprocessRequest
) -> PreprocessResponse:
    """按管线预处理单个数据变量；相同管线复用派生缓存。"""
    selected, result, hit, cache_key, _ = _run_pipeline(store, dataset_id, request)
    dims = [str(dim) for dim in result.dims]
    return PreprocessResponse(
        variable=selected.variable,
        dimensions=selected.dimensions,
        dims=dims,
        coordinates={dim: coordinate_values(result, dim) for dim in dims},
        values=to_json_safe(result.values),
        units=text_attribute(result, "units"),
        long_name=text_attribute(result, "long_name"),
        shape=[int(size) for size in result.shape],
        operations=request.operations,
        cache_hit=hit,
        cache_key=cache_key,
    )


def save_preprocess(
    store: DatasetStore, dataset_id: str, request: PreprocessRequest
) -> DatasetItem:
    """运行管线并把结果另存为新数据集（可列表、可下载、可继续处理）。"""
    selected, result, _, _, operations = _run_pipeline(store, dataset_id, request)
    dataset = result.to_dataset(name=selected.variable)
    # 记录预处理溯源：执行了哪些操作、次序与补齐默认值后的参数，供前端展示。
    dataset.attrs["preprocess_history"] = json.dumps(
        [operation.model_dump(mode="json") for operation in operations],
        ensure_ascii=False,
    )
    source_filename = store.get_filename(dataset_id)
    filename = f"preprocess_{Path(source_filename).stem}.nc"
    return store.save_derived_dataset(dataset, filename)
