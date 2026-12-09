# ADR 0003: Hybrid retrieval with reciprocal rank fusion

- Status: Accepted
- Date: 2026-12-09

## Context

Questions about *why* code exists depend on exact identifiers (symbol names, paths, issue
numbers) and on relationships (commit touched file, PR contains commit), not only semantics.

## Decision

All searchable artifacts (commits, PRs, issues, comments, document chunks, symbols) are
projected into one `evidence_items` table with a `tsvector`, an optional `vector` embedding, and
provenance columns. Retrieval runs independent candidate generators:

1. PostgreSQL full-text (`websearch_to_tsquery`, `ts_rank_cd`)
2. Keyword/identifier match (case-insensitive match on titles, paths, symbol names)
3. Vector similarity (pgvector cosine), if embeddings exist
4. Graph expansion from the requested file/symbol: commits that touched it, PRs containing
   those commits, issues linked to those PRs, docs mentioning the symbol or path

Candidate lists are fused with weighted Reciprocal Rank Fusion, `score = Σ w_s / (k + rank_s)`,
`k = 60`. A deterministic reranker then applies documented boosts (exact symbol match, path match,
explicit relationship, rationale language) and the final order is returned with per-source ranks
so ranking is explainable and testable.

## Consequences

- Works with no embeddings at all; vectors only add recall.
- Weights are configuration, covered by ranking tests on the fixture repository.
