"""GitHub OAuth start, callback, token storage, and disconnect."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import httpx

from app.github import oauth


def _configure(monkeypatch):
    monkeypatch.setenv("GITHUB_CLIENT_ID", "client-id")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("GITHUB_API_URL", "https://api.github.test")
    monkeypatch.setenv("GITHUB_OAUTH_BASE_URL", "https://github.test")
    monkeypatch.setenv("GITHUB_OAUTH_FRONTEND_URL", "http://127.0.0.1:5173/settings")
    from app.config import get_settings

    get_settings.cache_clear()


def test_oauth_start_requires_configuration(client):
    r = client.post("/api/github/oauth/start")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "github_oauth_not_configured"


def test_oauth_callback_stores_encrypted_token_and_never_returns_it(client, monkeypatch):
    _configure(monkeypatch)
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path == "/login/oauth/access_token":
            return httpx.Response(200, json={"access_token": "gho_oauth_secret_token", "scope": "repo"})
        if req.url.path == "/user":
            assert req.headers["authorization"] == "Bearer gho_oauth_secret_token"
            return httpx.Response(200, json={"login": "octocat"})
        return httpx.Response(404)

    oauth.transport = httpx.MockTransport(handler)
    try:
        start = client.post("/api/github/oauth/start")
        assert start.status_code == 200
        url = start.json()["authorize_url"]
        state = parse_qs(urlsplit(url).query)["state"][0]
        assert "client-secret" not in url

        bad = client.get("/api/github/oauth/callback", params={"code": "abc", "state": "nope"}, follow_redirects=False)
        assert bad.status_code == 302 and "github=error" in bad.headers["location"]

        done = client.get("/api/github/oauth/callback", params={"code": "abc", "state": state}, follow_redirects=False)
        assert done.status_code == 302 and "github=connected" in done.headers["location"]
        assert "gho_oauth_secret_token" not in done.headers["location"]

        status = client.get("/api/github/oauth/status").json()
        assert status == {"oauth_configured": True, "connected": True, "login": "octocat", "scope": "repo"}
        system = client.get("/api/system")
        assert "gho_oauth_secret_token" not in system.text
        assert system.json()["github"]["oauth_login"] == "octocat"
        assert system.json()["github"]["token_configured"] is True

        again = client.get("/api/github/oauth/callback", params={"code": "abc", "state": state}, follow_redirects=False)
        assert "github=error" in again.headers["location"]

        gone = client.post("/api/github/oauth/disconnect")
        assert gone.json() == {"connected": False}
        assert client.get("/api/github/oauth/status").json()["connected"] is False
    finally:
        oauth.transport = None
        from app.config import get_settings

        get_settings.cache_clear()


def test_shared_mode_allows_oauth_callback_without_api_key(settings, clean_db, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("DEPLOYMENT_MODE", "shared")
    monkeypatch.setenv("API_KEY", "test-key-123456")
    get_settings.cache_clear()
    with TestClient(create_app(get_settings())) as c:
        assert c.post("/api/github/oauth/start").status_code == 401
        callback = c.get("/api/github/oauth/callback", follow_redirects=False)
        assert callback.status_code == 302
        assert "github=error" in callback.headers["location"]
