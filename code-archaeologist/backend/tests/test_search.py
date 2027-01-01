"""Evidence index + hybrid retrieval: embeddings, RRF fusion, ranking, provenance, incremental refresh."""

from __future__ import annotations

import math

from app.config import get_settings
from app.retrieval import embeddings
from app.retrieval.embeddings import HashEmbedder, is_loopback_url, tokens
from app.retrieval.search import rrf_fuse
from tests.test_github import _sync, fake_github  # noqa: F401  (fixture re-export)
from tests.test_ingestion import _git, _index, _register


def _search(client, repo_id: str, query: str, **kw) -> dict:
    r = client.post("/api/search", json={"repository_id": repo_id, "query": query, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def _rank_of(res: dict, source_type: str, key_prefix: str) -> int | None:
    for r in res["results"]:
        if r["source_type"] == source_type and r["source_key"].startswith(key_prefix):
            return r["rank"]
    return None


def test_hash_embedder_is_deterministic_normalised_and_lexical():
    e = HashEmbedder()
    a, b, c = e.embed(["check permission before streaming export",
                       "export_notes calls check_permission before the stream",
                       "cache ttl seconds configuration"])
    assert a == e.embed(["check permission before streaming export"])[0]
    assert len(a) == 384 and math.isclose(sum(x * x for x in a), 1.0, rel_tol=1e-9)

    def cos(x, y):
        return sum(p * q for p, q in zip(x, y, strict=True))

    assert cos(a, b) > cos(a, c)
    assert {"export_notes", "export", "notes"} <= set(tokens("export_notes"))
    assert {"notecache", "note", "cache"} <= set(tokens("NoteCache"))


def test_rrf_fusion_math_and_weights():
    fused = rrf_fuse({"a": [1, 2], "b": [2, 3]}, weights={"a": 1.0, "b": 2.0}, k=60)
    assert math.isclose(fused[1], 1 / 61)
    assert math.isclose(fused[2], 1 / 62 + 2 / 61)
    assert math.isclose(fused[3], 2 / 62)
    assert sorted(fused, key=lambda i: -fused[i]) == [2, 3, 1]


def test_loopback_detection_for_local_providers():
    assert is_loopback_url("http://localhost:11434") and is_loopback_url("http://127.0.0.1:11434")
    assert is_loopback_url("http://[::1]:11434")
    assert is_loopback_url("http://host.docker.internal:11434")
    assert not is_loopback_url("http://10.0.0.5:11434") and not is_loopback_url("https://ollama.example.com")


def test_ollama_missing_model_is_a_clear_error(monkeypatch):
    from app.config import Settings
    from app.errors import AppError
    from app.retrieval.embeddings import OllamaEmbedder

    class FakeResp:
        status_code = 404
        reason_phrase = "Not Found"
        text = '{"error":"model \'BAAI/bge-small-en-v1.5\' not found"}'

        def json(self):
            return {"error": "model 'BAAI/bge-small-en-v1.5' not found"}

    monkeypatch.setattr("app.retrieval.embeddings.httpx.post", lambda *a, **k: FakeResp())
    settings = Settings(embedding_provider="ollama", embedding_model="BAAI/bge-small-en-v1.5",
                        ollama_base_url="http://127.0.0.1:11434")
    embedder = OllamaEmbedder(settings)
    try:
        embedder.embed(["probe"])
        raise AssertionError("expected embedding_unavailable")
    except AppError as exc:
        assert exc.code == "embedding_unavailable"
        assert "Ollama embed failed (404)" in exc.message
        assert "BAAI/bge-small-en-v1.5" in exc.message
        assert "EMBEDDING_MODEL" in exc.message


def test_remote_ollama_refused_without_cloud_opt_in(monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://203.0.113.10:11434")
    get_settings.cache_clear()
    embeddings._cached.cache_clear()
    try:
        try:
            embeddings.get_embedder()
            raise AssertionError("expected refusal")
        except Exception as exc:  # AppError
            assert getattr(exc, "code", "") == "remote_ai_not_allowed"
    finally:
        get_settings.cache_clear()
        embeddings._cached.cache_clear()


def test_evidence_index_built_and_search_finds_documented_rationale(client, fixture_repo):
    path, shas = fixture_repo
    repo = _register(client, path)
    rid = repo["id"]
    job = _index(client, rid)
    ev = job["stats"]["evidence"]
    assert ev["upserted"] > 0 and ev["embedded"] == ev["upserted"] and ev["embedding_model"] == "hash-v1-384"

    res = _search(client, rid, "Why does export_notes perform a manual permission check instead of the middleware?",
                  file_path="src/export.py", symbol="export_notes")
    t = res["target"]
    assert t["symbol"]["qualified_name"] == "export_notes" and t["file_exists"]
    assert shas["security"] in [h["sha"] for h in t["history"]]
    assert res["generators"]["history"] >= 1 and res["generators"]["fulltext"] > 0
    adr = _rank_of(res, "doc_chunk", "")
    top5 = [(r["source_type"], r["title"]) for r in res["results"][:5]]
    assert any(st == "doc_chunk" and "ADR 0002" in title for st, title in top5), top5
    sec = next(r for r in res["results"] if r["source_type"] == "commit" and r["source_key"] == shas["security"])
    assert sec["rank"] <= 5 and "history" in sec["signals"]
    assert any(rel["type"] == "touches_target" for rel in sec["relations"])
    assert adr is not None
    for r in res["results"]:  # provenance on every item
        assert r["source_type"] and r["source_key"] and r["title"]
        if r["source_type"] in ("doc_chunk", "symbol"):
            assert r["path"] and r["start_line"] and r["end_line"]

    # Without any target the full-text generator alone still finds the security fix.
    res = _search(client, rid, "authorization bypass in streaming export")
    assert _rank_of(res, "commit", shas["security"]) <= 3

    # Exact identifier search via the keyword generator.
    res = _search(client, rid, "Where is NoteCache defined?")
    assert res["generators"]["keyword"] > 0
    assert res["results"][0]["source_type"] == "symbol" and "NoteCache" in res["results"][0]["title"]

    # Targeting the file surfaces the undocumented TTL change through file history.
    res = _search(client, rid, "Why is CACHE_TTL_SECONDS 37?", file_path="src/cache.py")
    assert _rank_of(res, "commit", shas["undocumented"]) <= 5

    # source_types filter
    res = _search(client, rid, "permission check", source_types=["doc_chunk"])
    assert res["results"] and {r["source_type"] for r in res["results"]} == {"doc_chunk"}


def test_search_follows_renames_and_line_ranges(client, fixture_repo):
    path, shas = fixture_repo
    rid = _register(client, path)["id"]
    _index(client, rid)
    sym = client.get(f"/api/repositories/{rid}/symbols", params={"q": "check_permission"}).json()[0]
    res = _search(client, rid, "When was this permission check introduced?", file_path="src/authz.py",
                  start_line=sym["start_line"], end_line=sym["end_line"])
    t = res["target"]
    assert t["symbol"]["name"] == "check_permission"
    assert t["path_history"] == ["src/authz.py", "src/permissions.py"]
    assert t["introduced_by"] == shas["initial"]
    assert shas["initial"] in [h["sha"] for h in t["history"]]


def test_search_with_github_links(client, fixture_repo, fake_github):  # noqa: F811
    path, shas = fixture_repo
    rid = _register(client, path, github_owner="acme", github_repo="notes")["id"]
    _index(client, rid)
    status = _sync(client, rid)
    assert status["jobs"][0]["status"] == "succeeded"
    assert status["jobs"][0]["stats"]["evidence"]["upserted"] > 0

    res = _search(client, rid, "Why is the permission check done manually in the export?",
                  file_path="src/export.py", symbol="export_notes", limit=30)
    pr = next(r for r in res["results"] if r["source_type"] == "pull_request" and r["source_key"] == "12")
    rel = next(x for x in pr["relations"] if x["type"] == "pull_request_for_commit")
    assert rel["explicit"] is True and rel["commit"] == shas["security"] and "merge_commit" in rel["sources"]
    assert pr["boosts"].get("explicit_link") and "links" in pr["signals"]
    assert pr["url"] == "https://github.com/acme/notes/pull/12"
    issue = next(r for r in res["results"] if r["source_type"] == "issue" and r["source_key"] == "11")
    assert any(x["type"].startswith("issue_closes") and x["explicit"] for x in issue["relations"])
    review = next(r for r in res["results"] if r["source_key"] == "review_comment:902")
    assert review["path"] == "src/export.py" and review["relations"][0]["on_target_path"] is True
    assert pr["rank"] <= 8, [(r["rank"], r["source_type"], r["title"]) for r in res["results"][:10]]
    # The commit URL now points at GitHub.
    sec = next(r for r in res["results"] if r["source_key"] == shas["security"])
    assert sec["url"].endswith(f"/acme/notes/commit/{shas['security']}")


def test_evidence_refresh_is_incremental(client, fixture_repo):
    path, _ = fixture_repo
    rid = _register(client, path)["id"]
    first = _index(client, rid)["stats"]["evidence"]
    again = _index(client, rid)["stats"]["evidence"]
    assert again["upserted"] == 0 and again["embedded"] == 0 and again["deleted"] == 0
    assert not first.get("hnsw_indexes")
    assert not again.get("hnsw_indexes")

    (path / "docs" / "caching.md").write_text("# Caching\n\nTTL rationale is unknown.\n")
    _git(path, "add", "-A")
    _git(path, "commit", "-m", "Add caching notes", when="2024-07-01T00:00:00+00:00")
    third = _index(client, rid)["stats"]["evidence"]
    # One new commit + one new doc chunk; nothing else re-embedded.
    assert third["embedded"] == 2, third
    assert first["upserted"] > third["upserted"] >= 2

    _git(path, "rm", "-q", "docs/caching.md")
    _git(path, "commit", "-m", "Remove caching notes", when="2024-07-02T00:00:00+00:00")
    fourth = _index(client, rid)["stats"]["evidence"]
    assert fourth["deleted"] == 1 and fourth["embedded"] == 1


def test_search_validation_and_degradation(client, fixture_repo, monkeypatch):
    path, _ = fixture_repo
    rid = _register(client, path)["id"]
    _index(client, rid)
    bad = [
        {"query": ""},
        {"query": "x", "start_line": 5},
        {"query": "x", "file_path": "a.py", "start_line": 5, "end_line": 2},
        {"query": "x", "source_types": ["secrets"]},
        {"query": "x", "limit": 500},
    ]
    for body in bad:
        assert client.post("/api/search", json={"repository_id": rid, **body}).status_code == 422, body
    r = client.post("/api/search", json={"repository_id": rid, "query": "x", "file_path": "../../etc/passwd"})
    assert r.status_code == 400
    r = client.post("/api/search", json={"repository_id": "00000000-0000-0000-0000-000000000000", "query": "x"})
    assert r.status_code == 404

    res = _search(client, rid, "anything", symbol="does_not_exist")
    assert any("not found" in w for w in res["warnings"])
    res = _search(client, rid, "export", file_path="web/legacy.js")  # deleted file
    assert any("not present" in w for w in res["warnings"]) and res["target"]["history"]

    # Vector generator disabled: search still works lexically.
    monkeypatch.setattr(embeddings, "get_embedder", lambda: None)
    monkeypatch.setattr("app.retrieval.search.get_embedder", lambda: None)
    res = _search(client, rid, "authorization bypass")
    assert res["generators"]["vector"] == 0 and res["results"]


def test_hnsw_index_built_for_hash_embeddings(client, fixture_repo, database_url, monkeypatch):
    from sqlalchemy import create_engine, text

    from app.config import get_settings

    path, shas = fixture_repo
    rid = _register(client, path)["id"]
    monkeypatch.setenv("VECTOR_SEARCH", "hnsw")
    get_settings.cache_clear()
    try:
        ev = _index(client, rid)["stats"]["evidence"]
        assert ev["hnsw_indexes"] == [384]
        engine = create_engine(database_url)
        with engine.connect() as conn:
            names = [r[0] for r in conn.execute(text(
                "SELECT indexname FROM pg_indexes WHERE tablename = 'evidence_items' ORDER BY 1"))]
            definition = conn.execute(text(
                "SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_evidence_hnsw_384'")).scalar()
        engine.dispose()
        assert "ix_evidence_hnsw_384" in names
        assert "hnsw" in definition and "vector(384)" in definition and "vector_cosine_ops" in definition
    finally:
        get_settings.cache_clear()

    # Default VECTOR_SEARCH=exact still finds the documented security sources.
    res = _search(client, rid, "Why does export_notes perform a manual permission check instead of the middleware?",
                  file_path="src/export.py", symbol="export_notes")
    top5 = [(r["source_type"], r["title"]) for r in res["results"][:5]]
    assert any(st == "doc_chunk" and "ADR 0002" in title for st, title in top5), top5
    assert _rank_of(res, "commit", shas["security"]) <= 5
    assert res["generators"]["vector"] > 0


def test_hnsw_search_finds_documented_rationale(client, fixture_repo, monkeypatch):
    from app.config import get_settings

    path, shas = fixture_repo
    rid = _register(client, path)["id"]
    monkeypatch.setenv("VECTOR_SEARCH", "hnsw")
    get_settings.cache_clear()
    _index(client, rid)
    try:
        res = _search(client, rid, "Why does export_notes perform a manual permission check instead of the middleware?",
                      file_path="src/export.py", symbol="export_notes")
        top5 = [(r["source_type"], r["title"]) for r in res["results"][:5]]
        assert any(st == "doc_chunk" and "ADR 0002" in title for st, title in top5), top5
        assert _rank_of(res, "commit", shas["security"]) <= 5
        assert res["generators"]["vector"] > 0
        assert not any("hnsw" in w and "exact" in w for w in res["warnings"])

        res = _search(client, rid, "authorization bypass in streaming export")
        assert _rank_of(res, "commit", shas["security"]) <= 5
        assert res["generators"]["vector"] > 0
    finally:
        get_settings.cache_clear()


def test_hnsw_falls_back_to_exact_when_index_missing(client, fixture_repo, database_url, monkeypatch):
    from sqlalchemy import create_engine, text

    from app.config import get_settings

    path, shas = fixture_repo
    rid = _register(client, path)["id"]
    _index(client, rid)
    engine = create_engine(database_url)
    with engine.begin() as conn:
        conn.execute(text("DROP INDEX IF EXISTS ix_evidence_hnsw_384"))
    engine.dispose()

    monkeypatch.setenv("VECTOR_SEARCH", "hnsw")
    get_settings.cache_clear()
    try:
        res = _search(client, rid, "authorization bypass in streaming export")
        assert res["generators"]["vector"] > 0
        assert _rank_of(res, "commit", shas["security"]) <= 5
        assert any("hnsw index unavailable" in w for w in res["warnings"])
    finally:
        get_settings.cache_clear()


def test_exact_search_query_does_not_use_hnsw_index(client, fixture_repo, database_url, monkeypatch):
    from sqlalchemy import create_engine, text

    from app.config import get_settings

    path, _ = fixture_repo
    rid = _register(client, path)["id"]
    monkeypatch.setenv("VECTOR_SEARCH", "hnsw")
    get_settings.cache_clear()
    try:
        _index(client, rid)
    finally:
        get_settings.cache_clear()
    engine = create_engine(database_url)
    with engine.begin() as conn:
        # Enough rows that a sequential sort is more expensive than the HNSW index.
        conn.execute(text("""
            INSERT INTO evidence_items (
                repository_id, source_type, source_key, title, body, content_hash, embedding, embedding_model
            )
            SELECT CAST(:rid AS uuid), 'commit', 'synth-' || g, 'synth', 'body', md5(g::text),
                   (SELECT embedding FROM evidence_items WHERE repository_id = CAST(:rid AS uuid)
                    AND embedding IS NOT NULL LIMIT 1),
                   'hash-v1-384'
            FROM generate_series(1, 400) AS g
        """), {"rid": rid})
        conn.execute(text("ANALYZE evidence_items"))
        qv = conn.execute(text(
            "SELECT embedding FROM evidence_items WHERE repository_id = CAST(:rid AS uuid) "
            "AND embedding IS NOT NULL LIMIT 1"), {"rid": rid}).scalar()
    with engine.connect() as conn:
        exact_plan = "\n".join(r[0] for r in conn.execute(text(
            "EXPLAIN SELECT id FROM evidence_items WHERE repository_id = :rid "
            "AND embedding_model = 'hash-v1-384' AND embedding IS NOT NULL "
            "ORDER BY embedding <=> CAST(:qv AS vector), id LIMIT 50"
        ), {"rid": rid, "qv": str(qv)}))
        hnsw_plan = "\n".join(r[0] for r in conn.execute(text(
            "EXPLAIN SELECT id FROM evidence_items WHERE repository_id = :rid "
            "AND embedding_model = 'hash-v1-384' AND embedding IS NOT NULL "
            "AND vector_dims(embedding) = 384 "
            "ORDER BY embedding::vector(384) <=> CAST(:qv AS vector) LIMIT 50"
        ), {"rid": rid, "qv": str(qv)}))
    engine.dispose()
    assert "ix_evidence_hnsw_384" not in exact_plan, exact_plan
    assert "ix_evidence_hnsw_384" in hnsw_plan, hnsw_plan
