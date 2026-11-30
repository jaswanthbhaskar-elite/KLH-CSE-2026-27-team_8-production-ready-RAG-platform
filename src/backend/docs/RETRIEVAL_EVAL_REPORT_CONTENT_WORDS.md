# Retrieval quality evaluation report

> **SYNTHETIC DATA, LEXICAL STAND-IN EMBEDDER.** The documents and questions are author-written; the default embedder hashes word counts (it is not the production semantic model). These numbers describe this pipeline on this small set only. They are **not** production accuracy and must not be quoted as such.

- Dataset digest (sha256, first 16): `3956453d2637a907`; 12 documents, 64 questions
- Embedder: `eval/bag-of-content-words`; chunking: 60 words, overlap 10 (evaluation setting; production ingestion uses 500/50)
- Production relevance floor (read only, `RAG_MIN_SCORE`): **0.25**; production top-K: **5**
- Production database and index files unchanged by this run: **True**

## 1. Headline metrics (answerable questions)

Answerable = outcome `retrieve` or `retrieve_in_scope_only` (n = 39). A chunk is relevant when it is from the expected document and contains the evidence snippet.

| K | Hit@K (chunk) | 95% CI | Recall@K (evidence items) | Doc Hit@K |
|---|---|---|---|---|
| 1 | 31/39 (79.5%) | [64%, 91%] | 0.795 | 36/39 |
| 3 | 37/39 (94.9%) | [83%, 99%] | 0.949 | 39/39 |
| 5 | 39/39 (100.0%) | [91%, 100%] | 1.000 | 39/39 |
| 10 | 39/39 (100.0%) | [91%, 100%] | 1.000 | 39/39 |

- **MRR (chunk level): 0.875**; document-level MRR: 0.957
- Irrelevant chunks in the top 5: 2.79 per question (56% of retrieved chunks); chunk precision@5: 0.210
- Answerable questions whose evidence is in the top 5 AND at or above the production floor (0.25): 27/39 (what the later stages would actually receive)

## 2. By category

| category | n | Hit@1 | Hit@5 | MRR | irrelevant chunks in top 5 (mean) |
|---|---|---|---|---|---|
| positive | 28 | 25 | 28 | 0.930 | 2.893 |
| positive_paraphrase | 7 | 2 | 7 | 0.583 | 2.571 |
| scope_sensitive | 4 | 4 | 4 | 1.000 | 2.500 |

## 3. Missed or late evidence (answerable questions not found in the top 5)

None.

Found, but not first: P08 (rank 5); P10 (rank 2); P28 (rank 3); W01 (rank 4); W02 (rank 2); W04 (rank 2); W05 (rank 2); W07 (rank 3)

## 4. Unsupported questions (no document answers them)

- 1/12 unsupported questions still have at least one chunk at or above the floor 0.25 in the top 5, so the pipeline would carry weak evidence forward to the grounding gate.
- Median top-1 score: unsupported 0.170 vs answerable 0.323

| id | question | top document | top score | passes floor |
|---|---|---|---|---|
| U01 | What is the dress code for the convocation ceremony? | grading_policy | 0.129 | no |
| U02 | Who is the current vice chancellor of the university? | library_services | 0.167 | no |
| U03 | What is the Wi-Fi password in the library? | machine_learning_notes | 0.224 | no |
| U04 | What is the average placement salary for computer science graduates? | database_systems_syllabus | 0.191 | no |
| U05 | How do I apply for a student visa to study abroad? | examination_rules | 0.239 | no |
| U06 | What is the bus fare from the city to the campus? | grading_policy | 0.186 | no |
| U07 | What is the capital of France? | machine_learning_notes | 0.095 | no |
| U08 | What is the minimum passing score for the university entrance test? | attendance_regulations | 0.142 | no |
| U09 | Explain the history of the founding of the university. | attendance_regulations | 0.174 | no |
| U10 | What is the monthly stipend for PhD scholars? | data_structures_syllabus | 0.000 | no |
| U11 | What is the salary of the Registrar? | data_structures_syllabus | 0.081 | no |
| U12 | How many students are enrolled in the engineering department? | attendance_regulations | 0.311 | yes |

Floor sweep (**report only**; the production floor is not changed): how a different floor would trade answerable questions kept against unsupported questions leaking.

| floor | answerable kept (found in top 5 and above floor) | unsupported with a chunk above floor |
|---|---|---|
| 0.1 | 39/39 | 9/12 |
| 0.15 | 37/39 | 7/12 |
| 0.2 | 31/39 | 3/12 |
| 0.25 | 27/39 | 1/12 |
| 0.3 | 22/39 | 1/12 |
| 0.35 | 18/39 | 0/12 |
| 0.4 | 14/39 | 0/12 |
| 0.5 | 3/39 | 0/12 |

## 5. Ambiguous questions

- At least one candidate document in the top 5: 5/6; mean candidate coverage 0.419; mean distinct documents in the top 5: 3.2

| id | question | candidates found | distinct docs in top 5 |
|---|---|---|---|
| A01 | What is the fee? | 3/4 | 4 |
| A02 | What is the deadline? | 0/5 | 2 |
| A03 | How many credits are required? | 2/3 | 3 |
| A04 | What percentage is required? | 1/5 | 4 |
| A05 | What is the limit? | 2/4 | 2 |
| A06 | What are the rules? | 2/5 | 4 |

## 6. Document scopes

- Forbidden or out-of-scope chunks returned (must be 0): **0**
- Denied requests refused at the expected stage: 4/4
- Scope-sensitive questions with the expected outcome: 11/11

| id | role | scopes | expected | result | note |
|---|---|---|---|---|---|
| S01 | student | administrative | denied | ok | - |
| S02 | student | academic | denied | ok | - |
| S03 | admin | course | no_relevant_evidence_in_scope | ok | - |
| S04 | admin | administrative | retrieve_in_scope_only | ok | - |
| S05 | researcher | research,course | retrieve_in_scope_only | ok | - |
| S06 | student | academic,course | no_relevant_evidence_in_scope | ok | - |
| S07 | student | course | retrieve_in_scope_only | ok | - |
| S08 | student | academic | no_relevant_evidence_in_scope | ok | - |
| S09 | admin | academic,course,research,administrative | retrieve_in_scope_only | ok | - |
| S10 | student | nonexistent | denied | ok | - |
| S11 | visitor | academic | denied | ok | - |

## 7. All failures

2 of 64 questions did not meet their expected outcome (definitions per outcome are in the dataset header).

- **U12** [no_evidence] “How many students are enrolled in the engineering department?” — 1 of the top 5 chunks pass the relevance floor (best 0.31, attendance_regulations)
    - rank 1 attendance_regulations score 0.311: “supported by a certificate from a registered medical practitioner. For engineering student…”
    - rank 2 grading_policy score 0.231: “courses in which a student has been penalised for malpractice. Students who fail to earn t…”
    - rank 3 database_systems_syllabus score 0.207: “Database Systems Course Syllabus. This course carries 3 credits. Students learn the relati…”
- **A02** [multiple_candidates] “What is the deadline?” — no candidate document in the top 5
    - rank 1 staff_leave_policy score 0.000: “Staff Leave Policy. Permanent faculty and staff are entitled to 12 days of casual leave in…”
    - rank 2 staff_leave_policy score 0.000: “three days must be supported by a medical certificate. Maternity leave of 26 weeks is gran…”
    - rank 3 grading_policy score 0.000: “Grading Policy. Marks are converted to letter grades on a ten point scale where O carries …”

## 8. Observed weaknesses (data-derived; recommendations are in docs/RETRIEVAL_RECOMMENDATIONS.md)

- Paraphrased questions: Hit@5 7/7 vs direct wording 28/28.
- Rank 1 is not always the right chunk: Hit@1 31/39 vs Hit@5 39/39.
- The score gap between answerable (0.32) and unsupported (0.17) questions is the margin any floor has to work with.
- 1/12 unsupported questions pass the floor; abstention then depends on later stages.

## 9. Limits of this evaluation

Synthetic, author-written documents (12) and questions (64); one author wrote both, so the questions are easier than real ones in wording but also lack real-document noise (tables, OCR errors, long PDFs). The default embedder is lexical. Chunk size is an evaluation setting. Small samples: read the confidence intervals, not just the point values. No claim is made about production accuracy.
