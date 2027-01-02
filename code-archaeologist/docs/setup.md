# Setup

There are two ways to run the application:

- **A. Native development.** This works without Docker and is the verified path. The commands
  below were run on Windows 11 with PowerShell. The same steps work on macOS and Linux with
  `export` instead of `$env:`.
- **B. Docker Compose.** Brings up `db`, `backend` and `frontend`. Indexing through the `/repos`
  mount and a live Ollama call from the backend container were verified on a Docker host; see
  `docs/progress.md`.

## Prerequisites

| Tool | Version used | Notes |
|---|---|---|
| Git | 2.56 | Must be on `PATH`. Repositories are read through the Git CLI. |
| Python | 3.12+ | Managed by `uv`. |
| [uv](https://docs.astral.sh/uv/) | 0.13 | Python package and venv manager. |
| Node.js | 26 (22 LTS or newer should work) | For the frontend. |
| PostgreSQL 16 with pgvector | — | Optional for development: `scripts/dev_db.py` starts an embedded one (ADR 0007). |

## A. Native development

All commands below are run from the repository root, `code-archaeologist/`.

### 1. Backend dependencies and database

```powershell
cd backend
uv sync                                   # creates backend/.venv with dev tools
# Start a persistent local PostgreSQL + pgvector (data in .data/pg) and capture its URL:
$env:DATABASE_URL = (uv run python ../scripts/dev_db.py | Select-Object -Last 1)
uv run alembic upgrade head               # apply migrations
```

To use your own PostgreSQL server instead, set `DATABASE_URL` to a value such as
`postgresql+psycopg://user:pass@localhost:5432/archaeologist`. The database user must be allowed
to run `CREATE EXTENSION vector`, or the extension must already exist.

Stop the embedded server with `uv run python ../scripts/dev_db.py --stop`.

### 2. Run the API (worker included)

```powershell
# Directories under which repositories may be registered (comma-separated). Required.
$env:ALLOWED_REPO_ROOTS = "C:\Users\me\src"
uv run uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

- `GET http://127.0.0.1:8000/health` returns `{"status": "ok"}` whenever the process is up.
- `GET http://127.0.0.1:8000/ready` returns 200 only when the database is reachable, pgvector is
  installed and migrations are at head. Otherwise it returns 503.

The indexing worker runs in-process by default (`RUN_WORKER_IN_PROCESS=true`). To run it as a
separate process, set that variable to `false` for the API and start
`uv run python -m app.worker`.

### 3. Run the frontend

```powershell
cd frontend
npm install
npm run dev            # http://127.0.0.1:5173; proxies /api, /health and /ready to VITE_BACKEND_URL
```

If the API is not on `http://127.0.0.1:8000`, set `$env:VITE_BACKEND_URL` first, for example to
`http://127.0.0.1:8011`.

### 4. Reproduce the demo

```powershell
cd backend
uv run python ../scripts/make_fixture_repo.py ../.data/fixture --force
```

The fixture is a deterministic Git repository: fixed authors and timestamps give reproducible
SHAs. It contains a renamed file, a deleted file, a merge commit, a documented security decision,
an undocumented decision, a prompt-injection commit message and a fake token. The full list is in
the script's docstring.

`ALLOWED_REPO_ROOTS` must include the fixture directory (or a parent of it). Then:

1. Open http://127.0.0.1:5173. On the dashboard, enter the absolute path of `.data/fixture` under
   **Register a local repository** and click **Register and index**.
2. Open the repository, select `src` → `export.py` in the file tree, and click `export_notes` under
   **Symbols in file**. Ask *"Why does this endpoint perform a manual permission check instead of
   using the normal middleware?"* and click **Investigate**. The result should be **Explicitly
   documented**, with citations to the commit and ADR 0002; clicking a citation opens the source.
3. Open `src/cache.py`, select line 5, and ask *"Why is CACHE_TTL_SECONDS set to 37 seconds?"* The
   result should be **Unknown**: the history is listed, and no reason is invented.

The Playwright suite (`frontend/e2e/investigation.spec.ts`) automates exactly these steps. The same
steps work against the API; see `docs/api.md`.

### 5. Optional integrations

| Feature | Configuration |
|---|---|
| GitHub PRs, issues and reviews | Set `github_owner` and `github_repo` on the repository (on registration, in Repository settings, or via `PATCH`). Then click **Sync (incremental)** in Repository settings. For a higher rate limit, either set `GITHUB_TOKEN` to a fine-grained, read-only token, or create a GitHub OAuth App and set `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`, then use **Connect GitHub** on the Settings page. A connected OAuth account takes precedence over `GITHUB_TOKEN`. Commit history still comes from the local Git checkout. Without a token, public repositories are limited to GitHub's unauthenticated rate limit. |
| Local semantic embeddings | `uv sync --extra fastembed`, then `EMBEDDING_PROVIDER=fastembed`. Model weights are downloaded once from Hugging Face. Hash remains the default. |
| Ollama narration or embeddings | `LLM_PROVIDER=ollama`, `LLM_MODEL=llama3.1` and `OLLAMA_BASE_URL=http://localhost:11434`; for embeddings, `EMBEDDING_PROVIDER=ollama` and `EMBEDDING_MODEL` set to an installed Ollama embedding model such as `all-minilm`. The default `EMBEDDING_MODEL` is a fastembed Hugging Face id and Ollama rejects it. |
| OpenAI-compatible LLM | `LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL`. Cloud use additionally requires `ALLOW_CLOUD_LLM=true`, plus `allow_cloud_llm` on both the repository and the request. |

LLM narration is optional, and the deterministic narrator is the default. Embedding providers and
LLM narration were compared on the fixture (`docs/evaluation.md`). Hash embeddings and the
deterministic narrator remain the defaults.

## B. Docker Compose

Verified on Linux with Docker Engine 29 and Compose v2 (`docs/progress.md`). From this
directory, optionally copy the template and edit it if you need to override a default:

```bash
cp .env.example .env
docker compose up --build
```

`.env` is gitignored. `.env.example` is the committed template and is safe to copy as-is:
secrets are left unset, and `OLLAMA_BASE_URL` is left unset so Compose keeps
`http://host.docker.internal:11434`. You can skip the copy; Compose then uses the defaults in
`docker-compose.yml`. Set `REPOS_DIR` in `.env` to the host directory of repositories to index.
The default mount is `./tests/fixtures`, read-only at `/repos`.

This starts `db` (`pgvector/pgvector:pg16`), `backend` (which runs `alembic upgrade head` and then
uvicorn on port 8000) and `frontend` (Vite on port 5173). All ports bind to `127.0.0.1`.
Repositories are mounted read-only at `/repos`, and `ALLOWED_REPO_ROOTS=/repos`, so register paths
such as `/repos/myproject`. Generate the demo fixture into the default mount with
`python scripts/make_fixture_repo.py tests/fixtures/generated/fixture --force`, then register
`/repos/generated/fixture`.

Ollama stays on the host. Compose sets `OLLAMA_BASE_URL=http://host.docker.internal:11434` and
maps that hostname to the host gateway. Start Ollama so it accepts connections from Docker, for
example `OLLAMA_HOST=0.0.0.0:11434`. The backend treats `host.docker.internal` as a local
endpoint.

## Environment variables

Every setting comes from `backend/app/config.py`. The same names, with safe defaults, are in
`.env.example`. Native commands run from `backend/`, so pydantic-settings reads `backend/.env`
(copy the template there, or export the variables). Compose reads `.env` in this directory for
`${VAR}` substitution and passes that file to the backend container. Compose replaces
`DATABASE_URL`, `ALLOWED_REPO_ROOTS` and `CORS_ORIGINS` for the backend service, and uses
`http://host.docker.internal:11434` for `OLLAMA_BASE_URL` when that variable is unset.

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | `development`, `test` or `production`. |
| `DEPLOYMENT_MODE` | `local` | `shared` requires `API_KEY` and enforces `Authorization: Bearer <key>` on `/api/*`. |
| `API_KEY` | unset | Bearer key for shared mode. |
| `LOG_LEVEL` / `LOG_JSON` | `INFO` / `true` | Structured logs; secrets are redacted. |
| `DATABASE_URL` | `postgresql+psycopg://archaeologist:archaeologist@localhost:5432/archaeologist` | SQLAlchemy URL. |
| `DB_POOL_SIZE` | `5` | Connection pool size. |
| `ALLOWED_REPO_ROOTS` | empty, so registration is disabled | Comma-separated directories under which repositories may be registered. |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Allowed browser origins. |
| `MAX_REQUEST_BYTES` | `1000000` | Request body limit; larger requests get 413. |
| `MAX_FILE_BYTES` | `1000000` | Larger files are inventoried but not stored or parsed. |
| `MAX_REPO_FILES` / `MAX_REPO_BYTES` | `50000` / `1000000000` | Per-repository limits. |
| `MAX_COMMITS_PER_RUN` | `50000` | Commit cap per indexing run. |
| `GIT_TIMEOUT_SECONDS` / `GIT_MAX_OUTPUT_BYTES` | `300` / `536870912` | Limits on Git subprocesses. |
| `EXCLUDE_PATTERNS` | vendored, built and lock files | Comma-separated globs; can be overridden per repository. |
| `RUN_WORKER_IN_PROCESS` | `true` | Run the job worker as a thread in the API process. |
| `WORKER_POLL_SECONDS` / `JOB_STALE_SECONDS` / `JOB_MAX_ATTEMPTS` | `1.0` / `900` / `3` | Job queue tuning. |
| `EMBEDDING_PROVIDER` | `hash` | `hash` (offline, lexical), `fastembed`, `ollama` or `none`. |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | Model for fastembed (Hugging Face id) or Ollama (Ollama model name, for example `all-minilm`). |
| `VECTOR_SEARCH` | `exact` | `exact` keeps the sequential cosine scan. `hnsw` uses the optional HNSW index and falls back to exact search if the index is missing. |
| `HNSW_M` / `HNSW_EF_CONSTRUCTION` / `HNSW_EF_SEARCH` | `16` / `64` / `100` | HNSW build and query parameters. `HNSW_EF_SEARCH` must be at least 50. |
| `LLM_PROVIDER` | `none` | `none`, `ollama` or `openai_compatible`. |
| `LLM_MODEL` / `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_TIMEOUT_SECONDS` / `LLM_MAX_TOKENS` | `llama3.1` / unset / unset / `120` / `1024` | LLM narrator settings. `LLM_MAX_TOKENS` caps generation so a model that does not stop cannot fill the context window. |
| `ALLOW_CLOUD_LLM` | `false` | Global gate before any repository text may leave the host. |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Compose defaults to `http://host.docker.internal:11434`. Loopback and `host.docker.internal` are local; any other host requires `ALLOW_CLOUD_LLM`. |
| `GITHUB_TOKEN` | unset | Optional read-only token. Never returned by the API or logged. A connected OAuth account takes precedence. |
| `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` | unset | GitHub OAuth App credentials. Both are required before **Connect GitHub** is enabled. |
| `GITHUB_OAUTH_SECRET` | client secret | Encrypts the stored OAuth token. |
| `GITHUB_OAUTH_REDIRECT_URL` | `http://127.0.0.1:5173/api/github/oauth/callback` | Must match the OAuth App callback URL. The Vite proxy forwards `/api` to the backend. |
| `GITHUB_OAUTH_FRONTEND_URL` | `http://127.0.0.1:5173/settings` | Where the callback sends the browser after login. |
| `GITHUB_OAUTH_SCOPES` | `repo` | Scope requested from GitHub. Sync still issues only GET requests. |
| `GITHUB_API_URL` | `https://api.github.com` | Must be https. |
| `GITHUB_MAX_PAGES` / `GITHUB_MAX_PR_DETAILS` | `50` / `500` | Limits per sync. |
| `GITHUB_TIMEOUT_SECONDS` / `GITHUB_MAX_RATE_WAIT_SECONDS` | `30` / `90` | Request timeout; longest wait for a rate-limit reset. |
| `INVESTIGATION_RETENTION_DAYS` | `90` | Older saved investigations are deleted; `0` keeps them forever. |

## Running the tests

```powershell
cd backend
uv run ruff check app tests ../scripts
uv run pytest -q -p no:logging          # starts a throw-away embedded PostgreSQL; or set TEST_DATABASE_URL

cd ../frontend
npm run lint; npm run typecheck; npm test; npm run build

# End-to-end tests need a running backend (with ALLOWED_REPO_ROOTS covering .data/fixture) and
# `npm run dev`. Build the fixture first (step 4). E2E_FIXTURE_REPO and E2E_BASE_URL override defaults.
npx playwright install chromium
npm run e2e

# Retrieval and explanation evaluation against a running backend:
cd ../backend
uv run python ../scripts/run_evaluation.py --base-url http://127.0.0.1:8000
# Embedding-provider comparison (same DATABASE_URL as the backend):
uv run python ../scripts/evaluate_embeddings.py --base-url http://127.0.0.1:8000
# Exact vs HNSW comparison (in-process; starts embedded PostgreSQL if DATABASE_URL is unset):
uv run python ../scripts/evaluate_ann.py
```
