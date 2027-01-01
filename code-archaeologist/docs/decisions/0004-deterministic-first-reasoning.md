# ADR 0004: Deterministic-first reasoning and confidence classes

- Status: Accepted
- Date: 2026-12-09

## Context

The product must never fabricate historical rationale, must work without an LLM, and must make
the difference between documented reasons and inferences visible.

## Decision

- The investigation engine builds the evidence set, the historical timeline, and the confidence
  classification **deterministically** (`backend/app/reasoning/engine.py`).
- A *rationale sentence* is a sentence containing an explicit cue phrase ("because", "so that",
  "to prevent", "instead of", "we decided", …). Sentences from evidence flagged as possible prompt
  injection are never used.
- Rationale sentences are split three ways:
  - **documented rationale**: the source is tied to the code (a commit that touched the target, a
    PR/issue/discussion *explicitly* linked to such a commit, or documentation that names the
    target symbol or one of its historical paths) **and** the sentence addresses the question. It
    addresses the question when the sentence plus its source title share topical question keywords
    (two if the question has three or more, otherwise one; stop words and words present in most
    of the evidence set are ignored), or when it names the target symbol and its source (for
    documentation: the whole document) discusses the question's topic.
  - **change rationale**: tied to the code but about another aspect of it. Shown, never promoted.
  - **possibly related rationale**: from unlinked search matches or inferred links, ranked in the
    top 10 and mentioning the target or a question identifier.
  - **untargeted search rationale** (added in Phase 10): when no file or symbol can be resolved,
    nothing can be "tied to the code". A rationale sentence from a top-5 search match is then
    counted as documented rationale with `basis: "search_match"`, but only under three
    conditions:
    - it shares at least two topical keywords with the question;
    - every identifier in the question appears verbatim in the sentence or its source title;
    - the question has at least two keywords.

    This can only yield `strongly_supported_inference`, never `explicitly_documented`, and the
    explanation labels it "found by search (not linked to specific code)".
- Classes:
  - `explicitly_documented`: documented rationale exists and a code target was resolved.
  - `strongly_supported_inference`: documented rationale exists but no code target was resolved.
  - `weak_inference`: only change rationale or possibly related rationale exists.
  - `unknown`: none of the above.
- No numeric confidence scores are produced.
- Every claim carries evidence IDs (`E1`…`En`) that are validated against the evidence set before a
  result is returned or stored. Each claim has a kind: `fact`, `inference`,
  `documented_rationale` or `unknown`.
- An optional LLM may only write the narrative. It receives evidence as JSON inside an
  `<evidence_json>` block declared as untrusted data, with flagged items withheld. Each returned
  claim must cite existing IDs; any SHA or `#N` it mentions must occur in the cited evidence; it
  must not echo injection text; and unless the class is `explicitly_documented` it must not assert
  a reason. A causal clause is rejected even if the same claim also says the reason is
  undocumented. Rejected claims are counted. If nothing survives, the deterministic explanation is
  used. The LLM never changes the classification. Generation is capped by `LLM_MAX_TOKENS`
  (default 1024) so a model that does not stop cannot run until the context window fills.

## Consequences

- Answers without an LLM are extractive (quotes plus structure) rather than fluent prose.
- Rationale detection uses cue phrases and question relevance is lexical, so a reason phrased
  unusually or with synonyms ("middleware" vs "decorator") may be classified lower than it deserves
  — a deliberately conservative failure mode. Loose lexical overlap can still promote a sentence
  that is only adjacent to the question; every such sentence is quoted with its source so the
  reader can judge.
- Verified on `pallets/itsdangerous` (see `docs/progress.md`): before the relevance gate, unrelated
  "because" sentences from large linked PRs made almost every question `explicitly_documented`;
  this is why the gate exists.
