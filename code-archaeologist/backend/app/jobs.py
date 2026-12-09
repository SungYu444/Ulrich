"""Durable, database-backed job queue (see ADR 0002)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Job
from app.db.session import session_scope
from app.errors import ConflictError
from app.security.redaction import redact

JOB_KINDS = {"index", "github_sync"}


def enqueue(session: Session, repository_id: uuid.UUID, kind: str, params: dict[str, Any]) -> Job:
    if kind not in JOB_KINDS:
        raise ValueError(f"unknown job kind {kind}")
    job = Job(repository_id=repository_id, kind=kind, params=params, status="queued")
    session.add(job)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError(f"A {kind} job is already queued or running for this repository") from exc
    return job


def claim_next(session: Session) -> uuid.UUID | None:
    row = session.execute(text(
        """
        UPDATE jobs SET status = 'running', started_at = now(), heartbeat_at = now(),
                        attempts = attempts + 1, error = NULL
        WHERE id = (SELECT id FROM jobs WHERE status = 'queued'
                    ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
        RETURNING id
        """)).first()
    session.commit()
    return row[0] if row else None


def recover_stale(session: Session, stale_seconds: int, max_attempts: int) -> int:
    result = session.execute(text(
        """
        UPDATE jobs SET
            status = CASE WHEN attempts >= :max_attempts THEN 'failed' ELSE 'queued' END,
            error = 'Worker stopped responding (heartbeat timeout)',
            finished_at = CASE WHEN attempts >= :max_attempts THEN now() ELSE NULL END
        WHERE status = 'running' AND heartbeat_at < now() - make_interval(secs => :stale)
        """), {"max_attempts": max_attempts, "stale": stale_seconds})
    session.commit()
    return result.rowcount or 0


@dataclass
class JobContext:
    job_id: uuid.UUID
    repository_id: uuid.UUID
    kind: str
    params: dict[str, Any]
    stats: dict[str, Any] = field(default_factory=dict)

    def progress(self, **values: Any) -> None:
        """Persist progress and heartbeat in an independent short transaction."""
        with session_scope() as s:
            job = s.get(Job, self.job_id)
            if job is None:
                return
            merged = dict(job.progress or {})
            merged.update(values)
            job.progress = merged
            job.heartbeat_at = datetime.now(UTC)


Handler = Callable[[JobContext], dict[str, Any]]
_HANDLERS: dict[str, Handler] = {}
_LOADED = False


def register_handler(kind: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        _HANDLERS[kind] = fn
        return fn

    return deco


def get_handler(kind: str) -> Handler | None:
    global _LOADED
    if not _LOADED:
        import importlib

        for module in ("app.ingestion.indexer", "app.github.sync"):
            try:
                importlib.import_module(module)
            except ModuleNotFoundError as exc:
                if exc.name != module:
                    raise
        _LOADED = True
    return _HANDLERS.get(kind)


def run_job(job_id: uuid.UUID) -> str:
    """Executes a claimed job to completion. Returns the final status."""
    with session_scope() as s:
        job = s.get(Job, job_id)
        assert job is not None
        ctx = JobContext(job.id, job.repository_id, job.kind, dict(job.params or {}))
    handler = get_handler(ctx.kind)
    try:
        if handler is None:
            raise RuntimeError(f"No handler for job kind {ctx.kind}")
        stats = handler(ctx)
        status, error = "succeeded", None
    except Exception as exc:  # job failures are recorded, never raised into the worker loop
        stats = ctx.stats
        status, error = "failed", redact(f"{type(exc).__name__}: {exc}")[:4000]
    with session_scope() as s:
        s.execute(update(Job).where(Job.id == job_id).values(
            status=status, error=error, stats=stats or {}, finished_at=datetime.now(UTC),
            heartbeat_at=datetime.now(UTC)))
    return status


def latest_jobs(session: Session, repository_id: uuid.UUID, limit: int = 10) -> list[Job]:
    return list(session.scalars(select(Job).where(Job.repository_id == repository_id)
                                .order_by(Job.created_at.desc()).limit(limit)))
