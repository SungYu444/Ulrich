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

LLM narration is measured separately by `scripts/evaluate_narration.py`; see **LLM narration evaluation**.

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
- Hash embeddings are lexical, not semantic. A later comparison of hash, fastembed and Ollama is in
  **Embedding provider comparison** below.
- The LLM narrator was not evaluated in the original fixture run. A later comparison is in
  **LLM narration evaluation** below. The deterministic narrator remains the default.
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

# Embedding-provider comparison. Set EMBEDDING_PROVIDER (and EMBEDDING_MODEL for Ollama)
# on the backend and in this shell, and point DATABASE_URL at the same database.
uv run python ../scripts/evaluate_embeddings.py --base-url http://127.0.0.1:8000

# LLM narration comparison. The backend must have LLM_PROVIDER and LLM_MODEL set.
uv run python ../scripts/evaluate_narration.py --base-url http://127.0.0.1:8000
```

The script prints the Markdown table above, and writes per-question detail (ranks, cited evidence, and any
unsupported claim text) to `eval-results/`.

## Embedding provider comparison

Measured on 2026-12-25 on Linux 6.12, Python 3.12.16, embedded PostgreSQL, CPU only. Hash stayed the
default. fastembed used `BAAI/bge-small-en-v1.5`. Ollama used `all-minilm` (384 dimensions). The
Ollama library pull failed in this environment (`ollama pull` redirected to a non-public CDN address),
so the MiniLM weights were imported from a Hugging Face GGUF (`all-MiniLM-L6-v2-Q4_K_M`, 21 MB) with
`ollama create`. Official `all-minilm` / `nomic-embed-text` pulls were not measured.

The comparison uses two query sets on the same fixture:

- The existing 22 targeted questions (`scripts/run_evaluation.py`).
- Ten untargeted queries in `tests/evaluation/embedding_queries.json`: four lexical queries that share
  tokens with the gold source, and six paraphrases that avoid those tokens. Hybrid search is the
  product path. Vector-only ranking is cosine over the stored evidence embeddings, so it isolates the
  embedder.

Reproduce the untargeted comparison with `scripts/evaluate_embeddings.py` against a backend whose
`EMBEDDING_PROVIDER` matches the process environment, and with `DATABASE_URL` pointing at the same
database.

### Targeted 22-question hybrid search

| Provider | Recall@1 | Recall@5 | Recall@10 | MRR | Search p50 / p95 (ms) | Full index wall / server (s) |
|---|---|---|---|---|---|---|
| hash | 0.341 | 0.864 | 1.0 | 0.679 | 24.5 / 30.9 | 0.774 / 0.167 |
| fastembed | 0.295 | 0.864 | 1.0 | 0.646 | 32.9 / 42.5 | 2.355 / 1.601 |
| ollama (`all-minilm`) | 0.341 | 0.886 | 1.0 | 0.676 | 39.4 / 60.6 | 1.297 / 0.479 |

Citation validity, rationale precision, unsupported-claim rate, confidence accuracy and forbidden-text
hits stayed 1.0 / 1.0 / 0.0 / 1.0 / 0 on all three runs. Targeted recall@10 was already 1.0 with hash
embeddings, so the semantic models did not change the product-path ceiling on this fixture.

### Untargeted embedding queries

| Provider | Hybrid R@5 / R@10 / MRR | Hybrid paraphrase R@5 | Vector R@5 / R@10 / MRR | Vector paraphrase R@1 / R@10 |
|---|---|---|---|---|
| hash | 0.65 / 0.90 / 0.696 | 0.417 | 0.65 / 0.75 / 0.495 | 0.0 / 0.583 |
| fastembed | 0.80 / 0.95 / 0.724 | 0.667 | 0.90 / 1.0 / 0.703 | 0.417 / 1.0 |
| ollama (`all-minilm`) | 0.95 / 0.95 / 0.720 | 0.917 | 0.90 / 1.0 / 0.817 | 0.583 / 1.0 |

On paraphrases, hash vector search never ranked a gold source first. Both semantic models put every
paraphrase gold source in the top 10 of vector-only ranking. Hybrid fusion still missed some
paraphrases: P1 ("unauthenticated caller download every stored note") ranked outside the top 5 for
hash and fastembed.

### Latency, size, install, offline

| | hash | fastembed | Ollama |
|---|---|---|---|
| Query embed p50 / p95 | 0.1 / 0.1 ms | 6.6 / 8.4 ms | 13.1 / 17.9 ms |
| Batch of 32 texts | 2.0 ms | 129.9 ms | 164.1 ms |
| Extra install | none | `uv sync --extra fastembed` (0.514 s here); venv 141 MB → 321 MB | Ollama 0.40.26 runtime; `/usr/local/lib/ollama` 2.6 GB plus 51 MB binary |
| Model size | none | `/tmp/fastembed_cache` 65 MB after first load (1.491 s) | imported MiniLM GGUF 21 MB |
| Offline after install | yes, no download | yes, after the first Hugging Face download | yes, after the model is present locally |
| Extra process | no | no | yes (`ollama serve`) |

Hash needs no network. Cached fastembed produced a 384-d vector inside a network namespace. Local
Ollama embed also returned 384 dimensions.

### What was not verified

- Official `ollama pull all-minilm` and `ollama pull nomic-embed-text` (CDN redirect blocked here).
- Other Ollama embedding models, including 768-d `nomic-embed-text`.
- Real repositories such as `pallets/itsdangerous` under fastembed or Ollama.
- GPU inference.
- LLM narration. See **LLM narration evaluation**.

### Recommendation

Keep `EMBEDDING_PROVIDER=hash` as the default. On the targeted fixture questions the three providers
tie at recall@10 = 1.0, and hash is the fastest option with no download. Use `fastembed` when
paraphrased questions matter and a separate model server is unwelcome. Use Ollama when that server is
already running, and set `EMBEDDING_MODEL` to an installed Ollama embedding model such as
`all-minilm`. The default `EMBEDDING_MODEL=BAAI/bge-small-en-v1.5` is a fastembed id; Ollama returns
404 for that name.

## LLM narration evaluation

Measured on 2026-12-25 on Linux 6.12, Python 3.12.3, embedded PostgreSQL, CPU only. The
deterministic narrator stayed the default. Two local instruct models were imported into Ollama
0.40.26 from Hugging Face GGUF files, because `ollama pull` redirected to a non-public CDN
address:

- `qwen2.5-1.5b-instruct` (`Qwen2.5-1.5B-Instruct-Q4_K_M`, 1.1 GB)
- `llama3.2-1b-instruct` (`Llama-3.2-1B-Instruct-Q4_K_M`, 807 MB)

The documented default `LLM_MODEL=llama3.1` was not measured. The harness is
`scripts/evaluate_narration.py`. It runs the same 22 fixture questions twice: deterministic, then
`narrator=llm`. Citation validity here means every citation ID resolves. It does not mean the
claim text is true.

### What the current narrator does

The LLM receives the question, the deterministic classification, the deterministic claims, and
the evidence as JSON. Flagged injection items are withheld. Each returned claim must cite
evidence IDs, must not invent a SHA or `#N`, and must not assert a reason unless the class is
`explicitly_documented`. If the reply is not JSON, or no claim survives, the deterministic
explanation is returned.

### Uncapped generation (before `LLM_MAX_TOKENS`)

The original Ollama client set only `temperature: 0`. On this host, Qwen 1.5B often did not emit
a stop token:

- A documented `export_notes` investigation produced a 1,720-token prompt. Generation continued
  at about 12–14 tokens/s until the 4,096-token context filled (`n_gen` 3,438–3,913,
  `truncated=1`). The backend then timed out (`ReadTimeout` at 120 s, and again at 300 s) and
  fell back to the deterministic answer.
- Direct calls with `num_predict` 256, 512, 1,024 and 1,536 still hit the length limit on that
  question. The JSON was unterminated, so the product path would fall back.
- Smaller undocumented questions did stop. Qwen answered the cache-TTL question in 152 tokens
  (9.7 s) and the regulatory-compliance question in 25 tokens (1.7 s). The validator rejected
  both invented reasons, and the request fell back.

`LLM_MAX_TOKENS` (default 1,024) now caps Ollama `num_predict` and OpenAI-compatible
`max_tokens`. After that change, a non-stopping reply fails JSON parsing in about 70–80 s
instead of running until the HTTP timeout.

### Fixture results after the generation cap

Qwen numbers below are the re-run after the causal-clause check was tightened. Llama was
measured once, after that same check.

| Metric | Deterministic | Qwen 1.5B | Llama 3.2 1B |
|---|---|---|---|
| Citation validity (shown claims) | 1.0 | 1.0 | 1.0 |
| Uncited shown claims | 0 | 0 | 0 |
| Forbidden-text hits | 0 | 0 | 0 |
| Gold-phrase hit rate | 0.857 | shown 1.0; accepted LLM 0.5 | shown 0.857; accepted LLM 0.5 |
| Investigation latency p50 / p95 (ms) | 42.3 / 67.3 (Qwen run) | 13,358.7 / 78,159.8 | 66,143.8 / 73,155.4 |
| LLM accepted / fallback questions | — | 17 / 5 | 6 / 16 |
| Accepted / rejected LLM claims | — | 62 / 28 | 20 / 6 |
| Lexical grounding of accepted LLM claims | — | 0.629 (23/62 ungrounded) | 0.95 (1/20 ungrounded) |
| Confidence changed by the LLM | — | no | no |

Qwen fallbacks: F08 and F18 (`JSONDecodeError` after the 1,024-token cap), F09, F11 and F16
(no claim passed validation). Llama fell back on 16 questions: 13 `JSONDecodeError` and 3
validation failures.

### Answer quality

The deterministic answers stayed extractive: quoted rationale, cited history, and an explicit
unknown when no source stated a reason. Gold-phrase hit rate on the seven scored documented
questions was 0.857. The miss is F02, whose deterministic quotes use the source wording rather
than every gold token.

Qwen sometimes produced a usable paraphrase. F01: "The endpoint performs a manual permission
check because the require_auth middleware is bypassed for streaming responses." F06 restated
ADR 0001. Those claims cited resolving IDs.

Accepted Qwen claims also included statements the cited sources do not support:

- F14: `check_permission` "has not changed since" the initial commit. The file was later renamed.
- F15: `legacy.js` was removed "due to changes in the implementation of the notes service".
- F19: `require_auth` "was changed to run permission checks manually for streaming responses".
- F22: `NOTES_API_TOKEN` is documented in `README.md` and `docs/adr/`. The fixture documents it
  in `docs/configuration.md`.
- F13: the initial commit "changed the module's name". The rename commit is the later one.

Llama rarely returned parseable JSON. When it did, F05 restated the ADR 0002 sentence, F15
listed commits, and F22 accepted twelve claims whose entire text was an evidence ID (`E2`,
`E3`, …). Those IDs resolve, so citation validity stayed 1.0, but they do not answer the
question.

On undocumented questions the validator rejected invented reasons, including "The cache TTL was
chosen for regulatory compliance" (F11) and "because it was introduced by commit …" (F09, F16).
The first capped Qwen run accepted mixed claims such as "timeout because it was introduced by
commit …, and the reason is not documented", because the old check treated any "not documented"
phrase as a waiver. A causal clause is now rejected even when the same claim also says the
reason is undocumented. "The reason is undocumented" may still pass.

Citation validity of 1.0 is therefore not evidence that every accepted LLM claim is supported.
The checker verifies IDs, SHA/`#N` mentions, injection echoes, and causal cues. It does not
verify that the sentence is true of the cited source.

### Latency, size, install, dependency

| | Deterministic | Qwen 1.5B | Llama 3.2 1B |
|---|---|---|---|
| Investigation p50 / p95 | about 40 / 65 ms | 13.4 / 78.2 s | 66.1 / 73.2 s |
| Extra install | none | Ollama 2.6 GB runtime + 51 MB binary + 1.1 GB model | same runtime + 807 MB model |
| Extra process | no | yes (`ollama serve`) | yes |
| Data egress | none | redacted evidence to localhost | redacted evidence to localhost |
| API cost | none | none (local CPU) | none (local CPU) |

The LLM path is two to three orders of magnitude slower than the deterministic path on this
CPU. It adds a model server and a 0.8–1.1 GB model. It does not send repository text off the
machine when the endpoint is loopback.

### What was not verified

- Official `ollama pull` of these or other instruct models (CDN redirect blocked here).
- The documented default `LLM_MODEL=llama3.1`, larger models, and GPU inference.
- A live OpenAI-compatible or cloud endpoint.
- Real repositories such as `pallets/itsdangerous`.
- Human grading of fluency beyond the fixture gold phrases and the claim-by-claim review above.

### Recommendation

Keep the deterministic narrator as the default. On this fixture it is faster, stays extractive,
and does not add unsupported claims. Optional LLM narration can stay available behind
`narrator=llm`, with citation checks and fallback. Do not switch the default unless a later
evaluation on real repositories shows that accepted claims remain supported and the latency
cost is acceptable.

## Exact versus HNSW vector search

Measured on 2026-12-25 on Linux 6.12, Python 3.12.16, embedded PostgreSQL, hash embeddings.
Reproduce with `uv run python ../scripts/evaluate_ann.py` from `backend/`. Exact search remains
the default (`VECTOR_SEARCH=exact`).

### Fixture hybrid search (49 evidence rows)

On this fixture the planner did **not** use the HNSW index. Both modes scanned
`ix_evidence_repo_path` and sorted by cosine distance. Hybrid ranks can still differ because
the HNSW query casts to `vector(384)` and does not add the exact scan's `id` tie-break.

| Mode | Targeted R@5 / R@10 / MRR | Untargeted R@5 / R@10 / MRR | Hybrid search p50 / p95 (ms), targeted | Vector SQL p50 / p95 (ms) |
|---|---|---|---|---|
| exact | 0.886 / 1.0 / 0.679 | 0.65 / 0.90 / 0.696 | 32.8 / 43.7 | 0.3 / 0.4 |
| hnsw | 0.886 / 1.0 / 0.679 | 0.75 / 0.95 / 0.748 | 30.1 / 37.3 | 0.3 / 0.5 |

Targeted top-10 lists were identical on 15 of 22 questions (mean Jaccard 0.914). Untargeted
top-10 lists were identical on 2 of 10 questions (mean Jaccard 0.855). No search fell back
from HNSW to exact.

### Synthetic 5,000-row corpus

5,000 hash-embedded synthetic documents, 20 hash queries, `hnsw.ef_search=100`. Here the
planner used `ix_evidence_hnsw_384` for the HNSW query and a sequential scan for exact search.

| Mode | Vector SQL p50 / p95 (ms) | Planner used HNSW | Mean recall@50 versus exact |
|---|---|---|---|
| exact | 1.9 / 4.6 | no | 1.0 |
| hnsw | 0.9 / 1.3 | yes | 0.647 |

HNSW was faster on this corpus and recovered about two thirds of the exact top 50. That is
why exact search stays the default. Raise `HNSW_EF_SEARCH` if you enable HNSW and need higher
recall.

### What was not verified

- Real repositories such as `pallets/itsdangerous`.
- fastembed or Ollama embeddings under `VECTOR_SEARCH=hnsw`.
- Multi-repository databases, where a global HNSW scan is filtered by `repository_id`.
- GPU or a pgvector release newer than the embedded 0.6.x build used here.
