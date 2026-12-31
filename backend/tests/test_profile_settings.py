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
AVATAR_SELECTION = AVATAR + "/selection"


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
    assert client.get(AVATAR, follow_redirects=False).headers["location"] == "/user-icon1.svg"
    selection = client.get(AVATAR_SELECTION)
    assert selection.json() == {"preset": 1}
    assert selection.headers["cache-control"] == "no-store"
    for format_name, color in (("PNG", "red"), ("JPEG", "green"), ("WEBP", "blue")):
        source = BytesIO()
        Image.new("RGB", (40, 20), color).save(source, format_name)
        with Image.open(BytesIO(source.getvalue())) as original:
            expected_pixel = original.convert("RGB").getpixel((20, 10))
        assert client.put(AVATAR, content=source.getvalue()).status_code == 204
        response = client.get(AVATAR)
        assert response.headers["content-type"] == "image/png"
        with Image.open(BytesIO(response.content)) as avatar:
            assert avatar.size == (256, 256)
            assert avatar.convert("RGB").getpixel((128, 128)) == expected_pixel
    assert client.put(AVATAR, content=b"invalid image").status_code == 422
    assert client.put(AVATAR, content=b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
    assert client.get(AVATAR).content == response.content
    assert client.get(AVATAR_SELECTION).json() == {"preset": None}
    assert client.app.state.settings_path.with_name("user-avatar").read_bytes() == response.content


def test_reset_avatar_restores_default_and_allows_another_upload(client):
    source = BytesIO()
    Image.new("RGB", (32, 32), "blue").save(source, "PNG")
    assert client.put(AVATAR, content=source.getvalue()).status_code == 204
    for _ in range(2):
        assert client.delete(AVATAR).status_code == 204
        response = client.get(AVATAR, follow_redirects=False)
        assert response.is_redirect
        assert response.headers["location"] == "/user-icon1.svg"
        assert response.headers["cache-control"] == "no-store"
        assert client.get(AVATAR_SELECTION).json() == {"preset": 1}
    assert client.put(AVATAR, content=source.getvalue()).status_code == 204
    assert client.get(AVATAR).headers["content-type"] == "image/png"


def test_switches_from_legacy_upload_to_each_preset_and_back_to_upload(client):
    legacy_path = client.app.state.settings_path.with_name("user-avatar.png")
    Image.new("RGB", (256, 256), "blue").save(legacy_path)
    assert client.get(AVATAR).content == legacy_path.read_bytes()
    assert client.get(AVATAR_SELECTION).json() == {"preset": None}

    for preset in range(1, 8):
        assert client.put(f"{AVATAR}/preset/{preset}").status_code == 204
        response = client.get(AVATAR, follow_redirects=False)
        assert response.headers["location"] == f"/user-icon{preset}.svg"
        assert response.headers["cache-control"] == "no-store"
        assert client.get(AVATAR_SELECTION).json() == {"preset": preset}

    assert client.put(f"{AVATAR}/preset/8").status_code == 422
    assert client.get(AVATAR, follow_redirects=False).headers["location"] == "/user-icon7.svg"

    source = BytesIO()
    Image.new("RGB", (1024, 1024), "red").save(source, "PNG")
    assert client.put(AVATAR, content=source.getvalue()).status_code == 204
    assert client.get(AVATAR).headers["content-type"] == "image/png"


@pytest.mark.parametrize("size", [(1025, 32), (32, 1025)])
def test_avatar_rejects_an_over_limit_edge_and_preserves_the_preset(client, size):
    assert client.put(f"{AVATAR}/preset/2").status_code == 204
    source = BytesIO()
    Image.new("RGB", size).save(source, "PNG")
    response = client.put(AVATAR, content=source.getvalue())
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "AVATAR_DIMENSIONS"
    assert client.get(AVATAR, follow_redirects=False).headers["location"] == "/user-icon2.svg"
