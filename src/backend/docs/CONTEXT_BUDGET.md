# Token-aware context and prompt budgeting (audit finding A2)

Numbers in this page come from `python tools/context_budget_report.py` and from `tests/test_context_budget.py`
(58 tests). Both use only synthetic text and the built-in estimator, so they run without a model or a network.

## The problem

A model reads a fixed window of tokens (`OLLAMA_NUM_CTX`, default 4096). The prompt and the answer share it.
When a prompt is too long, Ollama silently drops text from the **start**, which is where the system prompt and
the security rules are. Before A2 the backend:

- cut every passage at 2000 characters (`text[:2000]`) without telling anyone, although chunks are about 500
  words (3,000 to 5,400 characters), so most of a long chunk never reached the model;
- never counted tokens, so five 2000-character passages plus instructions and a 768-token answer did not fit a 4096 window.

## How the budget works

```
OLLAMA_NUM_CTX                                         4096  the whole window
  - generation reserve   RAG_GENERATION_TOKENS          768  kept free for the answer (also sent as num_predict)
  - safety margin        RAG_CONTEXT_SAFETY_TOKENS      192  tokenizer differences and chat-template tokens
  = input budget                                       3136  the most the prompt may use
      - system prompt (all of it, always)               417
      - chat-template overhead                           40
      - question and the fixed <passages>/<question> frame 34
  = evidence budget                                    2645  what is left for retrieved passages
```

All token counts are **estimates** (see Limitations). The reserve is capped at half the window and the margin at an
eighth of it, so a small window cannot make the budget negative.

Evidence selection (`llm/budget.py`), in order of similarity rank, up to `RAG_CONTEXT_PASSAGES` passages:

1. A passage that fits within `RAG_PASSAGE_TOKENS` (default 1100, about 3,000 characters) and what is left goes in **whole**.
2. A longer passage is **shortened visibly**: it is split into sentence groups, the groups that share the most words
   with the question are kept (shown in their original order), and every gap, including a cut start or end, is
   replaced by `[... text omitted ...]`. The passage is tagged `complete="false"`, and rule 6 of the system prompt tells
   the model not to guess the omitted text.
3. A passage that cannot fit even in part (less than 80 tokens of room) is **omitted** and counted.
4. If no passage can be included, `ContextBudgetExceeded` is raised **before Ollama is called**. `/query` answers
   `200 {"status": "needs_review", "error_code": "context_budget_exceeded"}` with the retrieved sources listed.

The per-passage cap stops one huge chunk (or a document stuffed with junk) from using the whole budget. The system
prompt, the question and the frame are never shortened: if they alone do not fit, the request is refused, not cut.

Citations: passages are numbered 1 to n over **only what was sent**. The model can cite only those numbers
(anything else is dropped as before), and each cited source carries the text that was actually supplied, so the
excerpt shown to the user is never text the model did not see.

After each call the backend compares its estimate with `prompt_eval_count` from Ollama. If Ollama reports more than
`OLLAMA_NUM_CTX - reserve`, the estimate was too low, so the answer is withheld (`needs_review`, `context_overflow`)
instead of trusted. The ratio `actual_over_estimate` is logged so `RAG_TOKEN_SAFETY_FACTOR` can be tuned from real use.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `OLLAMA_NUM_CTX` | 4096 | The context window requested (minimum 512). Match it to the model. |
| `RAG_GENERATION_TOKENS` | 768 | Reserve for the answer, also sent as `num_predict` (at most half the window) |
| `RAG_CONTEXT_SAFETY_TOKENS` | 192 | Extra headroom (at most an eighth of the window) |
| `RAG_TOKEN_SAFETY_FACTOR` | 1.15 | Multiplier on the estimate (1.0 to 3.0). Raise it if `actual_over_estimate` ever exceeds about 0.9 |
| `RAG_PASSAGE_TOKENS` | 1100 | Most tokens one passage may use |
| `RAG_CONTEXT_PASSAGES` | 5 | Most passages considered |
| `RAG_PASSAGE_CHARS` | - | **Removed.** It is ignored; it was the silent 2000-character cut |

Chunk size (`CHUNK_SIZE_WORDS`, 500) is deliberately unchanged: changing it needs the documents to be re-chunked and
the index rebuilt, and the existing database is not touched by this work.

## Audit and trace information

Each `/query` audit line that reaches generation has a `context` object (numbers, labels and chunk ids only; a filter
in `governance/audit.py` drops anything else, and a test checks that no question, passage or prompt text appears):

`num_ctx, generation_reserve, safety_margin, input_budget, template_overhead, system_tokens, question_tokens,
evidence_budget, evidence_tokens, prompt_tokens_estimated, headroom, safety_factor, estimator, passages_considered,
passages_full, passages_partial, passages_omitted, passages_not_considered, chars_available, chars_supplied, truncated,
outcome` (`generated`, `context_budget_exceeded` or `context_overflow`), `ollama_prompt_tokens`, `ollama_reply_tokens`,
`actual_over_estimate`, and a per-passage list `{rank, chunk_id, status, chars_available, chars_supplied, tokens}`.

`truncated: true` means at least one passage was shortened or omitted; the user sees the effect in the answer's
citations and the operator sees the numbers here.

## Measured results

From `python tools/context_budget_report.py` (5 retrieved chunks of 5,400 characters, estimator `heuristic-v1`):

| Window | Input budget | Evidence budget | Passages sent (of 5) | Chars sent / available | Prompt (est.) | Old prompt (est.) | Old fits with reserve? |
|---|---|---|---|---|---|---|---|
| 2048 | 1088 | 597 | 1 | 1,596 / 27,418 | 1,046 | 3,834 | no |
| 3072 | 2112 | 1621 | 2 | 4,615 / 27,279 | 2,085 | 3,841 | no |
| 4096 | 3136 | 2645 | 3 | 7,698 / 27,165 | 3,124 | 3,826 | no |
| 8192 | 7232 | 6741 | 5 | 15,685 / 27,263 | 5,743 | 3,817 | yes |
| 16384 | 15424 | 14933 | 5 | 16,005 / 27,288 | 5,883 | 3,843 | yes |

- In every row the new prompt is at or under the input budget; the old prompt plus the answer reserve exceeded the
  window at 2048, 3072 and 4096.
- A fact placed at a random position in a 5,400-character chunk (300 trials): the old cut kept it **120/300 (40%)**,
  the budgeted selection kept it **300/300 (100%)**.
- At the 4096 default a 3,000-character chunk is sent whole; 4,000, 5,400 and 9,000 characters are shortened to about
  3,100 to 3,200 characters of the best-matching segments.
- Windows of 512 and 1024 tokens are refused (the 417-token system prompt does not fit with room for an answer); the
  system prompt is never cut to make them work.

## Course outcome evidence

### CO2: tokenization, transformer context limits and retrieval

| Concept | Where it is implemented | Evidence |
|---|---|---|
| Tokenization is not words or characters | `llm/tokens.py`: letters 1 per 4 characters, digits 1 per 2, symbols 1, non-ASCII 2 | `test_estimator_counts_the_documented_way`, `test_english_costs_a_plausible_number_of_tokens_per_word` (1.2 to 2.2 tokens per word) |
| Estimates must not under-count when pieces are summed | integer raw count, factor applied once, rounded up | `test_estimates_never_undercount_when_pieces_are_added_up` (300 random strings) |
| The window is shared by prompt and answer | `llm/budget.py`, `num_predict` | `test_the_budget_adds_up_for_every_window_size` (5 windows), `test_the_request_sent_to_ollama_matches_the_plan` |
| What happens when the window is exceeded | Ollama drops the start of the prompt | the table above: the old prompt exceeded the window at 4096 |
| Retrieval granularity vs context | rank-ordered selection, per-passage cap, segment ranking inside long chunks | `test_evidence_beyond_the_old_2000_character_cut_is_kept`, 100% vs 40% measurement, `test_one_enormous_chunk_cannot_crowd_out_the_others` |
| Larger windows give more evidence | monotonic budget | `test_a_bigger_window_never_gives_less_evidence` |

### CO3: prompt governance, trust hierarchy and preservation of security instructions

The trust order is: system prompt (platform) > question (user) > retrieved text (untrusted data).

| Property | Where | Evidence |
|---|---|---|
| Security instructions are never shortened | the system prompt is a fixed constant, costed first | `test_the_system_prompt_is_sent_in_full_at_every_window_size` (byte-for-byte, 5 windows), `test_the_instructions_are_never_traded_for_evidence_even_when_evidence_is_huge`, `test_the_request_sent_to_ollama_matches_the_plan` |
| When it cannot fit, the request is refused, never cut | `ContextBudgetExceeded` | `test_there_is_a_smallest_window_and_every_smaller_one_fails_cleanly`, `test_ollama_is_not_called_when_the_budget_cannot_be_met`, `test_query_returns_needs_review_when_nothing_fits_and_never_calls_ollama` |
| Untrusted text cannot forge structure | delimiter neutralisation applied before costing; the omission marker and `complete` tag are ours | `test_hostile_text_stays_inside_its_quoted_block_and_cannot_forge_structure` |
| Untrusted text cannot change the budget or push out instructions | per-passage cap | `test_hostile_text_cannot_change_the_budget_or_the_numbering`, `test_a_flood_of_hostile_text_cannot_push_out_the_instructions_or_lower_ranked_evidence` |
| The model must not guess missing text | system prompt rule 6 | asserted present in the sent system message |
| Nothing is trimmed silently | marker + `complete="false"` + audit counts | `test_a_5400_character_chunk_is_shortened_visibly_and_within_the_passage_cap`, `test_the_audit_log_holds_numbers_and_ids_never_text` |
| Citations cannot name unseen evidence | numbering over supplied passages only | `test_the_model_can_cite_only_what_was_sent_and_citations_carry_the_sent_text`, `test_omitted_passages_are_never_citable` |

To check that the tests are not vacuous, seven deliberate faults were injected one at a time (ignore the reserve,
remove the overflow guard, cite the original chunk, cut the system prompt, drop the omission marker, number passages
over unsent ones, remove the per-passage cap). Each made at least one test fail; the files were then restored.

## Limitations

- **The token count is an estimate, not the model's tokenizer.** No real tokenizer was available offline, so
  `heuristic-v1` has **not** been validated against llama, qwen or phi tokenizers. It is built to over-count
  (it charges about 0.28 tokens per character on the synthetic English used here, where common BPE tokenizers are
  usually reported nearer 0.25, and then multiplies by 1.15; that rule of thumb is from general knowledge, not measured
  here), with a separate safety margin, an overflow check using Ollama's own count, and logged ratios. Non-English text,
  code and numbers can be counted less accurately; raise the factor for such content.
- Over-counting means some usable window is not used, which is the safe side of the trade.
- Inside a long chunk, segments are ranked by word overlap with the question (a lexical match), not by embeddings,
  so a segment that answers in different words can be left out. The omission is visible, and the model is told not to guess.
- The shortened passage joins the kept segments with line breaks, so the original spacing inside a chunk is not kept
  (chunks are already stored as single-spaced words).
- The prompt is planned for one window size, `OLLAMA_NUM_CTX`. The model must really support it; this setting is not
  verified against the model.
- Retrieval still returns whole chunks; chunk size is unchanged. Smaller chunks need a re-ingest and index rebuild.
- Not tested with a real Ollama model or on Windows. The fake Ollama returns the usage numbers the tests give it.
