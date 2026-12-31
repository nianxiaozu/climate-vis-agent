"""时序分析端点，各自公开请求及响应模型。"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.datasets import DATA_ERRORS, Store
from app.core.errors import ApiError, ErrorResponse, api_error_handler
from app.schemas.analysis import (
    EmdRequest,
    EmdResponse,
    PeriodRequest,
    PeriodResponse,
    PowerSpectrumRequest,
    PowerSpectrumResponse,
    SummaryRequest,
    SummaryResponse,
    WaveletRequest,
    WaveletResponse,
)
from app.schemas.spatial_statistics import SpatialStatisticsRequest, SpatialStatisticsResponse
from app.services import analysis
from app.services.spatial_statistics import get_spatial_statistics

router = APIRouter(prefix="/api/v1/datasets/{dataset_id}/analysis", tags=["analysis"])
ANALYSIS_ERRORS = {
    **DATA_ERRORS,
    413: {"model": ErrorResponse, "description": "分析规模超限"},
}
ANALYSIS_STATUS_CODES = {
    "ANALYSIS_TOO_LARGE": 413,
    "ANALYSIS_RESULT_TOO_LARGE": 413,
    "ANALYSIS_TIMEOUT": 503,
}


async def analysis_error_handler(
    request: Request, exc: analysis.AnalysisError
) -> JSONResponse:
    """
    把分析服务的异常转换为统一的 API 错误响应。

    按 ANALYSIS_STATUS_CODES 将规模超限类错误码映射为 413、ANALYSIS_TIMEOUT 映射为 503，
    未列出的错误码默认使用 422；保留原始错误码、消息与 details，再交给
    api_error_handler 生成实际响应。

    Args:
        request (Request): 触发异常的 HTTP 请求，由统一错误处理器接收。
        exc (analysis.AnalysisError): 分析服务抛出的异常，携带错误码与详情。

    Returns:
        JSONResponse: 含统一 ErrorResponse 结构及对应状态码的响应。
    """
    return await api_error_handler(
        request,
        ApiError(
            status_code=ANALYSIS_STATUS_CODES.get(exc.code, 422),
            code=exc.code,
            message=str(exc),
            details=exc.details,
        ),
    )


@router.post(
    "/power-spectrum",
    summary="计算周期图或 REDFIT 功率谱",
    responses={
        **ANALYSIS_ERRORS,
        503: {"model": ErrorResponse, "description": "功率谱计算超时"},
    },
)
def power_spectrum(
    dataset_id: str, request: PowerSpectrumRequest, store: Store
) -> PowerSpectrumResponse:
    """
    计算指定数据集的功率谱。

    把路径中的数据集标识与请求参数转交 analysis.get_power_spectrum，由后者按请求方法
    选择周期图或 REDFIT 并计算以频率为末轴的功率；分析规模超限、超时等错误由已注册的
    异常处理器转换为统一错误响应。

    Args:
        dataset_id (str): 目标数据集标识。
        request (PowerSpectrumRequest): 变量选择、谱估计方法及相应计算参数。
        store (Store): 注入的数据集存储依赖。

    Returns:
        PowerSpectrumResponse: 功率谱计算结果。
    """
    return analysis.get_power_spectrum(store, dataset_id, request)


@router.post(
    "/wavelet", summary="计算 Morlet 小波功率和显著性", responses=ANALYSIS_ERRORS
)
def wavelet(dataset_id: str, request: WaveletRequest, store: Store) -> WaveletResponse:
    """
    计算指定数据集的 Morlet 小波功率和显著性。

    委托 analysis.get_wavelet 对一维序列执行小波变换，返回随时间与周期变化的功率、
    局部显著性比值、影响锥及全局谱等信息；具体母小波、显著性水平等由请求体控制。

    Args:
        dataset_id (str): 目标数据集标识。
        request (WaveletRequest): 变量选择、母小波、显著性水平等参数。
        store (Store): 注入的数据集存储依赖。

    Returns:
        WaveletResponse: 小波功率、显著性与影响锥等结果。
    """
    return analysis.get_wavelet(store, dataset_id, request)


@router.post("/emd", summary="执行 EMD 或 EEMD 时序分解", responses=ANALYSIS_ERRORS)
def emd(dataset_id: str, request: EmdRequest, store: Store) -> EmdResponse:
    """
    执行指定数据集的 EMD 或 EEMD 时序分解。

    把路径中的数据集标识与请求参数转交 analysis.get_emd，由后者按 method 选择经验模态
    分解或集合经验模态分解，返回原始序列、各分量与趋势；分析规模超限等错误由已注册的
    异常处理器转换为统一错误响应。

    Args:
        dataset_id (str): 目标数据集标识。
        request (EmdRequest): 变量选择、分解方法、时间步长、样条与噪声等参数。
        store (Store): 注入的数据集存储依赖。

    Returns:
        EmdResponse: 分解方法、时间轴、输入序列、各分量及噪声宽度等结果。
    """
    return analysis.get_emd(store, dataset_id, request)


@router.post("/period", summary="从目标范围内的谱峰和自相关峰识别周期", responses=ANALYSIS_ERRORS)
def period(dataset_id: str, request: PeriodRequest, store: Store) -> PeriodResponse:
    """
    从目标范围内的谱峰和自相关峰识别周期。

    委托 analysis.get_period 在指定周期范围内识别显著周期，并附带 p 值、显著性水平、
    模拟次数等检验信息；无有效周期时由服务层给出相应结果。

    Args:
        dataset_id (str): 目标数据集标识。
        request (PeriodRequest): 变量选择、目标周期范围与显著性检验参数。
        store (Store): 注入的数据集存储依赖。

    Returns:
        PeriodResponse: 识别出的周期及其显著性信息。
    """
    return analysis.get_period(store, dataset_id, request)


@router.post("/summary", summary="计算描述统计与直方图", responses=ANALYSIS_ERRORS)
def summary(dataset_id: str, request: SummaryRequest, store: Store) -> SummaryResponse:
    """
    计算指定数据集序列的描述统计与直方图。

    委托 analysis.get_summary 在原始序列上计算均值、离散度、分位数与直方图，并统计
    有效值与缺失值数量；缺失值按服务层约定视为错误。

    Args:
        dataset_id (str): 目标数据集标识。
        request (SummaryRequest): 变量选择及直方图等统计参数。
        store (Store): 注入的数据集存储依赖。

    Returns:
        SummaryResponse: 描述统计量、直方图与计数信息。
    """
    return analysis.get_summary(store, dataset_id, request)


@router.post("/spatial", summary="空间场统计、模态和双变量分析", responses=ANALYSIS_ERRORS)
def spatial(dataset_id: str, request: SpatialStatisticsRequest, store: Store) -> SpatialStatisticsResponse:
    """
    执行空间场统计、模态与双变量分析。

    直接调用 get_spatial_statistics，把数据集标识、请求体与存储依赖原样传入；服务层
    依据请求方法完成空间场计算，并支持可选的参考数据集以进行双变量比较。

    Args:
        dataset_id (str): 目标数据集标识。
        request (SpatialStatisticsRequest): 变量选择、分析方法与参考数据集配置。
        store (Store): 注入的数据集存储依赖。

    Returns:
        SpatialStatisticsResponse: 空间场统计或模态分析结果。
    """
    return get_spatial_statistics(store, dataset_id, request)
