"""File language detection by name/extension (deterministic, no content sniffing)."""

from __future__ import annotations

from pathlib import PurePosixPath

_EXT = {
    ".py": "python", ".pyi": "python",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".mts": "typescript", ".cts": "typescript", ".tsx": "tsx",
    ".go": "go",
    ".md": "markdown", ".markdown": "markdown", ".mdx": "markdown",
    ".rst": "rst", ".adoc": "asciidoc", ".txt": "text",
    ".java": "java", ".kt": "kotlin", ".rb": "ruby", ".rs": "rust", ".c": "c", ".h": "c",
    ".cc": "cpp", ".cpp": "cpp", ".hpp": "cpp", ".cs": "csharp", ".php": "php", ".swift": "swift",
    ".scala": "scala", ".sh": "shell", ".bash": "shell", ".ps1": "powershell", ".sql": "sql",
    ".html": "html", ".css": "css", ".scss": "scss", ".json": "json", ".yaml": "yaml", ".yml": "yaml",
    ".toml": "toml", ".ini": "ini", ".xml": "xml", ".proto": "protobuf", ".tf": "terraform",
}
_NAMES = {"dockerfile": "dockerfile", "makefile": "make", "readme": "text", "license": "text"}

CODE_LANGUAGES = {
    "python", "javascript", "typescript", "tsx", "go", "java", "rust", "csharp",
    "kotlin", "ruby", "c", "cpp",
}
DOC_LANGUAGES = {"markdown", "rst", "asciidoc", "text"}


def detect_language(path: str) -> str | None:
    p = PurePosixPath(path)
    ext = p.suffix.lower()
    if ext in _EXT:
        return _EXT[ext]
    return _NAMES.get(p.name.lower())
