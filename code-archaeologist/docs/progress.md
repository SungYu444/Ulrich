# Progress

Status legend: **Verified** = implemented, run, and tested on the development host.
**Unverified** = implemented but not executed in this environment. **Not started**.

## Environment notes

- Dev host: Windows 11, no Docker, no system PostgreSQL. Python 3.12 via `uv`; PostgreSQL 16.2 +
  pgvector 0.6.2 via `pgserver` (embedded, ADR 0007).
- Docker Compose was later run on Ubuntu 24.04 with Docker Engine 29.1.3 and Compose 2.40.3.
  See **Docker Compose verification**.
- `.env.example` lists every setting the backend, frontend and Compose read. `.env` is
  gitignored; `.env.example` is tracked. Copy it to `.env` (Compose) or `backend/.env` (native API).

## Phase 0 — Inspection and planning — Verified

- Repository contained only `README.md`; project created under `code-archaeologist/`.
- Created `docs/architecture.md`, `docs/implementation-plan.md`, `docs/security-model.md`,
  `docs/decisions/0001…0007`.

## Phase 1 — Foundation — Verified (Docker Compose leftovers checked 2026-12-25; see below)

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
- Docker Compose + Dockerfiles written. Not executed on the original Windows host (no Docker).
  Verified later; see **Docker Compose verification** and **Docker Compose leftovers**.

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

## Phase 6 — Hybrid retrieval — Verified

**Implemented**

- Evidence index: the `evidence_items` table (migration `0006`, which also creates the pgvector
  extension).
  - `app/retrieval/evidence.py` holds the redacted, incremental upsert and keeps embeddings
    whose content is unchanged.
  - It runs after every index job (phase `evidence`) and after every GitHub sync. See ADR 0008.
- Embedders (`app/retrieval/embeddings.py`):
  - `hash` is the default: local and deterministic, but lexical only.
  - `fastembed` and `ollama` are optional. Ollama is refused at a non-loopback URL unless
    `ALLOW_CLOUD_LLM=true`.
  - `none` disables vectors.
- `POST /api/search` (`app/retrieval/search.py`):
  - Target resolution: symbol lookup, line range to innermost symbol, rename-aware path history,
    and line-range history.
  - Six candidate generators: fulltext, keyword, vector, target, history and links.
  - Weighted RRF (k=60) followed by a separate rerank with boosts.
  - Each result carries provenance, signals, boosts and relations, with explicit and inferred
    links distinguished. See ADR 0003, updated to match the code.

**Tests:** `tests/test_search.py`, 9 tests:
- Embedder determinism.
- RRF arithmetic.
- Loopback guard and the remote-Ollama refusal.
- The ADR 0002 chunk and the security commit rank in the top 5 for the export question.
- Untargeted full-text search and keyword-identifier search.
- Rename and line-range targeting.
- GitHub explicit PR and issue links through the fake GitHub transport.
- Incremental refresh: a re-index upserts and embeds 0; one new commit plus a doc embeds 2; a
  delete removes 1.
- Validation (422/400/404, path traversal) and degradation with no embedder.

The full suite passes 84 tests and `ruff` is clean.

**Bugs found and fixed while testing**
- `rowcount` on the conditional upsert returned -1; it now counts `RETURNING` rows.
- The identifier regex missed UPPER_SNAKE constants.

**Manual verification** (real data, itsdangerous with synced GitHub data, port 8011)
- A full re-index took 6.3 s wall time, of which the evidence refresh was 3.2 s for 1,901 items,
  all embedded.
- "Why was SHA-1 made optional for FIPS?" took 28 ms server-side. The top 5 included commit
  `2f69e84` "support FIPS builds without SHA-1 (#378)", issue #375, PR #378, and the docs section
  "General Concepts > Digest Method Security".
- `Signer.derive_key` targeted: 302 ms, most of it line-range blame. Results included the symbol,
  PR #141 "Key rotate" and its review comment.
- Lower ranks still contain some noise, such as dependency-bump PRs.

**Known limitations**
- Hash embeddings are not semantic. A later comparison is in **Embedding provider evaluation**.
- There is no ANN index (the vector dimension is unfixed), so vector search is an exact scan per
  repository. An optional HNSW index was added later; see **HNSW / ANN index**.
- Symbol evidence holds the signature and docstring only, so module constants are found through
  file targeting, not the keyword generator.
- The evidence refresh re-reads all source rows on each run.

## Phase 7 — Historical reasoning engine — Verified (deterministic narrator; live LLM unverified)

**What was built**
- `app/reasoning/engine.py`: the investigation workflow. It resolves the target (file, symbol or
  line range; a single unambiguous identifier in the question can be inferred and is flagged in
  `warnings`) and runs hybrid search. It then builds an evidence set with stable IDs `E1..En`:
  1. the current code excerpt (redacted);
  2. the search results;
  3. the full target history (up to 15 commits);
  4. explicitly and inferred-linked PRs and issues;
  5. the target symbol.

  From that set it derives the timeline, three tiers of rationale (documented, change, possibly
  related), the confidence class (ADR 0004), unknowns, and fact/inference/unknown claims. Every
  citation is validated.
- Injection-like evidence ("ignore previous instructions", role tags, …) is flagged, surfaced in
  `warnings`, and excluded from rationale and from the LLM payload.
- `app/llm/providers.py`: optional Ollama and OpenAI-compatible narrators.
  - A non-loopback endpoint requires three separate consents: `ALLOW_CLOUD_LLM`, the repository's
    `allow_cloud_llm`, and the request's `allow_cloud_llm`. Otherwise the request returns 403
    `remote_ai_not_allowed`.
  - Redirects are not followed.
  - LLM claims are validated (ADR 0004); on failure the result falls back to deterministic output
    with `narrator.fallback_reason`.
- `app/api/investigations.py`: `POST /api/investigations` (201, stored unless `save=false`),
  `GET /api/investigations[?repository_id]`, `GET /api/investigations/{id}`, and
  `DELETE /api/investigations/{id}`. Migration `0007` adds the `investigations` table. Records
  cascade when their repository is deleted, and retention follows `INVESTIGATION_RETENTION_DAYS`.

**Tests**: `tests/test_investigations.py`, 11 tests, all passing.
- Documented decision → `explicitly_documented`, cited by the commit message and ADR 0002 (not
  ADR 0001).
- Undocumented TTL → `unknown`, and the injected "regulatory compliance" commit never leaks.
- An unrelated question about the same function → `weak_inference`; the security reason is only
  listed as change rationale.
- Target inference.
- GitHub: PR #12 is an explicit link, issue #11 is not duplicated, and the injected PR comment is
  ignored.
- LLM claim validation through a mock transport: invented SHAs, unknown IDs, uncited claims and
  injection echoes are rejected; reasons cannot be asserted when the class is `unknown`; non-JSON
  replies fall back.
- Cloud-consent gating (400/403), API validation, deletion and cascade.

**Bugs found and fixed through manual verification**
- *Overclaiming.* On itsdangerous every question, including "why int timestamps?", returned
  `explicitly_documented`, because any "because" sentence from any PR linked to any commit of the
  file counted as rationale. A question-relevance gate now separates documented rationale from
  change rationale, and keyword matching uses whole words for short words.
- *Duplicate issue links.* Issue links reached through both a commit and its PR were duplicated;
  they are now merged with a `via` list.

**Manual verification** (dev DB at migration 0007, itsdangerous with synced GitHub data, server
timings)

| Question (target) | Class | Documented rationale cites | Total |
|---|---|---|---|
| Why is SHA-1 accessed lazily instead of at import time? (`signer.py`) | explicitly_documented | PR #378 "…accessed lazily so that it fails at runtime rather than at import time", issue #375 | 209 ms |
| Why was SHA-1 made optional or changed for the digest method? (`Signer`) | weak_inference | — (8 change-rationale sentences shown) | 863 ms |
| Why does derive_key support multiple key derivation methods? (`Signer.derive_key`) | weak_inference | — | 465 ms |
| Why does the timestamp signer use int timestamps? (`timed.py`) | weak_inference | — | 158 ms |
| Why can the secret key be a list of keys? (`Signer`) | explicitly_documented | PR #141 "Key rotate", review comment by davidism; plus one adjacent salt sentence (lexical overlap) | 341 ms |

Most of the time is spent in search; the reasoning step itself is under 60 ms.

**Not verified** at the time of Phase 7: a live LLM narrator. A later fixture comparison is in
**LLM narration evaluation**.

**Known limitations**
- Cue detection and question relevance are lexical heuristics: synonyms are missed (conservative),
  and adjacent sentences sharing two keywords can be promoted (the quote and source are always
  shown).
- Commit and branch investigation input was added later; see **Commit and branch investigation input**.
- Search's `target.history` returns raw commit messages without redaction. To be fixed in Phase 11.

## Phase 8 — Frontend — Verified

**Implemented**: React 19, Vite, TypeScript, Tailwind 4, TanStack Query and React Router.
- **Dashboard**: repositories, live indexing progress, recent investigations, failed jobs, and a
  register-and-index form.
- **Repository explorer**: accessible file tree, code view with line and range selection, symbol
  navigation, selection history, related files, and an investigation form.
- **Commits**: paged commit list, and commit detail with PRs and issues marked explicit or inferred.
- **PR and issue discussion pages**: untrusted text is rendered as plain text.
- **Historical timeline**: by symbol or line range.
- **Search**: shows provenance and signals.
- **Investigations**: new, list, and result.
- **Settings**: shows what data leaves the machine, retention, limits, and an API key held in session
  storage.
- **Repository settings**: exclusions, cloud-LLM opt-in, GitHub sync, and deletion confirmed by
  typing the repository name.

Investigation results:
- The confidence banner comes first, followed by an always-visible "What remains unknown" box.
- Claims are grouped into "Why" (documented, then inference, then unknown) and "What the history
  shows" (facts, collapsible).
- Citation chips sit beside every claim and open the cited code line, commit, PR, issue, or
  document section.
- Hovering a chip highlights its evidence card. An unknown ID would render visibly as `[E?]`.
- Prompt-injection-flagged evidence is labelled.

New backend endpoint `GET /api/system` reports provider and egress facts, and never returns secrets
or URLs.

**Bugs found and fixed during verification**
- *Stale files on unchanged re-index.* The fixture repository, indexed before Phases 3 and 5
  existed, kept 0 symbols and 0 doc chunks forever, because a run with no new commits processed no
  files. Edited exclusion patterns were also ignored until a full re-index. The indexer now
  reconciles three kinds of file: stored-but-unprocessed files, files missing from the database, and
  files whose exclusion state changed. The new stat is `files_reconciled`. After the fix the real
  fixture repository went from 0/0 to 27 symbols and 12 doc chunks; a second run reconciles 0 files.
- *Duplicate claims.* An issue reached through two commits produced two identical claims. Claims
  with the same kind and text are now merged with the union of their citations.
- *Code excerpt line numbers* started at 1 instead of the excerpt's real start line.
- The undocumented-decision test targeted blank line 6 of `src/cache.py`; it now targets line 5,
  where `CACHE_TTL_SECONDS = 37` is, and still classifies as `unknown`.

**Tests executed (all passing)**
- Vitest, 13 tests:
  - result view: unknowns, citation hrefs, an unknown ID shown visibly, the injection flag,
    why-before-facts with collapsing, no HTML interpretation;
  - `sourceLink` mapping;
  - SystemStatus.
- Playwright, 4 tests against the real backend and the fixture repo (`frontend/e2e/investigation.spec.ts`):
  - the dashboard lists the repository;
  - documented decision: tree, then file, then symbol, then ask; the result is "Explicitly
    documented", cites the commit-message rationale, and clicking a Documentation citation opens
    the ADR section;
  - undocumented decision: the result is "Unknown", with "explicitly states why" listed under
    unknowns;
  - search returns ADR 0002 without an LLM.
- Backend:
  - `test_system.py`: 2 tests (no secret, URL, or DSN in the response);
  - the reconcile test in `test_symbols.py`;
  - the claim-merge unit test;
  - `test_ingestion`, `test_symbols`, `test_documents` and `test_investigations` rerun: 28 and 12
    passed.
- `npm run build`, `oxlint` and `ruff`: clean.
- Smoke run of every page through Playwright: no console errors and no error alerts.

**Screenshots**: real captures in `docs/screenshots/`, produced by `frontend/e2e/screenshots.mjs`.

**Known limitations**
- `related_sources` is not listed separately, because every evidence item is shown in the evidence
  panel.
- The code view had no syntax highlighting at the time of this phase. Highlighting was added later.
- The file tree is not virtualised; 50k files are capped server-side by `MAX_REPO_FILES`.

## Phase 10 — Testing and evaluation — Verified

**Evaluation dataset**: `tests/evaluation/fixture_questions.json`, 22 questions. The gold labels for
relevant sources, rationale sources, acceptable confidence and forbidden text were written from the
fixture's construction.

**Harness**: `scripts/run_evaluation.py` runs against a live backend. It does the following:
- builds a fresh fixture;
- indexes it three times (full, unchanged, and incremental with one commit);
- runs search and investigation for every question;
- computes recall@1/3/5/10, MRR, evidence recall, citation validity, rationale citation precision,
  unsupported-claim rate, confidence accuracy, forbidden-text hits, latency p50/p95 and indexing
  durations;
- writes `eval-results/*.json`.

**Measured** (run 2026-12-09T21:33:47Z; full table in `docs/evaluation.md`):

| Metric | Value |
|---|---|
| Recall@5 / @10 | 0.886 / 1.0 |
| Citation validity | 1.0 |
| Rationale citation precision | 1.0 |
| Unsupported claim rate | 0.0 |
| Confidence accuracy | 1.0 (n=19) |
| Forbidden-text hits | 0 |
| Investigation latency p50 / p95 | 216 / 288 ms |

Real itsdangerous cold index: 677 commits in 2.7 s server time.

**Bugs found and fixed by the evaluation**
- **Untargeted questions were always `unknown`.** The `strongly_supported_inference` branch was
  unreachable. Untargeted questions now accept top-5 search-result sentences that address the question,
  under stricter rules:
  - at least two keyword hits are required;
  - identifiers named in the question must appear verbatim;
  - the keyword filter that drops words common to most evidence is not applied, since in untargeted mode
    the evidence is the search result for those words;
  - the claim is labelled "found by search (not linked to specific code)";
  - such a claim is never classified as explicitly documented.
- **A false positive found by the same evaluation (F22)** was fixed by the verbatim-identifier rule.
- **Regression test**: `test_untargeted_question_uses_top_search_sources_as_inference_only`. It covers
  three cases: a positive question, the undocumented cache question, and the `NOTES_API_TOKEN`
  false-positive guard with no token leak.

**Tests executed**
- `tests/test_investigations.py`: 13 passed.
- `ruff`: clean.
- Evaluation: 3 recorded iterations, the final one at 0 errors.

**Coverage of the Phase 10 checklist** (existing tests):
- Git history parsing, merge commits, renames and deleted files: `test_git_history.py` and
  `test_ingestion.py`.
- Symbol extraction and stable keys across renames: `test_parsing.py` and `test_symbols.py`.
- Incremental indexing: `test_ingestion.py` and the reconcile test.
- GitHub pagination and rate limits: `test_github.py`, against a mocked HTTP layer; the live sync was
  verified separately.
- Retrieval ranking and renames: `test_search.py`.
- Citation validation, missing evidence and prompt injection: `test_investigations.py`.
- Migrations: `test_foundation.py::test_migrations_create_schema`.
- API validation: across the suites.
- Frontend: Vitest (13 tests) and Playwright (4 tests).

**Known limitations**
- The dataset covers only the fixture. The itsdangerous run measures indexing and latency, not quality.
- The LLM narrator was not evaluated in Phase 10. Embedding providers and LLM narration were
  compared later; see **Embedding provider evaluation** and **LLM narration evaluation**.

## Phase 11 — Security and privacy — Verified

**Method.** I added `backend/tests/test_security.py`. Its whole-API sweep plants a GitHub-format
token in code, docs and a commit message, then calls every GET endpoint, search and an
investigation.

**Real leaks found.** The token was returned in 14 responses: the commit list (summaries), path
and range history, the symbol list, detail and history (signature and docstring), the document
list and chunks, search results, and investigations (raw commit messages). Nested structlog values
were also not redacted.

**Fixes.**
- `RedactingJSONResponse` is now the default response class and runs `redact_tree` over every
  JSON payload.
- `redact` now preserves line breaks, so line numbers stay aligned.
- The structlog processor is now recursive.

**Verified.**
- `test_security.py`: 4 passed. The 3 tests that failed before the fix now pass.
- Full backend suite: 104 passed, in 5 min 08 s.
- ruff: clean.
- Evaluation re-run (2026-12-09T21:45:05Z): every quality metric is unchanged (recall@10 1.0,
  citation validity 1.0, unsupported claim rate 0.0, forbidden-text hits 0). Search p50 is 192 ms
  and investigation p50 is 207 ms.

**Already in place and tested.** Request size limit, the API key in shared mode, path
allowlisting, symlink rejection, no hook execution, the GET-only GitHub client, the cloud-LLM
gate, repository deletion and retention. Data egress for each provider is documented in
`security-model.md`.

**Known limitations**
- Redaction is pattern-based and best-effort.
- Raw commit messages are stored unredacted in the database; only the API, log and LLM
  boundaries are redacted.

## Phase 12 — Documentation — Verified (CI workflow: not yet run on GitHub)

**Done.**
- `README.md`: problem statement, features, real screenshots, architecture, quick start, example
  queries, measured results, ADR table, limitations and roadmap.
- New docs: `docs/setup.md`, `docs/api.md`, `docs/rag-design.md` and `docs/troubleshooting.md`.
- Updated `docs/architecture.md`: the module table and the incremental-indexing flow now match the
  code.
- Updated ADR 0004 with the untargeted-search rule.
- Added `.github/workflows/code-archaeologist-ci.yml` at the repository root, with three jobs:
  - backend: pgvector service, `uv sync --locked`, ruff, pytest;
  - frontend: lint, typecheck, Vitest, build;
  - e2e: fixture, backend, Vite, Playwright.

**Verified.**
- The example outputs in the README and `api.md` come from the live API (port 8011), on the fixture
  repository and itsdangerous.
- `/ready` field names, error codes, error messages, parse statuses and the
  `MAX_REPO_FILES`/`MAX_REPO_BYTES` behaviour were checked against the code. These limits apply to
  the whole snapshot, before exclusions.
- The documented linking rules were checked against `app/github/linking.py`. Bare `#N` mentions
  are *inferred*.
- The workflow YAML parses.
- The CI commands were run locally: `uv sync --locked`, `test_foundation.py` (8 passed),
  `npm run typecheck` and `npm run lint` (clean).

**Unverified.** The workflow has not run on GitHub Actions, because nothing has been pushed (by
instruction).

## Phase 9 — VS Code extension — Verified (in a real VS Code 1.148 extension host)

**Done.** Added `vscode-extension/`, a thin client with no retrieval or reasoning logic:
- **Command.** "Explain Historical Context" appears in the editor context menu and the Command
  Palette.
- **Request.** It matches the open file to a registered repository (longest `local_path` prefix;
  case-insensitive on Windows), turns the selection into a 1-based line range, and posts to
  `/api/investigations` with the deterministic narrator.
- **Result view.** A webview with a strict CSP and a nonce; all text is escaped. Citation links
  mirror the web UI routes in `frontend/src/lib/sources.ts`.
- **Link safety.** The extension opens only the configured web UI origin or `https://github.com`.
- **API key.** Stored in VS Code SecretStorage.
- **Data sent.** No file content leaves VS Code; only the repo id, path, lines and question are
  sent.

**Verified.**
- `npm test`: 14 passed. This includes a live test against the backend on port 8011: the fixture
  selection `src/export.py:6-15` returns `explicitly_documented`, and every rationale citation is in
  the evidence set.
- `npm run test:vscode`, run with `@vscode/test-electron` against the installed VS Code 1.148: 4
  passed.
  - The command is contributed to the editor context menu.
  - `export.py` returns explicitly documented, and the "History: Explicitly documented" webview tab
    opens.
  - `cache.py:5` returns Unknown, with no documented rationale and a "History: Unknown" tab.
  - A file outside every repository returns nothing and shows an error.
- The first run failed: the command was not listed because the extension had not yet activated.
  The test now activates the extension first; product code was not changed.
- The CI workflow has a `vscode-extension` job (`npm ci`, `npm test`). `npm ci` and `npm test`
  were run locally (13 passed, 1 live test skipped).

**Not automated.** Clicking links inside the webview, because the webview DOM is not reachable
from the extension host. The URL allowlist and the generated links are unit-tested.

## Embedding provider evaluation — Verified (fixture; 2026-12-25)

Compared `hash`, `fastembed` (`BAAI/bge-small-en-v1.5`) and Ollama (`all-minilm`) on the
deterministic fixture. Hash remains the default. Full tables are in `docs/evaluation.md`.

**Measured on this Linux host** (Python 3.12.16, embedded PostgreSQL, CPU):

- Targeted 22-question hybrid search: recall@10 = 1.0 for all three. Recall@5 was 0.864 (hash),
  0.864 (fastembed) and 0.886 (Ollama). Search p50 was 24.5 / 32.9 / 39.4 ms.
- Untargeted paraphrase vector search: hash recall@1 = 0.0 and recall@10 = 0.583; fastembed and
  Ollama both reached recall@10 = 1.0. Ollama paraphrase vector recall@1 was 0.583; fastembed 0.417.
- Query embed p50: hash 0.1 ms, fastembed 6.6 ms, Ollama 13.1 ms.
- Extra cost: fastembed added about 180 MB to the venv plus a 65 MB model cache. Ollama needed a
  2.6 GB runtime. Hash needs no download.

**Ollama in this environment.** The server was installed and reachable on `127.0.0.1:11434`.
`ollama pull all-minilm` and `ollama pull nomic-embed-text` failed because the registry redirected
to a non-public CDN address. Embeddings were measured after importing a Hugging Face MiniLM GGUF
with `ollama create`. The default `EMBEDDING_MODEL=BAAI/bge-small-en-v1.5` returns 404 from Ollama;
the client now reports that as `embedding_unavailable`.

**Not verified:** official Ollama library pulls, `nomic-embed-text`, real-repository quality, GPU,
and LLM narration. LLM narration was measured later; see **LLM narration evaluation**.

Harness: `scripts/evaluate_embeddings.py` and `tests/evaluation/embedding_queries.json`.

## LLM narration evaluation — Verified (fixture; 2026-12-25)

Compared the deterministic narrator with local Ollama models `qwen2.5-1.5b-instruct` and
`llama3.2-1b-instruct` on the 22 fixture questions. The deterministic narrator remains the
default. Full tables are in `docs/evaluation.md`.

**Measured on this Linux host** (Python 3.12.3, embedded PostgreSQL, CPU):

- Deterministic investigation latency p50 / p95 was 42.3 / 67.3 ms on the Qwen run.
- Qwen: 17 questions accepted at least one LLM claim, 5 fell back. Latency p50 / p95 was
  13,358.7 / 78,159.8 ms. Citation validity of shown claims stayed 1.0, with 0 uncited claims
  and 0 forbidden-text hits. Accepted claims were not always true of the cited source.
- Llama: 6 accepted, 16 fell back, mostly because the reply was truncated JSON. Latency
  p50 / p95 was 66,143.8 / 73,155.4 ms.
- Uncapped Qwen generation on a documented question ran until the 4,096-token context filled
  and the request timed out. The client now sends `LLM_MAX_TOKENS` (default 1,024).
- A mixed claim that said both "because …" and "the reason is not documented" had been
  accepted. A causal clause is now rejected even when the same claim also says the reason is
  undocumented.

**Ollama in this environment.** The server was installed and reachable on `127.0.0.1:11434`.
`ollama pull` failed because the registry redirected to a non-public CDN address. The instruct
models were imported from Hugging Face GGUF files with `ollama create`.

**Not verified:** official Ollama library pulls, `llama3.1`, GPU, cloud endpoints, and
real-repository quality.

Harness: `scripts/evaluate_narration.py`.

## Commit and branch investigation input — Verified (fixture; 2026-12-25)

`POST /api/investigations` accepts optional `commit` (full or abbreviated SHA) and `branch`.
With neither field, behaviour is unchanged and the indexed snapshot is used. A branch selects
its tip. A commit plus a file or symbol investigates that code as it existed at the revision:
the excerpt, blame and `log -L` are read from Git at that commit, later commits are dropped from
history, and documentation or discussions that were not present yet are omitted. A commit with
no file or symbol makes the commit itself the subject; its message can support
`explicitly_documented` when it states a reason that addresses the question. Every claim still
cites an evidence item. The Investigate page and the commit page expose the new inputs.

**Limitation.** Symbol lookup, the evidence index and search ranking still use the indexed
snapshot. When the requested revision differs, snapshot symbols are reused only if the file
content is unchanged; otherwise symbols are parsed from the file at that revision.

**Tests executed on this Linux host** (Python 3.12.3, embedded PostgreSQL):
- `uv run pytest -q`: **109 passed**. `tests/test_investigations.py` is 17 tests, including an
  older commit (the export endpoint before the manual permission check), an abbreviated SHA at
  the security fix, `branch=main` matching the snapshot, a commit as the subject, and validation
  (`invalid_sha`, `unknown_commit`, `unknown_branch`, `invalid_ref`).
- `uv run ruff check app tests ../scripts`: clean.
- Frontend: `npm run lint`, `npm run typecheck`, `npm test` (**14 passed**, including the
  revision line on the result view) and `npm run build`.
- Playwright: **5 passed**, including starting an investigation from the security-fix commit.

## HNSW / ANN index — Verified (fixture and synthetic corpus; 2026-12-25)

The embedding column stays an untyped `vector`, so `hash`, `fastembed` and Ollama keep working
when dimensions differ. After evidence is embedded, Ulrich builds a partial HNSW expression
index per observed dimension (`ix_evidence_hnsw_<dim>`). Exact search remains the default
(`VECTOR_SEARCH=exact`) because HNSW is approximate and can change ranks. `VECTOR_SEARCH=hnsw`
uses the index when it exists and falls back to exact search if the index is missing or returns
too few candidates. See ADR 0009.

**Measured on this Linux host** (Python 3.12.16, embedded PostgreSQL, hash embeddings;
`scripts/evaluate_ann.py`, run `2026-12-25T21:29:30Z`):

- Fixture, 49 evidence rows: the planner did not use HNSW. Targeted hybrid recall@5 / @10 / MRR
  stayed 0.886 / 1.0 / 0.679 in both modes. Untargeted hybrid recall@5 was 0.65 (exact) and
  0.75 (`VECTOR_SEARCH=hnsw`). Targeted search p50 / p95 was 32.8 / 43.7 ms (exact) and
  30.1 / 37.3 ms (hnsw).
- Synthetic 5,000 hash-embedded rows: exact vector SQL p50 / p95 was 1.9 / 4.6 ms; HNSW was
  0.9 / 1.3 ms and the planner used `ix_evidence_hnsw_384`. Mean recall@50 versus exact was
  0.647 at `ef_search=100`.

**Tests executed on this Linux host**
- `uv run pytest -q`: **113 passed**. `tests/test_search.py` includes HNSW index creation,
  HNSW-mode search, fallback when the index is missing, and a planner check that exact queries
  do not use the HNSW index.
- `uv run ruff check app tests ../scripts`: clean.
- Frontend: `npm run lint`, `npm run typecheck`, `npm test` (**14 passed**) and `npm run build`.
- Playwright: **5 passed** against the fixture repository.

**Not verified:** HNSW on real repositories, fastembed/Ollama under `VECTOR_SEARCH=hnsw`, and
multi-repository filtered scans.

## Java, Rust, and C# language support — Verified (fixture-style repos; 2026-12-25)

`progress.md` asked to add more languages and did not name them. The README roadmap named
Java, Rust, C# and others. Those three were added through the existing Tree-sitter parser
interface: grammar wheels, extractors, `CODE_LANGUAGES`, and import resolution. Python,
JavaScript, TypeScript, TSX and Go behaviour is unchanged. File extensions for these languages
were already detected; they are now parsed for symbols and imports.

Extracted symbols:
- Java: classes, interfaces, enums, records, nested types, methods, constructors, fields.
- Rust: functions, structs, enums, traits (stored as `interface`), impl methods, type aliases,
  consts/statics, inline modules, `use` and `mod` imports.
- C#: classes, interfaces, enums, records, structs, methods, constructors, fields, properties.

Import resolution stays inside the repository:
- Java: Maven-style roots (`src/main/java`, `src/test/java`, `src`) and type or package paths.
- Rust: `crate`/`self`/`super`, `mod name;`, and `src/lib.rs` / `src/main.rs` layouts.
- C#: `using` directives mapped to a matching `.cs` file or namespace directory.

Every investigation claim still cites an evidence item. On a live three-file repository,
targeted investigations of a Java method, a Rust function and a C# method returned cited facts
and classified the undocumented reason as `unknown`.

**Tests executed on this Linux host** (Python 3.12.3, embedded PostgreSQL):
- `uv run pytest -q`: **120 passed**. `tests/test_parsing.py` covers Java, Rust and C# extraction,
  syntax-error tolerance, language detection, and import resolution. `tests/test_symbols.py`
  indexes a small Java/Rust/C# repository and checks symbols plus related files.
- `uv run ruff check app tests ../scripts`: clean.
- Frontend: `npm run lint`, `npm run typecheck`, `npm test` (**14 passed**) and `npm run build`.
- Playwright: **5 passed** against the fixture repository.
- VS Code extension: `npm test` (**13 passed**, 1 live test skipped).

**Not verified:** real-world Java/Rust/C# repositories (Maven multi-module, Cargo workspaces,
`.csproj` layouts), Kotlin/Ruby/C/C++, and VS Code extension-host tests.

## Docker Compose leftovers — Verified (2026-12-25)

Started from `cursor/more-languages-8092` (PR #10). PR #1 (`cursor/verify-docker-compose-5bfc`)
and PR #2 (`cursor/add-env-example-01bb`) are not on that branch. The frontend `chown` and
Compose `extra_hosts` from PR #1 were required to finish these checks. `.env.example` from PR #2
was not required: Compose ran with built-in defaults.

Host: Ubuntu 24.04, Docker Engine 29.1.3, Compose 2.40.3. Nested Docker needed
`iptables-legacy` ACCEPT rules on `br-+` because this VM's `FORWARD` policy is `DROP`. That is a
property of the VM, not of the Compose file.

**`/repos` indexing — passed.** After `db` and `backend` were healthy (`GET /health` 200,
`GET /ready` 200, migration `0007`):

- The host path of the fixture was refused with 403 `path_not_allowed`.
- `POST /api/repositories` with `/repos/generated/fixture` returned 201.
- Index job `succeeded`: 10 commits, 13 files, 49 evidence items, 296 ms server time.
- `GET .../file?path=src/export.py` returned the fixture source. A deterministic investigation of
  `export_notes` returned `explicitly_documented`.

The first `docker compose up` on this branch reproduced the PR #1 frontend failure:
`EACCES` writing `/app/vite.config.ts.timestamp-*.mjs`. The frontend `chown` fix is included here
because the stack is incomplete without it.

**Live Ollama from Compose — embedding call passed after two fixes.** Official
`ollama pull all-minilm` failed: the registry redirected to
`r2.cloudflarestorage.com`, which resolved to non-public `198.18.128.9`. Models were imported
from Hugging Face GGUF files (`all-minilm`, `qwen2.5-0.5b-instruct`). Host
`POST /api/embed` returned 384 dimensions.

Without `extra_hosts`, the backend resolved `host.docker.internal` to `198.18.128.6` and the
HTTP call disconnected. The Docker gateway `172.18.0.1:11434` returned `GET /api/tags` 200.
After `extra_hosts`, `host.docker.internal` is the documented path.

The backend also refused `http://host.docker.internal:11434` and `http://172.18.0.1:11434` with
`remote_ai_not_allowed`, because only loopback counted as local. `host.docker.internal` is now
treated as local.

After the rebuild:

- Frontend `GET /` returned 200.
- From the backend container, `host.docker.internal` resolved to `172.17.0.1`, `GET /api/tags`
  returned 200, and `OllamaEmbedder` produced a 384-dimension vector.
- Recreating the backend with `EMBEDDING_PROVIDER=ollama`, `EMBEDDING_MODEL=all-minilm`,
  `LLM_PROVIDER=ollama` and `LLM_MODEL=qwen2.5-0.5b-instruct`: `GET /api/system` reported
  `endpoint_is_local: true` and `leaves_machine: false`.
- Full re-index embedded 49 items with `embedding_model` `ollama:all-minilm` in 647 ms.
- Search for the export permission question returned 20 results; the top hit was commit
  `Fix authorization bypass in streaming export (#12)` with a vector signal.
- `POST /api/investigations` with `narrator=llm` returned 201 in 10,192 ms. Narrator
  `ollama:qwen2.5-0.5b-instruct`, `local: true`, 1 accepted claim. Ollama logged
  `POST /api/chat` from the backend container address `172.18.0.3`.

**GitHub Actions.** The repository had one workflow, `code-archaeologist CI`, with backend,
frontend, vscode-extension and e2e jobs, and no Docker Compose job. PR #10 runs
[51851893319](https://github.com/SungYu444/Ulrich/actions/runs/51851893319) and
[51851883312](https://github.com/SungYu444/Ulrich/actions/runs/51851883312) succeeded. A
`docker` job was added to build the images, wait for `/health` and `/ready`, serve the frontend,
and index the fixture through `/repos`. On PR #11 that job succeeded in
[51852952626](https://github.com/SungYu444/Ulrich/actions/runs/51852952626): Compose built,
`/health` and `/ready` passed, the frontend responded, and fixture indexing through `/repos`
succeeded. The same run's backend, frontend, vscode-extension and e2e jobs also succeeded.

## Docker Compose verification — Verified (2026-12-15)

Live run from `code-archaeologist/` on Ubuntu 24.04, Docker Engine 29.1.3, Compose 2.40.3.
Port 8000 was free on this host (the Windows dev host had used 8011).

```bash
docker compose config
docker compose build
docker compose up -d
```

`docker compose config` succeeded. `docker compose build` succeeded for `backend` and `frontend`.

**First `docker compose up -d`**

- `db` became healthy (`pgvector/pgvector:pg16`, `pg_isready`).
- `frontend` exited 1. Vite runs as `node` and writes `vite.config.ts.timestamp-*.mjs` beside the
  config. `COPY` leaves `/app` owned by root, so the write failed with `EACCES`.
- `backend` then exited 1 during `alembic upgrade head` with
  `psycopg.errors.ConnectionTimeout` to `db:5432`. DNS resolved (`db` → `172.18.0.2`) and the
  host could open `127.0.0.1:5432`, but container-to-container packets were dropped. This VM's
  `iptables-legacy` `FORWARD` policy is `DROP` and only accepts the default `docker0` bridge,
  while Docker 29 writes user-defined bridge rules into `iptables-nft`. That is a property of
  this VM, not of the Compose file. Verification continued after
  `iptables-legacy -I DOCKER-FORWARD -i br-+ -j ACCEPT` and the matching `-o br-+` rule.
  No repository change for that.

**Fixes**

- `frontend/Dockerfile`: `chown -R node:node /app` before `USER node`.
- `docker-compose.yml`: `extra_hosts: ["host.docker.internal:host-gateway"]` on `backend`.
  `OLLAMA_BASE_URL` defaults to `http://host.docker.internal:11434`, and that name does not
  resolve on Docker Engine for Linux (`gaierror: Name or service not known`). After the change
  it resolves to the host gateway (`172.17.0.1`). Ollama was not running, so no live LLM call
  was made.

**Second `docker compose up -d --build`, then backend recreate**

`docker compose ps`:

```text
backend   Up (healthy)   127.0.0.1:8000->8000/tcp
db        Up (healthy)   127.0.0.1:5432->5432/tcp
frontend  Up             127.0.0.1:5173->5173/tcp
```

The frontend image has no healthcheck, so Docker reports it as up rather than healthy. Vite logged
`ready in 255 ms` and served the app.

Alembic applied `0001` through `0007`, then uvicorn listened on `0.0.0.0:8000`.

```text
GET http://127.0.0.1:8000/health → 200 {"status":"ok"}
GET http://127.0.0.1:8000/ready → 200 {"status":"ready","checks":{"database":{"connected":true,"pgvector":true,"migration_revision":"0007"}}}
GET http://127.0.0.1:8000/api/system → 200 (deployment_mode local, llm provider none, embedding provider hash)
GET http://127.0.0.1:8000/api/repositories → 200 []
GET http://127.0.0.1:5173/ → 200 (Vite index.html, title "Developer Knowledge Archaeologist")
GET http://127.0.0.1:5173/health → 200 {"status":"ok"}   # Vite proxy to the backend
GET http://127.0.0.1:5173/ready → 200 migration_revision 0007
```

**Not verified on that run:** indexing a repository from the `/repos` mount, and a live Ollama
request. `.env` was omitted on that run (`env_file` is optional). Both were verified later as
described in **Docker Compose leftovers**.

## Environment template

`.env.example` is the committed template for the variables in `backend/app/config.py`, the
Compose interpolations (`POSTGRES_PASSWORD`, `REPOS_DIR`, `OLLAMA_BASE_URL`) and the Vite
dev-server variables (`VITE_BACKEND_URL`, `VITE_HOST`). Optional test overrides
(`TEST_DATABASE_URL`, `E2E_FIXTURE_REPO`, `E2E_BASE_URL`) are commented out. Secrets are
commented out. `OLLAMA_BASE_URL` is commented out so a copied `.env` does not replace Compose's
`host.docker.internal` default. `docs/setup.md` tells you to copy the template.

Checked here with Compose v2.40.3, which is the same version used for the live run above.
Docker Engine is not installed on this host, so the stack was not started. From
`code-archaeologist/`, `.env.example` was copied to `.env` and `docker compose config` succeeded.
`POSTGRES_PASSWORD` and `REPOS_DIR` were substituted, `DATABASE_URL` pointed at `db:5432` with
that password, `ALLOWED_REPO_ROOTS` stayed `/repos`, `OLLAMA_BASE_URL` stayed
`http://host.docker.internal:11434`, and the frontend service kept
`VITE_BACKEND_URL=http://backend:8000` and `VITE_HOST=0.0.0.0`. Commented secrets were absent
from the rendered backend environment. Loading the same file through `Settings` left `API_KEY`,
`GITHUB_TOKEN`, `LLM_API_KEY` and `LLM_BASE_URL` unset and kept the native Ollama default.

## Browse a file at a commit

`GET /api/repositories/{id}/file` accepts an optional `commit`. The explorer opens that revision
when the URL contains `commit`, including from a commit's changed-file list and from an
investigation excerpt. Symbols in that view are parsed from the revision. Search still uses the
indexed snapshot. HNSW indexes are built only when `VECTOR_SEARCH=hnsw`.

Checked here: backend 120 tests, frontend unit tests, and Playwright 5 passed. The explorer showed
`src/export.py` at the export commit without the later manual `check_permission` call.

## Next steps

All phases are implemented. Recommended follow-ups:
- Evaluate embedding providers and LLM narration on real repositories.
- Re-measure HNSW on large real repositories before considering it as the default.
- Add further Tree-sitter languages beyond Kotlin, Ruby, C and C++.

## Kotlin, Ruby, C, and C++ language support — Verified (fixture-style repos)

Kotlin, Ruby, C and C++ were added through the existing Tree-sitter parser interface: grammar
wheels, extractors, `CODE_LANGUAGES`, and import resolution. Earlier languages are unchanged.
`.h` files stay classified as C.

Extracted symbols:
- Kotlin: classes, interfaces, enums, objects, functions, methods, properties.
- Ruby: classes, modules (stored as `interface`), methods, singleton methods, constants.
- C: functions, structs, unions, enums, typedefs, struct fields, `#include`.
- C++: the C set plus classes, namespaces, and out-of-line method definitions.

Import resolution stays inside the repository:
- Kotlin: roots such as `src/main/kotlin` and matching `.kt` files.
- Ruby: `require` / `require_relative`, including `lib/`.
- C and C++: quoted includes relative to the including file, then `include/` and `src/`.

**Tests executed on this Linux host:** `uv run pytest -q` → **125 passed**. `ruff check` clean.
Not verified: real-world Kotlin, Ruby, C or C++ repositories.

Review fixes: one-line Kotlin class bodies are recovered from parse errors, wildcard imports keep
`.*`, C function pointers are not stored as functions, C++ destructors and operators keep their
names, and angle-bracket includes are not resolved to a local file with the same name.

## Code browser syntax highlighting

The code view highlights Python, JavaScript, TypeScript, TSX, Go, Java, Rust, C#, Kotlin, Ruby, C and C++. Tokens are
rendered as React text nodes, so repository source is never interpreted as HTML. Unknown languages
and documentation files stay plain text. Line selection and the dark instrument panel are unchanged.
Documentation wrapping now uses a fixed table layout so long lines stay inside the code pane on
narrow screens.

Checked here: `npm test` 19 passed, `oxlint`, `tsc`, `npm run build`, and Playwright 5 passed
against the fixture repository.

Note: port 8000 may be occupied on this host; manual runs used `--port 8011`.

## GitHub OAuth

Settings can connect a GitHub account through an OAuth App. The callback stores the access token
encrypted and never returns it. Sync prefers that token over `GITHUB_TOKEN`. The GitHub client
still issues only GET requests. Commit history is still read from the local Git checkout.

Checked here: `uv run pytest -q` → 128 passed, `ruff check` clean, frontend tests/lint/typecheck/build,
and the Settings page Connect GitHub button redirecting to GitHub's sign-in page.
A full GitHub login was not completed because this host has no registered OAuth App.
