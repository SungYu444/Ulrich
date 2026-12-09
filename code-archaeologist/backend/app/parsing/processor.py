"""Indexing processor that stores Tree-sitter symbols and imports, then resolves imports to files."""

from __future__ import annotations

import posixpath
import re

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.db.models import File, FileContent, FileImport, Symbol
from app.ingestion.processors import ProcessContext
from app.parsing.extract import SUPPORTED_LANGUAGES, parse_source, stable_symbol_key

_JS_EXTS = ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts",
            "/index.ts", "/index.tsx", "/index.js", "/index.jsx")


class CodeProcessor:
    name = "code"

    def applies(self, file: File) -> bool:
        return file.language in SUPPORTED_LANGUAGES

    def process(self, session: Session, ctx: ProcessContext, file: File, content: str) -> None:
        self.remove(session, ctx, file)
        result = parse_source(file.language, content)  # type: ignore[arg-type]
        if result.symbols:
            session.execute(Symbol.__table__.insert(), [dict(
                repository_id=file.repository_id, file_id=file.id, path=file.path, language=file.language,
                name=s.name, qualified_name=s.qualified_name, kind=s.kind, parent_qualified_name=s.parent,
                start_line=s.start_line, end_line=s.end_line, signature=s.signature, docstring=s.docstring,
                body_hash=s.body_hash, stable_key=stable_symbol_key(file.lineage_key, s.kind, s.qualified_name),
                commit_sha=ctx.commit_sha) for s in result.symbols])
        if result.imports:
            session.execute(FileImport.__table__.insert(), [dict(
                repository_id=file.repository_id, file_id=file.id, module=i.module[:1000], names=i.names[:200],
                line=i.line, kind=i.kind) for i in result.imports])
        file.parse_status = "parsed_with_errors" if result.has_errors else "parsed"

    def remove(self, session: Session, ctx: ProcessContext, file: File) -> None:
        session.execute(delete(Symbol).where(Symbol.file_id == file.id))
        session.execute(delete(FileImport).where(FileImport.file_id == file.id))

    def finalize(self, session: Session, ctx: ProcessContext) -> dict:
        repo_id = ctx.repository.id
        # Keep denormalized paths in sync after renames.
        session.execute(update(Symbol).where(Symbol.repository_id == repo_id, Symbol.file_id == File.id,
                                             Symbol.path != File.path).values(path=File.path))
        files = {p for (p,) in session.execute(select(File.path).where(
            File.repository_id == repo_id, File.is_deleted.is_(False)))}
        resolver = ImportResolver(files, _go_module(session, repo_id))
        rows = session.execute(select(FileImport.id, FileImport.module, FileImport.resolved_path,
                                      File.path, File.language)
                               .join(File, File.id == FileImport.file_id)
                               .where(FileImport.repository_id == repo_id)).all()
        changed = 0
        for imp_id, module, current, path, language in rows:
            resolved = resolver.resolve(language, path, module)
            if resolved != current:
                session.execute(update(FileImport).where(FileImport.id == imp_id).values(resolved_path=resolved))
                changed += 1
        return {"imports_total": len(rows), "imports_reresolved": changed}


def _go_module(session: Session, repo_id) -> str | None:
    content = session.scalar(select(FileContent.content).join(File, File.content_hash == FileContent.content_hash)
                             .where(File.repository_id == repo_id, File.path == "go.mod",
                                    File.is_deleted.is_(False)))
    if content:
        m = re.search(r"^module\s+(\S+)", content, re.MULTILINE)
        if m:
            return m.group(1)
    return None


class ImportResolver:
    """Maps import specifiers to repository paths (files, or directories for Go packages)."""

    def __init__(self, files: set[str], go_module: str | None = None):
        self.files = files
        self.go_module = go_module
        self.dirs: set[str] = set()
        for f in files:
            d = posixpath.dirname(f)
            while d and d not in self.dirs:
                self.dirs.add(d)
                d = posixpath.dirname(d)

    def resolve(self, language: str, importer: str, module: str) -> str | None:
        if language == "python":
            return self._python(importer, module)
        if language in ("javascript", "typescript", "tsx"):
            return self._js(importer, module)
        if language == "go":
            return self._go(module)
        return None

    def _python(self, importer: str, module: str) -> str | None:
        level = len(module) - len(module.lstrip("."))
        name = module[level:]
        if level:
            base = posixpath.dirname(importer)
            for _ in range(level - 1):
                base = posixpath.dirname(base)
            bases = [base]
        else:
            # Absolute imports: repository root, then common source roots.
            bases = ["", "src", "lib"]
        rel = name.replace(".", "/")
        for base in bases:
            stem = posixpath.join(base, rel) if rel else base
            for cand in (f"{stem}.py", f"{stem}/__init__.py", f"{stem}.pyi"):
                cand = cand.lstrip("/")
                if cand in self.files:
                    return cand
        return None

    def _js(self, importer: str, module: str) -> str | None:
        if not module.startswith((".", "/")):
            return None
        stem = posixpath.normpath(posixpath.join(posixpath.dirname(importer), module)).lstrip("/")
        if stem.startswith(".."):
            return None
        # TS sources often import "./x.js" that is compiled from "./x.ts".
        stems = [stem]
        root, ext = posixpath.splitext(stem)
        if ext in (".js", ".jsx", ".mjs", ".cjs"):
            stems.append(root)
        for s in stems:
            for suffix in _JS_EXTS:
                if f"{s}{suffix}" in self.files:
                    return f"{s}{suffix}"
        return None

    def _go(self, module: str) -> str | None:
        if self.go_module and (module == self.go_module or module.startswith(self.go_module + "/")):
            rel = module[len(self.go_module):].lstrip("/")
            if rel == "" or rel in self.dirs:
                return rel or "."
        return None
