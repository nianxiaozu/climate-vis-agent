from fastapi import APIRouter, Depends, File, Response, UploadFile, status
from fastapi.responses import FileResponse

from app.core.config import OUTPUT_DIR, UPDATE_DIR
from app.core.errors import ApiError, ErrorResponse
from app.schemas.datasets import (
    ClimatologyResponse,
    DatasetItem,
    DatasetMetadata,
    RegionalMeanResponse,
    Selection,
    VariableDataRequest,
    VariableDataResponse,
)
from app.services import spatial_analysis
from app.services.dataset_store import (
    DatasetNodeReadError,
    DatasetNotFoundError,
    DatasetStore,
    UnsupportedDatasetFileError,
)
from app.services.files import NetCDFReadError

router = APIRouter(prefix="/api/v1/datasets", tags=["datasets"])

dataset_store = DatasetStore(UPDATE_DIR, OUTPUT_DIR)


def get_dataset_store() -> DatasetStore:
    """提供进程级存储的 DatasetStore 实例。"""
    return dataset_store


def _convert_analysis_error(exc: Exception, dataset_id: str) -> ApiError:
    """把分析服务的数据集/缓存异常转换为统一 ApiError。"""
    if isinstance(exc, DatasetNotFoundError):
        return ApiError(
            status_code=404,
            code="DATASET_NOT_FOUND",
            message="数据集不存在。",
            details={"dataset_id": dataset_id},
        )
    if isinstance(exc, NetCDFReadError):
        return ApiError(
            status_code=422,
            code="INVALID_NETCDF_FILE",
            message="上传文件不是可读取的 NetCDF 文件。",
            details={"dataset_id": dataset_id},
        )
    if isinstance(exc, DatasetNodeReadError):
        return ApiError(
            status_code=500,
            code="DATANODE_READ_ERROR",
            message="DataNode 缓存无法读取或写入。",
            details={"dataset_id": dataset_id},
        )
    raise exc


@router.post(
    "/upload",
    response_model=DatasetItem,
    status_code=status.HTTP_201_CREATED,
    summary="上传并保存 NetCDF 文件",
    responses={
        422: {
            "model": ErrorResponse,
            "description": "请求校验失败或文件后缀不受支持",
        }
    },
)
def upload_dataset(
    file: UploadFile = File(...),
    store: DatasetStore = Depends(get_dataset_store),
) -> DatasetItem:
    """Save an uploaded file in data/update and return its dataset ID."""
    try:
        return store.save_upload(file.file, file.filename)
    except UnsupportedDatasetFileError as exc:
        raise ApiError(
            status_code=422,
            code="UNSUPPORTED_FILE_TYPE",
            message="仅支持 .nc、.nc4 或 .cdf 格式的 NetCDF 文件。",
            details={"filename": exc.filename},
        ) from exc
    finally:
        file.file.close()


@router.get(
    "/datalist",
    response_model=list[DatasetItem],
    summary="列出已上传的 NetCDF 文件",
)
def list_datasets(
    store: DatasetStore = Depends(get_dataset_store),
) -> list[DatasetItem]:
    """列出 data/update 中所有已上传的 NetCDF 文件。"""
    return store.list_update_files()


@router.get(
    "/download/{dataset_id}",
    summary="下载原始 NetCDF 文件",
    responses={
        200: {
            "description": "data/update 中保存的原始 NetCDF 文件",
            "content": {
                "application/x-netcdf": {
                    "schema": {"type": "string", "format": "binary"}
                }
            },
        },
        404: {"model": ErrorResponse, "description": "数据集不存在"},
    },
)
def download_dataset(
    dataset_id: str,
    store: DatasetStore = Depends(get_dataset_store),
) -> FileResponse:
    """从 data/update 中下载原始 NetCDF 文件."""
    try:
        file_path = store.get_download_file(dataset_id)
    except DatasetNotFoundError as exc:
        raise ApiError(
            status_code=404,
            code="DATASET_NOT_FOUND",
            message="数据集不存在。",
            details={"dataset_id": dataset_id},
        ) from exc

    return FileResponse(
        path=file_path,
        filename=file_path.name,
        media_type="application/x-netcdf",
    )


@router.delete(
    "/delete/{dataset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除已上传的数据集",
    responses={
        404: {"model": ErrorResponse, "description": "数据集不存在"},
    },
)
def delete_dataset(
    dataset_id: str,
    store: DatasetStore = Depends(get_dataset_store),
) -> Response:
    """从 data/update 中删除指定的数据集."""
    try:
        store.delete_dataset(dataset_id)
    except DatasetNotFoundError as exc:
        raise ApiError(
            status_code=404,
            code="DATASET_NOT_FOUND",
            message="数据集不存在。",
            details={"dataset_id": dataset_id},
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{dataset_id}/variable-data",
    response_model=VariableDataResponse,
    summary="按选择切片单个数据变量",
    responses={
        404: {"model": ErrorResponse, "description": "数据集不存在"},
        422: {"model": ErrorResponse, "description": "选择参数校验失败"},
        500: {"model": ErrorResponse, "description": "DataNode/派生缓存无法读取"},
    },
)
def variable_data(
    dataset_id: str,
    request: VariableDataRequest,
    store: DatasetStore = Depends(get_dataset_store),
) -> VariableDataResponse:
    """按维度角色映射、时间/空间范围切片单个变量，可选 reduce_dims 求平均。"""
    try:
        return spatial_analysis.get_variable_data(store, dataset_id, request)
    except (
        DatasetNotFoundError,
        NetCDFReadError,
        DatasetNodeReadError,
    ) as exc:
        raise _convert_analysis_error(exc, dataset_id) from exc


@router.post(
    "/{dataset_id}/climatology",
    response_model=ClimatologyResponse,
    summary="计算单个变量的气候态空间场",
    responses={
        404: {"model": ErrorResponse, "description": "数据集不存在"},
        422: {"model": ErrorResponse, "description": "选择参数校验失败"},
        500: {"model": ErrorResponse, "description": "DataNode/派生缓存无法读取"},
    },
)
def climatology(
    dataset_id: str,
    selection: Selection,
    store: DatasetStore = Depends(get_dataset_store),
) -> ClimatologyResponse:
    """按时间/空间范围切片后对真实时间维度求平均，返回 [lat][lon] 空间场。"""
    try:
        return spatial_analysis.get_climatology(store, dataset_id, selection)
    except (
        DatasetNotFoundError,
        NetCDFReadError,
        DatasetNodeReadError,
    ) as exc:
        raise _convert_analysis_error(exc, dataset_id) from exc


@router.post(
    "/{dataset_id}/regional-mean",
    response_model=RegionalMeanResponse,
    summary="计算空间平均时间序列与全时段区域平均",
    responses={
        404: {"model": ErrorResponse, "description": "数据集不存在"},
        422: {"model": ErrorResponse, "description": "选择参数校验失败"},
        500: {"model": ErrorResponse, "description": "DataNode/派生缓存无法读取"},
    },
)
def regional_mean(
    dataset_id: str,
    selection: Selection,
    store: DatasetStore = Depends(get_dataset_store),
) -> RegionalMeanResponse:
    """返回逐时间步的 lat/lon 无权重平均序列及全时段区域平均标量。"""
    try:
        return spatial_analysis.get_regional_mean(store, dataset_id, selection)
    except (
        DatasetNotFoundError,
        NetCDFReadError,
        DatasetNodeReadError,
    ) as exc:
        raise _convert_analysis_error(exc, dataset_id) from exc


@router.get(
    "/{dataset_id}",
    response_model=DatasetMetadata,
    summary="读取 NetCDF 元数据并缓存 DataNode",
    responses={
        404: {"model": ErrorResponse, "description": "数据集不存在"},
        422: {"model": ErrorResponse, "description": "文件不是可读取的 NetCDF"},
        500: {"model": ErrorResponse, "description": "DataNode 缓存无法读取"},
    },
)
def get_dataset(
    dataset_id: str,
    store: DatasetStore = Depends(get_dataset_store),
) -> DatasetMetadata:
    """从 data/update 中读取指定的数据集的元数据并缓存 DataNode."""
    try:
        return store.get_metadata(dataset_id)
    except DatasetNotFoundError as exc:
        raise ApiError(
            status_code=404,
            code="DATASET_NOT_FOUND",
            message="数据集不存在。",
            details={"dataset_id": dataset_id},
        ) from exc
    except NetCDFReadError as exc:
        raise ApiError(
            status_code=422,
            code="INVALID_NETCDF_FILE",
            message="上传文件不是可读取的 NetCDF 文件。",
            details={"dataset_id": dataset_id},
        ) from exc
    except DatasetNodeReadError as exc:
        raise ApiError(
            status_code=500,
            code="DATANODE_READ_ERROR",
            message="DataNode 缓存无法读取。",
            details={"dataset_id": dataset_id},
        ) from exc
