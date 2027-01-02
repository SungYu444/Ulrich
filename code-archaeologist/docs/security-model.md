# Security Model

## Assets

- Source code and history of indexed repositories (may be private).
- GitHub token (read-only, optional) and the GitHub OAuth token stored for a connected account.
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
| Backend → GitHub | Token leakage / write actions | `GITHUB_TOKEN` stays in the environment. An OAuth token is stored encrypted and never returned by the API or logged. The GitHub client issues only `GET` requests (enforced in code and tested). OAuth uses a one-time `state` value. |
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
| `ollama` (LLM or embeddings) | Evidence text (redacted) sent to the configured Ollama URL (localhost, or `host.docker.internal` from Compose). |
| `openai_compatible` LLM | Question and redacted evidence excerpts sent to the configured endpoint, only if `ALLOW_CLOUD_LLM=true` and the repository has `allow_cloud_llm=true`. |
| VS Code extension | Repository id, relative path, line range and question are sent to the configured backend URL. No file content is sent. Links open only for the web UI origin or `https://github.com`. The API key is kept in VS Code SecretStorage. |

## Retention and deletion

- `DELETE /api/repositories/{id}` removes all indexed data for the repository (cascade).
- Investigations older than `INVESTIGATION_RETENTION_DAYS` are deleted by the worker's periodic cleanup.
- Content-addressed file contents no longer referenced are garbage-collected after repository deletion.

## Secret redaction

Before content is stored in the evidence index, logged, or sent to an LLM, common secret
patterns are replaced with `[REDACTED:<type>]` (private key blocks, GitHub tokens, AWS access keys,
Slack tokens, JWTs, generic `password/secret/token = value` assignments). Raw file contents shown in
the code browser are also redacted. Redaction is best-effort and documented as such.

Since Phase 11, redaction is also enforced at two choke points:

- **API responses:** the application's default response class (`RedactingJSONResponse` in
  `app/main.py`) runs `redact_tree` over every string in every JSON payload. Covered routes
  include commit lists, symbol signatures and docstrings, document titles and chunks, search
  results, and investigations. Multi-line matches such as private keys keep their line breaks, so
  line numbers in the code browser stay correct.
- **Logs:** the structlog processor redacts sensitive keys and secret patterns at any nesting
  depth (dicts and lists), and in stdlib log messages.

Stored raw Git metadata (for example commit messages in the `commits` table) is not rewritten. A
database dump therefore still contains secrets that were committed to the repository; protect the
database the way you protect the repository itself.

## Verification (Phase 11)

`backend/tests/test_security.py`:

| Test | What it proves |
|---|---|
| `test_planted_secret_never_appears_in_any_api_response` | It plants a GitHub-format token in code (default argument, docstring, comment), a Markdown doc (heading and body) and a commit message. It then sweeps every GET endpoint, search and an investigation, and the token never appears, while redaction markers do. Before the fix, this test found real leaks in 14 responses. |
| `test_repository_deletion_removes_every_indexed_row` | After `DELETE`, no row with that `repository_id` is left in any table. No orphaned `file_contents` remain, and the working copy is untouched. |
| `test_investigation_retention` | Retention of `0` deletes nothing. Retention of 30 days deletes only the investigation that was backdated by 40 days. |
| `test_logs_redact_secrets_in_messages_fields_and_nested_values` | Tokens in log messages, fields and nested dicts or lists are redacted. Before the fix, nested values leaked. |

Other existing tests cover the request size limit (413), the API key in `shared` mode, path
allowlisting and traversal, symlink rejection, Git hook non-execution, the GitHub client being
GET-only, and the cloud-LLM authorization gate. See `docs/progress.md` for the test inventory.
