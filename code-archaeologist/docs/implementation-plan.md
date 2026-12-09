# Implementation Plan

## Phase 0 findings (repository inspection, 2026-12-09)

- The working repository (`SungYu444/Ulrich`) contained only `README.md` and one initial commit.
  The project is created in `code-archaeologist/` so the existing file is not overwritten.
- Host: Windows 11, Git 2.x, Node 26 / npm 11. **No Python, Docker, or PostgreSQL were installed.**
  - Python 3.12 is provisioned with `uv` (user-level install, no admin rights).
  - PostgreSQL 16 + pgvector 0.6 for local development and tests is provided by the `pgserver`
    Python package (real PostgreSQL binaries with pgvector bundled) when Docker is unavailable.
    See `docs/decisions/0007-embedded-postgres-for-dev-and-tests.md`.
  - `docker-compose.yml` is provided for hosts with Docker; it could not be executed on the
    development machine and is marked as unverified in `docs/progress.md` until it is.

## Delivery strategy

Build a reliable MVP first. Each phase is an increment that is run, tested, and recorded in
`docs/progress.md` before the next phase starts. Features whose code exists but which were not
verified are listed as unverified, never as complete.

| Phase | Increment | Verification |
|---|---|---|
| 1 Foundation | FastAPI app, settings, logging, error handling, SQLAlchemy + Alembic, `/health`, `/ready`, React/Vite shell | pytest (API + migration), Vitest, manual start of both servers |
| 2 Local ingestion | Repository registration, DB-backed job queue + worker, commit/file extraction, rename/delete/merge handling, incremental indexing | pytest against a deterministic fixture Git repository |
| 3 Code intelligence | Tree-sitter parsing for Python/TS/JS/Go, symbols, imports, stable identities, file relationships, symbol history (blame / `log -L`) | parser unit tests, API tests |
| 4 GitHub | Read-only REST client with pagination, rate-limit handling, incremental sync; PR/issue/comment storage; explicit vs inferred links | unit tests with an HTTP transport double for pagination/rate limits; live sync against a small public repository recorded separately |
| 5 Documents | Markdown/ADR/text chunking by headings with provenance and exclusion patterns | unit tests |
| 6 Retrieval | Unified evidence index, FTS + keyword + vector + graph candidates, RRF fusion, rerank, `/api/search` | ranking tests on fixture |
| 7 Reasoning | Deterministic investigation engine, confidence classification, optional LLM narrative, citation validation, prompt-injection handling | tests incl. injection fixtures and undocumented-decision cases |
| 8 Frontend | Dashboard, explorer, code browser, search, investigation, timeline, settings | Vitest + Playwright |
| 10 Testing/eval | Fixture repository + ≥20-question evaluation with measured metrics | `scripts/run_evaluation.py` output recorded verbatim |
| 11 Security | Redaction, credential-safe logging, retention, deletion, request limits, API-key mode | tests |
| 12 Docs | README with real screenshots, setup, API, RAG design, troubleshooting | review |
| 9 VS Code (optional) | Thin client extension | only after web app is verified |

## Acceptance criteria (testable)

1. `alembic upgrade head` creates the schema on an empty database; `GET /health` returns
   200 without a database; `GET /ready` returns 503 when the database is unreachable and 200 when it is.
2. Registering a local Git repository inside an allowed root and calling `POST /index` produces a job
   that a worker completes; commits (incl. merge parents), files, renames, and deletions are stored.
3. Re-indexing after new commits processes only the new commits and changed files (asserted via job stats).
4. Python/TS/JS/Go files yield functions, classes, methods, and imports with line ranges.
5. `POST /api/search` returns ranked items with provenance without any LLM configured.
6. `POST /api/investigations` returns the structured response; for the fixture's documented
   decision the classification is `explicitly_documented` with citations to the commit/ADR; for the
   undocumented decision it is not `explicitly_documented` and the rationale is reported as unknown.
7. Every citation in a response refers to an evidence item in that response's evidence set.
8. Injected instructions in commit messages do not change output structure or classification.
9. GitHub sync handles pagination and rate-limit responses (unit tests) and works against a real
   public repository (manual verification recorded in progress).
10. Frontend pages load against the running backend; Playwright flow passes.

## Major technical risks

| Risk | Mitigation |
|---|---|
| No Docker/Postgres on dev host | Embedded `pgserver` for dev/test; Compose for other hosts |
| Tree-sitter binding API churn | Pin compatible versions; walk syntax trees manually rather than relying on query DSL details |
| Large repositories | Size limits, streaming `git cat-file --batch`, incremental indexing, timeouts |
| Malicious repository content | Never check out or execute; read objects only; hardened Git invocation (ADR 0006) |
| Hallucinated history | Deterministic evidence + classification; LLM optional and only narrates; citation validation |
| Weak local embeddings | Hybrid retrieval does not depend on vectors; better embedders are pluggable |
| GitHub rate limits | Incremental `since` sync, Link pagination, Retry-After/reset handling |
