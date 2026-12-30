"""时序分析端点，各自公开请求及响应模型。"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.datasets import DATA_ERRORS, Store
from app.core.errors import ApiError, ErrorResponse, api_error_handler
from app.schemas.analysis import (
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
    return analysis.get_power_spectrum(store, dataset_id, request)


@router.post(
    "/wavelet", summary="计算 Morlet 小波功率和显著性", responses=ANALYSIS_ERRORS
)
def wavelet(dataset_id: str, request: WaveletRequest, store: Store) -> WaveletResponse:
    return analysis.get_wavelet(store, dataset_id, request)


@router.post("/period", summary="从目标范围内的谱峰和自相关峰识别周期", responses=ANALYSIS_ERRORS)
def period(dataset_id: str, request: PeriodRequest, store: Store) -> PeriodResponse:
    return analysis.get_period(store, dataset_id, request)


@router.post("/summary", summary="计算描述统计与直方图", responses=ANALYSIS_ERRORS)
def summary(dataset_id: str, request: SummaryRequest, store: Store) -> SummaryResponse:
    return analysis.get_summary(store, dataset_id, request)


@router.post("/spatial", summary="空间场统计、模态和双变量分析", responses=ANALYSIS_ERRORS)
def spatial(dataset_id: str, request: SpatialStatisticsRequest, store: Store) -> SpatialStatisticsResponse:
    return get_spatial_statistics(store, dataset_id, request)
