"""Compare embedding providers on the deterministic fixture repository.

Measures hybrid search (the product path) and vector-only ranking (cosine over stored
evidence embeddings) for a small labelled query set. Also records query-embed latency.
All numbers are measured; nothing is estimated.

Usage (from ``backend/``, backend already running)::

    uv run python ../scripts/evaluate_embeddings.py --base-url http://127.0.0.1:8000

``DATABASE_URL`` must point at the same database the backend uses, so vector-only ranking
can read ``evidence_items``. Results go to ``eval-results/embed-<provider>-<timestamp>.json``.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT / "scripts"))

from run_evaluation import (  # noqa: E402
    build_fixture,
    first_relevant_rank,
    index,
    percentile,
    recall_at,
    resolve_keys,
)

DATASET = ROOT / "tests" / "evaluation" / "embedding_queries.json"
FIXTURE_QUESTIONS = ROOT / "tests" / "evaluation" / "fixture_questions.json"
KS = (1, 3, 5, 10)


def _mean(values: list[float]) -> float | None:
    return round(statistics.mean(values), 3) if values else None


def hybrid_search(client: httpx.Client, repo_id: str, query: str, relevant: set[str]) -> dict:
    t0 = time.perf_counter()
    resp = client.post("/api/search", json={"repository_id": repo_id, "query": query, "limit": 10})
    ms = round((time.perf_counter() - t0) * 1000, 1)
    if resp.status_code != 200:
        return {"search_ms": ms, "error": f"{resp.status_code}: {resp.text[:300]}",
                "recall": {k: 0.0 for k in KS}, "first_relevant_rank": None, "vector_signal": 0}
    body = resp.json()
    results = body["results"]
    return {
        "search_ms": ms,
        "recall": {k: round(recall_at(results, relevant, k), 3) for k in KS},
        "first_relevant_rank": first_relevant_rank(results, relevant),
        "vector_signal": body.get("generators", {}).get("vector", 0),
        "top": [{"rank": r["rank"], "source_type": r["source_type"], "source_key": r["source_key"],
                 "path": r.get("path"), "title": r.get("title"), "signals": r.get("signals")}
                for r in results[:5]],
    }


def load_evidence(engine, repo_id: str) -> list[dict]:
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT id, source_type, source_key, path, title, embedding, embedding_model "
            "FROM evidence_items WHERE repository_id = :rid AND embedding IS NOT NULL"
        ), {"rid": repo_id}).mappings().all()
    return [dict(r) for r in rows]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def as_floats(vec) -> list[float]:
    if vec is None:
        return []
    if isinstance(vec, str):
        return [float(x) for x in vec.strip("[]").split(",") if x]
    return [float(x) for x in vec]


def vector_rank(query_vec: list[float], evidence: list[dict], relevant: set[str]) -> dict:
    scored = []
    for row in evidence:
        vec = as_floats(row["embedding"])
        if len(vec) != len(query_vec):
            continue
        item = {"source_type": row["source_type"], "source_key": row["source_key"], "path": row["path"]}
        scored.append((cosine(query_vec, vec), item, row["title"]))
    scored.sort(key=lambda t: (-t[0], t[1]["source_key"]))
    results = [item for _, item, _ in scored]
    return {
        "recall": {k: round(recall_at(results, relevant, k), 3) for k in KS},
        "first_relevant_rank": first_relevant_rank(results, relevant),
        "candidates": len(results),
        "top": [{"rank": i + 1, "source_type": item["source_type"], "source_key": item["source_key"],
                 "path": item.get("path"), "title": title, "score": round(score, 4)}
                for i, (score, item, title) in enumerate(scored[:5])],
    }


def summarize_rows(rows: list[dict], prefix: str) -> dict:
    ok = [r for r in rows if "error" not in r.get(prefix, r)]
    def metric(name: str, k: int | None = None) -> float | None:
        vals = []
        for r in ok:
            block = r[prefix]
            vals.append(block["recall"][k] if k is not None else (1 / block["first_relevant_rank"]
                                                                  if block.get("first_relevant_rank") else 0.0))
        return _mean(vals)
    out = {f"recall@{k}": metric("recall", k) for k in KS}
    out["mrr"] = metric("mrr")
    if prefix == "hybrid":
        out["search_p50_ms"] = percentile([r["hybrid"]["search_ms"] for r in ok], 50)
        out["search_p95_ms"] = percentile([r["hybrid"]["search_ms"] for r in ok], 95)
        out["vector_generator_nonzero"] = sum(1 for r in ok if r["hybrid"].get("vector_signal"))
    return out


def by_kind(rows: list[dict], prefix: str) -> dict:
    out = {}
    for kind in sorted({r["kind"] for r in rows}):
        out[kind] = summarize_rows([r for r in rows if r["kind"] == kind], prefix)
    return out


def measure_embed_latency(embedder, texts: list[str], repeats: int = 7) -> dict:
    embedder.embed(texts[:1])  # warmup
    samples = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        embedder.embed(texts[:1])
        samples.append((time.perf_counter() - t0) * 1000)
    batch_t0 = time.perf_counter()
    embedder.embed(texts)
    batch_ms = (time.perf_counter() - batch_t0) * 1000
    return {
        "single_p50_ms": percentile(samples, 50),
        "single_p95_ms": percentile(samples, 95),
        "batch_n": len(texts),
        "batch_ms": round(batch_ms, 1),
        "batch_per_item_ms": round(batch_ms / max(1, len(texts)), 2),
        "dim": len(embedder.embed(texts[:1])[0]),
        "model_id": embedder.model_id,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    parser.add_argument("--workdir", type=Path, default=ROOT / ".data" / "embed-eval-fixture")
    parser.add_argument("--out", type=Path, default=ROOT / "eval-results")
    parser.add_argument("--skip-fixture-questions", action="store_true")
    args = parser.parse_args()
    if not args.database_url:
        print("DATABASE_URL or --database-url is required for vector-only ranking", file=sys.stderr)
        return 2

    from app.config import get_settings
    from app.retrieval.embeddings import get_embedder

    get_settings.cache_clear()
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    fixture_qs = [] if args.skip_fixture_questions else json.loads(
        FIXTURE_QUESTIONS.read_text(encoding="utf-8"))["questions"]
    started = datetime.now(UTC).replace(microsecond=0)

    with httpx.Client(base_url=args.base_url, timeout=180) as client:
        system = client.get("/api/system").raise_for_status().json()
        shas = build_fixture(args.workdir)
        name = f"embed-eval-{started.strftime('%Y%m%d%H%M%S')}"
        repo = client.post("/api/repositories", json={"path": str(args.workdir), "name": name,
                                                      "default_branch": "main"}).raise_for_status().json()
        indexing = index(client, repo["id"], full=True)
        repo_id = repo["id"]

        embed_rows = []
        for q in dataset["queries"]:
            relevant = resolve_keys(q["relevant"], shas)
            hybrid = hybrid_search(client, repo_id, q["query"], relevant)
            embed_rows.append({"id": q["id"], "kind": q["kind"], "query": q["query"],
                               "relevant": sorted(relevant), "hybrid": hybrid})

        fixture_rows = []
        for q in fixture_qs:
            relevant = resolve_keys(q["relevant"], shas)
            hybrid = hybrid_search(client, repo_id, q["question"], relevant)
            fixture_rows.append({"id": q["id"], "kind": "fixture", "query": q["question"],
                                 "relevant": sorted(relevant), "hybrid": hybrid})

        engine = create_engine(args.database_url)
        evidence = load_evidence(engine, repo_id)
        engine.dispose()
        client.delete(f"/api/repositories/{repo_id}")

    settings = get_settings()
    embedder = get_embedder()
    latency = None
    if embedder is not None:
        sample_texts = [f"{row['title']}\n{(row.get('title') or '')}" for row in evidence[:32]] or ["query"]
        latency = measure_embed_latency(embedder, sample_texts)
        for row in embed_rows:
            qv = embedder.embed([row["query"]])[0]
            row["vector"] = vector_rank(qv, evidence, set(row["relevant"]))
        for row in fixture_rows:
            qv = embedder.embed([row["query"]])[0]
            row["vector"] = vector_rank(qv, evidence, set(row["relevant"]))

    summary = {
        "indexing": indexing,
        "evidence_embedded": len(evidence),
        "embedding_models": sorted({r["embedding_model"] for r in evidence if r.get("embedding_model")}),
        "embed_latency": latency,
        "embedding_queries": {
            "n": len(embed_rows),
            "hybrid": summarize_rows(embed_rows, "hybrid"),
            "hybrid_by_kind": by_kind(embed_rows, "hybrid"),
            "vector": summarize_rows(embed_rows, "vector") if embedder is not None else None,
            "vector_by_kind": by_kind(embed_rows, "vector") if embedder is not None else None,
        },
        "fixture_questions": {
            "n": len(fixture_rows),
            "hybrid": summarize_rows(fixture_rows, "hybrid") if fixture_rows else None,
            "vector": summarize_rows(fixture_rows, "vector") if fixture_rows and embedder is not None else None,
        },
    }
    meta = {
        "started_at": started.isoformat(),
        "dataset": DATASET.relative_to(ROOT).as_posix(),
        "base_url": args.base_url,
        "host": f"{platform.system()} {platform.release()}, Python {platform.python_version()}",
        "embedding_provider": system.get("embeddings", {}).get("provider"),
        "embedding_model_setting": settings.embedding_model,
        "system_embeddings": system.get("embeddings"),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    provider = meta["embedding_provider"] or "unknown"
    out_file = args.out / f"embed-{provider}-{started.strftime('%Y%m%dT%H%M%SZ')}.json"
    out_file.write_text(json.dumps({"meta": meta, "summary": summary, "queries": embed_rows,
                                    "fixture_questions": fixture_rows}, indent=2), encoding="utf-8")

    print(f"## Embedding evaluation {meta['started_at']}")
    print(f"- Provider: {provider}  model setting: {settings.embedding_model}")
    print(f"- Host: {meta['host']}")
    print(f"- Indexed evidence with embeddings: {len(evidence)}  models: {summary['embedding_models']}")
    print(f"- Indexing wall/server s: {indexing['wall_seconds']} / {indexing['server_seconds']} ({indexing['status']})")
    if latency:
        print(f"- Embed latency single p50/p95 ms: {latency['single_p50_ms']} / {latency['single_p95_ms']}; "
              f"batch {latency['batch_n']} in {latency['batch_ms']} ms; dim {latency['dim']}")
    eq = summary["embedding_queries"]
    print("\n| Set | Mode | R@1 | R@5 | R@10 | MRR |")
    print("|---|---|---|---|---|---|")
    def row(label: str, kind: str, block: dict) -> None:
        print(f"| {label} | {kind} | {block['recall@1']} | {block['recall@5']} | "
              f"{block['recall@10']} | {block['mrr']} |")

    for label, block in (("embedding hybrid", eq["hybrid"]), ("embedding vector", eq["vector"])):
        if block:
            row(label, "all", block)
    for kind, block in (eq.get("hybrid_by_kind") or {}).items():
        row("embedding hybrid", kind, block)
    for kind, block in (eq.get("vector_by_kind") or {}).items():
        row("embedding vector", kind, block)
    fq = summary["fixture_questions"]
    if fq["hybrid"]:
        row("fixture hybrid", "22q", fq["hybrid"])
    if fq["vector"]:
        row("fixture vector", "22q", fq["vector"])
    print(f"\nFull results: {out_file}")
    if indexing["status"] != "succeeded":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
