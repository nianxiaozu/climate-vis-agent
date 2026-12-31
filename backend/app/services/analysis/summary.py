"""描述统计的执行约束及类型化结果。"""

import numpy as np
import xarray as xr

from app.processing.analysis.series import Series
from app.processing.analysis.summary import descriptive_summary
from app.schemas.analysis import Histogram, SummaryRequest, SummaryResponse
from app.services.analysis.runner import AnalysisSpec, run_analysis
from app.services.dataset_store import DatasetStore


SUMMARY = AnalysisSpec(
    tool="summary",
    raw=True,
    requires_1d=True,
    requires_regular_sampling=False,
    min_samples=1,
    libraries=("numpy", "scipy"),
)


def _finite_or_none(value: float) -> float | None:
    """
    把非有限浮点统计值转换为 None。

    描述统计在单样本、常数序列或高阶矩无定义时可能产生 nan/inf，而响应模型禁止
    非有限值；此函数用于把各统计字段统一转成可空浮点，有限值则显式转为 float。

    Args:
        value (float): 待检查的统计数值。

    Returns:
        float | None: 有限值对应的 float，非有限值返回 None。
    """
    return float(value) if np.isfinite(value) else None


def get_summary(
    store: DatasetStore, dataset_id: str, request: SummaryRequest, *, preprocess_key: str | None = None,
) -> SummaryResponse:
    """
    计算所选原始序列的描述统计并组装响应。

    以 SUMMARY 约束（原始序列、无需等间隔采样）和 error 缺测策略运行 run_analysis，
    计算回调调用 descriptive_summary；再把结果属性与变量逐项转成响应字段：由
    total_count 与 valid_count 推出缺测数，均值、离散度、极差、偏度、峰度及各
    分位数经 _finite_or_none 过滤非有限值，直方图由边缘与计数两个变量组成。

    Args:
        store (DatasetStore): 数据集存储，用于打开并锁定目标数据集。
        dataset_id (str): 待分析的数据集 ID。
        request (SummaryRequest): 指定数据选择、分位数列表与直方图分段数的请求。
        preprocess_key (str | None): 预处理结果缓存键，非空时改用预处理输出作为数据源。

    Returns:
        SummaryResponse: 含样本计数、各统计量与分位数、直方图以及公共元数据的响应。
    """

    def calculate(series: Series) -> xr.Dataset:
        """
        在原始序列上计算描述统计。

        作为 run_analysis 的计算回调，把请求中的分位数与分段数等参数连同序列交给
        descriptive_summary；序列不做去均值或插值，缺测按缺失计数处理。

        Args:
            series (Series): 保留原始数值与缺测的序列。

        Returns:
            xr.Dataset: 含各统计量、分位数与直方图变量及计数、单位属性的数据集。
        """
        return descriptive_summary(series, request)

    with run_analysis(
        store,
        dataset_id,
        request,
        spec=SUMMARY,
        missing="error",
        calculate=calculate,
        preprocess_key=preprocess_key,
    ) as run:
        result = run.result
        total_count = int(result.attrs["total_count"])
        valid_count = int(result.attrs["valid_count"])
        return SummaryResponse(
            **run.metadata.model_dump(),
            unit=result.attrs["unit"],
            total_count=total_count,
            valid_count=valid_count,
            missing_count=total_count - valid_count,
            mean=_finite_or_none(float(result["mean"].item())),
            std=_finite_or_none(float(result["std"].item())),
            variance=_finite_or_none(float(result["variance"].item())),
            minimum=_finite_or_none(float(result["minimum"].item())),
            maximum=_finite_or_none(float(result["maximum"].item())),
            range=_finite_or_none(float(result["range"].item())),
            skewness=_finite_or_none(float(result["skewness"].item())),
            kurtosis=_finite_or_none(float(result["kurtosis"].item())),
            quantiles={
                str(q): _finite_or_none(float(value))
                for q, value in zip(result["quantile"].values, result["quantile_values"].values)
            },
            histogram=Histogram(
                edges=[float(edge) for edge in result["histogram_edges"].values],
                counts=[int(count) for count in result["histogram_counts"].values],
            ),
        )
