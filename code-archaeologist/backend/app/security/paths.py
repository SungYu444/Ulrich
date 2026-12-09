"""Filesystem and repository-relative path validation."""

from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath

from app.errors import AppError, ForbiddenError


class PathValidationError(AppError):
    code = "invalid_path"
    status_code = 400


def resolve_repository_path(raw: str, allowed_roots: list[Path]) -> Path:
    """Validates a user-supplied local repository path.

    The path must be absolute, must not itself be a symlink/junction, and after resolution must be
    inside one of the allowed roots. The directory must contain a ``.git`` entry.
    """
    if not raw or "\x00" in raw:
        raise PathValidationError("Repository path is required")
    if not allowed_roots:
        raise ForbiddenError("No ALLOWED_REPO_ROOTS configured; repository registration is disabled",
                             code="no_allowed_roots")
    candidate = Path(raw)
    if not candidate.is_absolute():
        raise PathValidationError("Repository path must be absolute")
    if candidate.is_symlink() or _is_junction(candidate):
        raise PathValidationError("Repository path must not be a symbolic link")
    resolved = candidate.resolve(strict=False)
    if not any(_is_within(resolved, root) for root in allowed_roots):
        raise ForbiddenError("Repository path is outside the allowed roots", code="path_not_allowed")
    if not resolved.is_dir():
        raise PathValidationError("Repository path does not exist or is not a directory")
    git_entry = resolved / ".git"
    if not git_entry.exists() and not (resolved / "HEAD").is_file():
        raise PathValidationError("Path is not a Git repository")
    if git_entry.is_symlink():
        raise PathValidationError("Repository .git must not be a symbolic link")
    return resolved


def _is_junction(p: Path) -> bool:
    is_junction = getattr(os.path, "isjunction", None)
    return bool(is_junction and is_junction(p))


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


_BAD_CHARS = re.compile(r"[\x00-\x1f]")


def validate_repo_relative_path(path: str) -> str:
    """Repository-relative POSIX path: no absolute paths, no '..' segments, no control characters."""
    if not path or len(path) > 4096 or _BAD_CHARS.search(path):
        raise PathValidationError("Invalid repository path")
    if path.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", path):
        raise PathValidationError("Repository paths must be relative")
    parts = PurePosixPath(path.replace("\\", "/")).parts
    if any(p in ("..", "") for p in parts):
        raise PathValidationError("Repository paths must not contain '..'")
    return path


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Translates a gitignore-like glob (supports ``**``, ``*``, ``?``) to an anchored regex."""
    i, out = 0, []
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("^" + "".join(out) + "$")


class PathFilter:
    def __init__(self, patterns: list[str]):
        self._regexes = [glob_to_regex(p) for p in patterns]

    def excluded(self, path: str) -> bool:
        return any(r.match(path) for r in self._regexes)
