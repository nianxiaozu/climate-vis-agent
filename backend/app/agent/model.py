"""配置 LangChain 的聊天模型并转换上游错误。"""

from collections.abc import Sequence
from os import getenv

from dotenv import dotenv_values
from langchain.messages import AIMessage
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import BaseMessage
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from openai import APITimeoutError, Omit, OpenAIError
from pydantic import SecretStr

from app.core.config import BACKEND_DIR


class ModelError(Exception):
    """上游模型无法完成本轮请求。"""


class ModelTimeout(ModelError):
    """等待上游模型响应超时。"""


def create_chat_model() -> ChatOpenAI | None:
    local_config = dotenv_values(BACKEND_DIR.parent / ".env")
    model_name = getenv("LLM_MODEL_NAME", local_config.get("LLM_MODEL_NAME") or "").strip()
    base_url = getenv("LLM_BASE_URL", local_config.get("LLM_BASE_URL") or "").strip()
    api_key = getenv("LLM_API_KEY", local_config.get("LLM_API_KEY") or "").strip()
    if not model_name or not (base_url or api_key):
        return None

    # OpenAI SDK 要求显式省略认证头才能访问无密钥的兼容服务。
    request_options = {} if api_key else {"extra_headers": {"Authorization": Omit()}}
    return ChatOpenAI(
        model=model_name,
        base_url=base_url or "https://api.openai.com/v1",
        api_key=SecretStr(api_key) if api_key else lambda: "",
        model_kwargs=request_options,
        use_responses_api=False,
        http_socket_options=(),
        timeout=60,
        max_retries=3,
    )


def invoke_chat_model(
    model: Runnable[LanguageModelInput, BaseMessage], messages: Sequence[BaseMessage]
) -> AIMessage:
    try:
        reply = model.invoke(messages)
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
    model = create_chat_model()
    response = invoke_chat_model(model, ["Hello, how are you?"])
    print(response)