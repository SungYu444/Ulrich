"""Repository registration, indexing, and history exploration endpoints."""

from __future__ import annotations

import uuid
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.schemas import (
    CommitFileOut,
    CommitOut,
    FileOut,
    IndexRequest,
    IndexStatusOut,
    JobOut,
    RepositoryCreate,
    RepositoryOut,
    RepositoryUpdate,
)
from app.config import get_settings
from app.db.models import Commit, CommitFile, File, FileContent, IndexState, Job, Repository
from app.db.session import get_db
from app.errors import AppError, ConflictError, NotFoundError
from app.gitops.history import GitRepository
from app.gitops.runner import GitError, GitRunner, validate_ref
from app.ingestion.history_queries import commits_for_paths, path_history
from app.ingestion.languages import CODE_LANGUAGES, detect_language
from app.jobs import enqueue, latest_jobs
from app.maintenance import gc_file_contents
from app.parsing.extract import parse_source
from app.security.paths import resolve_repository_path, validate_repo_relative_path
from app.security.redaction import redact

router = APIRouter(prefix="/repositories", tags=["repositories"])


def get_repo(db: Session, repository_id: uuid.UUID) -> Repository:
    repo = db.get(Repository, repository_id)
    if repo is None:
        raise NotFoundError("Repository not found")
    return repo


_COUNT_TABLES = {
    "commits": "commits WHERE repository_id = :r",
    "files": "files WHERE repository_id = :r AND NOT is_deleted",
    "symbols": "symbols WHERE repository_id = :r",
    "pull_requests": "pull_requests WHERE repository_id = :r",
    "issues": "issues WHERE repository_id = :r",
    "doc_chunks": "doc_chunks WHERE repository_id = :r",
}


def _counts(db: Session, repo_id: uuid.UUID) -> dict[str, int]:
    parts = [f"(SELECT count(*) FROM {clause}) AS {name}"  # noqa: S608 (static table names)
             for name, clause in _COUNT_TABLES.items() if _has_table(db, name)]
    row = db.execute(text("SELECT " + ", ".join(parts)), {"r": repo_id}).mappings().one()
    return {k: int(v) for k, v in row.items()}


def _has_table(db: Session, name: str) -> bool:
    return bool(db.execute(text("SELECT to_regclass(:n) IS NOT NULL"), {"n": name}).scalar())


def _check_ref(ref: str) -> None:
    try:
        validate_ref(ref)
    except GitError as exc:
        raise AppError(str(exc), code="invalid_ref") from exc


def _repo_out(db: Session, repo: Repository, detail: bool = False) -> RepositoryOut:
    out = RepositoryOut.model_validate(repo)
    jobs = latest_jobs(db, repo.id, limit=1)
    out.latest_job = JobOut.model_validate(jobs[0]) if jobs else None
    out.counts = _counts(db, repo.id)
    if detail:
        try:
            out.branches = git_for(repo).branches()
        except (GitError, AppError):
            out.branches = []
    return out


def git_for(repo: Repository) -> GitRepository:
    s = get_settings()
    path = resolve_repository_path(repo.local_path, s.repo_roots)
    return GitRepository(GitRunner(path, timeout=60))


@router.post("", status_code=status.HTTP_201_CREATED, response_model=RepositoryOut)
def register_repository(body: RepositoryCreate, db: Session = Depends(get_db)) -> RepositoryOut:
    settings = get_settings()
    path = resolve_repository_path(body.path, settings.repo_roots)
    git = GitRepository(GitRunner(path, timeout=30))
    if not git.is_repository():
        raise AppError("Path is not a readable Git repository", code="not_a_repository")
    branch = body.default_branch
    if branch:
        _check_ref(branch)
        try:
            git.resolve(branch)
        except GitError as exc:
            raise AppError(f"Branch not found: {branch}", code="unknown_branch") from exc
    else:
        branch = git.default_branch()
    repo = Repository(name=body.name or path.name, local_path=str(path), default_branch=branch,
                      github_owner=body.github_owner, github_repo=body.github_repo,
                      allow_cloud_llm=body.allow_cloud_llm, exclude_patterns=body.exclude_patterns)
    db.add(repo)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Repository is already registered") from exc
    db.refresh(repo)
    return _repo_out(db, repo)


@router.get("", response_model=list[RepositoryOut])
def list_repositories(db: Session = Depends(get_db)) -> list[RepositoryOut]:
    repos = db.scalars(select(Repository).order_by(Repository.created_at.desc())).all()
    return [_repo_out(db, r) for r in repos]


@router.get("/{repository_id}", response_model=RepositoryOut)
def get_repository(repository_id: uuid.UUID, db: Session = Depends(get_db)) -> RepositoryOut:
    return _repo_out(db, get_repo(db, repository_id), detail=True)


@router.patch("/{repository_id}", response_model=RepositoryOut)
def update_repository(repository_id: uuid.UUID, body: RepositoryUpdate,
                      db: Session = Depends(get_db)) -> RepositoryOut:
    repo = get_repo(db, repository_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("default_branch"):
        _check_ref(data["default_branch"])
    for key, value in data.items():
        setattr(repo, key, value)
    db.commit()
    db.refresh(repo)
    return _repo_out(db, repo)


@router.delete("/{repository_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_repository(repository_id: uuid.UUID, db: Session = Depends(get_db)) -> Response:
    repo = get_repo(db, repository_id)
    running = db.scalar(select(func.count()).select_from(Job).where(
        Job.repository_id == repo.id, Job.status == "running"))
    if running:
        raise ConflictError("Cannot delete a repository while a job is running")
    db.delete(repo)
    db.commit()
    gc_file_contents()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{repository_id}/index", status_code=status.HTTP_202_ACCEPTED, response_model=JobOut)
def start_index(repository_id: uuid.UUID, body: IndexRequest | None = None,
                db: Session = Depends(get_db)) -> JobOut:
    repo = get_repo(db, repository_id)
    body = body or IndexRequest()
    if body.branch:
        _check_ref(body.branch)
    job = enqueue(db, repo.id, "index", {"branch": body.branch, "full": body.full})
    return JobOut.model_validate(job)


@router.get("/{repository_id}/index-status", response_model=IndexStatusOut)
def index_status(repository_id: uuid.UUID, db: Session = Depends(get_db)) -> IndexStatusOut:
    repo = get_repo(db, repository_id)
    states = db.scalars(select(IndexState).where(IndexState.repository_id == repo.id)).all()
    return IndexStatusOut(
        repository_id=repo.id, snapshot_branch=repo.snapshot_branch,
        snapshot_commit_sha=repo.snapshot_commit_sha, last_indexed_at=repo.last_indexed_at,
        index_states=[{"branch": s.branch, "last_commit_sha": s.last_commit_sha, "updated_at": s.updated_at}
                      for s in states],
        jobs=[JobOut.model_validate(j) for j in latest_jobs(db, repo.id, limit=10)],
    )


@router.get("/{repository_id}/commits", response_model=list[CommitOut])
def list_commits(repository_id: uuid.UUID, path: str | None = Query(default=None, max_length=4096),
                 limit: int = Query(default=50, ge=1, le=500), offset: int = Query(default=0, ge=0),
                 db: Session = Depends(get_db)) -> list[CommitOut]:
    repo = get_repo(db, repository_id)
    if path:
        validate_repo_relative_path(path)
        rows = commits_for_paths(db, repo.id, path_history(db, repo.id, path), limit=limit + offset)
        return [CommitOut(**{k: r[k] for k in ("sha", "summary", "author_name", "committed_at", "is_merge",
                                                "parents", "change_type", "path")}) for r in rows[offset:]]
    commits = db.scalars(select(Commit).where(Commit.repository_id == repo.id)
                         .order_by(Commit.committed_at.desc(), Commit.id.desc()).limit(limit).offset(offset))
    return [CommitOut(sha=c.sha, parents=c.parents, is_merge=c.is_merge, author_name=c.author_name,
                      committed_at=c.committed_at, summary=c.summary, files_changed=c.files_changed)
            for c in commits]


@router.get("/{repository_id}/commits/{sha}", response_model=CommitOut)
def get_commit(repository_id: uuid.UUID, sha: str, db: Session = Depends(get_db)) -> CommitOut:
    repo = get_repo(db, repository_id)
    sha = sha.lower()
    if not (7 <= len(sha) <= 64) or any(ch not in "0123456789abcdef" for ch in sha):
        raise AppError("Commit SHA must be 7-64 hexadecimal characters", code="invalid_sha")
    c = db.scalar(select(Commit).where(Commit.repository_id == repo.id, Commit.sha.startswith(sha))
                  .order_by(Commit.id).limit(1))
    if c is None:
        raise NotFoundError("Commit not found")
    files = db.scalars(select(CommitFile).where(CommitFile.commit_id == c.id).order_by(CommitFile.path)).all()
    prs: list[dict] = []
    if _has_table(db, "pr_commits"):
        prs = [dict(r) for r in db.execute(text(
            "SELECT p.number, p.title, p.html_url, p.state, bool_or(pc.explicit) AS explicit, "
            "array_agg(DISTINCT pc.source) AS sources FROM pr_commits pc "
            "JOIN pull_requests p ON p.repository_id = pc.repository_id AND p.number = pc.pr_number "
            "WHERE pc.repository_id = :r AND pc.sha = :sha "
            "GROUP BY p.number, p.title, p.html_url, p.state ORDER BY p.number"),
            {"r": repo.id, "sha": c.sha}).mappings()]
        for pr in prs:
            pr["title"] = redact(pr["title"])
    issues: list[dict] = []
    if _has_table(db, "issue_links"):
        issues = [dict(r) for r in db.execute(text(
            "SELECT l.issue_number AS number, l.relation, l.explicit, i.title, i.state, i.html_url "
            "FROM issue_links l JOIN issues i ON i.repository_id = l.repository_id AND i.number = l.issue_number "
            "WHERE l.repository_id = :r AND l.source_type = 'commit' AND l.source_ref = :sha ORDER BY l.issue_number"),
            {"r": repo.id, "sha": c.sha}).mappings()]
        for issue in issues:
            issue["title"] = redact(issue["title"])
    return CommitOut(sha=c.sha, parents=c.parents, is_merge=c.is_merge, author_name=c.author_name,
                     authored_at=c.authored_at, committed_at=c.committed_at, summary=redact(c.summary),
                     message=redact(c.message), files_changed=c.files_changed,
                     files=[CommitFileOut(path=f.path, old_path=f.old_path, change_type=f.change_type,
                                          similarity=f.similarity, additions=f.additions, deletions=f.deletions)
                            for f in files], pull_requests=prs, issues=issues)


@router.get("/{repository_id}/files", response_model=list[FileOut])
def list_files(repository_id: uuid.UUID, include_deleted: bool = False,
               prefix: str | None = Query(default=None, max_length=4096),
               db: Session = Depends(get_db)) -> list[FileOut]:
    repo = get_repo(db, repository_id)
    q = select(File).where(File.repository_id == repo.id)
    if not include_deleted:
        q = q.where(File.is_deleted.is_(False))
    if prefix:
        validate_repo_relative_path(prefix.rstrip("/"))
        q = q.where(File.path.startswith(prefix))
    return [FileOut.model_validate(f) for f in db.scalars(q.order_by(File.path).limit(50_000))]


@router.get("/{repository_id}/file")
def get_file(repository_id: uuid.UUID, path: str = Query(max_length=4096),
             commit: str | None = Query(default=None, max_length=64),
             db: Session = Depends(get_db)) -> dict:
    repo = get_repo(db, repository_id)
    validate_repo_relative_path(path)
    history = path_history(db, repo.id, path)
    if commit:
        return _file_at_commit(repo, path, commit, history)
    f = db.scalar(select(File).where(File.repository_id == repo.id, File.path == path))
    if f is None:
        raise NotFoundError("File not found")
    content = None
    if f.content_hash:
        fc = db.get(FileContent, f.content_hash)
        content = redact(fc.content) if fc else None
    return {
        "file": FileOut.model_validate(f).model_dump(),
        "name": PurePosixPath(path).name,
        "content": content,
        "commit_sha": repo.snapshot_commit_sha,
        "path_history": history,
    }


def _file_at_commit(repo: Repository, path: str, commit: str, history: list[str]) -> dict:
    git = git_for(repo)
    try:
        sha = git.resolve_commit(commit)
    except GitError as exc:
        raise AppError(f"Commit not found: {commit}", code="unknown_commit") from exc
    content = git.read_text_file(sha, path, get_settings().max_file_bytes)
    if content is None:
        raise NotFoundError("File not found at that commit")
    language = detect_language(path)
    symbols = []
    if language in CODE_LANGUAGES:
        for index, symbol in enumerate(parse_source(language, content).symbols, start=1):
            symbols.append({
                "id": index, "path": path, "language": language, "name": symbol.name,
                "qualified_name": symbol.qualified_name, "kind": symbol.kind,
                "parent_qualified_name": symbol.parent, "start_line": symbol.start_line,
                "end_line": symbol.end_line, "signature": symbol.signature,
                "docstring": symbol.docstring, "stable_key": "",
            })
    return {
        "file": {
            "id": 0, "path": path, "language": language, "size": len(content.encode("utf-8")),
            "content_hash": None, "parse_status": "revision", "parse_error": None,
            "is_deleted": False, "lineage_key": path,
        },
        "name": PurePosixPath(path).name,
        "content": redact(content),
        "commit_sha": sha,
        "path_history": history,
        "symbols": symbols,
    }


jobs_router = APIRouter(prefix="/jobs", tags=["jobs"])


@jobs_router.get("", response_model=list[JobOut])
def list_jobs(status_filter: str | None = Query(default=None, alias="status",
                                                pattern="^(queued|running|succeeded|failed)$"),
              limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)) -> list[JobOut]:
    q = select(Job).order_by(Job.created_at.desc()).limit(limit)
    if status_filter:
        q = q.where(Job.status == status_filter)
    return [JobOut.model_validate(j) for j in db.scalars(q)]


@jobs_router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: uuid.UUID, db: Session = Depends(get_db)) -> JobOut:
    job = db.get(Job, job_id)
    if job is None:
        raise NotFoundError("Job not found")
    return JobOut.model_validate(job)
