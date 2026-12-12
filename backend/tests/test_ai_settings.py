"""Tests for AI provider settings."""


def test_ai_api_key_override_is_write_only(client, db, monkeypatch):
    from backend.config import settings
    from backend.db.models import AppConfig

    monkeypatch.setattr(settings, "PASSWORD", "")
    monkeypatch.setattr(settings, "AI_API_KEY", "")
    monkeypatch.setattr(settings, "SECRET_KEY", "test-secret")

    saved = client.put("/api/settings/ai/flags", json={"api_key": "sk-test"})
    assert saved.status_code == 200
    stored = db.query(AppConfig).filter(AppConfig.key == "ai_api_key_override").first()
    assert stored is not None
    assert stored.value.startswith("enc:")
    assert "sk-test" not in stored.value

    flags = client.get("/api/settings/ai/flags")
    assert flags.status_code == 200
    assert flags.json()["has_api_key"] is True
    assert "sk-test" not in str(flags.json())

    cleared = client.put("/api/settings/ai/flags", json={"clear_api_key": True})
    assert cleared.status_code == 200

    flags = client.get("/api/settings/ai/flags")
    assert flags.json()["has_api_key"] is False


def test_openai_compatible_base_url_normalization_and_health(client, db, monkeypatch):
    import httpx
    from backend.ai.provider import _get_provider_config
    from backend.config import settings

    monkeypatch.setattr(settings, "PASSWORD", "")
    monkeypatch.setattr(settings, "SECRET_KEY", "test-secret")
    monkeypatch.setattr(settings, "AI_PROVIDER", "openai")
    monkeypatch.setattr(settings, "AI_BASE_URL", "http://llm.local:8080/v1/")
    monkeypatch.setattr(settings, "AI_MODEL", "model-22")
    monkeypatch.setattr(settings, "AI_API_KEY", "sk-local")

    cfg = _get_provider_config(db)
    assert cfg["base_url"] == "http://llm.local:8080"

    seen = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"data": [{"id": f"model-{i}"} for i in range(1, 26)]}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url, headers=None):
            seen["url"] = url
            seen["headers"] = headers
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    res = client.get("/api/settings/ai/health")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert len(body["models"]) == 25
    assert "model-25" in body["models"]
    assert seen["url"] == "http://llm.local:8080/v1/models"
    assert seen["headers"] == {"Authorization": "Bearer sk-local"}


def test_openai_stream_handles_empty_usage_choices_and_tool_args():
    import asyncio
    from unittest.mock import patch
    from backend.ai import provider
    from backend.ai.agent import _parse_tool_args

    assert _parse_tool_args("") == {}
    assert _parse_tool_args(None) == {}
    assert _parse_tool_args({"days": 30}) == {"days": 30}
    assert _parse_tool_args('{"days": 7}') == {"days": 7}

    lines = [
        'data: {"choices": [{"delta": {"content": "Hello "}}]}',
        'data: {"choices": [], "usage": {"total_tokens": 10}}',
        'data: {"choices": [{"delta": {"content": "world"}}]}',
        "data: [DONE]",
    ]

    class FakeStreamResponse:
        def raise_for_status(self):
            return None

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aiter_lines(self):
            for line in lines:
                yield line

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return FakeStreamResponse()

    cfg = {
        "base_url": "http://llm.local:8080",
        "chat_path": "/v1/chat/completions",
        "format": "openai",
        "model": "qwen",
        "api_key": "sk-test",
        "provider": "openai",
    }

    async def collect():
        with patch("backend.ai.provider.httpx.AsyncClient", return_value=FakeClient()):
            return [chunk async for chunk in provider._openai_stream(cfg, [], None, 0.3)]

    assert asyncio.run(collect()) == ["Hello ", "world"]
