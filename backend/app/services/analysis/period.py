"""主周期识别的执行约束及类型化结果。"""

import numpy as np
import xarray as xr

from app.processing.analysis.periodicity import PERIOD_METHODS, identify_periods
from app.processing.analysis.series import Series
from app.schemas.analysis import PeriodPeak, PeriodRequest, PeriodResponse, PeriodSignificance
from app.services.analysis.runner import AnalysisSpec, run_analysis
from app.services.dataset_store import DatasetStore


PERIOD = AnalysisSpec(
    tool="period",
    max_samples=16_384,
)


def get_period(
    store: DatasetStore, dataset_id: str, request: PeriodRequest, *, preprocess_key: str | None = None
) -> PeriodResponse:
    """
    识别序列在指定周期范围内的显著周期并返回结构化结果。

    以 PERIOD 约束和请求中的缺测策略调用 run_analysis，内部 calculate 执行
    identify_periods；取得结果后按 PERIOD_METHODS 逐方法把 period、statistic、
    p_value 三列整理成 PeriodPeak 列表。只有当估计出的主周期为有限值时才构造
    PeriodSignificance（其中 p 值来自结果、模拟次数与 lag1 来自结果属性），并据此
    决定 period 与 significance 是否给出；method 为 both 时结果不含单一主周期。

    Args:
        store (DatasetStore): 数据集存储，用于打开并锁定目标数据集。
        dataset_id (str): 待分析的数据集 ID。
        request (PeriodRequest): 周期方法、周期范围、显著性水平与随机种子等请求参数。
        preprocess_key (str | None): 预处理结果的缓存键，非空时改用预处理输出作为数据源。

    Returns:
        PeriodResponse: 含公共分析元数据、各方法显著峰及可选主周期显著性信息的响应。
    """

    def calculate(series: Series) -> xr.Dataset:
        """
        在准备好的序列上执行周期识别。

        作为 run_analysis 的计算回调，把外层请求参数原样交给 identify_periods，
        由后者完成谱峰或自相关峰搜索与 AR(1) 显著性检验。

        Args:
            series (Series): 已按时间维整理并按缺测策略处理的序列。

        Returns:
            xr.Dataset: 含 period、p_value、各方法峰值及统计属性的数据集。
        """
        return identify_periods(series, request)

    with run_analysis(
        store,
        dataset_id,
        request,
        spec=PERIOD,
        missing=request.missing,
        calculate=calculate,
        preprocess_key=preprocess_key,
    ) as run:
        result = run.result
        significance = None
        period = float(result.period.item())
        if np.isfinite(period):
            p_value = float(result.p_value.item())
            significance = PeriodSignificance(
                p_value=p_value,
                level=request.significance_level,
                significant=p_value <= round(1 - request.significance_level, 10),
                simulations=result.attrs["simulations"],
                seed=request.seed,
                lag1=result.attrs["lag1"],
            )
        return PeriodResponse(
            **run.metadata.model_dump(),
            method=request.method,
            period_range=result.attrs["period_range"],
            significance_level=request.significance_level,
            peaks={
                method: [
                    PeriodPeak(period=period, statistic=score, p_value=p_value)
                    for period, score, p_value in result[f"{method}_peaks"].values.tolist()
                ]
                for method in PERIOD_METHODS
                if f"{method}_peaks" in result
            },
            period=period if significance else None,
            significance=significance,
        )
