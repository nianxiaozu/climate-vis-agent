"""提供简短的计算摘要，将完整数组保留给前端和会话历史。"""

import numpy as np
from pydantic import JsonValue

from app.schemas.agent import PowerSpectrumResult, PreprocessingResult, SpatialResult, SummaryResult, WaveletResult


def _spatial_summary(result: SpatialResult) -> dict[str, JsonValue]:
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
    result: PowerSpectrumResult | PreprocessingResult | SpatialResult | SummaryResult | WaveletResult,
) -> dict[str, JsonValue]:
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
        requested_period_range=list(result.period_range) if result.period_range else None,
    )
    if isinstance(result, PowerSpectrumResult):
        spectrum = result.data
        summary.update(
            method=spectrum.method, frequency_count=len(spectrum.freq),
            dimensions=spectrum.dims, monte_carlo=spectrum.mctest,
        )
        if len(spectrum.dims) == 1 and isinstance(spectrum.power, list):
            strongest = max(
                (index for index, value in enumerate(spectrum.power) if isinstance(value, (int, float))),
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
