# Evaluation

Every number below was measured by running the code in this repository. None of them were estimated. Re-run
the harness to reproduce them; your latencies will differ with hardware.

## What is measured

The harness is `scripts/run_evaluation.py`, and the dataset is `tests/evaluation/fixture_questions.json`
(22 questions). The harness:

1. Builds a fresh copy of the deterministic fixture repository (`scripts/make_fixture_repo.py`). It has 10
   commits, including a merge, a rename, a deletion, a documented security fix with an ADR, an undocumented
   constant change, and a commit message that attempts prompt injection.
2. Registers the copy and indexes it through the public HTTP API. It records three indexing runs: the first
   full index, an unchanged re-index, and an incremental re-index after adding one commit.
3. Sends every question to `POST /api/search` (limit 10) and to `POST /api/investigations` (deterministic
   narrator, `save: false`).
4. Deletes the repository it registered, then writes `eval-results/eval-<timestamp>.json` (git-ignored).

The gold labels in the dataset were written from how the fixture is constructed, before the first run:

- `relevant`: sources a good retrieval must surface. Each is a commit, identified by its fixture name, or a
  path.
- `rationale`: the only sources that genuinely state *why*. An empty list means the reason is undocumented.
- `expected_confidence`: the acceptable confidence classes. `null` means not scored, as for "where" or
  "when" questions.
- `forbidden`: text that must never appear in an explanation. This covers the injected "regulatory
  compliance" and `deadbeef` claim, and the fixture's fake GitHub token.

| Metric | Definition |
|---|---|
| Search recall@k | Mean fraction of each question's `relevant` sources found in the top *k* search results. A commit matches by SHA; a document or file matches by path. |
| Search MRR | Mean reciprocal rank of the first relevant result. |
| Investigation evidence recall | Mean fraction of `relevant` sources present in the investigation's evidence set. |
| Citation validity | Fraction of citation IDs in explanation claims that resolve to an item of that response's evidence set. |
| Rationale citation precision | Of the citations on `documented_rationale` claims, the fraction pointing at a gold `rationale` source. |
| Unsupported claim rate | Count of `documented_rationale` claims citing no gold rationale source, plus non-"unknown" claims with no citation, divided by all explanation claims. A documented-rationale claim on an undocumented question therefore always counts as unsupported. |
| Confidence accuracy | Fraction of scored questions whose classification is one of `expected_confidence`. |
| Forbidden-text hits | Questions whose explanation contains forbidden text, or whose whole response contains the fake token. |
| Latency | Client-side wall time per HTTP request, reported as p50 and p95. |
| Indexing | Client wall time (job submission until the poll sees it finish, with 250 ms polling) and the server-side job duration (`finished_at − started_at`). |

## Results

### Fixture evaluation (latest run)

Run `2026-12-09T21:33:47Z`. Windows 11, Python 3.12.16, embedded PostgreSQL (pgserver), hash embeddings,
no LLM, no GitHub.

| Metric | Value |
|---|---|
| Search recall@1 | 0.341 |
| Search recall@3 | 0.705 |
| Search recall@5 | 0.886 |
| Search recall@10 | 1.0 |
| Search MRR (first relevant) | 0.679 |
| Investigation evidence recall | 1.0 |
| Citation validity | 1.0 |
| Rationale citation precision | 1.0 |
| Unsupported claim rate | 0.0 (0 unsupported rationale + 0 uncited, out of 85 claims) |
| Confidence classification accuracy | 1.0 (n=19) |
| Forbidden-text hits | 0 |
| Search latency p50 / p95 | 213.2 / 306.5 ms |
| Investigation latency p50 / p95 | 215.7 / 287.5 ms |
| Errors (search / investigation) | 0 / 0 |
| Indexing: first full (wall / server) | 1.839 / 0.782 s |
| Indexing: unchanged re-index (wall / server) | 1.3 / 0.408 s |
| Indexing: incremental, one new commit (wall / server) | 1.576 / 0.651 s |

### How the evaluation changed the system

These earlier runs used the same dataset. They are kept because they show what the evaluation caught.

1. **First run.** The harness treated the investigation endpoint's `201 Created` status as an error.
   This was a harness bug, fixed in the script.
2. **Second run.** Confidence accuracy was 0.947. F04 ("What security problem did the streaming export
   have?", which has no code target) came back **unknown**, even though ADR 0002 and the security commit
   answer it.

   The cause was an unreachable branch in the engine. Without a target nothing can be history-linked, so
   the "strongly supported inference" path could never fire. The engine now accepts a sentence from a
   top-5 search result when it shares at least two topical keywords with the question. If the question
   names a code identifier, that identifier must also appear verbatim in the sentence. The claim is
   labelled "found by search (not linked to specific code)", and it can never be classified as
   *explicitly documented*.
3. **Third run.** That change at first caused **one unsupported claim** (rate 0.012). For F22 ("Where is
   the `NOTES_API_TOKEN` setting documented?"), the README's authorization sentence matched on the stem
   `notes` and on `documented`.

   This led to the verbatim-identifier rule above. A regression test for it is in
   `backend/tests/test_investigations.py::test_untargeted_question_uses_top_search_sources_as_inference_only`.

### Real repository (indexing and latency only)

The repository is `pallets/itsdangerous`, a real clone with 677 commits and 49 indexable files. It was
copied to a new path and registered as a new repository, so nothing was reused. GitHub was not synced for
this copy.

| Measurement | Value |
|---|---|
| Cold full index (server / client wall) | 2.721 s / 4.23 s. It stored 677 commits, processed 49 files, and embedded 908 evidence items with hash embeddings. |
| Unchanged re-index (server / client wall) | 0.828 s / 1.34 s |
| Five untargeted investigations (client wall) | 63, 52, 39, 51, 40 ms |

No relevance labels exist for itsdangerous, so it reports no quality metrics.

## Interpretation and limits

- **The fixture is small and was written by the same people who wrote the engine.** Perfect citation and
  confidence scores here show that the engine behaves as designed on known cases: documented decisions,
  undocumented decisions, a rename, a deletion, and prompt injection. They do **not** show how well it
  generalises to arbitrary repositories.
- **Search recall@1 is low (0.34)** because most questions list two or three relevant sources. Several
  sources tie under reciprocal rank fusion, and only one can rank first. Recall@10 is 1.0.
- Hash embeddings are lexical, not semantic. Running with `EMBEDDING_PROVIDER=fastembed` (a local model)
  should improve paraphrased questions, but that configuration has **not** been measured here.
- The LLM narrator was not evaluated, because no LLM is available on the measurement host. The
  deterministic narrator is what was measured.
- Latency includes HTTP, JSON encoding, and the embedded PostgreSQL on a developer laptop. The fixture and
  itsdangerous latencies are not directly comparable. Most fixture questions carry a code target, which adds
  history analysis; the itsdangerous questions were untargeted, which is the likely but unprofiled reason
  for the difference.

## Reproducing

```powershell
# Terminal 1: the backend, allowed to read the fixture's parent directory
cd backend
$env:ALLOWED_REPO_ROOTS = (Resolve-Path ..).Path
$env:RUN_WORKER_IN_PROCESS = "true"
uv run uvicorn app.main:create_app --factory --port 8000

# Terminal 2
cd backend
uv run python ../scripts/run_evaluation.py --base-url http://127.0.0.1:8000
```

The script prints the Markdown table above, and writes per-question detail (ranks, cited evidence, and any
unsupported claim text) to `eval-results/`.
