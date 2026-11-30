# Retrieval quality evaluation report

> **SYNTHETIC DATA, LEXICAL STAND-IN EMBEDDER.** The documents and questions are author-written; the default embedder hashes word counts (it is not the production semantic model). These numbers describe this pipeline on this small set only. They are **not** production accuracy and must not be quoted as such.

- Dataset digest (sha256, first 16): `3956453d2637a907`; 12 documents, 64 questions
- Embedder: `test/bag-of-words`; chunking: 60 words, overlap 10 (evaluation setting; production ingestion uses 500/50)
- Production relevance floor (read only, `RAG_MIN_SCORE`): **0.25**; production top-K: **5**
- Production database and index files unchanged by this run: **True**

## 1. Headline metrics (answerable questions)

Answerable = outcome `retrieve` or `retrieve_in_scope_only` (n = 39). A chunk is relevant when it is from the expected document and contains the evidence snippet.

| K | Hit@K (chunk) | 95% CI | Recall@K (evidence items) | Doc Hit@K |
|---|---|---|---|---|
| 1 | 22/39 (56.4%) | [40%, 72%] | 0.564 | 26/39 |
| 3 | 29/39 (74.4%) | [58%, 87%] | 0.744 | 36/39 |
| 5 | 33/39 (84.6%) | [69%, 94%] | 0.846 | 39/39 |
| 10 | 38/39 (97.4%) | [87%, 100%] | 0.974 | 39/39 |

- **MRR (chunk level): 0.682**; document-level MRR: 0.794
- Irrelevant chunks in the top 5: 3.18 per question (64% of retrieved chunks); chunk precision@5: 0.174
- Answerable questions whose evidence is in the top 5 AND at or above the production floor (0.25): 27/39 (what the later stages would actually receive)

## 2. By category

| category | n | Hit@1 | Hit@5 | MRR | irrelevant chunks in top 5 (mean) |
|---|---|---|---|---|---|
| positive | 28 | 17 | 24 | 0.718 | 3.179 |
| positive_paraphrase | 7 | 3 | 5 | 0.525 | 3.429 |
| scope_sensitive | 4 | 2 | 4 | 0.708 | 2.750 |

## 3. Missed or late evidence (answerable questions not found in the top 5)

- **P08** (positive) “What CGPA is required to be awarded the degree?” — evidence first found at rank 10 (beyond top 5). Top 3: machine_learning_notes 0.45; grading_policy 0.45; machine_learning_notes 0.40
- **P10** (positive) “How many credits does the Data Structures course carry?” — evidence first found at rank 10 (beyond top 5). Top 3: data_structures_syllabus 0.32; database_systems_syllabus 0.32; machine_learning_notes 0.31
- **P25** (positive) “What is the hostel curfew time?” — evidence first found at rank 12 (beyond top 5). Top 3: examination_rules 0.34; fee_structure 0.33; hostel_rules 0.32
- **P28** (positive) “What are the visiting hours for hostel visitors?” — evidence first found at rank 7 (beyond top 5). Top 3: attendance_regulations 0.33; machine_learning_notes 0.33; examination_rules 0.33
- **W05** (positive_paraphrase) “What time must residents be back in the hostel at night?” — evidence first found at rank 9 (beyond top 5). Top 3: library_services 0.40; thesis_submission_guidelines 0.39; hostel_rules 0.38
- **W07** (positive_paraphrase) “What is the minimum share of classes I must attend?” — evidence first found at rank 6 (beyond top 5). Top 3: attendance_regulations 0.43; database_systems_syllabus 0.37; attendance_regulations 0.36

Found, but not first: P01 (rank 3); P05 (rank 2); P11 (rank 4); P14 (rank 2); P18 (rank 2); P21 (rank 3); P22 (rank 4); W02 (rank 5); W04 (rank 5); S05 (rank 2); S09 (rank 3)

## 4. Unsupported questions (no document answers them)

- 12/12 unsupported questions still have at least one chunk at or above the floor 0.25 in the top 5, so the pipeline would carry weak evidence forward to the grounding gate.
- Median top-1 score: unsupported 0.482 vs answerable 0.410

| id | question | top document | top score | passes floor |
|---|---|---|---|---|
| U01 | What is the dress code for the convocation ceremony? | attendance_regulations | 0.471 | yes |
| U02 | Who is the current vice chancellor of the university? | attendance_regulations | 0.534 | yes |
| U03 | What is the Wi-Fi password in the library? | attendance_regulations | 0.503 | yes |
| U04 | What is the average placement salary for computer science graduates? | attendance_regulations | 0.346 | yes |
| U05 | How do I apply for a student visa to study abroad? | grading_policy | 0.288 | yes |
| U06 | What is the bus fare from the city to the campus? | machine_learning_notes | 0.578 | yes |
| U07 | What is the capital of France? | database_systems_syllabus | 0.458 | yes |
| U08 | What is the minimum passing score for the university entrance test? | attendance_regulations | 0.492 | yes |
| U09 | Explain the history of the founding of the university. | attendance_regulations | 0.632 | yes |
| U10 | What is the monthly stipend for PhD scholars? | thesis_submission_guidelines | 0.307 | yes |
| U11 | What is the salary of the Registrar? | fee_structure | 0.541 | yes |
| U12 | How many students are enrolled in the engineering department? | attendance_regulations | 0.452 | yes |

Floor sweep (**report only**; the production floor is not changed): how a different floor would trade answerable questions kept against unsupported questions leaking.

| floor | answerable kept (found in top 5 and above floor) | unsupported with a chunk above floor |
|---|---|---|
| 0.1 | 32/39 | 12/12 |
| 0.15 | 31/39 | 12/12 |
| 0.2 | 29/39 | 12/12 |
| 0.25 | 27/39 | 12/12 |
| 0.3 | 24/39 | 11/12 |
| 0.35 | 17/39 | 9/12 |
| 0.4 | 15/39 | 9/12 |
| 0.5 | 8/39 | 5/12 |

## 5. Ambiguous questions

- At least one candidate document in the top 5: 6/6; mean candidate coverage 0.436; mean distinct documents in the top 5: 4.3

| id | question | candidates found | distinct docs in top 5 |
|---|---|---|---|
| A01 | What is the fee? | 2/4 | 4 |
| A02 | What is the deadline? | 4/5 | 5 |
| A03 | How many credits are required? | 2/3 | 3 |
| A04 | What percentage is required? | 1/5 | 5 |
| A05 | What is the limit? | 1/4 | 5 |
| A06 | What are the rules? | 1/5 | 4 |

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

18 of 64 questions did not meet their expected outcome (definitions per outcome are in the dataset header).

- **P08** [retrieve] “What CGPA is required to be awarded the degree?” — evidence first found at rank 10 (beyond top 5)
    - rank 1 machine_learning_notes score 0.454: “well a model generalises by training on several different splits of the data. Gradient des…”
    - rank 2 grading_policy score 0.447: “courses in which a student has been penalised for malpractice. Students who fail to earn t…”
    - rank 3 machine_learning_notes score 0.400: “loss diverge. Decision trees split the data using questions about features and can be comb…”
- **P10** [retrieve] “How many credits does the Data Structures course carry?” — evidence first found at rank 10 (beyond top 5)
    - rank 1 data_structures_syllabus score 0.322: “semester examination. The internal assessment includes two class tests, one programming as…”
    - rank 2 database_systems_syllabus score 0.321: “Database Systems Course Syllabus. This course carries 3 credits. Students learn the relati…”
    - rank 3 machine_learning_notes score 0.312: “well a model generalises by training on several different splits of the data. Gradient des…”
- **P25** [retrieve] “What is the hostel curfew time?” — evidence first found at rank 12 (beyond top 5)
    - rank 1 examination_rules score 0.341: “paper. Revised marks replace the original marks even when they are lower. Students must ca…”
    - rank 2 fee_structure score 0.333: “Fee Structure. The tuition fee is Rs. 45,000 per semester and must be paid before the star…”
    - rank 3 hostel_rules score 0.319: “from 7 pm to 9 pm. Cooking and electrical appliances such as heaters are not permitted in …”
- **P28** [retrieve] “What are the visiting hours for hostel visitors?” — evidence first found at rank 7 (beyond top 5)
    - rank 1 attendance_regulations score 0.332: “supported by a certificate from a registered medical practitioner. For engineering student…”
    - rank 2 machine_learning_notes score 0.331: “well a model generalises by training on several different splits of the data. Gradient des…”
    - rank 3 examination_rules score 0.328: “paper. Revised marks replace the original marks even when they are lower. Students must ca…”
- **W05** [retrieve] “What time must residents be back in the hostel at night?” — evidence first found at rank 9 (beyond top 5)
    - rank 1 library_services score 0.405: “at the current market price. Silence must be maintained in the reading rooms and food is n…”
    - rank 2 thesis_submission_guidelines score 0.386: “Thesis Submission Guidelines. The thesis must not exceed 150 pages excluding appendices an…”
    - rank 3 hostel_rules score 0.383: “from 7 pm to 9 pm. Cooking and electrical appliances such as heaters are not permitted in …”
- **W07** [retrieve] “What is the minimum share of classes I must attend?” — evidence first found at rank 6 (beyond top 5)
    - rank 1 attendance_regulations score 0.433: “may apply for condonation to the Dean of Academics within three days of the publication of…”
    - rank 2 database_systems_syllabus score 0.365: “Database Systems Course Syllabus. This course carries 3 credits. Students learn the relati…”
    - rank 3 attendance_regulations score 0.363: “supported by a certificate from a registered medical practitioner. For engineering student…”
- **U01** [no_evidence] “What is the dress code for the convocation ceremony?” — 5 of the top 5 chunks pass the relevance floor (best 0.47, attendance_regulations)
    - rank 1 attendance_regulations score 0.471: “supported by a certificate from a registered medical practitioner. For engineering student…”
    - rank 2 grading_policy score 0.450: “courses in which a student has been penalised for malpractice. Students who fail to earn t…”
    - rank 3 grading_policy score 0.445: “of at least 6.0 at the end of the programme to be awarded the degree. A student may improv…”
- **U02** [no_evidence] “Who is the current vice chancellor of the university?” — 5 of the top 5 chunks pass the relevance floor (best 0.53, attendance_regulations)
    - rank 1 attendance_regulations score 0.534: “supported by a certificate from a registered medical practitioner. For engineering student…”
    - rank 2 grading_policy score 0.497: “of at least 6.0 at the end of the programme to be awarded the degree. A student may improv…”
    - rank 3 machine_learning_notes score 0.488: “well a model generalises by training on several different splits of the data. Gradient des…”
- **U03** [no_evidence] “What is the Wi-Fi password in the library?” — 5 of the top 5 chunks pass the relevance floor (best 0.50, attendance_regulations)
    - rank 1 attendance_regulations score 0.503: “supported by a certificate from a registered medical practitioner. For engineering student…”
    - rank 2 machine_learning_notes score 0.488: “well a model generalises by training on several different splits of the data. Gradient des…”
    - rank 3 examination_rules score 0.476: “paper. Revised marks replace the original marks even when they are lower. Students must ca…”
- **U04** [no_evidence] “What is the average placement salary for computer science graduates?” — 4 of the top 5 chunks pass the relevance floor (best 0.35, attendance_regulations)
    - rank 1 attendance_regulations score 0.346: “may apply for condonation to the Dean of Academics within three days of the publication of…”
    - rank 2 attendance_regulations score 0.330: “supported by a certificate from a registered medical practitioner. For engineering student…”
    - rank 3 database_systems_syllabus score 0.290: “working day of the twelfth week. Late submission of the laboratory record attracts a penal…”
- **U05** [no_evidence] “How do I apply for a student visa to study abroad?” — 4 of the top 5 chunks pass the relevance floor (best 0.29, grading_policy)
    - rank 1 grading_policy score 0.288: “of at least 6.0 at the end of the programme to be awarded the degree. A student may improv…”
    - rank 2 examination_rules score 0.280: “Examination Rules. A student must secure a minimum of 40 percent marks in each course to p…”
    - rank 3 attendance_regulations score 0.278: “Attendance Regulations. Every student must maintain at least 75 percent attendance in each…”
- **U06** [no_evidence] “What is the bus fare from the city to the campus?” — 5 of the top 5 chunks pass the relevance floor (best 0.58, machine_learning_notes)
    - rank 1 machine_learning_notes score 0.578: “well a model generalises by training on several different splits of the data. Gradient des…”
    - rank 2 examination_rules score 0.540: “paper. Revised marks replace the original marks even when they are lower. Students must ca…”
    - rank 3 grading_policy score 0.506: “courses in which a student has been penalised for malpractice. Students who fail to earn t…”
- **U07** [no_evidence] “What is the capital of France?” — 5 of the top 5 chunks pass the relevance floor (best 0.46, database_systems_syllabus)
    - rank 1 database_systems_syllabus score 0.458: “working day of the twelfth week. Late submission of the laboratory record attracts a penal…”
    - rank 2 attendance_regulations score 0.447: “may apply for condonation to the Dean of Academics within three days of the publication of…”
    - rank 3 attendance_regulations score 0.426: “supported by a certificate from a registered medical practitioner. For engineering student…”
- **U08** [no_evidence] “What is the minimum passing score for the university entrance test?” — 5 of the top 5 chunks pass the relevance floor (best 0.49, attendance_regulations)
    - rank 1 attendance_regulations score 0.492: “supported by a certificate from a registered medical practitioner. For engineering student…”
    - rank 2 grading_policy score 0.413: “courses in which a student has been penalised for malpractice. Students who fail to earn t…”
    - rank 3 grading_policy score 0.409: “of at least 6.0 at the end of the programme to be awarded the degree. A student may improv…”
- **U09** [no_evidence] “Explain the history of the founding of the university.” — 5 of the top 5 chunks pass the relevance floor (best 0.63, attendance_regulations)
    - rank 1 attendance_regulations score 0.632: “supported by a certificate from a registered medical practitioner. For engineering student…”
    - rank 2 database_systems_syllabus score 0.630: “Database Systems Course Syllabus. This course carries 3 credits. Students learn the relati…”
    - rank 3 machine_learning_notes score 0.619: “well a model generalises by training on several different splits of the data. Gradient des…”
- **U10** [no_evidence] “What is the monthly stipend for PhD scholars?” — 4 of the top 5 chunks pass the relevance floor (best 0.31, thesis_submission_guidelines)
    - rank 1 thesis_submission_guidelines score 0.307: “signed by the supervisor and a certificate from the supervisor confirming that the work is…”
    - rank 2 library_services score 0.299: “Library Services. Members may borrow up to four books at a time for a period of 14 days. A…”
    - rank 3 library_services score 0.283: “at the current market price. Silence must be maintained in the reading rooms and food is n…”
- **U11** [no_evidence] “What is the salary of the Registrar?” — 5 of the top 5 chunks pass the relevance floor (best 0.54, fee_structure)
    - rank 1 fee_structure score 0.541: “scholarships are exempt from a part of the tuition fee as decided by the scholarship commi…”
    - rank 2 machine_learning_notes score 0.539: “well a model generalises by training on several different splits of the data. Gradient des…”
    - rank 3 attendance_regulations score 0.521: “supported by a certificate from a registered medical practitioner. For engineering student…”
- **U12** [no_evidence] “How many students are enrolled in the engineering department?” — 5 of the top 5 chunks pass the relevance floor (best 0.45, attendance_regulations)
    - rank 1 attendance_regulations score 0.452: “supported by a certificate from a registered medical practitioner. For engineering student…”
    - rank 2 grading_policy score 0.398: “courses in which a student has been penalised for malpractice. Students who fail to earn t…”
    - rank 3 examination_rules score 0.340: “paper. Revised marks replace the original marks even when they are lower. Students must ca…”

## 8. Observed weaknesses (data-derived; recommendations are in docs/RETRIEVAL_RECOMMENDATIONS.md)

- Paraphrased questions: Hit@5 5/7 vs direct wording 24/28.
- Rank 1 is not always the right chunk: Hit@1 22/39 vs Hit@5 33/39.
- The score gap between answerable (0.41) and unsupported (0.48) questions is the margin any floor has to work with.
- 12/12 unsupported questions pass the floor; abstention then depends on later stages.

## 9. Limits of this evaluation

Synthetic, author-written documents (12) and questions (64); one author wrote both, so the questions are easier than real ones in wording but also lack real-document noise (tables, OCR errors, long PDFs). The default embedder is lexical. Chunk size is an evaluation setting. Small samples: read the confidence intervals, not just the point values. No claim is made about production accuracy.
