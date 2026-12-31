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
    """
    提供全局数据集存储实例作为 FastAPI 依赖项。

    返回模块级创建的 dataset_store，该实例以 UPDATE_DIR 与 OUTPUT_DIR 初始化，
    经 Store 注解的 Depends 注入到数据集与分析端点，保证全进程共享同一份缓存与锁。

    Args:
        无。

    Returns:
        DatasetStore: 模块级共享的数据集存储实例。
    """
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
    """
    把数据集存储异常映射为统一 API 错误响应。

    按异常类型从 STORAGE_ERRORS 查出状态码、错误码与提示消息，并从路径参数取
    dataset_id 写入错误详情；5xx 错误额外记录带异常栈的日志，最后交给
    api_error_handler 生成响应。该处理器只适用于已在 STORAGE_ERRORS 注册的异常类型。

    Args:
        request (Request): 触发异常的请求，用于取得 dataset_id 并传递给统一处理器。
        exc (Exception): 已注册的存储异常实例，用于索引映射表和记录日志。

    Returns:
        JSONResponse: 含统一 ErrorResponse 结构及对应状态码的响应。
    """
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
    """
    上传并保存 NetCDF 文件为新数据集。

    把 UploadFile 的文件对象与原始文件名交给 store.save_upload 保存；若文件格式不受
    支持而抛出 UnsupportedDatasetFileError，则转换为 422 UNSUPPORTED_FILE_TYPE 的
    ApiError，并把异常文本放入 details.filename。

    Args:
        file (UploadFile): 上传的文件，提供文件对象与原始文件名。
        store (Store): 注入的数据集存储依赖。

    Returns:
        DatasetItem: 新保存数据集的标识与原始文件名。
    """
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
    """
    列出已上传的 NetCDF 文件。

    直接读取数据集存储中上传目录的文件清单，返回每个数据集的标识与文件名，
    不加载文件内容或元数据。

    Args:
        store (Store): 注入的数据集存储依赖。

    Returns:
        list[DatasetItem]: 已上传数据集的标识与文件名列表。
    """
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
    """
    下载数据集的原始 NetCDF 文件。

    由存储层解析数据集标识对应的文件路径，再以该文件名和 application/x-netcdf
    媒体类型构造文件响应；数据集不存在等存储异常交由统一异常处理器映射。

    Args:
        dataset_id (str): 待下载数据集的标识。
        store (Store): 注入的数据集存储依赖。

    Returns:
        FileResponse: 以原始文件名发送 NetCDF 内容的响应。
    """
    path = store.get_download_file(dataset_id)
    return FileResponse(path, filename=path.name, media_type="application/x-netcdf")


@router.delete(
    "/delete/{dataset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除已上传的数据集",
    responses=NOT_FOUND,
)
def delete_dataset(dataset_id: str, store: Store) -> Response:
    """
    删除已上传的数据集。

    调用存储层在数据集锁内同时清理上传目录中的源文件与输出目录中的派生缓存，
    成功后返回无正文的 204 响应；找不到对应文件、标识不合法等异常由已注册的
    统一异常处理器转换为错误响应。

    Args:
        dataset_id (str): 待删除数据集的标识。
        store (Store): 注入的数据集存储依赖。

    Returns:
        Response: 状态码 204、无正文的空响应。
    """
    store.delete_dataset(dataset_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{dataset_id}/variable-preview", summary="读取单个数据变量的边缘样本", responses=DATA_ERRORS
)
def variable_preview(
    dataset_id: str, variable: Annotated[str, Query(min_length=1)], store: Store
) -> VariablePreviewResponse:
    """
    读取单个数据变量的边缘样本。

    把数据集标识、变量名和存储依赖转交 spatial_analysis.get_variable_preview，
    由其返回变量的完整形状和有界的边缘样本，供前端在正式切片前预览数据。

    Args:
        dataset_id (str): 目标数据集标识。
        variable (str): 非空变量名，来自查询参数。
        store (Store): 注入的数据集存储依赖。

    Returns:
        VariablePreviewResponse: 变量形状与有界的边缘样本值。
    """
    return spatial_analysis.get_variable_preview(store, dataset_id, variable)


@router.get(
    "/{dataset_id}/dimension-mapping", summary="读取变量的共享维度映射", responses=DATA_ERRORS
)
def get_dimension_mapping(
    dataset_id: str, variable: Annotated[str, Query(min_length=1)], store: Store, conversations: Conversations,
) -> SavedDimensionMapping:
    """
    读取指定变量已保存的共享维度映射。

    先用 store.get_filename 校验数据集存在，再从会话存储读取该数据集与变量对应的
    维度角色映射；没有保存过映射时结果为 None，并统一包装进响应模型。

    Args:
        dataset_id (str): 目标数据集标识。
        variable (str): 非空变量名，来自查询参数。
        store (Store): 注入的数据集存储依赖，用于确认数据集存在。
        conversations (Conversations): 注入的会话存储依赖，保存共享维度映射。

    Returns:
        SavedDimensionMapping: 已保存的维度角色映射；未保存时为 None。
    """
    store.get_filename(dataset_id)
    return SavedDimensionMapping(dimensions=conversations.variable_mapping(dataset_id, variable))


@router.put(
    "/{dataset_id}/dimension-mapping", summary="保存变量的共享维度映射", responses=DATA_ERRORS
)
def save_dimension_mapping(
    dataset_id: str, variable: Annotated[str, Query(min_length=1)], request: SaveDimensionMapping,
    store: Store, conversations: Conversations,
) -> SavedDimensionMapping:
    """
    保存指定变量的共享维度映射。

    调用 spatial_analysis.save_dimension_mapping 先打开数据集并用 resolve_selection
    校验变量与维度映射的有效性，通过后才写入会话存储；最后把请求中的映射包装为
    响应模型返回，供工作台和 Agent 后续复用。

    Args:
        dataset_id (str): 目标数据集标识。
        variable (str): 非空变量名，来自查询参数。
        request (SaveDimensionMapping): 待保存的维度角色映射。
        store (Store): 注入的数据集存储依赖，用于校验映射。
        conversations (Conversations): 注入的会话存储依赖，用于持久化映射。

    Returns:
        SavedDimensionMapping: 本次保存的维度角色映射。
    """
    spatial_analysis.save_dimension_mapping(store, conversations, dataset_id, variable, request.dimensions)
    return SavedDimensionMapping(dimensions=request.dimensions)


@router.post(
    "/{dataset_id}/variable-data", summary="按选择切片单个数据变量", responses=DATA_ERRORS
)
def variable_data(
    dataset_id: str, request: VariableDataRequest, store: Store, include_aliases: bool = True
) -> VariableDataResponse:
    """
    按选择条件切片单个数据变量。

    委托 spatial_analysis.get_variable_data 完成切片与可选降维。为兼容 v1 客户端，
    include_aliases 为真时会把各角色对应的坐标数组以角色名写入顶层字段，并剔除与
    响应模型已有字段同名的键；新客户端可显式传 False，只读取 dims 与 coordinates。

    Args:
        dataset_id (str): 目标数据集标识。
        request (VariableDataRequest): 变量选择、范围与降维参数。
        store (Store): 注入的数据集存储依赖。
        include_aliases (bool): 是否附加顶层角色坐标别名，默认 True 以兼容 v1。

    Returns:
        VariableDataResponse: 切片后的变量数据、坐标及缓存命中信息。
    """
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
    """
    计算单个变量的气候态空间场。

    把数据集标识、变量选择条件和存储依赖转交 spatial_analysis.get_climatology，
    由服务层按选择条件解析并聚合出气候态结果；本端点不额外处理参数或缓存。

    Args:
        dataset_id (str): 目标数据集标识。
        selection (Selection): 变量、维度角色及时间/空间范围选择。
        store (Store): 注入的数据集存储依赖。

    Returns:
        ClimatologyResponse: 气候态空间场计算结果。
    """
    return spatial_analysis.get_climatology(store, dataset_id, selection)


@router.post(
    "/{dataset_id}/spatial-field", summary="计算气候态、标准差场或基准时段差值场", responses=DATA_ERRORS,
)
def spatial_field(dataset_id: str, request: SpatialFieldRequest, store: Store) -> SpatialFieldResponse:
    """
    计算气候态、标准差场或基准时段差值场。

    把请求原样转交 spatial_analysis.get_spatial_field，由服务层根据请求决定输出类型，
    并在需要时解析基准时段选择；数据集读取与派生缓存均由存储层负责。

    Args:
        dataset_id (str): 目标数据集标识。
        request (SpatialFieldRequest): 变量选择、场类型与基准时段配置。
        store (Store): 注入的数据集存储依赖。

    Returns:
        SpatialFieldResponse: 所请求类型的空间场结果。
    """
    return spatial_analysis.get_spatial_field(store, dataset_id, request)


@router.post(
    "/{dataset_id}/regional-mean",
    summary="计算空间平均序列与全时段区域平均",
    responses=DATA_ERRORS,
)
def regional_mean(dataset_id: str, selection: Selection, store: Store) -> RegionalMeanResponse:
    """
    计算空间平均序列与全时段区域平均。

    委托 spatial_analysis.get_regional_mean 按选择条件对空间维度求平均，返回随时间
    变化的平均序列以及整个时段的区域平均值；本端点仅负责参数与依赖转交。

    Args:
        dataset_id (str): 目标数据集标识。
        selection (Selection): 变量、维度角色及时间/空间范围选择。
        store (Store): 注入的数据集存储依赖。

    Returns:
        RegionalMeanResponse: 空间平均序列与全时段区域平均结果。
    """
    return spatial_analysis.get_regional_mean(store, dataset_id, selection)


@router.post(
    "/{dataset_id}/preprocess", summary="按管线预处理单个数据变量", responses=DATA_ERRORS
)
def preprocess(dataset_id: str, request: PreprocessRequest, store: Store) -> PreprocessResponse:
    """
    按管线预处理单个数据变量并返回预览结果。

    委托 preprocess_service.get_preprocess 执行请求中的操作序列，复用相同管线的派生
    缓存，返回处理后的数据、坐标、缓存键及命中标记；此端点不生成新数据集。

    Args:
        dataset_id (str): 目标数据集标识。
        request (PreprocessRequest): 变量选择与预处理操作管线。
        store (Store): 注入的数据集存储依赖。

    Returns:
        PreprocessResponse: 预处理结果预览及缓存信息。
    """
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
    """
    预处理指定变量并把结果另存为新数据集。

    委托 preprocess_service.save_preprocess 运行管线，记录预处理溯源信息后由存储层
    保存为派生的 NetCDF 数据集，使其可出现在列表、可下载并继续参与分析；
    端点以 201 状态码返回新数据集信息。

    Args:
        dataset_id (str): 源数据集标识。
        request (PreprocessRequest): 变量选择与预处理操作管线。
        store (Store): 注入的数据集存储依赖。

    Returns:
        DatasetItem: 新派生数据集的标识与文件名。
    """
    return preprocess_service.save_preprocess(store, dataset_id, request)


@router.get("/{dataset_id}", summary="读取 NetCDF 元数据并缓存 DataNode", responses=DATA_ERRORS)
def get_dataset(dataset_id: str, store: Store) -> DatasetMetadata:
    """
    读取 NetCDF 数据集的元数据。

    直接调用 store.get_metadata，返回文件名、维度、变量与坐标信息及全局属性；
    存储层在读取过程中会确保对应的 DataNode 缓存可用。

    Args:
        dataset_id (str): 目标数据集标识。
        store (Store): 注入的数据集存储依赖。

    Returns:
        DatasetMetadata: 数据集的元数据描述。
    """
    return store.get_metadata(dataset_id)
