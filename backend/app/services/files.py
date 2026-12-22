"""
读取 NetCDF 文件并转换为 DatasetMetadata 元数据类型。
"""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import date, datetime, time
from math import isfinite
from pathlib import Path
from typing import Any

import numpy as np
import xarray as xr
from pydantic import JsonValue

from app.schemas.datasets import DatasetMetadata, VariableMetadata
from core.log import logger


class NetCDFReadError(Exception):
    """文件无法作为 NetCDF 数据集读取时引发。"""


@contextmanager
def open_netcdf_dataset(file_path: str | Path) -> Generator[xr.Dataset, None, None]:
    """以只读方式打开 NetCDF 文件，并在上下文退出时关闭。"""
    logger.debug("打开 NetCDF 文件 path={}", file_path)
    opened = False
    try:
        with xr.open_dataset(file_path, engine="netcdf4") as dataset:
            opened = True
            yield dataset
    finally:
        if opened:
            logger.debug("关闭 NetCDF 文件 path={}", file_path)


def _to_json_value(value: Any) -> JsonValue:
    """将 xarray/NetCDF 属性值转换为严格的 JSON 值。"""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return float(value) if isfinite(value) else str(value)
    if isinstance(value, np.generic):
        return _to_json_value(value.item())
    if isinstance(value, np.ndarray):
        return [_to_json_value(item) for item in value.tolist()]
    if isinstance(value, dict):
        return {str(key): _to_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_json_value(item) for item in value]
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _variable_metadata(name: str, array: xr.DataArray) -> VariableMetadata:
    return VariableMetadata(
        name=name,
        dimensions=[str(dim) for dim in array.dims],
        shape=[int(size) for size in array.shape],
        dtype=str(array.dtype),
        attributes={
            str(key): _to_json_value(value) for key, value in array.attrs.items()
        },
    )


def extract_dataset_metadata(
    dataset: xr.Dataset,
    *,
    filename: str,
) -> DatasetMetadata:
    """从 xarray Dataset 构建可安全转换为 JSON 的元数据模型。"""
    metadata = DatasetMetadata(
        filename=filename,
        # 维度、变量、坐标按名称排序，确保首次读取和 DataNode 缓存读取返回一致顺序
        dimensions={
            str(name): int(size)
            for name, size in sorted(
                dataset.sizes.items(),
                key=lambda item: str(item[0]),
            )
        },
        variables=[
            _variable_metadata(str(name), array)
            for name, array in sorted(
                dataset.data_vars.items(),
                key=lambda item: str(item[0]),
            )
        ],
        coordinates=[
            _variable_metadata(str(name), array)
            for name, array in sorted(
                dataset.coords.items(),
                key=lambda item: str(item[0]),
            )
        ],
        attributes={
            str(key): _to_json_value(value)
            for key, value in dataset.attrs.items()
        },
    )
    logger.debug(
        "提取数据集元数据完成 filename={} dimensions={} variables={} coordinates={}",
        filename,
        len(metadata.dimensions),
        len(metadata.variables),
        len(metadata.coordinates),
    )
    return metadata


def read_netcdf_metadata(
    file_path: str | Path,
    *,
    filename: str | None = None,
) -> DatasetMetadata:
    """读取 NetCDF 文件，提取元数据，并关闭文件句柄。"""
    path = Path(file_path)
    display_name = filename or path.name
    logger.debug("开始读取 NetCDF 元数据 filename={}", display_name)
    try:
        with open_netcdf_dataset(path) as dataset:
            metadata = extract_dataset_metadata(
                dataset,
                filename=display_name,
            )
    except (OSError, ValueError) as exc:
        logger.warning(
            "读取 NetCDF 元数据失败 filename={} error={}",
            display_name,
            exc,
        )
        raise NetCDFReadError("文件不是可读取的 NetCDF 文件。") from exc
    logger.info(
        "读取 NetCDF 元数据完成 filename={} dimensions={} variables={}",
        display_name,
        len(metadata.dimensions),
        len(metadata.variables),
    )
    return metadata
