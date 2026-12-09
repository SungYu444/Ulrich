"""Deterministic, structure-aware document chunking.

Chunks follow the document's own structure: one chunk per heading section (its own text, with the
heading breadcrumb as context). Sections are only split when larger than ``max_chars``, and then on
paragraph boundaries outside fenced code blocks. Line numbers are 1-based and inclusive.
"""

from __future__ import annotations

import hashlib
import posixpath
import re
from dataclasses import dataclass, field

MAX_CHARS = 2400
MIN_SPLIT_CHARS = 400

_ATX = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(```+|~~~+)")
_SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_RST_UNDERLINE = re.compile(r"^([=\-~`^\"'*+#:.<>_])\1{2,}[ \t]*$")
_ADOC = re.compile(r"^(={1,6})[ \t]+(.+?)[ \t]*$")
_ADR_PATH = re.compile(r"(^|/)(adrs?|decisions|architecture[-_]decisions?)(/|$)|(^|/)adr[-_]?\d+", re.IGNORECASE)
_STATUS = re.compile(r"^\s*(?:\*\*|__)?status(?:\*\*|__)?\s*[:\-]\s*(?:\*\*|__)?([A-Za-z][\w -]{1,40})", re.IGNORECASE)


@dataclass
class Chunk:
    ordinal: int
    heading: str | None
    heading_path: list[str]
    level: int
    start_line: int
    end_line: int
    text: str
    content_hash: str = ""


@dataclass
class ChunkedDocument:
    title: str
    kind: str  # adr | readme | changelog | design | doc
    chunks: list[Chunk]
    meta: dict = field(default_factory=dict)


@dataclass
class _Section:
    heading: str | None
    level: int
    heading_line: int  # 0 for the preamble
    lines: list[tuple[int, str]]  # (line_no, text) of the body


def _markdown_sections(lines: list[str]) -> list[_Section]:
    sections = [_Section(None, 0, 0, [])]
    fence: str | None = None
    i = 0
    if lines and lines[0].strip() == "---":  # YAML front matter: keep as preamble text, never headings
        end = next((j for j in range(1, min(len(lines), 200)) if lines[j].strip() in ("---", "...")), None)
        if end is not None:
            sections[0].lines.extend((j + 1, lines[j]) for j in range(end + 1))
            i = end + 1
    while i < len(lines):
        line = lines[i]
        m = _FENCE.match(line)
        if m:
            marker = m.group(1)[0] * 3
            if fence is None:
                fence = marker
            elif line.strip().startswith(fence):
                fence = None
            sections[-1].lines.append((i + 1, line))
            i += 1
            continue
        if fence is None:
            m = _ATX.match(line)
            if m:
                sections.append(_Section(m.group(2).strip(), len(m.group(1)), i + 1, []))
                i += 1
                continue
            if (line.strip() and i + 1 < len(lines) and _SETEXT.match(lines[i + 1])
                    and not _FENCE.match(line) and not line.lstrip().startswith(("-", "*", ">", "|"))):
                level = 1 if lines[i + 1].strip().startswith("=") else 2
                sections.append(_Section(line.strip(), level, i + 1, []))
                i += 2
                continue
        sections[-1].lines.append((i + 1, line))
        i += 1
    return sections


def _rst_sections(lines: list[str]) -> list[_Section]:
    sections = [_Section(None, 0, 0, [])]
    levels: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        # Overline + title + underline, or title + underline.
        if (_RST_UNDERLINE.match(line) and i + 2 < len(lines) and lines[i + 1].strip()
                and _RST_UNDERLINE.match(lines[i + 2]) and lines[i + 2].strip()[0] == line.strip()[0]):
            key = "o" + line.strip()[0]
            title, title_line, i = lines[i + 1].strip(), i + 2, i + 3
        elif (line.strip() and not _RST_UNDERLINE.match(line) and i + 1 < len(lines)
              and _RST_UNDERLINE.match(lines[i + 1]) and len(lines[i + 1].rstrip()) >= len(line.rstrip())):
            key = lines[i + 1].strip()[0]
            title, title_line, i = line.strip(), i + 1, i + 2
        else:
            sections[-1].lines.append((i + 1, line))
            i += 1
            continue
        if key not in levels:
            levels.append(key)
        sections.append(_Section(title, min(levels.index(key) + 1, 6), title_line, []))
    return sections


def _asciidoc_sections(lines: list[str]) -> list[_Section]:
    sections = [_Section(None, 0, 0, [])]
    in_block = False
    for i, line in enumerate(lines):
        if line.strip() in ("----", "...."):
            in_block = not in_block
        m = None if in_block else _ADOC.match(line)
        if m:
            sections.append(_Section(m.group(2), len(m.group(1)), i + 1, []))
        else:
            sections[-1].lines.append((i + 1, line))
    return sections


def _split_paragraphs(body: list[tuple[int, str]], max_chars: int) -> list[list[tuple[int, str]]]:
    """Split on blank lines outside fences into pieces no larger than max_chars (when possible)."""
    paragraphs: list[list[tuple[int, str]]] = [[]]
    fence = False
    for ln, text in body:
        if _FENCE.match(text):
            fence = not fence
        if not fence and not text.strip():
            if paragraphs[-1]:
                paragraphs.append([])
            continue
        paragraphs[-1].append((ln, text))
    paragraphs = [p for p in paragraphs if p]
    pieces: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    size = 0
    for p in paragraphs:
        psize = sum(len(t) + 1 for _, t in p)
        if current and size + psize > max_chars and size >= MIN_SPLIT_CHARS:
            pieces.append(current)
            current, size = [], 0
        if psize > max_chars * 2:  # a single enormous paragraph: hard-split by lines
            if current:
                pieces.append(current)
                current, size = [], 0
            for j in range(0, len(p), 40):
                pieces.append(p[j:j + 40])
            continue
        current = current + ([(p[0][0] - 1, "")] if current else []) + p
        size += psize
    if current:
        pieces.append(current)
    return pieces


def _title_from(path: str, sections: list[_Section], text: str) -> str:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    if m:
        t = re.search(r"^title:[ \t]*['\"]?([^'\"\n]+?)['\"]?[ \t]*$", m.group(1), re.MULTILINE)
        if t:
            return t.group(1)
    for s in sections:
        if s.heading:
            return s.heading
    return posixpath.basename(path)


def classify(path: str) -> str:
    name = posixpath.basename(path).lower()
    if _ADR_PATH.search(path):
        return "adr"
    if name.startswith("readme"):
        return "readme"
    if name.startswith(("changelog", "changes", "history", "news", "release")):
        return "changelog"
    if any(seg in path.lower() for seg in ("design", "rfc", "proposal", "architecture")):
        return "design"
    return "doc"


def chunk_document(path: str, language: str, text: str, max_chars: int = MAX_CHARS) -> ChunkedDocument:
    lines = text.splitlines()
    if language == "markdown":
        sections = _markdown_sections(lines)
    elif language == "rst":
        sections = _rst_sections(lines)
    elif language == "asciidoc":
        sections = _asciidoc_sections(lines)
    else:
        sections = [_Section(None, 0, 0, [(i + 1, line) for i, line in enumerate(lines)])]

    title = _title_from(path, sections, text)
    chunks: list[Chunk] = []
    stack: list[tuple[int, str]] = []  # (level, heading)
    for sec in sections:
        if sec.heading is not None:
            while stack and stack[-1][0] >= sec.level:
                stack.pop()
            stack.append((sec.level, sec.heading))
        body = sec.lines
        while body and not body[0][1].strip():
            body = body[1:]
        while body and not body[-1][1].strip():
            body = body[:-1]
        if not body:
            continue  # heading-only parent: its title appears in children's heading_path
        breadcrumb = [h for _, h in stack]
        for piece in _split_paragraphs(body, max_chars) if sum(len(t) + 1 for _, t in body) > max_chars else [body]:
            start = sec.heading_line if (piece is body or piece[0] == body[0]) and sec.heading_line else piece[0][0]
            content = "\n".join(t for _, t in piece).strip("\n")
            chunks.append(Chunk(ordinal=len(chunks), heading=sec.heading, heading_path=breadcrumb, level=sec.level,
                                start_line=start, end_line=piece[-1][0], text=content,
                                content_hash=hashlib.sha256(content.encode()).hexdigest()))

    kind = classify(path)
    meta: dict = {}
    if kind == "adr":
        for line in lines[:60]:
            m = _STATUS.match(line)
            if m:
                meta["status"] = m.group(1).strip().lower()
                break
        else:
            for i, line in enumerate(lines[:60]):
                if re.match(r"^#{1,6}\s*status\s*$", line.strip(), re.IGNORECASE):
                    nxt = next((x.strip() for x in lines[i + 1:i + 6] if x.strip()), "")
                    if nxt:
                        meta["status"] = nxt.split()[0].strip("*_.").lower()
                    break
    return ChunkedDocument(title=title[:500], kind=kind, chunks=chunks, meta=meta)
