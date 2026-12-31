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
PREPROCESS_VERSION = 4
PREPROCESS_OPERATION = "preprocess"


@contextmanager
def open_preprocessed_output(node_dir: Path, cache_key: str) -> Generator[xr.Dataset]:
    """
    打开指定缓存键对应的预处理结果 DataNode。

    先用 32 位十六进制的正则校验 cache_key，避免把非法键拼进路径；随后通过
    open_node 打开 node_dir/derived 下 preprocess_<缓存键> 目录的 "result"
    节点，只把其中的数据集交给 with 块使用，保留原坐标类型和属性。校验失败
    或节点无法读取时抛出 DatasetNodeReadError，调用方需自行关闭上下文。

    Args:
        node_dir (Path): 源数据集的 DataNode 目录。
        cache_key (str): 预处理结果对应的派生缓存键。

    Returns:
        Generator[xr.Dataset]: 产出已保存预处理结果数据集的生成器。
    """
    if re.fullmatch(r"[0-9a-f]{32}", cache_key) is None:
        raise DatasetNodeReadError(node_dir)
    with open_node(node_dir / "derived" / f"{PREPROCESS_OPERATION}_{cache_key}", "result") as (dataset, _):
        yield dataset


def _run_pipeline(
    store: DatasetStore, dataset_id: str, request: PreprocessRequest
) -> tuple[ResolvedSelection, xr.DataArray, bool, str, list[OperationSpec]]:
    """
    解析选择、执行预处理管线，并复用或写入派生缓存。

    先用 prepare_operations 规范化操作并以其 spec 作为缓存键和计算输入，再在
    store.open_dataset 的上下文中解析数据选择；派生缓存参数还包含
    PREPROCESS_VERSION 与规范化操作列表。命中缓存时回读结果并用
    validate_cached 复查输出规模，未命中时按应用配置的计算与输出上限执行
    apply_operations，再由 cache.write 落盘（只计算一次）。返回的布尔值表示
    是否命中缓存，规范化操作列表供响应和溯源使用。

    Args:
        store (DatasetStore): 数据集存储，用于打开原始 DataNode。
        dataset_id (str): 待处理数据集 ID。
        request (PreprocessRequest): 数据选择与按序执行的操作请求。

    Returns:
        tuple[ResolvedSelection, xr.DataArray, bool, str, list[OperationSpec]]: 数据选择、
            预处理结果、是否命中缓存、派生缓存键及补齐默认值后的操作列表。
    """
    prepared = prepare_operations(request.operations)
    operations = [operation.spec for operation in prepared]
    output_limit = app_config.max_result_values

    def validate_cached(result: xr.DataArray) -> None:
        """
        校验回读的缓存结果是否仍满足当前输出规模上限。

        用结果各维度尺寸的乘积与 app_config.max_result_values 比较，避免配置
        变更后直接返回过大的旧缓存；由 DerivedCache.read 在回读时调用，超限
        时由 check_output_size 抛出相应错误，不做任何数据改写。

        Args:
            result (xr.DataArray): 从派生缓存回读的结果数组。

        Returns:
            None: 无返回值。
        """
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
    """
    按请求的操作管线预处理一个数据变量并返回可绘图的数据。

    调用 _run_pipeline 获取选择、结果、缓存命中状态、缓存键和规范化操作，再把
    结果维度、各维坐标、数值、单位、long_name 和形状整理成 PreprocessResponse；
    operations 字段回显请求中的原始操作列表，cache_hit 与 cache_key 标明本次
    是否复用派生结果及其键。相同管线复用缓存，不重复执行计算。

    Args:
        store (DatasetStore): 数据集存储，用于打开原始 DataNode。
        dataset_id (str): 待处理数据集 ID。
        request (PreprocessRequest): 数据选择与按序执行的操作请求。

    Returns:
        PreprocessResponse: 预处理结果的数据、坐标、属性与缓存状态。
    """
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
    """
    执行预处理管线并把结果另存为新的可下载数据集。

    复用 _run_pipeline 得到结果与规范化操作，把结果 DataArray 转成以所选变量名
    命名的 Dataset，并在其 attrs 中以 JSON 字符串写入 preprocess_history，记录
    操作、次序及补齐默认值后的参数，供前端展示溯源。文件名由源文件名加工为
    preprocess_<stem>.nc，最后交给 store.save_derived_dataset 注册；返回的
    DatasetItem 可用于列表、下载或继续分析，缓存命中状态与缓存键在此被忽略。

    Args:
        store (DatasetStore): 数据集存储，用于打开原始 DataNode 并保存派生数据集。
        dataset_id (str): 待处理数据集 ID。
        request (PreprocessRequest): 数据选择与按序执行的操作请求。

    Returns:
        DatasetItem: 新注册数据集的 ID 与文件名。
    """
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
