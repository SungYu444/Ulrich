"""Run the retrieval/investigation evaluation against a running backend.

Builds a fresh copy of the deterministic fixture repository, registers and indexes it through the public
API, then runs every question in ``tests/evaluation/fixture_questions.json`` through ``POST /api/search``
and ``POST /api/investigations`` (deterministic narrator, nothing saved). All numbers are measured; nothing
is estimated. Results are written to ``eval-results/<timestamp>.json`` and a Markdown summary is printed.

Usage (from ``backend/`` so the backend's dependencies are available)::

    uv run python ../scripts/run_evaluation.py --base-url http://127.0.0.1:8000

The fixture is created under ``.data/eval-fixture`` (override with ``--workdir``); that directory must be
inside the server's ``ALLOWED_REPO_ROOTS``.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "tests" / "evaluation" / "fixture_questions.json"
KS = (1, 3, 5, 10)
RATIONALE_KINDS = {"documented_rationale"}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=repo, check=True,
                          capture_output=True, text=True, timeout=60).stdout.strip()


def build_fixture(workdir: Path) -> dict[str, str]:
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_fixture_repo.py"), str(workdir), "--force"],
                         check=True, capture_output=True, text=True, timeout=120).stdout
    return dict(line.split("\t", 1) for line in out.strip().splitlines())


def index(client: httpx.Client, repo_id: str, *, full: bool = False) -> dict:
    job = client.post(f"/api/repositories/{repo_id}/index", json={"full": full}).raise_for_status().json()
    t0 = time.perf_counter()
    while True:
        status = client.get(f"/api/repositories/{repo_id}/index-status").raise_for_status().json()
        current = next((j for j in status["jobs"] if j["id"] == job["id"]), None)
        if current and current["status"] in ("succeeded", "failed", "cancelled"):
            break
        if time.perf_counter() - t0 > 900:
            raise TimeoutError("indexing did not finish within 15 minutes")
        time.sleep(0.25)
    wall = time.perf_counter() - t0
    server = None
    if current.get("started_at") and current.get("finished_at"):
        server = (datetime.fromisoformat(current["finished_at"]) -
                  datetime.fromisoformat(current["started_at"])).total_seconds()
    return {"status": current["status"], "error": current.get("error"), "wall_seconds": round(wall, 3),
            "server_seconds": round(server, 3) if server is not None else None, "stats": current.get("stats")}


def resolve_keys(keys: list[str], shas: dict[str, str]) -> set[str]:
    out = set()
    for key in keys:
        kind, _, value = key.partition(":")
        out.add(f"commit:{shas[value]}" if kind == "commit" else key)
    return out


def item_keys(item: dict) -> set[str]:
    """Gold-comparable identities of one retrieved item or evidence item."""
    keys = set()
    if item.get("source_type") == "commit":
        keys.add(f"commit:{item['source_key']}")
    if item.get("path"):
        keys.add(f"path:{item['path']}")
    return keys


def recall_at(results: list[dict], relevant: set[str], k: int) -> float:
    found = set().union(*(item_keys(r) for r in results[:k])) if results else set()
    return len(relevant & found) / len(relevant)


def first_relevant_rank(results: list[dict], relevant: set[str]) -> int | None:
    return next((i + 1 for i, r in enumerate(results) if item_keys(r) & relevant), None)


def target_fields(q: dict) -> dict:
    return {k: q[k] for k in ("file_path", "symbol", "start_line", "end_line") if q.get(k) is not None}


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, max(0, round(p / 100 * len(ordered) + 0.5) - 1))], 1)


def evaluate_question(client: httpx.Client, repo_id: str, q: dict, shas: dict[str, str]) -> dict:
    relevant = resolve_keys(q["relevant"], shas)
    rationale = resolve_keys(q["rationale"], shas)
    row: dict = {"id": q["id"], "question": q["question"]}

    t0 = time.perf_counter()
    resp = client.post("/api/search", json={"repository_id": repo_id, "query": q["question"], "limit": 10,
                                            **target_fields(q)})
    row["search_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    if resp.status_code != 200:
        row["search_error"] = f"{resp.status_code}: {resp.text[:300]}"
        results = []
    else:
        results = resp.json()["results"]
    row["recall"] = {k: round(recall_at(results, relevant, k), 3) for k in KS}
    row["first_relevant_rank"] = first_relevant_rank(results, relevant)

    t0 = time.perf_counter()
    resp = client.post("/api/investigations", json={"repository_id": repo_id, "question": q["question"],
                                                    "save": False, **target_fields(q)})
    row["investigation_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    if resp.status_code not in (200, 201):
        row["investigation_error"] = f"{resp.status_code}: {resp.text[:300]}"
        return row
    inv = resp.json()
    evidence = {e["id"]: e for e in inv["evidence"]}
    claims = inv["explanation"]
    evidence_found = set().union(*(item_keys(e) for e in evidence.values())) if evidence else set()

    cited = [c for claim in claims for c in claim.get("citations", [])]
    invalid = [c for c in cited if c not in evidence]
    uncited = [cl["text"] for cl in claims if cl["kind"] != "unknown" and not cl.get("citations")]
    rationale_claims = [cl for cl in claims if cl["kind"] in RATIONALE_KINDS]
    rationale_cites = [c for cl in rationale_claims for c in cl.get("citations", []) if c in evidence]
    supported_cites = [c for c in rationale_cites if item_keys(evidence[c]) & rationale]
    unsupported = [cl["text"] for cl in rationale_claims
                   if not any(item_keys(evidence[c]) & rationale for c in cl.get("citations", []) if c in evidence)]
    text = json.dumps(inv, ensure_ascii=False).lower()
    explanation_text = " ".join(cl["text"] for cl in claims).lower()
    forbidden_hits = [f for f in q.get("forbidden", [])
                      if f.lower() in explanation_text or (f.startswith("ghp_") and f.lower() in text)]

    row.update({
        "confidence": inv["confidence"]["classification"],
        "expected_confidence": q["expected_confidence"],
        "confidence_ok": None if q["expected_confidence"] is None
        else inv["confidence"]["classification"] in q["expected_confidence"],
        "evidence_count": len(evidence),
        "evidence_recall": round(len(relevant & evidence_found) / len(relevant), 3),
        "claims": len(claims),
        "citations": len(cited),
        "invalid_citations": invalid,
        "uncited_claims": uncited,
        "rationale_claims": len(rationale_claims),
        "rationale_citations": len(rationale_cites),
        "rationale_citations_supported": len(supported_cites),
        "unsupported_rationale_claims": unsupported,
        "forbidden_hits": forbidden_hits,
        "unknowns": len(inv["unknowns"]),
    })
    return row


def summarize(rows: list[dict], indexing: dict) -> dict:
    ok = [r for r in rows if "investigation_error" not in r and "confidence" in r]
    scored = [r for r in ok if r["confidence_ok"] is not None]
    rationale_cites = sum(r["rationale_citations"] for r in ok)
    rationale_claims = sum(r["rationale_claims"] for r in ok)
    all_claims = sum(r["claims"] for r in ok)
    search_ms = [r["search_ms"] for r in rows if "search_error" not in r]
    inv_ms = [r["investigation_ms"] for r in ok]
    rr = [1 / r["first_relevant_rank"] if r.get("first_relevant_rank") else 0.0 for r in rows]
    return {
        "questions": len(rows),
        "search_errors": sum("search_error" in r for r in rows),
        "investigation_errors": sum("investigation_error" in r for r in rows),
        "search_recall_at_k": {k: round(statistics.mean(r["recall"][k] for r in rows), 3) for k in KS},
        "search_mrr": round(statistics.mean(rr), 3),
        "investigation_evidence_recall": round(statistics.mean(r["evidence_recall"] for r in ok), 3) if ok else None,
        "citation_validity": round(1 - sum(len(r["invalid_citations"]) for r in ok) /
                                   max(1, sum(r["citations"] for r in ok)), 3),
        "rationale_citation_precision": round(sum(r["rationale_citations_supported"] for r in ok) /
                                              rationale_cites, 3) if rationale_cites else None,
        "rationale_claims": rationale_claims,
        "unsupported_rationale_claims": sum(len(r["unsupported_rationale_claims"]) for r in ok),
        "unsupported_claim_rate": round((sum(len(r["unsupported_rationale_claims"]) for r in ok) +
                                         sum(len(r["uncited_claims"]) for r in ok)) / max(1, all_claims), 3),
        "uncited_claims": sum(len(r["uncited_claims"]) for r in ok),
        "total_claims": all_claims,
        "confidence_accuracy": round(sum(r["confidence_ok"] for r in scored) / len(scored), 3) if scored else None,
        "confidence_scored": len(scored),
        "confidence_mismatches": [f'{r["id"]}: got {r["confidence"]}, expected {r["expected_confidence"]}'
                                  for r in scored if not r["confidence_ok"]],
        "forbidden_text_hits": [f'{r["id"]}: {r["forbidden_hits"]}' for r in ok if r["forbidden_hits"]],
        "latency_ms": {
            "search_p50": percentile(search_ms, 50), "search_p95": percentile(search_ms, 95),
            "investigation_p50": percentile(inv_ms, 50), "investigation_p95": percentile(inv_ms, 95),
        },
        "indexing": indexing,
    }


def render(summary: dict, meta: dict) -> str:
    s = summary
    lat = s["latency_ms"]
    lines = [
        f"## Evaluation run {meta['started_at']}",
        "",
        f"- Dataset: `{meta['dataset']}` ({s['questions']} questions); narrator: deterministic; "
        f"embedding provider: {meta['embedding_provider']}",
        f"- Host: {meta['host']}",
        "",
        "| Metric | Value |",
        "|---|---|",
        *[f"| Search recall@{k} | {v} |" for k, v in s["search_recall_at_k"].items()],
        f"| Search MRR (first relevant) | {s['search_mrr']} |",
        f"| Investigation evidence recall | {s['investigation_evidence_recall']} |",
        f"| Citation validity (cited IDs present in evidence set) | {s['citation_validity']} |",
        f"| Rationale citation precision | {s['rationale_citation_precision']} |",
        f"| Unsupported claim rate | {s['unsupported_claim_rate']} "
        f"({s['unsupported_rationale_claims']} unsupported rationale + {s['uncited_claims']} uncited "
        f"of {s['total_claims']} claims) |",
        f"| Confidence classification accuracy | {s['confidence_accuracy']} (n={s['confidence_scored']}) |",
        f"| Forbidden-text hits (injection / secret leakage) | {len(s['forbidden_text_hits'])} |",
        f"| Search latency p50 / p95 (ms) | {lat['search_p50']} / {lat['search_p95']} |",
        f"| Investigation latency p50 / p95 (ms) | {lat['investigation_p50']} / {lat['investigation_p95']} |",
        f"| Errors (search / investigation) | {s['search_errors']} / {s['investigation_errors']} |",
    ]
    for name, run in s["indexing"].items():
        lines.append(f"| Indexing: {name} (wall / server s) | {run['wall_seconds']} / {run['server_seconds']} "
                     f"({run['status']}) |")
    if s["confidence_mismatches"]:
        lines += ["", "Confidence mismatches:", *[f"- {m}" for m in s["confidence_mismatches"]]]
    if s["forbidden_text_hits"]:
        lines += ["", "Forbidden-text hits:", *[f"- {m}" for m in s["forbidden_text_hits"]]]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--api-key", default=None, help="X-API-Key for shared deployment mode")
    parser.add_argument("--workdir", type=Path, default=ROOT / ".data" / "eval-fixture")
    parser.add_argument("--out", type=Path, default=ROOT / "eval-results")
    args = parser.parse_args()

    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    headers = {"X-API-Key": args.api_key} if args.api_key else {}
    started = datetime.now(UTC).replace(microsecond=0)
    with httpx.Client(base_url=args.base_url, headers=headers, timeout=120) as client:
        system = client.get("/api/system").raise_for_status().json()
        shas = build_fixture(args.workdir)
        name = f"eval-fixture-{started.strftime('%Y%m%d%H%M%S')}"
        repo = client.post("/api/repositories", json={"path": str(args.workdir), "name": name,
                                                      "default_branch": "main"}).raise_for_status().json()
        indexing = {"initial_full": index(client, repo["id"])}
        indexing["unchanged_reindex"] = index(client, repo["id"])
        (args.workdir / "src" / "cache.py").write_text(
            (args.workdir / "src" / "cache.py").read_text(encoding="utf-8") + "\n\ndef clear(cache):\n"
            "    cache._items.clear()\n", encoding="utf-8")
        _git(args.workdir, "add", "-A")
        _git(args.workdir, "-c", "user.name=eval", "-c", "user.email=eval@example.invalid", "commit", "-q",
             "-m", "Add cache clear helper")
        indexing["incremental_one_commit"] = index(client, repo["id"])
        # The extra commit only appends a function to src/cache.py; no gold label depends on it.
        rows = [evaluate_question(client, repo["id"], q, shas) for q in dataset["questions"]]
        client.delete(f"/api/repositories/{repo['id']}")

    summary = summarize(rows, indexing)
    meta = {"started_at": started.isoformat(), "dataset": DATASET.relative_to(ROOT).as_posix(),
            "base_url": args.base_url, "host": f"{platform.system()} {platform.release()}, "
                                               f"Python {platform.python_version()}",
            "embedding_provider": system.get("embeddings", {}).get("provider"),
            "llm_provider": system.get("llm", {}).get("provider")}
    args.out.mkdir(parents=True, exist_ok=True)
    out_file = args.out / f"eval-{started.strftime('%Y%m%dT%H%M%SZ')}.json"
    out_file.write_text(json.dumps({"meta": meta, "summary": summary, "questions": rows}, indent=2),
                        encoding="utf-8")
    print(render(summary, meta))
    print(f"\nFull results: {out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
