"""
Mutation testing for the Slice 1 grounding package.

    python tools/grounding_mutation.py [--out report.md] [--only N]

For each mutant, ONE rule is deliberately broken in a throw-away COPY of the
backend (the real project files are never modified), then the Slice 1 tests
are run against the copy. A mutant is KILLED if any test fails and SURVIVES
if all pass (a gap in the tests, or an equivalent mutant). Offline; no
network, no model, no database.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent

# (id, file, old, new, what is being broken)
MUTANTS = [
    ("T01", "text.py", '"minimum of", "at least", "on or after"', '"minimum of", "on or after"', 'comparator "at least" no longer recognised'),
    ("T02", "text.py", '"not less than",\n            "no less than"', '"no less than"', 'comparator "not less than" removed'),
    ("T03", "text.py", "if not (1 <= month <= 12 and 1 <= day <= _DAYS_IN_MONTH[month - 1]):", "if not (1 <= month <= 12):", "impossible days (31 Feb) accepted"),
    ("T04", "text.py", "amb = a <= 12 and b <= 12 and a != b", "amb = False", "dd/mm vs mm/dd ambiguity ignored"),
    ("T05", "text.py", 'if last_kind in ("unit",):', "if False:", "invalid number words ('five six') accepted"),
    ("T06", "text.py", "if prev in _REF_WORDS and not", "if False and not", "section/rule numbers treated as values"),
    ("T07", "text.py", 'cur = "USD" if m.group(3) else "INR"', 'cur = "INR"', "currency symbol ignored (prefix form)"),
    ("T08", "text.py", 'u = re.sub(r"\\s+", "_", m.group(2).lower().rstrip("s"))', 'u = "day"', "duration unit ignored"),
    ("T09", "text.py", 'return f"percent:{_fmt(self.amount)}"', 'return f"number:-:{_fmt(self.amount)}"', "percent and bare number share one key"),
    ("T10", "text.py", "and words[-1].lower() not in _CONNECTORS", "", "wrapped lines treated as headings"),
    ("T11", "text.py", "                if prev in _NEVER_END:\n                    continue", "                if False:\n                    continue", "abbreviations end sentences"),
    ("T12", "text.py", "if len(digits.replace(\",\", \"\").split(\".\")[0]) >= 7 and \",\" not in digits:", "if False:", "phone/ID numbers treated as values"),
    ("F01", "facts.py", "MAX_STRONG_GAP = 4", "MAX_STRONG_GAP = 40", "strong binding allowed over long gaps"),
    ("F02", "facts.py", "                if _gap_is_coord(_gap_tokens(tokens, a, b)):\n                    return True", "                if False:\n                    return True", "coordinated rival heads ignored"),
    ("F03", "facts.py", "        elif respectively:", "        elif False:", "'respectively' ignored"),
    ("F04", "facts.py", "        if injection:", "        if False:", "instruction-like sentences become facts"),
    ("F05", "facts.py", "        elif tabular:", "        elif False:", "table rows attached"),
    ("F06", "facts.py", "            elif v.kind not in spec.value_types:", "            elif False:", "value-type check removed"),
    ("F07", "facts.py", 'elif spec.units is not None and v.kind in ("number", "duration") and v.unit not in spec.units:', "elif False:", "unit check removed"),
    ("F08", "facts.py", 'elif bound == "conflict" or (spec.bound in ("min", "max") and bound not in (None, spec.bound)):', "elif False:", "bound conflict check removed"),
    ("F09", "facts.py", '            if in_cond:\n                status = "conditional"', "            if False:\n                status = \"conditional\"", "values inside condition clauses accepted"),
    ("F10", "facts.py", "if len(assertable) == 1 and len(rel_ids) == 1 and (left or right):", "if len(rel_ids) == 1 and (left or right):", "loose binding allowed with several values"),
    ("F11", "facts.py", "        elif sl and sr and nl.relation_id != nr.relation_id:", "        elif False:", "heads on both sides not detected"),
    ("F12", "facts.py", "if a <= b and _gap_is_coord(_gap_tokens(tokens, a, b)) and \\", "if False and _gap_is_coord(_gap_tokens(tokens, a, b)) and \\", "coordinated same-kind values not detected"),
    ("F13", "facts.py", 'if (low in _NEG or low.endswith("n\'t")) and nxt not in _NEG_FOLLOW:', "if False:", "negation never detected"),
    ("F14", "facts.py", "quals = lex.scope_tags_in(s[clause_s:clause_e], exclude=spans)", "quals = frozenset()", "scope qualifiers never recorded"),
    ("F15", "facts.py", '            continue  # "eligible only if ... 75%": the clause states the requirement itself', "            pass", "'only if' requirement clauses treated as conditions"),
    ("F16", "facts.py", '            elif v.kind == "range":', "            elif False:", "ranges attached as scalar values"),
    ("F17", "facts.py", "heading_tags = lex.scope_tags_in(sent.text)", "heading_tags = frozenset()", "heading scope not carried"),
    ("L01", "lexicon.py", "and (o.last - o.first) > (m.last - m.first) for o in found):", "and False for o in found):", "longest-phrase-wins removed"),
    ("L02", "lexicon.py", "if h in seen and seen[h] != rel.id:", "if False:", "duplicate phrases across relations allowed"),
    ("L03", "lexicon.py", "            if self.scope_tags_in(m.group(2)):\n                continue", "            if True:\n                continue", "every scope phrase treated as recognised"),
    ("L04", "lexicon.py", "                if not all(_joined(tokens, sig[pos + k][0], sig[pos + k + 1][0]) for k in range(n - 1)):\n                    continue", "                pass", "head phrases need not be contiguous"),
    ("Q01", "question.py", 'elif spec.bound in ("min", "max") and bound in ("min", "max") and bound != spec.bound:', "elif False:", "question bound conflict ignored"),
    ("Q02", "question.py", '    elif len(cands) > 1:\n        status = "ambiguous"', '    elif len(cands) > 1:\n        status = "unknown"', "ambiguity reported as plain unknown"),
    ("Q03", "question.py", "            if not (wanted & have):", "            if False:", "question value-type conflict ignored"),
    ("M01", "match.py", '    if f.relation_id != frame.relation_id:\n        return ["relation_mismatch"]', "    if False:\n        return []", "relation id equality not required"),
    ("M02", "match.py", "    elif not f.qualifiers <= lex.closure(frame.qualifiers):", "    elif False:", "narrower/other-group scope facts accepted (issue 1)"),
    ("M03", "match.py", "    best = max(len(f.qualifiers) for f in applicable)", "    best = min(len(f.qualifiers) for f in applicable)", "least specific rule wins (issue 2)"),
    ("M10", "match.py", "    if len({f.value.key for f in chosen}) > 1:", "    if False:", "equal-specificity conflict not reported (D5)"),
    ("M11", "match.py", 'scope = "exact" if all(f.qualifiers == frame.qualifiers for f in chosen) else "general_rule"', 'scope = "exact"', "general rule not labelled (D1)"),
    ("M12", "match.py", "    exceptions = tuple(f for f in exception_pool if f.value.key not in keys)", "    exceptions = ()", "scope exceptions not reported"),
    ("M13", "match.py", '        out.append("scope_unrecognised_fact")', '        pass', "unknown-group fact treated as general (D3)"),
    ("L05", "lexicon.py", "            if w in _COHORT_OK or w in _SCOPE_STOP or w in _SCOPE_GENERIC:", "            if True:", "subject-position cohorts not detected (D3)"),
    ("L06", "lexicon.py", "            out |= self.ancestors(t)", "            pass", "confirmed broader groups ignored in closure"),
    ("V01", "validate.py", '    if missing:\n        return reject("condition_omitted")', "    if False:\n        return reject(\"condition_omitted\")", "omitted conditions accepted"),
    ("V02", "validate.py", "        if gone:", "        if False:", "omitted scope exceptions accepted"),
    ("V03", "validate.py", "    if len(novel) > MAX_NOVEL_WORDS:", "    if False:", "unexplained extra content accepted"),
    ("V04", "validate.py", "    if not support_chunks & ctx.cited:", "    if False:", "answer cited to unrelated passages accepted"),
    ("V05", "validate.py", '    if any(not (chunks & ctx.cited) for chunks in state["claim_chunks"]):', "    if False:", "claim not in a cited passage accepted"),
    ("V06", "validate.py", "    if not ctx.cited:", "    if False:", "uncited answer accepted"),
    ("V07", "validate.py", "        if not any(_comparator_ok(c, f, lex) for f in matching):", "        if False:", "wrong comparator accepted"),
    ("V08", "validate.py", "        if c.negated:", "        if False:", "negated claims not rejected"),
    ("V09", "validate.py", "    if unresolved and quote is None:", "    if False:", "value claims with no identified relation accepted"),
    ("V10", "validate.py", '        if not (wanted & set(state["relation_claims"])):', "        if False:", "answers about another relation accepted"),
    ("V11", "validate.py", "        if not _value_in_evidence(ctx, v):", "        if False:", "numbers absent from the evidence not reported"),
    ("V12", "validate.py", "        if not matching:", "        if False:", "claim value need not equal the evidence value"),
    ("V13", "validate.py", "    if _direction(claim, lex) != _direction(ev, lex):", "    if False:", "comparator direction ignored"),
    ("V14", "validate.py", "(words >= MIN_QUOTE_WORDS and", "(True and", "short fragments count as quotes"),
    ("E01", "extractive.py", "or _INJECTION_RE.search(sentence)", "or False", "injected instructions may be quoted"),
    ("E02", "extractive.py", "    need = max(1, math.ceil(0.5 * len(wanted)))", "    need = 0", "sentences with no matching terms quoted"),
    ("V17", "validate.py", "            and frame.relation_id == frame.candidates[0] and not frame.unrecognised_scope):", "            and frame.relation_id == frame.candidates[0]):", "bare value inherits a relation for a question naming an unknown group"),
    ("V18", "validate.py", "            if len(distinct) != 1:", "            if False:", "bare value accepted with two distinct supporting sentences"),
    ("V19", "validate.py", "    if _content_stems(text, ctx.lex):\n        return None", "    if False:\n        return None", "sentences with extra words inherit the relation"),
    ("V20", "validate.py", "    if claim.negated or claim.conditions or claim.in_condition or claim.scope_unrecognised or claim.qualifiers:", "    if False:", "negated or scoped bare values inherit"),
    ("V21", "validate.py", "qualifiers=frame.qualifiers, bound=claim.bound or frame.bound)", "qualifiers=claim.qualifiers, bound=claim.bound or frame.bound)", "bare value not read in the question's scope"),
    ("V22", "validate.py", "    if frame.value_types and claim.value.kind not in frame.value_types:", "    if False:", "value type not checked against the relation"),
    ("L07", "lexicon.py", "            if _DOCUMENT_SELF_REFERENCE.match(m.group(2).strip()):", "            if False:", "document self-reference treated as an unknown group"),
    ("M04", "match.py", '    if spec.bound == "explicit":', "    if False:", "explicit-bound relations ignore bounds"),
    ("M05", "match.py", "    if f.negated:", "    if False:", "negated facts accepted"),
    ("M07", "match.py", "    if frame.unrecognised_scope:", "    if False:", "unrecognised question scope ignored"),
    ("M08", "match.py", '    if frame.relation_status == "unknown":', "    if False:", "unknown question relation not refused"),
    ("M09", "match.py", "    if f.scope_unrecognised:", "    if False:", "unrecognised fact scope ignored"),
]


def run_tests(root: Path) -> tuple[bool, str]:
    p = subprocess.run([sys.executable, "-m", "pytest", "tests/test_grounding_text.py", "tests/test_grounding_lexicon.py",
                        "tests/test_grounding_question.py", "tests/test_grounding_facts.py", "tests/test_grounding_match.py",
                        "tests/test_grounding_golden.py", "tests/test_grounding_scope.py", "tests/test_grounding_gate.py", "tests/test_grounding_validate.py", "tests/test_grounding_answer_set.py", "tests/test_grounding_answer_gate.py", "tests/test_grounding_short_answer.py", "-x", "-q", "-p", "no:cacheprovider"],
                       cwd=root, capture_output=True, text=True, timeout=300)
    tail = (p.stdout or "").strip().splitlines()
    return p.returncode == 0, (tail[-1] if tail else "")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--only", help="comma-separated mutant ids")
    a = ap.parse_args()
    only = set(a.only.split(",")) if a.only else None
    work = Path(tempfile.mkdtemp(prefix="grounding_mut_"))
    root = work / "backend"
    shutil.copytree(BACKEND, root, ignore=shutil.ignore_patterns("data", "logs", "__pycache__", ".env*", "*.pyc", ".pytest_cache"))
    (root / "data").mkdir(exist_ok=True)
    base_ok, base_msg = run_tests(root)
    rows, killed, survived, invalid = [], 0, 0, 0
    if not base_ok:
        print("baseline copy fails; aborting:", base_msg)
        return 2
    for mid, fname, old, new, what in MUTANTS:
        if only and mid not in only:
            continue
        path = root / "grounding" / fname
        src = path.read_text(encoding="utf-8")
        if src.count(old) != 1:
            rows.append((mid, fname, what, f"INVALID (pattern occurs {src.count(old)}x)", ""))
            invalid += 1
            continue
        path.write_text(src.replace(old, new), encoding="utf-8")
        try:
            ok, msg = run_tests(root)
        except subprocess.TimeoutExpired:
            ok, msg = False, "timeout (counted as killed)"
        finally:
            path.write_text(src, encoding="utf-8")
        if ok:
            survived += 1
            rows.append((mid, fname, what, "SURVIVED", msg))
        else:
            killed += 1
            rows.append((mid, fname, what, "killed", msg))
    total = killed + survived
    lines = ["# Grounding Slice 1: mutation test report\n",
             f"Mutants run: {total + invalid}; valid: {total}; killed: {killed}; survived: {survived}; invalid patterns: {invalid}.",
             f"Mutation score (killed / valid): {100 * killed / total:.1f}%\n" if total else "",
             "| id | file | broken rule | result | first failing line |", "|---|---|---|---|---|"]
    lines += [f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4].replace('|', '/')} |" for r in rows]
    text = "\n".join(lines) + "\n"
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)
    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
