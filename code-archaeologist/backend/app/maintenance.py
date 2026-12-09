"""Retention and garbage collection."""

from __future__ import annotations

from sqlalchemy import text

from app.config import Settings
from app.db.session import get_engine
from app.logging_setup import get_logger

log = get_logger(__name__)


def apply_retention(settings: Settings) -> dict[str, int]:
    deleted: dict[str, int] = {}
    with get_engine().begin() as conn:
        has_inv = conn.execute(text("SELECT to_regclass('investigations') IS NOT NULL")).scalar()
        if has_inv and settings.investigation_retention_days > 0:
            r = conn.execute(text(
                "DELETE FROM investigations WHERE created_at < now() - make_interval(days => :d)"),
                {"d": settings.investigation_retention_days})
            deleted["investigations"] = r.rowcount or 0
    if any(deleted.values()):
        log.info("retention_applied", **deleted)
    return deleted


def gc_file_contents() -> int:
    """Deletes content-addressed blobs no longer referenced by any file."""
    with get_engine().begin() as conn:
        if not conn.execute(text("SELECT to_regclass('file_contents') IS NOT NULL")).scalar():
            return 0
        r = conn.execute(text(
            "DELETE FROM file_contents fc WHERE NOT EXISTS "
            "(SELECT 1 FROM files f WHERE f.content_hash = fc.content_hash)"))
        return r.rowcount or 0
