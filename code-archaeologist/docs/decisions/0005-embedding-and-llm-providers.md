# ADR 0005: Pluggable embedding and LLM providers

- Status: Accepted
- Date: 2026-12-09

## Decision

Embedding providers (`EMBEDDING_PROVIDER`):

- `hash` (default): deterministic feature-hashing of word and identifier sub-tokens into a 384-dim
  vector. No downloads, fully local, lexical rather than semantic.
- `fastembed`: local ONNX model (default `BAAI/bge-small-en-v1.5`, 384-dim). Optional extra; downloads
  model weights once from Hugging Face.
- `ollama`: local Ollama server embeddings endpoint (dimension must be 384; mismatches are rejected).
- `none`: no vectors; retrieval uses FTS, keyword, and graph only.

LLM providers (`LLM_PROVIDER`): `none` (default), `ollama`, `openai_compatible`.
Non-local providers additionally require `ALLOW_CLOUD_LLM=true` **and** a per-repository
`allow_cloud_llm` flag before any repository content is sent.

## Consequences

The embedding dimension is fixed at 384 by migration; changing it requires a migration and re-embedding.
