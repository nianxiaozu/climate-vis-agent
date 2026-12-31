"""每个选择、每种计算独立保存一个派生 DataNode。"""

import hashlib
import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import xarray as xr

from app.processing.selection import ResolvedSelection
from app.services.nodes import DatasetNodeReadError, open_node, write_node


class DerivedCache:
    def __init__(
        self,
        node_dir: Path,
        selection: ResolvedSelection,
        *,
        extra_parameters: dict[str, Any] | None = None,
    ) -> None:
        """
        按数据选择与附加参数确定派生结果的存放目录和缓存键。

        目录固定为 node_dir/derived；从解析后的选择中提取变量名、维度角色映射、
        时间与空间范围、归约维度并规范化为参数字典，再合并工具版本、请求选项、
        依赖库版本等 extra_parameters。对参数做按键排序的 JSON 编码并取 SHA-256
        前 32 位作为 key，使相同选择、相同工具与参数复用同一份缓存。

        Args:
            node_dir (Path): 原始数据集的 DataNode 目录。
            selection (ResolvedSelection): 已解析的数据选择，含切片数据与规范化范围。
            extra_parameters (dict[str, Any] | None): 追加到缓存键参数中的工具专属信息。

        Returns:
            None: 无返回值。
        """
        self.directory = node_dir / "derived"
        self.variable = selection.variable
        self.parameters = {
            "variable": self.variable,
            "dimensions": selection.dimensions,
            "time_range": selection.ranges.get("time"),
            "spatial_range": {k: v for k, v in selection.ranges.items() if k != "time"} or None,
            "reduce_dims": sorted(selection.reduce_dims),
        }
        if extra_parameters:
            self.parameters.update(extra_parameters)
        encoded = json.dumps(self.parameters, sort_keys=True, ensure_ascii=False)
        self.key = hashlib.sha256(encoded.encode()).hexdigest()[:32]

    def path(self, operation: str) -> Path:
        """
        生成某操作对应的派生节点目录路径。

        以 operation 与缓存键拼接成目录名，位于本实例的 derived 目录下；供存在性
        检查、读取和写入共用，保证三者指向同一份缓存。

        Args:
            operation (str): 操作名称，如 preprocess 或 analysis_power_spectrum。

        Returns:
            Path: 该操作的派生节点目录路径。
        """
        return self.directory / f"{operation}_{self.key}"

    def exists(self, operation: str) -> bool:
        """
        判断某操作的派生缓存是否已完整写入。

        同时检查节点目录下存在 metadata.json 文件与 result.zarr 目录，只有两者
        齐全才视为有效缓存，避免把上次中断留下的残缺目录当作命中。

        Args:
            operation (str): 操作名称。

        Returns:
            bool: 缓存文件与 Zarr 结果都存在时返回 True。
        """
        directory = self.path(operation)
        return (directory / "metadata.json").is_file() and (directory / "result.zarr").is_dir()

    def _read[T: (xr.DataArray, xr.Dataset)](
        self,
        operation: str,
        select: Callable[[xr.Dataset], T],
        validate: Callable[[T], None] | None,
    ) -> tuple[T, dict[str, Any]] | None:
        """
        读取派生节点并用回调挑选、校验结果。

        metadata.json 不存在时视为缓存未命中返回 None；否则用 open_node 打开
        result 键，要求节点 metadata 为字典，再由 select 从数据集中取出目标对象
        （变量或整个数据集），validate 非空时对结果做规模等校验，最后 load 后
        连同 metadata 返回。读取中的 KeyError、OSError、ValueError 统一转换为
        DatasetNodeReadError，校验回调抛出的其他异常原样传播。

        Args:
            operation (str): 操作名称，用于定位派生节点目录。
            select (Callable[[xr.Dataset], T]): 从打开的数据集中选出目标 DataArray 或 Dataset 的回调。
            validate (Callable[[T], None] | None): 对选中结果做额外校验的可选回调。

        Returns:
            tuple[T, dict[str, Any]] | None: 已加载的结果与节点 metadata，缓存不存在时为 None。
        """
        directory = self.path(operation)
        if not (directory / "metadata.json").is_file():
            return None

        with open_node(directory, "result") as (dataset, node):
            try:
                metadata = node["metadata"]
                if not isinstance(metadata, dict):
                    raise DatasetNodeReadError(directory)
                result = select(dataset)
                if validate is not None:
                    validate(result)
                return result.load(), metadata
            except (KeyError, OSError, ValueError) as exc:
                raise DatasetNodeReadError(directory) from exc

    def read(
        self, operation: str, *, validate: Callable[[xr.DataArray], None] | None = None
    ) -> tuple[xr.DataArray, dict[str, Any]] | None:
        """
        读取缓存中当前变量对应的 DataArray 结果。

        以内部 select 回调从节点数据集中取出 self.variable，变量不存在时抛出
        KeyError（会被 _read 转换为 DatasetNodeReadError），再交给 _read 完成
        打开、可选校验、加载与 metadata 返回。

        Args:
            operation (str): 操作名称，用于定位派生节点目录。
            validate (Callable[[xr.DataArray], None] | None): 对读出的 DataArray 做校验的可选回调。

        Returns:
            tuple[xr.DataArray, dict[str, Any]] | None: 已加载的变量数据与节点 metadata，未命中时为 None。
        """
        def select(dataset: xr.Dataset) -> xr.DataArray:
            """
            从派生节点数据集中取出本实例对应的数据变量。

            作为 _read 的挑选回调，检查 self.variable 是否在 data_vars 中，缺失时
            抛出 KeyError 以便上层转换为 DatasetNodeReadError。

            Args:
                dataset (xr.Dataset): 从派生节点打开的数据集。

            Returns:
                xr.DataArray: 与缓存实例变量名对应的 DataArray。
            """
            if self.variable not in dataset.data_vars:
                raise KeyError(self.variable)
            return dataset[self.variable]

        return self._read(operation, select, validate)

    def read_dataset(
        self, operation: str, *, validate: Callable[[xr.Dataset], None] | None = None
    ) -> tuple[xr.Dataset, dict[str, Any]] | None:
        """
        读取缓存中的整个结果数据集。

        与 read 共用 _read，但挑选回调直接返回打开的数据集本身，因此适用于分析
        工具产生的多变量结果；validate 非空时由 _read 在加载前对数据集做校验。

        Args:
            operation (str): 操作名称，用于定位派生节点目录。
            validate (Callable[[xr.Dataset], None] | None): 对读出数据集做校验的可选回调。

        Returns:
            tuple[xr.Dataset, dict[str, Any]] | None: 已加载的结果数据集与节点 metadata，未命中时为 None。
        """
        return self._read(operation, lambda dataset: dataset, validate)

    def write[T: (xr.DataArray, xr.Dataset)](
        self, operation: str, result: T, **details: Any
    ) -> T:
        """
        把计算结果求值一次并持久化为派生节点。

        先用 compute 触发惰性计算，然后把缓存参数、操作名、UTC 计算时间与调用方
        提供的 details 合并成 metadata；写入前用 drop_encoding 去掉继承自原始
        Zarr、与切片后分块不再匹配的编码信息，再由 write_node 创建节点。返回
        已求值的结果，便于调用方继续构造响应，同时保证同一份数据不被重复计算。

        Args:
            operation (str): 操作名称，决定派生节点目录名与 metadata 中的 operation。
            result (T): 待写入的 DataArray 或 Dataset，可为惰性对象。
            details (Any): 以 **details 接收的附加键值对，如 filename 或 method，写入节点 metadata。

        Returns:
            T: 已完成计算并写入缓存的结果对象。
        """
        computed = result.compute()
        metadata = {
            **self.parameters,
            "operation": operation,
            "computed_at": datetime.now(timezone.utc).isoformat(),
            **details,
        }
        write_node(self.path(operation), result=computed.drop_encoding(), metadata=metadata)
        return computed
