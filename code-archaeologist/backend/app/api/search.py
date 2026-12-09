"""Hybrid evidence search API (no LLM involved)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from app.api.repositories import get_repo, git_for
from app.db.session import get_db
from app.errors import AppError
from app.retrieval.search import SearchRequest, search
from app.security.paths import validate_repo_relative_path

router = APIRouter(tags=["search"])

SourceType = Literal["commit", "pull_request", "issue", "comment", "doc_chunk", "symbol"]


class SearchBody(BaseModel):
    repository_id: uuid.UUID
    query: str = Field(min_length=1, max_length=2000)
    file_path: str | None = Field(default=None, max_length=4096)
    symbol: str | None = Field(default=None, max_length=300)
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    source_types: list[SourceType] | None = Field(default=None, max_length=6)
    limit: int = Field(default=20, ge=1, le=50)

    @model_validator(mode="after")
    def _check(self) -> SearchBody:
        if self.end_line is not None and self.start_line is None:
            raise ValueError("end_line requires start_line")
        if self.start_line is not None and self.end_line is not None and self.end_line < self.start_line:
            raise ValueError("end_line must be >= start_line")
        if self.start_line is not None and not (self.file_path or self.symbol):
            raise ValueError("start_line requires file_path or symbol")
        if not self.query.strip():
            raise ValueError("query must not be blank")
        return self


class SearchResult(BaseModel):
    rank: int
    evidence_id: int
    source_type: str
    source_key: str
    title: str
    snippet: str
    url: str | None
    path: str | None
    start_line: int | None
    end_line: int | None
    occurred_at: datetime | None
    meta: dict[str, Any]
    score: float
    fused_score: float
    signals: dict[str, int]
    boosts: dict[str, float]
    relations: list[dict[str, Any]]


class SearchResponse(BaseModel):
    query: str
    target: dict[str, Any]
    results: list[SearchResult]
    generators: dict[str, int]
    warnings: list[str]
    timings_ms: dict[str, float]


def optional_git(repo):
    try:
        return git_for(repo)
    except AppError:
        return None


@router.post("/search", response_model=SearchResponse)
def search_endpoint(body: SearchBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = get_repo(db, body.repository_id)
    if body.file_path:
        validate_repo_relative_path(body.file_path)
    req = SearchRequest(query=body.query.strip(), file_path=body.file_path, symbol=body.symbol,
                        start_line=body.start_line, end_line=body.end_line,
                        source_types=list(body.source_types) if body.source_types else None, limit=body.limit)
    return search(db, repo, optional_git(repo), req)
