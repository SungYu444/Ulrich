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

1. `fulltext`: PostgreSQL full-text. Query terms are OR-ed `to_tsquery` in both the `english`
   and `simple` configurations, ranked by `ts_rank_cd(..., 32)`. OR is used rather than
   `websearch_to_tsquery` (AND), because natural-language questions rarely share every word with
   the evidence.
2. `keyword`: identifier match (`ILIKE`, escaped) for identifier-shaped tokens in the query
   (snake_case, UPPER_SNAKE, camelCase, dotted) plus the requested symbol.
3. `vector`: pgvector cosine distance, restricted to rows embedded by the active model.
4. `target`: evidence for the resolved symbol and for paths matching the target (including
   earlier names of renamed files).
5. `history`: commits from line-range or path history of the target.
6. `links`: PRs containing those commits, issues linked to those commits or PRs, and comments.
   Explicit links rank before inferred ones.

Candidate lists are fused with weighted Reciprocal Rank Fusion, `score = Σ w_s / (k + rank_s)`,
`k = 60`. The weights are fulltext 1.0, keyword 1.0, vector 0.7, target 1.2, history 1.5 and
links 1.5. A separate deterministic rerank over the top 150 computes `rrf × (1 + Σ boosts)` with:

| Boost | Value |
|---|---|
| `exact_symbol` | 0.5 |
| `path_match` | 0.3 |
| `explicit_link` | 0.5 |
| `historical_proximity` (within 30 days of a target-history commit) | 0.2 |

Every result exposes its generator ranks (`signals`), `boosts` and `relations`, so the ranking can
be explained and tested.

## Consequences

- Works with no embeddings at all; vectors only add recall.
- Weights are module constants in `app/retrieval/search.py`, covered by ranking tests on the
  fixture repository (`tests/test_search.py`).
- Recency-adjacent noise is possible: for example, dependency-bump PRs near a target commit can
  receive the proximity boost.
