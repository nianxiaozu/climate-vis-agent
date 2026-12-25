"""上传文件与原始 DataNode 的生命周期。"""

import re
from _thread import LockType
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from shutil import copyfileobj, rmtree
from tempfile import TemporaryDirectory
from threading import Lock
from typing import BinaryIO
from uuid import uuid4
from weakref import WeakValueDictionary

import xarray as xr

from app.schemas.datasets import DatasetItem, DatasetMetadata
from app.services.files import extract_dataset_metadata, open_netcdf_dataset
from app.services.nodes import DatasetNodeReadError, open_node, write_node

ALLOWED_SUFFIXES = {".nc", ".nc4", ".cdf"}


class DatasetNotFoundError(Exception):
    """数据集 ID 无效或数据集不存在。"""


class UnsupportedDatasetFileError(Exception):
    """上传文件后缀不支持。"""


@dataclass(frozen=True)
class OpenDataset:
    dataset: xr.Dataset
    filename: str
    node_dir: Path


def _validate_id(dataset_id: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{32}", dataset_id):
        raise DatasetNotFoundError(dataset_id)


class DatasetStore:
    def __init__(self, update_dir: Path, output_dir: Path) -> None:
        self.update_dir = Path(update_dir).resolve()
        self.output_dir = Path(output_dir).resolve()
        self._locks: WeakValueDictionary[str, LockType] = WeakValueDictionary()
        self._registry_lock = Lock()

    def _dataset_lock(self, dataset_id: str) -> LockType:
        # 仅在查找锁时互斥。持有者和等待者都离开后，弱引用允许回收锁。
        with self._registry_lock:
            return self._locks.setdefault(dataset_id, Lock())

    def save_upload(self, source: BinaryIO, filename: str | None) -> DatasetItem:
        name = Path((filename or "").replace("\\", "/")).name
        if Path(name).suffix.lower() not in ALLOWED_SUFFIXES:
            raise UnsupportedDatasetFileError(name)

        dataset_id = uuid4().hex
        self.update_dir.mkdir(parents=True, exist_ok=True)
        # 复制完成后才让列表和下载接口看到文件。
        with TemporaryDirectory(dir=self.update_dir) as staging:
            with (Path(staging) / name).open("xb") as target:
                copyfileobj(source, target)
            Path(staging).rename(self.update_dir / dataset_id)
        return DatasetItem(dataset_id=dataset_id, filename=name)

    def save_derived_dataset(self, dataset: xr.Dataset, filename: str) -> DatasetItem:
        """把派生结果序列化为 NetCDF 并注册为新数据集（可列表、可下载、可继续处理）。"""
        name = Path(filename).name
        dataset_id = uuid4().hex
        self.update_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.update_dir) as staging:
            dataset.to_netcdf(Path(staging) / name, engine="netcdf4")
            Path(staging).rename(self.update_dir / dataset_id)
        return DatasetItem(dataset_id=dataset_id, filename=name)

    def _source_file(self, dataset_id: str) -> Path:
        directory = self.update_dir / dataset_id
        try:
            files = [path for path in directory.iterdir() if path.is_file()]
        except (FileNotFoundError, NotADirectoryError) as exc:
            raise DatasetNotFoundError(dataset_id) from exc
        if len(files) != 1:
            raise DatasetNotFoundError(dataset_id)
        return files[0]

    def get_filename(self, dataset_id: str) -> str:
        """获取指定数据集的源文件名。"""
        _validate_id(dataset_id)
        return self._source_file(dataset_id).name

    def get_download_file(self, dataset_id: str) -> Path:
        _validate_id(dataset_id)
        return self._source_file(dataset_id)

    def list_update_files(self) -> list[DatasetItem]:
        items = []
        for directory in sorted(self.update_dir.glob("*")):
            try:
                source = self.get_download_file(directory.name)
            except DatasetNotFoundError:
                continue
            items.append(DatasetItem(dataset_id=directory.name, filename=source.name))
        return items

    def delete_dataset(self, dataset_id: str) -> None:
        _validate_id(dataset_id)
        with self._dataset_lock(dataset_id):
            removed = False
            for path in (self.update_dir / dataset_id, self.output_dir / dataset_id):
                if path.is_symlink() or path.is_file():
                    path.unlink()
                elif path.is_dir():
                    rmtree(path)
                else:
                    continue
                removed = True
            if not removed:
                raise DatasetNotFoundError(dataset_id)

    @contextmanager
    def open_dataset(self, dataset_id: str) -> Generator[OpenDataset]:
        """同一数据集的构建、分析和删除共用一把进程内锁。"""
        _validate_id(dataset_id)
        with self._dataset_lock(dataset_id):
            directory = self.output_dir / dataset_id
            if not (directory / "metadata.json").is_file():
                source = self._source_file(dataset_id)
                with open_netcdf_dataset(source) as dataset:
                    write_node(directory, dataset=dataset, filename=source.name)

            with open_node(directory, "dataset") as (dataset, node):
                if "filename" not in node or not isinstance(node["filename"], str):
                    raise DatasetNodeReadError(directory)
                yield OpenDataset(dataset, node["filename"], directory)

    def get_metadata(self, dataset_id: str) -> DatasetMetadata:
        with self.open_dataset(dataset_id) as opened:
            return extract_dataset_metadata(opened.dataset, filename=opened.filename)
