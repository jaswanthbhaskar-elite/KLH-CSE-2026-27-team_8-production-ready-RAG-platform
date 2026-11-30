# Grounding Slice 1: offline measurement report

Synthetic, author-written data. The golden and mutation sets were written alongside the extractor (optimistic). The holdout set was written first and run once before any change driven by it; its first-run numbers are quoted below. Nothing here is a claim about real documents.

## 1. Accuracy by parser (golden set)

| parser / stage | cases | pass | accuracy |
|---|---|---|---|
| facts | 64 | 62 | 96.9% |
| question | 35 | 34 | 97.1% |
| split | 20 | 20 | 100.0% |
| support | 51 | 48 | 94.1% |
| values | 69 | 69 | 100.0% |

## 2. Accuracy by category (golden set)

| kind | category | cases | pass | accuracy | known limitations |
|---|---|---|---|---|---|
| facts | adversarial_distractor | 4 | 3 | 75.0% | 1 (1 fail) |
| facts | adversarial_relation_swap | 4 | 4 | 100.0% | 0 |
| facts | ambiguous_coordination | 4 | 4 | 100.0% | 0 |
| facts | ambiguous_stacked | 2 | 2 | 100.0% | 0 |
| facts | ambiguous_unknown | 6 | 6 | 100.0% | 0 |
| facts | comparator_bound | 3 | 3 | 100.0% | 0 |
| facts | condition | 4 | 4 | 100.0% | 0 |
| facts | deadline | 3 | 3 | 100.0% | 0 |
| facts | loose | 2 | 2 | 100.0% | 1 (0 fail) |
| facts | multi_relation | 1 | 1 | 100.0% | 0 |
| facts | negation | 3 | 3 | 100.0% | 1 (0 fail) |
| facts | no_value | 1 | 1 | 100.0% | 0 |
| facts | range | 1 | 1 | 100.0% | 0 |
| facts | reference_ignored | 2 | 2 | 100.0% | 0 |
| facts | scope | 4 | 3 | 75.0% | 1 (1 fail) |
| facts | strong | 14 | 14 | 100.0% | 1 (0 fail) |
| facts | tabular | 2 | 2 | 100.0% | 0 |
| facts | two_values_one_head | 1 | 1 | 100.0% | 1 (0 fail) |
| facts | type_conflict | 3 | 3 | 100.0% | 0 |
| question | ambiguous | 1 | 1 | 100.0% | 0 |
| question | bound_conflict | 1 | 1 | 100.0% | 0 |
| question | definition | 1 | 1 | 100.0% | 0 |
| question | entity | 2 | 2 | 100.0% | 0 |
| question | longest_wins | 2 | 2 | 100.0% | 0 |
| question | open | 1 | 1 | 100.0% | 0 |
| question | procedure | 2 | 2 | 100.0% | 0 |
| question | qualifier | 2 | 2 | 100.0% | 0 |
| question | unknown | 4 | 4 | 100.0% | 0 |
| question | value | 16 | 15 | 93.8% | 1 (1 fail) |
| question | value_type_conflict | 1 | 1 | 100.0% | 0 |
| question | yesno | 2 | 2 | 100.0% | 0 |
| split | split_abbrev | 1 | 1 | 100.0% | 0 |
| split | split_basic | 1 | 1 | 100.0% | 0 |
| split | split_bullets | 1 | 1 | 100.0% | 0 |
| split | split_decimal | 1 | 1 | 100.0% | 0 |
| split | split_eg | 1 | 1 | 100.0% | 0 |
| split | split_empty | 1 | 1 | 100.0% | 0 |
| split | split_exclaim | 1 | 1 | 100.0% | 0 |
| split | split_heading | 1 | 1 | 100.0% | 0 |
| split | split_initials | 1 | 1 | 100.0% | 0 |
| split | split_lowercase_after | 1 | 1 | 100.0% | 1 (0 fail) |
| split | split_money | 1 | 1 | 100.0% | 0 |
| split | split_no_number | 1 | 1 | 100.0% | 0 |
| split | split_no_terminal | 1 | 1 | 100.0% | 0 |
| split | split_numbered | 1 | 1 | 100.0% | 0 |
| split | split_paragraphs | 1 | 1 | 100.0% | 0 |
| split | split_question | 1 | 1 | 100.0% | 0 |
| split | split_quote | 1 | 1 | 100.0% | 0 |
| split | split_unicode_bullet | 1 | 1 | 100.0% | 0 |
| split | split_whitespace | 1 | 1 | 100.0% | 0 |
| split | split_wrapped | 1 | 1 | 100.0% | 0 |
| support | ambiguous_question | 1 | 1 | 100.0% | 0 |
| support | bound | 4 | 4 | 100.0% | 0 |
| support | condition | 2 | 2 | 100.0% | 0 |
| support | conflict | 2 | 2 | 100.0% | 0 |
| support | empty | 1 | 1 | 100.0% | 0 |
| support | heading_scope | 1 | 1 | 100.0% | 0 |
| support | incident | 7 | 7 | 100.0% | 0 |
| support | injection | 2 | 2 | 100.0% | 0 |
| support | negation | 1 | 1 | 100.0% | 0 |
| support | no_value_in_doc | 1 | 1 | 100.0% | 0 |
| support | non_value | 2 | 2 | 100.0% | 0 |
| support | paraphrase_out_of_lexicon | 2 | 0 | 0.0% | 2 (2 fail) |
| support | relation_swap | 5 | 5 | 100.0% | 0 |
| support | same_number | 3 | 3 | 100.0% | 0 |
| support | scope | 4 | 4 | 100.0% | 0 |
| support | supported | 9 | 9 | 100.0% | 0 |
| support | table | 1 | 0 | 0.0% | 1 (1 fail) |
| support | unknown_question | 3 | 3 | 100.0% | 0 |
| values | comparator | 16 | 16 | 100.0% | 0 |
| values | date | 8 | 8 | 100.0% | 0 |
| values | date_ambiguous | 1 | 1 | 100.0% | 0 |
| values | date_invalid | 2 | 2 | 100.0% | 0 |
| values | date_lowercase_may | 1 | 1 | 100.0% | 0 |
| values | duration | 5 | 5 | 100.0% | 0 |
| values | money | 7 | 7 | 100.0% | 0 |
| values | multi | 2 | 2 | 100.0% | 0 |
| values | number_unit | 4 | 4 | 100.0% | 0 |
| values | number_word | 4 | 4 | 100.0% | 0 |
| values | percent | 4 | 4 | 100.0% | 0 |
| values | percent_word | 2 | 2 | 100.0% | 0 |
| values | plain | 1 | 1 | 100.0% | 0 |
| values | range | 2 | 2 | 100.0% | 0 |
| values | ratio | 2 | 2 | 100.0% | 0 |
| values | reference | 8 | 8 | 100.0% | 0 |

## 3. Fact attachment: false positives and false negatives (golden set)

| fact-level outcome (value -> relation) | count |
|---|---|
| correct relation assigned | 40 |
| correctly left unassigned (fail closed) | 30 |
| false negative: gold relation, left unassigned | 2 |
| false positive, WRONG relation | 0 |
| false positive, spurious (gold: none) | 0 |

Wrong/spurious attachment rate among assigned facts: 0/40 = 0.0% (95% CI [0.0%, 8.8%])
False-negative rate among gold-positive facts (fail-closed misses): 2/42 = 4.8%
Spurious-assignment rate among gold-negative facts: 0/30 = 0.0% (95% CI [0.0%, 11.6%])

## 4. False acceptance / false rejection, end-to-end structural matcher

**Golden support cases** (28 must-abstain, 21 answerable)

| predicate | false acceptance (95% two-sided exact CI) | false rejection (95% CI) |
|---|---|---|
| structural matcher (this package) | 0/28 = 0.0% [0.0%, 12.3%] | 3/21 = 14.3% [3.0%, 36.3%] |
| naive keyword + number-present baseline | 15/28 = 53.6% [33.9%, 72.5%] | 2/21 = 9.5% [1.2%, 30.4%] |

One-sided 95% upper bound on false acceptance with 0/28: 10.15%.

**Holdout (current)** (13 must-abstain, 26 answerable)

| predicate | false acceptance (95% two-sided exact CI) | false rejection (95% CI) |
|---|---|---|
| structural matcher (this package) | 0/13 = 0.0% [0.0%, 24.7%] | 7/26 = 26.9% [11.6%, 47.8%] |
| naive keyword + number-present baseline | 11/13 = 84.6% [54.6%, 98.1%] | 5/26 = 19.2% [6.6%, 39.4%] |

One-sided 95% upper bound on false acceptance with 0/13: 20.58%.

**Generated mutation set** (253 must-abstain, 179 answerable)

| predicate | false acceptance (95% two-sided exact CI) | false rejection (95% CI) |
|---|---|---|
| structural matcher (this package) | 0/253 = 0.0% [0.0%, 1.4%] | 0/179 = 0.0% [0.0%, 2.0%] |
| naive keyword + number-present baseline | 94/253 = 37.2% [31.2%, 43.4%] | 3/179 = 1.7% [0.3%, 4.8%] |

One-sided 95% upper bound on false acceptance with 0/253: 1.18%.

**All support cases pooled** (294 must-abstain, 226 answerable)

| predicate | false acceptance (95% two-sided exact CI) | false rejection (95% CI) |
|---|---|---|
| structural matcher (this package) | 0/294 = 0.0% [0.0%, 1.2%] | 10/226 = 4.4% [2.1%, 8.0%] |
| naive keyword + number-present baseline | 120/294 = 40.8% [35.1%, 46.7%] | 10/226 = 4.4% [2.1%, 8.0%] |

One-sided 95% upper bound on false acceptance with 0/294: 1.01%.

Holdout FIRST RUN (recorded before any holdout-driven change): 39 cases, false acceptance 3/22, false rejection 2/17 (naive baseline false acceptance 16/22). Of the 3 acceptances, 2 were my own wrong gold labels (disclosed in the file as `gold_revised`) and 1 was a real gap (an exception for a narrower scope was not flagged); the 2 rejections were a real defect (`only if` clauses) and a real defect (an `of which` clause leaking scope). Both defects and the exception flag were fixed afterwards, so the holdout is now development data and a new unseen set is needed. Gold labels were also corrected in the other direction afterwards: 9 cases whose document DOES answer the question had been labelled unsupported (which hid false rejections) and were relabelled supported (marked `gold_revised`). The numbers below use the corrected labels.

## 5. Mutation categories (generated set)

| kind | category | cases | pass | accuracy | known limitations |
|---|---|---|---|---|---|
| support | neg_conditional_value | 12 | 12 | 100.0% | 0 |
| support | neg_conflict | 1 | 1 | 100.0% | 0 |
| support | neg_empty | 12 | 12 | 100.0% | 0 |
| support | neg_injection | 12 | 12 | 100.0% | 0 |
| support | neg_negated | 12 | 12 | 100.0% | 0 |
| support | neg_no_head | 24 | 24 | 100.0% | 0 |
| support | neg_no_value | 12 | 12 | 100.0% | 0 |
| support | neg_relation_swap | 132 | 132 | 100.0% | 0 |
| support | neg_scope_missing | 12 | 12 | 100.0% | 0 |
| support | neg_scope_narrower | 12 | 12 | 100.0% | 0 |
| support | neg_type_swap | 12 | 12 | 100.0% | 0 |
| support | pos_distractor | 132 | 132 | 100.0% | 0 |
| support | pos_template | 35 | 35 | 100.0% | 0 |
| support | pos_value_format | 12 | 12 | 100.0% | 0 |

## 6. Examples

**Failures on golden (all are documented known limitations):**

- `g105` [question/value] (known limitation) `How many books can I borrow?` -> got unrec=() qtype=value status=unknown rel=None q=[]
- `g145` [facts/adversarial_distractor] (known limitation) `The tuition fee for attendance-based scholars is Rs. 30,000.` -> 'Rs. 30,000'->None(ambiguous)
- `g161` [facts/scope] (known limitation) `Theory courses need 75 percent attendance, while lab courses need 80 percent.` -> '75 percent'->attendance_minimum(resolved); '80 percent'->None(unknown)
- `g234` [support/paraphrase_out_of_lexicon] (known limitation) `Students need to be present in 75 percent of classes.` -> pred=unsupported reasons=['unknown_relation'] closest=None
- `g235` [support/paraphrase_out_of_lexicon] (known limitation) `A student clears a subject on scoring 40 marks.` -> pred=unsupported reasons=['unknown_relation'] closest=None
- `g238` [support/table] (known limitation) `| Attendance | 75 percent |` -> pred=unsupported reasons=['fact_tabular'] closest=None

**Failures on holdout:**

- `h001` [support/h_natural] (known limitation) `As per Ordinance 7, a candidate shall be eligible to appear in the end-semester examinatio` -> pred=unsupported reasons=['scope_unrecognised_fact'] closest=None
- `h013` [support/h_trap_no_head] (known limitation) `Fees must be remitted on or before 30 June 2026 failing which a late fee of Rs. 1,000 will` -> pred=unsupported reasons=['relation_mismatch'] closest=fee_late
- `h017` [support/h_trap_no_head] (known limitation) `To be awarded the degree, a student must earn a minimum of 160 credits, including 12 credi` -> pred=unsupported reasons=['fact_unknown'] closest=None
- `h021` [support/h_trap_no_head] (known limitation) `Merit scholarship is awarded to students with a CGPA of 9.0 and above.` -> pred=unsupported reasons=['relation_mismatch'] closest=cgpa_minimum
- `h027` [support/h_trap_no_head] (known limitation) `Undergraduate students may borrow up to 4 books at a time.` -> pred=unsupported reasons=['fact_unknown'] closest=None
- `h032` [support/h_paraphrase_fr] (known limitation) `It is mandatory for all students to attend at least 75% of the classes conducted.` -> pred=unsupported reasons=['fact_unknown'] closest=None
- `h033` [support/h_paraphrase_fr] (known limitation) `A candidate shall be declared to have passed a course if the candidate secures 40% of the ` -> pred=unsupported reasons=['fact_unknown'] closest=None

**Naive baseline wrongly accepting (what the structural matcher refuses):**

- `What is the tuition fee?` vs `The hostel fee is Rs. 60,000.` -> matcher: pred=unsupported reasons=['relation_mismatch'] closest=fee_hostel
- `What is the examination fee?` vs `The application fee is Rs. 500. The late fee is Rs. 100.` -> matcher: pred=unsupported reasons=['relation_mismatch'] closest=fee_application
- `What is the minimum attendance requirement?` vs `Lab courses need 80 percent attendance.` -> matcher: pred=unsupported reasons=['scope_narrower'] closest=None
- `What is the minimum attendance for lab courses?` vs `Theory courses need 75 percent attendance.` -> matcher: pred=unsupported reasons=['scope_narrower', 'scope_missing'] closest=None
- `What is the tuition fee?` vs `Hostel students pay a tuition fee of Rs. 70,000.` -> matcher: pred=unsupported reasons=['scope_narrower'] closest=None
- `What is the maximum credits per semester?` vs `The minimum credits per semester is 16.` -> matcher: pred=unsupported reasons=['bound_mismatch'] closest=None

## 7. Timing

fact extraction per passage (509 passages, mostly 1-3 sentences): median 0.20 ms, p95 0.41 ms; question frame: median 0.069 ms, p95 0.101 ms (this sandbox, single thread; not a production latency claim)
