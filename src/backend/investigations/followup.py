"""
Iterative investigation: one follow-up round on an existing investigation.

A round re-searches (the original collections, a refined query, or more admin-authorised collections), keeps only passages that
are NEW to the investigation, extracts quote-checked claims from them, compares them with everything already known, and
re-evaluates earlier findings where the new passages supply missing context. It returns a round record. It never edits the
original report or an earlier round, and when nothing new turns up it says so instead of producing an answer.
"""

from __future__ import annotations

from datetime import datetime, timezone

from governance.access_control import ROLE_PERMISSIONS
from investigations import analysis, classify, gathering, prompts
from investigations import attributes as attr
from investigations import runtime as investigator_runtime
from investigations import view
from llm.errors import ContextBudgetExceeded, LLMError

MAX_ROUNDS = 10
FOCUS_FIELDS = tuple(f for f in attr.FIELDS if f != "requirement")
SUPPLEMENT_FIELDS = ("population", "subject", "context", "exceptions", "documentation", "authority", "effective")
MAX_REEVALUATIONS = 20
INSTRUCTIONS = {
    "refined_search": "Searched the original collections again with a refined question.",
    "finding_question": "Searched for more evidence about one finding.",
    "missing_condition": "Searched for a condition that the report lists as missing.",
    "expanded_collections": "Searched additional collections.",
}


def round_kind(scopes: list[str], original: list[str], finding_id: str | None, focus: str | None) -> str:
    if set(scopes) - set(original):
        return "expanded_collections"
    if focus:
        return "missing_condition"
    return "finding_question" if finding_id else "refined_search"


def compose_query(question: str | None, finding: dict | None, focus: str | None, claims: dict, original: str) -> str:
    parts = [question.strip()] if question and question.strip() else []
    if finding:
        texts = " | ".join(claims[i]["claim"] for i in finding["claim_ids"] if i in claims)
        parts.append(f"{attr.LABELS[focus]} for: {texts}" if focus else f"More about: {texts}")
    return (" ".join(parts) or original)[:analysis.MAX_QUESTION_CHARS]


def _number(claim_id: str) -> int:
    return int(claim_id[1:]) if claim_id[1:].isdigit() else 0


def _supplements(finding: dict, claims: dict, donors: list[dict]) -> dict:
    """Context stated in OTHER passages of the same document (from follow-up evidence), for the claims of one finding."""
    out: dict[str, dict] = {}
    for claim_id in finding["claim_ids"]:
        claim = claims.get(claim_id)
        if claim is None:
            continue
        for donor in donors:
            if donor["document_id"] != claim["document_id"] or donor["chunk_id"] == claim["chunk_id"]:
                continue
            for field in SUPPLEMENT_FIELDS:
                value = donor["attributes"].get(field)
                if value and value.get("text") and attr.field_missing(claim["attributes"], field) and field not in out.get(claim_id, {}):
                    out.setdefault(claim_id, {})[field] = {"text": value["text"], "quote_check": value.get("quote_check", "exact_match"), "claim_id": donor["claim_id"]}
    return out


def _reevaluate(current: dict, claims: dict, donors: list[dict], dates: dict, round_no: int, targeted: bool) -> dict | None:
    if current.get("classification_version") != 2 or any(i not in claims for i in current["claim_ids"]):
        return None
    supplements = _supplements(current, claims, donors)
    if not supplements and not targeted:
        return None
    a, b = (claims[i] for i in current["claim_ids"])
    group = {"kind": current.get("model_proposed_kind") or "possible_contradiction", "summary": current.get("model_summary", "")}
    fresh = analysis.make_finding(current["finding_id"], a, b, group, dates, origin=current.get("origin", "original"), supplements=supplements)
    fresh["reevaluated_in_round"] = round_no
    before, after = current["confidence"]["level"], fresh["confidence"]["level"]
    changed = fresh["kind"] != current["kind"] or before != after
    used = sorted({d["claim_id"] for m in supplements.values() for d in m.values()}, key=_number)
    reasons = []
    if not supplements:
        reasons.append("The new passages did not state any context that was missing from this finding, so its classification stands.")
    else:
        found = []
        for claim_id, fields in sorted(supplements.items()):
            for field, donor in fields.items():
                found.append(f"{attr.LABELS[field].lower()} for {claim_id} (“{donor['text'][:60]}”, from {donor['claim_id']})")
        reasons.append("New passages from the same documents state " + "; ".join(found) + ". They were not confirmed to apply to the quoted claim, so they can relabel the finding but not strengthen it.")
        if fresh["kind"] != current["kind"]:
            reasons.append(f"Reclassified from {current['label']} to {fresh['label']}. {fresh['explanation']}")
        elif before != after:
            reasons.append(f"Confidence changed from {before} to {after}.")
        else:
            reasons.append("The classification and confidence did not change.")
    return {"finding_id": current["finding_id"], "previous": {"kind": current["kind"], "label": current["label"], "confidence": before},
            "current": fresh, "changed": changed, "reasons": reasons, "supplemented_by": used}


def run(investigation: dict, *, question: str | None, scopes: list[str] | None, finding_id: str | None, focus: str | None, investigator=None) -> dict:
    """Build the next round for `investigation` (as returned by repository.get). Authorization is the caller's job."""
    investigator = investigator or investigator_runtime.get_investigator()
    report, rounds = investigation["report"], investigation["rounds"]
    original = list(report.get("scopes", []))
    scopes = list(dict.fromkeys(scopes or original))
    allowed = set(ROLE_PERMISSIONS["admin"])
    if not scopes or any(s not in allowed for s in scopes):
        raise analysis.InvestigationError(422, "invalid_scopes", "Choose one or more existing collections.")
    state = investigation["current"]
    claims = {c["claim_id"]: c for c in state["claims"]}
    current_by_id = {f["finding_id"]: f for f in state["findings"]}
    finding = None
    if finding_id is not None:
        finding = current_by_id.get(finding_id)
        if finding is None:
            raise analysis.InvestigationError(404, "finding_not_found", "That finding is not part of this investigation.")
    if focus is not None and (focus not in FOCUS_FIELDS or finding is None):
        raise analysis.InvestigationError(422, "invalid_focus", "A missing condition needs a finding and one of the listed conditions.")
    if not (question and question.strip()) and not finding:
        raise analysis.InvestigationError(422, "question_required", "Write a question, or choose a finding to look into.")
    kind = round_kind(scopes, original, finding_id, focus)
    query = compose_query(question, finding, focus, claims, report.get("question", ""))
    round_no = len(rounds) + 1

    # A passage the model could not analyse in an earlier round is not "known": it is retrieved again so that it can be analysed.
    retry = {"not_analysed_model_failed"}
    known = ({c["chunk_id"] for c in state["claims"]} | {p["chunk_id"] for p in report.get("passages", [])}
             | {p["chunk_id"] for r in rounds for p in r.get("passages", []) if p.get("analysis_status") not in retry})
    follow_mode = report.get("mode") if report.get("mode") in gathering.MODES else "fast"          # a follow-up reads as deeply as the investigation it continues
    gathered = gathering.gather(query, scopes, follow_mode, known_chunks=frozenset(known))
    hits, gaps, already = gathered.candidates, gathered.gaps, gathered.already
    base = {"round_no": round_no, "kind": kind, "instruction": INSTRUCTIONS[kind], "question": (question or "").strip() or query, "effective_query": query,
            "scopes": scopes, "finding_id": finding_id, "focus": focus, "created_at": datetime.now(timezone.utc).isoformat(),
            "passages": [dict(analysis.passage_record(h, new=True, with_text=True), rank=n, analysis_status="not_analysed") for n, h in enumerate(hits, start=1)], "already_known_passages": already,
            "claims": [], "rejected_claims": [], "new_findings": [], "reevaluations": [], "conclusions_changed": [], "gaps": gaps, "model": None, "stats": {}}

    if not hits:
        base["stats"] = {"retrieval": analysis.retrieval_summary(gathered, {}, {})}
        relevant = already > 0
        base["outcome"] = "no_new_evidence" if relevant else "no_relevant_passages"
        base["explanation"] = (f"The search found {already} relevant passage(s), but all of them were already part of this investigation, so there is no new evidence. No conclusion was changed."
                               if relevant else "The search found no relevant passages in the chosen collections. No conclusion was changed, and nothing was inferred.")
        return base

    start = max((_number(i) for i in claims), default=0) + 1
    try:
        new_claims, stats, more = analysis.extract_claims(query, hits, investigator, start=start, origin=f"round-{round_no}", verify_sources=True)
    except (ContextBudgetExceeded, LLMError) as error:
        # The passages were retrieved, so they are kept even though the model could not read them. Nothing is inferred from them.
        for p in base["passages"]:
            p["analysis_status"] = "not_analysed_model_failed"
        base["outcome"] = "extraction_failed"
        base["error"] = {"code": error.code, "reason": error.reason}
        base["explanation"] = (f"{len(hits)} new passage(s) were retrieved, but the model could not analyse them ({error.reason}) so no claims were extracted. "
                               "The passages are recorded below, and asking again will analyse them. No conclusion was changed.")
        return base
    status = stats.pop("passage_status", {})
    units = stats.pop("passage_units", {})
    base["rejected_claims"] = stats.pop("rejected_claims", [])
    for p in base["passages"]:
        p["analysis_status"] = status.get(p["chunk_id"], "not_analysed")
        if p["chunk_id"] in units:
            p["units"] = units[p["chunk_id"]]
    stats["retrieval"] = analysis.retrieval_summary(gathered, status, stats)
    base["gaps"] += more
    base["claims"], base["stats"], base["model"] = new_claims, stats, stats.get("model")
    if not new_claims:
        base["outcome"] = "no_claims_confirmed"
        base["explanation"] = (f"{len(hits)} new passage(s) were retrieved, but no claim in them could be confirmed with a quote found word for word. "
                               f"{len(base['rejected_claims'])} proposed claim(s) were rejected, with the reason for each. The passages are recorded below. No conclusion was changed.")
        return base

    universe = {**claims, **{c["claim_id"]: c for c in new_claims}}
    donors = [c for r in rounds for c in r.get("claims", [])] + new_claims
    dates = analysis.upload_dates({c["document_id"] for c in universe.values()})
    ordered = new_claims + [c for c in state["claims"]]
    groups, model_gaps, compare_stats, more = analysis.group_claims(query, ordered, investigator)
    base["gaps"] += more + [{"source": "model_suggested", "text": t} for t in model_gaps]
    base["stats"].update(compare_stats)
    existing_pairs = {frozenset(f["claim_ids"]) for f in state["findings"]}
    next_number = max((int(f["finding_id"][1:]) for f in state["findings"] if f["finding_id"][1:].isdigit()), default=0) + 1
    new_findings, pair_stats = analysis.pair_findings(groups, universe, dates, next_number=next_number, origin=f"round-{round_no}",
                                                      must_include={c["claim_id"] for c in new_claims}, skip_pairs=existing_pairs, limit=analysis.MAX_FINDINGS)
    base["new_findings"] = new_findings
    base["stats"].update(pair_stats)

    for f in state["findings"]:
        if len(base["reevaluations"]) >= MAX_REEVALUATIONS:
            break
        result = _reevaluate(f, universe, donors, dates, round_no, targeted=(f["finding_id"] == finding_id))
        if result:
            base["reevaluations"].append(result)
            if result["changed"]:
                base["conclusions_changed"].append({
                    "finding_id": f["finding_id"], "from": result["previous"], "to": {"kind": result["current"]["kind"], "label": result["current"]["label"], "confidence": result["current"]["confidence"]["level"]},
                    "why": result["reasons"][-1], "supplemented_by": result["supplemented_by"]})
    base["outcome"] = "partial" if any(g.get("partial") for g in base["gaps"]) else "new_evidence"
    base["explanation"] = (f"Found {len(hits)} new passage(s) and confirmed {len(new_claims)} new claim(s). "
                           f"{len(new_findings)} new finding(s). {len(base['conclusions_changed'])} earlier conclusion(s) changed. "
                           + ("The original report was not changed." ))
    return base
