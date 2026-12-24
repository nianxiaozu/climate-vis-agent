"""每个选择、每种计算独立保存一个派生 DataNode。"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import xarray as xr

from app.processing.selection import ResolvedSelection
from app.services.nodes import DatasetNodeReadError, open_node, write_node

# v1 将 datetime64 截到微秒，不可复用。
CACHE_SCHEMA = 2


class DerivedCache:
    def __init__(self, node_dir: Path, selection: ResolvedSelection) -> None:
        self.directory = node_dir / "derived"
        self.variable = selection.variable
        self.parameters = {
            "schema_version": CACHE_SCHEMA,
            "variable": self.variable,
            "dimensions": selection.dimensions,
            "time_range": selection.ranges.get("time"),
            "spatial_range": {k: v for k, v in selection.ranges.items() if k != "time"} or None,
            "reduce_dims": sorted(selection.reduce_dims),
        }
        encoded = json.dumps(self.parameters, sort_keys=True, ensure_ascii=False)
        self.key = hashlib.sha256(encoded.encode()).hexdigest()[:32]

    def path(self, operation: str) -> Path:
        return self.directory / f"{operation}_{self.key}"

    def exists(self, operation: str) -> bool:
        directory = self.path(operation)
        return (directory / "metadata.json").is_file() and (directory / "result.zarr").is_dir()

    def read(self, operation: str) -> tuple[xr.DataArray, dict[str, Any]] | None:
        directory = self.path(operation)
        if not (directory / "metadata.json").is_file():
            return None

        with open_node(directory, "result") as (dataset, node):
            try:
                metadata = node["metadata"]
                if not isinstance(metadata, dict) or self.variable not in dataset.data_vars:
                    raise DatasetNodeReadError(directory)
                return dataset[self.variable].load(), metadata
            except (KeyError, OSError, ValueError) as exc:
                raise DatasetNodeReadError(directory) from exc

    def write(self, operation: str, result: xr.DataArray, **details: Any) -> xr.DataArray:
        """只求值一次。切片改变了分块，写入前去掉继承自原始 Zarr 的编码。"""
        computed = result.compute()
        metadata = {
            **self.parameters,
            "operation": operation,
            "computed_at": datetime.now(timezone.utc).isoformat(),
            **details,
        }
        write_node(self.path(operation), result=computed.drop_encoding(), metadata=metadata)
        return computed
