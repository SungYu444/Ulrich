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

## Phase 4 — GitHub integration (read-only) — Verified (mocked tests + live sync)

- `app/github/client.py`: GET-only `httpx` client; `Link`-header pagination bounded by
  `GITHUB_MAX_PAGES`; primary rate limits (`x-ratelimit-remaining: 0` → wait until
  `x-ratelimit-reset` if ≤ `GITHUB_MAX_RATE_WAIT_SECONDS`, else `RateLimitError`), secondary rate
  limits (`Retry-After`, or 60 s), 5xx/transport retries with backoff; redirects not followed;
  pagination URLs outside the configured API origin are refused (token can't leak to other hosts);
  token never logged or included in errors. Optional: local-only use needs no token.
- `app/github/sync.py`: `github_sync` job (DB-backed queue). Incremental watermarks per stream
  (`pulls_synced_until` — pulls have no `since`, so sorted by `updated` desc with early stop;
  `issues`/`issue comments`/`review comments` use `since`, watermark advanced per batch so an
  interrupted sync resumes). Per-PR details (`/pulls/{n}/commits`, `/pulls/{n}/reviews`) only for
  PRs updated after their last detail sync, capped by `GITHUB_MAX_PR_DETAILS` (remainder deferred
  to the next sync). Errors and rate-limit state recorded in `github_sync_states`.
- `app/github/linking.py`: deterministic links, rebuilt after each sync and after indexing.
  `pr_commits.explicit` = GitHub-reported (`pr_commits_api`, `merge_commit`); inferred =
  `merge_message`, `commit_message_ref`. `issue_links`: closing keywords → `closes` (explicit);
  bare `#N` → `references` (inferred); cross-repo refs ignored; numbers that aren't known
  PRs/issues ignored. Not every commit gets a PR, not every PR an issue.
- Migration 0004 (`pull_requests`, `issues`, `gh_comments`, `pr_commits`, `issue_links`,
  `github_sync_states`).
- API: `POST /api/repositories/{id}/github/sync`, `GET .../github/status` (reports only whether a
  token is configured), `GET .../pulls`, `.../pulls/{n}`, `.../issues`, `.../issues/{n}`; commit
  detail now includes `pull_requests` (with `explicit`/`sources`) and `issues`.
- Tests: `tests/test_github.py` (16) — pagination, max pages, foreign-origin Link refusal, no
  redirects, primary/secondary rate limits, retries, token never in errors, watermark early stop,
  reference parsing; sync job against an in-process fake of the documented REST endpoints:
  explicit vs inferred PR links, closing links, PR-as-issue exclusion, comments/reviews, commit
  without PR, PR without issue, incremental sync (`since`, no redundant detail calls),
  rate-limit failure recorded, indexing after sync links new commits. Full suite **68 passed**;
  ruff clean.
- **Live verification** (real GitHub API, read-only, token from `gh auth token` via env var):
  `pallets/itsdangerous` first sync 155 s, 316 requests: 312 PRs, 127 issues, 496 issue comments,
  51 review comments, 452 PR↔commit links, 77 issue links, 162 PR details deferred (cap 150).
  Second (incremental) sync 135 s: 1 PR / 1 issue revisited, 150 deferred details processed.
  Commit `2f69e84` "support FIPS builds without SHA-1 (#378)" → PR #378 (`merge_commit`,
  explicit; `commit_message_ref`, inferred); PR #378 `closes` #375 (explicit). No token in any
  API output.
- Known limitations: closing references created via the GitHub UI (not in text) and timeline
  cross-references are not fetched (would need GraphQL/timeline API); first sync of very large
  repositories is bounded by `GITHUB_MAX_PAGES` for pulls (newest first); PR commit lists are
  capped at 250 by GitHub; GitHub Enterprise URLs are supported via `GITHUB_API_URL` but untested.

## Phase 5 — Document ingestion — Verified

- `app/documents/chunking.py`: deterministic structure-aware chunker for Markdown (ATX + setext,
  fence-aware, YAML front matter skipped), reStructuredText (over/underline levels), AsciiDoc, and
  plain text. One chunk per heading section with breadcrumb `heading_path`; sections larger than
  2400 chars split only on paragraph boundaries outside code fences. 1-based inclusive line ranges,
  sha256 content hash per chunk. Document `kind` (adr/readme/changelog/design/doc) and ADR `status`.
- `app/documents/processor.py` `DocumentProcessor` (registered in `get_processors`): runs for
  `DOC_LANGUAGES`, skips license/notice boilerplate, honours global + per-repo exclusion patterns
  (applied upstream by the indexer), sets `parse_status = chunked`; finalize re-syncs paths after renames.
- Table `doc_chunks` (migration 0005): repository, file, path, commit_sha (snapshot revision read),
  doc title/kind, heading, heading_path, level, ordinal, lines, content, content_hash, meta.
- API: `GET /api/repositories/{id}/documents?kind=`, `GET .../documents/chunks?path=`,
  `GET .../documents/chunks/{chunk_id}` (content passed through secret redaction).
- Tests: `tests/test_documents.py` (5 unit + 2 integration: fixture ADR provenance/line numbers,
  redaction, path traversal rejection, incremental update keeps unchanged docs' revision, exclusions).
  Full suite 75 passed before the front-matter fix; doc + symbol tests re-run after it (12 passed); ruff clean.
- Manual on itsdangerous (full re-index 985 ms): 15 documents (RST docs, CHANGES.rst, README),
  correct heading breadcrumbs and line ranges. Found and fixed a bug: empty front-matter `title: ''`
  swallowed the next line and front matter could be read as a setext heading (regression test added).
  Subsequent incremental run: `unchanged`.
- Known limitations: RST/AsciiDoc directives are kept as text (not interpreted); title for RST
  changelogs is the first section heading (e.g. "Version 2.3.0").

## Next steps

- Phase 6: evidence index + hybrid search (add evidence refresh in `indexer.py` after finalize and
  after GitHub sync); Phase 7: investigations; Phase 8: frontend.
- Note: port 8000 may be occupied on this host; manual runs used `--port 8011`.
