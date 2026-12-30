"""数据集 HTTP 接口与存储异常映射。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse

from app.api.dependencies import Conversations
from app.core.config import OUTPUT_DIR, UPDATE_DIR
from app.core.errors import ApiError, ErrorResponse, api_error_handler
from app.schemas.datasets import (
    ClimatologyResponse,
    DatasetItem,
    DatasetMetadata,
    RegionalMeanResponse,
    SavedDimensionMapping,
    SaveDimensionMapping,
    Selection,
    SpatialFieldRequest,
    SpatialFieldResponse,
    VariableDataRequest,
    VariableDataResponse,
    VariablePreviewResponse,
)
from app.schemas.preprocess import PreprocessRequest, PreprocessResponse
from app.services import preprocess_service, spatial_analysis
from app.services.dataset_store import (
    DatasetNotFoundError,
    DatasetStore,
    UnsupportedDatasetFileError,
)
from app.services.files import NetCDFReadError
from app.services.nodes import DatasetNodeReadError, DatasetNodeWriteError
from core.log import logger

router = APIRouter(prefix="/api/v1/datasets", tags=["datasets"])
dataset_store = DatasetStore(UPDATE_DIR, OUTPUT_DIR)


def get_dataset_store() -> DatasetStore:
    return dataset_store


Store = Annotated[DatasetStore, Depends(get_dataset_store)]
NOT_FOUND = {404: {"model": ErrorResponse, "description": "数据集不存在"}}
INVALID_INPUT = {422: {"model": ErrorResponse, "description": "参数或文件无效"}}
DATA_ERRORS = {
    **NOT_FOUND,
    **INVALID_INPUT,
    500: {"model": ErrorResponse, "description": "DataNode 缓存读写失败"},
}
STORAGE_ERRORS = {
    DatasetNotFoundError: (404, "DATASET_NOT_FOUND", "数据集不存在。"),
    NetCDFReadError: (422, "INVALID_NETCDF_FILE", "上传文件不是可读取的 NetCDF 文件。"),
    DatasetNodeReadError: (500, "DATANODE_READ_ERROR", "DataNode 缓存无法读取。"),
    DatasetNodeWriteError: (500, "DATANODE_WRITE_ERROR", "DataNode 缓存无法写入。"),
}


async def storage_error_handler(request: Request, exc: Exception) -> JSONResponse:
    status_code, code, message = STORAGE_ERRORS[type(exc)]
    dataset_id = request.path_params["dataset_id"]
    if status_code >= 500:
        logger.opt(exception=exc).error("{} dataset_id={}", code, dataset_id)
    error = ApiError(
        status_code=status_code, code=code, message=message, details={"dataset_id": dataset_id}
    )
    return await api_error_handler(request, error)


@router.post(
    "/upload",
    status_code=status.HTTP_201_CREATED,
    summary="上传并保存 NetCDF 文件",
    responses=INVALID_INPUT,
)
def upload_dataset(file: UploadFile, store: Store) -> DatasetItem:
    try:
        return store.save_upload(file.file, file.filename)
    except UnsupportedDatasetFileError as exc:
        raise ApiError(
            status_code=422,
            code="UNSUPPORTED_FILE_TYPE",
            message="仅支持 .nc、.nc4 或 .cdf 格式的 NetCDF 文件。",
            details={"filename": str(exc)},
        ) from exc


@router.get("/datalist", summary="列出已上传的 NetCDF 文件")
def list_datasets(store: Store) -> list[DatasetItem]:
    return store.list_update_files()


@router.get(
    "/download/{dataset_id}",
    summary="下载原始 NetCDF 文件",
    response_class=FileResponse,
    responses={
        **NOT_FOUND,
        200: {
            "content": {
                "application/x-netcdf": {"schema": {"type": "string", "format": "binary"}}
            }
        },
    },
)
def download_dataset(dataset_id: str, store: Store) -> FileResponse:
    path = store.get_download_file(dataset_id)
    return FileResponse(path, filename=path.name, media_type="application/x-netcdf")


@router.delete(
    "/delete/{dataset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除已上传的数据集",
    responses=NOT_FOUND,
)
def delete_dataset(dataset_id: str, store: Store) -> Response:
    store.delete_dataset(dataset_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{dataset_id}/variable-preview", summary="读取单个数据变量的边缘样本", responses=DATA_ERRORS
)
def variable_preview(
    dataset_id: str, variable: Annotated[str, Query(min_length=1)], store: Store
) -> VariablePreviewResponse:
    return spatial_analysis.get_variable_preview(store, dataset_id, variable)


@router.get(
    "/{dataset_id}/dimension-mapping", summary="读取变量的共享维度映射", responses=DATA_ERRORS
)
def get_dimension_mapping(
    dataset_id: str, variable: Annotated[str, Query(min_length=1)], store: Store, conversations: Conversations,
) -> SavedDimensionMapping:
    store.get_filename(dataset_id)
    return SavedDimensionMapping(dimensions=conversations.variable_mapping(dataset_id, variable))


@router.put(
    "/{dataset_id}/dimension-mapping", summary="保存变量的共享维度映射", responses=DATA_ERRORS
)
def save_dimension_mapping(
    dataset_id: str, variable: Annotated[str, Query(min_length=1)], request: SaveDimensionMapping,
    store: Store, conversations: Conversations,
) -> SavedDimensionMapping:
    spatial_analysis.save_dimension_mapping(store, conversations, dataset_id, variable, request.dimensions)
    return SavedDimensionMapping(dimensions=request.dimensions)


@router.post(
    "/{dataset_id}/variable-data", summary="按选择切片单个数据变量", responses=DATA_ERRORS
)
def variable_data(
    dataset_id: str, request: VariableDataRequest, store: Store, include_aliases: bool = True
) -> VariableDataResponse:
    """v1 默认保留顶层坐标。新客户端可只读取 dims 与 coordinates。"""
    result = spatial_analysis.get_variable_data(store, dataset_id, request)
    if not include_aliases:
        return result

    aliases = dict(result.coordinates)
    for role, dim in result.dimensions.items():
        if dim in result.coordinates:
            aliases.setdefault(role, result.coordinates[dim])
    for key in VariableDataResponse.model_fields:
        aliases.pop(key, None)
    return result.model_copy(update=aliases)


@router.post(
    "/{dataset_id}/climatology", summary="计算单个变量的气候态空间场", responses=DATA_ERRORS
)
def climatology(dataset_id: str, selection: Selection, store: Store) -> ClimatologyResponse:
    return spatial_analysis.get_climatology(store, dataset_id, selection)


@router.post(
    "/{dataset_id}/spatial-field", summary="计算气候态、标准差场或基准时段差值场", responses=DATA_ERRORS,
)
def spatial_field(dataset_id: str, request: SpatialFieldRequest, store: Store) -> SpatialFieldResponse:
    return spatial_analysis.get_spatial_field(store, dataset_id, request)


@router.post(
    "/{dataset_id}/regional-mean",
    summary="计算空间平均序列与全时段区域平均",
    responses=DATA_ERRORS,
)
def regional_mean(dataset_id: str, selection: Selection, store: Store) -> RegionalMeanResponse:
    return spatial_analysis.get_regional_mean(store, dataset_id, selection)


@router.post(
    "/{dataset_id}/preprocess", summary="按管线预处理单个数据变量", responses=DATA_ERRORS
)
def preprocess(dataset_id: str, request: PreprocessRequest, store: Store) -> PreprocessResponse:
    return preprocess_service.get_preprocess(store, dataset_id, request)


@router.post(
    "/{dataset_id}/preprocess/save",
    summary="预处理并另存为新数据集",
    status_code=status.HTTP_201_CREATED,
    responses=DATA_ERRORS,
)
def save_preprocess_dataset(
    dataset_id: str, request: PreprocessRequest, store: Store
) -> DatasetItem:
    return preprocess_service.save_preprocess(store, dataset_id, request)


@router.get("/{dataset_id}", summary="读取 NetCDF 元数据并缓存 DataNode", responses=DATA_ERRORS)
def get_dataset(dataset_id: str, store: Store) -> DatasetMetadata:
    return store.get_metadata(dataset_id)
