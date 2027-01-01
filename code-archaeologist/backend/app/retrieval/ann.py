"""Optional HNSW indexes for approximate nearest-neighbour vector search.

The ``evidence_items.embedding`` column is an untyped ``vector`` so embedding providers can
use different dimensions (ADR 0008). pgvector HNSW indexes need a fixed dimension, so this
module builds one expression index per observed dimension:

    CREATE INDEX ix_evidence_hnsw_<dim>
    ON evidence_items
    USING hnsw ((embedding::vector(<dim>)) vector_cosine_ops)
    WHERE embedding IS NOT NULL AND vector_dims(embedding) = <dim>

Exact search remains the default (``VECTOR_SEARCH=exact``) because HNSW is approximate and
can change ranks. ``VECTOR_SEARCH=hnsw`` uses the matching index when it exists.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.logging_setup import get_logger

log = get_logger(__name__)

INDEX_PREFIX = "ix_evidence_hnsw_"
# pgvector indexes ``vector`` values up to 2,000 dimensions.
MAX_INDEX_DIM = 2000
MIN_INDEX_DIM = 1


def index_name(dim: int) -> str:
    return f"{INDEX_PREFIX}{_require_dim(dim)}"


def _require_dim(dim: int) -> int:
    if not isinstance(dim, int) or isinstance(dim, bool) or dim < MIN_INDEX_DIM or dim > MAX_INDEX_DIM:
        raise ValueError(f"embedding dimension {dim!r} cannot be indexed")
    return dim


def observed_dimensions(session: Session) -> list[int]:
    rows = session.execute(text(
        "SELECT DISTINCT vector_dims(embedding) FROM evidence_items WHERE embedding IS NOT NULL"
    )).scalars().all()
    return sorted(int(d) for d in rows if d is not None)


def existing_hnsw_indexes(session: Session) -> dict[int, str]:
    rows = session.execute(text(
        "SELECT indexname FROM pg_indexes WHERE tablename = 'evidence_items' AND indexname LIKE :prefix"
    ), {"prefix": INDEX_PREFIX + "%"}).scalars().all()
    found: dict[int, str] = {}
    for name in rows:
        suffix = str(name)[len(INDEX_PREFIX):]
        if suffix.isdigit():
            found[int(suffix)] = str(name)
    return found


def hnsw_index_ready(session: Session, dim: int) -> bool:
    try:
        dim = _require_dim(dim)
    except ValueError:
        return False
    return dim in existing_hnsw_indexes(session)


def ensure_hnsw_indexes(session: Session) -> dict[str, Any]:
    """Create HNSW indexes for every dimension currently stored; drop indexes with no rows."""
    settings = get_settings()
    dims = observed_dimensions(session)
    existing = existing_hnsw_indexes(session)
    created: list[int] = []
    dropped: list[int] = []
    skipped: list[int] = []
    for dim in dims:
        try:
            _require_dim(dim)
        except ValueError:
            skipped.append(dim)
            continue
        if dim in existing:
            continue
        session.execute(text(
            f"CREATE INDEX IF NOT EXISTS {index_name(dim)} ON evidence_items "
            f"USING hnsw ((embedding::vector({dim})) vector_cosine_ops) "
            f"WITH (m = {int(settings.hnsw_m)}, ef_construction = {int(settings.hnsw_ef_construction)}) "
            f"WHERE embedding IS NOT NULL AND vector_dims(embedding) = {dim}"
        ))
        created.append(dim)
    live = set(dims)
    for dim, name in existing.items():
        if dim not in live:
            session.execute(text(f"DROP INDEX IF EXISTS {name}"))
            dropped.append(dim)
    if created or dropped or skipped:
        log.info("hnsw_indexes_updated", created=created, dropped=dropped, skipped=skipped,
                 dimensions=dims)
    return {"hnsw_indexes": dims, "hnsw_created": created, "hnsw_dropped": dropped,
            "hnsw_skipped": skipped}


def set_hnsw_ef_search(session: Session, ef_search: int) -> None:
    """Limit ``hnsw.ef_search`` to this transaction. Bound parameters cannot be used with SET."""
    value = max(1, min(int(ef_search), 1000))
    session.execute(text("SELECT set_config('hnsw.ef_search', :v, true)"), {"v": str(value)})
