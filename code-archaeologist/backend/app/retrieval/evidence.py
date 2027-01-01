"""Builds the unified evidence index from source tables.

Every evidence row is *derived*: it is redacted before storage, carries provenance (source type/key,
path, line range, URL, revision), and is rebuilt idempotently. Rows whose embedding input (title +
body) is unchanged keep their embedding, so refreshes after incremental indexing only embed new or
changed evidence.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Iterator
from typing import Any

from sqlalchemy import Text, all_, bindparam, case, delete, or_, select, true, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import (
    Commit,
    CommitFile,
    DocChunk,
    EvidenceItem,
    GhComment,
    Issue,
    PullRequest,
    Repository,
    Symbol,
)
from app.logging_setup import get_logger
from app.retrieval.ann import ensure_hnsw_indexes
from app.retrieval.embeddings import Embedder, get_embedder
from app.security.redaction import redact

log = get_logger(__name__)

SOURCE_TYPES = ("commit", "pull_request", "issue", "comment", "doc_chunk", "symbol")
_BATCH = 500
_EMBED_BATCH = 64
_MAX_BODY = 60_000
_COMMENT_LABEL = {"issue_comment": "Comment", "review_comment": "Review comment", "review": "Review"}


def _hash(title: str, body: str) -> str:
    return hashlib.sha256(f"{title}\x00{body}".encode()).hexdigest()


def _row(repo_id: uuid.UUID, source_type: str, key: str, title: str, body: str | None, **extra: Any) -> dict:
    title = redact(title or "")[:2000]
    body = redact(body or "")[:_MAX_BODY]
    meta = extra.pop("meta", {})
    return dict(repository_id=repo_id, source_type=source_type, source_key=key, title=title, body=body,
                path=extra.get("path"), start_line=extra.get("start_line"), end_line=extra.get("end_line"),
                url=extra.get("url"), occurred_at=extra.get("occurred_at"),
                meta=json.loads(json.dumps(meta, default=str)), content_hash=_hash(title, body))


def _commit_rows(s: Session, repo: Repository) -> Iterator[dict]:
    base = (f"https://github.com/{repo.github_owner}/{repo.github_repo}/commit/"
            if repo.github_owner and repo.github_repo else None)
    paths: dict[int, list[str]] = {}
    for cid, path in s.execute(select(CommitFile.commit_id, CommitFile.path)
                               .where(CommitFile.repository_id == repo.id).order_by(CommitFile.id)):
        lst = paths.setdefault(cid, [])
        if len(lst) < 100:
            lst.append(path)
    for c in s.scalars(select(Commit).where(Commit.repository_id == repo.id)).yield_per(_BATCH):
        files = paths.get(c.id, [])
        body = c.message + ("\n\nFiles changed:\n" + "\n".join(files) if files else "")
        yield _row(repo.id, "commit", c.sha, c.summary, body, url=base + c.sha if base else None,
                   occurred_at=c.committed_at,
                   meta={"sha": c.sha, "author": c.author_name, "is_merge": c.is_merge, "parents": c.parents,
                         "files_changed": c.files_changed, "paths": files[:20]})


def _github_rows(s: Session, repo: Repository) -> Iterator[dict]:
    pr_numbers = set()
    for p in s.scalars(select(PullRequest).where(PullRequest.repository_id == repo.id)).yield_per(_BATCH):
        pr_numbers.add(p.number)
        yield _row(repo.id, "pull_request", str(p.number), f"PR #{p.number}: {p.title}", p.body, url=p.html_url,
                   occurred_at=p.merged_at or p.created_at,
                   meta={"number": p.number, "state": "merged" if p.merged_at else p.state, "labels": p.labels,
                         "author": p.author_login, "merge_commit_sha": p.merge_commit_sha})
    for i in s.scalars(select(Issue).where(Issue.repository_id == repo.id)).yield_per(_BATCH):
        yield _row(repo.id, "issue", str(i.number), f"Issue #{i.number}: {i.title}", i.body, url=i.html_url,
                   occurred_at=i.created_at,
                   meta={"number": i.number, "state": i.state, "state_reason": i.state_reason, "labels": i.labels,
                         "author": i.author_login})
    for c in s.scalars(select(GhComment).where(GhComment.repository_id == repo.id)).yield_per(_BATCH):
        if not c.body.strip():
            continue
        parent_type = "pull_request" if c.parent_number in pr_numbers or c.kind != "issue_comment" else "issue"
        label = _COMMENT_LABEL.get(c.kind, "Comment")
        yield _row(repo.id, "comment", f"{c.kind}:{c.github_id}",
                   f"{label} on #{c.parent_number} by {c.author_login or 'unknown'}", c.body,
                   path=c.path, start_line=c.line, end_line=c.line, url=c.html_url, occurred_at=c.created_at,
                   meta={"kind": c.kind, "parent_number": c.parent_number, "parent_type": parent_type,
                         "author": c.author_login, "commit_sha": c.commit_sha, "review_state": c.review_state})


def _doc_rows(s: Session, repo: Repository) -> Iterator[dict]:
    for d in s.scalars(select(DocChunk).where(DocChunk.repository_id == repo.id)).yield_per(_BATCH):
        crumbs = " > ".join(d.heading_path) if d.heading_path else d.doc_title
        title = crumbs if crumbs.startswith(d.doc_title) else f"{d.doc_title} > {crumbs}"
        yield _row(repo.id, "doc_chunk", f"{d.file_id}:{d.ordinal}", title, d.content, path=d.path,
                   start_line=d.start_line, end_line=d.end_line,
                   meta={"chunk_id": d.id, "doc_kind": d.doc_kind, "doc_title": d.doc_title, "heading": d.heading,
                         "commit_sha": d.commit_sha, "status": (d.meta or {}).get("status")})


def _symbol_rows(s: Session, repo: Repository) -> Iterator[dict]:
    seen: dict[str, int] = {}
    stmt = select(Symbol).where(Symbol.repository_id == repo.id).order_by(Symbol.stable_key, Symbol.start_line)
    for sym in s.scalars(stmt).yield_per(_BATCH):
        n = seen.get(sym.stable_key, 0)
        seen[sym.stable_key] = n + 1
        key = sym.stable_key if n == 0 else f"{sym.stable_key}:{n}"
        body = sym.signature + (f"\n\n{sym.docstring}" if sym.docstring else "")
        yield _row(repo.id, "symbol", key, f"{sym.kind} {sym.qualified_name}", body, path=sym.path,
                   start_line=sym.start_line, end_line=sym.end_line,
                   meta={"symbol_id": sym.id, "kind": sym.kind, "qualified_name": sym.qualified_name,
                         "name": sym.name, "language": sym.language, "commit_sha": sym.commit_sha})


_BUILDERS = {"commit": _commit_rows, "github": _github_rows, "doc_chunk": _doc_rows, "symbol": _symbol_rows}
_BUILDER_TYPES = {"commit": ("commit",), "github": ("pull_request", "issue", "comment"),
                  "doc_chunk": ("doc_chunk",), "symbol": ("symbol",)}


def _upsert(s: Session, rows: list[dict]) -> int:
    if not rows:
        return 0
    t = EvidenceItem.__table__
    stmt = insert(t).values(rows)
    ex = stmt.excluded
    changed = or_(*[t.c[c].is_distinct_from(ex[c]) for c in
                    ("title", "body", "path", "start_line", "end_line", "url", "occurred_at", "meta", "content_hash")])
    keep = t.c.content_hash == ex.content_hash
    stmt = stmt.on_conflict_do_update(
        constraint="uq_evidence_source",
        set_={**{c: ex[c] for c in ("title", "body", "path", "start_line", "end_line", "url", "occurred_at",
                                     "meta", "content_hash")},
              # Keep the embedding only if the embedded text is unchanged.
              "embedding": case((keep, t.c.embedding), else_=None),
              "embedding_model": case((keep, t.c.embedding_model), else_=None)},
        where=changed)
    return len(s.execute(stmt.returning(t.c.id)).all())


def refresh_evidence(s: Session, repository_id: uuid.UUID, parts: tuple[str, ...] = tuple(_BUILDERS),
                     embed: bool = True) -> dict[str, Any]:
    """Synchronise evidence rows for the given builder parts, then embed pending rows."""
    repo = s.get(Repository, repository_id)
    if repo is None:
        return {}
    started = time.perf_counter()
    stats: dict[str, Any] = {"upserted": 0, "deleted": 0}
    for part in parts:
        keys: dict[str, list[str]] = {t: [] for t in _BUILDER_TYPES[part]}
        batch: list[dict] = []
        for row in _BUILDERS[part](s, repo):
            keys[row["source_type"]].append(row["source_key"])
            batch.append(row)
            if len(batch) >= _BATCH:
                stats["upserted"] += _upsert(s, batch)
                batch = []
        stats["upserted"] += _upsert(s, batch)
        for source_type, ks in keys.items():
            res = s.execute(delete(EvidenceItem).where(
                EvidenceItem.repository_id == repository_id, EvidenceItem.source_type == source_type,
                EvidenceItem.source_key != all_(bindparam("keep_keys", ks, type_=ARRAY(Text))) if ks else true()))
            stats["deleted"] += res.rowcount or 0
    s.flush()
    if embed:
        stats.update(embed_pending(s, repository_id))
        try:
            with s.begin_nested():
                if get_settings().vector_search == "hnsw":
                    stats.update(ensure_hnsw_indexes(s))
        except Exception as exc:  # index build must not fail indexing; exact search still works
            log.warning("hnsw_index_failed", repository_id=str(repository_id), error=redact(str(exc))[:500])
            stats["hnsw_error"] = redact(str(exc))[:500]
    stats["duration_ms"] = round((time.perf_counter() - started) * 1000)
    return stats


def embed_pending(s: Session, repository_id: uuid.UUID, embedder: Embedder | None = None) -> dict[str, Any]:
    embedder = embedder or get_embedder()
    if embedder is None:
        return {"embedded": 0, "embedding_provider": "none"}
    total = 0
    try:
        while True:
            rows = s.execute(select(EvidenceItem.id, EvidenceItem.title, EvidenceItem.body).where(
                EvidenceItem.repository_id == repository_id,
                or_(EvidenceItem.embedding.is_(None), EvidenceItem.embedding_model != embedder.model_id))
                .order_by(EvidenceItem.id).limit(_EMBED_BATCH)).all()
            if not rows:
                break
            vectors = embedder.embed([f"{r.title}\n{r.body[:8000]}" for r in rows])
            for r, v in zip(rows, vectors, strict=True):
                s.execute(update(EvidenceItem).where(EvidenceItem.id == r.id)
                          .values(embedding=v, embedding_model=embedder.model_id))
            total += len(rows)
            s.flush()
    except Exception as exc:  # embedding provider failure must not fail indexing; vector search degrades
        log.warning("embedding_failed", repository_id=str(repository_id), error=redact(str(exc))[:500])
        return {"embedded": total, "embedding_error": redact(str(exc))[:500], "embedding_model": embedder.model_id}
    return {"embedded": total, "embedding_model": embedder.model_id}
