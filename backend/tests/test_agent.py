"""在 HTTP 传输边界模拟模型，执行真实数据检查和周期识别。"""

import json
from collections import deque
from functools import partial
from uuid import UUID, uuid4

import httpx2
import numpy as np
import pytest
import xarray as xr
from langchain_openai import ChatOpenAI

from app.agent import model
from app.agent.runner import MAX_TOOL_CALLS
from app.services.conversation_store import ConversationStore
from app.services.dataset_store import DatasetStore


CHAT = "/api/v1/agent/chat"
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
    replies = deque()
    requests = []

    def complete(outbound: httpx2.Request) -> httpx2.Response:
        assert str(outbound.url) == "https://model.example/v1/chat/completions"
        assert outbound.method == "POST"
        assert outbound.headers.get("Authorization") == (f"Bearer {api_key}" if api_key else None)
        assert outbound.extensions["timeout"]["read"] == 30
        payload = json.loads(outbound.content)
        assert payload["model"] == "test-model"
        requests.append(payload)
        reply = replies.popleft()
        if isinstance(reply, Exception):
            raise reply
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
    assert set(schemas) == {"inspect_dataset", "identify_period"}
    assert schemas["inspect_dataset"]["properties"] == {}
    assert set(schemas["identify_period"]["properties"]) == {"method", "period_range", "significance_level"}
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
    ]})

    response = client.post(CHAT, json=chat_input(dataset_id))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "limit_reached"
    assert body["tool_calls"] == body["results"] == []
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
    replies.append(httpx2.ReadTimeout("test timeout"))
    response = client.post(CHAT, json={"message": "检查数据"})

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "MODEL_TIMEOUT"
    assert len(requests) == 1


def test_persisted_history_grounding_paging_and_per_turn_budget(agent_client, dataset_id, tmp_path):
    client, replies, requests = agent_client
    conversation = str(uuid4())
    assert client.get(CONVERSATIONS).json() == []
    history_path = f"{CONVERSATIONS}/{conversation}/turns"
    payload = {**chat_input(dataset_id), "conversation_id": conversation}
    reads = [tool_call(f"inspect-{i}", "inspect_dataset") for i in range(MAX_TOOL_CALLS - 1)]
    replies.extend([
        {"tool_calls": [*reads, tool_call("period", "identify_period")]},
        {"content": "第一轮识别了信号的周期。"},
        {"tool_calls": [reads[0]]},
        {"content": "第二轮可以引用第一轮结果。"},
    ])

    first = client.post(CHAT, json={**payload, "create_conversation": True})
    assert first.status_code == 200, first.text
    assert len(first.json()["tool_calls"]) == MAX_TOOL_CALLS
    second_text = "刚才的显著性如何？"
    second = client.post(CHAT, json={**payload, "message": second_text})
    assert second.status_code == 200, second.text
    assert [call["id"] for call in second.json()["tool_calls"]] == ["inspect-0"]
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
    replies.append(httpx2.ReadTimeout("test timeout"))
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
