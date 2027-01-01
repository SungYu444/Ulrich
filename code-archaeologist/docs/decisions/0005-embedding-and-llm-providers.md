# ADR 0005: Pluggable embedding and LLM providers

- Status: Accepted
- Date: 2026-12-09

## Decision

Embedding providers (`EMBEDDING_PROVIDER`):

- `hash` (default): deterministic feature-hashing of word and identifier sub-tokens into a 384-dim
  vector. No downloads, fully local, lexical rather than semantic.
- `fastembed`: local ONNX model (default `BAAI/bge-small-en-v1.5`, 384-dim). Optional extra; downloads
  model weights once from Hugging Face.
- `ollama`: local Ollama server embeddings endpoint. `EMBEDDING_MODEL` must be an Ollama model name
  (for example `all-minilm`, 384-d). The fastembed default id is not valid for Ollama.
- `none`: no vectors; retrieval uses FTS, keyword, and graph only.

LLM providers (`LLM_PROVIDER`): `none` (default), `ollama`, `openai_compatible`.
Non-local providers additionally require `ALLOW_CLOUD_LLM=true` **and** a per-repository
`allow_cloud_llm` flag before any repository content is sent. Generation is capped by
`LLM_MAX_TOKENS` (default 1024).

## Consequences

The hash and default fastembed models are 384-dimensional. The vector column itself has no fixed
dimension (ADR 0008). After the 2026-12-25 fixture comparison, `hash` remains the default: targeted
recall@10 was already 1.0, and hash needs no download. After the same day's narration comparison,
the deterministic narrator remains the default. See `docs/evaluation.md`.
