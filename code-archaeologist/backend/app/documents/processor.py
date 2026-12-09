"""Indexing processor for repository documentation (README, Markdown/RST/AsciiDoc/text docs, ADRs)."""

from __future__ import annotations

import posixpath

from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from app.db.models import DocChunk, File
from app.documents.chunking import chunk_document
from app.ingestion.languages import DOC_LANGUAGES
from app.ingestion.processors import ProcessContext

# Plain-text files that are legal boilerplate, not design documentation.
_SKIP_NAMES = {"license", "license.txt", "license.md", "copying", "copying.txt", "notice", "notice.txt",
               "licence", "licence.txt", "licence.md", "third_party_notices.txt", "requirements.txt"}


class DocumentProcessor:
    name = "docs"

    def applies(self, file: File) -> bool:
        return file.language in DOC_LANGUAGES and posixpath.basename(file.path).lower() not in _SKIP_NAMES

    def process(self, session: Session, ctx: ProcessContext, file: File, content: str) -> None:
        self.remove(session, ctx, file)
        doc = chunk_document(file.path, file.language or "text", content)
        if doc.chunks:
            session.execute(DocChunk.__table__.insert(), [dict(
                repository_id=file.repository_id, file_id=file.id, path=file.path, commit_sha=ctx.commit_sha,
                doc_title=doc.title, doc_kind=doc.kind, heading=c.heading, heading_path=c.heading_path,
                level=c.level, ordinal=c.ordinal, start_line=c.start_line, end_line=c.end_line, content=c.text,
                content_hash=c.content_hash, meta=doc.meta) for c in doc.chunks])
        file.parse_status = "chunked"

    def remove(self, session: Session, ctx: ProcessContext, file: File) -> None:
        session.execute(delete(DocChunk).where(DocChunk.file_id == file.id))

    def finalize(self, session: Session, ctx: ProcessContext) -> dict:
        res = session.execute(update(DocChunk).where(
            DocChunk.repository_id == ctx.repository.id, DocChunk.file_id == File.id, DocChunk.path != File.path)
            .values(path=File.path))
        return {"paths_updated": res.rowcount or 0}
