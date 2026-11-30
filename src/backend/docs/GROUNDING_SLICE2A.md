# Grounding gate — Slice 2a

Status: implemented and tested; **shadow mode by default**. Slice 2b (claim checking, prompt rules, extractive
composer, citation rebuild, schema fields) and the frontend are **not** implemented.

## What this is, and is not
Rule-based **structural consistency checks**: does a retrieved sentence state a value of the same relation, value
type, bound and scope as the question? They are **not** semantic entailment and **not** verification that any
statement is true. Allowed level names: `slot_consistent`, `quoted`, `unchecked`.

## Where it runs
`/query` → rate limit → purpose → RBAC scope → retrieval → relevance floor → **grounding gate (4b)** → A1 slot →
generator (A2 budget) → existing decision logic. Nothing before 4b changed; the gate runs before a generation
slot is taken, so a refusal costs no slot and no Ollama call.

## Decisions implemented
| | |
|---|---|
| D1 | General rule answers a subgroup question; `answer_scope = "general_rule"` (label is carried in the audit; user-visible label is Slice 2b). |
| D2 | Non-value questions: `extractive_only`. In enforce mode they return `needs_review/extractive_unavailable` (the extractive composer is Slice 2b). **Superseded in 2b**: enforce mode now returns quoted sentences (see GROUNDING_SLICE2B.md). |
| D3 | No assumed hierarchy. `grounding/scope_hierarchy.json` is empty; entries need `confirmed_by` and `confirmed_on` (YYYY-MM-DD), known tags, no cycles. Unknown cohorts (question or fact, including subject position such as "Pharmacy students must…") fail closed and are never general. |
| D4 | `GROUNDING_MODE` defaults to `shadow`. Invalid values mean shadow with `grounding_mode_valid=false`. No off switch. |
| D5 | Equal-specificity different values → `conflict`; nothing is chosen. |
| D6 | No deterministic fallback; the gate never answers. |
| D7 | Claim rejection is Slice 2b. |

## Scope rules
A fact applies if its tags ⊆ closure(question tags); a fact with no tags applies to all. The most specific applicable
fact wins. Narrower / other-group / unknown-group facts are excluded and, if their value differs, reported as scope
exceptions. Reasons: `scope_narrower`, `scope_other_group`, `scope_unrecognised_fact`, `scope_unrecognised_question`.

## Modes
- `shadow`: run, log `grounding_*` audit fields, change nothing the user sees (original passages go to the model).
- `enforce`: `pass` → model receives evidence windows (matching sentence ± 1); `refuse` → HTTP `refused/insufficient_context`;
  `conflict` → `needs_review/conflicting_evidence`; `extractive_only` → `needs_review/extractive_unavailable`;
  `error` → `needs_review/grounding_error`. Model not called in any refusal path.

## Audit fields (flat, scalar, codes only; never question/passage/answer text)
`grounding_mode, _enforced, _mode_valid, _decision, _reason, _qtype, _relation, _answer_scope, _closest_relation, _hits,
_facts, _facts_resolved, _applicable, _exceptions, _conflicting, _windows, _has_conditions, _has_scope_exceptions`.
`governance/audit.py` drops any `grounding_*` string value that is not made of letters, digits and `_.:-`.

### Relation codes
| code | relation |
|---|---|
| R01 | attendance_minimum |
| R02 | attendance_absence_maximum |
| R03 | attendance_condonation_limit |
| R04 | pass_mark |
| R05 | cgpa_minimum |
| R06 | sgpa_minimum |
| R07 | credits_graduation |
| R08 | credits_per_semester |
| R09 | fee_tuition |
| R10 | fee_exam |
| R11 | fee_hostel |
| R12 | fee_application |
| R13 | fee_registration |
| R14 | fee_admission |
| R15 | fee_late |
| R16 | fee_library_fine |
| R17 | fee_revaluation |
| R18 | fee_deadline |
| R19 | registration_deadline |
| R20 | admission_deadline |
| R21 | application_deadline |
| R22 | exam_form_deadline |
| R23 | exam_date |
| R24 | semester_start_date |
| R25 | revaluation_window |
| R26 | attempts_maximum |
| R27 | programme_duration |
| R28 | age_limit |
| R29 | admission_min_percentage |
| R30 | scholarship_cgpa_minimum |
| R31 | scholarship_percentage_minimum |
| R32 | library_borrow_limit |
| R33 | library_loan_period |
| R34 | internal_weightage |
| R35 | external_weightage |

## Limitations
- Lexicon covers 35 relations; others fail closed (`unknown_relation`).
- No confirmed scope hierarchy exists, so B.Tech vs "engineering" is "other group" until the university confirms it.
- Evidence is synthetic/author-written for the Slice 1 numbers; real-document false-rejection rate is unmeasured.
- Non-dataclass hit objects are passed to the model unwindowed (production `RetrievedChunk` is a dataclass).
- Enforce mode on 2a refuses all non-value questions; do not enable it in production until 2b.

## Intentional changes versus Slice 1 expectations
`neg_scope_missing` (12 mutation cases) became `pos_general_for_subgroup` (supported, `general_rule`); `neg_conflict` and
the golden `conflict` cases now expect `conflict` (13 golden labels carry `gold_revised`); isolation tests now allow
`grounding/config.py` to read `GROUNDING_MODE` and `main.py` to import the package. No test was weakened to pass.
