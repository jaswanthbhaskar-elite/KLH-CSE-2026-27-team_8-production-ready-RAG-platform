"""
The "current" view of an investigation: the original report plus every follow-up round, merged for display.
Nothing is overwritten. The original findings stay in `report`; here each finding carries its history, so a reader
can see what it said at first, what each round changed, and why. Pure functions: no database, no model.
"""

from __future__ import annotations

from investigations import analysis


def _state(finding: dict, round_no: int, at: str | None) -> dict:
    confidence = (finding.get("confidence") or {}).get("level")
    return {"round_no": round_no, "at": at, "kind": finding["kind"], "label": finding["label"], "confidence": confidence,
            "explanation": finding.get("explanation") or finding.get("summary", "")}


def merge(report: dict, rounds: list[dict]) -> dict:
    claims = [dict(c, origin=c.get("origin", "original")) for c in report.get("claims", [])]
    latest: dict[str, dict] = {}
    history: dict[str, list[dict]] = {}
    updated: dict[str, int] = {}
    order: list[str] = []
    for f in report.get("findings", []):
        latest[f["finding_id"]] = dict(f, origin=f.get("origin", "original"))
        history[f["finding_id"]] = [_state(f, 0, report.get("generated_at"))]
        order.append(f["finding_id"])
    for r in sorted(rounds, key=lambda r: r["round_no"]):
        claims += r.get("claims", [])
        for nf in r.get("new_findings", []):
            latest[nf["finding_id"]] = nf
            history[nf["finding_id"]] = [_state(nf, r["round_no"], r.get("created_at"))]
            order.append(nf["finding_id"])
        for ev in r.get("reevaluations", []):
            fid = ev["finding_id"]
            if fid not in latest:
                continue
            if ev["changed"]:
                latest[fid] = dict(ev["current"], origin=latest[fid].get("origin", "original"))
                updated[fid] = r["round_no"]
            history[fid].append(_state(ev["current"], r["round_no"], r.get("created_at")) | {"changed": ev["changed"], "reasons": ev.get("reasons", [])})
    findings = []
    for fid in order:
        f = dict(latest[fid])
        f["history"] = history[fid]
        f["updated_in_round"] = updated.get(fid)
        f["is_new"] = f.get("origin", "original") != "original"
        findings.append(f)
    missing = list(report.get("missing_information", []))
    for r in sorted(rounds, key=lambda r: r["round_no"]):
        missing += [dict(g, round_no=r["round_no"]) for g in r.get("gaps", [])]
    skipped, not_compared = [], []
    for origin, source in [("original", report)] + [(f"round-{r['round_no']}", r) for r in sorted(rounds, key=lambda r: r["round_no"])]:
        stats = source.get("stats") or {}
        skipped += [dict(x, origin=origin) for x in stats.get("comparisons_skipped", [])]
        not_compared += [dict(x, origin=origin) for x in stats.get("claims_not_compared", [])]
    passages, rejected = {}, []
    for origin, round_no, source in [("original", 0, report)] + [(f"round-{r['round_no']}", r["round_no"], r) for r in sorted(rounds, key=lambda r: r["round_no"])]:
        for p in source.get("passages", []):
            if p.get("chunk_id") in passages:                      # asked about again: keep where it first appeared, show its latest status
                passages[p["chunk_id"]]["analysis_status"] = p.get("analysis_status", passages[p["chunk_id"]].get("analysis_status"))
            elif p.get("chunk_id"):
                passages[p["chunk_id"]] = dict(p, origin=origin)
        rejected += [dict(x, origin=origin, round_no=round_no) for x in source.get("rejected_claims", [])]
    return {
        "passages": list(passages.values()), "rejected_claims": rejected, "comparisons_skipped": skipped, "claims_not_compared": not_compared,
        "claims": claims, "findings": findings, "missing_information": missing,
        "recommendations": analysis.recommendations(findings, [g for g in missing if g.get("source") == "system"]),
        "graph": analysis.build_graph(claims, findings),
        "counts": {"claims": len(claims), "findings": len(findings), "rounds": len(rounds),
                   **{k: sum(1 for f in findings if f["kind"] == k) for k in {f["kind"] for f in findings}}},
    }
