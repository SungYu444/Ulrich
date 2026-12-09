"""Deterministic history queries over stored commit data."""

from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

_PATH_HISTORY_SQL = text(
    """
    WITH RECURSIVE chain(path, depth, visited) AS (
        SELECT CAST(:path AS text), 0, ARRAY[CAST(:path AS text)]
        UNION ALL
        SELECT r.old_path, c.depth + 1, c.visited || r.old_path
        FROM chain c
        CROSS JOIN LATERAL (
            SELECT cf.old_path
            FROM commit_files cf JOIN commits cm ON cm.id = cf.commit_id
            WHERE cf.repository_id = :repo AND cf.change_type = 'R' AND cf.path = c.path
              AND cf.old_path IS NOT NULL
            ORDER BY cm.committed_at DESC, cm.id DESC
            LIMIT 1
        ) r
        WHERE c.depth < 50 AND NOT (r.old_path = ANY(c.visited))
    )
    SELECT path FROM chain ORDER BY depth
    """
)


def path_history(session: Session, repository_id: uuid.UUID, path: str) -> list[str]:
    """Current path followed by its earlier names (following recorded renames backwards)."""
    return [r[0] for r in session.execute(_PATH_HISTORY_SQL, {"repo": repository_id, "path": path})]


def lineage_root(session: Session, repository_id: uuid.UUID, path: str) -> str:
    """Stable identity for a file across renames: its earliest known path."""
    return path_history(session, repository_id, path)[-1]


def commits_for_paths(session: Session, repository_id: uuid.UUID, paths: list[str], limit: int = 200,
                      include_merges: bool = True) -> list[dict]:
    rows = session.execute(text(
        """
        SELECT DISTINCT ON (c.committed_at, c.id) c.sha, c.summary, c.message, c.author_name, c.committed_at,
               c.is_merge, c.parents, cf.change_type, cf.path, cf.old_path, cf.additions, cf.deletions
        FROM commit_files cf JOIN commits c ON c.id = cf.commit_id
        WHERE cf.repository_id = :repo AND (cf.path = ANY(:paths) OR cf.old_path = ANY(:paths))
          AND (:merges OR NOT c.is_merge)
        ORDER BY c.committed_at DESC, c.id DESC
        LIMIT :limit
        """), {"repo": repository_id, "paths": paths, "limit": limit, "merges": include_merges}).mappings()
    return [dict(r) for r in rows]
