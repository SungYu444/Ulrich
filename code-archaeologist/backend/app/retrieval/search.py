"""Hybrid retrieval over the evidence index. Works without any LLM.

Pipeline (each stage independently testable):

1. **Target resolution** - optional file / symbol / line range -> path lineage, symbol, and the
   commits that touched those lines (``range_history``) or that file.
2. **Candidate generation** - independent ranked lists:
   ``fulltext`` (PostgreSQL tsvector, OR-query ranked by ``ts_rank_cd``), ``keyword`` (exact
   identifier substrings), ``vector`` (pgvector cosine distance), ``target`` (exact symbol / path
   matches), ``history`` (commits touching the target), ``links`` (PRs / issues / review comments
   linked to those commits; explicit links ranked before inferred ones).
3. **Fusion** - weighted Reciprocal Rank Fusion: ``sum_g w_g / (k + rank_g)`` with ``k = 60``.
4. **Rerank** - deterministic feature boosts on the fused top-N (exact symbol mention, path match,
   explicit link, historical proximity): ``score = rrf * (1 + sum(boosts))``.

Every result carries provenance and the signals that produced it.
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Text, and_, any_, bindparam, cast, false, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from app.analysis.relationships import find_symbols, range_history, symbols_at_line
from app.config import get_settings
from app.db.models import EvidenceItem, File, GhComment, IssueLink, PrCommit, Repository, Symbol
from app.gitops.history import GitRepository
from app.ingestion.history_queries import commits_for_paths, path_history
from app.retrieval.ann import hnsw_index_ready, set_hnsw_ef_search
from app.retrieval.embeddings import get_embedder

RRF_K = 60
WEIGHTS = {"fulltext": 1.0, "keyword": 1.0, "vector": 0.7, "target": 1.2, "history": 1.5, "links": 1.5}
BOOSTS = {"exact_symbol": 0.5, "path_match": 0.3, "explicit_link": 0.5, "historical_proximity": 0.2}
PROXIMITY = timedelta(days=30)
PER_GENERATOR = 50
RERANK_POOL = 150
SOURCE_TYPES = ("commit", "pull_request", "issue", "comment", "doc_chunk", "symbol")

_TERM = re.compile(r"[A-Za-z0-9_]+")
_IDENT = re.compile(r"\b(?:[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+|[A-Za-z]+_\w+|[a-z]+[A-Z]\w*|[A-Z][a-z]+[A-Z]\w*)\b")


@dataclass
class SearchRequest:
    query: str
    file_path: str | None = None
    symbol: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    source_types: list[str] | None = None
    limit: int = 20


@dataclass
class Target:
    path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    symbol: dict[str, Any] | None = None
    path_history: list[str] = field(default_factory=list)
    file_exists: bool = False
    history: list[dict[str, Any]] = field(default_factory=list)
    introduced_by: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class _Cand:
    signals: dict[str, int] = field(default_factory=dict)
    relations: list[dict[str, Any]] = field(default_factory=list)


def _symbol_dict(s: Symbol) -> dict[str, Any]:
    return {"id": s.id, "name": s.name, "qualified_name": s.qualified_name, "kind": s.kind, "path": s.path,
            "start_line": s.start_line, "end_line": s.end_line, "stable_key": s.stable_key}


def resolve_target(db: Session, repo: Repository, git: GitRepository | None, req: SearchRequest) -> Target:
    t = Target(path=req.file_path, start_line=req.start_line, end_line=req.end_line or req.start_line)
    if req.symbol:
        found = find_symbols(db, repo.id, req.symbol, path=req.file_path, limit=10)
        exact = [s for s in found if req.symbol in (s.name, s.qualified_name)]
        if req.start_line and req.file_path:
            exact = [s for s in exact if s.start_line <= (t.end_line or 0) and s.end_line >= req.start_line] or exact
        if exact:
            sym = exact[0]
            if len(exact) > 1:
                t.warnings.append(f"symbol '{req.symbol}' is ambiguous ({len(exact)} matches); using "
                                  f"{sym.qualified_name} in {sym.path}")
            t.symbol = _symbol_dict(sym)
            t.path = sym.path
            if not req.start_line:
                t.start_line, t.end_line = sym.start_line, sym.end_line
        else:
            t.warnings.append(f"symbol '{req.symbol}' was not found in the indexed snapshot")
    elif req.file_path and req.start_line:
        inner = symbols_at_line(db, repo.id, req.file_path, req.start_line, t.end_line)
        if inner:
            t.symbol = _symbol_dict(inner[0])

    if not t.path:
        return t
    t.file_exists = db.scalar(select(File.id).where(File.repository_id == repo.id, File.path == t.path,
                                                    File.is_deleted.is_(False))) is not None
    if not t.file_exists:
        t.warnings.append(f"'{t.path}' is not present in the indexed snapshot (deleted, renamed, or excluded)")
    t.path_history = path_history(db, repo.id, t.path)
    if t.start_line and t.file_exists:
        h = range_history(db, repo, git, t.path, t.start_line, t.end_line or t.start_line)
        t.history, t.introduced_by = h["commits"], h["introduced_by"]
        t.warnings.extend(h["warnings"])
        # Most specific evidence first: commits that modified the lines, then blame, then file-level.
        order = {"modified_lines": 0, "last_touched_lines": 1, "modified_file": 2}
        t.history.sort(key=lambda c: (min(order.get(r, 3) for r in c["reasons"]), -c["committed_at"].timestamp()))
    else:
        t.history = [{**r, "reasons": ["modified_file"]} for r in commits_for_paths(db, repo.id, t.path_history,
                                                                                     limit=50)]
    return t


def _type_filter(stmt, types: list[str] | None):
    return stmt.where(EvidenceItem.source_type.in_(types)) if types else stmt


def _ids(db: Session, stmt) -> list[int]:
    return [r[0] for r in db.execute(stmt.limit(PER_GENERATOR))]


def _fulltext(db: Session, repo_id: uuid.UUID, query: str, types: list[str] | None) -> list[int]:
    terms = list(dict.fromkeys(t.lower() for t in _TERM.findall(query) if len(t) > 1))[:32]
    if not terms:
        return []
    tsq = func.to_tsquery("english", " | ".join(terms))
    # Using "simple" too lets path segments and stop-word-like identifiers match the C-weighted part.
    tsq_simple = func.to_tsquery("simple", " | ".join(terms))
    q = tsq.op("||")(tsq_simple)
    stmt = (select(EvidenceItem.id).where(EvidenceItem.repository_id == repo_id, EvidenceItem.tsv.op("@@")(q))
            .order_by(func.ts_rank_cd(EvidenceItem.tsv, q, 32).desc(), EvidenceItem.id))
    return _ids(db, _type_filter(stmt, types))


def _identifiers(req: SearchRequest, target: Target) -> list[str]:
    idents = list(_IDENT.findall(req.query))
    if req.symbol:
        idents.insert(0, req.symbol)
    if target.symbol:
        idents.insert(0, target.symbol["name"])
    return [i for i in dict.fromkeys(idents) if len(i) >= 3][:6]


def _escape_like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _keyword(db: Session, repo_id: uuid.UUID, idents: list[str], types: list[str] | None) -> list[int]:
    if not idents:
        return []
    conds = [or_(EvidenceItem.title.ilike(f"%{_escape_like(i)}%", escape="\\"),
                 EvidenceItem.body.ilike(f"%{_escape_like(i)}%", escape="\\")) for i in idents]
    in_title = or_(*[EvidenceItem.title.ilike(f"%{_escape_like(i)}%", escape="\\") for i in idents])
    stmt = (select(EvidenceItem.id).where(EvidenceItem.repository_id == repo_id, or_(*conds))
            .order_by(in_title.desc(), EvidenceItem.occurred_at.desc().nulls_last(), EvidenceItem.id))
    return _ids(db, _type_filter(stmt, types))


def _vector_filters(repo_id: uuid.UUID, model_id: str, dim: int | None = None):
    conds = [EvidenceItem.repository_id == repo_id, EvidenceItem.embedding_model == model_id,
             EvidenceItem.embedding.is_not(None)]
    if dim is not None:
        conds.append(func.vector_dims(EvidenceItem.embedding) == dim)
    return conds


def _vector_exact(db: Session, repo_id: uuid.UUID, model_id: str, qv: list[float],
                  types: list[str] | None) -> list[int]:
    # Uncast ORDER BY so the planner cannot pick an HNSW expression index.
    stmt = (select(EvidenceItem.id).where(*_vector_filters(repo_id, model_id))
            .order_by(EvidenceItem.embedding.cosine_distance(qv), EvidenceItem.id))
    return _ids(db, _type_filter(stmt, types))


def _vector_hnsw(db: Session, repo_id: uuid.UUID, model_id: str, qv: list[float],
                 types: list[str] | None) -> list[int]:
    dim = len(qv)
    set_hnsw_ef_search(db, get_settings().hnsw_ef_search)
    # Cast and dimension predicate must match the partial expression index.
    # ORDER BY must be only the distance operator; a secondary id sort prevents HNSW use.
    stmt = (select(EvidenceItem.id).where(*_vector_filters(repo_id, model_id, dim))
            .order_by(cast(EvidenceItem.embedding, Vector(dim)).cosine_distance(qv)))
    return _ids(db, _type_filter(stmt, types))


def _vector(db: Session, repo_id: uuid.UUID, query: str, types: list[str] | None, warnings: list[str]) -> list[int]:
    try:
        embedder = get_embedder()
        if embedder is None:
            return []
        qv = embedder.embed([query])[0]
    except Exception as exc:  # degrade to lexical retrieval
        warnings.append(f"vector search unavailable: {type(exc).__name__}")
        return []
    settings = get_settings()
    if settings.vector_search != "hnsw":
        return _vector_exact(db, repo_id, embedder.model_id, qv, types)
    dim = len(qv)
    if not hnsw_index_ready(db, dim):
        warnings.append("hnsw index unavailable; using exact vector search")
        return _vector_exact(db, repo_id, embedder.model_id, qv, types)
    ids = _vector_hnsw(db, repo_id, embedder.model_id, qv, types)
    matching = db.scalar(select(func.count()).select_from(EvidenceItem).where(
        *_vector_filters(repo_id, embedder.model_id, dim),
        *([EvidenceItem.source_type.in_(types)] if types else []))) or 0
    if len(ids) < min(PER_GENERATOR, matching):
        warnings.append("hnsw returned fewer candidates than exact search; using exact vector search")
        return _vector_exact(db, repo_id, embedder.model_id, qv, types)
    return ids


def _target(db: Session, repo_id: uuid.UUID, target: Target, types: list[str] | None) -> list[int]:
    ids: list[int] = []
    if target.symbol:
        ids += [r[0] for r in db.execute(_type_filter(select(EvidenceItem.id).where(
            EvidenceItem.repository_id == repo_id, EvidenceItem.source_type == "symbol",
            EvidenceItem.meta["symbol_id"].astext == str(target.symbol["id"])), types))]
    if target.path_history:
        paths = bindparam("tpaths", target.path_history, type_=ARRAY(Text))
        stmt = select(EvidenceItem.id).where(
            EvidenceItem.repository_id == repo_id, EvidenceItem.path == any_(paths),
            EvidenceItem.source_type.in_(("doc_chunk", "comment", "symbol")))
        if target.start_line:  # prefer items overlapping the requested lines
            overlap = and_(EvidenceItem.start_line <= (target.end_line or target.start_line),
                           func.coalesce(EvidenceItem.end_line, EvidenceItem.start_line) >= target.start_line)
            stmt = stmt.order_by(overlap.desc(), EvidenceItem.start_line)
        ids += _ids(db, _type_filter(stmt, types))
    return list(dict.fromkeys(ids))


def _lookup(db: Session, repo_id: uuid.UUID, keys: list[tuple[str, str]]) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = {}
    by_type: dict[str, list[str]] = {}
    for st, k in keys:
        by_type.setdefault(st, []).append(k)
    for st, ks in by_type.items():
        for i, k in db.execute(select(EvidenceItem.id, EvidenceItem.source_key).where(
                EvidenceItem.repository_id == repo_id, EvidenceItem.source_type == st,
                EvidenceItem.source_key == any_(bindparam(f"k_{st}", ks, type_=ARRAY(Text))))):
            out[(st, k)] = i
    return out


def _history_and_links(db: Session, repo_id: uuid.UUID, target: Target,
                       cands: dict[int, _Cand]) -> tuple[list[int], list[int]]:
    shas = [c["sha"] for c in target.history][:PER_GENERATOR]
    if not shas:
        return [], []
    sha_param = bindparam("shas", shas, type_=ARRAY(Text))
    prs = db.execute(select(PrCommit.pr_number, PrCommit.sha, func.bool_or(PrCommit.explicit),
                            func.array_agg(func.distinct(PrCommit.source)))
                     .where(PrCommit.repository_id == repo_id, PrCommit.sha == any_(sha_param))
                     .group_by(PrCommit.pr_number, PrCommit.sha)).all()
    pr_numbers = list(dict.fromkeys(p[0] for p in prs))
    issue_rows = db.execute(select(IssueLink).where(IssueLink.repository_id == repo_id, or_(
        and_(IssueLink.source_type == "commit", IssueLink.source_ref == any_(sha_param)),
        and_(IssueLink.source_type == "pull_request",
             IssueLink.source_ref == any_(bindparam("prs", [str(n) for n in pr_numbers], type_=ARRAY(Text))))))
    ).scalars().all()
    issue_numbers = list(dict.fromkeys(i.issue_number for i in issue_rows))
    parents = pr_numbers + issue_numbers
    comments = db.scalars(select(GhComment).where(
        GhComment.repository_id == repo_id, GhComment.parent_number.in_(parents) if parents else false())
        .order_by((GhComment.path == any_(bindparam("cp", target.path_history or [""], type_=ARRAY(Text))))
                  .desc().nulls_last(), GhComment.created_at).limit(PER_GENERATOR)).all()

    keys = ([("commit", s) for s in shas] + [("pull_request", str(n)) for n in pr_numbers]
            + [("issue", str(n)) for n in issue_numbers] + [("comment", f"{c.kind}:{c.github_id}") for c in comments])
    idmap = _lookup(db, repo_id, keys)

    history_ids: list[int] = []
    reasons = {c["sha"]: c["reasons"] for c in target.history}
    for sha in shas:
        if (i := idmap.get(("commit", sha))) is not None:
            history_ids.append(i)
            cands.setdefault(i, _Cand()).relations.append(
                {"type": "touches_target", "reasons": reasons.get(sha, []), "explicit": True,
                 "introduced_target": sha == target.introduced_by})

    explicit_links: list[tuple[bool, int, int]] = []  # (explicit, order, id)
    for n, sha, explicit, sources in prs:
        if (i := idmap.get(("pull_request", str(n)))) is not None:
            cands.setdefault(i, _Cand()).relations.append(
                {"type": "pull_request_for_commit", "commit": sha, "explicit": bool(explicit),
                 "sources": sorted(sources)})
            explicit_links.append((bool(explicit), shas.index(sha), i))
    for link in issue_rows:
        if (i := idmap.get(("issue", str(link.issue_number)))) is not None:
            via = "commit" if link.source_type == "commit" else "pull_request"
            cands.setdefault(i, _Cand()).relations.append(
                {"type": f"issue_{link.relation}_via_{via}", "source_ref": link.source_ref, "explicit": link.explicit,
                 "origin": link.origin})
            explicit_links.append((link.explicit, len(shas), i))
    for c in comments:
        if (i := idmap.get(("comment", f"{c.kind}:{c.github_id}"))) is not None:
            on_target = bool(c.path and c.path in target.path_history)
            cands.setdefault(i, _Cand()).relations.append(
                {"type": "comment_on_linked_thread", "parent_number": c.parent_number, "on_target_path": on_target,
                 "explicit": True})
            explicit_links.append((False, len(shas) + (0 if on_target else 1), i))
    explicit_links.sort(key=lambda x: (not x[0], x[1]))
    return history_ids, list(dict.fromkeys(i for _, _, i in explicit_links))


def rrf_fuse(lists: dict[str, list[int]], weights: dict[str, float] = WEIGHTS, k: int = RRF_K) -> dict[int, float]:
    """Weighted Reciprocal Rank Fusion (Cormack et al., 2009): sum over lists of w / (k + rank)."""
    fused: dict[int, float] = {}
    for gen, ids in lists.items():
        for rank, i in enumerate(ids, start=1):
            fused[i] = fused.get(i, 0.0) + weights.get(gen, 1.0) / (k + rank)
    return fused


def _snippet(body: str, terms: list[str], width: int = 320) -> str:
    low = body.lower()
    pos = min((p for p in (low.find(t) for t in terms) if p >= 0), default=0)
    start = max(0, pos - width // 3)
    s = body[start:start + width].strip()
    return ("…" if start > 0 else "") + s + ("…" if start + width < len(body) else "")


def search(db: Session, repo: Repository, git: GitRepository | None, req: SearchRequest) -> dict[str, Any]:
    timings: dict[str, float] = {}
    t0 = time.perf_counter()
    types = [t for t in (req.source_types or []) if t in SOURCE_TYPES] or None
    target = resolve_target(db, repo, git, req)
    timings["resolve_ms"] = (time.perf_counter() - t0) * 1000

    t1 = time.perf_counter()
    cands: dict[int, _Cand] = {}
    history_ids, link_ids = _history_and_links(db, repo.id, target, cands)
    idents = _identifiers(req, target)
    lists: dict[str, list[int]] = {
        "fulltext": _fulltext(db, repo.id, req.query, types),
        "keyword": _keyword(db, repo.id, idents, types),
        "vector": _vector(db, repo.id, req.query, types, target.warnings),
        "target": _target(db, repo.id, target, types),
        "history": history_ids,
        "links": link_ids,
    }
    timings["candidates_ms"] = (time.perf_counter() - t1) * 1000

    # Fusion (weighted RRF).
    t2 = time.perf_counter()
    for gen, ids in lists.items():
        for rank, i in enumerate(ids, start=1):
            cands.setdefault(i, _Cand()).signals[gen] = rank
    fused = rrf_fuse(lists)
    pool = sorted(fused, key=lambda i: (-fused[i], i))[:RERANK_POOL]

    # Rerank (deterministic features).
    rows = {e.id: e for e in db.scalars(select(EvidenceItem).where(EvidenceItem.id.in_(pool)))} if pool else {}
    if types:
        pool = [i for i in pool if rows.get(i) is not None and rows[i].source_type in types]
    hist_times = [c["committed_at"] for c in target.history]
    names = [n for n in {target.symbol["name"] if target.symbol else None, req.symbol} if n]
    name_res = [re.compile(rf"(?<![\w]){re.escape(n)}(?![\w])") for n in names]
    scored: list[tuple[float, int, dict[str, float]]] = []
    for i in pool:
        e = rows.get(i)
        if e is None:
            continue
        c = cands[i]
        boosts: dict[str, float] = {}
        if name_res and any(r.search(e.title) or r.search(e.body) for r in name_res):
            boosts["exact_symbol"] = BOOSTS["exact_symbol"]
        if target.path_history and (e.path in target.path_history or any(
                p in target.path_history for p in (e.meta or {}).get("paths", []))):
            boosts["path_match"] = BOOSTS["path_match"]
        if any(r.get("explicit") and r["type"] != "touches_target" for r in c.relations):
            boosts["explicit_link"] = BOOSTS["explicit_link"]
        if (e.occurred_at and hist_times and "history" not in c.signals
                and any(abs(e.occurred_at - h) <= PROXIMITY for h in hist_times)):
            boosts["historical_proximity"] = BOOSTS["historical_proximity"]
        scored.append((fused[i] * (1 + sum(boosts.values())), i, boosts))
    scored.sort(key=lambda x: (-x[0], x[1]))
    timings["rank_ms"] = (time.perf_counter() - t2) * 1000

    terms = [t.lower() for t in _TERM.findall(req.query) if len(t) > 3] + [n.lower() for n in names]
    results = []
    for rank, (score, i, boosts) in enumerate(scored[:req.limit], start=1):
        e = rows[i]
        results.append({
            "rank": rank, "evidence_id": e.id, "source_type": e.source_type, "source_key": e.source_key,
            "title": e.title, "snippet": _snippet(e.body, terms), "url": e.url, "path": e.path,
            "start_line": e.start_line, "end_line": e.end_line, "occurred_at": e.occurred_at, "meta": e.meta,
            "score": round(score, 6), "fused_score": round(fused[i], 6), "signals": cands[i].signals,
            "boosts": boosts, "relations": cands[i].relations,
        })
    timings["total_ms"] = (time.perf_counter() - t0) * 1000
    return {
        "query": req.query,
        "target": {"path": target.path, "start_line": target.start_line, "end_line": target.end_line,
                   "symbol": target.symbol, "path_history": target.path_history, "file_exists": target.file_exists,
                   "introduced_by": target.introduced_by,
                   "history": [{k: v for k, v in h.items()} for h in target.history[:PER_GENERATOR]]},
        "results": results,
        "generators": {g: len(ids) for g, ids in lists.items()},
        "warnings": target.warnings,
        "timings_ms": {k: round(v, 1) for k, v in timings.items()},
    }
