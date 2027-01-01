"""Investigation API: evidence-grounded explanations of why code exists."""

from __future__ import annotations

import time
import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.repositories import get_repo
from app.api.search import optional_git
from app.config import get_settings
from app.db.models import Investigation, Repository
from app.db.session import get_db
from app.errors import NotFoundError
from app.llm.providers import build_llm
from app.logging_setup import get_logger
from app.reasoning.engine import InvestigationRequest, build_investigation, llm_explanation
from app.reasoning.revision import resolve_investigation_revision
from app.security.paths import validate_repo_relative_path

router = APIRouter(prefix="/investigations", tags=["investigations"])
log = get_logger(__name__)


class InvestigationBody(BaseModel):
    repository_id: uuid.UUID
    question: str = Field(min_length=1, max_length=2000)
    file_path: str | None = Field(default=None, max_length=4096)
    symbol: str | None = Field(default=None, max_length=300)
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    commit: str | None = Field(default=None, max_length=64, description="Commit SHA to investigate, "
                              "optionally abbreviated. Scopes history and code to that revision.")
    branch: str | None = Field(default=None, max_length=255, description="Local branch whose tip is the "
                               "investigation revision, unless commit is also given.")
    narrator: Literal["deterministic", "llm"] = "deterministic"
    allow_cloud_llm: bool = Field(default=False, description="Per-request consent to send evidence to a "
                                                             "non-local LLM endpoint (also requires server and "
                                                             "repository opt-in).")
    save: bool = True

    @model_validator(mode="after")
    def _check(self) -> InvestigationBody:
        if not self.question.strip():
            raise ValueError("question must not be blank")
        if self.end_line is not None and self.start_line is None:
            raise ValueError("end_line requires start_line")
        if self.start_line is not None and self.end_line is not None and self.end_line < self.start_line:
            raise ValueError("end_line must be >= start_line")
        if self.start_line is not None and not (self.file_path or self.symbol):
            raise ValueError("start_line requires file_path or symbol")
        return self


class InvestigationSummary(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    repository_name: str | None = None
    question: str
    confidence: str
    narrator: str
    target: dict[str, Any]
    duration_ms: int
    created_at: datetime


def _summary(inv: Investigation, repo_name: str | None) -> dict[str, Any]:
    return {"id": inv.id, "repository_id": inv.repository_id, "repository_name": repo_name,
            "question": inv.question, "confidence": inv.confidence, "narrator": inv.narrator,
            "target": {k: inv.request.get(k) for k in ("file_path", "symbol", "start_line", "end_line",
                                                       "commit", "branch")},
            "duration_ms": inv.duration_ms, "created_at": inv.created_at}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_investigation(body: InvestigationBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = get_repo(db, body.repository_id)
    if body.file_path:
        validate_repo_relative_path(body.file_path)
    git = optional_git(repo)
    revision = resolve_investigation_revision(git, repo, body.commit, body.branch)
    llm = None
    if body.narrator == "llm":  # fail fast (before any work) if the provider is not allowed
        llm = build_llm(get_settings(), repo_allows_cloud=repo.allow_cloud_llm, request_consent=body.allow_cloud_llm)
    t0 = time.perf_counter()
    req = InvestigationRequest(question=body.question.strip(), file_path=body.file_path, symbol=body.symbol,
                               start_line=body.start_line, end_line=body.end_line,
                               commit_sha=revision["commit_sha"] if revision else None,
                               branch=revision["branch"] if revision else None,
                               revision=revision)
    result = build_investigation(db, repo, git, req)
    if llm is not None:
        result = llm_explanation(result, llm)
    duration = int((time.perf_counter() - t0) * 1000)
    result["timings_ms"]["total_ms"] = duration
    narrator = result["narrator"].get("model", "deterministic") if result["narrator"]["kind"] == "llm" \
        else "deterministic"
    encoded = jsonable_encoder(result)
    inv_id = None
    created_at = None
    if body.save:
        inv = Investigation(repository_id=repo.id, question=req.question,
                            request=jsonable_encoder(body.model_dump(exclude={"allow_cloud_llm", "save"})),
                            result=encoded, confidence=result["confidence"]["classification"], narrator=narrator,
                            duration_ms=duration)
        db.add(inv)
        db.commit()
        inv_id, created_at = inv.id, inv.created_at
    log.info("investigation_complete", repository_id=str(repo.id), confidence=result["confidence"]["classification"],
             narrator=narrator, evidence=len(result["evidence"]), duration_ms=duration)
    return {"id": inv_id, "created_at": created_at, **encoded}


@router.get("", response_model=list[InvestigationSummary])
def list_investigations(repository_id: uuid.UUID | None = None, limit: int = Query(default=20, ge=1, le=100),
                        db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    stmt = (select(Investigation, Repository.name).join(Repository, Repository.id == Investigation.repository_id)
            .order_by(Investigation.created_at.desc()).limit(limit))
    if repository_id:
        stmt = stmt.where(Investigation.repository_id == repository_id)
    return [_summary(inv, name) for inv, name in db.execute(stmt)]


def _get(db: Session, investigation_id: uuid.UUID) -> Investigation:
    inv = db.get(Investigation, investigation_id)
    if inv is None:
        raise NotFoundError("investigation not found")
    return inv


@router.get("/{investigation_id}")
def get_investigation(investigation_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    inv = _get(db, investigation_id)
    return {"id": inv.id, "created_at": inv.created_at, **inv.result}


@router.delete("/{investigation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_investigation(investigation_id: uuid.UUID, db: Session = Depends(get_db)) -> Response:
    db.delete(_get(db, investigation_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
