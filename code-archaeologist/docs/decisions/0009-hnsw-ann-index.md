# ADR 0009: Optional HNSW index for vector search

- Status: Accepted
- Date: 2026-12-25

## Context

Vector search was an exact cosine scan of `evidence_items` for one repository (ADR 0008).
That is the right default at the evaluated scale, but it grows linearly with the number of
embedded rows. pgvector HNSW needs a fixed dimension, while the embedding column is an
untyped `vector` so `hash`, `fastembed` and Ollama models can differ in size.

HNSW is approximate. Replacing exact search by default can change ranks. On the 49-row
fixture the planner also declined to use the HNSW index.

## Decision

- Keep the untyped `vector` column.
- After embeddings are written, create one partial expression index per observed dimension:

  ```sql
  CREATE INDEX ix_evidence_hnsw_<dim>
  ON evidence_items
  USING hnsw ((embedding::vector(<dim>)) vector_cosine_ops)
  WHERE embedding IS NOT NULL AND vector_dims(embedding) = <dim>;
  ```

- `VECTOR_SEARCH=exact` remains the default. Exact queries order by the uncast column, so
  the planner does not use the HNSW expression index.
- `VECTOR_SEARCH=hnsw` orders by the matching cast, sets `hnsw.ef_search` (default 100),
  and falls back to exact search if the index is missing or returns fewer candidates than
  the exact scan would.
- Hash, fastembed and Ollama stay supported. A model switch rebuilds embeddings and then
  the index for the new dimension.

## Consequences

- Existing search results stay the same unless an operator sets `VECTOR_SEARCH=hnsw`.
- The index is created at evidence-refresh time, not by an Alembic migration, because the
  dimension is known only after embeddings exist.
- On a 5,000-row hash-embedded synthetic corpus the planner used HNSW and vector SQL was
  faster, with recall@50 versus exact of 0.647 at `ef_search=100`. See `docs/evaluation.md`.
