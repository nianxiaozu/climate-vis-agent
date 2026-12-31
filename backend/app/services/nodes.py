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
    """
    以上下文管理器方式打开 DataNode 并取出指定键对应的数据集。

    在函数内部导入 easyclimate，用 open_datanode 打开目录并索引 key；仅把打开
    阶段的 KeyError、OSError、ValueError、TypeError、AttributeError 以及取出的
    对象不是 xr.Dataset 的情况转换为 DatasetNodeReadError，调用方在 with 块内的
    计算异常原样传播。数据集在退出上下文时关闭，DataNode 对象也一并提供给
    调用方，便于读取元数据等其他条目。

    Args:
        path (Path): DataNode 目录路径。
        key (str): 要取出的节点键名，如 "dataset" 或 "result"。

    Returns:
        Generator[tuple[xr.Dataset, DataNode]]: 产出数据集与 DataNode 对象的生成器。
    """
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
    """
    把若干对象写入一个新的 DataNode 目录。

    在函数内部导入 easyclimate，创建以目录名命名的 DataNode，并把每个关键字
    参数作为节点条目写入。仅用于新节点：若目录已存在（上次中断后留下的不完整
    目录）先整体删除再创建。EasyClimate 会在 metadata.json 中记录 Zarr 的
    绝对路径，因此目录不宜再移动。创建目录或 to_zarr 失败时抛出
    DatasetNodeWriteError；写 Zarr 失败时还会尽力清理已创建的目录。

    Args:
        path (Path): 新建 DataNode 的目标目录。
        attributes (Any): 以关键字名作为键写入节点的对象，如数据集、文件名或元数据。

    Returns:
        None: 无返回值。
    """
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
