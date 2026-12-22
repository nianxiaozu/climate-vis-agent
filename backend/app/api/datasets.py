from fastapi import APIRouter, Depends, File, Response, UploadFile, status
from fastapi.responses import FileResponse

from app.core.config import OUTPUT_DIR, UPDATE_DIR
from app.core.errors import ApiError, ErrorResponse
from app.schemas.datasets import (
    DatasetItem,
    DatasetMetadata,
)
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
