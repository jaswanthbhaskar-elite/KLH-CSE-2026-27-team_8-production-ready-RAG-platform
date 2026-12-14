"""
Scope-aware classification of two claims. Pure functions, no model, no database: the result follows only from the
attributes that were found in the retrieved passages, so it can be tested and explained.

Classes
  genuine_potential_contradiction  (shown as "Potential conflict") different stated requirements, the same stated population and context
  scope_difference                 a stated population, course or context differs
  exception_relationship           one passage states an exception or exemption
  temporal_difference              both passages state different effective years or revisions
  insufficient_evidence            the passages cannot establish whether the claims conflict
  apparent_agreement               the same requirement in the same context (not an issue)

Every result needs human review. Confidence comes from rules, never from the model, and each level lists its basis.
Upload dates are never used. A value taken from ANOTHER passage of the same document (a follow-up) can relabel a finding
but never promote it to a contradiction or raise its confidence.
"""

from __future__ import annotations

import re

from investigations import attributes as attr

KINDS = (
    "genuine_potential_contradiction", "scope_difference", "exception_relationship",
    "temporal_difference", "insufficient_evidence", "apparent_agreement",
)
LABELS = {
    "genuine_potential_contradiction": "Potential conflict",
    "scope_difference": "Scope difference",
    "exception_relationship": "Exception relationship",
    "temporal_difference": "Temporal difference",
    "insufficient_evidence": "Insufficient evidence",
    "apparent_agreement": "Apparent agreement",
}
ISSUE_KINDS = KINDS[:5]
CONFIDENCE_LEVELS = ("low", "medium", "high")


def _short(text: str | None, limit: int = 90) -> str:
    t = attr.collapse(text or "")
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def _cell(claim: dict, field: str) -> dict | None:
    value = claim["attributes"].get(field)
    if not value or not value.get("text"):
        return None
    cell = {"text": value["text"], "quote_check": value.get("quote_check", "exact_match")}
    if value.get("generic"):
        cell["generic"] = True
    if value.get("supplemented_from"):
        cell["supplemented_from"] = value["supplemented_from"]
    return cell


def build_matrix(a: dict, b: dict, relations: dict, dates: dict) -> dict:
    columns = []
    for c in (a, b):
        uploaded = dates.get(c["document_id"])
        columns.append({"claim_id": c["claim_id"], "filename": c["filename"], "page_number": c.get("page_number"),
                        "knowledge_scope": c["knowledge_scope"], "quote": c["quote"],
                        "uploaded_on": uploaded[:10] if uploaded else None})
    rows = []
    for field in attr.FIELDS:
        rows.append({"field": field, "label": attr.LABELS[field], "cells": [_cell(a, field), _cell(b, field)], "relation": relations[field]})
    return {"columns": columns, "rows": rows,
            "note": "A dash means the passage does not state it. Upload dates are shown for reference only; they are not effective dates and were not used."}


def _effective_attributes(claim: dict, supplements: dict | None) -> dict:
    """The claim's attributes, with values from other passages of the same document filled in where it states none."""
    merged = dict(claim["attributes"])
    for field, donor in (supplements or {}).get(claim["claim_id"], {}).items():
        if attr.field_missing(merged, field):
            merged[field] = {"text": donor["text"], "quote_check": donor.get("quote_check", "exact_match"), "supplemented_from": donor["claim_id"]}
    return merged


# Words that point back at a rule ("this requirement", "notwithstanding the above"), so an exception clearly refers to it.
_REFERS = re.compile(r"\b(?:this|that|the\s+(?:above|foregoing|preceding|aforesaid)|such)\s+(?:requirement|rule|provision|clause|condition|criterion|criteria)\b|\bnotwithstanding\b|\bexcept\s+as\b|\bwaiv\w+\s+(?:of\s+)?the\b", re.IGNORECASE)
_GENERIC = {"exempt", "exemption", "exception", "except", "waiver", "waived", "may", "can", "apply", "submit", "grant", "granted", "allowed", "permitted", "condonation", "student", "students"}


def _exception_link(a, b, ea, eb, holders, donated):
    """
    (holder, exception text, how) when the exception can be tied to the rule being compared, else None.
    Having an exception is not enough: it must be written in the holder's own quoted sentence, and it must either point back at
    the requirement or share a content word with the other claim's rule. An exception found in another passage is never enough.
    """
    for holder in holders:
        own = ea if holder is a else eb
        other, other_attrs = (b, eb) if holder is a else (a, ea)
        exc = attr.text_of(own, "exceptions")
        if (own.get("exceptions") or {}).get("supplemented_from") or not exc:
            continue
        if attr.collapse(exc).lower() not in attr.collapse(holder["quote"]).lower():
            continue
        if _REFERS.search(exc):
            return holder, exc, "in_requirement_sentence"
        rule_words = attr.tokens(other["quote"]) | attr.tokens(attr.text_of(other_attrs, "requirement")) | attr.tokens(attr.text_of(other_attrs, "subject"))
        population = attr.tokens(attr.text_of(ea, "population")) | attr.tokens(attr.text_of(eb, "population"))
        if (attr.tokens(exc) & rule_words) - population - _GENERIC:
            return holder, exc, "in_requirement_sentence"
    return None


def _requirement_comparison(a: dict, b: dict, ea: dict, eb: dict, relation: str) -> dict:
    """The stated requirements side by side, whatever the classification: a difference in figures is shown even when scope is incomplete."""
    values = [{"claim_id": c["claim_id"], "text": attr.text_of(e, "requirement"), "figures": sorted(attr.figures(attr.text_of(e, "requirement")), key=float)} for c, e in ((a, ea), (b, eb))]
    return {"relation": relation, "differ": relation == "different", "values": values}


def _exceptions(a: dict, b: dict, ea: dict, eb: dict, link) -> list[dict]:
    """
    Each exception as its own record. An exception is attached to the claim whose passage states it and to nothing else: it is never
    assumed to apply to the other claim's rule, and the normal requirement of each claim is compared on its own.
    """
    out = []
    for c, e in ((a, ea), (b, eb)):
        text = attr.text_of(e, "exceptions")
        if not text:
            continue
        donor = (e.get("exceptions") or {}).get("supplemented_from")
        out.append({"claim_id": c["claim_id"], "text": text, "in_own_quote": attr.collapse(text).lower() in attr.collapse(c["quote"]).lower() and not donor,
                    "supplemented_from": donor, "applies_to": [c["claim_id"]], "tied_to_requirement": bool(link and link[0] is c),
                    "effect_on_other_claim": "not established"})
    return out


def _figures_sentence(a: dict, b: dict, ea: dict, eb: dict) -> str:
    return f" The stated requirements differ: {a['claim_id']} states “{_short(attr.text_of(ea, 'requirement'), 60)}” and {b['claim_id']} states “{_short(attr.text_of(eb, 'requirement'), 60)}”."


def _nested_sentence(a, b, ea, eb, fields) -> str:
    """Names which claim is the general statement and which the narrower group, from the claims' own words only."""
    out = []
    for f in fields:
        ta, tb = attr.text_of(ea, f), attr.text_of(eb, f)
        narrow_is_a = len(attr.scope_tokens(f, ta)) > len(attr.scope_tokens(f, tb))
        narrow, general = (a, b) if narrow_is_a else (b, a)
        nt, gt = (ta, tb) if narrow_is_a else (tb, ta)
        out.append(f" {narrow['claim_id']} names a narrower group (“{_short(nt, 50)}”) than the general statement in {general['claim_id']} (“{_short(gt, 50)}”); the requirements are compared for that narrower group.")
    return "".join(out)


def classify_pair(a: dict, b: dict, *, model_kind: str | None = None, dates: dict | None = None, supplements: dict | None = None) -> dict:
    dates = dates or {}
    ea, eb = _effective_attributes(a, supplements), _effective_attributes(b, supplements)
    ca, cb = {**a, "attributes": ea}, {**b, "attributes": eb}
    rel = {f: attr.relation(f, ea, eb) for f in attr.FIELDS}
    for f in ("exceptions", "documentation", "authority"):          # shown side by side; compared only for display
        if rel[f] == "unknown" and (attr.text_of(ea, f) or attr.text_of(eb, f)):
            rel[f] = "one_sided"

    def donated(field: str) -> bool:
        return bool((ea.get(field) or {}).get("supplemented_from") or (eb.get(field) or {}).get("supplemented_from"))

    def own(field: str) -> str:
        """A relation that rests on both claims' own passages; 'unknown' if a supplement was needed to reach it."""
        both_own = not (ea.get(field) or {}).get("supplemented_from") and not (eb.get(field) or {}).get("supplemented_from")
        return rel[field] if both_own else ("different" if rel[field] == "different" else "unknown")

    scope = {f: rel[f] for f in attr.SCOPE_FIELDS}
    own_scope = {f: own(f) for f in attr.SCOPE_FIELDS}
    req = rel["requirement"]
    exceptions_stated = [c for c, e in ((a, ea), (b, eb)) if attr.text_of(e, "exceptions")]
    different_scope = [f for f, r in scope.items() if r == "different"]
    same_scope = [f for f, r in own_scope.items() if r == "same"]
    unknown_scope = [f for f in attr.SCOPE_FIELDS if own_scope[f] == "unknown"]
    nested = [f for f in attr.SCOPE_FIELDS if own_scope[f] == "contains"]        # one claim names a narrower group inside the other's general statement

    # A conflict needs both passages to say who the rule is for (a general mention such as "a student" counts as saying so; wording found only in another passage does not).
    population_stated = all(attr.has_text(e, "population") and not (e.get("population") or {}).get("supplemented_from") for e in (ea, eb))
    link_found = _exception_link(a, b, ea, eb, exceptions_stated, donated) if req == "different" and exceptions_stated else None
    basis: list[str] = []
    cid = f"{a['claim_id']} and {b['claim_id']}"
    figs = f"“{_short(attr.text_of(ea, 'requirement'), 60)}” vs “{_short(attr.text_of(eb, 'requirement'), 60)}”"

    if req == "same" and not different_scope and rel["effective"] != "different":
        if model_kind == "apparent_agreement" and (same_scope or not unknown_scope):
            kind = "apparent_agreement"
            level = "medium" if same_scope else "low"
            explanation = f"{cid} state the same requirement ({_short(attr.text_of(ea, 'requirement'))}) and nothing in the passages shows a different scope."
            basis.append("The stated requirements have the same figures and the same direction (for example both are minimums).")
        else:
            kind, level = "insufficient_evidence", "low"
            explanation = (f"{cid} state the same requirement, so a difference in the requirement does not explain a conflict. "
                           "If they conflict, the reason is something these passages do not state.")
            basis.append("The stated requirements are identical.")
    elif req == "different" and exceptions_stated and link_found:
        holder, exc, how = link_found
        kind = "exception_relationship"
        other = b if holder is a else a
        level = "high" if how == "in_requirement_sentence" else "medium"
        explanation = (f"{holder['claim_id']} states an exception or exemption (“{_short(exc)}”) in its own quoted sentence, worded as part of the requirement it states "
                       f"({figs}). It is not shown to apply to the rule {other['claim_id']} states. The two may be a general rule and its exception rather than a conflict.")
        basis.append("The exception wording is in the quoted sentence of " + holder["claim_id"] + " and mentions the same kind of requirement as the other passage.")
        basis.append(f"The exception is attached to {holder['claim_id']} only; whether it applies to {other['claim_id']} is not established.")
    elif req == "different" and rel["effective"] == "different":
        kind = "temporal_difference"
        level = "medium"
        explanation = (f"{cid} state different requirements ({figs}) and different effective years or revisions "
                       f"({_short(attr.text_of(ea, 'effective'))} vs {_short(attr.text_of(eb, 'effective'))}). They may be successive versions of one rule.")
        basis.append("Both passages state an effective date or revision, and the years differ.")
        basis.append("Which version is current is not established by the passages.")
    elif req == "different" and different_scope:
        kind = "scope_difference"
        disjoint_all = all(attr.disjoint(f, ea, eb) for f in different_scope)
        level = "high" if disjoint_all and not any(donated(f) for f in different_scope) else "medium"
        parts = "; ".join(f"{attr.LABELS[f].lower()}: “{_short(attr.text_of(ea, f), 50)}” vs “{_short(attr.text_of(eb, f), 50)}”" for f in different_scope)
        explanation = f"{cid} state different requirements ({figs}) but their stated scope differs ({parts}), so they may not govern the same group."
        basis.append("The scope wording in the passages differs (compared by words, not by meaning)." if not disjoint_all else "The stated scope values share no words.")
        if any(donated(f) for f in different_scope):
            basis.append("Part of the scope comes from another passage of the same document.")
        if not disjoint_all:
            basis.append("One value may be a narrower form of the other, or a different wording of the same group; a reviewer should check.")
    elif req == "different" and same_scope and not different_scope and not exceptions_stated and population_stated:
        kind = "genuine_potential_contradiction"
        full = len(same_scope) >= 2 and not unknown_scope and rel["effective"] == "same"
        level = "high" if full else "medium"
        shared = "; ".join(f"{attr.LABELS[f].lower()}: “{_short(attr.text_of(ea, f), 50)}”" for f in same_scope)
        explanation = f"{cid} appear to govern the same context ({shared}) but state different requirements ({figs})."
        basis.append("Stated in both passages and the same: " + ", ".join(attr.LABELS[f].lower() for f in same_scope) + ".")
        if nested:
            explanation += _nested_sentence(a, b, ea, eb, nested)
            basis.append("The groups overlap: one claim is a general statement and the other names a narrower group inside it, so the rules can both apply to that narrower group.")
        if unknown_scope:
            basis.append("Not stated in at least one passage: " + ", ".join(attr.LABELS[f].lower() for f in unknown_scope) + ".")
        if rel["effective"] != "same":
            basis.append("No matching effective dates are stated, so a difference of version cannot be ruled out.")
    else:
        kind, level = "insufficient_evidence", "low"
        if req == "unknown":
            why = "a numeric requirement is not stated in both passages"
        elif req == "different" and same_scope and not population_stated and not exceptions_stated:
            lacking = [c["claim_id"] for c, e in ((a, ea), (b, eb)) if not attr.has_text(e, "population") or (e.get("population") or {}).get("supplemented_from")]
            why = f"who the requirement applies to is not stated in the passage of {' and '.join(lacking)}, so the two cannot be placed in the same scope"
        elif req == "different" and not same_scope and nested:
            why = ("one claim is a general statement and the other names a narrower group inside it, which overlap, but nothing else in the passages "
                   "(course, examination) is stated in both, so it cannot be shown that they govern the same requirement")
        elif req == "different" and not same_scope:
            plain = {"population": "group of students", "subject": "course", "context": "examination"}
            gaps = {c["claim_id"]: [plain[f] for f in attr.SCOPE_FIELDS if attr.field_missing(e, f)] for c, e in ((a, ea), (b, eb))}
            generic = [c["claim_id"] for c, e in ((a, ea), (b, eb)) if any(attr.has_text(e, f) and attr.field_missing(e, f) for f in attr.SCOPE_FIELDS)]
            if any(attr.has_text(e, f) for e in (ea, eb) for f in attr.SCOPE_FIELDS):
                why = ("no specific group, course or examination is stated in both passages (" + "; ".join(f"{k} does not name a specific {', '.join(v)}" for k, v in gaps.items() if v) + ")"
                       + (f". {' and '.join(generic)} mention{'s' if len(generic) == 1 else ''} only a general student or course" if generic else ""))
            else:
                why = "neither passage states who or which course the requirement applies to"
        else:
            why = "the passages do not state enough context"
        if req == "different" and exceptions_stated:
            why = ("an exception or exemption is stated, but nothing shows that it applies to the other rule, so a conflict cannot be told apart from a rule and its exception")
        explanation = f"The passages cannot establish whether {cid} conflict: {why}." + (_figures_sentence(a, b, ea, eb) if req == "different" else "")
        basis.append("Different figures alone do not show a conflict." if req == "different" else "Nothing comparable is stated.")

    missing = []
    for f in ("population", "subject", "context", "effective"):
        sides = [c["claim_id"] for c, e in ((a, ea), (b, eb)) if attr.field_missing(e, f)]
        general = [s for s, e in zip((a["claim_id"], b["claim_id"]), (ea, eb)) if s in sides and attr.has_text(e, f)]
        if sides and kind != "apparent_agreement":
            detail = f"Not stated in the passage of {' and '.join(sides)}."
            if general:
                detail = (f"Only a general mention ({' and '.join(attr.text_of(e, f) for s, e in zip((a['claim_id'], b['claim_id']), (ea, eb)) if s in general)}) is stated in the passage of "
                          f"{' and '.join(general)}; no specific one is named" + (f". Not stated at all in {' and '.join(s for s in sides if s not in general)}." if len(general) < len(sides) else "."))
            missing.append({"field": f, "label": attr.LABELS[f], "detail": detail})
    if kind in ISSUE_KINDS and rel["authority"] != "same":
        missing.append({"field": "authority", "label": attr.LABELS["authority"],
                        "detail": "Which statement takes precedence is not established by the system; only a stated authority is shown."})

    signals = []
    if a["document_id"] == b["document_id"]:
        signals.append({"code": "same_document", "text": "Both passages are from the same document."})
    stamps = {c["document_id"]: dates.get(c["document_id"]) for c in (a, b)}
    known = sorted({v[:10] for v in stamps.values() if v})
    if len(known) >= 2:
        signals.append({"code": "different_upload_dates", "text": f"The documents were uploaded on different dates ({', '.join(known)}). Upload dates are not policy effective dates and were not used."})
    return {
        "kind": kind, "label": LABELS[kind], "explanation": explanation,
        "confidence": {"level": level, "basis": basis}, "relations": rel,
        "missing_context": missing, "matrix": build_matrix(ca, cb, rel, dates), "signals": signals,
        "requirement_comparison": _requirement_comparison(a, b, ea, eb, req), "exceptions": _exceptions(a, b, ea, eb, link_found),
    }
