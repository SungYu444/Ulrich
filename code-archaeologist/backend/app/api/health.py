"""Process liveness and dependency readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.db.session import check_database
from app.logging_setup import get_logger

router = APIRouter(tags=["health"])
log = get_logger(__name__)


@router.get("/health")
def health() -> dict[str, str]:
    """Process is up. Does not touch dependencies."""
    return {"status": "ok"}


@router.get("/ready")
def ready() -> JSONResponse:
    """Dependencies are usable: database reachable, pgvector installed, migrations applied."""
    try:
        db = check_database()
    except Exception as exc:  # readiness must report, not raise
        log.warning("readiness_db_failed", error=type(exc).__name__)
        return JSONResponse(status_code=503, content={"status": "unavailable",
                                                      "checks": {"database": {"connected": False}}})
    ok = bool(db["connected"] and db["pgvector"] and db["migration_revision"])
    return JSONResponse(status_code=200 if ok else 503,
                        content={"status": "ready" if ok else "unavailable", "checks": {"database": db}})
