"""编译 LangGraph 工作流，将单轮对话转换为现有的聊天响应。"""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from langchain.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.messages.utils import count_tokens_approximately
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime
from langgraph.types import Command

from app.agent.model import ModelError, invoke_chat_model, reasoning_summary, visible_answer
from app.agent.plotting import plot_summary
from app.agent.result_summaries import analysis_summary
from app.agent.spatial import attached_datasets
from app.agent.spectrum_followup import spectrum_followup_answer, spectrum_followup_call
from app.agent.tools import TOOLS, ToolContext, publish_tool_result, record_tool_call, rejected_tool_call
from app.core.prompt import load_prompt
from app.schemas.agent import (
    AnalysisResult, ChatContext, ChatRequest, ChatResponse, ChatTimelineEntry, ChatTimelineReply,
    ChatTimelineTool, ConversationTurn, PeriodResult, PlotResult, PowerSpectrumResult, PreprocessingResult,
)
from app.schemas.agent_stream import ModelStarted, PublishProgress, TextDelta
from app.schemas.datasets import DimensionMapping
from app.services.dataset_store import DatasetStore


MAX_TOOL_CALLS = 10
HISTORY_TURN_LIMIT = 6
HISTORY_TOKEN_LIMIT = 4000
SYSTEM_PROMPT = load_prompt(Path(__file__).resolve().with_name("prompt") / "system.prompt").removesuffix("\n")


class ChatState(MessagesState):
    limit_reached: bool
    spectrum_update: bool


def build_chat_graph(model: BaseChatModel):
    """
    构建并编译单轮对话使用的 LangGraph 工作流。

    先给模型绑定 TOOLS，再定义内部节点 call_model，注册 model、tools、report_invalid_calls 三个节点，
    从 START 进入 model，tools 执行后交由 report_invalid_calls 补齐失败调用的消息，
    再由 after_tools 条件边决定是回到 model 继续推理还是结束。工具节点通过 record_tool_call 包装，
    且不吞掉工具错误；图使用 ToolContext 作为上下文模型。

    Args:
        model (BaseChatModel): 用于生成回复的底层聊天模型。

    Returns:
        CompiledStateGraph: 已编译、可直接 invoke 或 stream 的对话状态图。
    """
    model_with_tools = model.bind_tools(TOOLS)

    def call_model(
        state: ChatState, runtime: Runtime[ToolContext],
    ) -> Command[Literal["tools", "report_invalid_calls", "__end__"]]:
        """
        调用模型一次并据回复决定工作流下一步去向。

        流式模式下先发布 ModelStarted，再调用 invoke_chat_model；随后汇总有效与无效工具调用，
        结合已有 ToolMessage 的调用 ID 统计使用量，超过 MAX_TOOL_CALLS 时直接携带 limit_reached 结束，
        并保留最后一次模型回复用于总结。还会校验调用 ID 与名称是否缺失或重复，
        最后按是否存在有效调用、无效调用或可见正文分别路由到 tools、report_invalid_calls 或 END，
        都没有时抛出 ModelError。副作用是向状态中追加本轮回复，并可能发布流式进度事件。

        Args:
            state (ChatState): 当前图状态，读取消息列表与调用上限标记。
            runtime (Runtime[ToolContext]): 图运行时，提供工具上下文与流式 writer。

        Returns:
            Command[Literal["tools", "report_invalid_calls", "__end__"]]: 含消息更新及目标节点名的图命令。
        """
        messages = state["messages"]
        publish = runtime.stream_writer if runtime.context.streaming else None
        if publish:
            publish(ModelStarted())
        reply = invoke_chat_model(model_with_tools, messages, publish)
        calls = [*reply.tool_calls, *reply.invalid_tool_calls]
        used_ids = {
            message.tool_call_id for message in messages if isinstance(message, ToolMessage)
        }
        # 在执行节点之前审核整个批次，保留最后一次模型调用用于总结。
        if len(used_ids) + len(calls) > MAX_TOOL_CALLS:
            return Command(update={"messages": [reply], "limit_reached": True}, goto=END)

        call_ids = [call.get("id") for call in calls]
        if any(not call_id for call_id in call_ids) or any(not call["name"] for call in calls):
            raise ModelError("模型返回了缺少名称或 ID 的工具调用。")
        if len(call_ids) != len(set(call_ids)) or used_ids.intersection(call_ids):
            raise ModelError("模型返回了重复的工具调用 ID。")

        if reply.tool_calls:
            destination = "tools"
        elif reply.invalid_tool_calls:
            destination = "report_invalid_calls"
        elif visible_answer(reply).strip():
            destination = END
        else:
            raise ModelError("模型未返回可用的答复。")
        return Command(update={"messages": [reply]}, goto=destination)

    return (
        StateGraph(ChatState, context_schema=ToolContext)
        .add_node("model", call_model)
        .add_node("tools", ToolNode(TOOLS, wrap_tool_call=record_tool_call, handle_tool_errors=False))
        .add_node("report_invalid_calls", report_invalid_calls)
        .add_node("spectrum_answer", answer_spectrum_update)
        .add_conditional_edges(START, lambda state: "tools" if state["spectrum_update"] else "model", ["tools", "model"])
        .add_edge("tools", "report_invalid_calls")
        .add_conditional_edges("report_invalid_calls", after_tools)
        .add_edge("spectrum_answer", END)
        .compile()
    )


def report_invalid_calls(state: ChatState, runtime: Runtime[ToolContext]) -> dict[str, list[ToolMessage]]:
    """
    为模型返回的无效工具调用补写错误消息。

    LangChain 把参数解析失败的调用与可执行调用分开；这里从状态中倒序找到最近一条 AIMessage，
    针对其每个 invalid_tool_calls 用 rejected_tool_call 构造对应的 ToolMessage，
    流式模式下同时通过 publish_tool_result 推送结果事件，最后把这些消息作为状态更新返回。

    Args:
        state (ChatState): 当前图状态，用于查找最近的模型回复。
        runtime (Runtime[ToolContext]): 图运行时，提供流式开关与 stream_writer。

    Returns:
        dict[str, list[ToolMessage]]: 待合并进 messages 的错误工具消息列表。
    """
    # LangChain 将解析失败的调用与可执行调用分开。为每个失败调用补上对应消息。
    reply = next(
        message for message in reversed(state["messages"]) if isinstance(message, AIMessage)
    )
    messages = [rejected_tool_call(call["id"], call["name"]) for call in reply.invalid_tool_calls]
    if runtime.context.streaming:
        for message in messages:
            publish_tool_result(runtime.stream_writer, message)
    return {"messages": messages}


def answer_spectrum_update(state: ChatState, runtime: Runtime[ToolContext]) -> dict[str, list[AIMessage]]:
    """把明确的范围修改直接用本轮的工具结果作答。"""
    execution = next(message.artifact for message in reversed(state["messages"]) if isinstance(message, ToolMessage))
    if isinstance(execution.result, PowerSpectrumResult):
        answer = spectrum_followup_answer(execution.result)
    elif execution.record.error is not None:
        answer = execution.record.error.message
    else:
        raise ModelError("本轮功率谱工具未返回结果。")
    if runtime.context.streaming:
        runtime.stream_writer(TextDelta(type="answer_delta", text=answer))
    return {"messages": [AIMessage(content=answer)]}


def after_tools(state: ChatState) -> Literal["model", "spectrum_answer", "__end__"]:
    """
    在工具执行后判断应继续推理还是结束本轮。

    明确的功率谱范围修改直接汇报本轮结果。存在绘图检查点时结束本轮，等待用户确认维度映射；
    其余请求返回 model 节点，由模型依据工具结果继续回复。

    Args:
        state (ChatState): 当前图状态，读取其中的全部消息。

    Returns:
        下一节点名。
    """
    if state["spectrum_update"]:
        return "spectrum_answer"
    if any(
        message.artifact.checkpoint is not None
        for message in state["messages"] if isinstance(message, ToolMessage)
    ):
        return END
    return "model"


def _history_messages(
    history: Sequence[ConversationTurn], current: ChatContext
) -> list[HumanMessage | AIMessage]:
    """
    把历史轮次转换为带预算限制的用户与助手消息对。

    倒序遍历最近 HISTORY_TURN_LIMIT 轮且已有回复的轮次，把各轮结果按类型压缩成证据：
    周期结果保留方法、周期与显著峰摘要，绘图结果使用 plot_summary，其他分析结果使用 analysis_summary
    （跨数据集时去掉 result_id），数据集检视结果只列前 10 个变量与坐标。
    用户消息含截断到 1000 字的原始提问、文件名、当时选择及历史证据，助手消息只保留截断到 1200 字的正文。
    用近似 token 计数从 HISTORY_TOKEN_LIMIT 中扣减，预算耗尽即停止，
    最终按时间正序展开为消息列表。

    Args:
        history (Sequence[ConversationTurn]): 按时间顺序排列的历史会话轮次。
        current (ChatContext): 当前请求的上下文，用于判断数据集是否相同。

    Returns:
        list[HumanMessage | AIMessage]: 可直接插入提示词的历史消息序列。
    """
    pairs: list[tuple[HumanMessage, AIMessage]] = []
    remaining = HISTORY_TOKEN_LIMIT
    for turn in reversed(history[-HISTORY_TURN_LIMIT:]):
        if turn.response is None:
            continue
        evidence = []
        for result in turn.response.results:
            if isinstance(result, PeriodResult):
                data = result.data
                evidence.append({
                    "variable": data.variable,
                    "method": data.method,
                    "time_unit": data.time_unit,
                    "period": data.period,
                    **({"input_result_id": result.input_result_id} if result.input_result_id else {}),
                    "significance": data.significance.model_dump(mode="json") if data.significance else None,
                    "peaks": {
                        method: [peak.model_dump(mode="json") for peak in peaks[:3]]
                        for method, peaks in data.peaks.items()
                    },
                })
            elif isinstance(result, PlotResult):
                evidence.append(plot_summary(result))
            elif isinstance(result, (AnalysisResult, PreprocessingResult)):
                summary = analysis_summary(result)
                if result.dataset_id != current.dataset_id:
                    summary.pop("result_id", None)
                evidence.append(summary)
            else:
                evidence.append({
                    "variables": [field.name for field in result.data.variables[:10]],
                    "coordinates": {field.name: field.units for field in result.data.coordinates[:10]},
                })
        user = HumanMessage(content=json.dumps({
            "message": turn.message[:1000],
            "dataset": turn.filename,
            "same_dataset_as_current": bool(current.dataset_id and turn.context.dataset_id == current.dataset_id),
            "selection": turn.context.selection.model_dump(mode="json") if turn.context.selection else None,
            "historical_results": evidence,
        }, ensure_ascii=False))
        answer = AIMessage(content=turn.response.answer[:1200])
        pair = (user, answer)
        remaining -= count_tokens_approximately(pair, chars_per_token=1)
        if remaining < 0:
            break
        pairs.append(pair)
    return [message for pair in reversed(pairs) for message in pair]


def _turn_timeline(messages: Sequence[BaseMessage]) -> list[ChatTimelineEntry]:
    """
    把本轮消息转换为前端展示的聊天时间线条目。

    按消息顺序遍历，ToolMessage 记录为仅含调用 ID 的 ChatTimelineTool；
    含可见正文的 AIMessage 经 visible_answer 去除思考标记并去空白后记录为 ChatTimelineReply；
    其余消息不计入时间线。

    Args:
        messages (Sequence[BaseMessage]): 本轮产生的消息序列。

    Returns:
        list[ChatTimelineEntry]: 按原顺序排列的回复与工具时间线条目。
    """
    timeline: list[ChatTimelineEntry] = []
    for message in messages:
        if isinstance(message, ToolMessage):
            timeline.append(ChatTimelineTool(id=message.tool_call_id))
        elif isinstance(message, AIMessage) and (text := visible_answer(message).strip()):
            timeline.append(ChatTimelineReply(text=text))
    return timeline


class ClimateAgent:
    def __init__(self, model: BaseChatModel) -> None:
        """
        用给定模型编译对话图并保存为实例属性。

        调用 build_chat_graph 完成工具绑定、节点与边注册及编译，结果存入 self.graph 供 chat 复用，
        避免每次对话重复构建工作流。

        Args:
            model (BaseChatModel): 用于生成回复的底层聊天模型。

        Returns:
            None: 无返回值。
        """
        self.graph = build_chat_graph(model)

    def chat(
        self, request: ChatRequest, store: DatasetStore, history: Sequence[ConversationTurn] = (),
        *, saved_plot_mappings: dict[str, DimensionMapping] | None = None, publish: PublishProgress | None = None,
    ) -> ChatResponse:
        """
        执行一次用户对话并组装完整的聊天响应。

        先解析附加的参考数据集、从最近历史轮次中收集当前数据集的预处理结果编号，
        并构造含用户消息、数据集选择、变量选择与参考文件的输入 JSON。
        状态消息由系统提示词、受预算约束的历史消息和本轮用户消息组成；随后以最大并发 1、
        递归上限按工具调用上限设定，构造 ToolContext 执行图：非流式直接 invoke，流式则同时订阅 custom 与 values
        两种模式并转发进度事件。执行结束后从新增消息中提取工具执行记录与绘图检查点，
        据此判定 awaiting_mapping、limit_reached 或 completed 状态与答复文本，
        并汇总推理摘要、时间线、工具调用记录和结果列表返回。

        Args:
            request (ChatRequest): 本轮聊天请求，含消息与数据上下文。
            store (DatasetStore): 数据集存储，供工具读取元数据与数据。
            history (Sequence[ConversationTurn]): 历史会话轮次，用于生成上下文与复用预处理结果。
            saved_plot_mappings (dict[str, DimensionMapping] | None): 仅关键字参数，工作台按变量保存的绘图维度映射。
            publish (PublishProgress | None): 仅关键字参数，流式进度回调；提供时启用流式执行。

        Returns:
            ChatResponse: 含状态、答复、推理摘要、时间线、工具记录、结果与绘图检查点的聊天响应。
        """
        context = request.context
        references = attached_datasets(store, context.reference_datasets, context.dataset_id)
        previous_preprocessing = {
            result.result_id: result
            for turn in history[-HISTORY_TURN_LIMIT:] if turn.response is not None
            for result in turn.response.results
            if isinstance(result, PreprocessingResult)
            and result.result_id is not None and result.dataset_id == context.dataset_id
        }
        user_input = {
            "message": request.message,
            "dataset_selected": context.dataset_id is not None,
            "selection": context.selection.model_dump(mode="json") if context.selection else None,
        }
        if references:
            user_input["reference_datasets"] = [
                {"filename": item.filename, "selection": item.selection.model_dump(mode="json") if item.selection else None}
                for item in references
            ]
        state: ChatState = {
            "messages": [
                SystemMessage(content=SYSTEM_PROMPT),
                *_history_messages(history, context),
                HumanMessage(content=json.dumps(user_input, ensure_ascii=False)),
            ],
            "limit_reached": False,
            "spectrum_update": False,
        }
        previous_message_count = len(state["messages"])
        if update_call := spectrum_followup_call(request, history):
            state["spectrum_update"] = True
            state["messages"].append(update_call)
        # 保留工具执行顺序，避免并行占用计算资源。
        config = {"max_concurrency": 1, "recursion_limit": 3 * MAX_TOOL_CALLS + 2}
        tool_context = ToolContext(
            store=store, selection=context.selection, dataset_id=context.dataset_id,
            saved_plot_mappings=saved_plot_mappings or {}, previous_preprocessing=previous_preprocessing,
            reference_datasets=references,
            streaming=publish is not None,
        )
        if publish is None:
            state = self.graph.invoke(state, config=config, context=tool_context)
        else:
            for mode, value in self.graph.stream(state, config=config, context=tool_context, stream_mode=["custom", "values"]):
                if mode == "custom":
                    publish(value)
                else:
                    state = value
        messages = state["messages"][previous_message_count:]
        executions = [message.artifact for message in messages if isinstance(message, ToolMessage)]
        checkpoints = [execution.checkpoint for execution in executions if execution.checkpoint is not None]
        if checkpoints:
            status, answer = "awaiting_mapping", "请确认维度角色映射，确认后继续绘图。"
        elif state["limit_reached"]:
            status, answer = "limit_reached", "本轮工具调用已达到上限。你可以缩小问题范围后再试。"
        else:
            status, answer = "completed", visible_answer(messages[-1])
        return ChatResponse(
            status=status,
            answer=answer,
            reasoning_summary="\n\n".join(filter(None, (reasoning_summary(message) for message in messages))) or None,
            timeline=_turn_timeline(messages[:-1] if status == "completed" else messages),
            tool_calls=[execution.record for execution in executions],
            results=[execution.result for execution in executions if execution.result is not None],
            plot_checkpoints=checkpoints,
        )
