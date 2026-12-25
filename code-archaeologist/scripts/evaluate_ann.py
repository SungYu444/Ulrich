"""Compare exact and HNSW vector search on the deterministic fixture repository.

All numbers are measured; nothing is estimated. The script starts an in-process API against
``DATABASE_URL`` (or a throw-away embedded PostgreSQL), indexes the fixture once, then runs
the same questions with ``VECTOR_SEARCH=exact`` and ``VECTOR_SEARCH=hnsw``.

Usage (from ``backend/``)::

    uv run python ../scripts/evaluate_ann.py
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT / "scripts"))

from run_evaluation import (  # noqa: E402
    build_fixture,
    first_relevant_rank,
    percentile,
    recall_at,
    resolve_keys,
    target_fields,
)

FIXTURE_QUESTIONS = ROOT / "tests" / "evaluation" / "fixture_questions.json"
EMBED_QUERIES = ROOT / "tests" / "evaluation" / "embedding_queries.json"
KS = (1, 3, 5, 10)


def _mean(values: list[float]) -> float | None:
    return round(statistics.mean(values), 3) if values else None


def _prepare_env(database_url: str, repo_root: Path) -> None:
    os.environ["DATABASE_URL"] = database_url
    os.environ["ALLOWED_REPO_ROOTS"] = str(repo_root)
    os.environ["RUN_WORKER_IN_PROCESS"] = "false"
    os.environ["EMBEDDING_PROVIDER"] = "hash"
    os.environ["LLM_PROVIDER"] = "none"
    os.environ["APP_ENV"] = "test"
    os.environ["LOG_JSON"] = "false"
    os.environ.setdefault("VECTOR_SEARCH", "exact")


def _migrate(database_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.attributes["database_url"] = database_url
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")


def _start_embedded() -> tuple[str, object, str]:
    import pgserver

    data_dir = tempfile.mkdtemp(prefix="archaeologist-ann-pg-")
    srv = pgserver.get_server(data_dir, cleanup_mode="stop")
    srv.psql("CREATE DATABASE archaeologist_ann;")
    url = srv.get_uri("archaeologist_ann").replace("postgresql://", "postgresql+psycopg://", 1)
    return url, srv, data_dir


def _set_mode(mode: str) -> None:
    from app.config import get_settings
    from app.retrieval import embeddings

    os.environ["VECTOR_SEARCH"] = mode
    get_settings.cache_clear()
    embeddings._cached.cache_clear()


def _index_repo(client, repo_id: str) -> dict:
    from app.worker import work_once

    job = client.post(f"/api/repositories/{repo_id}/index", json={}).json()
    t0 = time.perf_counter()
    assert work_once()
    wall = time.perf_counter() - t0
    status = client.get(f"/api/repositories/{repo_id}/index-status").json()
    latest = status["jobs"][0]
    assert latest["id"] == job["id"]
    return {"status": latest["status"], "wall_seconds": round(wall, 3), "stats": latest.get("stats")}


def _search(client, repo_id: str, query: str, extra: dict | None = None) -> tuple[dict, float]:
    body = {"repository_id": repo_id, "query": query, "limit": 10, **(extra or {})}
    t0 = time.perf_counter()
    resp = client.post("/api/search", json=body)
    ms = (time.perf_counter() - t0) * 1000
    resp.raise_for_status()
    return resp.json(), ms


def _eval_set(client, repo_id: str, items: list[dict], shas: dict[str, str], *, targeted: bool) -> list[dict]:
    rows = []
    for item in items:
        relevant = resolve_keys(item["relevant"], shas)
        extra = target_fields(item) if targeted else {}
        query = item["question"] if targeted else item["query"]
        body, ms = _search(client, repo_id, query, extra)
        results = body["results"]
        rows.append({
            "id": item["id"],
            "query": query,
            "search_ms": round(ms, 1),
            "server_total_ms": body.get("timings_ms", {}).get("total_ms"),
            "candidates_ms": body.get("timings_ms", {}).get("candidates_ms"),
            "vector_candidates": body.get("generators", {}).get("vector", 0),
            "warnings": body.get("warnings", []),
            "recall": {k: round(recall_at(results, relevant, k), 3) for k in KS},
            "first_relevant_rank": first_relevant_rank(results, relevant),
            "top_keys": [
                (f"commit:{r['source_key']}" if r["source_type"] == "commit" else None) or
                (f"path:{r['path']}" if r.get("path") else f"{r['source_type']}:{r['source_key']}")
                for r in results[:10]
            ],
        })
    return rows


def _summarize(rows: list[dict]) -> dict:
    return {
        "n": len(rows),
        **{f"recall@{k}": _mean([r["recall"][k] for r in rows]) for k in KS},
        "mrr": _mean([(1 / r["first_relevant_rank"] if r["first_relevant_rank"] else 0.0) for r in rows]),
        "search_p50_ms": percentile([r["search_ms"] for r in rows], 50),
        "search_p95_ms": percentile([r["search_ms"] for r in rows], 95),
        "server_p50_ms": percentile([r["server_total_ms"] for r in rows if r["server_total_ms"] is not None], 50),
        "candidates_p50_ms": percentile([r["candidates_ms"] for r in rows if r["candidates_ms"] is not None], 50),
        "vector_generator_nonzero": sum(1 for r in rows if r["vector_candidates"]),
        "fallback_warnings": sum(1 for r in rows if any("exact vector search" in w for w in r["warnings"])),
    }


def _overlap(exact_rows: list[dict], hnsw_rows: list[dict]) -> dict:
    same_top10 = 0
    jaccards = []
    for a, b in zip(exact_rows, hnsw_rows, strict=True):
        sa, sb = set(a["top_keys"]), set(b["top_keys"])
        if a["top_keys"] == b["top_keys"]:
            same_top10 += 1
        union = sa | sb
        jaccards.append(len(sa & sb) / len(union) if union else 1.0)
    return {"identical_top10": same_top10, "n": len(exact_rows),
            "mean_top10_jaccard": _mean(jaccards)}


def _vector_only_latency(database_url: str, repo_id: str, queries: list[str], mode: str) -> dict:
    """Time the vector candidate SQL only (query already embedded)."""
    from sqlalchemy import create_engine, text

    from app.retrieval.embeddings import HashEmbedder

    embedder = HashEmbedder()
    engine = create_engine(database_url)
    times: list[float] = []
    with engine.begin() as conn:
        qv = embedder.embed([queries[0]])[0]
        literal = "[" + ",".join(str(x) for x in qv) + "]"
        if mode == "hnsw":
            conn.execute(text("SELECT set_config('hnsw.ef_search', '100', true)"))
            sql = (
                "SELECT id FROM evidence_items WHERE repository_id = :rid "
                "AND embedding_model = 'hash-v1-384' AND embedding IS NOT NULL "
                "AND vector_dims(embedding) = 384 "
                "ORDER BY embedding::vector(384) <=> CAST(:qv AS vector) LIMIT 50"
            )
        else:
            sql = (
                "SELECT id FROM evidence_items WHERE repository_id = :rid "
                "AND embedding_model = 'hash-v1-384' AND embedding IS NOT NULL "
                "ORDER BY embedding <=> CAST(:qv AS vector), id LIMIT 50"
            )
        # Warm the cache once, then measure.
        conn.execute(text(sql), {"rid": repo_id, "qv": literal}).all()
        for q in queries:
            qv = embedder.embed([q])[0]
            literal = "[" + ",".join(str(x) for x in qv) + "]"
            t0 = time.perf_counter()
            conn.execute(text(sql), {"rid": repo_id, "qv": literal}).all()
            times.append((time.perf_counter() - t0) * 1000)
        plan_sql = "EXPLAIN " + sql
        qv = embedder.embed([queries[0]])[0]
        literal = "[" + ",".join(str(x) for x in qv) + "]"
        plan = [r[0] for r in conn.execute(text(plan_sql), {"rid": repo_id, "qv": literal})]
        n = conn.execute(text(
            "SELECT count(*) FROM evidence_items WHERE repository_id = :rid AND embedding IS NOT NULL"
        ), {"rid": repo_id}).scalar()
    engine.dispose()
    return {"n_evidence": n, "p50_ms": percentile(times, 50), "p95_ms": percentile(times, 95),
            "plan": plan}


def _synthetic_scale(database_url: str, n_rows: int, n_queries: int = 20) -> dict:
    """Insert random 384-d vectors and compare exact vs HNSW SQL on that corpus."""
    import uuid

    from sqlalchemy import create_engine, text

    from app.retrieval.embeddings import HashEmbedder

    repo_id = str(uuid.uuid4())
    engine = create_engine(database_url)
    embedder = HashEmbedder()
    queries = [f"synthetic query {i} permission export cache" for i in range(n_queries)]
    # Hash-embed synthetic documents so distances are comparable to production hash vectors.
    # Uniform random 384-d vectors are nearly equidistant from a sparse hash query, which
    # makes id-overlap against exact search meaningless.
    docs = [f"synthetic document {i} token_{i % 97} cache permission export" for i in range(n_rows)]
    vectors = embedder.embed(docs)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO repositories (id, name, local_path) VALUES (CAST(:id AS uuid), 'ann-synth', :path)"
        ), {"id": repo_id, "path": f"/var/lib/archaeologist/ann-synth-{repo_id}"})
        conn.execute(
            text("""
                INSERT INTO evidence_items (
                    repository_id, source_type, source_key, title, body, content_hash, embedding, embedding_model
                ) VALUES (
                    CAST(:rid AS uuid), 'commit', CAST(:key AS varchar), :title, :body,
                    md5(CAST(:key AS text)), CAST(:embedding AS vector), 'hash-v1-384'
                )
            """),
            [{"rid": repo_id, "key": f"synth-{i}", "title": docs[i], "body": docs[i],
              "embedding": "[" + ",".join(str(x) for x in vectors[i]) + "]"}
             for i in range(n_rows)],
        )
        conn.execute(text("ANALYZE evidence_items"))
    from app.db.session import session_scope
    from app.retrieval.ann import ensure_hnsw_indexes
    with session_scope() as session:
        ensure_hnsw_indexes(session)

    def run(mode: str) -> dict:
        times: list[float] = []
        recalls: list[float] = []
        with engine.begin() as conn:
            if mode == "hnsw":
                conn.execute(text("SELECT set_config('hnsw.ef_search', '100', true)"))
                sql = (
                    "SELECT id FROM evidence_items WHERE repository_id = :rid "
                    "AND embedding_model = 'hash-v1-384' AND embedding IS NOT NULL "
                    "AND vector_dims(embedding) = 384 "
                    "ORDER BY embedding::vector(384) <=> CAST(:qv AS vector) LIMIT 50"
                )
            else:
                sql = (
                    "SELECT id FROM evidence_items WHERE repository_id = :rid "
                    "AND embedding_model = 'hash-v1-384' AND embedding IS NOT NULL "
                    "ORDER BY embedding <=> CAST(:qv AS vector), id LIMIT 50"
                )
            exact_sql = (
                "SELECT id FROM evidence_items WHERE repository_id = :rid "
                "AND embedding_model = 'hash-v1-384' AND embedding IS NOT NULL "
                "ORDER BY embedding <=> CAST(:qv AS vector), id LIMIT 50"
            )
            qv = embedder.embed([queries[0]])[0]
            literal = "[" + ",".join(str(x) for x in qv) + "]"
            conn.execute(text(sql), {"rid": repo_id, "qv": literal}).all()
            plan = [r[0] for r in conn.execute(text("EXPLAIN " + sql), {"rid": repo_id, "qv": literal})]
            for q in queries:
                qv = embedder.embed([q])[0]
                literal = "[" + ",".join(str(x) for x in qv) + "]"
                t0 = time.perf_counter()
                ids = [r[0] for r in conn.execute(text(sql), {"rid": repo_id, "qv": literal})]
                times.append((time.perf_counter() - t0) * 1000)
                if mode == "hnsw":
                    gold = [r[0] for r in conn.execute(text(exact_sql), {"rid": repo_id, "qv": literal})]
                    recalls.append(len(set(ids) & set(gold)) / max(len(gold), 1))
        return {
            "p50_ms": percentile(times, 50),
            "p95_ms": percentile(times, 95),
            "plan": plan,
            "uses_hnsw_index": any("ix_evidence_hnsw_384" in line for line in plan),
            "recall_at_50_vs_exact": _mean(recalls) if recalls else 1.0,
            "corpus": "hash-embedded synthetic documents",
        }

    exact = run("exact")
    hnsw = run("hnsw")
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM repositories WHERE id = CAST(:id AS uuid)"), {"id": repo_id})
    engine.dispose()
    return {"n_rows": n_rows, "n_queries": n_queries, "exact": exact, "hnsw": hnsw}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL"))
    parser.add_argument("--out", type=Path, default=ROOT / "eval-results")
    parser.add_argument("--synthetic-rows", type=int, default=5000,
                        help="Random 384-d rows used to measure planner choice and SQL latency")
    args = parser.parse_args()

    started = datetime.now(UTC).replace(microsecond=0)
    srv = data_dir = None
    database_url = args.database_url
    if not database_url:
        database_url, srv, data_dir = _start_embedded()

    work = Path(tempfile.mkdtemp(prefix="archaeologist-ann-repo-"))
    fixture = work / "fixture"
    _prepare_env(database_url, work)
    _migrate(database_url)

    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.db import session as db_session
    from app.main import create_app

    get_settings.cache_clear()
    db_session.reset_engine()

    fixture_qs = json.loads(FIXTURE_QUESTIONS.read_text(encoding="utf-8"))["questions"]
    embed_qs = json.loads(EMBED_QUERIES.read_text(encoding="utf-8"))["queries"]
    shas = build_fixture(fixture)

    with TestClient(create_app(get_settings())) as client:
        repo = client.post("/api/repositories", json={"path": str(fixture), "name": "ann-eval"}).json()
        indexing = _index_repo(client, repo["id"])
        evidence_count = indexing.get("stats", {}).get("evidence", {})

        modes: dict[str, dict] = {}
        raw: dict[str, dict] = {}
        for mode in ("exact", "hnsw"):
            _set_mode(mode)
            targeted = _eval_set(client, repo["id"], fixture_qs, shas, targeted=True)
            untargeted = _eval_set(client, repo["id"], embed_qs, shas, targeted=False)
            vector_lat = _vector_only_latency(
                database_url, repo["id"], [q["question"] for q in fixture_qs] + [q["query"] for q in embed_qs], mode)
            raw[mode] = {"targeted": targeted, "untargeted": untargeted, "vector_sql": vector_lat}
            modes[mode] = {
                "targeted": _summarize(targeted),
                "untargeted": _summarize(untargeted),
                "vector_sql": {k: vector_lat[k] for k in ("n_evidence", "p50_ms", "p95_ms")},
                "vector_sql_plan": vector_lat["plan"],
            }
        client.delete(f"/api/repositories/{repo['id']}")

    synthetic = _synthetic_scale(database_url, args.synthetic_rows) if args.synthetic_rows > 0 else None
    summary = {
        "exact": modes["exact"],
        "hnsw": modes["hnsw"],
        "targeted_overlap": _overlap(raw["exact"]["targeted"], raw["hnsw"]["targeted"]),
        "untargeted_overlap": _overlap(raw["exact"]["untargeted"], raw["hnsw"]["untargeted"]),
        "synthetic": synthetic,
    }
    meta = {
        "started_at": started.isoformat(),
        "host": f"{platform.system()} {platform.release()}, Python {platform.python_version()}",
        "embedding_provider": "hash",
        "indexing": indexing,
        "evidence": evidence_count,
        "note": "Fixture-scale measurement. Hybrid search includes FTS, keyword, history and rerank, "
                "so vector-mode latency differences can be smaller than vector-SQL differences. "
                "The synthetic corpus checks whether the planner actually uses the HNSW index.",
        "synthetic_rows": args.synthetic_rows,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    out_file = args.out / f"ann-{started.strftime('%Y%m%dT%H%M%SZ')}.json"
    out_file.write_text(json.dumps({"meta": meta, "summary": summary, "runs": raw}, indent=2), encoding="utf-8")

    print(f"ANN comparison {meta['started_at']}  {meta['host']}")
    print(f"Indexed evidence: {evidence_count}")
    print(f"{'mode':<8} {'set':<12} {'R@5':>6} {'R@10':>6} {'MRR':>6} {'search p50/p95':>16} {'vec SQL p50/p95':>16}")
    for mode in ("exact", "hnsw"):
        for label in ("targeted", "untargeted"):
            s = summary[mode][label]
            v = summary[mode]["vector_sql"]
            print(f"{mode:<8} {label:<12} {s['recall@5']!s:>6} {s['recall@10']!s:>6} {s['mrr']!s:>6} "
                  f"{s['search_p50_ms']}/{s['search_p95_ms']:>6} {v['p50_ms']}/{v['p95_ms']}")
        print(f"{mode} vector SQL plan:")
        for line in summary[mode]["vector_sql_plan"]:
            print(f"  {line}")
    print("targeted overlap", summary["targeted_overlap"])
    print("untargeted overlap", summary["untargeted_overlap"])
    if synthetic:
        print(f"synthetic {synthetic['n_rows']} rows, {synthetic['n_queries']} queries")
        for mode in ("exact", "hnsw"):
            block = synthetic[mode]
            print(f"  {mode}: p50/p95 {block['p50_ms']}/{block['p95_ms']} ms; "
                  f"uses_hnsw_index={block['uses_hnsw_index']}; "
                  f"recall@50 vs exact={block['recall_at_50_vs_exact']}")
            for line in block["plan"]:
                print(f"    {line}")
    print(f"\nFull results: {out_file}")

    if srv is not None:
        srv.cleanup()
        import shutil
        shutil.rmtree(data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
