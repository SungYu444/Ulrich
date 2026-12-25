"""Deterministic evidence relationships: symbol lookup, symbol history candidates, related files."""

from __future__ import annotations

import posixpath
import uuid
from typing import Any

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.orm import Session

from app.db.models import Commit, File, FileImport, Repository, Symbol
from app.gitops.history import GitRepository
from app.gitops.runner import GitError
from app.ingestion.history_queries import commits_for_paths, path_history


def symbols_at_line(db: Session, repository_id: uuid.UUID, path: str, start: int,
                    end: int | None = None) -> list[Symbol]:
    """Symbols overlapping the line range, innermost (shortest) first."""
    end = end or start
    return list(db.scalars(select(Symbol).where(
        Symbol.repository_id == repository_id, Symbol.path == path,
        Symbol.start_line <= end, Symbol.end_line >= start,
    ).order_by(Symbol.end_line - Symbol.start_line, Symbol.start_line)))


def find_symbols(db: Session, repository_id: uuid.UUID, name: str, path: str | None = None,
                 limit: int = 20) -> list[Symbol]:
    """Exact name / qualified-name match first, then case-insensitive suffix match."""
    q = select(Symbol).where(Symbol.repository_id == repository_id)
    if path:
        q = q.where(Symbol.path == path)
    exact = list(db.scalars(q.where(or_(Symbol.name == name, Symbol.qualified_name == name))
                            .order_by(Symbol.path, Symbol.start_line).limit(limit)))
    if exact:
        return exact
    return list(db.scalars(q.where(or_(func.lower(Symbol.name) == name.lower(),
                                       func.lower(Symbol.qualified_name).endswith("." + name.lower())))
                           .order_by(Symbol.path, Symbol.start_line).limit(limit)))


def range_history(db: Session, repo: Repository, git: GitRepository | None, path: str, start: int, end: int,
                  max_commits: int = 50, head: str | None = None) -> dict[str, Any]:
    """Commits relevant to a line range, each with explicit reasons.

    Reasons (strongest first):
      * ``modified_lines``: ``git log -L`` shows the commit changed these lines.
      * ``last_touched_lines``: ``git blame`` attributes current lines to the commit.
      * ``modified_file``: the commit changed the file (following renames) - weaker.
    """
    lineage = path_history(db, repo.id, path)
    reasons: dict[str, list[str]] = {}
    blame_lines: dict[str, int] = {}
    warnings: list[str] = []
    introduced: str | None = None
    # Only an explicit investigation revision restricts history. The default snapshot path
    # stays unchanged, including commits recorded from other indexed branches.
    scoped = head is not None
    head = head or repo.snapshot_commit_sha
    reachable: set[str] | None = None
    if scoped and git is not None and head:
        try:
            reachable = git.reachable(head)
        except GitError:
            reachable = None
    if git is not None and head:
        try:
            line_shas = git.line_history(head, path, start, end, max_count=max_commits)
            for sha in line_shas:
                reasons.setdefault(sha, []).append("modified_lines")
            if line_shas and len(line_shas) < max_commits:
                introduced = line_shas[-1]
        except GitError as exc:
            warnings.append(f"line history unavailable: {exc}")
        try:
            blame_lines = git.blame_commits(head, path, start, end)
            for sha in blame_lines:
                reasons.setdefault(sha, []).append("last_touched_lines")
        except GitError as exc:
            warnings.append(f"blame unavailable: {exc}")
    else:
        warnings.append("repository working copy unavailable; using stored file history only")

    for row in commits_for_paths(db, repo.id, lineage, limit=max_commits):
        if reachable is not None and row["sha"] not in reachable:
            continue
        reasons.setdefault(row["sha"], []).append("modified_file")

    commits = {c.sha: c for c in db.scalars(select(Commit).where(
        Commit.repository_id == repo.id, Commit.sha.in_(list(reasons))))}
    items = []
    for sha, why in reasons.items():
        if reachable is not None and sha not in reachable:
            continue
        c = commits.get(sha)
        if c is None:  # e.g. blame boundary commit outside the indexed range
            continue
        items.append({
            "sha": sha, "summary": c.summary, "author_name": c.author_name, "committed_at": c.committed_at,
            "is_merge": c.is_merge, "reasons": why, "blamed_lines": blame_lines.get(sha, 0),
            "introduced_range": sha == introduced,
        })
    items.sort(key=lambda i: i["committed_at"], reverse=True)
    return {"path": path, "start_line": start, "end_line": end, "path_history": lineage,
            "introduced_by": introduced if introduced in commits else None, "commits": items,
            "warnings": warnings}


def related_files(db: Session, repository_id: uuid.UUID, path: str, limit: int = 15) -> dict[str, Any]:
    f = db.scalar(select(File).where(File.repository_id == repository_id, File.path == path))
    if f is None:
        return {"imports": [], "imported_by": [], "co_changed": []}
    imports = [{"path": r.resolved_path, "module": r.module, "line": r.line, "names": r.names}
               for r in db.scalars(select(FileImport).where(FileImport.file_id == f.id,
                                                            FileImport.resolved_path.is_not(None))
                                   .order_by(FileImport.line))]
    targets = [path, posixpath.dirname(path) or "."]
    imported_by = [{"path": p, "module": m, "line": ln} for p, m, ln in db.execute(
        select(File.path, FileImport.module, FileImport.line).join(File, File.id == FileImport.file_id).where(
            and_(FileImport.repository_id == repository_id, FileImport.resolved_path.in_(targets),
                 File.is_deleted.is_(False), File.path != path)).order_by(File.path).limit(200))]

    lineage = path_history(db, repository_id, path)
    co = db.execute(text(
        """
        SELECT other.path, count(DISTINCT other.commit_id) AS n
        FROM commit_files mine
        JOIN commits c ON c.id = mine.commit_id AND NOT c.is_merge
        JOIN commit_files other ON other.commit_id = mine.commit_id AND other.path <> ALL(:lineage)
        JOIN files f ON f.repository_id = :repo AND f.path = other.path AND NOT f.is_deleted
        WHERE mine.repository_id = :repo AND mine.path = ANY(:lineage)
        GROUP BY other.path ORDER BY n DESC, other.path LIMIT :limit
        """), {"repo": repository_id, "lineage": lineage, "limit": limit}).all()
    return {"imports": imports, "imported_by": imported_by,
            "co_changed": [{"path": p, "shared_commits": n} for p, n in co]}
