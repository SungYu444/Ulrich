"""Phase 11 security and privacy checks: secret redaction across the whole API, complete deletion of indexed data,
retention, and credential-safe logging."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, text

from app.config import get_settings
from app.logging_setup import configure_logging, get_logger
from app.maintenance import apply_retention
from tests.test_ingestion import _git, _index, _register
from tests.test_investigations import _investigate

# Built at runtime so that this file never contains a literal token-shaped string.
TOKEN = "ghp_" + "Leak" * 9


def _plant_secrets(path) -> None:
    (path / "src" / "secrets_demo.py").write_text(
        f'"""Upstream client. Uses token {TOKEN} for calls."""\n\n'
        f'def call_upstream(token="{TOKEN}"):\n'
        f'    """Call the API with {TOKEN}."""\n'
        f"    # fallback token: {TOKEN}\n"
        "    return token\n", encoding="utf-8")
    (path / "docs" / "upstream.md").write_text(
        f"# Upstream token {TOKEN}\n\nWe call upstream because the token {TOKEN} grants read access.\n",
        encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", f"Add upstream client {TOKEN}\n\nThe token {TOKEN} is needed so that "
                                     "the upstream sync works.")


def _sweep(client, rid: str) -> dict[str, str]:
    """GET every read endpoint for the repository; returns {endpoint: body}."""
    out: dict[str, str] = {}

    def get(url: str, **params) -> object:
        r = client.get(url, params=params)
        assert r.status_code == 200, (url, r.status_code, r.text[:300])
        out[f"{url}?{params}"] = r.text
        return r.json()

    base = f"/api/repositories/{rid}"
    get("/api/repositories")
    get(base)
    get(f"{base}/index-status")
    get("/api/jobs")
    commits = get(f"{base}/commits", limit=500)
    for c in commits:
        get(f"{base}/commits/{c['sha']}")
    get(f"{base}/commits", path="src/secrets_demo.py")
    get(f"{base}/files")
    for p in ("src/secrets_demo.py", "docs/upstream.md", "docs/configuration.md"):
        get(f"{base}/file", path=p)
        get(f"{base}/related-files", path=p)
    get(f"{base}/history", path="src/secrets_demo.py", start_line=1, end_line=6)
    symbols = get(f"{base}/symbols", path="src/secrets_demo.py")
    get(f"{base}/symbols", q="call_upstream")
    for s in symbols:
        get(f"{base}/symbols/{s['id']}")
        get(f"{base}/symbols/{s['id']}/history")
    get(f"{base}/documents")
    chunks = get(f"{base}/documents/chunks", path="docs/upstream.md")
    for ch in chunks:
        get(f"{base}/documents/chunks/{ch['id']}")
    get(f"{base}/github/status")
    get(f"{base}/pulls")
    get(f"{base}/issues")
    for body in ({"query": "upstream token"},
                 {"query": "Why does call_upstream use a token?", "file_path": "src/secrets_demo.py",
                  "symbol": "call_upstream"}):
        r = client.post("/api/search", json={"repository_id": rid, **body})
        assert r.status_code == 200, r.text
        out[f"search {body}"] = r.text
    res = _investigate(client, rid, "Why does call_upstream need the upstream token?",
                       file_path="src/secrets_demo.py", symbol="call_upstream")
    out["investigation"] = json.dumps(res)
    get(f"/api/investigations/{res['id']}")
    get("/api/investigations", repository_id=rid)
    return out


def test_planted_secret_never_appears_in_any_api_response(client, fixture_repo, fixture_builder):
    path, _ = fixture_repo
    _plant_secrets(path)
    rid = _register(client, path)["id"]
    _index(client, rid)
    bodies = _sweep(client, rid)
    assert len(bodies) > 30
    leaks = [k for k, v in bodies.items() if TOKEN in v or fixture_builder.FAKE_TOKEN in v]
    assert not leaks, "\n".join(leaks)
    # Redaction is visible rather than silent, and the surrounding evidence is still useful.
    assert any("REDACTED" in v for v in bodies.values())
    assert "call_upstream" in bodies["investigation"]


def test_repository_deletion_removes_every_indexed_row(client, fixture_repo, database_url):
    path, _ = fixture_repo
    rid = _register(client, path)["id"]
    _index(client, rid)
    _investigate(client, rid, "Why does export_notes check permissions?", file_path="src/export.py")
    engine = create_engine(database_url)
    try:
        with engine.connect() as c:
            tables = c.execute(text(
                "SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' "
                "AND column_name = 'repository_id' ORDER BY table_name")).scalars().all()
            before = {t: c.execute(text(f'SELECT count(*) FROM "{t}" WHERE repository_id = :r'), {"r": rid}).scalar()  # noqa: S608 - names from information_schema
                      for t in tables}
        populated = {t for t, n in before.items() if n}
        assert {"commits", "files", "symbols", "doc_chunks", "evidence_items", "investigations"} <= populated, before

        assert client.delete(f"/api/repositories/{rid}").status_code == 204
        with engine.connect() as c:
            after = {t: c.execute(text(f'SELECT count(*) FROM "{t}" WHERE repository_id = :r'), {"r": rid}).scalar()  # noqa: S608 - names from information_schema
                     for t in tables}
            orphans = c.execute(text("SELECT count(*) FROM file_contents fc WHERE NOT EXISTS "
                                     "(SELECT 1 FROM files f WHERE f.content_hash = fc.content_hash)")).scalar()
        assert not any(after.values()), after
        assert orphans == 0
        # Deletion never touches the user's working copy.
        assert (path / "src" / "export.py").exists()
    finally:
        engine.dispose()


def test_investigation_retention(client, fixture_repo, database_url, monkeypatch):
    path, _ = fixture_repo
    rid = _register(client, path)["id"]
    _index(client, rid)
    old = _investigate(client, rid, "What does the cache do?")
    new = _investigate(client, rid, "What does the Go server do?")
    engine = create_engine(database_url)
    try:
        with engine.begin() as c:
            c.execute(text("UPDATE investigations SET created_at = :t WHERE id = :i"),
                      {"t": datetime.now(UTC) - timedelta(days=40), "i": old["id"]})
        monkeypatch.setenv("INVESTIGATION_RETENTION_DAYS", "0")
        get_settings.cache_clear()
        assert apply_retention(get_settings()) == {}  # 0 disables retention
        assert client.get(f"/api/investigations/{old['id']}").status_code == 200

        monkeypatch.setenv("INVESTIGATION_RETENTION_DAYS", "30")
        get_settings.cache_clear()
        assert apply_retention(get_settings()) == {"investigations": 1}
        assert client.get(f"/api/investigations/{old['id']}").status_code == 404
        assert client.get(f"/api/investigations/{new['id']}").status_code == 200
    finally:
        get_settings.cache_clear()
        engine.dispose()


def test_logs_redact_secrets_in_messages_fields_and_nested_values(capsys):
    configure_logging("INFO", json_output=True)
    log = get_logger("security-test")
    log.info(f"calling with {TOKEN}", token="raw-value", api_key="k", detail=f"Bearer {TOKEN}",
             stats={"nested": f"value {TOKEN}", "items": [f"x {TOKEN}"]}, authorization="Basic abc")
    logging.getLogger("third.party").warning("stdlib message with %s", TOKEN)
    out = capsys.readouterr().out
    assert TOKEN not in out
    assert "raw-value" not in out and "Basic abc" not in out
    lines = [json.loads(line) for line in out.strip().splitlines()]
    assert lines[0]["token"] == "[REDACTED]" and "REDACTED" in lines[0]["stats"]["nested"]
