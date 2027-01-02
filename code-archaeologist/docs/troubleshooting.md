# Troubleshooting

Every API error has a `code`, a `message` and a `request_id`. Search the logs for that
`request_id`; logs are JSON, one line per event, with secrets redacted.

## Startup

| Symptom | Cause | Fix |
|---|---|---|
| `/ready` returns 503 and `database.connected: false` | PostgreSQL is not running, or `DATABASE_URL` is wrong. | Start the database. Without Docker, run `uv run python ../scripts/dev_db.py` from `backend/` and use the URL it prints. |
| `/ready` shows `pgvector: false` | The `vector` extension is missing. | Use the `pgvector/pgvector` image or install pgvector. The migrations run `CREATE EXTENSION IF NOT EXISTS vector`, which needs a sufficiently privileged user. |
| `/ready` shows an old `migration_revision` | Migrations have not been applied. | `uv run alembic upgrade head` (with the same `DATABASE_URL`). |
| `ValueError: DEPLOYMENT_MODE=shared requires API_KEY` | Shared mode without a key. | Set `API_KEY`, or use `DEPLOYMENT_MODE=local`. |
| uvicorn: "address already in use" / `[WinError 10048]` | Port 8000 is taken (common on Windows). | Use `--port 8011`, and set `VITE_BACKEND_URL=http://127.0.0.1:8011` for the frontend. |
| `python` is not found (Windows) | Python is managed by uv. | Run everything with `uv run …` from `backend/`. |
| `npm` is blocked by the execution policy (PowerShell) | `npm.ps1` is not allowed to run. | Use `npm.cmd` / `npx.cmd`, or adjust the execution policy for your user. |
| Frontend shows "Backend unreachable" | The Vite proxy points to the wrong port. | Set `VITE_BACKEND_URL` before `npm run dev`. |
| Compose frontend exits with `EACCES` on `vite.config.ts.timestamp-*.mjs` | The frontend image runs as `node`, and `/app` must be writable. | Rebuild with the current `frontend/Dockerfile`, which chowns `/app` to `node`. |
| Compose backend cannot reach host Ollama | Linux Engine needs `host.docker.internal`, and Ollama defaults to loopback only. | Keep Compose `extra_hosts: host.docker.internal:host-gateway`, and start Ollama with `OLLAMA_HOST=0.0.0.0:11434`. |

## Registering and indexing repositories

| Error code / symptom | Meaning | Fix |
|---|---|---|
| 403 `no_allowed_roots` | `ALLOWED_REPO_ROOTS` is empty, so registration is disabled by design. | Set it to the directory or directories containing your repositories, then restart. |
| 403 `path_not_allowed` | The path resolves outside every allowed root; symlinks are resolved first. | Register a path under an allowed root, or add the root. |
| 400 "must not be a symbolic link" / "not a Git repository" | Symlinked repository paths and non-repositories are rejected. | Register the real path of a directory with a `.git` folder. |
| 409 "already registered" | The same canonical path exists. | Use the existing repository, or delete it first. |
| 400 `unknown_branch` | The branch does not exist locally. | `git fetch` / `git branch` in the working copy; the indexer never fetches. |
| 400 `unknown_commit` / `invalid_sha` | The investigation `commit` is not a 7–64 character SHA, or Git cannot resolve it. | Use a commit that exists in the registered working copy. |
| 400 `commit_not_on_branch` | Both `commit` and `branch` were given, and the commit is not reachable from the branch tip. | Pass the commit alone, or a branch that contains it. |
| Job `failed` with "exceeding MAX_REPO_FILES" / "MAX_REPO_BYTES" | The whole snapshot (before exclusions) exceeds the limits. | Raise `MAX_REPO_FILES` / `MAX_REPO_BYTES` deliberately; exclusions do not reduce this count. |
| A file shows parse status `too_large` / `binary` / `skipped_symlink` / `skipped_submodule` / `excluded` | It was skipped on purpose. | Raise `MAX_FILE_BYTES` or adjust the exclusions, if appropriate. |
| A job stays `queued` | No worker is running. | Keep `RUN_WORKER_IN_PROCESS=true`, or run `uv run python -m app.worker`. |
| A job stays `running` after a crash | Its heartbeat stopped. | After `JOB_STALE_SECONDS` (default 900), it is re-queued, up to `JOB_MAX_ATTEMPTS` times. |
| 409 "Cannot delete a repository while a job is running" | Deletion is blocked during jobs. | Wait for the job to finish. |
| Git timeout in the job error | Very large history or slow disk. | Raise `GIT_TIMEOUT_SECONDS`; incremental runs after the first one are much faster. |

Git is always invoked with hooks, fsmonitor, external diff and textconv disabled, and with
`safe.directory` scoped to the registered path. The "dubious ownership" error should therefore
not occur. If it does, check that the registered path is the repository root.

## GitHub sync

| Error / symptom | Fix |
|---|---|
| 400 `github_not_configured` | Set `github_owner` and `github_repo` on the repository. |
| The sync job fails with a rate-limit message | Unauthenticated requests are limited by GitHub. Set `GITHUB_TOKEN` (read-only) or connect GitHub from Settings. The sync waits up to `GITHUB_MAX_RATE_WAIT_SECONDS` for a reset, then fails cleanly; the next incremental sync resumes from the stored watermarks. |
| Connect GitHub is disabled | Set both `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`, and register the OAuth App callback as `GITHUB_OAUTH_REDIRECT_URL`. |
| `pr_details_deferred > 0` in the sync stats | Per-sync detail calls are capped by `GITHUB_MAX_PR_DETAILS`. Run the sync again to continue. |
| PRs are missing commit links | PR commit lists are capped at 250 commits by GitHub's API. Links made only through GitHub's UI (not in text) are not captured. |
| Investigations say "GitHub is not configured" | This is expected for local-only use. The result lists it under *unknowns* rather than hiding it. |

## Investigations and search

| Symptom | Explanation |
|---|---|
| The classification is `unknown` although you know the reason | No retrieved source *states* the reason in words that address the question. Check the evidence list: if the reason exists only in a PR, sync GitHub; if it uses different words, rephrase the question with the source's terms. The system will not guess. |
| `weak_inference` | Reasons were found, but they are either not linked to this code or about another aspect of it. They are shown under *change rationale* or *possibly related* for you to judge. |
| A warning about "text addressed to an AI system" | The evidence contained a likely prompt injection. It was shown as data and excluded from rationale. |
| 400 `llm_not_configured` | You chose the `llm` narrator with `LLM_PROVIDER=none`. Use the deterministic narrator, or configure a provider. |
| Investigation returns deterministic narration with `fallback_reason` | The LLM reply was not JSON, timed out, or no claim passed citation checks. The deterministic answer is returned on purpose. See `docs/evaluation.md`. |
| 403 `remote_ai_not_allowed` | The LLM or Ollama URL is not local. Loopback and `host.docker.internal` are local. Sending repository text to any other host needs `ALLOW_CLOUD_LLM=true`, plus `allow_cloud_llm` on both the repository and the request. |
| 400 `embedding_unavailable` | `EMBEDDING_PROVIDER=fastembed` without the extra, or Ollama rejected the embed request. Run `uv sync --extra fastembed`, or set `EMBEDDING_MODEL` to an installed Ollama embedding model such as `all-minilm`. The default model id is for fastembed. |
| After changing `EMBEDDING_PROVIDER`, vector signals disappear | Rows are only compared with embeddings from the active model. Re-index (`{"full": true}`) to re-embed. |
| `VECTOR_SEARCH=hnsw` but search warns that the HNSW index is unavailable | The index is built after embeddings exist. Re-index, or leave `VECTOR_SEARCH=exact`. Search falls back to the exact scan. |
| `[REDACTED:…]` appears in code or messages | A secret pattern was detected and redacted on purpose. The original text stays in your repository. |

## Tests

| Symptom | Fix |
|---|---|
| The backend tests are slow on first run | `pgserver` initialises a throw-away cluster; the full suite takes about 5 minutes. Set `TEST_DATABASE_URL` to reuse an existing server (it must allow `CREATE EXTENSION vector`). |
| Playwright cannot find the fixture | Build it: `uv run python ../scripts/make_fixture_repo.py ../.data/fixture --force`. Make sure the backend's `ALLOWED_REPO_ROOTS` covers it, or set `E2E_FIXTURE_REPO`. |
| Playwright cannot find the browser | `npx playwright install chromium`. |
