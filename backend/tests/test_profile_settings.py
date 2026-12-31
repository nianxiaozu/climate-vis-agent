from functools import partial
from io import BytesIO
import json

import httpx2
import pytest
from langchain_openai import ChatOpenAI
from PIL import Image

from app.agent import model

SETTINGS = "/api/v1/settings/llm"
AVATAR = "/api/v1/settings/avatar"


@pytest.mark.parametrize("upstream_status, reason", [(200, "连接成功"), (401, "密钥"), (429, "配额")])
def test_probe_uses_the_draft_without_changing_workbench(client, monkeypatch, upstream_status, reason):
    before = client.get(SETTINGS).json()
    live_agent = client.app.state.climate_agent
    draft = {"model_name": "unsaved", "base_url": "https://draft.example/v1", "api_key": "draft-key",
             "reasoning_summary": False}
    calls = []

    def respond(request):
        calls.append(request)
        assert str(request.url) == "https://draft.example/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer draft-key"
        assert json.loads(request.content)["model"] == "unsaved"
        if upstream_status != 200:
            return httpx2.Response(upstream_status, json={"error": {"message": "draft-key"}})
        return httpx2.Response(200, json={"model": "unsaved", "choices": [
            {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "OK"}},
        ]})

    with httpx2.Client(transport=httpx2.MockTransport(respond)) as transport:
        monkeypatch.setattr(model, "ChatOpenAI", partial(ChatOpenAI, http_client=transport))
        result = client.post(SETTINGS + "/test", json=draft)
    assert result.status_code == (200 if upstream_status == 200 else 502), result.text
    assert reason in result.text and "draft-key" not in result.text
    assert len(calls) == 1
    assert client.get(SETTINGS).json() == before
    assert client.app.state.climate_agent is live_agent
    assert not client.app.state.settings_path.exists()


def test_probe_uses_responses_mode_and_protects_saved_key(client, monkeypatch):
    saved = {"model_name": "draft", "base_url": "https://saved.example/v1", "reasoning_summary": True}
    assert client.put(SETTINGS, json={**saved, "api_key": "saved-key"}).is_success

    def respond(request):
        assert request.url.path == "/v1/responses"
        assert request.headers["Authorization"] == "Bearer saved-key"
        assert json.loads(request.content)["reasoning"] == {"summary": "auto"}
        raise httpx2.ReadTimeout("timed out", request=request)

    with httpx2.Client(transport=httpx2.MockTransport(respond)) as transport:
        monkeypatch.setattr(model, "ChatOpenAI", partial(ChatOpenAI, http_client=transport))
        assert client.post(SETTINGS + "/test", json={**saved, "base_url": "https://other.example/v1"}).status_code == 422
        result = client.post(SETTINGS + "/test", json=saved)
        assert result.status_code == 504 and "超时" in result.text
        invalid = client.post(SETTINGS + "/test", json={"api_key": "saved-key"})
        assert invalid.status_code == 422 and "saved-key" not in invalid.text


def test_avatar_replacement_and_invalid_upload_preserve_previous_image(client):
    assert client.get(AVATAR, follow_redirects=False).headers["location"] == "/user-icon.svg"
    for color in ("red", "blue"):
        source = BytesIO()
        Image.new("RGB", (40, 20), color).save(source, "PNG")
        assert client.put(AVATAR, content=source.getvalue()).status_code == 204
        response = client.get(AVATAR)
        assert response.headers["content-type"] == "image/png"
        with Image.open(BytesIO(response.content)) as avatar:
            assert avatar.size == (256, 256)
            assert avatar.convert("RGB").getpixel((0, 0)) == Image.new("RGB", (1, 1), color).getpixel((0, 0))
    assert client.put(AVATAR, content=b"invalid image").status_code == 422
    assert client.put(AVATAR, content=b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
    assert client.get(AVATAR).content == response.content
