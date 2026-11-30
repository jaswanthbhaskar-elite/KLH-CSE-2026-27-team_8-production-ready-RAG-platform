# Retrieval: observed weaknesses and recommendations

Separate from the evaluation on purpose. **Nothing below is implemented**: no threshold, ranking or ingestion setting was changed to
improve any score. The evidence is the synthetic evaluation in `docs/RETRIEVAL_EVALUATION.md`, run with lexical stand-in embedders, so
each item is a hypothesis to test with the real model and real documents, not a finding about production.

## Observed weaknesses (in this evaluation)
1. **Rank 1 is often not the evidence.** Hit@1 22/39 vs Hit@5 33/39 (plain) and 31/39 vs 39/39 (content-word). Evidence is usually present
   but not first, and 56–64% of the top-5 chunks are from irrelevant documents.
2. **Paraphrased questions lose ground** under plain word counts (Hit@5 5/7 vs 24/28 direct) because there is little word overlap.
3. **Unsupported questions still retrieve something.** Under plain word counts all 12 pass the floor; under content words 1 of 12 does (U12, "How many students are enrolled in the engineering department?").
   Retrieval cannot abstain by itself; abstention has to come from the floor and the grounding gate.
4. **The floor trades recall for abstention steeply on this data.** At 0.25 the content-word run keeps 27/39 answerable questions
   while letting 1/12 unsupported through; at 0.10 it keeps 39/39 but lets 9/12 through. Scores of different embedders are not comparable.
5. **Ambiguous questions** ("What is the fee?") surface 1–2 of several candidate documents; nothing signals the ambiguity.
6. **Scope isolation held**: 0 out-of-scope chunks in every run; this is the property worth protecting.

## Recommendations (not implemented; for discussion)
1. **Run this evaluation with the real MiniLM model** (`--embedder sentence-transformers`, model cached, offline) before drawing any conclusion.
   Re-judge items 2–4 on those numbers.
2. **Calibrate the floor per embedder on real, independently written questions**; keep it a configuration value. Consider reporting the score
   margin between the top chunk and the rest as an additional abstention signal. Do not tune it on this synthetic set.
3. **Add lexical retrieval alongside embeddings** (for example BM25 with rank fusion) to help exact terms such as "CGPA", "Rs. 500", "condonation",
   and test whether it narrows the paraphrase gap or just adds noise.
4. **Consider a local reranker** for the top 10–20 candidates to lift Hit@1; measure its latency against the A1/A2 budgets first.
5. **Revisit chunking**: the 500-word production chunks may blur the evidence sentence among unrelated text; try smaller or sentence-aware chunks
   with the document title prepended, and compare Hit@K and the grounding gate's behaviour (the gate works on sentences, so smaller windows already help it).
6. **Ambiguity handling is a product decision**: either ask a clarifying question or show candidates from several documents; the grounding gate already
   abstains or reports a conflict when the retrieved evidence disagrees.
7. **Grow the evaluation set**: more documents including real PDFs, questions written by people who did not write the documents, several authors,
   and track intervals, not single numbers. Keep the scope-leak and denial invariants as permanent tests.
