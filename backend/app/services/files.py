"""NetCDF 文件打开和变量元数据提取。"""

from pathlib import Path

import xarray as xr

from app.processing.serialization import to_json_safe
from app.schemas.datasets import DatasetMetadata, VariableMetadata


class NetCDFReadError(Exception):
    """无法打开原始 NetCDF 文件。"""


def open_netcdf_dataset(path: Path) -> xr.Dataset:
    """
    以 netCDF4 引擎打开原始 NetCDF 文件并返回数据集。

    供上传数据集首次构建 DataNode 时读取源文件，返回的 Dataset 需由调用方
    用上下文管理器关闭。仅捕获打开阶段的 OSError 和 ValueError，统一转换为
    NetCDFReadError 并保留原异常链；文件可读取之后的错误不在本函数处理范围内。

    Args:
        path (Path): 原始 NetCDF 文件路径。

    Returns:
        xr.Dataset: 由 netCDF4 引擎打开的数据集。
    """
    try:
        return xr.open_dataset(path, engine="netcdf4")
    except (OSError, ValueError) as exc:
        raise NetCDFReadError(path) from exc


def _variable_metadata(name: str, array: xr.DataArray) -> VariableMetadata:
    """
    把单个 DataArray 的静态描述转换为可序列化的变量元数据。

    提取维度名、形状、dtype 和属性，属性经 to_json_safe 转换以适配 JSON 响应；
    数据变量与坐标变量共用此转换，只读取元数据而不加载数值，也不修改原数组。

    Args:
        name (str): 变量或坐标在数据集中的名称。
        array (xr.DataArray): 待描述的数据变量或坐标数组。

    Returns:
        VariableMetadata: 名称、维度、形状、dtype 与 JSON 安全的属性。
    """
    return VariableMetadata(
        name=name,
        dimensions=list(array.dims),
        shape=list(array.shape),
        dtype=str(array.dtype),
        attributes=to_json_safe(array.attrs),
    )


def extract_dataset_metadata(dataset: xr.Dataset, *, filename: str) -> DatasetMetadata:
    """
    从已打开的数据集汇总供 API 返回的元数据。

    按名称排序输出数据变量与坐标变量，各条目由 _variable_metadata 生成；维度
    尺寸按名称排序后转为普通字典，全局属性经 to_json_safe 转换。filename 需
    以关键字传入，仅用于标识数据集来源，函数不读取磁盘文件也不加载数据值。

    Args:
        dataset (xr.Dataset): 已打开的数据集。
        filename (str): 数据集展示用的原始文件名。

    Returns:
        DatasetMetadata: 文件名、维度尺寸、变量与坐标元数据及全局属性。
    """
    return DatasetMetadata(
        filename=filename,
        dimensions=dict(sorted(dataset.sizes.items())),
        variables=[
            _variable_metadata(name, dataset[name]) for name in sorted(dataset.data_vars)
        ],
        coordinates=[
            _variable_metadata(name, dataset[name]) for name in sorted(dataset.coords)
        ],
        attributes=to_json_safe(dataset.attrs),
    )
