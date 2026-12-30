"""在 HTTP 传输边界模拟模型，执行真实的数据工具。"""

import json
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
    year = 2000 + np.arange(256) * 2
    signal = np.sin(2 * np.pi * (year - year[0]) / 32)
    data = xr.Dataset(
        {"signal": ("year", signal)},
        coords={"year": ("year", year, {"units": "year"})},
    )
    return store.save_derived_dataset(data, "signal.nc").dataset_id


@pytest.fixture
def agent_client(monkeypatch, request):
    api_key = "" if getattr(request, "param", False) else "mock-key"
    monkeypatch.setenv("LLM_MODEL_NAME", "test-model")
    monkeypatch.setenv("LLM_BASE_URL", "https://model.example/v1/")
    monkeypatch.setenv("LLM_API_KEY", api_key)
    monkeypatch.setenv("LLM_REASONING_SUMMARY", "")
    replies = deque()
    requests = []

    def complete(outbound: httpx2.Request) -> httpx2.Response:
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
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


def chat_input(dataset_id: str, *, time_dimension: bool = True) -> dict:
    return {
        "message": "先检查当前数据，再识别周期。",
        "context": {
            "dataset_id": dataset_id,
            "selection": {"variable": "signal", "dimensions": {"time": "year"} if time_dimension else {}},
        },
    }


class ChatChunks(httpx2.SyncByteStream):
    def __init__(self, deltas, finish="stop", pause_after=None):
        self.deltas = deltas
        self.finish = finish
        self.pause_after = pause_after

    def __iter__(self):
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
    return httpx2.Response(200, headers={"content-type": "text/event-stream"},
                           stream=ChatChunks(deltas, finish, pause_after))


def test_websocket_streams_while_model_and_tool_are_running(agent_client, dataset_id, store, monkeypatch, tmp_path):
    client, replies, requests = agent_client
    allow_tool = Event()
    allow_answer = Event()
    read_metadata = store.get_metadata

    def delayed_metadata(identifier):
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
    monkeypatch.setenv("LLM_MODEL_NAME", "test-model")
    monkeypatch.setenv("LLM_BASE_URL", "https://model.example/v1/")
    monkeypatch.setenv("LLM_API_KEY", "mock-key")
    monkeypatch.setenv("LLM_REASONING_SUMMARY", "auto")

    def respond(outbound):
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
        "summarize_series", "power_spectrum", "wavelet_analysis", "preview_preprocessing", "spatial_analysis",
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
    assert json.loads(requests[2]["messages"][-2]["content"])["historical_results"] == [model_summary]


@pytest.fixture
def spatial_dataset(store):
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
    assert json.loads(requests[-1]["messages"][-2]["content"])["historical_results"] == [summary]


def test_spatial_analysis_uses_cross_file_context_and_same_file_reference(agent_client, spatial_dataset, store):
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
    client, replies, _ = agent_client
    dataset_id, _, _ = spatial_dataset
    payload = {
        "message": "标准化之后执行 EOF",
        "context": {"dataset_id": dataset_id, "selection": {
            "variable": "temperature", "dimensions": {"time": "year", "lat": "latitude", "lon": "longitude"},
        }},
    }

    def use_preview(request):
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
    assert json.loads(requests[2]["messages"][-2]["content"])["historical_results"] == summaries


def test_chat_can_chain_preprocessing_into_wavelet_and_compare_to_raw(agent_client, store):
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
        ]},
        {"content": "已沿用上一轮预处理结果。"},
        {"tool_calls": [tool_call("foreign", "wavelet_analysis", upstream)]},
        {"content": "当前对话找不到这个预处理结果。"},
    ])
    followup = client.post(CHAT, json={**payload, "message": "用上一次的预处理结果再做小波"})
    assert followup.status_code == 200, followup.text
    assert followup.json()["results"][0]["data"] == {**chain["data"], "cache_hit": True}
    assert followup.json()["tool_calls"][1]["error"]["code"] == "ANALYSIS_REQUIRES_1D"
    assert preview["result_id"] in requests[3]["messages"][-2]["content"]

    other = client.post(CHAT, json={**payload, "conversation_id": str(uuid4()), "create_conversation": True})
    assert other.status_code == 200, other.text
    assert other.json()["results"] == []
    assert other.json()["tool_calls"][0]["error"]["code"] == "INPUT_RESULT_NOT_FOUND"


def test_chat_analysis_tools_report_invalid_arguments_and_missing_time(agent_client, dataset_id):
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
    evidence = json.loads(requests[2]["messages"][-2]["content"])["historical_results"]
    assert [item["tool"] for item in evidence] == ["plot_time_series", "plot_spatial_field"]
    assert all("values" not in item for item in evidence)


def test_chat_plot_requests_variable_when_ambiguous_and_reports_selection_errors(agent_client, store):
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
    client, replies, _ = agent_client
    replies.append({"tool_calls": [tool_call("same", "inspect_dataset")] * 2})

    response = client.post(CHAT, json=chat_input(dataset_id))

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "MODEL_ERROR"


@pytest.mark.parametrize("agent_client", [True], indirect=True)
def test_chat_supports_compatible_endpoint_without_api_key(agent_client):
    client, replies, _ = agent_client
    replies.append({"content": "请先选择数据集。"})

    response = client.post(CHAT, json={"message": "检查数据"})

    assert response.status_code == 200, response.text
    assert response.json()["answer"] == "请先选择数据集。"


def test_chat_reports_unconfigured_model(monkeypatch, request):
    monkeypatch.setenv("LLM_MODEL_NAME", "")
    client = request.getfixturevalue("client")

    response = client.post(CHAT, json={"message": "检查数据"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "AGENT_NOT_CONFIGURED"


def test_chat_reports_upstream_timeout(agent_client):
    client, replies, requests = agent_client
    replies.extend(httpx2.ReadTimeout("test timeout") for _ in range(4))
    response = client.post(CHAT, json={"message": "检查数据"})

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "MODEL_TIMEOUT"
    assert len(requests) == 4


def test_persisted_history_grounding_paging_and_per_turn_budget(agent_client, dataset_id, tmp_path):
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
    evidence = json.loads(followup[2]["content"])["historical_results"][-1]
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


def test_failed_turn_is_readable_and_unknown_conversation_does_not_call_model(agent_client):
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
    client, _, requests = agent_client
    assert client.post(CONVERSATIONS).status_code == 405
    assert client.post(CHAT, json={
        "message": "  ", "conversation_id": str(uuid4()), "create_conversation": True,
    }).status_code == 422
    assert client.post(CHAT, json={"message": "检查数据", "create_conversation": True}).status_code == 422
    assert client.get(CONVERSATIONS).json() == []
    assert requests == []


def test_delete_conversation_removes_its_turns_and_rejects_deleting_a_busy_session(agent_client, tmp_path):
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
