"""Read-only Git history and object access built on :class:`GitRunner`."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime

from app.gitops.runner import GitError, GitRunner, validate_ref, validate_sha
from app.security.paths import validate_repo_relative_path

_ABBREV_SHA = re.compile(r"^[0-9a-fA-F]{7,64}$")

_NUMSTAT_RE = re.compile(r"^(\d+|-)\t(\d+|-)\t(.*)$", re.S)
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


@dataclass
class FileChange:
    change_type: str  # A, M, D, R, C, T
    path: str
    old_path: str | None = None
    similarity: int | None = None
    old_blob: str | None = None
    new_blob: str | None = None
    new_mode: str | None = None
    additions: int | None = None
    deletions: int | None = None


@dataclass
class CommitRecord:
    sha: str
    parents: list[str]
    author_name: str
    author_email: str
    authored_at: datetime
    committer_name: str
    committer_email: str
    committed_at: datetime
    message: str
    changes: list[FileChange] = field(default_factory=list)

    @property
    def is_merge(self) -> bool:
        return len(self.parents) > 1

    @property
    def summary(self) -> str:
        return self.message.strip().splitlines()[0][:500] if self.message.strip() else ""


@dataclass
class TreeEntry:
    mode: str
    obj_type: str
    sha: str
    size: int | None
    path: str


def _parse_changes(tokens: list[str]) -> list[FileChange]:
    changes: list[FileChange] = []
    by_path: dict[str, FileChange] = {}
    i = 0
    while i < len(tokens):
        tok = tokens[i].lstrip("\n")
        if not tok:
            i += 1
            continue
        if tok.startswith(":"):
            meta = tok[1:].split(" ")
            # old_mode new_mode old_sha new_sha status
            status = meta[4] if len(meta) > 4 else "M"
            kind = status[0]
            sim = int(status[1:]) if len(status) > 1 and status[1:].isdigit() else None
            if kind in ("R", "C"):
                old_path, path = tokens[i + 1], tokens[i + 2]
                i += 3
            else:
                old_path, path = None, tokens[i + 1]
                i += 2
            ch = FileChange(change_type=kind, path=path, old_path=old_path, similarity=sim,
                            old_blob=meta[2] if len(meta) > 2 else None,
                            new_blob=meta[3] if len(meta) > 3 else None,
                            new_mode=meta[1] if len(meta) > 1 else None)
            changes.append(ch)
            by_path[path] = ch
            continue
        m = _NUMSTAT_RE.match(tok)
        if m:
            add, dele, path = m.group(1), m.group(2), m.group(3)
            if path == "":
                path = tokens[i + 2] if i + 2 < len(tokens) else ""
                i += 3
            else:
                i += 1
            ch = by_path.get(path)
            if ch is not None:
                ch.additions = None if add == "-" else int(add)
                ch.deletions = None if dele == "-" else int(dele)
            continue
        i += 1
    return changes


_LOG_FORMAT = "%x1e%H%x1f%P%x1f%an%x1f%ae%x1f%aI%x1f%cn%x1f%ce%x1f%cI%x1f%B"


class GitRepository:
    def __init__(self, runner: GitRunner):
        self.git = runner

    # ---- refs -------------------------------------------------------------
    def is_repository(self) -> bool:
        try:
            self.git.run("rev-parse", "--git-dir")
            return True
        except GitError:
            return False

    def default_branch(self) -> str | None:
        out = self.git.text("symbolic-ref", "--quiet", "--short", "HEAD", ok_codes=(0, 1)).strip()
        return out or None

    def branches(self) -> list[str]:
        out = self.git.text("for-each-ref", "--format=%(refname:short)", "refs/heads/")
        return [b for b in out.splitlines() if b]

    def resolve(self, ref: str) -> str:
        validate_ref(ref)
        out = self.git.text("rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}",
                            ok_codes=(0, 1)).strip()
        if not out:
            raise GitError(f"Unknown ref: {ref}")
        return validate_sha(out)

    def resolve_commit(self, value: str) -> str:
        """Resolve a full or abbreviated SHA, or a validated ref, to a commit SHA."""
        value = value.strip()
        if _ABBREV_SHA.match(value):
            spec = f"{value.lower()}^{{commit}}"
        else:
            validate_ref(value)
            spec = f"{value}^{{commit}}"
        out = self.git.text("rev-parse", "--verify", "--quiet", "--end-of-options", spec,
                            ok_codes=(0, 1, 128)).strip()
        if not out or "\n" in out:
            raise GitError(f"Unknown commit: {value}")
        return validate_sha(out)

    def reachable(self, head: str) -> set[str]:
        """SHAs reachable from ``head``, including ``head`` itself."""
        validate_sha(head)
        out = self.git.text("rev-list", "--end-of-options", head)
        return {line.strip() for line in out.splitlines() if line.strip()}

    def tree_entry(self, commit: str, path: str) -> TreeEntry | None:
        """One path at ``commit``, or None when it is absent."""
        validate_sha(commit)
        validate_repo_relative_path(path)
        raw = self.git.text("ls-tree", "-z", "--long", "--end-of-options", commit, "--", path)
        for line in raw.split("\x00"):
            if not line:
                continue
            meta, _, found = line.partition("\t")
            parts = meta.split()
            if len(parts) < 4 or found != path:
                continue
            size = int(parts[3]) if parts[3].isdigit() else None
            return TreeEntry(mode=parts[0], obj_type=parts[1], sha=parts[2], size=size, path=found)
        return None

    def read_text_file(self, commit: str, path: str, max_bytes: int) -> str | None:
        """UTF-8 text of a blob at ``commit:path``. None for missing, binary, symlink, or oversized files."""
        entry = self.tree_entry(commit, path)
        if entry is None or entry.obj_type != "blob" or entry.mode == "120000":
            return None
        if entry.size is not None and entry.size > max_bytes:
            return None
        data = self.read_blobs([entry.sha], max_bytes).get(entry.sha)
        if data is None or b"\x00" in data[:8192]:
            return None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return None

    def commit_record(self, sha: str) -> CommitRecord:
        """Metadata for one commit (no file list)."""
        validate_sha(sha)
        raw = self.git.text("show", "-s", f"--format={_LOG_FORMAT}", "--end-of-options", sha)
        records = list(self._parse_log(raw))
        if not records:
            raise GitError(f"Unknown commit: {sha}")
        return records[0]

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        validate_sha(ancestor)
        validate_sha(descendant)
        try:
            self.git.run("merge-base", "--is-ancestor", ancestor, descendant, ok_codes=(0,))
            return True
        except GitError:
            return False

    def has_commit(self, sha: str) -> bool:
        validate_sha(sha)
        out = self.git.run("cat-file", "-t", sha, ok_codes=(0, 1, 128)).strip()
        return out == b"commit"

    # ---- history ----------------------------------------------------------
    def log(self, head: str, exclude: list[str] | None = None, max_count: int | None = None) -> list[CommitRecord]:
        """Commits reachable from ``head`` but not from ``exclude`` (all parents, not only first-parent).

        Merge commits are reported with all parents; their file changes are computed against the
        first parent (``--diff-merges=first-parent``).
        """
        validate_sha(head)
        args = ["log", f"--format={_LOG_FORMAT}", "--raw", "--numstat", "-z", "-M",
                "--diff-merges=first-parent", "--no-abbrev", "--no-ext-diff", "--no-textconv",
                "--no-color", "--topo-order", "--reverse"]
        if max_count:
            args.append(f"--max-count={int(max_count)}")
        args.append("--end-of-options")
        args.append(head)
        for ex in exclude or []:
            args.append(f"^{validate_sha(ex)}")
        args.append("--")
        raw = self.git.text(*args)
        return list(self._parse_log(raw))

    @staticmethod
    def _parse_log(raw: str) -> Iterator[CommitRecord]:
        for record in raw.split("\x1e"):
            if not record.strip("\x00\n"):
                continue
            header, _, rest = record.partition("\x00")
            fields = header.split("\x1f")
            if len(fields) < 9:
                continue
            sha, parents, an, ae, ad, cn, ce, cd = fields[:8]
            message = "\x1f".join(fields[8:])
            yield CommitRecord(
                sha=sha, parents=parents.split() if parents else [],
                author_name=an, author_email=ae, authored_at=datetime.fromisoformat(ad),
                committer_name=cn, committer_email=ce, committed_at=datetime.fromisoformat(cd),
                message=message.rstrip("\n"), changes=_parse_changes(rest.split("\x00")),
            )

    def diff_tree(self, old: str, new: str) -> list[FileChange]:
        validate_sha(old) if old != EMPTY_TREE else None
        validate_sha(new)
        raw = self.git.text("diff-tree", "-r", "-z", "-M", "--raw", "--numstat", "--no-abbrev",
                            "--no-ext-diff", "--no-textconv", "--end-of-options", old, new, "--")
        return _parse_changes(raw.split("\x00"))

    def ls_tree(self, commit: str) -> list[TreeEntry]:
        validate_sha(commit)
        raw = self.git.text("ls-tree", "-r", "-z", "--long", "--full-tree", "--end-of-options", commit)
        entries: list[TreeEntry] = []
        for line in raw.split("\x00"):
            if not line:
                continue
            meta, _, path = line.partition("\t")
            parts = meta.split()
            if len(parts) < 4:
                continue
            size = int(parts[3]) if parts[3].isdigit() else None
            entries.append(TreeEntry(mode=parts[0], obj_type=parts[1], sha=parts[2], size=size, path=path))
        return entries

    def read_blobs(self, shas: list[str], max_total: int) -> dict[str, bytes]:
        """Reads blobs via a single ``cat-file --batch`` process (no filters/textconv applied)."""
        if not shas:
            return {}
        for s in shas:
            validate_sha(s)
        data = self.git.run("cat-file", "--batch", input_bytes=("\n".join(shas) + "\n").encode(),
                            max_output=max_total + 128 * len(shas) + 1024)
        out: dict[str, bytes] = {}
        pos = 0
        while pos < len(data):
            nl = data.index(b"\n", pos)
            header = data[pos:nl].decode()
            pos = nl + 1
            parts = header.split()
            if len(parts) == 2 and parts[1] == "missing":
                continue
            sha, _typ, size = parts[0], parts[1], int(parts[2])
            out[sha] = data[pos:pos + size]
            pos += size + 1
        return out

    def blame_commits(self, commit: str, path: str, start: int, end: int) -> dict[str, int]:
        """Returns {commit_sha: line_count} for commits that last touched lines start..end."""
        validate_sha(commit)
        validate_repo_relative_path(path)
        raw = self.git.text("blame", "--porcelain", "-w", "-M", "-C", f"-L{int(start)},{int(end)}",
                            commit, "--", path, timeout=120)
        counts: dict[str, int] = {}
        for line in raw.splitlines():
            m = re.match(r"^([0-9a-f]{40}) \d+ \d+ (\d+)$", line)
            if m:
                counts[m.group(1)] = counts.get(m.group(1), 0) + int(m.group(2))
        return counts

    def line_history(self, commit: str, path: str, start: int, end: int, max_count: int = 50) -> list[str]:
        """Commits that modified the line range (``git log -L``), newest first."""
        validate_sha(commit)
        validate_repo_relative_path(path)
        if any(c in path for c in ",:"):
            return []
        raw = self.git.text("log", "--format=%x1e%H", f"--max-count={int(max_count)}", "--no-ext-diff",
                            f"-L{int(start)},{int(end)}:{path}", commit, timeout=120,
                            max_output=64 * 1024 * 1024)
        shas = []
        for rec in raw.split("\x1e"):
            head = rec.strip().split("\n", 1)[0].strip()
            if re.fullmatch(r"[0-9a-f]{40}", head):
                shas.append(head)
        return shas

    def show_patch(self, sha: str, path: str | None = None, max_bytes: int = 200_000) -> str:
        validate_sha(sha)
        args = ["show", "--format=", "--no-ext-diff", "--no-textconv", "--no-color", "-M",
                "--diff-merges=first-parent", "--end-of-options", sha, "--"]
        if path:
            validate_repo_relative_path(path)
            args.append(path)
        try:
            return self.git.text(*args, max_output=max_bytes)
        except GitError as exc:
            if "exceeded" in str(exc):
                return "[patch truncated: exceeds size limit]"
            raise
