# Grounding (Slice 1: offline parsers and measurement)

Status: **Slice 1 only.** Nothing in this package is called by `/query`, `main.py`, `llm/`, the frontend, the
database or the indexes. `tests/test_grounding_isolation.py` fails if that changes.

## What the checks are, and are not

* They are a **rule-based structural consistency check**: a question is reduced to (relation, value type, scope,
  bound), a sentence is reduced to facts (value, relation, comparator, bound, scope, conditions, negation), and the two
  are compared by relation id, never by word overlap.
* `slot_consistent` means only: same relation id, compatible value type/scope/bound, fact asserted (not negated, not
  inside a condition clause), attached by the conservative rules. It is **not semantic entailment**, not a proof that
  the answer or the document is true, and not "verified".
* Keyword overlap and verbatim-quote presence are necessary safeguards only; nothing here reports support on them.
* Anything unknown or ambiguous **fails closed**: no relation, no support, with a reason code.

## Modules (`src/backend/grounding/`)

| module | role |
|---|---|
| `text.py` | sentence splitting with exact offsets; tokens; number/unit/comparator/date normalisation |
| `relations.json`, `lexicon.py` | 35-relation university lexicon (a DRAFT that needs domain-owner review), scope tags, longest-phrase matching |
| `question.py` | question frame: type, relation status, value types, bound, qualifiers, unrecognised scope |
| `facts.py` | sentence -> facts with strong / loose / failed-closed attachment |
| `match.py` | offline frame-vs-facts assessment with reason codes (evaluation helper) |
| `evalkit.py` | case loader, mutation case generator, scoring, exact confidence intervals |

## Attachment rules (facts.py)

* **strong**: a lexicon head sits next to the value, separated by at most 4 closed-class filler words, on one side only,
  with no coordinated rival head.
* **loose**: exactly one assertable value and exactly one relation in the same clause.
* otherwise: `unknown`, `ambiguous` (coordinated heads/values, heads on both sides, `respectively`), `type_conflict`,
  `bound_conflict`, `conditional`, `range`, `tabular`, `instruction_like`.

## Run

```powershell
cd src\backend
python -m pytest tests\test_grounding_text.py tests\test_grounding_lexicon.py tests\test_grounding_question.py tests\test_grounding_facts.py tests\test_grounding_match.py tests\test_grounding_golden.py tests\test_grounding_isolation.py -q
python tools\grounding_eval.py --out grounding_report.md
python tools\grounding_mutation.py --out grounding_mutation.md
```

## Known limitations

No dependency parser; coreference, tables, scope given by distant headings, multi-sentence rules, fractions and
paraphrases outside the lexicon are not understood and fail closed (false rejections). Number words count only when a
unit or comparator follows. Ambiguous dd/mm dates have no key. The lexicon is a seed list. All measurements are on
synthetic, author-written data; the golden and generated sets were written alongside the code (optimistic), and the
holdout set was consumed by fixes after its first run.
