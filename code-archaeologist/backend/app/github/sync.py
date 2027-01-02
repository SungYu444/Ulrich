"""``github_sync`` job: incremental, read-only synchronisation of PRs, issues, and comments."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import GhComment, GithubSyncState, Issue, PrCommit, PullRequest, Repository
from app.db.session import session_scope
from app.github.client import GitHubClient, GitHubError, RateLimitError, parse_ts
from app.github.linking import rebuild_links
from app.jobs import JobContext, register_handler
from app.logging_setup import get_logger
from app.retrieval.evidence import refresh_evidence
from app.security.redaction import redact

log = get_logger(__name__)
MAX_BODY = 200_000
BATCH = 100

# Tests inject a transport/sleep through this factory.
ClientFactory = Callable[[], GitHubClient]


def default_client() -> GitHubClient:
    from app.db.session import session_scope
    from app.github.oauth import resolve_github_token

    s = get_settings()
    with session_scope() as db:
        token = resolve_github_token(db)
    return GitHubClient(s.github_api_url, token, timeout=s.github_timeout_seconds,
                        max_pages=s.github_max_pages, max_rate_wait=s.github_max_rate_wait_seconds)


client_factory: ClientFactory = default_client


def _body(text: str | None) -> str | None:
    return text[:MAX_BODY] if text else text


def _labels(item: dict[str, Any]) -> list[str]:
    return [lbl.get("name", "") for lbl in item.get("labels") or [] if isinstance(lbl, dict)][:50]


def _login(item: dict[str, Any]) -> str | None:
    user = item.get("user") or {}
    return (user.get("login") or None) if isinstance(user, dict) else None


def _upsert(session: Session, model: Any, rows: list[dict[str, Any]], conflict: list[str]) -> None:
    if not rows:
        return
    # De-duplicate by conflict key (an item can appear twice if it changes during pagination).
    rows = list({tuple(r[k] for k in conflict): r for r in rows}.values())
    stmt = insert(model).values(rows)
    cols = {k: stmt.excluded[k] for k in rows[0] if k not in conflict}
    session.execute(stmt.on_conflict_do_update(index_elements=conflict, set_=cols))


def _batched(items: Iterable[dict[str, Any]], size: int = BATCH) -> Iterable[list[dict[str, Any]]]:
    batch: list[dict[str, Any]] = []
    for item in items:
        batch.append(item)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _pr_row(repo_id, p: dict[str, Any]) -> dict[str, Any]:
    return {"repository_id": repo_id, "number": int(p["number"]), "title": p.get("title") or "",
            "body": _body(p.get("body")), "state": p.get("state", "unknown"), "merged_at": parse_ts(p.get("merged_at")),
            "merge_commit_sha": p.get("merge_commit_sha") if p.get("merged_at") else None,
            "head_sha": (p.get("head") or {}).get("sha"), "base_ref": (p.get("base") or {}).get("ref"),
            "author_login": _login(p), "labels": _labels(p), "html_url": p.get("html_url") or "",
            "created_at": parse_ts(p["created_at"]), "updated_at": parse_ts(p["updated_at"]),
            "closed_at": parse_ts(p.get("closed_at"))}


def _issue_row(repo_id, i: dict[str, Any]) -> dict[str, Any]:
    return {"repository_id": repo_id, "number": int(i["number"]), "title": i.get("title") or "",
            "body": _body(i.get("body")), "state": i.get("state", "unknown"), "state_reason": i.get("state_reason"),
            "author_login": _login(i), "labels": _labels(i), "html_url": i.get("html_url") or "",
            "created_at": parse_ts(i["created_at"]), "updated_at": parse_ts(i["updated_at"]),
            "closed_at": parse_ts(i.get("closed_at"))}


def _comment_row(repo_id, kind: str, c: dict[str, Any], parent: int) -> dict[str, Any]:
    created = parse_ts(c.get("created_at") or c.get("submitted_at")) or datetime.now(UTC)
    return {"repository_id": repo_id, "github_id": int(c["id"]), "kind": kind, "parent_number": parent,
            "body": _body(c.get("body")) or "", "author_login": _login(c), "path": c.get("path"),
            "line": c.get("line") or c.get("original_line"),
            "commit_sha": c.get("commit_id") or c.get("original_commit_id"),
            "review_state": c.get("state") if kind == "review" else None, "html_url": c.get("html_url") or "",
            "created_at": created, "updated_at": parse_ts(c.get("updated_at")) or created}


def _parent_from_url(url: str | None) -> int | None:
    tail = (url or "").rstrip("/").rsplit("/", 1)[-1]
    return int(tail) if tail.isdigit() else None


def _state(session: Session, repo_id) -> GithubSyncState:
    st = session.get(GithubSyncState, repo_id)
    if st is None:
        st = GithubSyncState(repository_id=repo_id, stats={})
        session.add(st)
        session.flush()
    return st


@register_handler("github_sync")
def github_sync(ctx: JobContext) -> dict[str, Any]:
    with session_scope() as s:
        repo = s.get(Repository, ctx.repository_id)
        if repo is None:
            raise RuntimeError("Repository no longer exists")
        if not (repo.github_owner and repo.github_repo):
            raise RuntimeError("Repository has no GitHub owner/name configured")
        owner, name, repo_id = repo.github_owner, repo.github_repo, repo.id
        st = _state(s, repo_id)
        st.last_started_at = datetime.now(UTC)
        if ctx.params.get("full"):
            st.pulls_synced_until = st.issues_synced_until = None
            st.comments_synced_until = st.review_comments_synced_until = None
        marks = {"pulls": st.pulls_synced_until, "issues": st.issues_synced_until,
                 "comments": st.comments_synced_until, "review_comments": st.review_comments_synced_until}

    stats: dict[str, Any] = {"pulls": 0, "issues": 0, "issue_comments": 0, "review_comments": 0, "reviews": 0,
                             "pr_details": 0, "pr_details_deferred": 0, "requests": 0}
    ctx.stats = stats
    client = client_factory()
    try:
        stats["authenticated"] = client.authenticated
        client.repository(owner, name)  # fails fast on 404 / auth errors
        _sync_pulls(ctx, client, owner, name, repo_id, marks["pulls"], stats)
        _sync_issues(ctx, client, owner, name, repo_id, marks["issues"], stats)
        _sync_comments(ctx, client, owner, name, repo_id, marks, stats)
        _sync_pr_details(ctx, client, owner, name, repo_id, stats)
        ctx.progress(phase="linking")
        with session_scope() as s:
            stats.update(rebuild_links(s, repo_id))
            st = _state(s, repo_id)
            st.last_success_at, st.last_error = datetime.now(UTC), None
            st.rate_limit_remaining, st.rate_limit_reset_at = client.rate.remaining, client.rate.reset_at
            stats["requests"] = client.requests_made
            st.stats = dict(stats)
        ctx.progress(phase="evidence")
        with session_scope() as s:
            stats["evidence"] = refresh_evidence(s, repo_id, parts=("github",))
        ctx.progress(phase="done")
        return stats
    except (GitHubError, RateLimitError) as exc:
        stats["requests"] = client.requests_made
        with session_scope() as s:
            st = _state(s, repo_id)
            st.last_error = redact(str(exc))[:2000]
            st.rate_limit_remaining, st.rate_limit_reset_at = client.rate.remaining, client.rate.reset_at
            st.stats = dict(stats)
        raise
    finally:
        client.close()


def _sync_pulls(ctx, client, owner, name, repo_id, since, stats) -> None:
    ctx.progress(phase="pulls")
    newest = since
    for batch in _batched(client.pulls_updated_since(owner, name, since)):
        rows = [_pr_row(repo_id, p) for p in batch]
        with session_scope() as s:
            _upsert(s, PullRequest, rows, ["repository_id", "number"])
        newest = max([newest, *[r["updated_at"] for r in rows]] if newest else [r["updated_at"] for r in rows])
        stats["pulls"] += len(rows)
        ctx.progress(pulls=stats["pulls"])
    with session_scope() as s:
        _state(s, repo_id).pulls_synced_until = newest


def _sync_issues(ctx, client, owner, name, repo_id, since, stats) -> None:
    ctx.progress(phase="issues")
    newest = since
    for batch in _batched(client.issues_since(owner, name, since)):
        rows = [_issue_row(repo_id, i) for i in batch if "pull_request" not in i]
        with session_scope() as s:
            _upsert(s, Issue, rows, ["repository_id", "number"])
            # Advance the watermark per batch (results are sorted ascending) so an interrupted sync resumes.
            newest = max(filter(None, [newest, *[parse_ts(i["updated_at"]) for i in batch]]))
            _state(s, repo_id).issues_synced_until = newest
        stats["issues"] += len(rows)
        ctx.progress(issues=stats["issues"])


def _sync_comments(ctx, client, owner, name, repo_id, marks, stats) -> None:
    ctx.progress(phase="comments")
    for key, kind, items, attr in (
            ("issue_comments", "issue_comment", client.issue_comments_since(owner, name, marks["comments"]),
             "comments_synced_until"),
            ("review_comments", "review_comment",
             client.review_comments_since(owner, name, marks["review_comments"]), "review_comments_synced_until")):
        newest = marks["comments" if kind == "issue_comment" else "review_comments"]
        for batch in _batched(items):
            rows = []
            for c in batch:
                parent = _parent_from_url(c.get("issue_url") if kind == "issue_comment" else c.get("pull_request_url"))
                if parent is not None:
                    rows.append(_comment_row(repo_id, kind, c, parent))
            with session_scope() as s:
                _upsert(s, GhComment, rows, ["repository_id", "kind", "github_id"])
                newest = max(filter(None, [newest, *[parse_ts(c.get("updated_at")) for c in batch]]))
                setattr(_state(s, repo_id), attr, newest)
            stats[key] += len(rows)
            ctx.progress(**{key: stats[key]})


def _sync_pr_details(ctx, client, owner, name, repo_id, stats) -> None:
    """Fetch PR commit lists and reviews for PRs changed since their details were last synced."""
    limit = get_settings().github_max_pr_details
    with session_scope() as s:
        todo = list(s.execute(select(PullRequest.number).where(
            PullRequest.repository_id == repo_id,
            (PullRequest.details_synced_at.is_(None)) | (PullRequest.updated_at > PullRequest.details_synced_at))
            .order_by(PullRequest.updated_at.desc())).scalars())
    stats["pr_details_deferred"] = max(0, len(todo) - limit)
    ctx.progress(phase="pr_details", pr_details_total=min(len(todo), limit))
    for i, number in enumerate(todo[:limit]):
        shas = [c["sha"] for c in client.pull_commits(owner, name, number) if c.get("sha")]
        reviews = [r for r in client.pull_reviews(owner, name, number) if (r.get("body") or "").strip()]
        with session_scope() as s:
            s.execute(delete(PrCommit).where(PrCommit.repository_id == repo_id, PrCommit.pr_number == number,
                                             PrCommit.source == "pr_commits_api"))
            if shas:
                s.execute(insert(PrCommit).values([
                    {"repository_id": repo_id, "pr_number": number, "sha": sha, "source": "pr_commits_api",
                     "explicit": True} for sha in dict.fromkeys(shas)]).on_conflict_do_nothing())
            _upsert(s, GhComment, [_comment_row(repo_id, "review", r, number) for r in reviews],
                    ["repository_id", "kind", "github_id"])
            pr = s.scalar(select(PullRequest).where(PullRequest.repository_id == repo_id, PullRequest.number == number))
            if pr is not None:
                pr.details_synced_at = datetime.now(UTC)
        stats["pr_details"] += 1
        stats["reviews"] += len(reviews)
        if i % 10 == 0:
            ctx.progress(pr_details_done=i + 1)
