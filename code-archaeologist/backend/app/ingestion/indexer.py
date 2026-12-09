"""Repository indexing job: commits, file inventory, contents, and derived data.

Incremental strategy:
* Commits: ``git log <head> ^<previously indexed heads>`` (all reachable commits, merges included);
  inserts are idempotent (``ON CONFLICT DO NOTHING``).
* Snapshot: ``git diff-tree -M <previous snapshot> <head>`` gives added/modified/renamed/deleted paths;
  only those files are read and re-processed. Without a previous snapshot, the full tree is listed.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Commit, CommitFile, File, FileContent, IndexState, Repository
from app.db.session import session_scope
from app.github.linking import has_github_data, rebuild_links
from app.gitops.history import CommitRecord, GitRepository, TreeEntry
from app.gitops.runner import GitError, GitRunner
from app.ingestion.history_queries import lineage_root
from app.ingestion.languages import detect_language
from app.ingestion.processors import ProcessContext, get_processors
from app.jobs import JobContext, register_handler
from app.logging_setup import get_logger
from app.retrieval.evidence import refresh_evidence
from app.security.paths import PathFilter, resolve_repository_path

log = get_logger(__name__)

SYMLINK_MODE = "120000"
SUBMODULE_MODE = "160000"
COMMIT_BATCH = 500
BLOB_BATCH_BYTES = 32 * 1024 * 1024


class IndexingError(RuntimeError):
    pass


def open_git(repo: Repository) -> GitRepository:
    s = get_settings()
    path = resolve_repository_path(repo.local_path, s.repo_roots)
    return GitRepository(GitRunner(path, timeout=s.git_timeout_seconds, max_output_bytes=s.git_max_output_bytes))


@register_handler("index")
def index_job(ctx: JobContext) -> dict[str, Any]:
    return index_repository(ctx.repository_id, branch=ctx.params.get("branch"),
                            full=bool(ctx.params.get("full")), ctx=ctx)


def index_repository(repository_id: uuid.UUID, branch: str | None = None, full: bool = False,
                     ctx: JobContext | None = None) -> dict[str, Any]:
    settings = get_settings()
    started = time.perf_counter()
    stats: dict[str, Any] = {"commits_seen": 0, "commits_new": 0, "files_processed": 0,
                             "files_deleted": 0, "files_renamed": 0, "files_skipped": 0, "mode": "full"}
    if ctx is not None:
        ctx.stats = stats

    def progress(**kw: Any) -> None:
        if ctx is not None:
            ctx.progress(**kw)

    with session_scope() as s:
        repo = s.get(Repository, repository_id)
        if repo is None:
            raise IndexingError("Repository not found")
        s.expunge(repo)
    git = open_git(repo)
    branch = branch or repo.default_branch or git.default_branch()
    if not branch:
        raise IndexingError("Could not determine branch to index")
    head = git.resolve(branch)
    stats.update(branch=branch, head=head)
    progress(phase="commits", branch=branch, head=head)

    # ---- commits -----------------------------------------------------------------------------
    with session_scope() as s:
        known = [] if full else [st.last_commit_sha for st in s.scalars(
            select(IndexState).where(IndexState.repository_id == repository_id))]
    known = [k for k in dict.fromkeys(known) if git.has_commit(k)]
    commits = git.log(head, exclude=known, max_count=settings.max_commits_per_run)
    stats["commits_seen"] = len(commits)
    for i in range(0, len(commits), COMMIT_BATCH):
        with session_scope() as s:
            stats["commits_new"] += _store_commits(s, repository_id, commits[i:i + COMMIT_BATCH])
        progress(phase="commits", commits_done=min(i + COMMIT_BATCH, len(commits)), commits_total=len(commits))

    # ---- snapshot ----------------------------------------------------------------------------
    progress(phase="files")
    tree = {e.path: e for e in git.ls_tree(head)}
    if len(tree) > settings.max_repo_files:
        raise IndexingError(f"Repository has {len(tree)} files, exceeding MAX_REPO_FILES={settings.max_repo_files}")
    total_bytes = sum(e.size or 0 for e in tree.values())
    if total_bytes > settings.max_repo_bytes:
        raise IndexingError(f"Repository snapshot is {total_bytes} bytes, exceeding MAX_REPO_BYTES")

    prev = repo.snapshot_commit_sha
    use_incremental = bool(prev and not full and prev != head and git.has_commit(prev))
    to_process: set[str] = set()
    with session_scope() as s:
        if prev == head and not full:
            stats["mode"] = "unchanged"
        elif use_incremental:
            stats["mode"] = "incremental"
            for ch in git.diff_tree(prev, head):  # type: ignore[arg-type]
                if ch.change_type == "D":
                    _mark_deleted(s, repo, head, ch.path)
                    stats["files_deleted"] += 1
                elif ch.change_type == "R" and ch.old_path:
                    _rename(s, repository_id, ch.old_path, ch.path)
                    stats["files_renamed"] += 1
                    if ch.similarity is None or ch.similarity < 100 or \
                            detect_language(ch.old_path) != detect_language(ch.path):
                        to_process.add(ch.path)
                else:
                    to_process.add(ch.path)
        else:
            existing = {f.path for f in s.scalars(select(File).where(
                File.repository_id == repository_id, File.is_deleted.is_(False)))}
            for gone in existing - set(tree):
                _mark_deleted(s, repo, head, gone)
                stats["files_deleted"] += 1
            to_process = set(tree)
        if stats["mode"] != "full":
            stale = _stale_paths(s, repo, tree)
            stats["files_reconciled"] = len(stale - to_process)
            to_process |= stale

    _process_files(repo, git, head, tree, sorted(to_process), stats, progress)

    progress(phase="relationships")
    pctx = ProcessContext(repository=repo, commit_sha=head)
    for proc in get_processors():
        with session_scope() as s:
            stats[f"{proc.name}_finalize"] = proc.finalize(s, pctx)

    # Newly indexed commits may reference already-synced PRs/issues; links are derived deterministically.
    with session_scope() as s:
        if has_github_data(s, repository_id):
            stats["github_links"] = rebuild_links(s, repository_id)

    progress(phase="evidence")
    with session_scope() as s:
        stats["evidence"] = refresh_evidence(s, repository_id)

    with session_scope() as s:
        stmt = pg_insert(IndexState).values(repository_id=repository_id, branch=branch, last_commit_sha=head)
        s.execute(stmt.on_conflict_do_update(index_elements=["repository_id", "branch"],
                                             set_={"last_commit_sha": head, "updated_at": datetime.now(UTC)}))
        s.execute(update(Repository).where(Repository.id == repository_id).values(
            snapshot_commit_sha=head, snapshot_branch=branch, last_indexed_at=datetime.now(UTC),
            default_branch=repo.default_branch or branch))

    stats["duration_ms"] = round((time.perf_counter() - started) * 1000)
    progress(phase="done")
    log.info("index_complete", repository_id=str(repository_id), **{k: v for k, v in stats.items()
                                                                    if not isinstance(v, dict)})
    return stats


def _store_commits(s: Session, repository_id: uuid.UUID, commits: list[CommitRecord]) -> int:
    if not commits:
        return 0
    rows = [dict(repository_id=repository_id, sha=c.sha, parents=c.parents, is_merge=c.is_merge,
                 author_name=c.author_name[:255], author_email=c.author_email[:320], authored_at=c.authored_at,
                 committer_name=c.committer_name[:255], committed_at=c.committed_at, summary=c.summary,
                 message=c.message.replace("\x00", ""), files_changed=len(c.changes)) for c in commits]
    inserted = s.execute(pg_insert(Commit).values(rows).on_conflict_do_nothing(
        constraint="uq_commits_repo_sha").returning(Commit.id, Commit.sha)).all()
    ids = {sha: cid for cid, sha in inserted}
    file_rows = []
    for c in commits:
        cid = ids.get(c.sha)
        if cid is None:
            continue
        for ch in c.changes:
            file_rows.append(dict(repository_id=repository_id, commit_id=cid, path=ch.path,
                                  old_path=ch.old_path, change_type=ch.change_type, similarity=ch.similarity,
                                  additions=ch.additions, deletions=ch.deletions))
    for i in range(0, len(file_rows), 5000):
        s.execute(pg_insert(CommitFile).values(file_rows[i:i + 5000]))
    return len(ids)


def _mark_deleted(s: Session, repo: Repository, head: str, path: str) -> None:
    f = s.scalar(select(File).where(File.repository_id == repo.id, File.path == path))
    if f is None or f.is_deleted:
        return
    pctx = ProcessContext(repository=repo, commit_sha=head)
    for proc in get_processors():
        proc.remove(s, pctx, f)
    f.is_deleted = True
    f.deleted_at = datetime.now(UTC)


def _rename(s: Session, repository_id: uuid.UUID, old: str, new: str) -> None:
    src = s.scalar(select(File).where(File.repository_id == repository_id, File.path == old))
    if src is None:
        return
    s.execute(delete(File).where(File.repository_id == repository_id, File.path == new, File.id != src.id))
    src.path = new
    src.language = detect_language(new)


def _stale_paths(s: Session, repo: Repository, tree: dict[str, TreeEntry]) -> set[str]:
    """Snapshot files whose stored state no longer matches what a fresh index would produce.

    Git diffs only reveal content changes. This also catches files that were stored before a
    processor (parser, document chunker) existed, files never recorded, and files whose
    exclusion status changed because exclusion patterns were edited.
    """
    path_filter = PathFilter(get_settings().exclude_pattern_list + list(repo.exclude_patterns or []))
    processors = get_processors()
    rows = {f.path: f for f in s.scalars(select(File).where(
        File.repository_id == repo.id, File.is_deleted.is_(False)))}
    stale: set[str] = set()
    for path in tree:
        f = rows.get(path)
        if f is None:
            stale.add(path)
        elif (f.parse_status == "excluded") != path_filter.excluded(path):
            stale.add(path)
        elif f.parse_status in ("stored", "pending") and any(p.applies(f) for p in processors):
            stale.add(path)
    return stale


def _decode(data: bytes) -> str | None:
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _process_files(repo: Repository, git: GitRepository, head: str, tree: dict[str, TreeEntry],
                   paths: list[str], stats: dict[str, Any], progress) -> None:
    settings = get_settings()
    path_filter = PathFilter(settings.exclude_pattern_list + list(repo.exclude_patterns or []))
    processors = get_processors()
    pctx = ProcessContext(repository=repo, commit_sha=head)

    readable: list[TreeEntry] = []
    with session_scope() as s:
        for path in paths:
            entry = tree.get(path)
            if entry is None:
                continue
            status = None
            if entry.mode == SYMLINK_MODE:
                status = "skipped_symlink"
            elif entry.mode == SUBMODULE_MODE or entry.obj_type != "blob":
                status = "skipped_submodule"
            elif path_filter.excluded(path):
                status = "excluded"
            elif (entry.size or 0) > settings.max_file_bytes:
                status = "too_large"
            if status:
                f = _upsert_file(s, repo.id, entry, None, status)
                for proc in processors:
                    proc.remove(s, pctx, f)
                stats["files_skipped"] += 1
            else:
                readable.append(entry)

    batch: list[TreeEntry] = []
    batch_bytes = 0
    done = 0
    for entry in readable + [None]:  # type: ignore[list-item]
        if entry is not None and batch_bytes + (entry.size or 0) <= BLOB_BATCH_BYTES and len(batch) < 2000:
            batch.append(entry)
            batch_bytes += entry.size or 0
            continue
        if batch:
            blobs = git.read_blobs([e.sha for e in batch], max_total=batch_bytes)
            with session_scope() as s:
                for e in batch:
                    data = blobs.get(e.sha)
                    content = _decode(data) if data is not None else None
                    if content is None:
                        f = _upsert_file(s, repo.id, e, None, "binary" if data is not None else "missing")
                        for proc in processors:
                            proc.remove(s, pctx, f)
                        stats["files_skipped"] += 1
                        continue
                    digest = hashlib.sha256(data).hexdigest()  # type: ignore[arg-type]
                    s.execute(pg_insert(FileContent).values(content_hash=digest, size=len(data),  # type: ignore[arg-type]
                                                            content=content).on_conflict_do_nothing())
                    f = _upsert_file(s, repo.id, e, digest, "stored")
                    for proc in processors:
                        if proc.applies(f):
                            try:
                                with s.begin_nested():
                                    proc.process(s, pctx, f, content)
                            except Exception as exc:  # one bad file must not fail the job
                                f.parse_status = "failed"
                                f.parse_error = f"{proc.name}: {type(exc).__name__}: {exc}"[:2000]
                                log.warning("file_processing_failed", path=e.path, processor=proc.name,
                                            error=type(exc).__name__)
                    stats["files_processed"] += 1
            done += len(batch)
            progress(phase="files", files_done=done, files_total=len(readable))
        if entry is None:
            break
        batch, batch_bytes = [entry], entry.size or 0


def _upsert_file(s: Session, repository_id: uuid.UUID, e: TreeEntry, content_hash: str | None,
                 status: str) -> File:
    f = s.scalar(select(File).where(File.repository_id == repository_id, File.path == e.path))
    if f is None:
        f = File(repository_id=repository_id, path=e.path, lineage_key=lineage_root(s, repository_id, e.path))
        s.add(f)
    elif f.is_deleted:
        f.lineage_key = lineage_root(s, repository_id, e.path)
    f.language = detect_language(e.path)
    f.blob_sha = e.sha
    f.size = e.size
    f.mode = e.mode
    f.content_hash = content_hash
    f.parse_status = status
    f.parse_error = None
    f.is_deleted = False
    f.deleted_at = None
    s.flush()
    return f


__all__ = ["index_repository", "IndexingError", "GitError"]
