# Progress

Status legend: **Verified** = implemented, run, and tested on the development host.
**Unverified** = implemented but not executed in this environment. **Not started**.

## Environment notes

- Dev host: Windows 11, no Docker, no system PostgreSQL. Python 3.12 via `uv`; PostgreSQL 16.2 +
  pgvector 0.6.2 via `pgserver` (embedded, ADR 0007).
- `.env.example` could not be created: the path is blocked by an organization content-exclusion
  policy in this environment. All variables are documented in `docs/setup.md` instead.

## Phase 0 â€” Inspection and planning â€” Verified

- Repository contained only `README.md`; project created under `code-archaeologist/`.
- Created `docs/architecture.md`, `docs/implementation-plan.md`, `docs/security-model.md`,
  `docs/decisions/0001â€¦0007`.

## Phase 1 â€” Foundation â€” Verified (except Docker Compose: Unverified)

- FastAPI app factory, pydantic-settings config, structlog JSON logging with redaction,
  centralized error envelope, request-ID + security headers, body-size limit, API-key mode.
- SQLAlchemy 2 + Alembic (`0001`: pgvector extension, `repositories`, `jobs`).
- DB-backed job queue (`SKIP LOCKED` claim, heartbeat, stale recovery) and worker
  (in-process thread or `python -m app.worker`).
- `/health` (process only) and `/ready` (DB connectivity, pgvector, migration revision).
- React 19 + Vite 8 + Tailwind 4 + TanStack Query shell with live backend status.
- Tests: `uv run pytest` â†’ 8 passed; `npm test` â†’ 3 passed; `npm run build` succeeded.
- Manual run: backend on :8000 and Vite on :5173; `/health` 200, `/ready` 200 with revision 0001,
  `/ready` through the Vite proxy 200.
- Docker Compose + Dockerfiles written; **not executed** (Docker unavailable on the dev host).

## Phase 2 â€” Local repository ingestion â€” Verified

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
- Tests: `uv run pytest` â†’ **39 passed** (git parsing, merges, renames, deletions, blame/`log -L`,
  hooks not executed, unsafe refs, full + incremental indexing, branch switching, exclusions,
  size limits, committed symlinks, binaries, repo limits failing the job, single active job,
  content dedup, repository deletion + content GC, unsafe file paths, secret redaction).
  `uv run ruff check app tests ../scripts` clean.
- Manual verification (uvicorn + in-process worker + pgserver): indexed the fixture (10 commits,
  13 files, 290 ms), the Ulrich repo, and a real clone of `pallets/itsdangerous`
  (677 commits, 50 files, 1029 ms full; re-index reported `unchanged` in 215 ms). Path history
  for `src/itsdangerous/signer.py` returned the expected commits.

## Phase 3 — Source code intelligence — Verified

- `app/parsing/extract.py`: Tree-sitter (py-tree-sitter 0.27, grammar wheels) extractors for
  Python, JavaScript, TypeScript, TSX, Go: functions, classes, methods, interfaces, types, enums,
  structs, module-level variables, imports/re-exports/`require`, signatures, doc comments,
  line ranges, whitespace-insensitive body hash. Syntax errors are tolerated (`parsed_with_errors`).
- Stable identity: `stable_key = sha256(files.lineage_key, kind, qualified_name)[:40]`;
  `lineage_key` is the earliest path of the file's rename chain, so keys survive renames and edits.
  Duplicate definitions get `#n` suffixes.
- `app/parsing/processor.py`: `CodeProcessor` (per-file replace of symbols/imports; removal for
  deleted, excluded, binary, too-large files; reprocess when a rename changes language) and
  `finalize()` (sync `symbols.path` after renames, re-resolve all imports). `ImportResolver`:
  Python relative/absolute incl. `src/`/`lib/` layouts, JS/TS relative with extension/index
  candidates (`.js`→`.ts`), Go via `go.mod` module prefix (resolved to a directory).
- `app/analysis/relationships.py`: `symbols_at_line` (innermost first), `find_symbols`,
  `range_history` (reasons `modified_lines` from `git log -L`, `last_touched_lines` from blame,
  `modified_file` from rename-following file history; `introduced_by`; warnings when Git is
  unavailable), `related_files` (imports, imported_by, co-changed files).
- APIs (`app/api/symbols.py`): `GET /api/repositories/{id}/symbols?path=&q=&kind=&line=`,
  `/symbols/{symbol_id}` (redacted source + children), `/symbols/{symbol_id}/history`,
  `/history?path=&start_line=&end_line=`, `/related-files?path=`.
- Migration 0003 (`symbols`, `file_imports`).
- Tests: `tests/test_parsing.py` (8 unit) + `tests/test_symbols.py` (5 integration: all languages,
  stable key across `permissions.py`→`authz.py` rename incl. incremental and full re-index,
  symbol history finds the security commit with `modified_lines` and blames `CACHE_TTL_SECONDS`
  on the undocumented commit, related files, incremental reparse, exclusion removes symbols).
  Full suite **52 passed**; ruff clean.
- Manual verification on `pallets/itsdangerous`: full re-index 817 ms, 171 symbols, 120 imports;
  `Signer.get_signature` history marks `69a3bca` ("improve typing") as `modified_lines` +
  blame; `timed.py` related files resolve `.encoding`, `.exc`, `.signer`, and test imports of
  `itsdangerous.timed` through the `src/` layout.
- Known limitations: `imported_by` lists one row per import statement (not deduplicated);
  dynamic imports and path aliases (tsconfig `paths`) are not resolved; symbol history relies on
  the snapshot line range (`git log -L`), so heavily moved code may fall back to file-level history.

## Next steps

- Phase 4: read-only GitHub client (`app/github/`), tables `pull_requests`, `issues`,
  `gh_comments`, `pr_commits` (explicit vs inferred source), `pr_issue_links`,
  `github_sync_states`; `github_sync` job handler; pagination/rate-limit tests with respx.
- Phase 5: docs chunking processor; Phase 6: evidence index + hybrid search (re-add evidence
  refresh in `indexer.py` after finalize); Phase 7: investigations; Phase 8: frontend.
- Note: port 8000 may be occupied on this host; manual runs used `--port 8011`.
