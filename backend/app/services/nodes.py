"""原始数据和派生结果共用的 EasyClimate DataNode 读写边界。"""

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from shutil import rmtree
from typing import TYPE_CHECKING, Any

import xarray as xr

if TYPE_CHECKING:
    from easyclimate import DataNode


class DatasetNodeReadError(Exception):
    """DataNode 结构无效或内容无法读取。"""


class DatasetNodeWriteError(Exception):
    """DataNode 无法持久化。"""


@contextmanager
def open_node(path: Path, key: str) -> Generator[tuple[xr.Dataset, "DataNode"]]:
    """打开 DataNode，只转换打开阶段的错误，调用方的计算异常原样传播。"""
    import easyclimate as ecl

    try:
        node = ecl.open_datanode(str(path))
        dataset = node[key]
    except (KeyError, OSError, ValueError, TypeError, AttributeError) as exc:
        raise DatasetNodeReadError(path) from exc

    if not isinstance(dataset, xr.Dataset):
        raise DatasetNodeReadError(path)
    with dataset:
        yield dataset, node


def write_node(path: Path, **attributes: Any) -> None:
    """仅写入新节点。EasyClimate 在 metadata.json 中记录 Zarr 绝对路径。"""
    import easyclimate as ecl

    node = ecl.DataNode(name=path.name)
    for key, value in attributes.items():
        node[key] = value

    try:
        if path.exists():  # 上次中断后留下的不完整目录
            rmtree(path)
        path.mkdir(parents=True)
    except OSError as exc:
        raise DatasetNodeWriteError(path) from exc

    try:
        node.to_zarr(path)
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        rmtree(path, ignore_errors=True)
        raise DatasetNodeWriteError(path) from exc
