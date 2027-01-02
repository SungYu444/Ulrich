# API reference

The base URL is `http://127.0.0.1:8000` by default. The live OpenAPI schema is at `/openapi.json`
and interactive docs at `/docs`. All bodies are JSON.

## Conventions

- **Auth:** in `DEPLOYMENT_MODE=local` there is none. In `shared` mode every `/api/*` request
  needs `Authorization: Bearer <API_KEY>`; `/health`, `/ready`, and `GET /api/github/oauth/callback` stay open.
  The callback is protected by a one-time `state` value created by the authenticated start request.
- **Errors** use one envelope:
  `{"error": {"code": "...", "message": "...", "request_id": "...", "details": [...]}}`.
  - Validation errors return 422 with `code: "validation_error"`, and `details` lists the fields.
  - Bodies larger than `MAX_REQUEST_BYTES` return 413 `payload_too_large`.
- **Redaction:** every response string passes secret redaction, so tokens and keys appear as
  `[REDACTED:<type>]` (see `security-model.md`).
- **Request IDs:** every response carries an `X-Request-ID` header, which also appears in the logs.
- **Asynchronous work:** indexing and GitHub sync return `202 Accepted` with a job
  (`status: queued`). Poll `index-status` or `/api/jobs/{id}`.

## Health

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Process liveness. Always `{"status":"ok"}` if the process serves requests. |
| GET | `/ready` | Dependency readiness: DB connection, pgvector and migration revision. Returns 200 `ready` or 503 `unavailable`. |
| GET | `/api/system` | Effective non-secret configuration: providers, limits, deployment mode and `embeddings.vector_search` (`exact` or `hnsw`). |

## Repositories and indexing

| Method | Path | Description |
|---|---|---|
| POST | `/api/repositories` | Register a local repository. Body: `path` (required, absolute, inside `ALLOWED_REPO_ROOTS`), `name`, `default_branch`, `github_owner`, `github_repo`, `allow_cloud_llm` (default false) and `exclude_patterns` (globs). Returns 201. Errors: 403 `no_allowed_roots` or `path_not_allowed`; 400 for invalid paths or symlinks; 409 if already registered. |
| GET | `/api/repositories` | List repositories with their latest job. |
| GET | `/api/repositories/{id}` | Repository detail. |
| PATCH | `/api/repositories/{id}` | Update `name`, `default_branch`, `github_owner`, `github_repo`, `allow_cloud_llm` or `exclude_patterns`. |
| DELETE | `/api/repositories/{id}` | Delete the repository and **all** indexed data: commits, files, symbols, docs, evidence, GitHub data and investigations. Unreferenced content is garbage-collected. Returns 204; 409 while a job is running. The working copy is never touched. |
| POST | `/api/repositories/{id}/index` | Queue indexing. Body: `{"branch": null, "full": false}`. It is incremental by default: `git log <head> ^<previously indexed heads>` collects new commits, and `git diff-tree -M <previous snapshot> <head>` limits re-processing to changed, renamed or deleted files. It falls back to a full run when the previously indexed commit no longer exists. |
| GET | `/api/repositories/{id}/index-status` | Snapshot branch and commit, `last_indexed_at`, per-branch `index_states`, and recent `jobs`, each with `status`, `progress`, `stats` and `error`. |
| GET | `/api/jobs?status=&limit=` | Jobs across repositories. The dashboard uses it to show failed jobs. |
| GET | `/api/jobs/{job_id}` | One job. |

## Git history and files

| Method | Path | Query | Description |
|---|---|---|---|
| GET | `/api/repositories/{id}/commits` | `path`, `limit`, `offset` | Commits, newest first. With `path`, only commits that touched it, following renames through file lineage. |
| GET | `/api/repositories/{id}/commits/{sha}` | — | Commit detail: parents, `is_merge`, changed files (change type, old path, additions and deletions), linked PRs and issues (`null` when GitHub is not synced). |
| GET | `/api/repositories/{id}/files` | `prefix`, `include_deleted` | File inventory: language, content hash, parse status, lineage. |
| GET | `/api/repositories/{id}/file` | `path` (required), `commit` | Redacted content plus metadata. With `commit`, reads that revision and returns symbols parsed from it. Rejects `..`, absolute paths and NUL. |
| GET | `/api/repositories/{id}/history` | `path`, `start_line`, `end_line` (all required), `max_commits` | Line-range history via `git log -L` and blame. |
| GET | `/api/repositories/{id}/related-files` | `path` (required) | `imports`, `imported_by`, and `co_changed` (files changed in the same commits, with `shared_commits`). |

## Symbols

| Method | Path | Query | Description |
|---|---|---|---|
| GET | `/api/repositories/{id}/symbols` | `path`, `q`, `kind`, `line`, `limit` | Symbols in a file, a name search, or the innermost symbol at a line. |
| GET | `/api/repositories/{id}/symbols/{symbol_id}` | — | Symbol with its line range, signature, docstring, `stable_key` and children. |
| GET | `/api/repositories/{id}/symbols/{symbol_id}/history` | `max_commits` | Symbol history candidates from line history of its current range, plus file-lineage commits. |

## Documents

| Method | Path | Query | Description |
|---|---|---|---|
| GET | `/api/repositories/{id}/documents` | `kind` | Indexed documents (`readme`, `adr`, `doc`, …) with titles. |
| GET | `/api/repositories/{id}/documents/chunks` | `path` (required) | Structure-aware chunks of one document, each with its heading path, line range, commit and content hash. |
| GET | `/api/repositories/{id}/documents/chunks/{chunk_id}` | — | One chunk. |

## GitHub (optional, read-only)

| Method | Path | Description |
|---|---|---|
| GET | `/api/github/oauth/status` | Whether OAuth is configured, and the connected login. Never returns the token. |
| POST | `/api/github/oauth/start` | Returns a GitHub authorize URL. Requires `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`. |
| GET | `/api/github/oauth/callback` | GitHub redirects here. Exchanges the code, stores the token encrypted, and redirects to the frontend settings page. |
| POST | `/api/github/oauth/disconnect` | Deletes the stored OAuth connection. |
| POST | `/api/repositories/{id}/github/sync` | Queue a sync. Body: `{"full": false}`. Returns 400 `github_not_configured` if the owner or repository is not set. |
| GET | `/api/repositories/{id}/github/status` | `configured`, `token_configured`, and sync state: per-resource watermarks, last start, success and error, and rate-limit remaining and reset. |
| GET | `/api/repositories/{id}/pulls` | `q`, `state`, `limit`, `offset`. |
| GET | `/api/repositories/{id}/pulls/{number}` | PR detail with commits, comments and reviews, and linked issues. Each link has `relation` (for example `closes`), `origin` (for example `pr_body`) and `explicit: true/false`. |
| GET | `/api/repositories/{id}/issues` | `q`, `state`, `limit`, `offset`. |
| GET | `/api/repositories/{id}/issues/{number}` | Issue detail with comments and linked PRs. |

## Search

`POST /api/search` works without an LLM.

| Field | Type | Notes |
|---|---|---|
| `repository_id` | uuid | required |
| `query` | string | required, maximum 2000 characters |
| `file_path`, `symbol` | string | optional target; activates the `target`, `history` and `links` generators |
| `start_line`, `end_line` | int | optional; requires `file_path` or `symbol` |
| `source_types` | list | any of `commit`, `pull_request`, `issue`, `comment`, `doc_chunk`, `symbol` |
| `limit` | int | 1–50, default 20 |

Each result has the following fields:
- `rank`, `evidence_id`, `source_type` and `source_key` (the SHA, `#number`, or `doc_id:chunk_index`);
- `title`, `snippet` and `url` (GitHub URLs for PRs and issues);
- `path`, `start_line`, `end_line` and `occurred_at`;
- `fused_score` and `score` (after rerank);
- `signals` (the rank in each generator), `boosts` and `relations` (how the item links to the
  target).

This is a real example from the fixture repository:

```http
POST /api/search
{"repository_id": "…", "query": "manual permission check streaming export", "limit": 5}
```

```text
1 doc_chunk 3:2   ADR 0002: Manual permission check for streaming export > Decision       signals {"fulltext":1,"vector":2}
2 doc_chunk 3:3   ADR 0002: … > Consequences                                              signals {"fulltext":3,"vector":3}
3 doc_chunk 3:1   ADR 0002: … > Context                                                   signals {"fulltext":2,"vector":5}
4 doc_chunk 3:0   ADR 0002: … > Status                                                    signals {"fulltext":5,"vector":1}
5 commit e8148b5… Fix authorization bypass in streaming export (#12)                      signals {"fulltext":4,"vector":4}
```

## Investigations

`POST /api/investigations` returns 201.

| Field | Type | Notes |
|---|---|---|
| `repository_id` | uuid | required |
| `question` | string | required, maximum 2000 characters |
| `file_path`, `symbol`, `start_line`, `end_line` | | optional target. If omitted, a target is inferred from identifiers in the question when possible. |
| `commit` | string | optional 7–64 character SHA. Scopes code and history to that revision. With no file or symbol, the commit itself is the investigation subject. |
| `branch` | string | optional local branch. Uses the branch tip unless `commit` is also given; then the commit must be reachable from that tip. |
| `narrator` | `deterministic` \| `llm` | default `deterministic` |
| `allow_cloud_llm` | bool | per-request consent; also requires `ALLOW_CLOUD_LLM` and the repository flag |
| `save` | bool | default true (subject to retention) |

The response contains:

- `question`, `target` (the resolved file, symbol, line range, and optional commit or branch),
  `revision` (the commit the investigation ran against) and `current_implementation`.
- `historical_changes`: commits, newest first, with linked PRs and issues.
- `documented_rationale[]`: quotes with their source, evidence ID and `basis`.
- `change_rationale[]` and `possibly_related_rationale[]`: shown, never promoted.
- `evidence[]`, with IDs `E1…En`. Each entry has `source_type`, `source_key`, `title`, `excerpt`,
  `url`, `path`, `start_line` and `end_line`, `occurred_at`, `link_class`, `search_rank`,
  `relations` and `flags`. `flags` marks suspected prompt injection; flagged items are never used
  as rationale.
  - `link_class` is one of `current_code`, `target_history`, `target_symbol`, `explicit_link`,
    `inferred_link`, `documentation_mentions_target` or `search_match`.
- `explanation[]`: claims of kind `fact`, `inference`, `documented_rationale` or `unknown`. Each
  carries `citations` that have been validated against `evidence`.
- `confidence`: `{classification, reason}`. `classification` is one of `explicitly_documented`,
  `strongly_supported_inference`, `weak_inference` or `unknown`. No numeric scores are given.
- `unknowns[]`: what could not be established, including "GitHub not configured".
- `related_sources`, `github`, `narrator`, `warnings` and `timings_ms`.
- When `narrator=llm` succeeds, `llm_explanation[]` holds the accepted model claims. Each claim
  cites evidence IDs. If narration fails or no claim survives validation, `narrator.kind` is
  `deterministic` and `narrator.fallback_reason` is set. The deterministic `explanation` is always
  present.

`GET /api/investigations?repository_id=&limit=`, `GET /api/investigations/{id}` and
`DELETE /api/investigations/{id}` list, read and delete saved investigations.

Real example (fixture; deterministic narrator):

```http
POST /api/investigations
{"repository_id": "…", "file_path": "src/export.py", "symbol": "export_notes",
 "question": "Why does export_notes perform a manual permission check instead of using the middleware?"}
```

```text
confidence: explicitly_documented — A source tied to this code's history states a reason that addresses the question.
[fact] The current implementation of `export_notes` (function) is in `src/export.py` lines 6–15. [E1]
[fact] It was introduced by commit 880ba83 ("Add streaming notes export endpoint (#7)", 2024-01-08). [E7]
[fact] Commit e8148b5 ("Fix authorization bypass in streaming export (#12)", 2024-01-15) changed it. [E2]
[documented_rationale] The commit message (…) states: "The require_auth middleware does not run for streaming
  responses, so export_notes performs a manual check_permission call before streaming to prevent unauthorized
  bulk export." [E2]
[documented_rationale] Documentation (ADR 0002 … > Decision) states: "`export_notes` performs an explicit
  `check_permission(request.user, "notes:export")` call before creating the stream, instead of relying on the
  middleware." [E5]
unknowns: GitHub is not configured for this repository; pull requests, issues and reviews were not searched.
```

The same engine on an undocumented change (`src/cache.py`, "Why was the cache TTL changed?") returns
`unknown`, lists the two commits as facts, and states: *"The reason for this implementation is not
documented in the retrieved evidence; no explanation is offered beyond the facts above."*
