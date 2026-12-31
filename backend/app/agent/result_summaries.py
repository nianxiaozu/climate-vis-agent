"""提供简短的计算摘要，将完整数组保留给前端和会话历史。"""

import numpy as np
from pydantic import JsonValue

from app.schemas.agent import EmdResult, PowerSpectrumResult, PreprocessingResult, SpatialResult, SummaryResult, WaveletResult


def _spatial_summary(result: SpatialResult) -> dict[str, JsonValue]:
    """
    把空间分析结果压缩成不含完整数组的统计摘要。

    逐层把数值转为浮点数组并只保留有限值，记录有效格点数；change 层给出由有效格点索引推出的候选时间范围，
    其他层给出最小值与最大值，并按需补充显著格点数与解释方差信息。
    顶层摘要包含方法、样本数、时间单位与范围、网格形状、显著性水平和各层信息；
    存在参考文件时补充参考变量、文件名和时间范围，型态相关再补充相关系数、配对格点数与目标时间范围。

    Args:
        result (SpatialResult): 空间分析结果，含 data、selection 及可选参考信息。

    Returns:
        dict[str, JsonValue]: 可安全序列化为 JSON 的空间分析摘要字典。
    """
    data = result.data
    layers: list[JsonValue] = []
    for layer in data.layers:
        values = np.asarray(layer.values, dtype=float)
        present = values[np.isfinite(values)]
        item: dict[str, JsonValue] = {
            "label": layer.label, "units": layer.units, "valid_cells": int(present.size),
        }
        if present.size and layer.key == "change":
            item["candidate_time_range"] = [
                data.time[int(present.min()) - 1], data.time[int(present.max()) - 1],
            ]
        elif present.size:
            item.update(minimum=float(present.min()), maximum=float(present.max()))
        if layer.significant is not None:
            item["significant_cells"] = int(np.count_nonzero(layer.significant))
        if layer.explained_variance_ratio is not None:
            item.update(
                explained_variance=layer.explained_variance,
                explained_variance_ratio=layer.explained_variance_ratio,
            )
        layers.append(item)
    summary: dict[str, JsonValue] = {
        "method": data.method,
        "sample_count": len(data.time),
        "time_unit": data.time_unit,
        "time_range": [data.time[0], data.time[-1]] if data.time else None,
        "grid_shape": [len(data.lat), len(data.lon)],
        "significance_level": data.significance_level,
        "layers": layers,
    }
    if result.reference is not None:
        summary.update(
            reference_variable=data.reference_variable,
            reference_filename=result.reference_filename,
            reference_time_range=(
                list(result.reference.selection.time_range) if result.reference.selection.time_range else None
            ),
        )
    if data.method == "pattern-correlation":
        summary.update(
            pattern_correlation=data.pattern_correlation,
            paired_cells=data.paired_cells,
            target_time_range=list(result.selection.time_range) if result.selection.time_range else None,
        )
    return summary


def analysis_summary(
    result: EmdResult | PowerSpectrumResult | PreprocessingResult | SpatialResult | SummaryResult | WaveletResult,
) -> dict[str, JsonValue]:
    """
    为各类分析结果生成发给模型的精简统计摘要。

    统一写入 tool 与 variable，并按结果类型分支：预处理结果给出维度、形状、单位、操作列表及可选 result_id；
    其余结果补充引用编号与归约维度，描述统计排除缓存字段与直方图后仅报告分箱数，空间结果委托 _spatial_summary。
    分解摘要保留方法、噪声宽度与各分量的两种方差占比。功率谱与小波分析补充请求周期范围，
    再分别给出方法、频率数、维度、蒙特卡洛标志与最强功率周期，或母小波、尺度数、显著性水平与最强全局功率尺度；
    完整数组仍保留给前端与会话历史。

    Args:
        result: 待摘要的分析结果。

    Returns:
        dict[str, JsonValue]: 对应结果类型的可 JSON 序列化摘要字典。
    """
    data = result.data
    summary: dict[str, JsonValue] = {"tool": result.tool, "variable": data.variable}
    if isinstance(result, PreprocessingResult):
        summary.update(
            dimensions=result.data.dims,
            shape=result.data.shape,
            units=result.data.units,
            operations=[item.model_dump(mode="json") for item in result.data.operations],
        )
        if result.result_id is not None:
            summary["result_id"] = result.result_id
        return summary

    if result.input_result_id is not None:
        summary["input_result_id"] = result.input_result_id
    summary["reduce_dims"] = result.selection.reduce_dims
    if isinstance(result, SummaryResult):
        summary.update(result.data.model_dump(mode="json", exclude={"cache_key", "cache_hit", "histogram"}))
        summary["histogram_bins"] = len(result.data.histogram.counts)
        return summary
    if isinstance(result, SpatialResult):
        summary.update(_spatial_summary(result))
        return summary

    summary.update(
        sample_count=result.data.sample_count,
        time_unit=result.data.time_unit,
        time_range=list(result.data.time_range),
        sampling_interval=result.data.sampling_interval,
    )
    if isinstance(result, EmdResult):
        summary.update(
            method=result.data.method,
            unit=result.data.unit,
            noise_width=result.data.noise_width,
            variance_contributions={
                name: contribution.model_dump(mode="json")
                for name, contribution in result.data.variance_contributions.items()
            },
        )
        return summary

    summary["requested_period_range"] = list(result.period_range) if result.period_range else None
    if isinstance(result, PowerSpectrumResult):
        spectrum = result.data
        summary.update(
            method=spectrum.method, frequency_count=len(spectrum.freq),
            dimensions=spectrum.dims, monte_carlo=spectrum.mctest,
        )
        if len(spectrum.dims) == 1 and isinstance(spectrum.power, list):
            frequency_range = (
                (1 / result.period_range[1], 1 / result.period_range[0]) if result.period_range else (0, np.inf)
            )
            strongest = max(
                (
                    index for index, (frequency, value) in enumerate(zip(spectrum.freq, spectrum.power))
                    if 0 < frequency and frequency_range[0] <= frequency <= frequency_range[1]
                    and isinstance(value, (int, float))
                ),
                key=spectrum.power.__getitem__, default=None,
            )
            if strongest is not None:
                power = spectrum.power[strongest]
                summary["max_power_bin"] = {
                    "period": 1 / spectrum.freq[strongest],
                    "power": power,
                    "levels_reached_percent": [
                        int(level) for level, thresholds in spectrum.thresholds.items()
                        if isinstance(thresholds, list) and isinstance(thresholds[strongest], (int, float))
                        and thresholds[strongest] <= power
                    ],
                }
    else:
        wavelet = result.data
        summary.update(
            mother=wavelet.mother, scale_count=len(wavelet.period),
            significance_level=wavelet.significance_level,
        )
        strongest = max(
            (
                index for index, period in enumerate(wavelet.period)
                if result.period_range is None or result.period_range[0] <= period <= result.period_range[1]
            ),
            key=wavelet.global_ws.__getitem__, default=None,
        )
        if strongest is not None:
            summary["max_global_power_scale"] = {
                "period": wavelet.period[strongest],
                "power": wavelet.global_ws[strongest],
                "reaches_global_threshold": wavelet.global_ws[strongest] >= wavelet.global_signif[strongest],
            }
    return summary
