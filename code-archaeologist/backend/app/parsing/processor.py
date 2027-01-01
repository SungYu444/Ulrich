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
                                      File.path, File.language, FileImport.kind)
                               .join(File, File.id == FileImport.file_id)
                               .where(FileImport.repository_id == repo_id)).all()
        changed = 0
        for imp_id, module, current, path, language, kind in rows:
            resolved = resolver.resolve(language, path, module, kind)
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

    def resolve(self, language: str, importer: str, module: str, kind: str | None = None) -> str | None:
        if language == "python":
            return self._python(importer, module)
        if language in ("javascript", "typescript", "tsx"):
            return self._js(importer, module)
        if language == "go":
            return self._go(module)
        if language == "java":
            return self._java(module)
        if language == "rust":
            return self._rust(importer, module)
        if language == "csharp":
            return self._csharp(module)
        if language == "kotlin":
            return self._kotlin(module)
        if language == "ruby":
            return self._ruby(importer, module)
        if language in ("c", "cpp"):
            return self._c_include(importer, module, kind)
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

    def _first_file(self, candidates: list[str]) -> str | None:
        for cand in candidates:
            cand = cand.lstrip("/")
            if cand in self.files:
                return cand
        return None

    def _java(self, module: str) -> str | None:
        name = module[:-2] if module.endswith(".*") else module
        parts = [p for p in name.split(".") if p]
        if not parts:
            return None
        roots = ("", "src/main/java", "src/test/java", "src/java", "src", "java")
        # Try the full path as a type, then drop trailing segments (class, then member).
        stems = ["/".join(parts[:i]) for i in range(len(parts), 0, -1)]
        for stem in stems:
            for root in roots:
                base = posixpath.join(root, stem) if root else stem
                found = self._first_file([f"{base}.java"])
                if found:
                    return found
                if base in self.dirs:
                    return base
        return None

    def _rust_crate_root(self, importer: str) -> str:
        parts = importer.split("/")
        if "src" in parts:
            return "/".join(parts[: parts.index("src") + 1])
        directory = posixpath.dirname(importer)
        while True:
            prefix = f"{directory}/" if directory else ""
            if f"{prefix}lib.rs" in self.files or f"{prefix}main.rs" in self.files:
                return directory
            if not directory:
                return posixpath.dirname(importer)
            directory = posixpath.dirname(directory)

    def _rust_mod_dir(self, importer: str) -> str:
        base = posixpath.basename(importer)
        directory = posixpath.dirname(importer)
        if base in ("mod.rs", "lib.rs", "main.rs"):
            return directory
        stem = posixpath.splitext(base)[0]
        return posixpath.join(directory, stem) if directory else stem

    def _rust_lookup(self, base: str, parts: list[str]) -> str | None:
        if not parts:
            if base:
                found = self._first_file([f"{base}.rs", f"{base}/mod.rs"])
                if found:
                    return found
                if base in self.dirs:
                    return base
            return None
        # The last segment may be an item inside a module, so try prefixes from longest to shortest.
        for i in range(len(parts), 0, -1):
            rel = "/".join(parts[:i])
            stem = posixpath.join(base, rel) if base else rel
            found = self._first_file([f"{stem}.rs", f"{stem}/mod.rs"])
            if found:
                return found
        return None

    def _rust(self, importer: str, module: str) -> str | None:
        raw = module.replace(" ", "")
        if not raw:
            return None
        parts = [p for p in raw.split("::") if p]
        if not parts:
            return None
        if parts[0] in ("std", "core", "alloc"):
            return None
        crate_root = self._rust_crate_root(importer)
        if parts[0] == "crate":
            return self._rust_lookup(crate_root, parts[1:])
        if parts[0] == "self":
            return self._rust_lookup(self._rust_mod_dir(importer), parts[1:])
        if parts[0] == "super":
            base = self._rust_mod_dir(importer)
            rest = parts[:]
            while rest and rest[0] == "super":
                base = posixpath.dirname(base)
                rest = rest[1:]
            return self._rust_lookup(base, rest)
        # `mod foo;` is stored as a bare module name relative to the current module.
        if len(parts) == 1:
            found = self._rust_lookup(self._rust_mod_dir(importer), parts)
            if found:
                return found
        return self._rust_lookup(crate_root, parts)

    def _kotlin(self, module: str) -> str | None:
        name = module[:-2] if module.endswith(".*") else module
        parts = [p for p in name.split(".") if p]
        if not parts:
            return None
        roots = ("", "src/main/kotlin", "src/test/kotlin", "src/kotlin", "src", "kotlin")
        stems = ["/".join(parts[:i]) for i in range(len(parts), 0, -1)]
        for stem in stems:
            for root in roots:
                base = posixpath.join(root, stem) if root else stem
                found = self._first_file([f"{base}.kt"])
                if found:
                    return found
                if base in self.dirs:
                    return base
        return None

    def _ruby(self, importer: str, module: str) -> str | None:
        if not module or module.startswith("/"):
            return None
        rel = module[:-3] if module.endswith(".rb") else module
        candidates = []
        if not module.startswith("."):
            candidates.extend([f"{rel}.rb", f"lib/{rel}.rb"])
        base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), rel)).lstrip("/")
        if not base.startswith(".."):
            candidates.append(f"{base}.rb")
        return self._first_file(candidates)

    def _c_include(self, importer: str, module: str, kind: str | None = None) -> str | None:
        # Angle-bracket includes are system headers, even when a local file has the same name.
        if kind == "system" or not module or module.startswith("/"):
            return None
        local = posixpath.normpath(posixpath.join(posixpath.dirname(importer), module)).lstrip("/")
        candidates = []
        if not local.startswith(".."):
            candidates.append(local)
        candidates.extend([module, f"include/{module}", f"src/{module}"])
        return self._first_file(candidates)

    def _csharp(self, module: str) -> str | None:
        parts = [p for p in module.split(".") if p]
        if not parts:
            return None
        roots = ("", "src")
        stems = ["/".join(parts[:i]) for i in range(len(parts), 0, -1)]
        for stem in stems:
            for root in roots:
                base = posixpath.join(root, stem) if root else stem
                found = self._first_file([f"{base}.cs"])
                if found:
                    return found
                if base in self.dirs:
                    return base
        return None
