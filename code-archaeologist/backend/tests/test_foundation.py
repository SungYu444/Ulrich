from __future__ import annotations

from sqlalchemy import create_engine, inspect


def test_health_does_not_need_database(settings, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.db import session as db_session
    from app.main import create_app

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://nobody:nothing@127.0.0.1:1/none")
    get_settings.cache_clear()
    db_session.reset_engine()
    with TestClient(create_app(get_settings())) as c:
        assert c.get("/health").json() == {"status": "ok"}
        r = c.get("/ready")
        assert r.status_code == 503
        assert r.json()["checks"]["database"]["connected"] is False


def test_ready_when_database_migrated(client):
    r = client.get("/ready")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ready"
    assert body["checks"]["database"]["pgvector"] is True
    assert body["checks"]["database"]["migration_revision"]


def test_migrations_create_schema(database_url):
    insp = inspect(create_engine(database_url))
    assert {"repositories", "jobs"} <= set(insp.get_table_names())


def test_request_id_and_security_headers(client):
    r = client.get("/health")
    assert len(r.headers["x-request-id"]) == 32
    assert r.headers["x-content-type-options"] == "nosniff"


def test_unknown_route_uses_error_envelope(client):
    r = client.get("/api/does-not-exist")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "http_error"


def test_body_size_limit(client, settings):
    r = client.post("/api/search", content=b"x" * (settings.max_request_bytes + 1),
                    headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_api_key_required_in_shared_mode(settings, clean_db, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("DEPLOYMENT_MODE", "shared")
    monkeypatch.setenv("API_KEY", "test-key-123456")
    get_settings.cache_clear()
    with TestClient(create_app(get_settings())) as c:
        assert c.get("/health").status_code == 200
        assert c.get("/api/repositories").status_code == 401
        ok = c.get("/api/repositories", headers={"Authorization": "Bearer test-key-123456"})
        assert ok.status_code != 401


def test_shared_mode_without_key_is_rejected(monkeypatch):
    import pytest
    from pydantic import ValidationError

    from app.config import Settings

    monkeypatch.setenv("DEPLOYMENT_MODE", "shared")
    monkeypatch.delenv("API_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
