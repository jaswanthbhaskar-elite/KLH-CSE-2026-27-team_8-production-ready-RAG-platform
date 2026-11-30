"""
Offline measurement report for the Slice 1 grounding parsers.

    python tools/grounding_eval.py                # print the report
    python tools/grounding_eval.py --out report.md

No network, no model, no database. Reads tests/golden/*.jsonl and generates
the mutation cases in memory. Every number printed here is computed by the
real code on those cases; they are measurements on SYNTHETIC, author-written
data and say nothing about documents unlike them.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from grounding.evalkit import (clopper_pearson, evaluate, generate_mutation_cases, load_cases,  # noqa: E402
                               one_sided_upper, run_case)
from grounding.facts import extract_document_facts  # noqa: E402
from grounding.question import extract_question_frame  # noqa: E402

GOLD = Path(__file__).resolve().parent.parent / "tests" / "golden"


def pct(k, n):
    return "n/a" if n == 0 else f"{100 * k / n:.1f}%"


def ci(k, n):
    lo, hi = clopper_pearson(k, n)
    return f"[{100 * lo:.1f}%, {100 * hi:.1f}%]"


def table(rows, header):
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def category_table(ev):
    rows = []
    for (kind, cat), c in sorted(ev["by_category"].items()):
        kl = c["known_limitation"]
        rows.append((kind, cat, c["n"], c["ok"], pct(c["ok"], c["n"]), f"{kl} ({c['known_limitation_failed']} fail)" if kl else "0"))
    return table(rows, ["kind", "category", "cases", "pass", "accuracy", "known limitations"])


def kind_summary(ev):
    agg = {}
    for r in ev["results"]:
        a = agg.setdefault(r["kind"], [0, 0])
        a[0] += 1
        a[1] += int(r["ok"])
    return table([(k, n, ok, pct(ok, n)) for k, (n, ok) in sorted(agg.items())], ["parser / stage", "cases", "pass", "accuracy"])


def fact_confusion(ev):
    fc = ev["fact_counts"]
    cr, ca, fn = fc["correct_resolve"], fc["correct_abstain"], fc["false_negative"]
    fpw, fps = fc["false_positive_wrong"], fc["false_positive_spurious"]
    other = {k: v for k, v in fc.items() if k not in ("correct_resolve", "correct_abstain", "false_negative",
                                                      "false_positive_wrong", "false_positive_spurious")}
    pred = cr + fpw + fps
    gold_pos = cr + fn + fpw
    gold_neg = ca + fps
    rows = [("correct relation assigned", cr), ("correctly left unassigned (fail closed)", ca),
            ("false negative: gold relation, left unassigned", fn),
            ("false positive, WRONG relation", fpw), ("false positive, spurious (gold: none)", fps)]
    rows += [(f"attachment right, other field wrong: {k}", v) for k, v in sorted(other.items())]
    t = table(rows, ["fact-level outcome (value -> relation)", "count"])
    t += (f"\n\nWrong/spurious attachment rate among assigned facts: {fpw + fps}/{pred} = {pct(fpw + fps, pred)} "
          f"(95% CI {ci(fpw + fps, pred)})\nFalse-negative rate among gold-positive facts (fail-closed misses): "
          f"{fn}/{gold_pos} = {pct(fn, gold_pos)}\nSpurious-assignment rate among gold-negative facts: "
          f"{fps}/{gold_neg} = {pct(fps, gold_neg)} (95% CI {ci(fps, gold_neg)})")
    return t


def support_block(name, ev):
    s = ev["support"]
    n_neg, n_pos, fa, fr = s["n_neg"], s["n_pos"], len(s["fa"]), len(s["fr"])
    bfa, bfr = len(s["baseline_fa"]), len(s["baseline_fr"])
    rows = [
        ("structural matcher (this package)", f"{fa}/{n_neg} = {pct(fa, n_neg)} {ci(fa, n_neg)}",
         f"{fr}/{n_pos} = {pct(fr, n_pos)} {ci(fr, n_pos)}"),
        ("naive keyword + number-present baseline", f"{bfa}/{n_neg} = {pct(bfa, n_neg)} {ci(bfa, n_neg)}",
         f"{bfr}/{n_pos} = {pct(bfr, n_pos)} {ci(bfr, n_pos)}"),
    ]
    t = f"**{name}** ({n_neg} must-abstain, {n_pos} answerable)\n\n" + table(
        rows, ["predicate", "false acceptance (95% two-sided exact CI)", "false rejection (95% CI)"])
    if fa == 0:
        t += f"\n\nOne-sided 95% upper bound on false acceptance with 0/{n_neg}: {100 * one_sided_upper(0, n_neg):.2f}%."
    return t


def examples(ev, cases, kind_filter=None, limit=12):
    by_id = {c["id"]: c for c in cases}
    lines = []
    for r in ev["results"]:
        if r["ok"] or (kind_filter and r["kind"] not in kind_filter):
            continue
        c = by_id[r["id"]]
        txt = (c.get("text") or c.get("q") or "")[:90].replace("\n", "\\n")
        lines.append(f"- `{r['id']}` [{r['kind']}/{r['category']}]{' (known limitation)' if r['known_limitation'] else ''} "
                     f"`{txt}` -> {r['detail'][:140]}")
    return "\n".join(lines[:limit]) or "- none"


def timing(cases):
    texts = [c["text"] for c in cases if c["kind"] == "support" and c["text"]]
    qs = [c["q"] for c in cases if c["kind"] == "support"]
    ts, tq = [], []
    for t in texts * 3:
        a = time.perf_counter()
        extract_document_facts(t)
        ts.append((time.perf_counter() - a) * 1000)
    for q in qs * 3:
        a = time.perf_counter()
        extract_question_frame(q)
        tq.append((time.perf_counter() - a) * 1000)

    def p(v, q):
        v = sorted(v)
        return v[min(len(v) - 1, int(q * len(v)))]
    return (f"fact extraction per passage ({len(texts)} passages, mostly 1-3 sentences): median {statistics.median(ts):.2f} ms, "
            f"p95 {p(ts, .95):.2f} ms; question frame: median {statistics.median(tq):.3f} ms, p95 {p(tq, .95):.3f} ms "
            f"(this sandbox, single thread; not a production latency claim)")


def build() -> str:
    golden = load_cases(GOLD / "grounding_cases.jsonl")
    holdout = load_cases(GOLD / "grounding_holdout.jsonl")
    mutation = generate_mutation_cases()
    eg, eh, em = evaluate(golden), evaluate(holdout), evaluate(mutation)
    sup_g = evaluate([c for c in golden if c["kind"] == "support"])
    all_sup = evaluate([c for c in golden + holdout + mutation if c["kind"] == "support"])
    out = ["# Grounding Slice 1: offline measurement report\n",
           "Synthetic, author-written data. The golden and mutation sets were written alongside the extractor "
           "(optimistic). The holdout set was written first and run once before any change driven by it; its "
           "first-run numbers are quoted below. Nothing here is a claim about real documents.\n",
           "## 1. Accuracy by parser (golden set)\n", kind_summary(eg),
           "\n## 2. Accuracy by category (golden set)\n", category_table(eg),
           "\n## 3. Fact attachment: false positives and false negatives (golden set)\n", fact_confusion(eg),
           "\n## 4. False acceptance / false rejection, end-to-end structural matcher\n",
           support_block("Golden support cases", sup_g), "", support_block("Holdout (current)", eh), "",
           support_block("Generated mutation set", em), "", support_block("All support cases pooled", all_sup),
           "\nHoldout FIRST RUN (recorded before any holdout-driven change): 39 cases, false acceptance 3/22, false "
           "rejection 2/17 (naive baseline false acceptance 16/22). Of the 3 acceptances, 2 were my own wrong gold "
           "labels (disclosed in the file as `gold_revised`) and 1 was a real gap (an exception for a narrower scope "
           "was not flagged); the 2 rejections were a real defect (`only if` clauses) and a real defect (an `of "
           "which` clause leaking scope). Both defects and the exception flag were fixed afterwards, so the "
           "holdout is now development data and a new unseen set is needed. Gold labels were also corrected in the "
           "other direction afterwards: 9 cases whose document DOES answer the question had been labelled "
           "unsupported (which hid false rejections) and were relabelled supported (marked `gold_revised`). "
           "The numbers below use the corrected labels.\n",
           "## 5. Mutation categories (generated set)\n", category_table(em),
           "\n## 6. Examples\n\n**Failures on golden (all are documented known limitations):**\n", examples(eg, golden),
           "\n**Failures on holdout:**\n", examples(eh, holdout),
           "\n**Naive baseline wrongly accepting (what the structural matcher refuses):**\n"]
    bl = []
    for r in all_sup["support"]["baseline_fa"][:6]:
        c = next(c for c in golden + holdout + mutation if c["id"] == r["id"])
        bl.append(f"- `{c['q']}` vs `{c['text'][:80]}` -> matcher: {r['detail']}")
    out += ["\n".join(bl), "\n## 7. Timing\n", timing(golden + holdout + mutation)]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args()
    text = build()
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"wrote {a.out}")
    else:
        print(text)
