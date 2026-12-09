"""Pluggable per-file processors run on new/changed files during indexing.

Processors are independent of each other and of any LLM provider. Each must be idempotent for a
given (file, content) pair: it replaces whatever it previously derived from that file.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.orm import Session

from app.db.models import File, Repository


@dataclass
class ProcessContext:
    repository: Repository
    commit_sha: str


class FileProcessor(Protocol):
    name: str

    def applies(self, file: File) -> bool: ...

    def process(self, session: Session, ctx: ProcessContext, file: File, content: str) -> None: ...

    def remove(self, session: Session, ctx: ProcessContext, file: File) -> None: ...

    def finalize(self, session: Session, ctx: ProcessContext) -> dict:
        """Runs once per indexing job after all files were processed (e.g. cross-file resolution)."""
        ...


def get_processors() -> list[FileProcessor]:
    from app.documents.processor import DocumentProcessor
    from app.parsing.processor import CodeProcessor

    return [CodeProcessor(), DocumentProcessor()]
