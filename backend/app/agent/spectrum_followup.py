"""在明确修改周期范围时，复用当前功率谱的分析配置。"""

import re
from collections.abc import Sequence
from uuid import uuid4

from langchain.messages import AIMessage

from app.agent.result_summaries import analysis_summary
from app.agent.tools import PowerSpectrumArguments
from app.schemas.agent import ChatRequest, ConversationTurn, PowerSpectrumResult


_SPECTRUM = re.compile(r"功率谱|周期图|\b(?:power spectrum|periodogram|redfit)\b", re.IGNORECASE)
_CHANGE = re.compile(r"改|调整|设|限制|缩小|扩大|只看|只保留|重新|\b(?:change|set|limit|restrict|narrow)\b", re.IGNORECASE)
_EXPLANATION = re.compile(r"为什么|为何|怎么解释|意味着什么|\b(?:why|what does)\b", re.IGNORECASE)
_INPUT_TIME_RANGE = re.compile(r"时间范围|取样时段|样本区间|\b(?:time range|time span)\b", re.IGNORECASE)
_OTHER_ANALYSIS = re.compile(r"(?:再|然后|并|另)(?:计算|执行|做)?(?:小波|EMD|EEMD|EOF|预处理)", re.IGNORECASE)
_PAIR = re.compile(r"[\[［（(]\s*([+-]?\d+(?:\.\d+)?)\s*[,，]\s*([+-]?\d+(?:\.\d+)?)\s*[\]］）)]")
_RANGE = re.compile(
    r"(?<![\d.])(?P<lower>[+-]?\d+(?:\.\d+)?)\s*"
    r"(?:年|月|天|日|years?|months?|days?)?\s*(?:到|至|[-–—−－~～]|\bto\b)\s*"
    r"(?P<upper>[+-]?\d+(?:\.\d+)?)(?![\d.])\s*"
    r"(?P<unit>年|月|天|日|years?\b|months?\b|days?\b)?",
    re.IGNORECASE,
)
_UNIT_LABELS = {"year": "年", "month": "个月", "day": "天", "coordinate": "个坐标单位"}
_CALENDAR_MONTHS = {"年": 12, "year": 12, "years": 12, "月": 1, "month": 1, "months": 1}


def spectrum_followup_call(request: ChatRequest, history: Sequence[ConversationTurn]) -> AIMessage | None:
    """把有明确上下限的功率谱范围修改转为一次可审计的工具调用。"""
    text = _PAIR.sub(r"\1–\2", request.message)
    mentions_spectrum = _SPECTRUM.search(text) is not None
    if (
        request.context.selection is None or _EXPLANATION.search(text)
        or _INPUT_TIME_RANGE.search(text) or _OTHER_ANALYSIS.search(text)
    ):
        return None
    if not (_CHANGE.search(text) or (mentions_spectrum and re.search(r"范围|频段|\b(?:range|band)\b", text, re.IGNORECASE))):
        return None
    ranges = list(_RANGE.finditer(text.rstrip("。.!！；;")))
    if len(ranges) != 1:
        return None

    prior_arguments = {}
    prior = None
    for turn in reversed(history):
        if (
            turn.context.dataset_id != request.context.dataset_id
            or turn.context.selection != request.context.selection
            or turn.response is None
            or not turn.response.results
        ):
            continue
        prior = next((result for result in reversed(turn.response.results) if isinstance(result, PowerSpectrumResult)), None)
        if prior is not None:
            prior_arguments = next(
                (call.arguments for call in turn.response.tool_calls if call.id == prior.tool_call_id), {},
            )
        break
    if not mentions_spectrum and (prior is None or re.search(r"小波|EMD|EOF|预处理|年份范围", text, re.IGNORECASE)):
        return None

    band = ranges[0]
    lower, upper = float(band["lower"]), float(band["upper"])
    if prior is not None and band["unit"]:
        requested_months = _CALENDAR_MONTHS.get(band["unit"].lower())
        coordinate_months = _CALENDAR_MONTHS.get(prior.data.time_unit.lower())
        if requested_months is not None and coordinate_months is not None:
            lower, upper = lower * requested_months / coordinate_months, upper * requested_months / coordinate_months
    options = {
        name: value for name, value in prior_arguments.items()
        if name in PowerSpectrumArguments.model_fields and name != "runtime"
    }
    if prior is not None:
        options.update(method=prior.data.method, input_result_id=prior.input_result_id, reduce_dims=prior.selection.reduce_dims)
    if re.search(r"\bredfit\b", text, re.IGNORECASE):
        options["method"] = "redfit"
    elif re.search(r"周期图|\bperiodogram\b", text, re.IGNORECASE):
        options["method"] = "periodogram"
    options["period_range"] = [lower, upper]
    return AIMessage(
        content="",
        tool_calls=[{"id": f"call_{uuid4().hex}", "name": "power_spectrum", "args": options}],
    )


def spectrum_followup_answer(result: PowerSpectrumResult) -> str:
    """用本轮实际计算的频带和谱峰生成正文。"""
    data = result.data
    unit = _UNIT_LABELS.get(data.time_unit, f" {data.time_unit}")
    method = "REDFIT 功率谱" if data.method == "redfit" else "周期图功率谱"
    band = f"，周期范围为 **{result.period_range[0]:g}–{result.period_range[1]:g}{unit}**" if result.period_range else ""
    lines = [f"已重新计算 `{data.variable}` 的{method}{band}。"]
    if data.time_unit == "coordinate":
        lines.append("时间轴未标注单位，目前无法把这些周期换算成实际时长。")
    peak = analysis_summary(result).get("max_power_bin")
    if isinstance(peak, dict):
        lines.append(f"该范围内功率最高的频点周期约为 **{peak['period']:.4g}{unit}**，功率密度为 {peak['power']:.4g}。")
        levels = peak["levels_reached_percent"]
        if isinstance(levels, list) and levels:
            lines.append(f"该频点达到 {max(levels)}% 显著性阈值。")
        elif data.thresholds:
            lines.append("该频点未达到图中所列的显著性阈值。")
    elif len(data.dims) > 1:
        lines.append("请在图中选择位置查看对应的功率谱与显著性。")
    return "\n\n".join(lines)
