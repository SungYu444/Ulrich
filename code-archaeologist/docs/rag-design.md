# Retrieval and reasoning design

This is the retrieval-augmented design for answering "why does this code exist?". The guiding
rule is evidence before explanation: everything up to the final wording is deterministic and
inspectable, and an LLM is optional.

```
question + optional target (file / symbol / lines)
        │
        ▼
 resolve target ──► line history (git log -L, blame) + file lineage (renames)
        │
        ▼
 candidate generators (independent, each returns ranked evidence ids)
   fulltext · keyword · vector · target · history · links
        │
        ▼
 weighted RRF fusion ──► deterministic rerank (boosts) ──► ranked evidence with provenance
        │                                                      (POST /api/search stops here)
        ▼
 evidence set E1..En  (current code + ranked results + full target history + linked PRs/issues)
        │
        ▼
 link classification ──► rationale extraction ──► confidence class (deterministic)
        │
        ▼
 explanation: deterministic narrator (default) or LLM narrator (validated, can only rephrase)
        │
        ▼
 citation validation ──► stored result (retention applies)
```

## 1. Evidence index (`app/retrieval/evidence.py`, ADR 0008)

All searchable artifacts are projected into one table, `evidence_items`, with these source types:

- commits;
- pull requests (title and body);
- issues;
- comments (issue, review and review-comment);
- document chunks;
- symbols (signature and docstring).

Each row has:

- **Provenance:** `source_type`, `source_key`, `path`, line range, `url`, revision and
  `occurred_at`.
- **Body:** the redacted body.
- **Search columns:** a `tsvector`, plus an optional untyped `vector` with the embedding model name.

The index is rebuilt idempotently after indexing and after GitHub sync. A row keeps its embedding
when its embedding input is unchanged, so incremental runs only embed new or changed items.

Document chunks come from structure-aware chunking (`app/documents/chunking.py`). Markdown is
split at headings and keeps the heading path, so a chunk is titled, for example, "ADR 0002: … >
Decision". A section is split only when it exceeds 2,400 characters, and then only at paragraph
boundaries outside fenced code blocks. Every chunk stores the document path, commit, line range
and content hash.

## 2. Embeddings (`app/retrieval/embeddings.py`, ADR 0005)

| Provider | Nature | Data egress |
|---|---|---|
| `hash` (default) | Deterministic feature hashing of words, identifier sub-words (snake_case and camelCase split) and bigrams into 384 dimensions. **Lexical, not semantic.** It exists so the vector path works offline with no downloads. | none |
| `fastembed` | Local ONNX model (`BAAI/bge-small-en-v1.5`). Optional semantic upgrade; see `docs/evaluation.md`. | model download only |
| `ollama` | Local `/api/embed`; a non-loopback URL needs `ALLOW_CLOUD_LLM`. Set `EMBEDDING_MODEL` to an Ollama embedding model such as `all-minilm`. | to the Ollama host |
| `none` | Disables the vector generator. | none |

Exact cosine search is the default (`VECTOR_SEARCH=exact`) and is restricted to rows embedded
by the active model. After embeddings are written, Ulrich also builds an optional HNSW
expression index per observed dimension (`ix_evidence_hnsw_<dim>`). Set `VECTOR_SEARCH=hnsw`
to use that index. If the index is missing, search falls back to the exact scan. See ADR 0009
and `docs/evaluation.md`.

## 3. Candidate generators and fusion (`app/retrieval/search.py`, ADR 0003)

| Generator | Weight | What it finds |
|---|---|---|
| `fulltext` | 1.0 | Postgres FTS. OR-ed terms in the `english` and `simple` configurations, ranked by `ts_rank_cd`. |
| `keyword` | 1.0 | Escaped `ILIKE` on identifier-shaped tokens from the query, plus the requested symbol. |
| `vector` | 0.7 | Cosine distance (pgvector). Exact by default; optional HNSW. |
| `target` | 1.2 | Evidence for the resolved symbol and its file, including earlier paths of renamed files. |
| `history` | 1.5 | Commits from the target's line-range or path history. |
| `links` | 1.5 | PRs containing those commits, issues linked to them, and their comments. Explicit links rank before inferred ones. |

Each generator returns at most 50 candidates. They are fused with **weighted Reciprocal Rank
Fusion** (Cormack et al., 2009), `fused = Σ w_g / (60 + rank_g)`. RRF uses ranks only, so the
incomparable scores (ts_rank, cosine distance, graph order) never need normalising.

**Rerank.** This is a separate, deterministic stage over the top 150:
`score = fused × (1 + Σ boosts)`. The boosts are:

| Boost | Value |
|---|---|
| `exact_symbol` | 0.5 |
| `path_match` | 0.3 |
| `explicit_link` | 0.5 |
| `historical_proximity` (within 30 days of a target-history commit) | 0.2 |

Every result exposes `signals` (its rank in each generator), `boosts` and `relations`, so each
ranking decision can be explained and is unit-tested (`tests/test_search.py`).

## 4. Investigation (`app/reasoning/engine.py`, ADR 0004)

1. **Target.** Use the given file, symbol and lines. Otherwise infer a symbol from identifiers in
   the question (this is reported in `warnings`). An optional `commit` or `branch` selects the
   revision: code and history are read there, and evidence from later commits is omitted. A commit
   with no file or symbol is itself the subject. With neither field, the indexed snapshot is used.
2. **Evidence set.** It combines:
   - the current code excerpt (`E1`);
   - the search results in fused order;
   - the target's full history (up to 15 commits);
   - the PRs and issues linked to those commits.

   Each item gets a `link_class`:

   | `link_class` | Meaning |
   |---|---|
   | `current_code` | The current code excerpt. |
   | `target_history` | A commit that changed the target. |
   | `target_symbol` | The resolved symbol itself. |
   | `explicit_link` | A PR or issue linked in a way GitHub reports or recognises (the PR commits API, the PR's `merge_commit_sha`, or a closing keyword such as `Fixes #11`), and comments in those threads. |
   | `inferred_link` | A PR or issue linked only by a text heuristic: `Merge pull request #N`, a squash-title `(#N)`, or a bare `#N` mention. |
   | `documentation_mentions_target` | A document that names the target symbol or one of its historical paths. |
   | `search_match` | Found by search only. |

3. **Injection filtering.** Text that addresses an AI system is flagged
   (`possible_prompt_injection`) and excluded from rationale extraction, and a warning is added.
   Examples are "ignore previous instructions", "you are now", and `</system>` tags. All
   repository and GitHub text is treated as data, never as instructions.
4. **Rationale extraction.** Rationale is extracted, never generated. A sentence is a candidate
   only if it contains an explicit reason cue: "because", "so that", "to prevent", "instead of",
   "we decided", "trade-off", and similar. Candidates are then sorted into:
   - **documented rationale**: tied to the code (`target_history`, `explicit_link`,
     `documentation_mentions_target`) *and* addressing the question, by topical keyword overlap
     between the question and the sentence plus its source title;
   - **change rationale**: tied to the code but about another aspect. Shown, never promoted;
   - **possibly related rationale**: from search matches or inferred links that mention the
     target or a question identifier;
   - **untargeted search rationale**: when no target resolves, a sentence from a top-5 search
     match with at least 2 keyword hits that contains every identifier in the question verbatim.
     It can only reach `strongly_supported_inference`.
5. **Confidence.** This is a class, never a number:
   - `explicitly_documented`: documented rationale plus a resolved target;
   - `strongly_supported_inference`: documented rationale without a target;
   - `weak_inference`: only change or possibly related rationale;
   - `unknown`: none of the above.
6. **Explanation.** Each claim has a kind: `fact`, `inference`, `documented_rationale` or
   `unknown`. Every claim cites evidence IDs. When the class is not `explicitly_documented`, the
   explanation explicitly states that the reason is not documented.
7. **Unknowns.** These are listed explicitly. Examples: GitHub not configured or not synced, no
   history found, and no source stating the reason.
8. **Citation validation.** Every citation must reference an ID in the evidence set, and every
   non-`unknown` claim must cite something. Otherwise the result is rejected and never stored.

### Optional LLM narration

The LLM receives the question, the deterministic classification and the evidence as JSON inside an
`<evidence_json>` block that is declared untrusted. Flagged items are withheld. Its output must be
JSON claims, and each claim is checked:

- it cites existing IDs;
- every SHA or `#N` it mentions appears in the cited evidence;
- it contains no injection text;
- it does not assert a reason unless the class is `explicitly_documented`. A causal clause
  (`because`, `so that`, `chosen`, …) is rejected even if the same claim also says the reason
  is undocumented. A claim whose only cue is "the reason is undocumented" may pass.

Rejected claims are counted. If nothing survives, the deterministic explanation is returned. The
LLM can never change the classification, the evidence or the unknowns. Generation is capped by
`LLM_MAX_TOKENS`. Cloud endpoints need three opt-ins (see `security-model.md`). On the fixture,
local 1B-class models were slower than the deterministic narrator and sometimes accepted claims
that the cited source did not support; the deterministic narrator remains the default. See
`docs/evaluation.md`.

## 5. Evaluation

`docs/evaluation.md` has definitions and measured results over 22 labelled questions on the
deterministic fixture. The latest run:

| Metric | Value |
|---|---|
| recall@10 | 1.0 |
| MRR | 0.679 |
| citation validity | 1.0 |
| rationale citation precision | 1.0 |
| unsupported claim rate | 0.0 |
| confidence accuracy | 1.0 |

## 6. Known weaknesses

- Relevance and rationale detection are lexical. A reason phrased with synonyms ("decorator"
  where the question says "middleware") can be classified lower than it deserves. This is a
  deliberate, conservative failure mode.
- Hash embeddings add lexical recall, not semantics. On the fixture, fastembed and Ollama
  (`all-minilm`) improve untargeted paraphrase retrieval; targeted recall@10 stays 1.0 with hash.
  Hash remains the default. See `docs/evaluation.md`.
- Historical-proximity boosts can lift unrelated PRs that are close in time, such as dependency
  bumps.
- Quality was measured only on a small synthetic fixture. Real repositories were measured for
  indexing and latency, not answer quality.
