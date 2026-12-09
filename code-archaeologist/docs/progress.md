# Progress

Status legend: **Verified** = implemented, run, and tested on the development host.
**Unverified** = implemented but not executed in this environment. **Not started**.

## Environment notes

- Dev host: Windows 11, no Docker, no system PostgreSQL. Python 3.12 via `uv`; PostgreSQL 16.2 +
  pgvector 0.6.2 via `pgserver` (embedded, ADR 0007).
- `.env.example` could not be created: the path is blocked by an organization content-exclusion
  policy in this environment. All variables are documented in `docs/setup.md` instead.

## Phase 0 — Inspection and planning — Verified

- Repository contained only `README.md`; project created under `code-archaeologist/`.
- Created `docs/architecture.md`, `docs/implementation-plan.md`, `docs/security-model.md`,
  `docs/decisions/0001…0007`.

## Phase 1 — Foundation — Verified (except Docker Compose: Unverified)

- FastAPI app factory, pydantic-settings config, structlog JSON logging with redaction,
  centralized error envelope, request-ID + security headers, body-size limit, API-key mode.
- SQLAlchemy 2 + Alembic (`0001`: pgvector extension, `repositories`, `jobs`).
- DB-backed job queue (`SKIP LOCKED` claim, heartbeat, stale recovery) and worker
  (in-process thread or `python -m app.worker`).
- `/health` (process only) and `/ready` (DB connectivity, pgvector, migration revision).
- React 19 + Vite 8 + Tailwind 4 + TanStack Query shell with live backend status.
- Tests: `uv run pytest` → 8 passed; `npm test` → 3 passed; `npm run build` succeeded.
- Manual run: backend on :8000 and Vite on :5173; `/health` 200, `/ready` 200 with revision 0001,
  `/ready` through the Vite proxy 200.
- Docker Compose + Dockerfiles written; **not executed** (Docker unavailable on the dev host).

## Phase 2 — Local repository ingestion — Verified

- Hardened Git access (`app/gitops`): argument arrays only, minimal env, no system/global config,
  hooks/fsmonitor/external diff/textconv disabled, `protocol.allow=never`, timeouts, output caps,
  `--end-of-options`, ref/SHA validation. Content read via `ls-tree` + `cat-file --batch` only
  (no checkout, so no smudge filters or hooks).
- History: all reachable commits (not just first-parent), parents, merge flag, author/committer,
  timestamps, message, per-file changes (A/M/D/R/C/T with rename similarity, numstat). Merge
  commits are diffed against their first parent.
- Inventory: path, language, blob SHA, SHA-256 content hash (deduplicated `file_contents`),
  parse status (`stored`, `excluded`, `too_large`, `binary`, `skipped_symlink`,
  `skipped_submodule`, `missing`, `failed`), rename lineage (`lineage_key` = earliest path).
- Incremental indexing: `git log head ^known_heads` for commits and `diff-tree prev head` for the
  snapshot; only added/modified/renamed-with-edits files are re-read. Branch switching works.
- Limits: `MAX_REPO_FILES`, `MAX_REPO_BYTES`, `MAX_FILE_BYTES`, `MAX_COMMITS_PER_RUN`.
- APIs: `POST/GET /api/repositories`, `GET/PATCH/DELETE /api/repositories/{id}`,
  `POST /{id}/index` (202 + queued job), `GET /{id}/index-status`, `GET /{id}/commits[?path=]`
  (follows renames), `GET /{id}/commits/{sha}`, `GET /{id}/files`, `GET /{id}/file?path=`
  (redacted content + path history), `GET /api/jobs[?status=failed]`, `GET /api/jobs/{id}`.
- Deterministic fixture repository: `scripts/make_fixture_repo.py` (reproducible SHAs verified by
  building twice): merge commit, rename, deletion, documented security change + ADR,
  undocumented TTL change, prompt-injection commit message, fake token for redaction tests.
- Tests: `uv run pytest` → **39 passed** (git parsing, merges, renames, deletions, blame/`log -L`,
  hooks not executed, unsafe refs, full + incremental indexing, branch switching, exclusions,
  size limits, committed symlinks, binaries, repo limits failing the job, single active job,
  content dedup, repository deletion + content GC, unsafe file paths, secret redaction).
  `uv run ruff check app tests ../scripts` clean.
- Manual verification (uvicorn + in-process worker + pgserver): indexed the fixture (10 commits,
  13 files, 290 ms), the Ulrich repo, and a real clone of `pallets/itsdangerous`
  (677 commits, 50 files, 1029 ms full; re-index reported `unchanged` in 215 ms). Path history
  for `src/itsdangerous/signer.py` returned the expected commits.

## Next steps

- Phase 3: Tree-sitter symbol extraction (`app/parsing`), migration 0003 (`symbols`,
  `file_imports`), re-enable processors in `app/ingestion/processors.get_processors`, update
  `symbols.path` on rename in `indexer._rename`, symbol APIs.
