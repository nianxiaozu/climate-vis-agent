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
    """
    校验数据集 ID 是否为 32 位十六进制字符串。

    与 uuid4().hex 生成的 ID 格式一致，也用于阻止把路径片段注入文件系统路径；
    不匹配时抛出 DatasetNotFoundError，使调用方无需区分格式错误与数据不存在。

    Args:
        dataset_id (str): 待校验的数据集 ID。

    Returns:
        None: 无返回值。
    """
    if not re.fullmatch(r"[0-9a-f]{32}", dataset_id):
        raise DatasetNotFoundError(dataset_id)


class DatasetStore:
    def __init__(self, update_dir: Path, output_dir: Path) -> None:
        """
        用上传目录与节点输出目录初始化数据集存储。

        两个目录都转为绝对路径保存；_locks 是以数据集 ID 为键的弱引用字典，
        在锁不再被持有时可自动回收，_registry_lock 保护该字典的并发访问。

        Args:
            update_dir (Path): 存放上传文件与派生 NetCDF 文件的目录。
            output_dir (Path): 存放数据集 DataNode 与派生结果的目录。

        Returns:
            None: 无返回值。
        """
        self.update_dir = Path(update_dir).resolve()
        self.output_dir = Path(output_dir).resolve()
        self._locks: WeakValueDictionary[str, LockType] = WeakValueDictionary()
        self._registry_lock = Lock()

    def _dataset_lock(self, dataset_id: str) -> LockType:
        """
        按数据集 ID 取回共享的进程内锁。

        仅在 _registry_lock 保护下做 get-or-create，查找本身互斥而锁的持有期不
        互斥；弱引用字典使持有者和等待者都离开后锁可回收，供 open_dataset 与
        delete_dataset 共用同一把锁。

        Args:
            dataset_id (str): 需要加锁的数据集 ID。

        Returns:
            LockType: 该数据集对应的线程锁对象。
        """
        # 仅在查找锁时互斥。持有者和等待者都离开后，弱引用允许回收锁。
        with self._registry_lock:
            return self._locks.setdefault(dataset_id, Lock())

    def save_upload(self, source: BinaryIO, filename: str | None) -> DatasetItem:
        """
        校验并保存上传的 NetCDF 文件，注册为一个新数据集。

        先取文件名的基本名并统一反斜杠为斜杠，后缀不在 ALLOWED_SUFFIXES 中时
        抛出 UnsupportedDatasetFileError；生成 uuid4().hex 作为 ID，在 update_dir
        的临时子目录中以独占方式复制流，复制完成后把整个暂存目录重命名为该 ID
        目录，使列表与下载接口只看到完整文件。

        Args:
            source (BinaryIO): 待复制的二进制文件流。
            filename (str | None): 客户端提供的原始文件名，可为空。

        Returns:
            DatasetItem: 新数据集的 ID 与规范化后的文件名。
        """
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
        """
        把派生结果序列化为 NetCDF 并注册为新数据集。

        取 filename 的基本名、生成新的 uuid4().hex 作为 ID，并在 update_dir 内用
        临时目录以 netcdf4 引擎写出 dataset，写完后整体重命名为该 ID 目录，避免
        列表和下载接口读到写入一半的文件；返回后可像上传数据集一样被列表、下载
        和继续处理。

        Args:
            dataset (xr.Dataset): 待持久化的派生数据集。
            filename (str): 派生文件的目标文件名。

        Returns:
            DatasetItem: 新派生数据集的 ID 与实际文件名。
        """
        name = Path(filename).name
        dataset_id = uuid4().hex
        self.update_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.update_dir) as staging:
            dataset.to_netcdf(Path(staging) / name, engine="netcdf4")
            Path(staging).rename(self.update_dir / dataset_id)
        return DatasetItem(dataset_id=dataset_id, filename=name)

    def _source_file(self, dataset_id: str) -> Path:
        """
        定位数据集 ID 目录下唯一的源文件。

        列出 update_dir/dataset_id 中的普通文件；目录不存在或不是目录、以及文件数
        不等于 1 时都抛出 DatasetNotFoundError，从而把存储结构异常统一表现为
        数据集不存在。

        Args:
            dataset_id (str): 数据集 ID。

        Returns:
            Path: 该数据集的唯一源文件路径。
        """
        directory = self.update_dir / dataset_id
        try:
            files = [path for path in directory.iterdir() if path.is_file()]
        except (FileNotFoundError, NotADirectoryError) as exc:
            raise DatasetNotFoundError(dataset_id) from exc
        if len(files) != 1:
            raise DatasetNotFoundError(dataset_id)
        return files[0]

    def get_filename(self, dataset_id: str) -> str:
        """
        获取指定数据集的源文件名。

        先校验 ID 格式，再借助 _source_file 找到唯一源文件并返回其文件名；ID 或
        存储内容不合法时由上述调用抛出 DatasetNotFoundError。

        Args:
            dataset_id (str): 数据集 ID。

        Returns:
            str: 源文件名（不含目录部分）。
        """
        _validate_id(dataset_id)
        return self._source_file(dataset_id).name

    def get_download_file(self, dataset_id: str) -> Path:
        """
        返回可供下载的数据集源文件路径。

        先校验 ID 格式，再解析该 ID 目录下唯一的实际文件，供下载接口和列表接口
        复用；无法定位时抛出 DatasetNotFoundError。

        Args:
            dataset_id (str): 数据集 ID。

        Returns:
            Path: 供下载的源文件路径。
        """
        _validate_id(dataset_id)
        return self._source_file(dataset_id)

    def list_update_files(self) -> list[DatasetItem]:
        """
        列出可下载的已上传与已派生数据集。

        按目录名排序遍历 update_dir 下的条目，对每个条目用 get_download_file 校验
        ID 与源文件并取出文件名；不符合条件（如暂存目录、异常目录）的条目会被
        DatasetNotFoundError 跳过，不出现在结果中。

        Args:
            无。

        Returns:
            list[DatasetItem]: 按数据集 ID 排序的可用数据集标识与文件名列表。
        """
        items = []
        for directory in sorted(self.update_dir.glob("*")):
            try:
                source = self.get_download_file(directory.name)
            except DatasetNotFoundError:
                continue
            items.append(DatasetItem(dataset_id=directory.name, filename=source.name))
        return items

    def delete_dataset(self, dataset_id: str) -> None:
        """
        在数据集锁保护下删除其源文件与派生节点目录。

        校验 ID 后获取数据集锁，与打开、构建共用互斥；分别处理 update_dir 和
        output_dir 下同名路径：符号链接或普通文件用 unlink，目录用 rmtree，不存在
        则跳过。若两处都没有实际删除的内容，抛出 DatasetNotFoundError。

        Args:
            dataset_id (str): 待删除的数据集 ID。

        Returns:
            None: 无返回值。
        """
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
        """
        打开数据集的 DataNode 上下文，必要时先构建它。

        校验 ID 并在数据集锁内操作：若 output_dir 下缺少 metadata.json，则从源文件
        打开 NetCDF 并写出节点；随后以 open_node 打开 dataset 键，检查节点中的
        filename 字段是否为字符串，不符合时抛出 DatasetNodeReadError。上下文内产出
        OpenDataset（数据集、文件名、节点目录），退出时由 open_node 关闭数据集，
        由锁保证与删除、构建不交错。

        Args:
            dataset_id (str): 待打开的数据集 ID。

        Returns:
            Generator[OpenDataset]: 产出含数据集、文件名与节点目录的 OpenDataset，供 with 语句使用。
        """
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
        """
        提取已打开数据集的维度、变量与坐标元数据。

        借助 open_dataset 在节点上下文内取得数据集和文件名，再委托
        extract_dataset_metadata 汇总维度尺寸、变量与坐标的形状/类型/属性以及
        全局属性，保证读取期间数据集不会被并发删除。

        Args:
            dataset_id (str): 数据集 ID。

        Returns:
            DatasetMetadata: 文件名、维度尺寸、变量与坐标信息及全局属性。
        """
        with self.open_dataset(dataset_id) as opened:
            return extract_dataset_metadata(opened.dataset, filename=opened.filename)
