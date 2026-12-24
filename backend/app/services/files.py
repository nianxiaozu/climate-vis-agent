"""NetCDF 文件打开和变量元数据提取。"""

from pathlib import Path

import xarray as xr

from app.processing.serialization import to_json_safe
from app.schemas.datasets import DatasetMetadata, VariableMetadata


class NetCDFReadError(Exception):
    """无法打开原始 NetCDF 文件。"""


def open_netcdf_dataset(path: Path) -> xr.Dataset:
    try:
        return xr.open_dataset(path, engine="netcdf4")
    except (OSError, ValueError) as exc:
        raise NetCDFReadError(path) from exc


def _variable_metadata(name: str, array: xr.DataArray) -> VariableMetadata:
    return VariableMetadata(
        name=name,
        dimensions=list(array.dims),
        shape=list(array.shape),
        dtype=str(array.dtype),
        attributes=to_json_safe(array.attrs),
    )


def extract_dataset_metadata(dataset: xr.Dataset, *, filename: str) -> DatasetMetadata:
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
