"""编排预处理管线：加载、选择、逐操作执行、缓存与响应构建。"""

from math import prod

import xarray as xr

from app.processing.preprocess import apply_operations, check_output_size, prepare_operations
from app.processing.selection import resolve_selection
from app.processing.serialization import (
    coordinate_values,
    text_attribute,
    to_json_safe,
)
from app.schemas.preprocess import PreprocessRequest, PreprocessResponse
from app.services.dataset_store import DatasetStore
from app.services.derived_cache import DerivedCache
from config.app_config import app_config


# 算法、参数默认值或结果语义改变时递增，避免回读旧结果。
PREPROCESS_VERSION = 3


def get_preprocess(
    store: DatasetStore, dataset_id: str, request: PreprocessRequest
) -> PreprocessResponse:
    """按管线预处理单个数据变量；相同管线复用派生缓存。"""
    operations = prepare_operations(request.operations)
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
                "operations": [operation.spec.model_dump(mode="json") for operation in operations],
            },
        )

        cached = cache.read("preprocess", validate=validate_cached)
        if cached is not None:
            result, _ = cached
            hit = True
        else:
            result = apply_operations(
                selected.data,
                operations,
                work_limit=app_config.max_preprocess_values,
                output_limit=output_limit,
            )
            result = cache.write("preprocess", result, method="pipeline")
            hit = False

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
            cache_key=cache.key,
        )
