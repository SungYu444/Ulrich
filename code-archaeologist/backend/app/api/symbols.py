"""Symbol navigation, symbol history candidates, and related-file endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.relationships import find_symbols, range_history, related_files, symbols_at_line
from app.api.repositories import get_repo, git_for
from app.db.models import File, FileContent, Symbol
from app.db.session import get_db
from app.errors import AppError, NotFoundError
from app.security.paths import validate_repo_relative_path
from app.security.redaction import redact

router = APIRouter(prefix="/repositories/{repository_id}", tags=["symbols"])


class SymbolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    path: str
    language: str
    name: str
    qualified_name: str
    kind: str
    parent_qualified_name: str | None
    start_line: int
    end_line: int
    signature: str
    docstring: str | None
    stable_key: str
    commit_sha: str


def _get_symbol(db: Session, repository_id: uuid.UUID, symbol_id: int) -> Symbol:
    s = db.get(Symbol, symbol_id)
    if s is None or s.repository_id != repository_id:
        raise NotFoundError("Symbol not found")
    return s


def _optional_git(repo):
    try:
        return git_for(repo)
    except AppError:
        return None


@router.get("/symbols", response_model=list[SymbolOut])
def list_symbols(repository_id: uuid.UUID, path: str | None = Query(default=None, max_length=4096),
                 q: str | None = Query(default=None, max_length=200),
                 kind: str | None = Query(default=None, max_length=32),
                 line: int | None = Query(default=None, ge=1), limit: int = Query(default=200, ge=1, le=2000),
                 db: Session = Depends(get_db)) -> list[SymbolOut]:
    repo = get_repo(db, repository_id)
    if path:
        validate_repo_relative_path(path)
    if path and line:
        return [SymbolOut.model_validate(s) for s in symbols_at_line(db, repo.id, path, line)]
    if q:
        return [SymbolOut.model_validate(s) for s in find_symbols(db, repo.id, q, path=path, limit=limit)
                if kind is None or s.kind == kind]
    stmt = select(Symbol).where(Symbol.repository_id == repo.id)
    if path:
        stmt = stmt.where(Symbol.path == path)
    if kind:
        stmt = stmt.where(Symbol.kind == kind)
    return [SymbolOut.model_validate(s) for s in
            db.scalars(stmt.order_by(Symbol.path, Symbol.start_line).limit(limit))]


@router.get("/symbols/{symbol_id}")
def get_symbol(repository_id: uuid.UUID, symbol_id: int, db: Session = Depends(get_db)) -> dict:
    repo = get_repo(db, repository_id)
    s = _get_symbol(db, repo.id, symbol_id)
    source = None
    f = db.get(File, s.file_id)
    if f is not None and f.content_hash:
        fc = db.get(FileContent, f.content_hash)
        if fc is not None:
            lines = fc.content.splitlines()
            source = redact("\n".join(lines[s.start_line - 1:s.end_line]))
    children = db.scalars(select(Symbol).where(Symbol.file_id == s.file_id,
                                               Symbol.parent_qualified_name == s.qualified_name)
                          .order_by(Symbol.start_line)).all()
    return {"symbol": SymbolOut.model_validate(s).model_dump(), "source": source,
            "children": [SymbolOut.model_validate(c).model_dump() for c in children]}


@router.get("/symbols/{symbol_id}/history")
def symbol_history(repository_id: uuid.UUID, symbol_id: int, max_commits: int = Query(default=50, ge=1, le=200),
                   db: Session = Depends(get_db)) -> dict:
    repo = get_repo(db, repository_id)
    s = _get_symbol(db, repo.id, symbol_id)
    result = range_history(db, repo, _optional_git(repo), s.path, s.start_line, s.end_line, max_commits=max_commits)
    result["symbol"] = SymbolOut.model_validate(s).model_dump()
    return result


@router.get("/history")
def line_range_history(repository_id: uuid.UUID, path: str = Query(max_length=4096),
                       start_line: int = Query(ge=1), end_line: int = Query(ge=1),
                       max_commits: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)) -> dict:
    repo = get_repo(db, repository_id)
    validate_repo_relative_path(path)
    if end_line < start_line:
        raise AppError("end_line must be >= start_line", code="invalid_range")
    if db.scalar(select(File.id).where(File.repository_id == repo.id, File.path == path,
                                       File.is_deleted.is_(False))) is None:
        raise NotFoundError("File not found in the indexed snapshot")
    return range_history(db, repo, _optional_git(repo), path, start_line, end_line, max_commits=max_commits)


@router.get("/related-files")
def get_related_files(repository_id: uuid.UUID, path: str = Query(max_length=4096),
                      db: Session = Depends(get_db)) -> dict:
    repo = get_repo(db, repository_id)
    validate_repo_relative_path(path)
    return related_files(db, repo.id, path)
