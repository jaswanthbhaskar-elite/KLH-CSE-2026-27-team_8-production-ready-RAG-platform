# Retrieval quality evaluation

Offline, deterministic measurement of the retrieval stage of `/query`. **Everything here is synthetic and the default
embedder is a lexical stand-in. The numbers are not production accuracy.** Recommendations are kept apart, in
`docs/RETRIEVAL_RECOMMENDATIONS.md`; nothing in them has been implemented.

## What was built (and what it reuses)
| piece | file | reuses |
|---|---|---|
| dataset (documents, questions, expected evidence, expected outcomes) | `tests/golden/retrieval_eval.json` | same `tests/golden/` convention as the grounding sets |
| evaluator and report generator | `tools/retrieval_eval.py` | `grounding.evalkit.clopper_pearson`; `tools/grounding_eval.py` (`table`, `pct`, `ci`); `tests/fake_embedder.py`; `tests/retrieval_helpers.seed_document` (production chunker); the production `RetrievalService` and `builder.build_indexes` |
| tests | `tests/test_retrieval_eval.py` | |
| generated reports | `docs/RETRIEVAL_EVAL_REPORT.md`, `docs/RETRIEVAL_EVAL_REPORT_CONTENT_WORDS.md` | |

Run it: `python tools/retrieval_eval.py [--out report.md] [--json results.json] [--embedder bow|bow-content|sentence-transformers]`

## Method
1. The dataset's documents are stored in a **throwaway database and index folder in a temp directory** (the tool refuses to run
   if those paths equal the production ones, restores the environment afterwards, and records that the production database and
   index files were byte-for-byte unchanged by stat before and after). Documents go through the production chunker.
2. Indexes are built with the production `build_indexes`; every question goes through the production `RetrievalService.retrieve`
   (real purpose and scope checks, real scope filtering, real ranking, SQLite re-check). Each question is retrieved once at depth 20;
   every smaller K is a prefix of the same ranking. `/query` uses K = 5.
3. The production relevance floor (`RAG_MIN_SCORE`, 0.25) is **read, never changed**. No threshold or ranking code is touched.
4. Stable document ids are derived from the document key, so ties break identically on every run: two runs give byte-identical reports.

### Relevance
A chunk is **relevant** to an evidence item when it belongs to that item's document and contains its snippet (case and punctuation
ignored). A chunk is **acceptable** (not counted irrelevant) when it belongs to an expected or acceptable document. A test checks that
every snippet lies wholly inside at least one chunk, so a miss is never a labelling artefact of chunk boundaries.

### Question types and expected outcomes (64 questions, 12 documents, 4 scopes)
| type | n | expected outcome | success means |
|---|---|---|---|
| positive (direct wording) | 28 | `retrieve` | evidence in the top 5 |
| positive_paraphrase (little word overlap) | 7 | `retrieve` | evidence in the top 5 |
| unsupported | 12 | `no_evidence` | no chunk reaches the production floor in the top 5 (otherwise weak evidence flows on) |
| ambiguous | 6 | `multiple_candidates` | at least one candidate document in the top 5 (coverage also reported) |
| scope-sensitive | 11 | `retrieve_in_scope_only`, `no_relevant_evidence_in_scope`, `denied` | answer only from requested scopes; nothing from a forbidden document or scope; denials at the right stage |

### Metrics
* **Hit@K**: share of answerable questions with any evidence item in the top K. **Recall@K**: mean share of a question's evidence items in the top K.
* **MRR**: mean of 1 / rank of the first relevant chunk (0 when not in the top 20); a document-level MRR is also given.
* **Irrelevant retrievals**: chunks in the top 5 from documents that are neither expected nor acceptable; chunk precision@5.
* **Missed evidence**: answerable questions with no evidence in the top 5, listed with the rank where it appears, if any.
* **Unsupported behaviour**: share of unsupported questions with a chunk at or above the floor, top-score medians, and a **report-only** floor sweep.
* **Scope behaviour**: forbidden or out-of-scope chunks returned (must be 0), denials at the expected stage, per-question table.
* 95% Clopper-Pearson intervals on Hit@K (n = 39, so they are wide).

## Results (this synthetic set; two stand-in embedders)
Neither run uses the production MiniLM model (it is not installed in this environment and nothing may be downloaded).

| | `bow` (default: hashed word counts) | `bow-content` (same, function words dropped) |
|---|---|---|
| Hit@1 / @3 / @5 / @10 | 22 / 29 / 33 / 38 of 39 | 31 / 37 / 39 / 39 of 39 |
| MRR (chunk) | 0.682 | 0.875 |
| irrelevant chunks in top 5 | 3.18 of 5 | 2.79 of 5 |
| paraphrased questions, Hit@5 | 5 / 7 | 7 / 7 |
| answerable evidence in top 5 and above floor 0.25 | 27 / 39 | 27 / 39 |
| unsupported questions with a chunk above floor 0.25 | 12 / 12 | 1 / 12 |
| median top-1 score, unsupported vs answerable | 0.482 vs 0.410 | 0.170 vs 0.323 |
| ambiguous: ≥ 1 candidate in top 5 | 6 / 6 | 5 / 6 |
| **out-of-scope chunks returned** | **0** | **0** |
| denied requests refused at the expected stage | 4 / 4 | 4 / 4 |
| questions not meeting their expected outcome | 18 / 64 | 2 / 64 |

How to read it: the plain word-count stand-in is dominated by function words ("the", "is", "what"), so unsupported questions
score *higher* than answerable ones and everything passes the floor. Dropping function words (still lexical) changes most numbers
a lot. That shows how much of any result belongs to the embedder rather than to the pipeline, and why **neither column predicts
how the real model behaves**. The one result that does not depend on the embedder is the scope behaviour: no run returned a chunk
from a scope that was not requested, and every denied request was denied before searching.

## Limitations
* Synthetic, one author for both documents and questions; 12 short documents, no tables, OCR noise or long PDFs.
* Lexical stand-in embedders; absolute scores (and therefore the effect of the 0.25 floor) are not comparable with MiniLM.
* Chunk size 60/10 words is an evaluation setting so short documents split; production uses 500/50.
* n = 39 answerable, 12 unsupported, 6 ambiguous: intervals are wide; small differences are noise.
* Ambiguous questions have no single right answer; "candidate coverage" is descriptive, not a pass/fail quality bar.
* No end-to-end answer quality is measured here (that is the grounding evaluation, separate).
* The optional `--embedder sentence-transformers` runs only if the model is already cached (`HF_HUB_OFFLINE=1` is forced); it was **not** run here.

## Safety of the evaluation itself
Temp database and index only; the production database and index files are checked unchanged (stat before and after); no network;
no environment values or secrets are read or printed; the test suite asserts no quality threshold, only invariants (no scope leaks,
denials, determinism, untouched production files).
