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
        self.depth = 0
        self.pending = ""

    def feed(self, text: str) -> str:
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
        return "" if self.depth else self.pending


def visible_answer(message: BaseMessage) -> str:
    """
    从大模型的输出中剥离 <think>...</think> 思考内容，
    只保留最终展示给用户的正文，同时兼容流式输出时标签被拆分到多个片段的情况
    """
    answer = _VisibleAnswer()
    return answer.feed(message.text) + answer.finish()


def create_chat_model() -> ChatOpenAI | None:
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
    return "\n\n".join(text for _, text in _summary_parts(message))


def _stream_chat_model(
    model: Runnable[LanguageModelInput, BaseMessage], messages: Sequence[BaseMessage], publish: PublishProgress,
) -> BaseMessage | None:
    merged: AIMessageChunk | None = None
    previous_part = None
    answer = _VisibleAnswer()
    for chunk in model.stream(messages):
        for part, text in _summary_parts(chunk):
            separator = "\n\n" if previous_part is not None and previous_part != part else ""
            publish(TextDelta(type="reasoning_delta", text=separator + text))
            previous_part = part
        if text := answer.feed(chunk.text):
            publish(TextDelta(type="answer_delta", text=text))
        if not isinstance(chunk, AIMessageChunk):
            # LangChain may fall back to a complete message.
            if text := answer.finish():
                publish(TextDelta(type="answer_delta", text=text))
            return chunk
        merged = chunk if merged is None else merged + chunk
    if text := answer.finish():
        publish(TextDelta(type="answer_delta", text=text))
    return message_chunk_to_message(merged) if merged is not None else None


def invoke_chat_model(
    model: Runnable[LanguageModelInput, BaseMessage], messages: Sequence[BaseMessage],
    publish: PublishProgress | None = None,
) -> AIMessage:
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
