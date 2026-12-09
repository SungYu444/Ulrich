"""GitHub metadata endpoints (read-only with respect to GitHub; sync runs as a background job)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.api.repositories import get_repo
from app.api.schemas import JobOut
from app.config import get_settings
from app.db.models import GhComment, GithubSyncState, Issue, Job, PullRequest
from app.db.session import get_db
from app.errors import AppError, NotFoundError
from app.jobs import enqueue
from app.security.redaction import redact

router = APIRouter(prefix="/repositories/{repository_id}", tags=["github"])


class GithubSyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full: bool = False


def _pr_summary(p: PullRequest) -> dict[str, Any]:
    return {"number": p.number, "title": redact(p.title), "state": p.state, "merged_at": p.merged_at,
            "author_login": p.author_login, "labels": p.labels, "html_url": p.html_url,
            "created_at": p.created_at, "updated_at": p.updated_at, "merge_commit_sha": p.merge_commit_sha}


def _issue_summary(i: Issue) -> dict[str, Any]:
    return {"number": i.number, "title": redact(i.title), "state": i.state, "state_reason": i.state_reason,
            "author_login": i.author_login, "labels": i.labels, "html_url": i.html_url,
            "created_at": i.created_at, "updated_at": i.updated_at, "closed_at": i.closed_at}


def _comments(db: Session, repo_id: uuid.UUID, number: int) -> list[dict[str, Any]]:
    rows = db.scalars(select(GhComment).where(GhComment.repository_id == repo_id, GhComment.parent_number == number)
                      .order_by(GhComment.created_at, GhComment.id))
    return [{"id": c.id, "kind": c.kind, "body": redact(c.body), "author_login": c.author_login, "path": c.path,
             "line": c.line, "commit_sha": c.commit_sha, "review_state": c.review_state, "html_url": c.html_url,
             "created_at": c.created_at} for c in rows]


@router.post("/github/sync", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def start_github_sync(repository_id: uuid.UUID, body: GithubSyncRequest | None = None,
                      db: Session = Depends(get_db)) -> JobOut:
    repo = get_repo(db, repository_id)
    if not (repo.github_owner and repo.github_repo):
        raise AppError("Set github_owner and github_repo on the repository before syncing",
                       code="github_not_configured")
    job = enqueue(db, repo.id, "github_sync", {"full": bool(body and body.full)})
    return JobOut.model_validate(job)


@router.get("/github/status")
def github_status(repository_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = get_repo(db, repository_id)
    st = db.get(GithubSyncState, repo.id)
    jobs = db.scalars(select(Job).where(Job.repository_id == repo.id, Job.kind == "github_sync")
                      .order_by(Job.created_at.desc()).limit(5))
    s = get_settings()
    return {
        "configured": bool(repo.github_owner and repo.github_repo),
        "github": f"{repo.github_owner}/{repo.github_repo}" if repo.github_owner else None,
        "token_configured": bool(s.github_token and s.github_token.get_secret_value()),  # never the token itself
        "state": None if st is None else {
            "pulls_synced_until": st.pulls_synced_until, "issues_synced_until": st.issues_synced_until,
            "comments_synced_until": st.comments_synced_until,
            "review_comments_synced_until": st.review_comments_synced_until,
            "last_started_at": st.last_started_at, "last_success_at": st.last_success_at,
            "last_error": st.last_error, "rate_limit_remaining": st.rate_limit_remaining,
            "rate_limit_reset_at": st.rate_limit_reset_at, "stats": st.stats},
        "jobs": [JobOut.model_validate(j) for j in jobs],
    }


@router.get("/pulls")
def list_pulls(repository_id: uuid.UUID, q: str | None = Query(default=None, max_length=200),
               state: str | None = Query(default=None, pattern="^(open|closed|merged)$"),
               limit: int = Query(default=50, ge=1, le=500), offset: int = Query(default=0, ge=0),
               db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    repo = get_repo(db, repository_id)
    stmt = select(PullRequest).where(PullRequest.repository_id == repo.id)
    if state == "merged":
        stmt = stmt.where(PullRequest.merged_at.is_not(None))
    elif state:
        stmt = stmt.where(PullRequest.state == state)
    if q:
        stmt = stmt.where(or_(PullRequest.title.ilike(f"%{q}%"), PullRequest.number == (int(q) if q.isdigit() else -1)))
    return [_pr_summary(p) for p in db.scalars(stmt.order_by(PullRequest.number.desc()).limit(limit).offset(offset))]


@router.get("/pulls/{number}")
def get_pull(repository_id: uuid.UUID, number: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = get_repo(db, repository_id)
    p = db.scalar(select(PullRequest).where(PullRequest.repository_id == repo.id, PullRequest.number == number))
    if p is None:
        raise NotFoundError("Pull request not found (has GitHub been synced?)")
    commits = [dict(r) for r in db.execute(text(
        """
        SELECT pc.sha, bool_or(pc.explicit) AS explicit, array_agg(DISTINCT pc.source) AS sources,
               c.summary, c.committed_at, (c.id IS NOT NULL) AS indexed
        FROM pr_commits pc LEFT JOIN commits c ON c.repository_id = pc.repository_id AND c.sha = pc.sha
        WHERE pc.repository_id = :r AND pc.pr_number = :n
        GROUP BY pc.sha, c.summary, c.committed_at, c.id ORDER BY c.committed_at NULLS LAST, pc.sha
        """), {"r": repo.id, "n": number}).mappings()]
    for c in commits:
        c["summary"] = redact(c["summary"]) if c["summary"] else None
    issues = [dict(r) for r in db.execute(text(
        """
        SELECT l.issue_number AS number, l.relation, l.origin, l.explicit, i.title, i.state, i.html_url
        FROM issue_links l JOIN issues i ON i.repository_id = l.repository_id AND i.number = l.issue_number
        WHERE l.repository_id = :r AND l.source_type = 'pull_request' AND l.source_ref = :n
        ORDER BY l.issue_number
        """), {"r": repo.id, "n": str(number)}).mappings()]
    return {**_pr_summary(p), "body": redact(p.body), "base_ref": p.base_ref, "head_sha": p.head_sha,
            "closed_at": p.closed_at, "commits": commits, "issues": issues, "comments": _comments(db, repo.id, number)}


@router.get("/issues")
def list_issues(repository_id: uuid.UUID, q: str | None = Query(default=None, max_length=200),
                state: str | None = Query(default=None, pattern="^(open|closed)$"),
                limit: int = Query(default=50, ge=1, le=500), offset: int = Query(default=0, ge=0),
                db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    repo = get_repo(db, repository_id)
    stmt = select(Issue).where(Issue.repository_id == repo.id)
    if state:
        stmt = stmt.where(Issue.state == state)
    if q:
        stmt = stmt.where(or_(Issue.title.ilike(f"%{q}%"), Issue.number == (int(q) if q.isdigit() else -1)))
    return [_issue_summary(i) for i in db.scalars(stmt.order_by(Issue.number.desc()).limit(limit).offset(offset))]


@router.get("/issues/{number}")
def get_issue(repository_id: uuid.UUID, number: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = get_repo(db, repository_id)
    i = db.scalar(select(Issue).where(Issue.repository_id == repo.id, Issue.number == number))
    if i is None:
        raise NotFoundError("Issue not found (has GitHub been synced?)")
    links = [dict(r) for r in db.execute(text(
        """
        SELECT l.source_type, l.source_ref, l.relation, l.origin, l.explicit,
               p.title AS pr_title, p.html_url AS pr_url, c.summary AS commit_summary
        FROM issue_links l
        LEFT JOIN pull_requests p ON l.source_type = 'pull_request' AND p.repository_id = l.repository_id
                                  AND p.number::text = l.source_ref
        LEFT JOIN commits c ON l.source_type = 'commit' AND c.repository_id = l.repository_id AND c.sha = l.source_ref
        WHERE l.repository_id = :r AND l.issue_number = :n
        ORDER BY l.explicit DESC, l.source_type, l.source_ref
        """), {"r": repo.id, "n": number}).mappings()]
    for link in links:
        for k in ("pr_title", "commit_summary"):
            if link[k]:
                link[k] = redact(link[k])
    return {**_issue_summary(i), "body": redact(i.body), "links": links, "comments": _comments(db, repo.id, number)}
