"""Deterministic PR ↔ commit and PR/commit → issue linking.

Explicit (reported by GitHub or GitHub-recognised syntax):
  * ``pr_commits`` source ``pr_commits_api`` — commit listed by ``GET /pulls/{n}/commits``.
  * ``pr_commits`` source ``merge_commit`` — the PR's ``merge_commit_sha``.
  * ``issue_links`` relation ``closes`` — closing keyword (``Fixes #11``) in a PR title/body or commit message.

Inferred (textual heuristics, never presented as established fact):
  * ``pr_commits`` source ``merge_message`` — ``Merge pull request #N from ...``.
  * ``pr_commits`` source ``commit_message_ref`` — ``#N`` in a commit message where N is a known PR
    (e.g. squash-merge titles ``... (#12)``).
  * ``issue_links`` relation ``references`` — bare ``#N`` mention of a known issue.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Commit, Issue, IssueLink, PrCommit, PullRequest, Repository

_CLOSING = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+(?:([\w.-]+)/([\w.-]+))?#(\d+)\b", re.IGNORECASE)
_MENTION = re.compile(r"(?<![\w/#&])(?:([\w.-]+)/([\w.-]+))?#(\d+)\b")
_MERGE_PR = re.compile(r"^Merge pull request #(\d+) from ", re.IGNORECASE)


def extract_refs(text: str | None, owner: str | None = None, repo: str | None = None) -> dict[int, str]:
    """Returns {number: 'closes'|'references'} for same-repository references in ``text``."""
    if not text:
        return {}

    def same_repo(o: str | None, r: str | None) -> bool:
        return o is None or (owner is not None and repo is not None
                             and o.lower() == owner.lower() and r is not None and r.lower() == repo.lower())

    refs: dict[int, str] = {}
    for o, r, n in _CLOSING.findall(text):
        if same_repo(o or None, r or None):
            refs[int(n)] = "closes"
    for o, r, n in _MENTION.findall(text):
        if same_repo(o or None, r or None):
            refs.setdefault(int(n), "references")
    return refs


def rebuild_links(session: Session, repository_id: uuid.UUID) -> dict[str, Any]:
    repo = session.get(Repository, repository_id)
    owner, name = (repo.github_owner, repo.github_repo) if repo else (None, None)
    pr_numbers = set(session.scalars(select(PullRequest.number).where(PullRequest.repository_id == repository_id)))
    issue_numbers = set(session.scalars(select(Issue.number).where(Issue.repository_id == repository_id)))

    session.execute(delete(IssueLink).where(IssueLink.repository_id == repository_id))
    session.execute(delete(PrCommit).where(PrCommit.repository_id == repository_id,
                                           PrCommit.source.in_(["merge_commit", "merge_message",
                                                                "commit_message_ref"])))
    pr_rows: list[dict[str, Any]] = []
    link_rows: list[dict[str, Any]] = []

    for number, title, body, merge_sha in session.execute(
            select(PullRequest.number, PullRequest.title, PullRequest.body, PullRequest.merge_commit_sha)
            .where(PullRequest.repository_id == repository_id)):
        if merge_sha:
            pr_rows.append({"pr_number": number, "sha": merge_sha, "source": "merge_commit", "explicit": True})
        for origin, text_ in (("pr_title", title), ("pr_body", body)):
            for n, relation in extract_refs(text_, owner, name).items():
                if n in issue_numbers and n != number:
                    link_rows.append({"source_type": "pull_request", "source_ref": str(number), "issue_number": n,
                                      "relation": relation, "origin": origin, "explicit": relation == "closes"})

    for sha, message in session.execute(select(Commit.sha, Commit.message).where(
            Commit.repository_id == repository_id, Commit.message.op("~")("#[0-9]"))):
        m = _MERGE_PR.match(message)
        if m and int(m.group(1)) in pr_numbers:
            pr_rows.append({"pr_number": int(m.group(1)), "sha": sha, "source": "merge_message", "explicit": False})
        for n, relation in extract_refs(message, owner, name).items():
            if n in pr_numbers and not (m and int(m.group(1)) == n):
                pr_rows.append({"pr_number": n, "sha": sha, "source": "commit_message_ref", "explicit": False})
            elif n in issue_numbers:
                link_rows.append({"source_type": "commit", "source_ref": sha, "issue_number": n,
                                  "relation": relation, "origin": "commit_message", "explicit": relation == "closes"})

    link_rows = list({(r["source_type"], r["source_ref"], r["issue_number"]): r for r in
                      sorted(link_rows, key=lambda r: r["relation"] != "closes", reverse=True)}.values())
    for chunk_start in range(0, len(pr_rows), 1000):
        chunk = [{"repository_id": repository_id, **r} for r in pr_rows[chunk_start:chunk_start + 1000]]
        session.execute(insert(PrCommit).values(chunk).on_conflict_do_nothing())
    for chunk_start in range(0, len(link_rows), 1000):
        chunk = [{"repository_id": repository_id, **r} for r in link_rows[chunk_start:chunk_start + 1000]]
        session.execute(insert(IssueLink).values(chunk).on_conflict_do_nothing())
    return {"pr_commit_links": len(pr_rows), "issue_links": len(link_rows)}


def has_github_data(session: Session, repository_id: uuid.UUID) -> bool:
    if session.scalar(select(PullRequest.id).where(PullRequest.repository_id == repository_id).limit(1)) is not None:
        return True
    return session.scalar(select(Issue.id).where(Issue.repository_id == repository_id).limit(1)) is not None
