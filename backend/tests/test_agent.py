"""在 HTTP 传输边界模拟模型，执行真实的数据工具。"""

import json
import sqlite3
from collections import deque
from functools import partial
from threading import Event
from uuid import UUID, uuid4

import httpx2
import numpy as np
import pytest
import xarray as xr
from fastapi import WebSocketDisconnect
from langchain_openai import ChatOpenAI

from app.agent import model
from app.agent.runner import MAX_TOOL_CALLS
from app.services.conversation_store import ConversationStore
from app.services.dataset_store import DatasetStore


CHAT = "/api/v1/agent/chat"
SOCKET = "/api/v1/agent/ws"
CONVERSATIONS = "/api/v1/agent/conversations"


@pytest.fixture
def dataset_id(store: DatasetStore) -> str:
    """
    生成含 32 年周期信号的数据集并返回其 ID。

    以 2000 年起、间隔 2 年、共 256 个点的年份坐标构造 32 年周期的正弦信号，
    时间坐标带 units=year 属性，保存为 signal.nc 后返回 dataset_id，
    供需要真实数据与周期分析结果的测试复用。

    Args:
        store (DatasetStore): 指向临时目录的数据集存储夹具。

    Returns:
        str: 派生数据集 signal.nc 的数据集 ID。
    """
    year = 2000 + np.arange(256) * 2
    signal = np.sin(2 * np.pi * (year - year[0]) / 32)
    data = xr.Dataset(
        {"signal": ("year", signal)},
        coords={"year": ("year", year, {"units": "year"})},
    )
    return store.save_derived_dataset(data, "signal.nc").dataset_id


@pytest.fixture
def agent_client(monkeypatch, request):
    """
    在 HTTP 传输边界模拟模型并返回可编排回复的客户端夹具。

    设置 LLM_MODEL_NAME、LLM_BASE_URL、LLM_API_KEY 等环境变量，并用
    httpx2.MockTransport 替换 model.ChatOpenAI 的 http_client，使请求被 complete
    拦截、按 replies 队列逐个返回预置回复；产出 (客户端、回复队列、请求记录列表)，
    测试可用 replies 注入模型回复，用 requests 断言请求内容。request.param 为真时
    （间接参数化）把 API key 置空，用于验证兼容端点无需密钥的场景。

    Args:
        monkeypatch (pytest.MonkeyPatch): 设置环境变量并替换 model.ChatOpenAI 的夹具。
        request (pytest.FixtureRequest): 提供间接参数 param 与 getfixturevalue 的 fixture 请求对象。

    Returns:
        tuple: 产出 (client 测试客户端、replies 模拟回复队列、requests 请求负载列表) 三元组。
    """
    api_key = "" if getattr(request, "param", False) else "mock-key"
    monkeypatch.setenv("LLM_MODEL_NAME", "test-model")
    monkeypatch.setenv("LLM_BASE_URL", "https://model.example/v1/")
    monkeypatch.setenv("LLM_API_KEY", api_key)
    monkeypatch.setenv("LLM_REASONING_SUMMARY", "")
    replies = deque()
    requests = []

    def complete(outbound: httpx2.Request) -> httpx2.Response:
        """
        校验并记录出站模型请求，再按预置队列生成模拟响应。

        作为 MockTransport 的处理器，逐项断言请求 URL、POST 方法、Authorization 头
        （无密钥时应为 None）、read 超时 60 秒与模型名 test-model，并把请求负载追加到
        requests；随后从 replies 左端取出一条回复，支持异常对象（直接抛出以模拟上游
        故障）、可调用对象（依据负载动态生成回复）、httpx2.Response（直接返回，如 SSE 流）
        以及普通字典（包装成标准 chat.completion 响应，按是否含 tool_calls 设置
        finish_reason）。副作用是消费 replies 队列并累积 requests。

        Args:
            outbound (httpx2.Request): ChatOpenAI 经模拟传输发出的出站 HTTP 请求。

        Returns:
            httpx2.Response: 依据预置回复构造或返回的模拟模型响应。
        """
        assert str(outbound.url) == "https://model.example/v1/chat/completions"
        assert outbound.method == "POST"
        assert outbound.headers.get("Authorization") == (f"Bearer {api_key}" if api_key else None)
        assert outbound.extensions["timeout"]["read"] == 60
        payload = json.loads(outbound.content)
        assert payload["model"] == "test-model"
        requests.append(payload)
        reply = replies.popleft()
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            reply = reply(payload)
        if isinstance(reply, httpx2.Response):
            return reply
        return httpx2.Response(200, json={
            "id": "mock-completion",
            "model": "test-model",
            "object": "chat.completion",
            "created": 0,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", **reply},
                "finish_reason": "tool_calls" if reply.get("tool_calls") else "stop",
            }],
        })

    with httpx2.Client(transport=httpx2.MockTransport(complete)) as transport:
        monkeypatch.setattr(model, "ChatOpenAI", partial(ChatOpenAI, http_client=transport))
        yield request.getfixturevalue("client"), replies, requests


def tool_call(call_id: str, name: str, arguments: str = "{}") -> dict:
    """
    构造一条 OpenAI 格式的工具调用字典。

    把 id、工具名与 JSON 字符串形式的参数组装成 {"type": "function", ...} 结构，
    作为预置模型回复中的 tool_calls 条目，便于测试快速声明要执行的工具。

    Args:
        call_id (str): 工具调用 ID，用于匹配回填的工具结果消息。
        name (str): 工具函数名。
        arguments (str): JSON 字符串形式的工具参数，默认 "{}"。

    Returns:
        dict: 含 id、type、function（name 与 arguments）的 tool_call 字典。
    """
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


def chat_input(dataset_id: str, *, time_dimension: bool = True) -> dict:
    """
    构造聊天接口的典型请求体。

    固定提示语 "先检查当前数据，再识别周期。" 与 signal 变量的选择，把 dataset_id
    放进 context；time_dimension 为 False 时省略 time=year 的维度映射，
    用于验证缺少时间角色时的报错路径。

    Args:
        dataset_id (str): 目标数据集 ID，写入 context.dataset_id。
        time_dimension (bool): 是否在 selection.dimensions 中声明 time=year，默认 True；仅关键字传入。

    Returns:
        dict: 可直接作为 POST /api/v1/agent/chat 的 JSON 请求体。
    """
    return {
        "message": "先检查当前数据，再识别周期。",
        "context": {
            "dataset_id": dataset_id,
            "selection": {"variable": "signal", "dimensions": {"time": "year"} if time_dimension else {}},
        },
    }


class ChatChunks(httpx2.SyncByteStream):
    def __init__(self, deltas, finish="stop", pause_after=None):
        """
        保存流式响应的增量序列与控制参数。

        记录要逐个发送的 delta 列表、末尾块的 finish_reason，以及可选的暂停控制
        pause_after（形如 (块索引, threading.Event)），供 __iter__ 在指定块之后
        等待客户端确认已收到实时增量。

        Args:
            deltas (list): 按顺序发送的增量消息字典列表。
            finish (str): 最后一个数据块的 finish_reason，默认 "stop"，工具调用轮用 "tool_calls"。
            pause_after (tuple): 可选的 (块索引, Event) 二元组，默认 None。

        Returns:
            None: 无返回值。
        """
        self.deltas = deltas
        self.finish = finish
        self.pause_after = pause_after

    def __iter__(self):
        """
        生成符合 SSE 格式的 chat.completion.chunk 字节流。

        作为 httpx2.SyncByteStream 的迭代实现，把每个 delta 包装成带 model、choices
        与 finish_reason 的数据块并编码为以 "data: " 开头、以两个换行结尾的字节行；
        末尾额外补一个空 delta 块承载 finish_reason，再产出 b"data: [DONE]" 结束标记。
        若设置 pause_after，
        会在指定块之后最多等待 Event 5 秒，断言客户端在流结束前已收到实时增量。

        Args:
            无。

        Returns:
            Iterator[bytes]: 依次产出编码后的 SSE 数据块字节串。
        """
        for index, delta in enumerate([*self.deltas, {}]):
            payload = {
                "id": "stream-completion", "model": "test-model", "object": "chat.completion.chunk", "created": 0,
                "choices": [{"index": 0, "delta": delta, "finish_reason": self.finish if index == len(self.deltas) else None}],
            }
            yield f"data: {json.dumps(payload)}\n\n".encode()
            if self.pause_after and index == self.pause_after[0]:
                assert self.pause_after[1].wait(5), "The client did not receive a live model delta."
        yield b"data: [DONE]\n\n"


def stream_reply(deltas, *, finish="stop", pause_after=None):
    """
    构造以 ChatChunks 为响应体的 SSE 流式模拟回复。

    返回内容类型为 text/event-stream 的 200 响应，供 agent_client 的
    MockTransport 作为一条预置回复交给 ChatOpenAI；可指定结束原因和暂停控制，
    以模拟流式回答并校验客户端接收的实时性。

    Args:
        deltas (list): 增量消息字典列表。
        finish (str): 流结束原因，默认 "stop"，含工具调用时传 "tool_calls"。
        pause_after (tuple): 可选的 (块索引, Event) 暂停控制二元组，默认 None。

    Returns:
        httpx2.Response: 以 ChatChunks 为 stream 的 SSE 流式模拟响应。
    """
    return httpx2.Response(200, headers={"content-type": "text/event-stream"},
                           stream=ChatChunks(deltas, finish, pause_after))


def test_websocket_streams_while_model_and_tool_are_running(agent_client, dataset_id, store, monkeypatch, tmp_path):
    """
    验证 WebSocket 在模型与工具运行期间实时推送增量事件并持久化回合。

    用两个 Event 分别阻塞 get_metadata 工具与第二段流式回答，按序断言 model_started、
    answer_delta（隐藏的 <think> 内容被剥离）、tool_started、tool_finished、completed
    等事件，检查答案、reasoning_summary 为 None 与时间线，并核对会话轮次历史；
    再发起第二轮对话确认流式回复。最后断言所有模型请求均为 stream 模式、工具结果以
    tool_call_id 消息回填，并重新打开 ConversationStore 验证 sqlite 中的持久化响应。
    前置条件是 agent_client 提供模拟模型与客户端、dataset_id 提供 signal.nc 数据集。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        dataset_id (str): signal.nc 数据集 ID。
        store (DatasetStore): 临时目录数据集存储，用于替换 get_metadata 插入阻塞点。
        monkeypatch (pytest.MonkeyPatch): 把 store.get_metadata 替换为 delayed_metadata。
        tmp_path (Path): 临时目录，用于重新打开 history.sqlite3 校验历史落库。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    allow_tool = Event()
    allow_answer = Event()
    read_metadata = store.get_metadata

    def delayed_metadata(identifier):
        """
        阻塞元数据读取直到客户端观察到工具启动事件。

        作为 store.get_metadata 的 monkeypatch 替身，先等待 allow_tool 事件
        （最多 5 秒），断言客户端已收到 tool_started，再调用原始的
        read_metadata 返回结果，以此保证 WebSocket 推送与工具执行并发可见。

        Args:
            identifier (str): 要读取元数据的数据集 ID，与原始 get_metadata 参数一致。

        Returns:
            DatasetMetadata: 原始 store.get_metadata 返回的数据集元数据。
        """
        assert allow_tool.wait(5), "The client did not receive tool_started during execution."
        return read_metadata(identifier)

    monkeypatch.setattr(store, "get_metadata", delayed_metadata)
    replies.extend([
        stream_reply([
            {"role": "assistant", "content": "<think>hidden sample</think>先检查坐标。",
             "tool_calls": [{"index": 0, **tool_call("inspect-live", "inspect_dataset", "{")}]},
            {"tool_calls": [{"index": 0, "function": {"arguments": "}"}}]},
        ], finish="tool_calls"),
        stream_reply([
            {"role": "assistant", "content": "<th"},
            {"content": "ink>hidden sample</thi"},
            {"content": "nk>已检查"},
            {"content": "数据。"},
        ], pause_after=(2, allow_answer)),
        stream_reply([{"role": "assistant", "content": "下一轮回复。"}]),
    ])
    conversation = str(uuid4())

    with client.websocket_connect(SOCKET, headers={"origin": "http://testserver"}) as socket:
        socket.send_json({"type": "chat", "request": {
            **chat_input(dataset_id), "conversation_id": conversation, "create_conversation": True,
        }})
        assert socket.receive_json() == {"type": "model_started"}
        assert socket.receive_json() == {"type": "answer_delta", "text": "先检查坐标。"}
        started = socket.receive_json()
        assert started["type"] == "tool_started"
        assert started["call"]["id"] == "inspect-live"
        allow_tool.set()
        finished = socket.receive_json()
        assert finished["type"] == "tool_finished"
        assert finished["result"]["data"]["filename"] == "signal.nc"
        assert socket.receive_json()["type"] == "model_started"
        assert socket.receive_json() == {"type": "answer_delta", "text": "已检查"}
        allow_answer.set()
        assert socket.receive_json() == {"type": "answer_delta", "text": "数据。"}
        completed = socket.receive_json()
        assert completed["type"] == "completed"
        result = completed["response"]
        assert result["answer"] == "已检查数据。"
        assert result["reasoning_summary"] is None
        assert result["timeline"] == [
            {"type": "reply", "text": "先检查坐标。"}, {"type": "tool", "id": "inspect-live"},
        ]
        history = client.get(f"{CONVERSATIONS}/{conversation}/turns").json()
        assert history["turns"][0]["response"] == result

        socket.send_json({"type": "chat", "request": {"message": "继续", "conversation_id": conversation}})
        assert socket.receive_json()["type"] == "model_started"
        assert socket.receive_json()["text"] == "下一轮回复。"
        assert socket.receive_json()["type"] == "completed"

    assert all(request["stream"] is True for request in requests)
    assert requests[1]["messages"][-1]["tool_call_id"] == "inspect-live"
    reopened = ConversationStore(tmp_path / "history.sqlite3")
    reopened.initialize()
    first = reopened.history(UUID(conversation), limit=30, before=None).turns[0].response
    assert first is not None and first.model_dump(mode="json") == result


def test_websocket_rejects_cross_origin_and_invalid_messages(client):
    """
    验证 WebSocket 拒绝跨源连接并正确报错非法消息。

    以 origin https://other.example 连接时断言抛出 WebSocketDisconnect 且关闭码为
    1008；随后在正常连接里分别发送非法 JSON 文本与不支持的二进制消息，断言服务端
    返回 status 422 与 error.code VALIDATION_ERROR，而不是断开连接。

    Args:
        client (TestClient): 使用临时会话数据库与依赖覆盖的测试客户端夹具。

    Returns:
        None: 无返回值。
    """
    with pytest.raises(WebSocketDisconnect) as denied, client.websocket_connect(
        SOCKET, headers={"origin": "https://other.example"},
    ):
        pytest.fail("A cross-origin connection was accepted")
    assert denied.value.code == 1008

    with client.websocket_connect(SOCKET) as socket:
        socket.send_text("invalid json")
        assert socket.receive_json()["status"] == 422
        socket.send_bytes(b"unsupported binary message")
        assert socket.receive_json()["error"]["code"] == "VALIDATION_ERROR"


def test_websocket_streams_and_saves_only_public_reasoning_summary(monkeypatch, request):
    """
    验证推理摘要流式推送且落库内容不泄漏加密推理数据。

    把 LLM_REASONING_SUMMARY 设为 auto，用模拟的 /v1/responses SSE 事件（含
    encrypted_content 为 opaque-test-data 的推理项、两段摘要增量与一段回答文本）
    驱动 WebSocket 会话，断言依次收到 model_started、两段 reasoning_delta、
    answer_delta，completed 响应不含 opaque-test-data；
    最后核对会话历史中的响应与 completed 一致，且 reasoning_summary 恰为
    "先核对时间单位。"。

    Args:
        monkeypatch (pytest.MonkeyPatch): 设置模型环境变量并替换 model.ChatOpenAI。
        request (pytest.FixtureRequest): 用于按需获取 client 夹具的请求对象。

    Returns:
        None: 无返回值。
    """
    monkeypatch.setenv("LLM_MODEL_NAME", "test-model")
    monkeypatch.setenv("LLM_BASE_URL", "https://model.example/v1/")
    monkeypatch.setenv("LLM_API_KEY", "mock-key")
    monkeypatch.setenv("LLM_REASONING_SUMMARY", "auto")

    def respond(outbound):
        """
        生成模拟 Responses API 的推理摘要流式响应。

        断言出站请求路径为 /v1/responses、payload 中 stream 为 True 且 reasoning
        配置为 {"summary": "auto"}，然后把 4 个 SSE 事件（推理项 added、两段
        reasoning_summary_text.delta、一段 output_text.delta）逐个补上
        sequence_number 并拼成 text/event-stream 响应体；加密推理内容仅存在于
        传输层，供测试验证服务端只暴露公开摘要。

        Args:
            outbound (httpx2.Request): ChatOpenAI 发往 /v1/responses 的出站请求。

        Returns:
            httpx2.Response: 含 SSE 事件序列的模拟流式响应。
        """
        assert outbound.url.path == "/v1/responses"
        payload = json.loads(outbound.content)
        assert payload["stream"] is True and payload["reasoning"] == {"summary": "auto"}
        events = [
            {"type": "response.output_item.added", "output_index": 0, "item": {
                "id": "rs_demo", "type": "reasoning", "summary": [], "encrypted_content": "opaque-test-data",
            }},
            {"type": "response.reasoning_summary_text.delta", "output_index": 0, "item_id": "rs_demo",
             "summary_index": 0, "delta": "先核对"},
            {"type": "response.reasoning_summary_text.delta", "output_index": 0, "item_id": "rs_demo",
             "summary_index": 0, "delta": "时间单位。"},
            {"type": "response.output_text.delta", "output_index": 1, "content_index": 0,
             "item_id": "msg_demo", "delta": "时间单位为年。", "logprobs": []},
        ]
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content="".join(
            f"data: {json.dumps({**event, 'sequence_number': number})}\n\n" for number, event in enumerate(events)
        ).encode())

    with httpx2.Client(transport=httpx2.MockTransport(respond)) as transport:
        monkeypatch.setattr(model, "ChatOpenAI", partial(ChatOpenAI, http_client=transport))
        client = request.getfixturevalue("client")
        conversation = str(uuid4())
        with client.websocket_connect(SOCKET) as socket:
            socket.send_json({"type": "chat", "request": {
                "message": "说明时间单位", "conversation_id": conversation, "create_conversation": True,
            }})
            assert socket.receive_json()["type"] == "model_started"
            assert socket.receive_json() == {"type": "reasoning_delta", "text": "先核对"}
            assert socket.receive_json() == {"type": "reasoning_delta", "text": "时间单位。"}
            assert socket.receive_json() == {"type": "answer_delta", "text": "时间单位为年。"}
            completed = socket.receive_json()
            assert "opaque-test-data" not in json.dumps(completed)
        history = client.get(f"{CONVERSATIONS}/{conversation}/turns").json()
        assert completed["response"] == history["turns"][0]["response"]
        assert completed["response"]["reasoning_summary"] == "先核对时间单位。"


def test_chat_inspects_and_identifies_period_through_real_services(agent_client, dataset_id):
    """
    验证聊天接口串联真实的数据检查与周期识别服务。

    让模型依次调用 inspect_dataset 与 identify_period（period_range [20, 80]），
    断言响应状态 completed、答案、工具调用记录无错误、参数被规范化为 [20.0, 80.0]，
    以及约 32 年周期、时间单位 year、显著性为真等结果字段；再检查三轮模型请求中的
    工具 schema、各工具参数属性、工具调用/结果消息回填与 dataset_id 不泄漏；
    最后直接调用工作台周期分析接口，确认代理结果未命中缓存而直接调用命中缓存。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        dataset_id (str): 含 32 年周期信号的 signal.nc 数据集 ID。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    inspect = tool_call("inspect-1", "inspect_dataset")
    identify = tool_call("period-1", "identify_period", '{"period_range": [20, 80]}')
    replies.extend([
        {"content": None, "tool_calls": [inspect]},
        {"content": None, "tool_calls": [identify]},
        {"content": "检测到约 32 年的显著周期。"},
    ])
    payload = chat_input(dataset_id)

    response = client.post(CHAT, json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["answer"] == "检测到约 32 年的显著周期。"
    assert [record["id"] for record in body["tool_calls"]] == ["inspect-1", "period-1"]
    assert all(record["error"] is None and record["duration_ms"] >= 0 for record in body["tool_calls"])
    assert body["tool_calls"][1]["arguments"]["period_range"] == [20.0, 80.0]
    inspection, result = body["results"]
    assert inspection["data"]["variables"][0]["name"] == "signal"
    assert inspection["data"]["coordinates"][0]["units"] == "year"
    assert result["tool_call_id"] == "period-1"
    assert result["dataset_id"] == dataset_id
    assert result["data"]["period"] == pytest.approx(32, abs=1)
    assert result["data"]["time_unit"] == "year"
    assert result["data"]["significance"]["significant"] is True

    first, second, third = requests
    schemas = {entry["function"]["name"]: entry["function"]["parameters"] for entry in first["tools"]}
    assert set(schemas) == {
        "inspect_dataset", "identify_period", "plot_time_series", "plot_spatial_field",
        "summarize_series", "power_spectrum", "wavelet_analysis", "emd_decomposition",
        "preview_preprocessing", "spatial_analysis",
    }
    assert set(schemas["spatial_analysis"]["properties"]["method"]["enum"]) == {
        "eof", "trend", "linear-regression", "theil-sen", "correlation",
        "lag-correlation", "pattern-correlation", "skewness", "kurtosis",
    }
    assert set(schemas["summarize_series"]["properties"]) == {"bins", "quantiles", "input_result_id", "reduce_dims"}
    assert schemas["inspect_dataset"]["properties"] == {}
    assert set(schemas["identify_period"]["properties"]) == {
        "method", "period_range", "significance_level", "input_result_id", "reduce_dims",
    }
    emd_properties = schemas["emd_decomposition"]["properties"]
    assert emd_properties["method"]["enum"] == ["emd", "eemd"]
    assert set(emd_properties) == {
        "method", "missing", "time_step", "spline_kind", "max_imf", "trials", "separate_trends", "noise_width",
        "noise_seed", "input_result_id", "reduce_dims",
    }
    assert set(schemas["plot_time_series"]["properties"]) == {"variable"}
    assert set(schemas["plot_spatial_field"]["properties"]) == {"variable"}
    assert dataset_id not in first["messages"][1]["content"]
    assert second["messages"][-2]["tool_calls"] == [inspect]
    assert second["messages"][-1]["tool_call_id"] == "inspect-1"
    assert json.loads(second["messages"][-1]["content"]) == inspection["data"]
    period_call = third["messages"][-2]["tool_calls"][0]
    assert period_call["id"] == "period-1"
    assert period_call["function"]["name"] == "identify_period"
    assert json.loads(period_call["function"]["arguments"]) == {"period_range": [20, 80]}
    assert third["messages"][-1]["tool_call_id"] == "period-1"
    assert json.loads(third["messages"][-1]["content"])["period"] == result["data"]["period"]

    direct = client.post(
        f"/api/v1/datasets/{dataset_id}/analysis/period",
        json={"selection": payload["context"]["selection"], "period_range": [20, 80]},
    )
    assert direct.status_code == 200, direct.text
    assert result["data"]["cache_hit"] is False
    assert direct.json() == {**result["data"], "cache_hit": True}


def test_chat_streams_summary_and_reuses_it_in_history(agent_client, dataset_id):
    """
    验证描述统计结果流式返回、精简回填模型并在历史中复用。

    让模型流式调用 summarize_series（bins=8、quantiles=[0.25, 0.5]）后给出回答，
    断言 WebSocket 的 tool_started / tool_finished / model_started / answer_delta /
    completed 事件以及结果含 8 个直方图分箱；再检查工作台 summary 接口命中同一
    缓存、回填模型的摘要保留 valid_count/quantiles/histogram_bins 而不含 histogram
    明细、会话历史保存原始结果，以及后续提问把该摘要作为 historical_results 注入上下文。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        dataset_id (str): signal.nc 数据集 ID，提供 256 个有效样本。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    options = {"bins": 8, "quantiles": [0.25, 0.5]}
    replies.extend([
        stream_reply([{"role": "assistant", "tool_calls": [{
            "index": 0, **tool_call("summary", "summarize_series", json.dumps(options)),
        }]}], finish="tool_calls"),
        stream_reply([{"role": "assistant", "content": "已计算原始序列的描述统计。"}]),
        {"content": "上一轮的有效样本数为 256。"},
    ])
    conversation = str(uuid4())
    payload = {**chat_input(dataset_id), "message": "计算描述统计并画直方图。", "conversation_id": conversation}

    with client.websocket_connect(SOCKET) as socket:
        socket.send_json({"type": "chat", "request": {**payload, "create_conversation": True}})
        assert socket.receive_json()["type"] == "model_started"
        assert socket.receive_json()["type"] == "tool_started"
        finished = socket.receive_json()
        assert finished["type"] == "tool_finished"
        assert finished["call"]["error"] is None
        result = finished["result"]
        assert result["tool"] == "summarize_series"
        assert len(result["data"]["histogram"]["counts"]) == 8
        assert socket.receive_json()["type"] == "model_started"
        assert socket.receive_json()["type"] == "answer_delta"
        assert socket.receive_json()["response"]["results"] == [result]

    direct = client.post(
        f"/api/v1/datasets/{dataset_id}/analysis/summary",
        json={"selection": payload["context"]["selection"], **options},
    )
    assert direct.status_code == 200, direct.text
    assert direct.json() == {**result["data"], "cache_hit": True}
    model_summary = json.loads(requests[1]["messages"][-1]["content"])
    assert model_summary["valid_count"] == 256
    assert model_summary["quantiles"] == result["data"]["quantiles"]
    assert model_summary["histogram_bins"] == 8
    assert "histogram" not in model_summary
    history = client.get(f"{CONVERSATIONS}/{conversation}/turns").json()
    assert history["turns"][0]["response"]["results"] == [result]
    followup = client.post(CHAT, json={**payload, "message": "有效样本有多少？"})
    assert followup.status_code == 200, followup.text
    assert json.loads(requests[2]["messages"][-3]["content"])["historical_results"] == [model_summary]


@pytest.mark.parametrize("options, first_component", [
    ({"method": "emd", "spline_kind": "linear", "max_imf": 1}, "imf0"),
    ({"method": "eemd", "trials": 8, "noise_seed": 0, "separate_trends": True, "max_imf": 1}, "eimf0"),
])
def test_chat_streams_emd_decomposition_with_variance_and_preserves_history(
    agent_client, dataset_id, options, first_component,
):
    """流式结果和历史保留完整分解，模型只收到方差贡献等摘要。"""
    client, replies, requests = agent_client
    call = tool_call("decomposition", "emd_decomposition", json.dumps(options))
    replies.extend([
        stream_reply([{"role": "assistant", "tool_calls": [{"index": 0, **call}]}], finish="tool_calls"),
        stream_reply([{"role": "assistant", "content": "已计算分解和方差贡献。"}]),
        {"content": "可以查看上一轮的方差贡献。"},
    ])
    conversation = str(uuid4())
    payload = {
        **chat_input(dataset_id), "message": f"做 {options['method'].upper()} 分解。",
        "conversation_id": conversation,
    }
    with client.websocket_connect(SOCKET) as socket:
        socket.send_json({"type": "chat", "request": {**payload, "create_conversation": True}})
        assert socket.receive_json()["type"] == "model_started"
        assert socket.receive_json()["type"] == "tool_started"
        finished = socket.receive_json()
        assert finished["type"] == "tool_finished"
        assert finished["call"]["error"] is None
        assert socket.receive_json()["type"] == "model_started"
        assert socket.receive_json()["type"] == "answer_delta"
        assert socket.receive_json()["response"]["results"] == [finished["result"]]

    result = finished["result"]
    assert result["tool"] == "emd_decomposition"
    data = result["data"]
    assert data["method"] == options["method"]
    assert len(data["components"][first_component]) == len(data["input"]) == data["sample_count"]
    assert data["variance_contributions"][first_component]["normalized_ratio"] > 0
    if options["method"] == "eemd":
        assert list(data["components"]) == ["eimf0", "trend"]

    direct = client.post(
        f"/api/v1/datasets/{dataset_id}/analysis/emd",
        json={"selection": payload["context"]["selection"], **options},
    )
    assert direct.status_code == 200, direct.text
    assert direct.json() == {**data, "cache_hit": True}
    model_summary = json.loads(requests[1]["messages"][-1]["content"])
    assert model_summary["variance_contributions"] == data["variance_contributions"]
    assert not {"components", "time", "input"}.intersection(model_summary)

    history = client.get(f"{CONVERSATIONS}/{conversation}/turns").json()
    assert history["turns"][0]["response"]["results"] == [result]
    followup = client.post(CHAT, json={**payload, "message": "解释上一轮的方差贡献。"})
    assert followup.status_code == 200, followup.text
    assert json.loads(requests[2]["messages"][-3]["content"])["historical_results"] == [model_summary]


@pytest.fixture
def spatial_dataset(store):
    """
    生成含空间场与参考序列的格点数据集夹具。

    构造 20 年、2×2 经纬格点的 spatial.nc：temperature 由周期为 5 的 index 序列
    平铺并按不同倍率组合成 4 个格点场（单位 K），另含同文件的 index 序列与
    2×2 pattern 变量；保存后返回 (数据集 ID、年份坐标数组、index 序列)，
    供空间分析测试复用时间范围与数值断言。

    Args:
        store (DatasetStore): 指向临时目录的数据集存储夹具。

    Returns:
        tuple: (spatial.nc 的数据集 ID、年份坐标数组、index 序列数组) 三元组。
    """
    time = np.arange(2000, 2020)
    index = np.array([0., 2., 1., 4., -1.])
    index = np.tile(index, 4)
    field = np.stack([index, 2 * index, -index, index + 3], axis=1).reshape(-1, 2, 2)
    dataset = xr.Dataset(
        {
            "temperature": (("year", "latitude", "longitude"), field, {"units": "K"}),
            "index": ("year", index),
            "pattern": (("latitude", "longitude"), [[1., 2.], [3., 4.]]),
        },
        coords={"year": time, "latitude": [10, 20], "longitude": [100, 110]},
    )
    return store.save_derived_dataset(dataset, "spatial.nc").dataset_id, time, index


def test_spatial_analysis_streams_eof_and_preserves_history(agent_client, spatial_dataset):
    """
    验证 EOF 空间分析流式执行、精简摘要回填与历史保存。

    以 2003–2017 的时间范围调用 spatial_analysis 的 eof 方法（modes=1），
    断言 tool_finished 结果含 15 个时间点与系数、completed 的 results 与之一致；
    再确认工作台 spatial 接口命中同一缓存、回填模型的摘要中 explained_variance_ratio
    约为 1 且剥离 coefficients/values 等大字段、会话历史保存完整结果，
    并在后续提问时把该摘要作为 historical_results 复用。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        spatial_dataset (tuple): (数据集 ID、年份坐标数组、index 序列) 夹具。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    dataset_id, time, _ = spatial_dataset
    conversation = str(uuid4())
    selection = {
        "variable": "temperature", "dimensions": {"time": "year", "lat": "latitude", "lon": "longitude"},
        "time_range": [2003, 2017],
    }
    payload = {
        "message": "给出当前所选时段的第一个 EOF 模态", "conversation_id": conversation,
        "context": {"dataset_id": dataset_id, "selection": selection},
    }
    options = {"method": "eof", "modes": 1}
    replies.extend([
        stream_reply([{"role": "assistant", "tool_calls": [{
            "index": 0, **tool_call("eof", "spatial_analysis", json.dumps(options)),
        }]}], finish="tool_calls"),
        stream_reply([{"role": "assistant", "content": "已计算 EOF。"}]),
        {"content": "第一模态解释了全部方差。"},
    ])
    with client.websocket_connect(SOCKET) as socket:
        socket.send_json({"type": "chat", "request": {**payload, "create_conversation": True}})
        assert socket.receive_json()["type"] == "model_started"
        assert socket.receive_json()["type"] == "tool_started"
        finished = socket.receive_json()
        assert finished["type"] == "tool_finished"
        assert finished["call"]["error"] is None
        result = finished["result"]
        assert result["data"]["time"] == time[3:18].tolist()
        assert result["data"]["layers"][0]["coefficients"]
        assert socket.receive_json()["type"] == "model_started"
        assert socket.receive_json()["type"] == "answer_delta"
        assert socket.receive_json()["response"]["results"] == [result]

    direct = client.post(f"/api/v1/datasets/{dataset_id}/analysis/spatial", json={**options, "selection": selection})
    assert direct.status_code == 200, direct.text
    assert direct.json() == {**result["data"], "cache_hit": True}
    summary = json.loads(requests[1]["messages"][-1]["content"])
    assert summary["layers"][0]["explained_variance_ratio"] == pytest.approx(1)
    assert "coefficients" not in summary["layers"][0] and "values" not in summary["layers"][0]
    assert client.get(f"{CONVERSATIONS}/{conversation}/turns").json()["turns"][0]["response"]["results"] == [result]
    followup = client.post(CHAT, json={**payload, "message": "第一模态解释的方差是多少？"})
    assert followup.status_code == 200, followup.text
    assert json.loads(requests[-1]["messages"][-3]["content"])["historical_results"] == [summary]


def test_spatial_analysis_uses_cross_file_context_and_same_file_reference(agent_client, spatial_dataset, store):
    """
    验证空间分析的跨文件引用、同文件引用与模式比较。

    额外保存 predictor.nc 作为参考数据集，让模型尝试三种调用：按文件名
    reference_dataset 的滞后相关、同文件 index 变量的线性回归、同变量不同时间段的
    pattern-correlation。先断言未把参考数据集放入 context 时返回
    REFERENCE_DATASET_NOT_IN_CONTEXT，补齐 context 后再检查时间切片、相关系数为 1、
    reference 元信息与 time_range；最后确认模型上下文只暴露文件名而不泄漏 dataset_id。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        spatial_dataset (tuple): (数据集 ID、年份坐标数组、index 序列) 夹具。
        store (DatasetStore): 用于额外保存 predictor.nc 参考数据集。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    dataset_id, time, index = spatial_dataset
    dataset = xr.Dataset({"predictor": ("age", index[::-1])}, coords={"age": time[::-1]})
    reference_id = store.save_derived_dataset(dataset, "predictor.nc").dataset_id
    reference_selection = {"variable": "predictor", "dimensions": {"time": "age"}, "time_range": [2002, 2017]}
    payload = {
        "message": "拿 predictor.nc 做滞后相关，同时用同文件 index 做回归。",
        "context": {"dataset_id": dataset_id, "selection": {"variable": "temperature", "dimensions": {}}},
    }
    lagged = tool_call("lag", "spatial_analysis", json.dumps({
        "method": "lag-correlation", "reference_dataset": "predictor.nc", "lags": [0, 1],
    }))
    regression = tool_call("regression", "spatial_analysis", json.dumps({
        "method": "linear-regression", "reference": {"variable": "index", "time_range": [2005, 2010]},
    }))
    pattern = tool_call("pattern", "spatial_analysis", json.dumps({
        "method": "pattern-correlation",
        "target": {"variable": "temperature", "time_range": [2000, 2004]},
        "reference": {"variable": "temperature", "time_range": [2010, 2014]},
    }))
    replies.extend([
        {"tool_calls": [lagged]}, {"content": "请添加参考数据集。"},
        {"tool_calls": [lagged, regression, pattern]}, {"content": "已完成。"},
    ])
    blocked = client.post(CHAT, json=payload)
    assert blocked.status_code == 200, blocked.text
    assert blocked.json()["tool_calls"][0]["error"]["code"] == "REFERENCE_DATASET_NOT_IN_CONTEXT"
    payload["context"]["reference_datasets"] = [{"dataset_id": reference_id, "selection": reference_selection}]
    response = client.post(CHAT, json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert all(call["error"] is None for call in body["tool_calls"])
    cross_file, same_file, comparison = body["results"]
    assert cross_file["reference"] == {
        "dataset_id": reference_id, "selection": {**reference_selection, "spatial_range": None, "reduce_dims": None},
    }
    assert cross_file["reference_filename"] == "predictor.nc"
    assert cross_file["data"]["time"] == time[2:18].tolist()
    assert cross_file["data"]["layers"][0]["values"][0][0] == pytest.approx(1)
    assert same_file["data"]["time"] == time[5:11].tolist()
    assert same_file["reference"]["dataset_id"] == dataset_id
    assert same_file["data"]["layers"][0]["values"][0][1] == pytest.approx(2)
    assert comparison["data"]["pattern_correlation"] == pytest.approx(1)
    assert comparison["selection"]["time_range"] == [2000, 2004]
    assert comparison["reference"]["selection"]["time_range"] == [2010, 2014]
    model_context = json.loads(requests[2]["messages"][-1]["content"])
    assert model_context["reference_datasets"][0]["filename"] == "predictor.nc"
    assert reference_id not in requests[2]["messages"][-1]["content"]


def test_spatial_analysis_can_use_preprocessed_output(agent_client, spatial_dataset):
    """
    验证空间分析可把预处理预览结果作为链式输入。

    先让模型调用 preview_preprocessing 做标准化，再用可调用回复读取回填消息中的
    result_id 动态生成带 input_result_id 的 eof 空间分析调用；断言所有工具调用无错误、
    EOF 结果的 input_result_id 等于预览结果 ID，且系数单位随标准化变为预览结果
    的单位而不再是 K。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        spatial_dataset (tuple): (数据集 ID、年份坐标数组、index 序列) 夹具。

    Returns:
        None: 无返回值。
    """
    client, replies, _ = agent_client
    dataset_id, _, _ = spatial_dataset
    payload = {
        "message": "标准化之后执行 EOF",
        "context": {"dataset_id": dataset_id, "selection": {
            "variable": "temperature", "dimensions": {"time": "year", "lat": "latitude", "lon": "longitude"},
        }},
    }

    def use_preview(request):
        """
        依据预处理结果回填消息生成链式空间分析调用。

        作为 agent_client 的可调用预置回复，解析模型请求最后一条消息中的
        result_id，并据此构造 method=eof 且带 input_result_id 的
        spatial_analysis 工具调用，用于验证工具结果可以链式引用。

        Args:
            request (dict): 模拟传输记录的模型请求负载，含 messages 列表。

        Returns:
            dict: 含一条 spatial_analysis 工具调用的 assistant 回复字典。
        """
        preview = json.loads(request["messages"][-1]["content"])
        return {"tool_calls": [tool_call("chain", "spatial_analysis", json.dumps({
            "method": "eof", "input_result_id": preview["result_id"],
        }))]}

    replies.extend([
        {"tool_calls": [tool_call("preview", "preview_preprocessing", '{"operations":[{"op":"standardize"}]}')]},
        use_preview, {"content": "已完成。"},
    ])
    response = client.post(CHAT, json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert all(call["error"] is None for call in body["tool_calls"])
    preview, eof = body["results"]
    assert eof["input_result_id"] == preview["result_id"]
    assert eof["data"]["coefficient_units"] == preview["data"]["units"]
    assert eof["data"]["coefficient_units"] != "K"


def test_chat_reuses_workbench_analysis_and_preprocessing_services(agent_client, dataset_id):
    """
    验证功率谱、REDFIT、小波与预处理预览工具复用工作台服务。

    一次提交 4 个工具调用并断言响应 completed、无错误、结果字段与预览首值为 None；
    检查回填模型的 4 条摘要剔除了 freq/power/time/values/thresholds/coi 等大字段
    却保留约 32 的周期峰值，以及工具 schema 不暴露 runtime/dataset_id/selection
    内部参数；再逐一直接调用对应工作台路由确认 cache_hit 为 True，
    最后核对会话历史完整响应与后续提问的历史摘要注入。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        dataset_id (str): signal.nc 数据集 ID，含 32 年周期信号。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    conversation = str(uuid4())
    calls = [
        tool_call("spectrum", "power_spectrum", '{"period_range":[8,80]}'),
        tool_call("redfit", "power_spectrum", '{"method":"redfit","nsim":40}'),
        tool_call("wavelet", "wavelet_analysis", '{"period_range":[8,64]}'),
        tool_call("preview", "preview_preprocessing", '{"operations":[{"op":"detrend"},{"op":"smooth","window":3}]}'),
    ]
    replies.extend([
        {"tool_calls": calls},
        {"content": "已完成分析与预处理预览。"},
        {"content": "可在上一轮查看小波影响锥。"},
    ])
    payload = {
        **chat_input(dataset_id), "message": "计算功率谱、REDFIT、小波，并预览去趋势后做三点滑动平均",
        "conversation_id": conversation,
    }

    response = client.post(CHAT, json={**payload, "create_conversation": True})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert [call["error"] for call in body["tool_calls"]] == [None] * 4
    spectrum, redfit, wavelet, preview = body["results"]
    assert spectrum["period_range"] == [8, 80]
    assert redfit["data"]["method"] == "redfit"
    assert wavelet["period_range"] == [8, 64]
    assert all(step["params"]["dim"] == "year" for step in preview["data"]["operations"])
    assert preview["data"]["values"][0] is None

    summaries = [json.loads(item["content"]) for item in requests[1]["messages"][-4:]]
    assert summaries[0]["max_power_bin"]["period"] == pytest.approx(32)
    assert summaries[2]["max_global_power_scale"]["period"] == pytest.approx(32, rel=0.2)
    assert all(not {"freq", "power", "time", "values", "thresholds", "coi"} & item.keys() for item in summaries)
    schema = {entry["function"]["name"]: entry["function"]["parameters"] for entry in requests[0]["tools"]}
    for name in ("power_spectrum", "wavelet_analysis", "preview_preprocessing"):
        assert not {"runtime", "dataset_id", "selection"} & schema[name]["properties"].keys()

    selection = payload["context"]["selection"]
    base = f"/api/v1/datasets/{dataset_id}"
    pairs = [
        ("analysis/power-spectrum", {"selection": selection, "period_range": [8, 80]}, spectrum),
        ("analysis/power-spectrum", {"selection": selection, "method": "redfit", "nsim": 40}, redfit),
        ("analysis/wavelet", {"selection": selection, "period_range": [8, 64]}, wavelet),
        ("preprocess", {"selection": selection, "operations": preview["data"]["operations"]}, preview),
    ]
    for route, request, result in pairs:
        direct = client.post(f"{base}/{route}", json=request)
        assert direct.status_code == 200, direct.text
        assert result["data"]["cache_hit"] is False
        assert direct.json() == {**result["data"], "cache_hit": True}

    history = client.get(f"{CONVERSATIONS}/{conversation}/turns").json()
    assert history["turns"][0]["response"] == body
    assert client.post(CHAT, json={**payload, "message": "小波图在哪里？"}).status_code == 200
    assert json.loads(requests[2]["messages"][-3]["content"])["historical_results"] == summaries


def test_chat_can_chain_preprocessing_into_wavelet_and_compare_to_raw(agent_client, store):
    """
    验证预处理结果可链式接入小波分析并与原数据结果对比。

    构造 96 年、2 个纬度的双周期信号 signals.nc，先做四点滑动平均，再以
    input_result_id 把预览结果接入小波分析，同时执行原数据降维小波与描述统计；
    断言链式与原始结果的 reduce_dims 相同、缓存键不同、样本数相差 3，
    回填摘要的主周期分别约为 24 与 4。第二轮验证沿用上一轮预处理结果时命中缓存、
    不降维触发 ANALYSIS_REQUIRES_1D，并验证 EMD 使用同一预处理结果，
    而新会话引用该结果返回 INPUT_RESULT_NOT_FOUND。选择中的非格点时间端点
    用于验证链式分析不会对已切片的结果重新应用选择范围。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        store (DatasetStore): 用于保存 signals.nc 数据集。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    year = 2000 + np.arange(96)
    signal = 4 * np.sin(2 * np.pi * (year - 2000) / 4) + np.sin(2 * np.pi * (year - 2000) / 24)
    data = xr.Dataset(
        {"signal": (("year", "lat"), np.stack([signal, 2 * signal], axis=-1))},
        coords={"year": ("year", year, {"units": "year"}), "lat": [10, 20]},
    )
    dataset_id = store.save_derived_dataset(data, "signals.nc").dataset_id
    conversation = str(uuid4())
    selection = {
        "variable": "signal", "dimensions": {"time": "year", "lat": "lat"},
        # 非格点端点用来验证链式分析不会对已切片的结果重新应用选择范围。
        "time_range": [2000.5, 2094.5],
    }
    payload = {
        "conversation_id": conversation,
        "message": "先对各格点做四点滑动平均，对处理后的数据做小波。另算原数据的区域平均小波来比较。",
        "context": {"dataset_id": dataset_id, "selection": selection},
    }

    def choose_inputs(request):
        """
        依据预处理摘要形状生成链式小波、原始小波与统计三条调用。

        断言请求最后一条消息解析出的预览形状为 [94, 2]，然后返回
        带 input_result_id 的链式小波、对原数据 reduce_dims=["lat"] 的原始小波，
        以及同样引用预览结果的描述统计，供同一轮内对比链式与原始分析。

        Args:
            request (dict): 模拟传输记录的模型请求负载，其最后一条消息含预处理结果摘要。

        Returns:
            dict: 含三条 tool_calls 的 assistant 回复字典。
        """
        preview = json.loads(request["messages"][-1]["content"])
        assert preview["shape"] == [94, 2]
        return {"tool_calls": [
            tool_call("chain", "wavelet_analysis", json.dumps({
                "input_result_id": preview["result_id"], "period_range": [3, 48],
            })),
            tool_call("raw", "wavelet_analysis", '{"reduce_dims":["lat"],"period_range":[3,48]}'),
            tool_call("summary", "summarize_series", json.dumps({"input_result_id": preview["result_id"]})),
        ]}

    replies.extend([
        {"tool_calls": [tool_call("smooth", "preview_preprocessing", '{"operations":[{"op":"smooth","window":4}]}')]},
        choose_inputs,
        {"content": "已比较处理后的区域平均小波和原数据的区域平均小波。"},
    ])
    response = client.post(CHAT, json={**payload, "create_conversation": True})
    assert response.status_code == 200, response.text
    body = response.json()
    assert all(call["error"] is None for call in body["tool_calls"])
    preview, chain, raw, summary = body["results"]
    assert chain["input_result_id"] == preview["result_id"]
    assert raw["input_result_id"] is None
    assert chain["selection"]["reduce_dims"] == raw["selection"]["reduce_dims"] == ["lat"]
    assert chain["data"]["cache_key"] != raw["data"]["cache_key"]
    assert chain["data"]["sample_count"] == raw["data"]["sample_count"] - 3
    assert summary["input_result_id"] == preview["result_id"]
    assert summary["selection"]["reduce_dims"] == ["lat"]
    assert summary["data"]["total_count"] == 94
    assert summary["data"]["missing_count"] == 3
    chain_summary, raw_summary, _ = [json.loads(message["content"]) for message in requests[2]["messages"][-3:]]
    assert chain_summary["max_global_power_scale"]["period"] == pytest.approx(24, rel=0.2)
    assert raw_summary["max_global_power_scale"]["period"] == pytest.approx(4, rel=0.2)

    upstream = json.dumps({"input_result_id": preview["result_id"], "period_range": [3, 48]})
    assert client.get(f"{CONVERSATIONS}/{conversation}/turns").json()["turns"][0]["response"] == body
    replies.extend([
        {"tool_calls": [
            tool_call("repeat", "wavelet_analysis", upstream),
            tool_call("no-average", "wavelet_analysis", json.dumps({
                "input_result_id": preview["result_id"], "reduce_dims": [],
            })),
            tool_call("decompose", "emd_decomposition", json.dumps({
                "input_result_id": preview["result_id"], "missing": "linear", "max_imf": 1,
            })),
        ]},
        {"content": "已沿用上一轮预处理结果。"},
        {"tool_calls": [tool_call("foreign", "wavelet_analysis", upstream)]},
        {"content": "当前对话找不到这个预处理结果。"},
    ])
    followup = client.post(CHAT, json={**payload, "message": "用上一次的预处理结果再做小波和 EMD"})
    assert followup.status_code == 200, followup.text
    assert followup.json()["results"][0]["data"] == {**chain["data"], "cache_hit": True}
    assert followup.json()["tool_calls"][1]["error"]["code"] == "ANALYSIS_REQUIRES_1D"
    emd = followup.json()["results"][1]
    assert emd["input_result_id"] == preview["result_id"]
    assert emd["selection"]["reduce_dims"] == ["lat"]
    preprocessed_values = np.asarray(preview["data"]["values"], dtype=float)
    valid_times = np.isfinite(preprocessed_values).all(axis=1)
    np.testing.assert_allclose(emd["data"]["input"], preprocessed_values[valid_times].mean(axis=1))
    assert emd["data"]["time"] == np.asarray(preview["data"]["coordinates"]["year"])[valid_times].tolist()
    assert preview["result_id"] in requests[3]["messages"][-3]["content"]

    other = client.post(CHAT, json={**payload, "conversation_id": str(uuid4()), "create_conversation": True})
    assert other.status_code == 200, other.text
    assert other.json()["results"] == []
    assert other.json()["tool_calls"][0]["error"]["code"] == "INPUT_RESULT_NOT_FOUND"


def test_chat_analysis_tools_report_invalid_arguments_and_missing_time(agent_client, dataset_id):
    """
    验证分析工具的参数错误与缺失时间维度错误分别上报。

    在未声明 time 维度的选择条件下，一次提交倒置的 period_range、未知的 regrid
    预处理算子、缺少维度参数的 smooth 算子，以及试图覆盖 selection 的功率谱调用；
    断言接口返回 200、不产生任何结果，并按调用顺序得到 INVALID_TOOL_ARGUMENTS、
    INVALID_TOOL_ARGUMENTS、MISSING_ROLE_DIMENSION、INVALID_TOOL_ARGUMENTS 错误码。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        dataset_id (str): signal.nc 数据集 ID。

    Returns:
        None: 无返回值。
    """
    client, replies, _ = agent_client
    replies.extend([
        {"tool_calls": [
            tool_call("range", "wavelet_analysis", '{"period_range":[16,8]}'),
            tool_call("unknown-step", "preview_preprocessing", '{"operations":[{"op":"regrid"}]}'),
            tool_call("axis", "preview_preprocessing", '{"operations":[{"op":"smooth"}]}'),
            tool_call("override", "power_spectrum", '{"selection":{"variable":"other"}}'),
        ]},
        {"content": "请指定时间轴和有效参数。"},
    ])
    response = client.post(CHAT, json=chat_input(dataset_id, time_dimension=False))
    assert response.status_code == 200, response.text
    assert response.json()["results"] == []
    assert [call["error"]["code"] for call in response.json()["tool_calls"]] == [
        "INVALID_TOOL_ARGUMENTS", "INVALID_TOOL_ARGUMENTS", "MISSING_ROLE_DIMENSION", "INVALID_TOOL_ARGUMENTS",
    ]


def test_chat_plots_only_dataset_selection(agent_client, dataset_id):
    """
    验证仅给出数据集 ID 时绘图工具采用默认选择并精简回填模型。

    不带 selection 提交 plot_time_series 调用，断言结果的 dimensions 自动为
    {"time": "year"}、年份坐标以 2000/2002/2004 起始、数值符合正弦信号；
    同时检查回填模型的摘要只含 tool、variable、units、dimensions、shape、
    reduce_dims 等结构信息，不含 values 明细。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        dataset_id (str): signal.nc 数据集 ID。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    replies.extend([
        {"tool_calls": [tool_call("line", "plot_time_series")]},
        {"content": "已绘制时间序列。"},
    ])
    response = client.post(CHAT, json={
        "message": "绘制这个数据集的时间序列",
        "context": {"dataset_id": dataset_id},
    })

    assert response.status_code == 200, response.text
    result, = response.json()["results"]
    assert result["tool"] == "plot_time_series"
    assert result["selection"]["dimensions"] == {"time": "year"}
    assert result["data"]["coordinates"]["year"][:3] == [2000, 2002, 2004]
    assert result["data"]["values"][:3] == pytest.approx(np.sin(np.arange(3) * 2 * np.pi / 16))
    summary = json.loads(requests[1]["messages"][-1]["content"])
    assert summary == {
        "tool": "plot_time_series", "variable": "signal", "units": None,
        "dimensions": ["year"], "shape": [256], "reduce_dims": [],
    }


def test_chat_plots_selected_grid_and_restores_both_charts(agent_client, store):
    """
    验证带选择范围的双图绘制结果与工作台接口一致且历史可还原。

    构造经度位于最前维度的 grid.nc，在时间范围、空间范围与 reduce_dims 选择下
    同时执行 plot_time_series 与 plot_spatial_field；断言两张图的降维方向、数值、
    维度顺序与坐标（可用于前端转置），并与工作台 regional-mean / climatology
    接口结果对齐。再确认模型摘要与后续提问的历史证据都不含 values 大字段，
    但图表类型顺序与会话历史保存的完整响应一致。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        store (DatasetStore): 用于保存 grid.nc 数据集。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    # 经度在最前，验证响应维度顺序和坐标可用于前端转置。
    data = xr.Dataset(
        {"temperature": (("longitude", "year", "latitude"), np.arange(12).reshape(2, 3, 2))},
        coords={"longitude": [100, 120], "year": [2000, 2001, 2002], "latitude": [20, 10]},
    )
    dataset_id = store.save_derived_dataset(data, "grid.nc").dataset_id
    conversation_id = str(uuid4())
    payload = {
        "message": "绘制当前选择的时间序列和空间场",
        "conversation_id": conversation_id,
        "context": {"dataset_id": dataset_id, "selection": {
            "variable": "temperature",
            "dimensions": {"time": "year", "lat": "latitude", "lon": "longitude"},
            "time_range": [2001, 2002],
            "spatial_range": {"lat": [10, 20], "lon": [100, 120]},
            "reduce_dims": ["longitude", "latitude"],
        }},
    }
    replies.extend([
        {"tool_calls": [tool_call("line", "plot_time_series"), tool_call("map", "plot_spatial_field")]},
        {"content": "已绘制两张图。"},
        {"content": "空间场沿时间平均。"},
    ])

    response = client.post(CHAT, json={**payload, "create_conversation": True})

    assert response.status_code == 200, response.text
    body = response.json()
    line, field = body["results"]
    assert field["tool"] == "plot_spatial_field"
    assert line["selection"]["reduce_dims"] == ["longitude", "latitude"]
    assert field["selection"]["reduce_dims"] == ["year"]
    assert line["data"]["values"] == [5.5, 7.5]
    assert field["data"]["dims"] == ["longitude", "latitude"]
    assert field["data"]["coordinates"]["latitude"] == [10, 20]
    assert field["data"]["values"] == [[4, 3], [10, 9]]
    base = f"/api/v1/datasets/{dataset_id}"
    selection = {k: v for k, v in payload["context"]["selection"].items() if k != "reduce_dims"}
    regional = client.post(f"{base}/regional-mean", json=selection)
    climatology = client.post(f"{base}/climatology", json=selection)
    assert regional.status_code == climatology.status_code == 200
    assert line["data"]["values"] == regional.json()["values"]
    assert np.asarray(field["data"]["values"]).T.tolist() == climatology.json()["values"]
    assert all("values" not in json.loads(item["content"]) for item in requests[1]["messages"][-2:])
    history = client.get(f"{CONVERSATIONS}/{conversation_id}/turns").json()
    assert history["turns"][0]["response"] == body

    assert client.post(CHAT, json={**payload, "message": "刚才的空间场怎么计算？"}).status_code == 200
    evidence = json.loads(requests[2]["messages"][-3]["content"])["historical_results"]
    assert [item["tool"] for item in evidence] == ["plot_time_series", "plot_spatial_field"]
    assert all("values" not in item for item in evidence)


def test_chat_plot_requests_variable_when_ambiguous_and_reports_selection_errors(agent_client, store):
    """
    验证绘图变量歧义提示与非法选择范围的错误上报。

    用含 a、b 两个变量的 series.nc：首次 plot_time_series 调用因变量不唯一返回
    AMBIGUOUS_PLOT_VARIABLE 且 details 列出 ["a", "b"]、无结果；模型追问后指定
    variable=b 能正确绘制 [3, 4]；随后把选择里的 time_range 设为倒置的
    [2000, 1999]，断言返回 INVALID_RANGE。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        store (DatasetStore): 用于保存 series.nc 数据集。

    Returns:
        None: 无返回值。
    """
    client, replies, _ = agent_client
    dataset = xr.Dataset({"a": ("time", [1, 2]), "b": ("time", [3, 4])}, coords={"time": [2000, 2001]})
    dataset_id = store.save_derived_dataset(dataset, "series.nc").dataset_id
    replies.extend([
        {"tool_calls": [tool_call("ambiguous", "plot_time_series")]},
        {"content": "请指定 a 或 b。"},
        {"tool_calls": [tool_call("chosen", "plot_time_series", '{"variable":"b"}')]},
        {"content": "已绘制 b。"},
        {"tool_calls": [tool_call("bad-range", "plot_time_series")]},
        {"content": "请修正时间范围。"},
    ])
    payload = {"message": "画时序图", "context": {"dataset_id": dataset_id}}
    response = client.post(CHAT, json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["results"] == []
    error = body["tool_calls"][0]["error"]
    assert error["code"] == "AMBIGUOUS_PLOT_VARIABLE"
    assert error["details"]["variables"] == ["a", "b"]

    response = client.post(CHAT, json={**payload, "message": "画 b 的时序图"})
    assert response.status_code == 200
    assert response.json()["results"][0]["data"]["values"] == [3, 4]

    payload["context"]["selection"] = {
        "variable": "b", "dimensions": {"time": "time"}, "time_range": [2000, 1999],
    }
    response = client.post(CHAT, json=payload)
    assert response.status_code == 200
    assert response.json()["tool_calls"][0]["error"]["code"] == "INVALID_RANGE"


@pytest.mark.parametrize("selected", [False, True])
def test_plot_mapping_checkpoint_resumes_saved_turn(agent_client, store, selected):
    """
    验证绘图维度映射检查点的保存、错误拒绝与逐步恢复。

    用 unmapped.nc 触发 awaiting_mapping 并落库，检查时间线、空结果与 line/map
    两个检查点的 dimension_options；错误的维度映射返回 422 INVALID_PLOT_MAPPING
    且不改动历史，正确恢复 line 后仅剩 map 检查点且重复请求幂等，最后经 WebSocket
    resume_plot 完成 map 得到 status completed、时间线不变、结果数值符合预期；
    同时断言 selected 为真时预置的 lat/time 选择影响候选维度与结果，
    且整个过程只请求模型一次。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        store (DatasetStore): 用于保存 unmapped.nc 数据集。
        selected (bool): 参数化开关，是否在初始 context 中预置部分维度映射与时间范围。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    grid = xr.Dataset(
        {"temperature": (("record", "latitude", "column"), np.arange(12).reshape(3, 2, 2))},
        coords={"record": [2000, 2001, 2002], "latitude": [10, 20], "column": [100, 120]},
    )
    dataset_id = store.save_derived_dataset(grid, "unmapped.nc").dataset_id
    conversation_id = str(uuid4())
    context = {"dataset_id": dataset_id}
    if selected:
        context["selection"] = {
            "variable": "temperature", "dimensions": {"lat": "latitude"},
            "time_range": [2001, 2002],
        }
    replies.append({
        "content": "先确认绘图需要的坐标。",
        "tool_calls": [tool_call("line", "plot_time_series"), tool_call("map", "plot_spatial_field")],
    })
    initial = client.post(CHAT, json={
        "message": "画时间序列和空间场", "context": context,
        "conversation_id": conversation_id, "create_conversation": True,
    })

    assert initial.status_code == 200, initial.text
    pending = initial.json()
    assert pending["status"] == "awaiting_mapping"
    assert pending["timeline"] == [
        {"type": "reply", "text": "先确认绘图需要的坐标。"}, {"type": "tool", "id": "line"}, {"type": "tool", "id": "map"},
    ]
    assert pending["results"] == []
    assert all(call["error"] is None for call in pending["tool_calls"])
    line, field = pending["plot_checkpoints"]
    assert list(line["dimension_options"]) == ["time"]
    assert line["selection"]["dimensions"]["time"] is None
    assert field["selection"]["dimensions"]["lat"] == "latitude"
    assert field["dimension_options"]["lon"] == ["record", "latitude", "column"]
    assert ("time" in field["dimension_options"]) == selected

    history_path = f"{CONVERSATIONS}/{conversation_id}/turns"
    turn, = client.get(history_path).json()["turns"]
    assert turn["response"] == pending
    assert turn["id"] == pending["turn_id"]
    resume_path = f"{history_path}/{turn['id']}/resume-plot"
    map_dims = {"lat": "latitude", "lon": "column"}
    if selected:
        map_dims["time"] = "record"
    bad = client.post(resume_path, json={
        "tool_call_id": "map", "dimensions": {**map_dims, "lon": "latitude"},
    })
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "INVALID_PLOT_MAPPING"
    assert client.get(history_path).json()["turns"][0]["response"] == pending

    line_request = {"tool_call_id": "line", "dimensions": {"time": "record"}}
    resumed = client.post(resume_path, json=line_request)
    assert resumed.status_code == 200, resumed.text
    partial = resumed.json()
    assert partial["status"] == "awaiting_mapping"
    assert [item["tool_call_id"] for item in partial["plot_checkpoints"]] == ["map"]
    assert partial["results"][0]["data"]["values"] == ([5.5, 9.5] if selected else [1.5, 5.5, 9.5])
    assert client.post(resume_path, json=line_request).json() == partial

    with client.websocket_connect(SOCKET) as socket:
        socket.send_json({"type": "resume_plot", "conversation_id": conversation_id, "turn_id": turn["id"],
                          "request": {"tool_call_id": "map", "dimensions": map_dims}})
        started = socket.receive_json()
        assert started["type"] == "tool_started" and started["call"]["id"] == "map"
        finished = socket.receive_json()
        assert finished["type"] == "tool_finished" and finished["result"]["tool_call_id"] == "map"
        event = socket.receive_json()
        assert event["type"] == "completed"
        complete = event["response"]
    assert complete["status"] == "completed"
    assert complete["timeline"] == pending["timeline"]
    assert complete["plot_checkpoints"] == []
    assert complete["results"][1]["data"]["values"] == ([[6, 7], [8, 9]] if selected else [[4, 5], [6, 7]])
    saved_turn, = client.get(history_path).json()["turns"]
    assert saved_turn["id"] == turn["id"]
    assert saved_turn["response"] == complete
    assert len(requests) == 1


@pytest.mark.parametrize("time_axis", ["time", "record"])
def test_plot_two_dimensional_time_latitude_field_with_selected_range(agent_client, store, time_axis):
    """
    验证二维 时间×纬度 场在选定时间范围下的绘制与维度映射。

    参数化时间轴名称 time / record，用 time_lat.nc 绘制 plot_spatial_field：
    当时间轴为自动识别的 time 时直接完成；为未映射的 record 时先返回
    awaiting_mapping 与候选维度 {"time": ["record", "lat"]}，再经 resume-plot
    指定 time=record 完成。两种情形都断言 required_roles 为 ["time"]、
    结果维度顺序为 [time_axis, "lat"]、dimensions 映射正确，
    且 2001–2002 范围切片后的数值为 [[3, 4], [5, 6]]。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        store (DatasetStore): 用于保存 time_lat.nc 数据集。
        time_axis (str): 参数化的时间维度名，"time" 或 "record"，决定是否需要维度映射检查点。

    Returns:
        None: 无返回值。
    """
    client, replies, _ = agent_client
    grid = xr.Dataset(
        {"temperature": ((time_axis, "lat"), [[1, 2], [3, 4], [5, 6]])},
        coords={time_axis: [2000, 2001, 2002], "lat": [10, 20]},
    )
    dataset_id = store.save_derived_dataset(grid, "time_lat.nc").dataset_id
    conversation_id = str(uuid4())
    replies.append({"tool_calls": [tool_call("field", "plot_spatial_field")]})
    if time_axis == "time":
        replies.append({"content": "已绘制时间和纬度的二维场。"})
    response = client.post(CHAT, json={
        "message": "画二维空间场", "conversation_id": conversation_id, "create_conversation": True,
        "context": {"dataset_id": dataset_id, "selection": {
            "variable": "temperature",
            "dimensions": {"time": "time" if time_axis == "time" else None, "lat": "lat"},
            "time_range": [2001, 2002],
        }},
    })
    assert response.status_code == 200, response.text
    body = response.json()
    if time_axis == "record":
        assert body["status"] == "awaiting_mapping"
        checkpoint, = body["plot_checkpoints"]
        assert checkpoint["dimension_options"] == {"time": ["record", "lat"]}
        path = f"{CONVERSATIONS}/{conversation_id}/turns/{body['turn_id']}/resume-plot"
        response = client.post(path, json={"tool_call_id": "field", "dimensions": {"time": "record"}})
        assert response.status_code == 200, response.text
        body = response.json()
    assert body["status"] == "completed"
    result, = body["results"]
    assert result["required_roles"] == ["time"]
    assert result["data"]["dims"] == [time_axis, "lat"]
    assert result["data"]["dimensions"] == {"time": time_axis, "lat": "lat"}
    assert result["data"]["values"] == [[3, 4], [5, 6]]


def test_plot_mapping_is_saved_per_dataset_and_variable_and_can_be_replaced(agent_client, store, tmp_path):
    """
    验证绘图维度映射按数据集与变量持久化且可被替换。

    用 mapped.nc 与 other.nc（均含 a、b 变量）反复通过 start_plot 发起绘图：
    首次确认 time=record 后重新打开 ConversationStore 检查 plot_mappings，
    复用映射得到 [0.5, 2.5, 4.5]，再以 replace=True 改为 time=band 得到 [2, 3]
    并确认映射与坐标随之更新；最后断言不同变量 b 与不同数据集 other.nc 都仍需
    awaiting_mapping，且全程模型请求次数为 7。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        store (DatasetStore): 用于保存 mapped.nc 与 other.nc 数据集。
        tmp_path (Path): 临时目录，用于重新打开 history.sqlite3 校验映射持久化。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    grid = xr.Dataset(
        {
            "a": (("record", "band"), np.arange(6).reshape(3, 2)),
            "b": (("record", "band"), np.arange(6).reshape(3, 2)),
        },
        coords={"record": [2000, 2001, 2002], "band": [10, 20]},
    )
    dataset_id = store.save_derived_dataset(grid, "mapped.nc").dataset_id
    other_dataset = store.save_derived_dataset(grid, "other.nc").dataset_id
    replies.extend([
        {"tool_calls": [tool_call("line", "plot_time_series")]},
        {"tool_calls": [tool_call("reused", "plot_time_series")]}, {"content": "已沿用映射。"},
        {"tool_calls": [tool_call("updated", "plot_time_series")]}, {"content": "已沿用修改后的映射。"},
        {"tool_calls": [tool_call("other-var", "plot_time_series")]},
        {"tool_calls": [tool_call("other-dataset", "plot_time_series")]},
    ])

    def start_plot(dataset, variable="a"):
        """
        新建会话并发起一次绘图请求，返回响应与恢复路径。

        以指定数据集和变量构造 create_conversation=True 的聊天请求，断言 HTTP
        200 后返回 (响应体字典, 该回合的 resume-plot URL 路径)，供主流程反复
        调用以验证维度映射的复用与替换；每次调用都会产生新的会话 ID。

        Args:
            dataset (str): 目标数据集 ID。
            variable (str): 选择的变量名，默认 "a"。

        Returns:
            tuple: (聊天响应体字典, 用于恢复绘图检查点的 URL 路径) 二元组。
        """
        conversation = str(uuid4())
        response = client.post(CHAT, json={
            "message": "绘制时间序列", "conversation_id": conversation, "create_conversation": True,
            "context": {"dataset_id": dataset, "selection": {"variable": variable, "dimensions": {}}},
        })
        assert response.status_code == 200, response.text
        body = response.json()
        path = f"{CONVERSATIONS}/{conversation}/turns/{body['turn_id']}/resume-plot"
        return body, path

    pending, path = start_plot(dataset_id)
    assert pending["status"] == "awaiting_mapping"
    confirmed = client.post(path, json={"tool_call_id": "line", "dimensions": {"time": "record"}})
    assert confirmed.status_code == 200, confirmed.text

    reopened = ConversationStore(tmp_path / "history.sqlite3")
    reopened.initialize()
    assert reopened.plot_mappings(dataset_id) == {"a": {"time": "record"}}
    reused, path = start_plot(dataset_id)
    assert reused["plot_checkpoints"] == []
    assert reused["results"][0]["data"]["values"] == [0.5, 2.5, 4.5]

    edited = client.post(path, json={
        "tool_call_id": "reused", "replace": True,
        "dimensions": {"time": "band", "lat": None, "lon": None},
    })
    assert edited.status_code == 200, edited.text
    assert len(edited.json()["results"]) == 1
    assert edited.json()["results"][0]["data"]["values"] == [2, 3]
    assert reopened.plot_mappings(dataset_id) == {"a": {"time": "band", "lat": None, "lon": None}}
    updated, _ = start_plot(dataset_id)
    assert updated["results"][0]["data"]["coordinates"] == {"band": [10, 20]}
    assert start_plot(dataset_id, "b")[0]["status"] == "awaiting_mapping"
    assert start_plot(other_dataset)[0]["status"] == "awaiting_mapping"
    assert len(requests) == 7


def test_workspace_and_agent_share_saved_dimension_mapping(agent_client, store):
    """
    验证工作台维度映射接口与代理绘图共享同一份保存的映射。

    在 shared.nc 上检查 dimension-mapping 的 GET/PUT 读写，以及把 lat 也映射到
    record 的非法请求返回 422 INVALID_DIMENSION_MAPPING 且已存映射不变；
    再确认聊天请求选择中的 time=level 被已保存的 time=record 覆盖、结果维度为
    ["record"]，且模型上下文中的 selection.dimensions 与保存的映射一致；
    最后通过 resume-plot 的 replace=True 更新映射并反映到工作台 GET 结果。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        store (DatasetStore): 用于保存 shared.nc 数据集。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    data = xr.Dataset(
        {"signal": (("record", "level"), [[1, 2], [3, 4], [5, 6]])},
        coords={"record": [2000, 2001, 2002], "level": [10, 20]},
    )
    dataset_id = store.save_derived_dataset(data, "shared.nc").dataset_id
    path = f"/api/v1/datasets/{dataset_id}/dimension-mapping?variable=signal"
    assert client.get(path).json() == {"dimensions": None}
    mapping = {"dimensions": {"time": "record", "lat": None, "lon": None}}
    assert client.put(path, json=mapping).json() == mapping
    assert client.get(path).json() == mapping
    bad = client.put(path, json={"dimensions": {"time": "record", "lat": "record"}})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "INVALID_DIMENSION_MAPPING"
    assert client.get(path).json() == mapping

    conversation = str(uuid4())
    replies.extend([{"tool_calls": [tool_call("line", "plot_time_series")]}, {"content": "已绘制。"}])
    plotted = client.post(CHAT, json={
        "message": "绘制时间序列", "conversation_id": conversation, "create_conversation": True,
        "context": {"dataset_id": dataset_id, "selection": {"variable": "signal", "dimensions": {"time": "level"}}},
    })
    assert plotted.status_code == 200, plotted.text
    body = plotted.json()
    assert body["results"][0]["data"]["dims"] == ["record"]
    assert json.loads(requests[0]["messages"][-1]["content"])["selection"]["dimensions"] == mapping["dimensions"]

    updated = client.post(f"{CONVERSATIONS}/{conversation}/turns/{body['turn_id']}/resume-plot", json={
        "tool_call_id": "line", "replace": True, "dimensions": {"time": "level"},
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["results"][0]["data"]["dims"] == ["level"]
    assert client.get(path).json() == {"dimensions": {"time": "level", "lat": None, "lon": None}}


def test_chat_returns_argument_and_selection_errors_to_model(agent_client, dataset_id):
    """
    验证工具调用错误按 id 回填给模型并给出可恢复的回答。

    一次提交未知工具 delete_dataset、非法 JSON 参数、覆盖内部 dataset_id 的
    identify_period 与缺少时间维度的 identify_period 四类调用；断言响应答案为
    模型第二轮给出的 "请先指定时间维度。"、结果为空，且错误码分别为 UNKNOWN_TOOL、
    INVALID_TOOL_ARGUMENTS、INVALID_TOOL_ARGUMENTS、MISSING_ROLE_DIMENSION；
    再核对下一轮模型请求最后 4 条消息按 tool_call_id 逐条返回相同错误码。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        dataset_id (str): signal.nc 数据集 ID。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    calls = [
        tool_call("unknown", "delete_dataset"),
        tool_call("bad-json", "inspect_dataset", "{"),
        tool_call("override", "identify_period", '{"dataset_id": "other"}'),
        tool_call("no-time", "identify_period"),
    ]
    replies.extend([
        {"tool_calls": calls},
        {"content": "请先指定时间维度。"},
    ])

    response = client.post(CHAT, json=chat_input(dataset_id, time_dimension=False))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer"] == "请先指定时间维度。"
    assert body["results"] == []
    errors = {record["id"]: record["error"]["code"] for record in body["tool_calls"]}
    assert errors == {
        "unknown": "UNKNOWN_TOOL",
        "bad-json": "INVALID_TOOL_ARGUMENTS",
        "override": "INVALID_TOOL_ARGUMENTS",
        "no-time": "MISSING_ROLE_DIMENSION",
    }
    returned = requests[1]["messages"][-4:]
    assert {item["tool_call_id"]: json.loads(item["content"])["error"]["code"] for item in returned} == errors


def test_chat_can_recover_when_all_tool_calls_are_malformed(agent_client, dataset_id):
    """
    验证首轮工具调用全部非法时对话仍可恢复。

    先让模型返回参数非法的 inspect_dataset 调用，再返回合法调用与最终文本；
    断言接口状态 200、首条工具调用记录为 INVALID_TOOL_ARGUMENTS、结果来自修复后的
    fixed 调用，且第二轮模型请求最后一条消息是 bad-json 的错误回填，
    说明错误被交回模型而非中断会话。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        dataset_id (str): signal.nc 数据集 ID。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    replies.extend([
        {"tool_calls": [tool_call("bad-json", "inspect_dataset", "{")]},
        {"tool_calls": [tool_call("fixed", "inspect_dataset")]},
        {"content": "已读取数据集。"},
    ])

    response = client.post(CHAT, json=chat_input(dataset_id))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["tool_calls"][0]["error"]["code"] == "INVALID_TOOL_ARGUMENTS"
    assert body["results"][0]["tool_call_id"] == "fixed"
    assert requests[1]["messages"][-1]["tool_call_id"] == "bad-json"


def test_chat_stops_after_tool_budget(agent_client, dataset_id):
    """
    验证代理在逐轮达到工具调用预算后停止循环。

    用生成器提供 MAX_TOOL_CALLS + 1 条各含一次 inspect_dataset 的回复，
    断言响应状态为 limit_reached，工具调用与结果数量都恰好等于预算上限，
    且模型请求次数为上限加一，说明最后一轮只用于判定结束而未执行工具。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        dataset_id (str): signal.nc 数据集 ID。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    replies.extend(
        {"tool_calls": [tool_call(f"inspect-{index}", "inspect_dataset")]}
        for index in range(MAX_TOOL_CALLS + 1)
    )

    response = client.post(CHAT, json=chat_input(dataset_id))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "limit_reached"
    assert len(body["tool_calls"]) == len(body["results"]) == MAX_TOOL_CALLS
    assert len(requests) == MAX_TOOL_CALLS + 1


def test_chat_rejects_entire_batch_when_it_exceeds_remaining_budget(agent_client, dataset_id):
    """
    验证单轮超出剩余预算的工具调用被整批拒绝。

    让模型一次性返回 MAX_TOOL_CALLS + 1 个 inspect_dataset 调用并附带文本回复，
    断言状态 limit_reached、tool_calls 与 results 都为空（不执行任何工具）、
    时间线仍保留该文本回复，且模型只被请求一次。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        dataset_id (str): signal.nc 数据集 ID。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    replies.append({"tool_calls": [
        tool_call(f"inspect-{index}", "inspect_dataset") for index in range(MAX_TOOL_CALLS + 1)
    ], "content": "先查看所有数据字段。"})

    response = client.post(CHAT, json=chat_input(dataset_id))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "limit_reached"
    assert body["tool_calls"] == body["results"] == []
    assert body["timeline"] == [{"type": "reply", "text": "先查看所有数据字段。"}]
    assert len(requests) == 1


def test_chat_rejects_duplicate_tool_ids(agent_client, dataset_id):
    """
    验证重复工具调用 ID 被判定为模型协议错误。

    模拟模型返回两个 id 相同的 inspect_dataset 调用，断言接口返回 502 且
    error.code 为 MODEL_ERROR；该限制避免工具结果无法按 id 与调用一一对应。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        dataset_id (str): signal.nc 数据集 ID。

    Returns:
        None: 无返回值。
    """
    client, replies, _ = agent_client
    replies.append({"tool_calls": [tool_call("same", "inspect_dataset")] * 2})

    response = client.post(CHAT, json=chat_input(dataset_id))

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "MODEL_ERROR"


@pytest.mark.parametrize("agent_client", [True], indirect=True)
def test_chat_supports_compatible_endpoint_without_api_key(agent_client):
    """
    验证兼容端点在无 API key 配置时仍可正常聊天。

    由 indirect=True 的参数化把 agent_client 夹具的 API key 置空（夹具内的
    complete 会断言此时不发送 Authorization 头），让模型只返回普通文本；
    断言 POST /api/v1/agent/chat 返回 200 且答案与预置文本一致，
    说明未选择数据集时无需密钥即可得到模型的提示性回答。

    Args:
        agent_client (tuple): 经间接参数化配置为无 API key 的模拟模型夹具三元组。

    Returns:
        None: 无返回值。
    """
    client, replies, _ = agent_client
    replies.append({"content": "请先选择数据集。"})

    response = client.post(CHAT, json={"message": "检查数据"})

    assert response.status_code == 200, response.text
    assert response.json()["answer"] == "请先选择数据集。"


def test_chat_reports_unconfigured_model(monkeypatch, request):
    """
    验证模型未配置时聊天接口直接报错而不调用模型。

    把 LLM_MODEL_NAME 置空以模拟缺少模型配置，用 request.getfixturevalue
    按需获取 client 夹具（避免加载会设置模型环境变量的 agent_client），
    断言返回 503 且 error.code 为 AGENT_NOT_CONFIGURED。

    Args:
        monkeypatch (pytest.MonkeyPatch): 把 LLM_MODEL_NAME 环境变量置空的夹具。
        request (pytest.FixtureRequest): 用于按需获取 client 夹具的请求对象。

    Returns:
        None: 无返回值。
    """
    monkeypatch.setenv("LLM_MODEL_NAME", "")
    client = request.getfixturevalue("client")

    response = client.post(CHAT, json={"message": "检查数据"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "AGENT_NOT_CONFIGURED"


def test_chat_reports_upstream_timeout(agent_client):
    """
    验证上游超时重试耗尽后返回网关超时错误。

    连续预置 4 个 httpx2.ReadTimeout 异常作为模型回复，断言接口返回 504 且
    error.code 为 MODEL_TIMEOUT，请求记录数恰好为 4，即达到重试次数上限后停止。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    replies.extend(httpx2.ReadTimeout("test timeout") for _ in range(4))
    response = client.post(CHAT, json={"message": "检查数据"})

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "MODEL_TIMEOUT"
    assert len(requests) == 4


def test_persisted_history_grounding_paging_and_per_turn_budget(agent_client, dataset_id, tmp_path):
    """
    验证持久化历史作为模型依据、分页查询与每轮工具预算。

    首轮用满 MAX_TOOL_CALLS（多个 inspect 加一次 identify_period）并落库，
    第二轮仅调用一个工具，断言模型消息序列为 system/user/assistant/user 且
    历史用户消息中的工具摘要含约 32 的周期与显著性结论；随后按 limit 与
    before 分页读取轮次，核对旧轮次的 context、filename 与完整响应，
    以及会话列表标题取首条消息。重新打开 ConversationStore 确认两轮已持久化，
    并断言新建独立会话时消息只有 system 与 user，不混入其他会话历史。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        dataset_id (str): signal.nc 数据集 ID。
        tmp_path (Path): 临时目录，用于重新打开 history.sqlite3 校验轮次持久化。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    conversation = str(uuid4())
    assert client.get(CONVERSATIONS).json() == []
    history_path = f"{CONVERSATIONS}/{conversation}/turns"
    payload = {**chat_input(dataset_id), "conversation_id": conversation}
    reads = [tool_call(f"inspect-{i}", "inspect_dataset") for i in range(MAX_TOOL_CALLS - 1)]
    replies.extend([
        {"content": "先核对时间轴。", "tool_calls": [*reads, tool_call("period", "identify_period")]},
        {"content": "第一轮识别了信号的周期。"},
        {"tool_calls": [reads[0]]},
        {"content": "第二轮可以引用第一轮结果。"},
    ])

    first = client.post(CHAT, json={**payload, "create_conversation": True})
    assert first.status_code == 200, first.text
    assert len(first.json()["tool_calls"]) == MAX_TOOL_CALLS
    assert first.json()["timeline"][0] == {"type": "reply", "text": "先核对时间轴。"}
    second_text = "刚才的显著性如何？"
    second = client.post(CHAT, json={**payload, "message": second_text})
    assert second.status_code == 200, second.text
    assert [call["id"] for call in second.json()["tool_calls"]] == ["inspect-0"]
    assert second.json()["timeline"] == [{"type": "tool", "id": "inspect-0"}]
    assert [result["tool"] for result in second.json()["results"]] == ["inspect_dataset"]
    followup = requests[2]["messages"]
    assert [message["role"] for message in followup] == ["system", "user", "assistant", "user"]
    assert followup[2]["content"] == first.json()["answer"]
    evidence = json.loads(followup[1]["content"])["historical_results"][-1]
    assert evidence["period"] == pytest.approx(32)
    assert evidence["significance"]["significant"] is True

    page = client.get(history_path, params={"limit": 1}).json()
    assert [turn["message"] for turn in page["turns"]] == [second_text]
    older = client.get(history_path, params={"before": page["next_before"]}).json()["turns"][0]
    assert older["context"]["selection"]["variable"] == "signal"
    assert older["filename"] == "signal.nc"
    assert older["response"] == first.json()
    assert client.get(CONVERSATIONS).json()[0]["title"] == payload["message"]

    reopened = ConversationStore(tmp_path / "history.sqlite3")
    reopened.initialize()
    assert len(reopened.history(UUID(conversation), limit=30, before=None).turns) == 2

    other = str(uuid4())
    replies.append({"content": "这是独立会话。"})
    assert client.post(CHAT, json={
        **payload, "conversation_id": other, "create_conversation": True,
    }).status_code == 200
    assert [message["role"] for message in requests[-1]["messages"]] == ["system", "user"]


@pytest.mark.parametrize("fenced", [False, True])
def test_chat_unwraps_history_echo_before_streaming_or_saving(agent_client, tmp_path, fenced):
    client, replies, _ = agent_client
    answer = "这是正文。\n\n**这里是解释。**"
    envelope = json.dumps({"answer": answer, "historical_results": [{"private_history_marker": "旧摘要"}]}, ensure_ascii=False)
    if fenced:
        envelope = f"```json\n{envelope}\n```"
    replies.append(stream_reply([{"role": "assistant", "content": chunk} for chunk in (
        envelope[:2], envelope[2:21], envelope[21:43], envelope[43:],
    )]))
    conversation = str(uuid4())
    with client.websocket_connect(SOCKET) as socket:
        socket.send_json({"type": "chat", "request": {
            "message": "解释一下", "conversation_id": conversation, "create_conversation": True,
        }})
        assert socket.receive_json()["type"] == "model_started"
        assert socket.receive_json() == {"type": "answer_delta", "text": answer}
        completed = socket.receive_json()
    assert completed["response"]["answer"] == answer
    response = completed["response"]
    response["answer"] = envelope
    with sqlite3.connect(tmp_path / "history.sqlite3") as connection:
        connection.execute(
            "UPDATE conversation_turns SET response = ? WHERE conversation_id = ?",
            (json.dumps(response), conversation),
        )
    assert client.get(f"{CONVERSATIONS}/{conversation}/turns").json()["turns"][0]["response"]["answer"] == answer


@pytest.mark.parametrize(("units", "followup"), [
    ("year", "把刚才的范围改成 [10, 100] 年。"),
    (None, "功率谱范围限制在 10-100 年。"),
])
def test_spectrum_range_update_calls_tool_instead_of_reusing_history(agent_client, store, units, followup):
    client, replies, requests = agent_client
    time = np.arange(256) * 2
    signal = 4 * np.sin(2 * np.pi * time / 8) + np.sin(2 * np.pi * time / 32)
    attrs = {"units": units} if units else {}
    dataset = xr.Dataset({"signal": ("year", signal)}, coords={"year": ("year", time, attrs)})
    dataset_id = store.save_derived_dataset(dataset, "spectrum.nc").dataset_id
    conversation = str(uuid4())
    payload = {**chat_input(dataset_id), "message": "计算功率谱", "conversation_id": conversation}
    replies.extend([
        {"tool_calls": [tool_call("original", "power_spectrum", '{"period_range":[5,16],"iwin":"hanning"}')]},
        {"content": "已计算 5–16 范围。"},
    ])
    original = client.post(CHAT, json={**payload, "create_conversation": True})
    assert original.status_code == 200, original.text

    with client.websocket_connect(SOCKET) as socket:
        socket.send_json({"type": "chat", "request": {**payload, "message": followup}})
        started = socket.receive_json()
        assert started["type"] == "tool_started"
        assert started["call"]["name"] == "power_spectrum"
        assert started["call"]["arguments"]["period_range"] == [10, 100]
        assert started["call"]["arguments"]["iwin"] == "hanning"
        finished = socket.receive_json()
        assert finished["type"] == "tool_finished"
        result = finished["result"]
        assert result["period_range"] == [10, 100]
        assert result["data"]["cache_key"] != original.json()["results"][0]["data"]["cache_key"]
        assert result["data"]["time_unit"] == (units or "coordinate")
        assert all(10 <= 1 / frequency <= 100 for frequency in result["data"]["freq"])
        delta = socket.receive_json()
        assert delta["type"] == "answer_delta"
        completed = socket.receive_json()
    answer = completed["response"]["answer"]
    assert answer == delta["text"]
    assert "32" in answer
    if units is None:
        assert "年" not in answer and "坐标单位" in answer
    else:
        assert "10–100年" in answer
    assert len(requests) == 2


def test_failed_turn_is_readable_and_unknown_conversation_does_not_call_model(agent_client):
    """
    验证未知会话不调用模型且失败回合仍可从历史读取。

    对未创建的会话发起聊天，断言返回 404 且 requests 为空；再让模型连续超时，
    以 create_conversation=True 创建会话并断言返回 504，随后检查历史中该回合的
    message 与请求一致、response 为 None、error.code 为 MODEL_TIMEOUT。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    conversation = str(uuid4())
    payload = {"message": "检查数据集", "conversation_id": conversation}
    assert client.post(CHAT, json=payload).status_code == 404
    assert requests == []
    replies.extend(httpx2.ReadTimeout("test timeout") for _ in range(4))
    assert client.post(CHAT, json={**payload, "create_conversation": True}).status_code == 504
    turn = client.get(f"{CONVERSATIONS}/{conversation}/turns").json()["turns"][0]
    assert turn["message"] == payload["message"]
    assert turn["response"] is None
    assert turn["error"]["code"] == "MODEL_TIMEOUT"


def test_empty_draft_cannot_create_a_conversation(agent_client):
    """
    验证空白或缺失会话 ID 的草稿无法创建会话。

    断言 POST 会话列表返回 405、空白消息与未带 conversation_id 的聊天请求都返回
    422，之后会话列表仍为空且没有任何模型请求产生，确保无效草稿不会留下数据。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。

    Returns:
        None: 无返回值。
    """
    client, _, requests = agent_client
    assert client.post(CONVERSATIONS).status_code == 405
    assert client.post(CHAT, json={
        "message": "  ", "conversation_id": str(uuid4()), "create_conversation": True,
    }).status_code == 422
    assert client.post(CHAT, json={"message": "检查数据", "create_conversation": True}).status_code == 422
    assert client.get(CONVERSATIONS).json() == []
    assert requests == []


def test_delete_conversation_removes_its_turns_and_rejects_deleting_a_busy_session(agent_client, tmp_path):
    """
    验证删除会话的并发保护、连带清理与持久化效果。

    先创建 target 与 other 两个会话；在 conversation_store.lock_conversation 持锁时
    删除 target 返回 409，正常删除返回 204 并使其轮次、重复删除与继续聊天均返回
    404，而 other 会话及其唯一轮次不受影响。最后断言模型只被请求两次，
    并重新打开 ConversationStore 确认被删会话不在 recent_answered 列表中。

    Args:
        agent_client (tuple): (测试客户端、模拟回复队列、请求负载列表) 三元组夹具。
        tmp_path (Path): 临时目录，用于重新打开 history.sqlite3 校验删除已持久化。

    Returns:
        None: 无返回值。
    """
    client, replies, requests = agent_client
    target, other = uuid4(), uuid4()
    for conversation in (target, other):
        replies.append({"content": "已回答。"})
        assert client.post(CHAT, json={
            "message": "检查数据集", "conversation_id": str(conversation), "create_conversation": True,
        }).status_code == 200

    path = f"{CONVERSATIONS}/{target}"
    with client.app.state.conversation_store.lock_conversation(target):
        assert client.delete(path).status_code == 409
    assert client.delete(path).status_code == 204
    assert client.get(f"{path}/turns").status_code == 404
    assert client.delete(path).status_code == 404
    assert client.post(CHAT, json={"message": "继续", "conversation_id": str(target)}).status_code == 404
    assert len(requests) == 2
    assert [item["id"] for item in client.get(CONVERSATIONS).json()] == [str(other)]
    assert len(client.get(f"{CONVERSATIONS}/{other}/turns").json()["turns"]) == 1
    reopened = ConversationStore(tmp_path / "history.sqlite3")
    assert reopened.recent_answered(target, 10) == []


def test_settings_update_applies_to_open_socket_and_survives_restart(agent_client, monkeypatch):
    from fastapi.testclient import TestClient

    client, replies, _ = agent_client
    endpoint = "/api/v1/settings/llm"
    view = client.get(endpoint).json()
    assert view.pop("has_api_key") and "api_key" not in view
    monkeypatch.setattr(client.app.state, "climate_agent", None)
    with client.websocket_connect(SOCKET) as socket:
        command = {"type": "chat", "request": {"message": "检查配置"}}
        socket.send_json(command)
        assert socket.receive_json()["status"] == 503
        assert client.put(endpoint, json=view).status_code == 200
        replies.append(stream_reply([{"role": "assistant", "content": "配置已更新"}]))
        socket.send_json(command)
        while (event := socket.receive_json())["type"] != "completed":
            assert event["type"] != "error", event
        assert event["response"]["answer"] == "配置已更新"

    changed = {**view, "base_url": "http://localhost:8080/v1", "model_name": "local"}
    assert client.put(endpoint, json=changed).status_code == 422
    assert client.get(endpoint).json()["model_name"] == view["model_name"]
    response = client.put(endpoint, json={**changed, "api_key": ""})
    assert response.json() == {**changed, "has_api_key": False}
    with TestClient(client.app) as restarted:
        assert restarted.get(endpoint).json() == response.json()


def test_settings_validation_never_echoes_api_key(client):
    response = client.put("/api/v1/settings/llm", json={"api_key": "private-test-value"})
    assert response.status_code == 422
    assert "private-test-value" not in response.text
