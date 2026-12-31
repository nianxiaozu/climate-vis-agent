"""配置 LangChain 的聊天模型并转换上游错误。"""

import re
from collections.abc import Iterator, Sequence
from os import getenv

from dotenv import dotenv_values
from langchain.messages import AIMessage
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import AIMessageChunk, BaseMessage, message_chunk_to_message
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from openai import APITimeoutError, Omit, OpenAIError
from pydantic import SecretStr

from app.core.config import BACKEND_DIR
from app.schemas.agent import unwrap_history_answer
from app.schemas.agent_stream import PublishProgress, TextDelta


class ModelError(Exception):
    """上游模型无法完成本轮请求。"""


class ModelTimeout(ModelError):
    """等待上游模型响应超时。"""


_THINK_TAG = re.compile(r"</?think(?:ing)?>", re.IGNORECASE)
_TAG_PREFIXES = {
    tag[:length]
    for tag in ("<think>", "</think>", "<thinking>", "</thinking>")
    for length in range(1, len(tag))
}


class _VisibleAnswer:
    """兼容将思考标记写进正文的模型，保留跨片段标记的边界。"""

    def __init__(self) -> None:
        """
        初始化思考标签过滤器的状态。

        建立 depth 记录当前未闭合的思考标签嵌套层数，以及 pending 保存上一段结尾疑似标签前缀的文本，
        两者均置为空值以便后续逐片段调用 feed 与 finish。

        Args:
            无。

        Returns:
            None: 无返回值。
        """
        self.depth = 0
        self.pending = ""

    def feed(self, text: str) -> str:
        """
        接收一段流式文本并输出其中处于思考标签之外的正文。

        把本次片段与上次残留的疑似标签前缀拼接后扫描 think/thinking 标签，按开闭标签维护嵌套深度，
        仅在深度为零时输出文本，并把可能是标签开头但尚未完整的尾部保存到 pending，
        使标签被拆到多个片段时仍不会泄漏到正文。会就地更新 depth 与 pending。

        Args:
            text (str): 本次到达的模型输出片段。

        Returns:
            str: 当前片段中可以立即展示给用户的正文，不含思考内容与待确认的标签前缀。
        """
        text = self.pending + text
        self.pending = ""
        output = []
        start = 0
        for match in _THINK_TAG.finditer(text):
            if self.depth == 0:
                output.append(text[start:match.start()])
            self.depth = max(0, self.depth - 1) if match[0].startswith("</") else self.depth + 1
            start = match.end()
        tail = text[start:]
        normalized = tail.lower()
        suffix = max((len(prefix) for prefix in _TAG_PREFIXES if normalized.endswith(prefix)), default=0)
        if suffix:
            self.pending, tail = tail[-suffix:], tail[:-suffix]
        if self.depth == 0:
            output.append(tail)
        return "".join(output)

    def finish(self) -> str:
        """
        结束流式输入并取出尚未输出的残留文本。

        若思考标签仍处于未闭合状态，思考期间的文本已被丢弃，直接返回空字符串；
        否则返回最后一次 feed 保存的、可能是标签前缀的尾部，使被截断的非标签文本不会丢失。

        Args:
            无。

        Returns:
            str: 可追加到正文的残留文本；思考标签未闭合时为空字符串。
        """
        return "" if self.depth else self.pending


def visible_answer(message: BaseMessage) -> str:
    """
    从模型消息中剥离思考标记，得到展示给用户的正文。

    借助 _VisibleAnswer 处理 <think>、<thinking> 及其闭合标签，兼容标签被拆分到多个流式片段的情况；
    这里把整条消息文本作为单个片段输入，随后调用 finish 取回末尾残留，避免遗漏正文。

    Args:
        message (BaseMessage): 待处理的模型消息，读取其 text 属性。

    Returns:
        str: 去除思考内容后的最终答复文本。
    """
    answer = _VisibleAnswer()
    return unwrap_history_answer(answer.feed(message.text) + answer.finish())


def create_chat_model() -> ChatOpenAI | None:
    """
    按环境变量构建并返回配置好的 OpenAI 兼容聊天模型。

    配置优先取进程环境变量，缺失时回退到后端目录下的 .env 文件；模型名或 base_url/api_key 均缺失时返回 None，
    表示不启用模型。LLM_REASONING_SUMMARY 为 auto 时改用 Responses API 并请求推理摘要，
    同时设置 output_version、reasoning、store=False 和 include 等配套参数；
    没有 api_key 时通过 extra_headers 传入 Authorization: Omit() 以访问无密钥的兼容服务。

    Args:
        无。

    Returns:
        ChatOpenAI | None: 配置完成的聊天模型；缺少必要配置时返回 None。
    """
    local_config = dotenv_values(BACKEND_DIR.parent / ".env")
    model_name = getenv("LLM_MODEL_NAME", local_config.get("LLM_MODEL_NAME") or "").strip()
    base_url = getenv("LLM_BASE_URL", local_config.get("LLM_BASE_URL") or "").strip()
    api_key = getenv("LLM_API_KEY", local_config.get("LLM_API_KEY") or "").strip()
    summary_setting = getenv("LLM_REASONING_SUMMARY", local_config.get("LLM_REASONING_SUMMARY") or "")
    request_summary = summary_setting.strip() == "auto"
    if not model_name or not (base_url or api_key):
        return None

    # OpenAI SDK 要求显式省略认证头才能访问无密钥的兼容服务。
    request_options = {} if api_key else {"extra_headers": {"Authorization": Omit()}}
    return ChatOpenAI(
        model=model_name,
        base_url=base_url or "https://api.openai.com/v1",
        api_key=SecretStr(api_key) if api_key else lambda: "",
        model_kwargs=request_options,
        use_responses_api=request_summary,
        output_version="responses/v1" if request_summary else None,
        reasoning={"summary": "auto"} if request_summary else None,
        store=False if request_summary else None,
        include=["reasoning.encrypted_content"] if request_summary else None,
        http_socket_options=(),
        timeout=60,
        max_retries=3,
    )


def _summary_parts(message: BaseMessage) -> Iterator[tuple[tuple[int, int], str]]:
    """
    逐个产出 Responses API 消息中的推理摘要文本。

    仅处理 content 为块列表的消息，跳过非 reasoning 块以及其中非 summary_text 的部分；
    每个命中的文本附带由块序号与摘要序号组成的定位键，供流式输出判断摘要是否切换。
    content 为字符串时直接结束迭代，不产生任何结果。

    Args:
        message (BaseMessage): 可能包含 reasoning 摘要块的消息或消息片段。

    Returns:
        Iterator[tuple[tuple[int, int], str]]: 依次产出由 (块序号, 摘要序号) 与摘要文本组成的键值对。
    """
    if isinstance(message.content, str):
        return
    # 只读取 Responses API 明确标记为摘要的文本。
    for block_index, block in enumerate(message.content):
        if not isinstance(block, dict) or block.get("type") != "reasoning":
            continue
        for part_index, part in enumerate(block.get("summary") or []):
            if isinstance(part, dict) and part.get("type") == "summary_text":
                value = part.get("text")
                if isinstance(value, str) and value:
                    yield (block.get("index", block_index), part.get("index", part_index)), value


def reasoning_summary(message: BaseMessage) -> str:
    """
    把消息中的推理摘要拼成一段文本返回。

    调用 _summary_parts 提取所有 summary_text，忽略其定位键，用两个换行连接不同摘要；
    消息中没有摘要时返回空字符串。

    Args:
        message (BaseMessage): 待提取推理摘要的模型消息。

    Returns:
        str: 以空行分隔的推理摘要；无摘要时为空字符串。
    """
    return "\n\n".join(text for _, text in _summary_parts(message))


def _stream_chat_model(
    model: Runnable[LanguageModelInput, BaseMessage], messages: Sequence[BaseMessage], publish: PublishProgress,
) -> BaseMessage | None:
    """
    以流式方式调用模型并逐步发布推理摘要与正文增量。

    遍历 model.stream 产生的片段，用 _summary_parts 发布 reasoning_delta，切换摘要时补两个换行；
    正文经 _VisibleAnswer 去除思考标记后以 answer_delta 发布。若上游退回完整消息而非 AIMessageChunk，
    先冲刷残留正文再直接返回该消息；否则合并所有块并转换成完整消息，未收到任何块时返回 None。
    副作用是通过 publish 向调用方推送进度事件。

    Args:
        model (Runnable[LanguageModelInput, BaseMessage]): 支持 stream 的聊天模型或可运行对象。
        messages (Sequence[BaseMessage]): 发送给模型的完整消息序列。
        publish (PublishProgress): 推送 TextDelta 进度事件的回调函数。

    Returns:
        BaseMessage | None: 由片段合并得到的完整回复、上游直接返回的完整消息，或没有片段时的 None。
    """
    merged: AIMessageChunk | None = None
    previous_part = None
    answer = _VisibleAnswer()
    candidate: str | None = ""

    def publish_answer(text: str) -> None:
        nonlocal candidate
        if candidate is not None:
            candidate += text
            prefix = candidate.lstrip().lower().replace("\r", "\n")
            # 等到可能的 JSON 信封完整后再解析，避免分片进入聊天气泡。
            header, newline, _ = prefix.partition("\n")
            language = header[3:].strip()
            json_fence = header.startswith("```") and (
                language in ("", "json") or (not newline and "json".startswith(language))
            )
            if prefix.startswith("{") or "```".startswith(prefix) or json_fence:
                return
            text, candidate = candidate, None
        if text:
            publish(TextDelta(type="answer_delta", text=text))

    for chunk in model.stream(messages):
        for part, text in _summary_parts(chunk):
            separator = "\n\n" if previous_part is not None and previous_part != part else ""
            publish(TextDelta(type="reasoning_delta", text=separator + text))
            previous_part = part
        publish_answer(answer.feed(chunk.text))
        if not isinstance(chunk, AIMessageChunk):
            # LangChain may fall back to a complete message.
            final = chunk
            break
        merged = chunk if merged is None else merged + chunk
    else:
        final = message_chunk_to_message(merged) if merged is not None else None
    publish_answer(answer.finish())
    if (
        candidate and final is not None
        and final.response_metadata.get("finish_reason") not in {"length", "content_filter"}
        and (text := unwrap_history_answer(candidate))
    ):
        publish(TextDelta(type="answer_delta", text=text))
    return final


def invoke_chat_model(
    model: Runnable[LanguageModelInput, BaseMessage], messages: Sequence[BaseMessage],
    publish: PublishProgress | None = None,
) -> AIMessage:
    """
    调用聊天模型并对返回结果与常见异常做统一校验。

    提供 publish 时走 _stream_chat_model 流式调用，否则直接 invoke；把上游超时、OpenAI 错误和若干解析异常
    分别转换为 ModelTimeout 或 ModelError，以中文说明失败原因。还检查回复必须为 AIMessage，
    finish_reason 为 length 或 content_filter 时视为响应提前结束并报错。

    Args:
        model (Runnable[LanguageModelInput, BaseMessage]): 已绑定工具的聊天模型或可运行对象。
        messages (Sequence[BaseMessage]): 发送给模型的消息序列。
        publish (PublishProgress | None): 流式进度回调；为 None 时不推送增量事件。

    Returns:
        AIMessage: 通过校验的模型回复消息。
    """
    try:
        reply = _stream_chat_model(model, messages, publish) if publish else model.invoke(messages)
    except APITimeoutError as exc:
        raise ModelTimeout("等待模型响应超时。") from exc
    except OpenAIError as exc:
        raise ModelError("模型服务请求失败。") from exc
    except (ValueError, TypeError, AttributeError, LookupError) as exc:
        raise ModelError("模型服务未返回有效的聊天响应。") from exc

    if not isinstance(reply, AIMessage):
        raise ModelError("模型服务未返回有效的聊天响应。")
    if reply.response_metadata.get("finish_reason") in {"length", "content_filter"}:
        raise ModelError("模型响应提前结束。")
    return reply



if __name__ == "__main__":
    from app.agent.tools import TOOLS

    model = create_chat_model().bind_tools(TOOLS)
    reply = invoke_chat_model(model, ["先查看一下当前数据集。"])
    print("content:", repr(reply.text))
    print("additional_kwargs:", reply.additional_kwargs)
    print("content blocks:", reply.content)
    print("reasoning summary:", reply.model_dump_json())
