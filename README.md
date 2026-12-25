# Developer Knowledge Archaeologist

> The application lives in [`code-archaeologist/`](code-archaeologist/). This README is the project overview.

Developer Knowledge Archaeologist explains **why** code exists, not just what it does. Point it at a
Git repository, select a function, class, file or line range, and ask a question. It traces the
code through Git history, pull requests, issues, review comments and documentation. It then returns
an explanation in which every claim has a citation you can click. When the evidence does not say
why, it says so.

> **Evidence before explanation.** If nothing in the history states the reason, the answer is
> classified as **Unknown**. It is never filled in with a plausible guess.

![Investigation result with documented rationale](code-archaeologist/docs/screenshots/investigation-documented.png)

## The problem

Commit history, PR threads, ADRs and issue discussions usually hold the reason behind an odd
manual permission check or a magic constant. Finding it means running `git log -L`, `git blame`
across renames, and reading through PRs and docs. LLM chat tools shortcut this by producing a
convincing story, which may well be wrong. This project automates the search and keeps the answer
tied to its sources.

## Features

- **Local Git ingestion.** Branch-aware, merge-aware and rename-aware, with incremental
  re-indexing and content-hash deduplication. Indexing runs as a database-backed background job,
  with progress and error reporting.
- **Source code intelligence.** Tree-sitter extracts functions, classes, methods and imports for
  Python, TypeScript/TSX, JavaScript, Go, Java, Rust and C#. Symbol identities survive file renames. The tool links
  imports, co-changes and per-symbol commit history.
- **GitHub integration (optional, read-only).**
  - Syncs PRs, issues, review comments, PR-to-commit associations and closing references.
  - Sync is incremental; it respects pagination and rate limits.
  - Every link is marked explicit or inferred.
- **Documentation ingestion.** Covers Markdown, reStructuredText, AsciiDoc and text documents,
  including ADRs. Chunks follow the document's headings and keep their line ranges.
- **Hybrid retrieval.**
  - Candidate signals: PostgreSQL full-text search, identifier keyword matching, pgvector
    similarity and Git or symbol graph relationships.
  - Fusion and reranking: weighted reciprocal-rank fusion, then a deterministic rerank.
  - No LLM is required.
- **Historical reasoning engine.**
  - Structured answers with the current implementation, history, documented rationale, evidence
    and unknowns.
  - Confidence is one of four classes: *explicitly documented*, *strongly supported inference*,
    *weak inference* or *unknown*. There are no numeric scores.
  - Citations are validated against the evidence set.
  - Repository text is treated as data; prompt-injection attempts are flagged and excluded.
- **Optional LLM narration.** Ollama or any OpenAI-compatible endpoint can rephrase the
  deterministic answer. Its output is accepted only if every citation it uses is valid; otherwise
  the deterministic answer is returned. Cloud models need explicit opt-in at three levels.
- **Web UI.** Built with React, TypeScript and Tailwind. Pages: dashboard, repository explorer
  (file tree, symbols, history), code browser with line selection, search, investigation results,
  historical timeline and settings. The UI is keyboard-accessible and responsive.
- **VS Code extension.** In [`vscode-extension/`](code-archaeologist/vscode-extension/README.md), a thin client:
  select code, right-click, choose **Explain Historical Context**, and read the cited result beside
  the editor. Citations open in the browser.
- **Security and privacy.**
  - No repository code is ever executed, and Git hooks are disabled.
  - Arguments are always passed as arrays, with timeouts and size limits.
  - Repository paths must sit under an allowlisted root.
  - Secrets are redacted from every API response and log line.
  - Retention and deletion are available, as is API-key access control for shared deployments.

## Screenshots

All screenshots were taken from the running application, indexing the deterministic fixture
repository and the real [`pallets/itsdangerous`](https://github.com/pallets/itsdangerous)
repository.

| | |
|---|---|
| ![Dashboard](code-archaeologist/docs/screenshots/dashboard.png) Dashboard | ![Repository explorer](code-archaeologist/docs/screenshots/explorer.png) Repository explorer |
| ![Unknown result](code-archaeologist/docs/screenshots/investigation-unknown.png) An undocumented decision stays *Unknown* | ![Timeline](code-archaeologist/docs/screenshots/timeline.png) Historical timeline |
| ![Pull request](code-archaeologist/docs/screenshots/pull-request.png) Synced GitHub pull request | ![Search](code-archaeologist/docs/screenshots/search.png) Hybrid search with signal ranks |
| ![Repository settings](code-archaeologist/docs/screenshots/repository-settings.png) Repository settings | ![Settings](code-archaeologist/docs/screenshots/settings.png) Provider and privacy settings |

<img src="code-archaeologist/docs/screenshots/mobile-investigation.png" alt="Mobile investigation layout" width="260">

## Architecture

```
React UI ──HTTP──▶ FastAPI ─┬─ repositories / files / symbols / commits / docs APIs
                            ├─ POST /api/search ──▶ hybrid retrieval (FTS + keyword + vector + graph → RRF → rerank)
                            ├─ POST /api/investigations ──▶ reasoning engine ──▶ optional LLM narrator
                            └─ jobs table ◀── worker (in-process thread or `python -m app.worker`)
                                               ├─ Git ingestion (safe git CLI)
                                               ├─ Tree-sitter parsing
                                               ├─ document chunking
                                               ├─ GitHub sync (read-only REST)
                                               └─ evidence index + embeddings
                            PostgreSQL 16 + pgvector (single datastore, Alembic migrations)
```

The ingestion pipeline is independent of any LLM. The optional LLM is used only to rephrase the
final explanation. For details, see [docs/architecture.md](code-archaeologist/docs/architecture.md) and
[docs/rag-design.md](code-archaeologist/docs/rag-design.md).

## Quick start

Prerequisites: Git, [uv](https://docs.astral.sh/uv/) and Node.js 20.19+ or 22.12+ (required by Vite 8). Docker is **not**
required, because a development PostgreSQL with pgvector can run embedded through `pgserver`.

```powershell
cd code-archaeologist/backend
uv sync
$env:DATABASE_URL = (uv run python ../scripts/dev_db.py | Select-Object -Last 1)   # embedded Postgres
uv run alembic upgrade head
$env:ALLOWED_REPO_ROOTS = "C:\path\to\your\repos"      # which directories may be indexed
uv run uvicorn app.main:create_app --factory --port 8000

# second terminal
cd code-archaeologist/frontend
npm install
npm run dev        # http://localhost:5173
```

bash/zsh users can use the same commands with `export VAR=...`. For full instructions (including
Docker Compose, the demo fixture, GitHub sync and every setting), see
[docs/setup.md](code-archaeologist/docs/setup.md).

## Example queries

These results come from the deterministic fixture repository (`code-archaeologist/scripts/make_fixture_repo.py`). It
contains a documented decision and an undocumented one.

**Documented decision.** Select `export_notes` in `src/export.py` and ask *"Why does this endpoint
perform a manual permission check instead of using the normal middleware?"*. The classification is
**Explicitly documented**, with this rationale:

> The require_auth middleware does not run for streaming responses, so export_notes performs a
> manual check_permission call before streaming to prevent unauthorized bulk export. **[E2]**
> *(commit "Fix authorization bypass in streaming export (#12)")*
>
> `export_notes` performs an explicit `check_permission(request.user, "notes:export")` call before
> creating the stream, instead of relying on the middleware. **[E5]** *(ADR 0002 > Decision)*

**Undocumented decision.** Select line 5 of `src/cache.py` and ask *"Why is CACHE_TTL_SECONDS set
to 37 seconds?"*. The classification is **Unknown**: *"No retrieved source explains why this code
was written this way."* The commits that introduced and changed the line are still listed, and the
unknowns state: *"No source tied to this code explicitly states why it was implemented this way in
terms that address this question."*

Other questions to try on your own repositories:

- "Why does `get_user` bypass the cache?" (with the symbol selected)
- "When was the retry logic in `client.go` introduced, and which PR changed it?"
- "Why was SHA-1 kept as the default digest?" (untargeted; searches the whole repository)

The search API also works on its own:

```bash
curl -s localhost:8000/api/search -H 'content-type: application/json' \
  -d '{"repository_id":"<id>","query":"authorization bypass streaming","limit":5}'
```

## Measured results

Measurements were taken on a Windows developer laptop with embedded PostgreSQL and the default
hash embeddings. For the method and raw output, see [docs/evaluation.md](code-archaeologist/docs/evaluation.md).

| Metric (22-question fixture evaluation) | Value |
|---|---|
| Recall@1 / @3 / @5 / @10 | 0.341 / 0.705 / 0.886 / 1.000 |
| MRR | 0.679 |
| Citation validity | 1.00 |
| Rationale citation precision | 1.00 |
| Unsupported claim rate | 0.00 |
| Confidence classification accuracy | 1.00 |

Indexing `pallets/itsdangerous` (677 commits) took 2.7 s of server time on a cold index; an
unchanged re-index took 0.83 s. Tests: 104 backend (pytest, real PostgreSQL), 13 frontend
(Vitest), 4 end-to-end (Playwright, real backend), and for the VS Code extension 14 unit tests (one
live against the API) plus 4 in a real VS Code extension host.

These numbers come from a small fixture designed for this purpose. They show that the system
keeps documented and undocumented reasons apart, not that it matches a general benchmark.

## Technical decisions

| ADR | Decision |
|---|---|
| [0001](code-archaeologist/docs/decisions/0001-stack-and-monorepo.md) | FastAPI, React and PostgreSQL in a single monorepo |
| [0002](code-archaeologist/docs/decisions/0002-database-backed-job-queue.md) | Durable jobs in PostgreSQL (`SKIP LOCKED`), with no Redis or broker |
| [0003](code-archaeologist/docs/decisions/0003-hybrid-retrieval-rrf.md) | Hybrid retrieval with weighted reciprocal-rank fusion |
| [0004](code-archaeologist/docs/decisions/0004-deterministic-first-reasoning.md) | Deterministic reasoning first; the LLM may only rephrase validated output |
| [0005](code-archaeologist/docs/decisions/0005-embedding-and-llm-providers.md) | Pluggable embedding and LLM providers; local by default |
| [0006](code-archaeologist/docs/decisions/0006-safe-git-invocation.md) | Hardened Git CLI invocation |
| [0007](code-archaeologist/docs/decisions/0007-embedded-postgres-for-dev-and-tests.md) | Embedded PostgreSQL for development and tests |
| [0008](code-archaeologist/docs/decisions/0008-evidence-index.md) | A single evidence index for all searchable sources |

## Documentation

- [Setup](code-archaeologist/docs/setup.md) and [troubleshooting](code-archaeologist/docs/troubleshooting.md)
- [API reference](code-archaeologist/docs/api.md)
- [Architecture](code-archaeologist/docs/architecture.md), [RAG design](code-archaeologist/docs/rag-design.md) and
  [security model](code-archaeologist/docs/security-model.md)
- [Evaluation](code-archaeologist/docs/evaluation.md), and [progress log](code-archaeologist/docs/progress.md) (what was verified, and how)

## Limitations

- **Embeddings.** The default embeddings are a local *hashing* model. They are lexical rather than
  semantic. On the fixture, `fastembed` and Ollama (`all-minilm`) improve untargeted paraphrase
  retrieval; targeted recall@10 is already 1.0 with hash, so hash remains the default. There is no
  ANN index yet; vector search is exact. See `code-archaeologist/docs/evaluation.md`.
- **LLM narration** is optional. On the fixture, local Qwen 1.5B and Llama 3.2 1B were much
  slower than the deterministic narrator, and accepted claims were not always supported by the
  cited source. The deterministic narrator remains the default. See
  `code-archaeologist/docs/evaluation.md`.
- **Rationale detection** is deterministic and conservative. Reasons phrased in different words
  from the question may be classified as *weak inference* or *unknown*, rather than as documented.
- **Investigation scope.** Investigations always use the indexed branch head; a specific commit or
  branch cannot yet be chosen as input.
- **GitHub coverage.** GitHub links created only through the UI (no text reference) are not
  captured, and PR commit lists are capped at 250 by GitHub's API.
- **Docker Compose** brings up the database, API and frontend. Indexing through `/repos` and a
  live Ollama embedding call from the backend container were verified on a Docker host; see
  `code-archaeologist/docs/progress.md`.
- **Redaction** is pattern-based and best-effort. Raw commit messages are stored unredacted in the
  database; they are redacted on output.
- **Code browser** has no syntax highlighting. The VS Code extension is not published to the
  Marketplace, and its webview link clicks were not automated (the link allowlist is unit-tested).
- **Quality measurement** has been done only on the fixture repository.

## Roadmap

1. Evaluate embedding providers and LLM narration on real repositories, with a larger labelled
   question set. Fixture results for embeddings and narration are in
   `code-archaeologist/docs/evaluation.md`.
2. Add an HNSW index for vector search on large repositories.
3. Allow an explicit commit or branch as investigation input.
4. Add Tree-sitter grammars for further languages (Kotlin, Ruby, C/C++ and others) through the existing parser interface. Java, Rust and C# are supported.
5. Add syntax highlighting in the code browser.
6. Keep the Docker Compose CI job passing, including fixture indexing through `/repos`.

## Running the tests

```powershell
cd code-archaeologist/backend;  uv run pytest -q                      # uses embedded Postgres, or TEST_DATABASE_URL
cd code-archaeologist/backend;  uv run ruff check app tests ../scripts
cd code-archaeologist/frontend; npm run lint; npm run typecheck; npm test
cd code-archaeologist/frontend; npx playwright install chromium; npm run e2e   # needs backend on :8000
cd code-archaeologist/vscode-extension; npm install; npm test; npm run test:vscode   # see vscode-extension/README.md
```
