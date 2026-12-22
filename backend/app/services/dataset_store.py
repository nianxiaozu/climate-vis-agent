"""
负责上传保存、下载定位、DataNode 构建、缓存命中和安全 ID 校验。
"""

from pathlib import Path
from shutil import copyfileobj, rmtree
from threading import Lock
from typing import BinaryIO
from uuid import uuid4

import xarray as xr

from app.schemas.datasets import (
    DatasetItem,
    DatasetMetadata,
)
from app.services.files import (
    NetCDFReadError,
    extract_dataset_metadata,
    open_netcdf_dataset,
)
from core.log import logger

ALLOWED_SUFFIXES = frozenset({".nc", ".nc4", ".cdf"})
_HEX_DIGITS = frozenset("0123456789abcdef")


class DatasetNotFoundError(Exception):
    """请求的数据集在 data/update 中没有对应的源文件。"""


class UnsupportedDatasetFileError(Exception):
    """请求的数据集源文件不是受支持的 NetCDF 文件格式。"""

    def __init__(self, filename: str) -> None:
        super().__init__("仅支持 .nc、.nc4 或 .cdf 格式的 NetCDF 文件。")
        self.filename = filename


class DatasetNodeReadError(Exception):
    """读取 DataNode 时发生错误，可能是由于损坏或不完整的缓存。"""


def _safe_filename(filename: str | None) -> str:
    """确保上传的文件名安全且具有受支持的后缀。"""
    safe_name = Path((filename or "").replace("\\", "/")).name
    if not safe_name or Path(safe_name).suffix.lower() not in ALLOWED_SUFFIXES:
        logger.warning(
            "上传文件名不受支持 filename={}",
            safe_name or filename,
        )
        raise UnsupportedDatasetFileError(safe_name)
    return safe_name


class DatasetStore:
    """
    数据集存储管理类。

    负责管理上传的 NetCDF 数据集，包括：
    1. 接收并保存用户上传的 NetCDF 文件。
    2. 根据 dataset_id 定位和下载源文件。
    3. 从 NetCDF 文件提取数据集元信息。
    4. 将数据集封装为 EasyClimate DataNode，并保存为 Zarr。
    5. 检查并复用已经构建的 DataNode 缓存。
    6. 校验 dataset_id，防止非法 ID 导致路径穿越。

    Attributes:
        update_dir: 上传的原始 NetCDF 文件存储目录。
        output_dir: DataNode 和 Zarr 缓存的存储目录。
        _build_lock: 用于控制 DataNode 缓存构建的线程锁。
    """

    def __init__(self, update_dir: Path, output_dir: Path) -> None:
        self.update_dir = Path(update_dir).resolve()
        self.output_dir = Path(output_dir).resolve()
        self._build_lock = Lock()

    def save_upload(
        self,
        source: BinaryIO,
        filename: str | None,
    ) -> DatasetItem:
        """保存上传的 NetCDF 文件，并返回分配的 dataset_id 和安全文件名。"""
        safe_name = _safe_filename(filename)
        dataset_id = uuid4().hex
        dataset_dir = self.update_dir / dataset_id
        logger.debug(
            "保存上传文件开始 dataset_id={} filename={}",
            dataset_id,
            safe_name,
        )
        dataset_dir.mkdir(parents=True, exist_ok=False)

        try:
            with (dataset_dir / safe_name).open("xb") as target:
                copyfileobj(source, target)
        except Exception:
            logger.exception(
                "保存上传文件失败，清理临时目录 dataset_id={} filename={}",
                dataset_id,
                safe_name,
            )
            rmtree(dataset_dir, ignore_errors=True)
            raise

        logger.info(
            "保存上传文件完成 dataset_id={} filename={}",
            dataset_id,
            safe_name,
        )
        return DatasetItem(
            dataset_id=dataset_id,
            filename=safe_name,
        )

    def get_download_file(self, dataset_id: str) -> Path:
        """根据 dataset_id 定位上传的源文件路径。"""
        try:
            file_path = self._find_update_file(dataset_id)
        except DatasetNotFoundError:
            logger.warning(
                "定位下载文件失败：数据集不存在 dataset_id={}",
                dataset_id,
            )
            raise
        logger.debug(
            "定位下载文件完成 dataset_id={} filename={}",
            dataset_id,
            file_path.name,
        )
        return file_path

    def list_update_files(self) -> list[DatasetItem]:
        """
        列出 data/update 中可用的源文件。

        只返回 dataset_id 合法且目录中恰好有一个文件的条目，
        并按 dataset_id 排序以便接口结果稳定。目录不存在时返回空列表；
        `.gitkeep`、无效目录名、空目录和多文件目录会被忽略。
        """
        if not self.update_dir.is_dir():
            logger.debug(
                "数据集目录不存在，返回空列表 path={}",
                self.update_dir,
            )
            return []

        items: list[DatasetItem] = []
        for dataset_dir in sorted(
            self.update_dir.iterdir(),
            key=lambda path: path.name,
        ):
            if not dataset_dir.is_dir():
                continue
            try:
                source_file = self._find_update_file(dataset_dir.name)
            except DatasetNotFoundError:
                continue
            items.append(
                DatasetItem(
                    dataset_id=dataset_dir.name,
                    filename=source_file.name,
                )
            )
        logger.info("列出数据集完成 count={}", len(items))
        return items

    def delete_dataset(self, dataset_id: str) -> None:
        """
        删除指定数据集。

        同时移除 data/update 中的原始文件和 data/output 中的 DataNode 缓存；
        任一部分存在即执行清理。两部分都不存在时抛出 DatasetNotFoundError。
        """
        safe_id = self._safe_dataset_id(dataset_id)
        source_dir = self.update_dir / safe_id
        node_dir = self.output_dir / safe_id
        source_exists = source_dir.exists() or source_dir.is_symlink()
        node_exists = node_dir.exists() or node_dir.is_symlink()
        if not source_exists and not node_exists:
            logger.warning(
                "删除数据集失败：数据集不存在 dataset_id={}",
                safe_id,
            )
            raise DatasetNotFoundError(safe_id)

        logger.debug(
            "开始删除数据集 dataset_id={} has_source={} has_cache={}",
            safe_id,
            source_exists,
            node_exists,
        )
        with self._build_lock:
            for path in (source_dir, node_dir):
                if not path.exists() and not path.is_symlink():
                    continue
                if path.is_symlink() or path.is_file():
                    path.unlink(missing_ok=True)
                elif path.is_dir():
                    rmtree(path)
        logger.info(
            "删除数据集完成 dataset_id={} removed_source={} removed_cache={}",
            safe_id,
            source_exists,
            node_exists,
        )

    def get_metadata(self, dataset_id: str) -> DatasetMetadata:
        """根据 dataset_id 获取数据集，优先使用缓存的 DataNode，不存在则构建。"""
        try:
            safe_id = self._safe_dataset_id(dataset_id)
        except DatasetNotFoundError:
            logger.warning(
                "读取数据集元数据失败：数据集 ID 无效 dataset_id={}",
                dataset_id,
            )
            raise
        node_dir = self.output_dir / safe_id
        # 第一次缓存检查，如果缓存已经存在，直接读取。
        if self._node_is_available(node_dir):
            logger.debug("命中 DataNode 缓存 dataset_id={}", safe_id)
            metadata = self._read_metadata_from_node(node_dir)
            logger.info(
                "读取数据集元数据完成 dataset_id={} source=cache",
                safe_id,
            )
            return metadata
        logger.debug("DataNode 缓存不存在 dataset_id={}", safe_id)
        # 缓存不存在时，获取线程锁，避免多个线程同时构建缓存。
        with self._build_lock:
            # 第二次缓存检查，等待锁期间，其他线程可能已经完成了缓存构建。
            if self._node_is_available(node_dir):
                logger.debug(
                    "等待构建锁期间缓存已就绪 dataset_id={}",
                    safe_id,
                )
                metadata = self._read_metadata_from_node(node_dir)
                logger.info(
                    "读取数据集元数据完成 dataset_id={} source=cache",
                    safe_id,
                )
                return metadata
            # 缓存仍不存在，从原始 NetCDF 文件构建 DataNode。
            try:
                metadata = self._build_node_and_metadata(safe_id, node_dir)
            except DatasetNotFoundError:
                logger.warning(
                    "读取数据集元数据失败：数据集源文件不存在 dataset_id={}",
                    safe_id,
                )
                raise
            logger.info(
                "读取数据集元数据完成 dataset_id={} source=built "
                "dimensions={} variables={}",
                safe_id,
                len(metadata.dimensions),
                len(metadata.variables),
            )
            return metadata

    @staticmethod
    def _safe_dataset_id(dataset_id: str) -> str:
        if len(dataset_id) != 32 or any(
            char not in _HEX_DIGITS for char in dataset_id
        ):
            raise DatasetNotFoundError(dataset_id)
        return dataset_id

    def _find_update_file(self, dataset_id: str) -> Path:
        safe_id = self._safe_dataset_id(dataset_id)
        dataset_dir = self.update_dir / safe_id
        if not dataset_dir.is_dir():
            raise DatasetNotFoundError(safe_id)

        files = [path for path in dataset_dir.iterdir() if path.is_file()]
        if len(files) != 1:
            raise DatasetNotFoundError(safe_id)
        return files[0]

    @staticmethod
    def _node_is_available(node_dir: Path) -> bool:
        """
        检查 DataNode 缓存是否可用。

        通过检查两个关键存储路径判断缓存是否存在：
        1. metadata.json：DataNode 的元数据文件。
        2. dataset.zarr：保存 Xarray Dataset 的 Zarr 目录。
        """
        return (node_dir / "metadata.json").is_file() and (
            node_dir / "dataset.zarr"
        ).is_dir()

    def _read_metadata_from_node(self, node_dir: Path) -> DatasetMetadata:
        """
        从已存在的 DataNode 缓存中读取数据集元信息。
        """
        import easyclimate as ecl

        dataset: xr.Dataset | None = None
        try:
            node = ecl.open_datanode(str(node_dir))
            dataset = node["dataset"]
            filename = node["filename"]
            if not isinstance(dataset, xr.Dataset) or not isinstance(
                filename, str
            ):
                logger.warning(
                    "DataNode 缓存内容无效 node_dir={}",
                    node_dir,
                )
                raise DatasetNodeReadError(str(node_dir))
            return extract_dataset_metadata(dataset, filename=filename)
        except DatasetNodeReadError:
            raise
        except (KeyError, OSError, TypeError, ValueError) as exc:
            logger.warning(
                "读取 DataNode 缓存失败 node_dir={} error={}",
                node_dir,
                exc,
            )
            raise DatasetNodeReadError(str(node_dir)) from exc
        finally:
            if dataset is not None:
                dataset.close()
                logger.debug("关闭 DataNode 缓存数据集 node_dir={}", node_dir)

    def _build_node_and_metadata(
        self,
        dataset_id: str,
        node_dir: Path,
    ) -> DatasetMetadata:
        """
        从原始 NetCDF 文件构建 EasyClimate DataNode，并提取数据集元信息。
        """
        try:
            source_file = self._find_update_file(dataset_id)
        except DatasetNotFoundError:
            logger.warning(
                "构建 DataNode 失败：数据集源文件不存在 dataset_id={}",
                dataset_id,
            )
            raise
        self.output_dir.mkdir(parents=True, exist_ok=True)
        if node_dir.exists():
            rmtree(node_dir)

        logger.debug(
            "开始构建 DataNode 缓存 dataset_id={} filename={}",
            dataset_id,
            source_file.name,
        )
        try:
            with open_netcdf_dataset(source_file) as dataset:
                metadata = extract_dataset_metadata(
                    dataset,
                    filename=source_file.name,
                )
                import easyclimate as ecl

                node = ecl.DataNode(name=dataset_id)
                node.dataset = dataset
                node.filename = source_file.name
                node.to_zarr(node_dir)
                return metadata
        except (OSError, ValueError) as exc:
            logger.warning(
                "构建 DataNode 缓存失败：文件无法读取 dataset_id={} "
                "filename={} error={}",
                dataset_id,
                source_file.name,
                exc,
            )
            rmtree(node_dir, ignore_errors=True)
            raise NetCDFReadError("文件不是可读取的 NetCDF 文件。") from exc
        except Exception:
            logger.exception(
                "构建 DataNode 缓存异常，清理缓存目录 dataset_id={}",
                dataset_id,
            )
            rmtree(node_dir, ignore_errors=True)
            raise
