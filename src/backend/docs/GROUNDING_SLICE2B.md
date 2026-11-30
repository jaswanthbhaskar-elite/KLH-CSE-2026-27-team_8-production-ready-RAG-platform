# Grounding — Slice 2b: answer validation

Status: implemented and tested. **`GROUNDING_MODE=shadow` remains the default**: validation runs, is logged, and
changes nothing the user sees. `GROUNDING_MODE=enforce` withholds any generated answer that fails validation.

## What this is, and what it is not
Everything here is a **deterministic, rule-based structural consistency check** built on the Slice 1 fact extractor
and the Slice 2a scope matcher. It is **not** semantic entailment and **not** verification that anything is true:
a sentence that passes says "a rule in the evidence has the same relation, value, unit, comparator, scope and
negation, with its conditions present", nothing more. Anything the rules cannot parse or attach unambiguously fails
closed. No LLM verifier, no network, no paid service, no embedding model is used. Allowed levels: `slot_consistent`,
`quoted`, `unchecked` (never "verified").

## Flow in `/query` (new steps in bold)
rate limit → purpose → RBAC → retrieval → relevance floor → grounding gate (2a) →
**non-value question in enforce mode: extractive answer, no model call** → A1 slot → generation (A2 budget) →
insufficient / uncited checks (unchanged) → **answer validation** → answered, or **withheld**.

Nothing before the gate changed. Validation runs after the A1 slot is released, so a rejected answer never holds a slot.

## What is checked (`grounding/validate.py`)
The answer (citation markers `[n]` removed) is split into sentences. **Every** sentence must be one of:

| kind | meaning |
|---|---|
| claim (`slot_consistent`) | the sentence's value claim is matched by `match.assess` against the evidence the model was given: same relation, value type, bound, unit, scope (Slice 2a rules, no assumed hierarchy), not negated, most specific rule wins, equal-specificity conflict ⇒ reject |
| quoted | the sentence appears word for word (case and punctuation ignored, ≥ 4 words or a whole sentence) in an evidence sentence, and carries no value claim that fails the claim check |
| unchecked | anything else ⇒ **rejects the whole answer** |

Additional rules (any failure rejects the whole answer):

* every number in the answer must exist in the evidence (`number_not_in_evidence`);
* a value claim whose relation cannot be identified is rejected unless the sentence is a verbatim quote (`claim_unresolved`);
* negated claims are rejected unless quoted word for word (`claim_negated`);
* comparator direction and strictness must agree ("at least" ≠ "more than" ≠ "at most") (`comparator_mismatch`);
* a claim sentence may not add content words that neither its supporting evidence sentence nor the question contains
  (`unexplained_content`). This keyword check is a **necessary** condition only, never sufficient for support;
* conditions of the rule that answers the question must appear in the answer (`condition_omitted`): verbatim or ≥ 80 % of
  the condition's content words plus a conditional marker. This tests presence, not that the condition is applied correctly;
* scope exceptions (narrower, other-group or unknown-group values that differ) must be mentioned (`exception_omitted`);
* for a value question, at least one claim must state the value the question's scope selects (`no_claim_for_question`);
* citations: the model must cite, a cited passage must hold the supporting sentence, and **every** claim must be supported
  by a cited passage (`citation_mismatch`: `no_citation`, `no_cited_passage_supports_answer`, `claim_not_in_cited_passage`);
* conflicting evidence (equal specificity) or unknown cohorts in evidence or claim ⇒ reject (never chosen, never general).

If the validator itself fails (any exception) the outcome is `error`: shadow logs it; enforce fails closed.

## Enforce-mode behaviour
| situation | response |
|---|---|
| gate refuses | `refused` / `insufficient_context` (2a, unchanged), model not called |
| gate conflict | `needs_review` / `conflicting_evidence`, model not called |
| non-value question (D2) | `answered`, **no model call**: up to 3 exact sentences quoted from the retrieved passages, a header saying they are quoted and not checked to answer the question, citations whose excerpt is the quoted sentence. If no sentence mentions enough of the question's terms: `refused` / `insufficient_context` |
| validation rejects | `needs_review` / `unsupported_answer`, answer withheld, sources listed |
| validator error | `needs_review` / `validation_error` |
| accepted | the model's answer, **citations rebuilt from the exact supporting sentences** (unused citations dropped); a "General rule" label is placed in front when the answer uses a general rule for a subgroup (D1) |

The response schema is unchanged (the label is part of the answer text), so the frontend needs no change.

## Audit fields (flat, text-free; added to the existing `/query` event)
`grounding_action` (`passthrough` | `served` | `withheld` | `extractive` | `refused`), `grounding_val_outcome`
(`accepted` | `rejected` | `error`), `_reason`, `_detail`, `_level`, `_sentences`, `_claims`, `_claims_ok`, `_quoted`,
`_unchecked`, `_cited`, `_cited_ok`, `_unused_citations`, `_conditions_missing`, `_exceptions_missing`, `_evidence_hits`,
`_general_rule`; extractive: `grounding_extract_sentences`, `_considered`, `_reason`. Codes and counts only.

### Reason codes
`claim_unsupported` (detail: `relation_mismatch`, `value_mismatch`, `number_not_in_evidence`, `comparator_mismatch`,
`claim_negated`, `conflicting_evidence`, `scope_narrower`, `scope_other_group`, `scope_unrecognised_fact`,
`scope_unrecognised_question`, `no_facts`, …) · `claim_unresolved` · `unchecked_statement` · `unexplained_content` ·
`condition_omitted` · `exception_omitted` · `no_claim_for_question` · `question_not_supported` · `citation_mismatch` ·
`empty_answer` · `validator_error`.

## Measurements (author-written, synthetic: they describe this set only)
* Answer set (`tests/test_grounding_answer_set.py`): **0 / 27 wrong answers accepted** (wrong value, subject, comparator,
  unit, negation, invented claims) plus wrong/missing-citation cases for every seed; **16 / 21 plausible correct answers
  accepted**. The 5 rejections are listed in the test: the relation is not named the way the lexicon names it, words are
  reordered, or the answer uses a verb the evidence lacks. That is a recall cost, never a safety gap.
* Mutation testing (`tools/grounding_mutation.py`): 66 mutants, 65 killed (98.5 %). The survivor (M08) is the Slice 1 one.
* Validator cost: about 1.3 ms for a short answer over one short chunk (this sandbox).
* No measurement on real model output or real university documents exists yet.

## Things that could not be implemented safely (and what was done instead)
1. **Checking arbitrary prose.** Without a model or a semantic parser, a sentence with no value and no word-for-word match
   cannot be checked. It is `unchecked`, so it rejects the answer. Paraphrased explanations are therefore never accepted;
   non-value questions are served by quoting instead (D2).
2. **Claims about relations outside the 35-relation lexicon** fail closed (`claim_unresolved` / `relation_not_identified`).
3. **No prompt change.** `llm/prompt.py` was not touched (A2 sends it in full and tests pin it). The validator does not rely
   on the model's cooperation; a prompt asking for one fact per sentence in the evidence's words would raise acceptance and
   is a possible later step.
4. **Evidence = what was supplied.** Validation uses the passages given to the model. If A2 shortened a passage, the check
   uses the full window text given to `generate`; the facts always come from retrieved, authorised text.
5. **Shadow mode** validates whole chunks (what the model saw in shadow), so its numbers approximate, not equal, enforce mode.
6. **No scope hierarchy is assumed** (D3): "B.Tech" is not "engineering" until `scope_hierarchy.json` says so with a named,
   dated confirmation.
7. The frontend labels an extractive answer "Answered" (it has no model name). Showing a distinct "Quoted passages" label is
   a small frontend change that was not made (out of scope).

## Intentional changes versus Slice 2a
* Enforce mode, non-value questions: 2a returned `needs_review/extractive_unavailable`; 2b returns the extractive answer.
  `test_enforce_non_value_questions_get_quoted_sentences_and_no_model_call` replaces the 2a placeholder test.
* The 2a test stub now answers with a grounded sentence, because enforce mode (rightly) rejects the old ungrounded
  "Stub answer".
* `grounding/__init__.py` docstring updated (main.py imports the package since 2a).

## Not touched
Database, FAISS indexes, keys, `.env`, auth/MFA, RBAC modules, A1 gate, A2 budget (`llm/*`), `schemas.py`, the frontend.

## Follow-up: short answers (value-only)
A correct bare value such as `75 percent` (question: "What is the minimum attendance requirement?") used to be rejected with
`claim_unresolved / relation_not_identified`, because the answer itself names no relation. It now **inherits the relation (and the
asked scope) from the question**, only when all of these hold; otherwise nothing is inherited and the answer is rejected as before:

* the sentence is one bare value: no content word besides the value, its unit and bound words (`75 percent`, `75%`, `At least 75 percent`);
* the question is a value question that resolves to exactly one relation, with no unrecognised scope, and the value is of a type that relation can answer;
* the value is not negated, conditional, scoped or part of a list (two values in one answer do not inherit);
* **exactly one distinct evidence sentence supports it** (the same sentence repeated in overlapping chunks counts once; two different sentences
  stating the value reject it as `value_only_ambiguous`).

The inherited claim then passes through every ordinary check: relation/value/unit/comparator match, negation, scope (Slice 2a rules, no assumed
hierarchy), equal-specificity conflicts, conditions, scope exceptions and citations (`grounding_val_value_only` counts how many bare values were read this way).
Rejected as before: a wrong value (`80 percent`), a value belonging to another relation (the passing-score question answered `75 percent`), conflicting
evidence, a missing or wrong citation, a missing condition or exception, a narrower-scope or unknown-group rule.

**Related change (`grounding/lexicon.py`).** The reported evidence sentence says "...requirement **for this test document** is 75 percent", which the Slice 2a
scope detector treated as an unknown group and failed closed. A reference to the document itself is now recognised, narrowly: a demonstrative
(this/that/these/those/the), optional words from a fixed list (test, sample, current, above, following, attached, ...), then a document noun (document, policy,
regulation(s), handbook, manual, guideline(s), section, ...). `for this test document` and `in the above policy` are no longer unknown groups;
`for the Pharmacy handbook`, `for test students`, `for this test course` and `for the Dental regulations` still are.

Tests: `tests/test_grounding_short_answer.py` (42). Mutation testing with the new mutants: 73 mutants, 72 killed (98.6%); the survivor is the Slice 1 M08.
Known limit: a bare value with a condition attached in the same sentence ("75 percent unless ...") is not a bare value and is not inherited; the full
evidence sentence, quoted word for word, is accepted instead.
