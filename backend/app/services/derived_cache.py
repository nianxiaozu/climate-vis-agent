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
        return self.directory / f"{operation}_{self.key}"

    def exists(self, operation: str) -> bool:
        directory = self.path(operation)
        return (directory / "metadata.json").is_file() and (directory / "result.zarr").is_dir()

    def _read[T: (xr.DataArray, xr.Dataset)](
        self,
        operation: str,
        select: Callable[[xr.Dataset], T],
        validate: Callable[[T], None] | None,
    ) -> tuple[T, dict[str, Any]] | None:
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
        def select(dataset: xr.Dataset) -> xr.DataArray:
            if self.variable not in dataset.data_vars:
                raise KeyError(self.variable)
            return dataset[self.variable]

        return self._read(operation, select, validate)

    def read_dataset(
        self, operation: str, *, validate: Callable[[xr.Dataset], None] | None = None
    ) -> tuple[xr.Dataset, dict[str, Any]] | None:
        return self._read(operation, lambda dataset: dataset, validate)

    def write[T: (xr.DataArray, xr.Dataset)](
        self, operation: str, result: T, **details: Any
    ) -> T:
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
