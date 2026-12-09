# Security Model

## Assets

- Source code and history of indexed repositories (may be private).
- GitHub token (read-only, optional).
- LLM provider API keys (optional).
- Stored investigations.

## Trust boundaries and threats

| Boundary | Threat | Control |
|---|---|---|
| Repository content → indexer | Code execution via hooks, filters, fsmonitor, external diff, textconv, build scripts | Never check out or execute; objects read via `ls-tree`/`cat-file`; hardened Git env + `-c` overrides; `--no-ext-diff --no-textconv` (ADR 0006) |
| Repository content → indexer | Resource exhaustion (huge files, huge histories, many files, compressed bombs) | Per-file byte limit, per-repo file count and total byte limits, commit limit per run, subprocess timeouts and output caps; content read from Git objects so no archive decompression is performed |
| API client → filesystem | Path traversal / arbitrary path registration | `ALLOWED_REPO_ROOTS` allowlist; paths are resolved (`realpath`) and must remain inside an allowed root; the repo path itself must not be a symlink; must contain a Git directory |
| Repository tree → indexer | Symlink escape | Tree entries with mode `120000` (symlink) and `160000` (submodule) are never followed; repo-relative paths are validated (no `..`, no absolute, no NUL) |
| API arguments → Git | Option/argument injection | Argument arrays, `shell=False`, ref/sha validation regexes, `--end-of-options` and `--` separators |
| Repository/PR text → LLM | Prompt injection | Evidence is passed as delimited, quoted data with explicit instructions that it is untrusted; output must match a JSON schema; citation IDs validated; classification computed deterministically and cannot be raised by the LLM |
| Backend → LLM provider | Leakage of private code | `LLM_PROVIDER=none` by default; non-local providers need `ALLOW_CLOUD_LLM=true` and per-repo `allow_cloud_llm=true`; secrets redacted before sending |
| Backend → GitHub | Token leakage / write actions | Token only from environment, never returned by API or logged; client issues only `GET` requests (enforced in code and tested) |
| Backend → network | SSRF to internal/metadata endpoints | No remote cloning is supported. GitHub base URL is fixed to `https://api.github.com` unless explicitly configured; LLM base URLs are explicit configuration, not request input |
| Logs | Credential leakage | Structured logging processor redacts token/key patterns and sensitive keys |
| HTTP clients | Abuse / DoS | Request body size limit, pagination caps, optional API key (`API_KEY`) required in `shared` deployment mode; CORS restricted to configured origins |

## Deployment modes

- `local` (default): binds to `127.0.0.1`; API key optional.
- `shared`: an `API_KEY` must be configured; every `/api/*` request requires
  `Authorization: Bearer <key>`. Startup fails if `shared` mode is configured without a key.

## Data leaving the machine

| Provider | Data sent |
|---|---|
| None (default) | Nothing. All indexing, search, and explanation is local. |
| GitHub sync (opt-in per repo) | Requests to `api.github.com` for the configured owner/repo; the token if configured. No repository content is uploaded. |
| `fastembed` embeddings | Model weights downloaded once from Hugging Face; no repository content is sent. |
| `ollama` (LLM or embeddings) | Evidence text (redacted) sent to the configured Ollama URL (normally localhost). |
| `openai_compatible` LLM | Question and redacted evidence excerpts sent to the configured endpoint, only if `ALLOW_CLOUD_LLM=true` and the repository has `allow_cloud_llm=true`. |

## Retention and deletion

- `DELETE /api/repositories/{id}` removes all indexed data for the repository (cascade).
- Investigations older than `INVESTIGATION_RETENTION_DAYS` are deleted by the worker's periodic cleanup.
- Content-addressed file contents no longer referenced are garbage-collected after repository deletion.

## Secret redaction

Before content is stored in the evidence index, logged, or sent to an LLM, common secret
patterns are replaced with `[REDACTED:<type>]` (private key blocks, GitHub tokens, AWS access keys,
Slack tokens, JWTs, generic `password/secret/token = value` assignments). Raw file contents shown in
the code browser are also redacted. Redaction is best-effort and documented as such.
