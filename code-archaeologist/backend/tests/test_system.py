"""GET /api/system describes privacy-relevant configuration without leaking secrets or endpoints."""

from __future__ import annotations


def test_system_reports_local_defaults(client):
    body = client.get("/api/system").json()
    assert body["deployment_mode"] == "local" and body["api_key_required"] is False
    assert body["llm"]["provider"] == "none" and body["llm"]["model"] is None
    assert body["embeddings"] == {"provider": "hash", "model": None, "leaves_machine": False,
                                  "vector_search": "exact"}
    assert body["github"] == {"token_configured": False, "oauth_configured": False,
                              "oauth_connected": False, "oauth_login": None}


def test_system_never_returns_secrets_or_urls(settings, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("LLM_MODEL", "some-model")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("LLM_API_KEY", "sk-test-llm-secret")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_testsecretvalue")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as c:
            r = c.get("/api/system")
    finally:
        get_settings.cache_clear()
    assert r.status_code == 200
    text = r.text
    for leaked in ("sk-test-llm-secret", "ghp_testsecretvalue", "llm.example.com", "postgresql"):
        assert leaked not in text
    body = r.json()
    assert body["llm"]["endpoint_is_local"] is False and body["llm"]["model"] == "some-model"
    assert body["github"]["token_configured"] is True