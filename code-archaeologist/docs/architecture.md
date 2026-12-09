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
| 1 | Repository ingestion | `ingestion/` | Register repos (path allowlist), job orchestration, full and incremental indexing |
| 2 | Source parsing | `parsing/` | Tree-sitter parsers per language behind a `LanguageParser` protocol; symbols, imports |
| 3 | Git history | `gitops/` | Safe Git wrapper, log/name-status/numstat parsing, ls-tree, cat-file, blame, `log -L` |
| 4 | GitHub metadata | `github/` | Read-only REST client (pagination, rate limits), incremental sync, link extraction |
| 5 | Documents | `documents/` | Structure-aware chunking of Markdown/ADR/text with provenance |
| 6 | Search & retrieval | `retrieval/` | Evidence index, candidate generators, RRF fusion, reranking |
| 7 | Evidence relationships | `retrieval/graph.py` | File/symbol → commits → PRs → issues expansion with link types |
| 8 | Explanation | `reasoning/` | Investigation workflow, rationale detection, classification, LLM narration, citation validation |
| 9 | Web API | `api/` | FastAPI routers, Pydantic schemas, error handling, auth, limits |
| 10 | Frontend | `frontend/` | React + Tailwind SPA |

Cross-cutting: `config.py` (pydantic-settings), `logging.py` (structured JSON logs with secret
redaction), `security/` (path validation, redaction), `db/` (SQLAlchemy models, sessions).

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
  symbols with `tsvector` and `vector(384)`.
- `investigations` — stored questions and structured results (subject to retention).

## Key flows

**Indexing** (`POST /api/repositories/{id}/index` → job): resolve branch head → if a previous
indexed commit exists and is an ancestor, list `old..new` commits and changed paths only;
otherwise full scan → insert commits and per-commit changes → apply renames to lineages → mark
deletions → read changed blobs with `git cat-file --batch` (size limits, binary detection) →
parse code / chunk docs → update evidence index and embeddings → store new index state.

**Search** (`POST /api/search`): candidate generators (FTS, keyword, vector, graph) → weighted
RRF → rerank → items with provenance and per-source ranks.

**Investigation** (`POST /api/investigations`): resolve subject (symbol / file / line range) →
blame + `log -L` (line history) and file-lineage commits → PRs and issues via explicit links →
docs mentioning the subject + search results → evidence set `E1..En` → rationale detection →
deterministic classification → optional LLM narration with citation validation → stored result.

See `docs/rag-design.md` for retrieval and reasoning details and `docs/security-model.md` for
the threat model.
