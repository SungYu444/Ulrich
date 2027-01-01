# Architecture

Developer Knowledge Archaeologist explains *why* code exists by assembling evidence from Git
history, GitHub discussions, and repository documentation, and only then (optionally) asking a
language model to narrate that evidence.

## Context

```
 Browser (React SPA) ──HTTP/JSON──▶ FastAPI (backend/app)
 VS Code extension (optional) ─┘          │
                                          ├── worker loop (thread or separate process)
                                          ▼
                              PostgreSQL 16 + pgvector
                                          ▲
 Local Git repository (read-only, object DB only) ── git CLI (hardened)
 GitHub REST API (optional, read-only)    ── httpx
 Ollama / OpenAI-compatible (optional)    ── httpx
```

## Components (backend/app)

| # | Component | Module | Responsibility |
|---|---|---|---|
| 1 | Repository ingestion | `ingestion/`, `jobs.py`, `worker.py` | Register repos (path allowlist), durable job queue, full and incremental indexing |
| 2 | Source parsing | `parsing/` | Tree-sitter extraction per language (Python, TypeScript/TSX, JavaScript, Go, Java, Rust, C#, Kotlin, Ruby, C, C++); symbols, imports |
| 3 | Git history | `gitops/`, `ingestion/history_queries.py` | Safe Git wrapper, log/name-status/numstat parsing, ls-tree, cat-file, blame, `log -L` |
| 4 | GitHub metadata | `github/` | Read-only REST client (pagination, rate limits), incremental sync, link extraction |
| 5 | Documents | `documents/` | Structure-aware chunking of Markdown/ADR/text with provenance |
| 6 | Search & retrieval | `retrieval/` | Evidence index (`evidence.py`), embedding providers (`embeddings.py`), candidate generators, RRF fusion, reranking (`search.py`) |
| 7 | Evidence relationships | `analysis/relationships.py`, `retrieval/search.py` | Symbol lookup, symbol history candidates, related files; file/symbol → commits → PRs → issues expansion with link classes |
| 8 | Explanation | `reasoning/engine.py`, `llm/providers.py` | Investigation workflow, rationale detection, classification, optional LLM narration, citation validation |
| 9 | Web API | `api/` | FastAPI routers, Pydantic schemas, error handling, auth, limits |
| 10 | Frontend | `frontend/` | React + Tailwind SPA |
| — | VS Code extension | `vscode-extension/` | Thin client: posts the selection to `/api/investigations`, renders the result in a webview, opens citations in the web UI |

Cross-cutting: `config.py` (pydantic-settings), `logging_setup.py` (structured JSON logs with
recursive secret redaction), `security/` (path validation, redaction), `middleware.py` (request
IDs, body size limit, API key), `maintenance.py` (retention, content GC), `db/` (SQLAlchemy models,
sessions) and `RedactingJSONResponse` in `main.py` (every API payload passes redaction).

The ingestion pipeline depends only on the embedding provider interface (optional) and never on
the LLM provider. Embeddings can be (re)computed independently of ingestion.

## Data model (summary)

- `repositories` — name, canonical local path, default branch, optional GitHub owner/name, flags.
- `jobs` — durable queue (kind, status, progress JSON, error, heartbeat, attempts).
- `commits` — sha, parents[], author/committer, timestamps, message, `is_merge`.
- `commit_files` — per-commit change type (A/M/D/R/C/T), old path, additions/deletions. For merge
  commits the diff is against the first parent (`--diff-merges=first-parent`); parents are all stored.
- `index_states` — per repository+branch last indexed commit (incremental indexing).
- `file_contents` — content-addressed (SHA-256) text storage; deduplicated across files/revisions.
- `files` — current snapshot per repository: path, language, content hash, lineage id, parse status,
  `deleted_at` for removed files.
- `file_lineages` — identity of a file across renames (a rename keeps the lineage id).
- `symbols` — kind, name, qualified name, line ranges, signature, `stable_key`
  (`lineage_id + kind + qualified_name`), body hash.
- `file_imports` — raw import, resolved target file (if resolvable inside the repo).
- `pull_requests`, `issues`, `gh_comments`, `pr_commits`, `pr_issue_links`, `github_sync_states`.
- `doc_chunks` — path, commit, title, heading path, line range, content hash, content.
- `evidence_items` — unified search projection of commits, PRs, issues, comments, doc chunks,
  symbols with `tsvector` and an untyped `vector`. Optional HNSW indexes are created per
  embedding dimension after evidence is embedded (ADR 0009).
- `investigations` — stored questions and structured results (subject to retention).

## Key flows

**Indexing** (`POST /api/repositories/{id}/index` → job): resolve the branch head. If a
previously indexed commit still exists, list new commits with `git log <head> ^<indexed heads>`
and changed paths with `git diff-tree -M <previous snapshot> <head>`; otherwise do a full scan.
Then insert commits and per-commit changes (idempotent), apply renames to lineages, mark
deletions, and read changed blobs with `git cat-file --batch` (size limits, binary detection).
Next, parse code and chunk docs, update the evidence index and embeddings, and store the new
index state.

**Search** (`POST /api/search`): candidate generators (FTS, keyword, vector, graph) → weighted
RRF → rerank → items with provenance and per-source ranks. Vector candidates use an exact
cosine scan by default; `VECTOR_SEARCH=hnsw` uses the optional HNSW index (ADR 0009).

**Investigation** (`POST /api/investigations`): resolve subject (symbol / file / line range, or a
commit) and optional revision (`commit` SHA or `branch` tip) → blame + `log -L` (line history) and
file-lineage commits at that revision → PRs and issues via explicit links → docs mentioning the
subject + search results → evidence set `E1..En` → rationale detection → deterministic
classification → optional LLM narration with citation validation → stored result. When no commit
or branch is given, the investigation uses the indexed snapshot, as before.

See `docs/rag-design.md` for retrieval and reasoning details and `docs/security-model.md` for
the threat model.
