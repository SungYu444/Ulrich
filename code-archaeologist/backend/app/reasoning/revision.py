"""Resolve an optional investigation commit or branch to a single revision."""

from __future__ import annotations

import re
from typing import Any

from app.db.models import Repository
from app.errors import AppError
from app.gitops.history import GitRepository
from app.gitops.runner import GitError, validate_ref

_COMMIT_SHA = re.compile(r"^[0-9a-fA-F]{7,64}$")


def resolve_investigation_revision(git: GitRepository | None, repo: Repository, commit: str | None,
                                   branch: str | None) -> dict[str, Any] | None:
    """Return the revision an investigation should run against, or None for the indexed snapshot.

    ``commit`` is a 7–64 character SHA (abbreviations allowed). ``branch`` is a local branch name.
    When both are given, the commit must be reachable from the branch tip. The investigation
    revision is the commit when one is supplied, otherwise the branch tip.
    """
    commit = commit.strip() if commit else None
    branch = branch.strip() if branch else None
    if not commit and not branch:
        return None
    if git is None:
        raise AppError("Git working copy unavailable; cannot resolve a commit or branch",
                       code="git_unavailable")
    branch_tip = None
    if branch:
        try:
            validate_ref(branch)
        except GitError as exc:
            raise AppError(str(exc), code="invalid_ref") from exc
        try:
            branch_tip = git.resolve(branch)
        except GitError as exc:
            raise AppError(f"Branch not found: {branch}", code="unknown_branch") from exc
    commit_sha = None
    if commit:
        if not _COMMIT_SHA.match(commit):
            raise AppError("Commit SHA must be 7-64 hexadecimal characters", code="invalid_sha")
        try:
            commit_sha = git.resolve_commit(commit)
        except GitError as exc:
            raise AppError(f"Commit not found: {commit}", code="unknown_commit") from exc
        if not git.has_commit(commit_sha):
            raise AppError(f"Commit not found: {commit}", code="unknown_commit")
    if commit_sha and branch_tip and commit_sha != branch_tip and not git.is_ancestor(commit_sha, branch_tip):
        raise AppError(f"Commit {commit_sha[:7]} is not on branch {branch}", code="commit_not_on_branch")
    sha = commit_sha or branch_tip
    assert sha is not None
    snapshot = repo.snapshot_commit_sha
    return {
        "commit_sha": sha,
        "branch": branch,
        "requested_commit": commit.lower() if commit else None,
        "requested_branch": branch,
        "snapshot_commit_sha": snapshot,
        "matches_snapshot": bool(snapshot and sha == snapshot),
    }
