"""Repository documentation endpoints: documents and their provenance-carrying chunks."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.repositories import get_repo
from app.db.models import DocChunk
from app.db.session import get_db
from app.errors import NotFoundError
from app.security.paths import validate_repo_relative_path
from app.security.redaction import redact

router = APIRouter(prefix="/repositories/{repository_id}", tags=["documents"])


class DocumentOut(BaseModel):
    path: str
    title: str
    kind: str
    commit_sha: str
    chunk_count: int
    status: str | None = None


class DocChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    path: str
    commit_sha: str
    doc_title: str
    doc_kind: str
    heading: str | None
    heading_path: list[str]
    level: int
    ordinal: int
    start_line: int
    end_line: int
    content: str
    content_hash: str


def _out(c: DocChunk) -> DocChunkOut:
    o = DocChunkOut.model_validate(c)
    o.content = redact(o.content)
    return o


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(repository_id: uuid.UUID, kind: str | None = Query(default=None, max_length=16),
                   db: Session = Depends(get_db)) -> list[DocumentOut]:
    repo = get_repo(db, repository_id)
    stmt = (select(DocChunk.path, func.min(DocChunk.doc_title), func.min(DocChunk.doc_kind),
                   func.min(DocChunk.commit_sha), func.count(), func.min(DocChunk.meta["status"].astext))
            .where(DocChunk.repository_id == repo.id).group_by(DocChunk.path).order_by(DocChunk.path))
    if kind:
        stmt = stmt.where(DocChunk.doc_kind == kind)
    return [DocumentOut(path=p, title=t, kind=k, commit_sha=c, chunk_count=n, status=st)
            for p, t, k, c, n, st in db.execute(stmt)]


@router.get("/documents/chunks", response_model=list[DocChunkOut])
def list_chunks(repository_id: uuid.UUID, path: str = Query(max_length=4096),
                db: Session = Depends(get_db)) -> list[DocChunkOut]:
    repo = get_repo(db, repository_id)
    validate_repo_relative_path(path)
    rows = db.scalars(select(DocChunk).where(DocChunk.repository_id == repo.id, DocChunk.path == path)
                      .order_by(DocChunk.ordinal)).all()
    if not rows:
        raise NotFoundError("Document not found or has no indexed chunks")
    return [_out(c) for c in rows]


@router.get("/documents/chunks/{chunk_id}", response_model=DocChunkOut)
def get_chunk(repository_id: uuid.UUID, chunk_id: int, db: Session = Depends(get_db)) -> DocChunkOut:
    repo = get_repo(db, repository_id)
    c = db.get(DocChunk, chunk_id)
    if c is None or c.repository_id != repo.id:
        raise NotFoundError("Chunk not found")
    return _out(c)
