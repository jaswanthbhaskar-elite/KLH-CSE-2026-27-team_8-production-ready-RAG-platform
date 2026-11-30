"""
Slice 1: the golden sets, the holdout set and the generated mutation set,
run through the real parsers/extractor/matcher.

Rules enforced here:
  * every case that is NOT a documented known limitation must pass;
  * a known limitation may fail only in the SAFE direction (an abstention /
    false rejection), never as a wrong attachment or a false acceptance;
  * zero false acceptances on the numeric-trap categories;
  * the data set must be able to tell keyword matching from structural
    matching (the naive baseline must fail many negatives).
"""

from pathlib import Path

import pytest

from grounding.evalkit import (SEEDS, clopper_pearson, one_sided_upper, evaluate, generate_mutation_cases, load_cases,
                               run_case)

GOLD = Path(__file__).parent / "golden"
GOLDEN = load_cases(GOLD / "grounding_cases.jsonl")
HOLDOUT = load_cases(GOLD / "grounding_holdout.jsonl")
MUTATION = generate_mutation_cases()

UNSAFE = {"false_positive_wrong", "false_positive_spurious", "scope_error", "condition_missed",
          "negation_error", "bound_error"}


def _check(case):
    r = run_case(case)
    if not case.get("known_limitation"):
        assert r["ok"], f"{case['id']} [{case['category']}] {r['detail']}"
        return
    if r["ok"]:
        return
    # A known limitation may only fail safe.
    if r["kind"] == "facts":
        assert not (set(r["outcomes"]) & UNSAFE), f"{case['id']} failed UNSAFE: {r['detail']}"
    elif r["kind"] == "support":
        assert r["gold"] == "supported" and r["pred"] == "unsupported", f"{case['id']} {r['detail']}"
    elif r["kind"] == "values":
        assert r.get("fp", 0) == 0, f"{case['id']} {r['detail']}"


@pytest.mark.parametrize("case", GOLDEN, ids=lambda c: c["id"])
def test_golden_case(case):
    _check(case)


@pytest.mark.parametrize("case", HOLDOUT, ids=lambda c: c["id"])
def test_holdout_case(case):
    _check(case)


def test_golden_files_are_well_formed_and_big_enough():
    assert len(GOLDEN) >= 200 and len(HOLDOUT) >= 30
    ids = [c["id"] for c in GOLDEN + HOLDOUT]
    assert len(ids) == len(set(ids))
    kinds = {c["kind"] for c in GOLDEN}
    assert kinds == {"split", "values", "question", "facts", "support"}
    assert sum(1 for c in GOLDEN if "adversarial" in c["category"] or "ambiguous" in c["category"]) >= 20


def test_known_limitations_are_a_small_documented_minority():
    kl = [c for c in GOLDEN + HOLDOUT if c.get("known_limitation")]
    assert all(c.get("note") for c in kl), "every known limitation must carry a note"
    assert len(kl) <= 0.12 * len(GOLDEN + HOLDOUT)


def test_revised_gold_labels_are_disclosed():
    revised = [c for c in HOLDOUT + GOLDEN if "gold_revised" in c]
    assert len(revised) == 13 and all(len(c["gold_revised"]) > 40 for c in revised)


def test_mutation_set_size_and_composition():
    sup = [c for c in MUTATION]
    neg = [c for c in sup if c["expect"] in ("unsupported", "conflict")]
    pos = [c for c in sup if c["expect"] == "supported"]
    assert len(neg) >= 250 and len(pos) >= 150
    cats = {c["category"] for c in neg}
    # Slice 2a: neg_scope_missing became pos_general_for_subgroup (D1); neg_conflict now expects "conflict" (D5)
    assert {"neg_relation_swap", "neg_no_head", "neg_type_swap", "neg_scope_narrower", "neg_scope_narrower_engineering",
            "neg_unknown_group_fact", "neg_unknown_group_question", "neg_other_group",
            "neg_negated", "neg_conditional_value", "neg_injection", "neg_empty", "neg_conflict"} <= cats
    assert {"pos_scope_exact_engineering", "pos_general_for_subgroup"} <= {c["category"] for c in pos}
    assert "neg_scope_missing" not in cats
    assert any(c["expect"] == "conflict" for c in neg)
    assert len(SEEDS) >= 12


def test_mutation_set_has_zero_false_acceptance_and_zero_false_rejection():
    ev = evaluate(MUTATION)["support"]
    assert [r["id"] for r in ev["fa"]] == []
    assert [r["id"] for r in ev["fr"]] == []
    lo, hi = clopper_pearson(0, ev["n_neg"])
    assert hi < 0.015  # exact 95% upper bound with 0 / >=250 negatives


@pytest.mark.parametrize("cats", [
    {"incident", "relation_swap", "same_number", "bound"},
    {"neg_relation_swap", "neg_type_swap", "neg_no_head"},
])
def test_numeric_trap_categories_have_zero_false_acceptance(cats):
    cases = [c for c in GOLDEN + HOLDOUT + MUTATION if c["kind"] == "support" and c["category"] in cats
             and c["expect"] == "unsupported"]
    assert len(cases) >= 10
    bad = [c["id"] for c in cases if run_case(c)["pred"] == "supported"]
    assert bad == []


def test_naive_keyword_baseline_would_fail_this_data():
    ev = evaluate(MUTATION + [c for c in GOLDEN if c["kind"] == "support"])["support"]
    # The data set must be discriminating: keyword overlap + "a number is present" accepts many negatives.
    assert len(ev["baseline_fa"]) >= 0.3 * ev["n_neg"]
    assert len(ev["fa"]) == 0


def test_every_negative_in_all_sets_is_rejected_with_a_reason_code():
    for case in GOLDEN + HOLDOUT + MUTATION:
        if case["kind"] == "support" and case["expect"] == "unsupported" and not case.get("known_limitation"):
            r = run_case(case)
            assert r["pred"] == "unsupported" and "reasons=[]" not in r["detail"], case["id"]


def test_clopper_pearson_known_values():
    lo, hi = clopper_pearson(0, 300)
    assert lo == 0.0 and 0.0120 < hi < 0.0125          # two-sided exact 95%
    assert 0.0098 < one_sided_upper(0, 300) < 0.0100   # one-sided 95% ("rule of three" ~ 3/n)
    lo, hi = clopper_pearson(5, 100)
    assert 0.016 < lo < 0.018 and 0.11 < hi < 0.12
    assert clopper_pearson(0, 0) == (0.0, 1.0)
