"""Pydantic request/response schemas."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

_GH_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")


class RepositoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=4096, description="Absolute local path to a Git repository")
    name: str | None = Field(default=None, max_length=200)
    default_branch: str | None = Field(default=None, max_length=255)
    github_owner: str | None = None
    github_repo: str | None = None
    allow_cloud_llm: bool = False
    exclude_patterns: list[str] | None = Field(default=None, max_length=100)

    @field_validator("github_owner", "github_repo")
    @classmethod
    def _gh(cls, v: str | None) -> str | None:
        if v is not None and not _GH_NAME.match(v):
            raise ValueError("invalid GitHub owner/repository name")
        return v


class RepositoryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    default_branch: str | None = Field(default=None, max_length=255)
    github_owner: str | None = None
    github_repo: str | None = None
    allow_cloud_llm: bool | None = None
    exclude_patterns: list[str] | None = Field(default=None, max_length=100)

    _gh = field_validator("github_owner", "github_repo")(RepositoryCreate._gh.__func__)  # type: ignore[attr-defined]


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    kind: str
    status: str
    params: dict[str, Any]
    progress: dict[str, Any]
    stats: dict[str, Any]
    error: str | None
    attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RepositoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    local_path: str
    default_branch: str | None
    github_owner: str | None
    github_repo: str | None
    allow_cloud_llm: bool
    exclude_patterns: list[str] | None
    snapshot_branch: str | None
    snapshot_commit_sha: str | None
    last_indexed_at: datetime | None
    created_at: datetime
    latest_job: JobOut | None = None
    counts: dict[str, int] | None = None
    branches: list[str] | None = None


class IndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    branch: str | None = Field(default=None, max_length=255)
    full: bool = False


class IndexStatusOut(BaseModel):
    repository_id: uuid.UUID
    snapshot_branch: str | None
    snapshot_commit_sha: str | None
    last_indexed_at: datetime | None
    index_states: list[dict[str, Any]]
    jobs: list[JobOut]


class CommitFileOut(BaseModel):
    path: str
    old_path: str | None
    change_type: str
    similarity: int | None
    additions: int | None
    deletions: int | None


class CommitOut(BaseModel):
    sha: str
    parents: list[str]
    is_merge: bool
    author_name: str | None
    authored_at: datetime | None = None
    committed_at: datetime
    summary: str
    message: str | None = None
    files_changed: int | None = None
    files: list[CommitFileOut] | None = None
    change_type: str | None = None
    path: str | None = None
    pull_requests: list[dict[str, Any]] | None = None
    issues: list[dict[str, Any]] | None = None


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    path: str
    language: str | None
    size: int | None
    content_hash: str | None
    parse_status: str
    parse_error: str | None
    is_deleted: bool
    lineage_key: str
