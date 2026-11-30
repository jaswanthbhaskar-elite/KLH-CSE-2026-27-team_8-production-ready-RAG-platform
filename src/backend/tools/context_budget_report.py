"""
Measure the token budget. Prints the numbers quoted in docs/CONTEXT_BUDGET.md.

    python tools/context_budget_report.py

Uses only synthetic text and the heuristic estimator: no model, no network, no database.
"""

import os
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from llm import budget, config, prompt, tokens  # noqa: E402
from retrieval.service import RetrievedChunk  # noqa: E402

WORDS = ("student campus library semester registration laboratory examination syllabus faculty department attendance "
         "scholarship transcript committee workshop assignment internship placement tuition timetable seminar research "
         "project accreditation curriculum evaluation").split()
SHORT = "the of and to in for is on must be by a with are before after each every all new any may".split()
FACT = "The hostel curfew is 10 pm on weekdays and 11 pm on weekends."
QUESTION = "when is the hostel curfew"


def filler(chars, rng):
    out, size = [], 0
    while size < chars:
        s = " ".join(rng.choice(SHORT if rng.random() < 0.55 else WORDS) for _ in range(rng.randint(8, 16))).capitalize() + "."
        out.append(s)
        size += len(s) + 1
    return " ".join(out)


def chunk(text, i):
    return RetrievedChunk(f"c{i}", "d", f"doc{i}.txt", "course_materials", None, i, 0.9 - i * 0.01, text)


def old_prompt_tokens(hits):
    """What the code before A2 sent: every passage cut at 2000 characters, 5 passages, no token accounting."""
    blocks = [prompt.render_passage(n, h, h.text[:2000]) for n, h in enumerate(hits[:5], 1)]
    msgs = [prompt.SYSTEM_PROMPT, prompt.render_user_message(QUESTION, blocks)]
    return sum(tokens.estimate_tokens(m) for m in msgs) + tokens.template_overhead()


def main():
    rng = random.Random(2026)
    print("== 1. Budget by context window: 5 retrieved chunks of 5400 characters each ==")
    print(f"{'window':>7} {'reserve':>8} {'margin':>7} {'input':>6} {'evidence':>9} {'sent':>5} {'full':>5} {'part':>5} {'omit':>5} "
          f"{'chars sent':>11} {'prompt':>7} {'headroom':>9} {'old prompt':>11} {'old fits?':>10}")
    for window in (2048, 3072, 4096, 8192, 16384):
        os.environ["OLLAMA_NUM_CTX"] = str(window)
        hits = [chunk(filler(5400, rng), i) for i in range(5)]
        d = budget.plan_context(QUESTION, hits).diagnostics
        old = old_prompt_tokens(hits)
        fits = old + d["generation_reserve"] <= window
        print(f"{window:>7} {d['generation_reserve']:>8} {d['safety_margin']:>7} {d['input_budget']:>6} {d['evidence_budget']:>9} "
              f"{d['passages_full'] + d['passages_partial']:>5} {d['passages_full']:>5} {d['passages_partial']:>5} {d['passages_omitted']:>5} "
              f"{d['chars_supplied']:>5}/{d['chars_available']:<5} {d['prompt_tokens_estimated']:>7} {d['headroom']:>9} {old:>11} {'yes' if fits else 'NO':>10}")
    os.environ.pop("OLLAMA_NUM_CTX", None)

    print("\n== 2. Is the answer kept? 300 chunks of 5400 characters, one fact placed at a random position ==")
    kept_old = kept_new = whole = 0
    for _ in range(300):
        pos = rng.randint(0, 5000)
        base = filler(5400, rng)
        cut = base.rfind(". ", 0, pos) + 2 if pos else 0
        text = base[:cut] + FACT + " " + base[cut:]
        kept_old += FACT in text[:2000]
        plan = budget.plan_context(QUESTION, [chunk(text, 0)])
        kept_new += FACT in plan.passages[0].text
        whole += plan.passages[0].complete
    print(f"old behaviour (first 2000 chars): fact kept in {kept_old}/300 = {kept_old / 3:.0f}%")
    print(f"A2 (best segments within budget): fact kept in {kept_new}/300 = {kept_new / 3:.0f}%  (chunks sent whole: {whole})")

    print("\n== 3. Chunk size vs outcome at the default 4096 window (one chunk) ==")
    for chars in (1000, 2000, 3000, 4000, 5400, 9000):
        d = budget.plan_context(QUESTION, [chunk(filler(chars, rng), 0)]).diagnostics
        item = d["passages"][0]
        print(f"{chars:>6} chars = {tokens.estimate_tokens(filler(chars, random.Random(1))):>5} est. tokens -> {item['status']:<8} sent {item['chars_supplied']:>5} chars, {item['tokens']:>5} tokens")

    print("\n== 4. The system prompt ==")
    print(f"system prompt: {len(prompt.SYSTEM_PROMPT)} characters, {tokens.estimate_tokens(prompt.SYSTEM_PROMPT)} estimated tokens; "
          "sent byte-for-byte in every plan (see tests).")
    for window in (512, 1024, 1536, 2048):
        os.environ["OLLAMA_NUM_CTX"] = str(window)
        try:
            budget.plan_context(QUESTION, [chunk(filler(3000, rng), 0)])
            result = "plans normally"
        except Exception as error:
            result = f"refused (needs_review): {error}"
        print(f"window {window}: {result}")
    os.environ.pop("OLLAMA_NUM_CTX", None)


if __name__ == "__main__":
    main()
