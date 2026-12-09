# ADR 0004: Deterministic-first reasoning and confidence classes

- Status: Accepted
- Date: 2026-12-09

## Context

The product must never fabricate historical rationale, must work without an LLM, and must make
the difference between documented reasons and inferences visible.

## Decision

- The investigation engine builds the evidence set, the historical timeline, and the confidence
  classification **deterministically**:
  - `explicitly_documented`: a rationale statement exists in a source *explicitly linked* to the
    code under investigation (a commit that changed it, a PR containing such a commit, an issue
    explicitly linked to that PR, or a decision record that names the file/symbol).
  - `strongly_supported_inference`: linked history exists and describes the change, but contains
    no explicit rationale statement.
  - `weak_inference`: only unlinked/semantic matches or bare diffs exist.
  - `unknown`: no relevant historical evidence.
- No numeric confidence scores are produced.
- An optional LLM may only write the narrative. It receives evidence as quoted untrusted data,
  must answer in a JSON schema whose claims cite evidence IDs, and every cited ID is validated
  against the evidence set. Claims without valid citations are dropped and counted. The LLM
  cannot raise the deterministic classification.

## Consequences

- Answers without an LLM are extractive (quotes plus structure) rather than fluent prose.
- Rationale detection uses explicit cue phrases, so a reason phrased unusually may be classified
  as `strongly_supported_inference` instead of `explicitly_documented` — a conservative failure mode.
