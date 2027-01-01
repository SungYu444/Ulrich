# ADR 0008: Unified, incrementally refreshed evidence index

- Status: Accepted
- Date: 2026-12-09

## Context

Retrieval needs one ranked list across heterogeneous sources: commits, PRs, issues, comments, doc
chunks and symbols. Each source keeps its own normalised table. Re-embedding everything on each
index run would waste time and would be expensive with a non-local embedder.

## Decision

- `evidence_items` stores one row per source, keyed by `(repository_id, source_type, source_key)`.
  - Each row holds the redacted title and body, provenance (path, lines, URL, timestamp,
    `meta`), a generated weighted `tsvector`, and a nullable `vector` with an `embedding_model`.
- `refresh_evidence()` rebuilds the rows from source tables after every index run and every
  GitHub sync.
  - It is an upsert that writes only when a field changed.
  - The embedding is kept when `content_hash` (title and body) is unchanged; otherwise it is
    reset to NULL.
  - Stale rows are deleted.
- `embed_pending()` embeds rows whose embedding is NULL or came from a different model.
  - Embedding failures are reported in the job stats and do not fail the job; lexical retrieval
    still works.
- The default embedder is `HashEmbedder` (`hash-v1-384`): deterministic, local, dependency-free
  feature hashing. It is lexical, not semantic.
  - `fastembed` (local ONNX) and `ollama` are optional.
  - Ollama is refused at a non-loopback URL unless `ALLOW_CLOUD_LLM=true`.
- The vector column has no fixed dimension, so models can be switched. Exact search remains
  the default. An optional HNSW expression index per observed dimension is described in
  ADR 0009.

## Consequences

- Re-indexing an unchanged repository upserts and embeds nothing. This is verified in
  `test_evidence_refresh_is_incremental`.
- The refresh still reads every source row (O(repo)). This took about 3.2 s for 1,901 items on
  itsdangerous and is acceptable for an MVP.
- An approximate-nearest-neighbour index needs a fixed dimension. ADR 0009 adds an optional
  per-dimension HNSW index without fixing the column type.
