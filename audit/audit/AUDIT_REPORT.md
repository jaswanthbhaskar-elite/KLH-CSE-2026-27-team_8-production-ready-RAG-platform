# Knowledge Investigation Mode: targeted audit (read-only)

No code, tests, database, index or data were changed. Focused tests: 104 passed (gathering, F3, scope, comparison).

**Limit of this audit.** The workspace `data/knowledge.db` is a test file (1 document `test-document.txt`, 1 chunk, no `investigations` table).
`controlled_attendance_policy_75_percent.pdf` and your reports are not here, so items 1 and 2 are traced through the code and
synthetic reproductions, not through your real rows. `audit_live_data.py` (read-only, in this ZIP) prints the real evidence on your machine.

## 1. C16 quote ends at "to qualify for that course."

Data flow (file / function):
1. `ingestion/chunking.py::chunk_pages`: 500-word chunks, 50 overlap, **never crosses a PDF page**. A sentence split across pages is not joined (documented in that module).
2. `routers/investigations.py` -> `investigations/analysis.py::investigate` -> `evidence.prepare/split_passage` (whole chunk unless too large for the model context).
3. `analysis.extract_claims`: the model's quote must be found verbatim by `find_quote` (12-240 chars); fallback claims come from `semantic.sentences()` (one sentence each, 12-240 chars; longer sentences are never quoted).
4. Report shows `claim["quote"]` only.

Finding: **the quote ends with a full stop, so it is a complete sentence by the engine's rules, not a cut-off fragment.** Nothing in the pipeline truncates text
mid-sentence except two conditions, both excluded here: (a) a >240-char sentence (rejected as `quote_too_long`, not shortened), (b) a sentence at the very end of a chunk with no
closing punctuation (skipped since v12 by `semantic.is_cut_off`). So either:
- the source sentence really ends there and what follows ("However...", exception, approval) is a **separate sentence that is not part of the quote**. This is by design (quote = one sentence). It is shown as an exception only if it became its own claim or an attribute. This is the most likely case.
- or the PDF text extraction itself broke the sentence (page boundary, column or hyphenation), which would be visible in the stored chunk text.

Which one is true needs the stored chunk: run `python audit_live_data.py <db>`. It prints the chunk, page, what follows the quote, the next chunk and how `sentences()` sees it.

Real minor defect found: `semantic._SPLIT` splits at ". " + capital/digit/"(", so an abbreviation ("e.g.", "Dr.", "Sec. 4") ends a sentence early. Reproduced: "...register by 1 August (e.g. Dr. Rao's office)." becomes two sentences. It does not explain C16 (C16 ends at "course.").
Proposed minimal fix (only if you want it): in `_SPLIT`, do not split after a short abbreviation list (`e.g.`, `i.e.`, `Dr.`, `Prof.`, `Sec.`, `No.`, `vs.`, `etc.`) + a regression test.

## 2. Comprehensive mode analysed only 5 passages

Traced `gathering.gather` (limits: fast depth 5 per collection / 12 total; comprehensive depth 300 per collection, ceiling 150, waves of 12, 600 s):
- The UI sends `mode`; the router accepts it; `investigate(..., mode=body.mode)` -> `gather(mode)`. Comprehensive retrieves `top_k = 300` per collection, then keeps hits with `score >= RAG_MIN_SCORE` (0.25, `llm/config.py`). It does **not** stop at 5. Existing tests prove it: 40 passages selected and read across two collections (`test_comprehensive_mode_reads_more_than_twelve_relevant_passages...`, passes).
- Candidates are then filtered: `fresh` (not already held), then `semantic.passage_relevant` before the model (those are recorded as `not_relevant`, not read).
- So comprehensive ends at 5 only if (a) at most 5 passages in the chosen collections reach cosine 0.25 (small corpus, a narrow question or a weak embedding match), or (b) the run was Fast, or the extra passages came from a **follow-up**. `followup.py:131` always calls `gather(..., "fast", ...)` with 5 per collection, whatever mode the original used.
- Not a bug in the engine's depth. The report already stores the evidence for this (`retrieval.limits`, `scopes.<x>.relevant/new`, `passages_retrieved/selected/skipped/not_relevant`). The script prints them for your latest runs.

Gap worth fixing (small, optional): the report does not say plainly "N passages scored above the threshold, M were below it". A comprehensive run that finds 5 looks like a bug even when the collection simply has 5 relevant passages. Minimal fix: count hits below `min_score` per scope in `gather` (`info["below_threshold"]`) and add a gap line when `mode == "comprehensive"` and the pool is below the depth. Display only, no ranking change. A secondary decision: whether follow-up should use the original run's mode.

## 3. "Every undergraduate student" vs "A student" labelled Different: CONFIRMED BUG

Reproduced with `attributes.relation("population", ...)`:
| A | B | result |
|---|---|---|
| Every undergraduate student | A student | different (unknown if "A student" was derived from the quote) |
| undergraduate students | students | different |
| Every undergraduate student | all students | different |
| undergraduate students | postgraduate students | different (correct) |

Cause: `attributes.relation` compares `scope_tokens` for equality only: `{student, undergraduate}` vs `{student}` -> "different". A general statement (students) contains the narrower one (undergraduates). The result is then classified by `classify.classify_pair` as **Scope difference** with "may not govern the same group" at medium confidence (reproduced: 80% vs 75% gives `scope_difference/medium`). That claims the evidence establishes different populations when it establishes the opposite: they overlap.

Pinned by an existing test: `test_a_narrower_population_is_a_scope_difference_not_a_contradiction` (students vs postgraduate students). Fixing this needs your decision, because that test would have to change. I did not edit it.

Minimal fix: in `attributes.relation`, for `population` only, return `"contains"` when one token set is a proper subset of the other. In `classify.classify_pair` treat "contains" as overlapping scope: a Potential conflict with a stated reason ("C2 is a general statement; C1 is narrower; the narrower group is also covered by C2"), confidence capped at medium; do not call it a scope difference. Context subsets stay "unknown", as today. Add tests (general vs narrower, narrower vs unrelated, generic "A student") and update the one pinned test with your approval.

## Recommended decision
- Fix 3: yes (genuine wrong classification).
- Fix 2 (display of below-threshold counts): optional, display only.
- Abbreviation splitting: optional, low risk.
- C16: needs the stored chunk from your machine before any change. The code does not truncate it.
