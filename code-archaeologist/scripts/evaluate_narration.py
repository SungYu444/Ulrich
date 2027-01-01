"""Compare deterministic and LLM narration on the fixture investigation questions.

Runs every question in ``tests/evaluation/fixture_questions.json`` twice: once with the
default deterministic narrator, and once with ``narrator=llm``. All numbers are measured;
nothing is estimated. Results go to ``eval-results/narration-<model>-<timestamp>.json``.

Usage (from ``backend/``, backend already running with an LLM configured)::

    uv run python ../scripts/evaluate_narration.py --base-url http://127.0.0.1:8011

The LLM narrator must be configured on the server (``LLM_PROVIDER``, ``LLM_MODEL``).
The deterministic narrator remains the request default; this script opts in per request.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from run_evaluation import (  # noqa: E402
    DATASET,
    build_fixture,
    index,
    item_keys,
    percentile,
    resolve_keys,
    target_fields,
)

# Content words shorter than this are ignored by the lexical-grounding proxy.
_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9_]{3,}")
_STOP = frozenset("""
that this with from have were been they them then than when what which while
their there these those into over after before about because through during
without within also only just more most some such other into onto upon
does did doing done was were are the and for not but you your our
""".split())

# Phrases taken from the fixture's documented sources, written before the first run.
GOLD_PHRASES = {
    "F01": ["streaming", "middleware", "check_permission"],
    "F02": ["streaming", "middleware", "decorator"],
    "F03": ["streaming", "unauthorized", "middleware"],
    "F04": ["streaming", "unauthorized"],
    "F05": ["streaming", "check_permission"],
    "F06": ["decorator", "permission"],
    "F08": ["require_auth", "permission"],
}


def tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN.findall(text or "") if t.lower() not in _STOP}


def cited_text(claim: dict, evidence: dict[str, dict]) -> str:
    parts = []
    for cid in claim.get("citations") or []:
        item = evidence.get(cid)
        if not item:
            continue
        parts.append(" ".join(str(item.get(k) or "") for k in
                              ("source_key", "title", "excerpt", "path")))
    return " ".join(parts)


def lexical_grounding(claim: dict, evidence: dict[str, dict]) -> dict:
    claim_toks = tokens(claim.get("text", ""))
    cited_toks = tokens(cited_text(claim, evidence))
    if not claim_toks:
        return {"tokens": 0, "overlap": 0, "ratio": None, "grounded": True}
    overlap = len(claim_toks & cited_toks)
    ratio = overlap / len(claim_toks)
    return {"tokens": len(claim_toks), "overlap": overlap, "ratio": round(ratio, 3),
            "grounded": ratio >= 0.5}


def claim_audit(claims: list[dict], evidence: dict[str, dict], rationale: set[str],
                forbidden: list[str]) -> dict:
    cited = [c for claim in claims for c in claim.get("citations", [])]
    invalid = [c for c in cited if c not in evidence]
    uncited = [cl["text"] for cl in claims if cl.get("kind") != "unknown" and not cl.get("citations")]
    grounding = [lexical_grounding(cl, evidence) for cl in claims]
    rationale_cites = []
    unsupported_rationale = []
    for cl in claims:
        keys = set()
        for cid in cl.get("citations") or []:
            if cid in evidence:
                keys |= item_keys(evidence[cid])
        if rationale and keys & rationale:
            rationale_cites.append(cl["text"])
        if cl.get("kind") in ("documented_rationale", "llm") and rationale and not (keys & rationale):
            unsupported_rationale.append(cl["text"])
        if cl.get("kind") in ("documented_rationale", "llm") and not rationale:
            # A why-claim on an undocumented question is unsupported unless it only restates facts
            # already present in the cited evidence. Lexical grounding is recorded separately.
            unsupported_rationale.append(cl["text"])
    text = " ".join(cl.get("text", "") for cl in claims).lower()
    return {
        "claims": len(claims),
        "citations": len(cited),
        "invalid_citations": invalid,
        "uncited_claims": uncited,
        "citation_validity": round(1 - len(invalid) / max(1, len(cited)), 3) if cited or not claims else 1.0,
        "lexically_grounded_claims": sum(1 for g in grounding if g["grounded"]),
        "ungrounded_claims": [claims[i]["text"] for i, g in enumerate(grounding) if not g["grounded"]],
        "grounding": grounding,
        "cites_gold_rationale": bool(rationale_cites) if rationale else None,
        "unsupported_why_claims": unsupported_rationale,
        "forbidden_hits": [f for f in forbidden if f.lower() in text],
        "texts": [cl.get("text", "") for cl in claims],
    }


def investigate(client: httpx.Client, repo_id: str, q: dict, narrator: str) -> tuple[dict, float]:
    t0 = time.perf_counter()
    resp = client.post("/api/investigations", json={
        "repository_id": repo_id, "question": q["question"], "save": False,
        "narrator": narrator, **target_fields(q),
    })
    ms = round((time.perf_counter() - t0) * 1000, 1)
    if resp.status_code not in (200, 201):
        return {"error": f"{resp.status_code}: {resp.text[:400]}"}, ms
    return resp.json(), ms


def phrase_hit(texts: list[str], phrases: list[str] | None) -> bool | None:
    if not phrases:
        return None
    blob = " ".join(texts).lower()
    return all(p.lower() in blob for p in phrases)


def evaluate_question(client: httpx.Client, repo_id: str, q: dict, shas: dict[str, str]) -> dict:
    rationale = resolve_keys(q["rationale"], shas)
    forbidden = q.get("forbidden", [])
    det, det_ms = investigate(client, repo_id, q, "deterministic")
    llm, llm_ms = investigate(client, repo_id, q, "llm")
    row: dict = {"id": q["id"], "question": q["question"], "deterministic_ms": det_ms, "llm_ms": llm_ms}
    if "error" in det:
        row["deterministic_error"] = det["error"]
        return row
    if "error" in llm:
        row["llm_error"] = llm["error"]
        return row

    evidence = {e["id"]: e for e in llm["evidence"]}
    det_audit = claim_audit(det["explanation"], {e["id"]: e for e in det["evidence"]}, rationale, forbidden)
    llm_claims = llm.get("llm_explanation") or []
    llm_audit = claim_audit(llm_claims, evidence, rationale, forbidden) if llm_claims else None
    shown = list(llm["explanation"]) + llm_claims
    shown_audit = claim_audit(shown, evidence, rationale, forbidden)
    narrator = llm.get("narrator") or {}
    phrases = GOLD_PHRASES.get(q["id"])
    row.update({
        "confidence_deterministic": det["confidence"]["classification"],
        "confidence_llm": llm["confidence"]["classification"],
        "confidence_unchanged": det["confidence"]["classification"] == llm["confidence"]["classification"],
        "expected_confidence": q["expected_confidence"],
        "evidence_count": len(evidence),
        "deterministic": det_audit,
        "llm_narrator": narrator,
        "llm_accepted": narrator.get("kind") == "llm",
        "fallback_reason": narrator.get("fallback_reason"),
        "accepted_claims": narrator.get("accepted_claims"),
        "rejected_claims": narrator.get("rejected_claims") or [],
        "llm_claims": llm_audit,
        "shown_after_llm_request": shown_audit,
        "gold_phrases": phrases,
        "deterministic_phrase_hit": phrase_hit(det_audit["texts"], phrases),
        "llm_phrase_hit": phrase_hit((llm_audit or {}).get("texts") or [], phrases) if llm_claims else False,
        "shown_phrase_hit": phrase_hit(shown_audit["texts"], phrases),
        "server_total_ms_deterministic": (det.get("timings_ms") or {}).get("total_ms"),
        "server_total_ms_llm": (llm.get("timings_ms") or {}).get("total_ms"),
    })
    return row


def _mean(values: list[float]) -> float | None:
    return round(statistics.mean(values), 3) if values else None


def summarize(rows: list[dict]) -> dict:
    ok = [r for r in rows if "deterministic_error" not in r and "llm_error" not in r
          and "confidence_deterministic" in r]
    llm_ok = [r for r in ok if r.get("llm_accepted")]
    fallbacks = [r for r in ok if r.get("fallback_reason")]
    det_ms = [r["deterministic_ms"] for r in ok]
    llm_ms = [r["llm_ms"] for r in ok]
    accepted_ms = [r["llm_ms"] for r in llm_ok]

    def collect(path: str, key: str) -> list:
        out = []
        for r in ok:
            block = r.get(path) or {}
            out.extend(block.get(key) or [])
        return out

    llm_claim_rows = [r["llm_claims"] for r in llm_ok if r.get("llm_claims")]
    llm_citations = sum(b["citations"] for b in llm_claim_rows)
    llm_invalid = sum(len(b["invalid_citations"]) for b in llm_claim_rows)
    llm_claims_n = sum(b["claims"] for b in llm_claim_rows)
    grounded = sum(b["lexically_grounded_claims"] for b in llm_claim_rows)
    phrase_scored = [r for r in ok if r.get("gold_phrases")]
    return {
        "questions": len(rows),
        "completed": len(ok),
        "errors": {
            "deterministic": sum("deterministic_error" in r for r in rows),
            "llm": sum("llm_error" in r for r in rows),
        },
        "confidence_unchanged": all(r["confidence_unchanged"] for r in ok) if ok else None,
        "llm_accepted_questions": len(llm_ok),
        "llm_fallback_questions": len(fallbacks),
        "fallback_reasons": sorted({r["fallback_reason"] for r in fallbacks if r.get("fallback_reason")}),
        "accepted_claims": sum(r.get("accepted_claims") or 0 for r in ok),
        "rejected_claims": sum(len(r.get("rejected_claims") or []) for r in ok),
        "deterministic": {
            "citation_validity": _mean([r["deterministic"]["citation_validity"] for r in ok]),
            "uncited_claims": sum(len(r["deterministic"]["uncited_claims"]) for r in ok),
            "invalid_citations": sum(len(r["deterministic"]["invalid_citations"]) for r in ok),
            "forbidden_hits": sum(len(r["deterministic"]["forbidden_hits"]) for r in ok),
            "phrase_hit_rate": _mean([1.0 if r["deterministic_phrase_hit"] else 0.0 for r in phrase_scored]),
            "latency_p50_ms": percentile(det_ms, 50),
            "latency_p95_ms": percentile(det_ms, 95),
        },
        "llm": {
            "citation_validity": round(1 - llm_invalid / max(1, llm_citations), 3) if llm_claim_rows else None,
            "claims": llm_claims_n,
            "invalid_citations": llm_invalid,
            "uncited_claims": sum(len(b["uncited_claims"]) for b in llm_claim_rows),
            "lexically_grounded_rate": round(grounded / llm_claims_n, 3) if llm_claims_n else None,
            "ungrounded_claims": sum(len(b["ungrounded_claims"]) for b in llm_claim_rows),
            "forbidden_hits": sum(len(b["forbidden_hits"]) for b in llm_claim_rows),
            "phrase_hit_rate_when_accepted": _mean(
                [1.0 if r["llm_phrase_hit"] else 0.0 for r in phrase_scored if r.get("llm_accepted")]),
            "latency_p50_ms": percentile(llm_ms, 50),
            "latency_p95_ms": percentile(llm_ms, 95),
            "accepted_latency_p50_ms": percentile(accepted_ms, 50),
            "accepted_latency_p95_ms": percentile(accepted_ms, 95),
        },
        "shown_after_llm_request": {
            "citation_validity": _mean([r["shown_after_llm_request"]["citation_validity"] for r in ok]),
            "uncited_claims": sum(len(r["shown_after_llm_request"]["uncited_claims"]) for r in ok),
            "forbidden_hits": sum(len(r["shown_after_llm_request"]["forbidden_hits"]) for r in ok),
            "phrase_hit_rate": _mean([1.0 if r["shown_phrase_hit"] else 0.0 for r in phrase_scored]),
        },
        "fallback_ids": [r["id"] for r in fallbacks],
        "rejected_examples": [
            {"id": r["id"], "rejected": r["rejected_claims"]}
            for r in ok if r.get("rejected_claims")
        ],
    }


def render(summary: dict, meta: dict) -> str:
    s = summary
    d, llm, shown = s["deterministic"], s["llm"], s["shown_after_llm_request"]
    lines = [
        f"## Narration evaluation {meta['started_at']}",
        "",
        f"- Dataset: `{meta['dataset']}` ({s['questions']} questions)",
        f"- Host: {meta['host']}",
        f"- LLM: {meta['llm_provider']} / {meta['llm_model']}",
        "",
        "| Metric | Deterministic | LLM request |",
        "|---|---|---|",
        f"| Completed questions | {s['completed']} | {s['completed']} |",
        f"| Citation validity | {d['citation_validity']} | shown {shown['citation_validity']}; "
        f"LLM claims {llm['citation_validity']} |",
        f"| Uncited claims | {d['uncited_claims']} | shown {shown['uncited_claims']}; "
        f"LLM claims {llm['uncited_claims']} |",
        f"| Forbidden-text hits | {d['forbidden_hits']} | shown {shown['forbidden_hits']}; "
        f"LLM claims {llm['forbidden_hits']} |",
        f"| Gold-phrase hit rate | {d['phrase_hit_rate']} | shown {shown['phrase_hit_rate']}; "
        f"accepted LLM {llm['phrase_hit_rate_when_accepted']} |",
        f"| Latency p50 / p95 (ms) | {d['latency_p50_ms']} / {d['latency_p95_ms']} | "
        f"{llm['latency_p50_ms']} / {llm['latency_p95_ms']} |",
        f"| LLM accepted / fallback | — | {s['llm_accepted_questions']} / {s['llm_fallback_questions']} |",
        f"| Accepted / rejected LLM claims | — | {s['accepted_claims']} / {s['rejected_claims']} |",
        f"| Lexical grounding of accepted LLM claims | — | {llm['lexically_grounded_rate']} "
        f"({llm['ungrounded_claims']} ungrounded of {llm['claims']}) |",
        f"| Confidence unchanged by LLM | — | {s['confidence_unchanged']} |",
    ]
    if s["fallback_ids"]:
        lines += ["", "Fallback questions: " + ", ".join(s["fallback_ids"])]
        lines += ["Fallback reasons:"] + [f"- {r}" for r in s["fallback_reasons"]]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--workdir", type=Path, default=ROOT / ".data" / "narration-eval-fixture")
    parser.add_argument("--out", type=Path, default=ROOT / "eval-results")
    parser.add_argument("--timeout", type=float, default=360.0)
    args = parser.parse_args()

    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    headers = {"X-API-Key": args.api_key} if args.api_key else {}
    started = datetime.now(UTC).replace(microsecond=0)
    with httpx.Client(base_url=args.base_url, headers=headers, timeout=args.timeout) as client:
        system = client.get("/api/system").raise_for_status().json()
        if system.get("llm", {}).get("provider") in (None, "none"):
            print("Backend LLM_PROVIDER is none; configure a local model before running.", file=sys.stderr)
            return 2
        shas = build_fixture(args.workdir)
        name = f"narration-eval-{started.strftime('%Y%m%d%H%M%S')}"
        repo = client.post("/api/repositories", json={"path": str(args.workdir), "name": name,
                                                      "default_branch": "main"}).raise_for_status().json()
        indexing = index(client, repo["id"], full=True)
        # Warm the model once so the first scored question is not a cold load.
        warm_q = dataset["questions"][0]
        investigate(client, repo["id"], warm_q, "llm")
        rows = [evaluate_question(client, repo["id"], q, shas) for q in dataset["questions"]]
        client.delete(f"/api/repositories/{repo['id']}")

    summary = summarize(rows)
    summary["indexing"] = indexing
    meta = {
        "started_at": started.isoformat(),
        "dataset": DATASET.relative_to(ROOT).as_posix(),
        "base_url": args.base_url,
        "host": f"{platform.system()} {platform.release()}, Python {platform.python_version()}",
        "embedding_provider": system.get("embeddings", {}).get("provider"),
        "llm_provider": system.get("llm", {}).get("provider"),
        "llm_model": system.get("llm", {}).get("model"),
        "llm_local": system.get("llm", {}).get("endpoint_is_local"),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    model = (meta["llm_model"] or "unknown").replace(":", "-").replace("/", "-")
    out_file = args.out / f"narration-{model}-{started.strftime('%Y%m%dT%H%M%SZ')}.json"
    out_file.write_text(json.dumps({"meta": meta, "summary": summary, "questions": rows}, indent=2),
                        encoding="utf-8")
    print(render(summary, meta))
    print(f"\nFull results: {out_file}")
    return 0 if summary["errors"]["deterministic"] == 0 and summary["errors"]["llm"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
