"""
Iterative evidence investigation: follow-up rounds are additive, never overwrite the original report, are admin-only,
and every claim in them is validated against passages the server retrieved.
"""

import json
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import database
import main
from auth_helpers import make_account
from fake_embedder import BagOfWordsEmbedder
from investigations import repository, view
from investigations import runtime as inv_runtime
from llm.errors import LLMUnavailable
from retrieval import builder, runtime
from retrieval_helpers import seed_document
from test_investigations import Caller, Q65, Q75, Stub, admin, rows

# Seven 12-word chunks per document: the rule, five unrelated filler chunks, and a last one saying who it applies to.
# The first run keeps the top five of each collection, and the last chunk shares no words with its question, so it is left out.
# Five DIFFERENT filler chunks (each shares only the word "course" with the question, repeated so that they outrank the last chunk, as before). They are distinct so that the document-diversity step, which sets
# aside near-copies of a stronger chunk, keeps them, as the original top-five cut-off this fixture relies on assumes.
FILLER = " ".join(" ".join(["course", "course", "course"] + [f"{w}{n}" for w in "library cafeteria hostel parking sports canteen lawn notice board".split()]) for n in range(1, 6))
DOC_A = f"{Q75} {FILLER} These rules apply to postgraduate scholars only across programmes listed here."
DOC_B = f"{Q65} {FILLER} These rules apply to undergraduate cadets only across programmes listed here."
QUESTION = "Every student must maintain at least percent attendance in each course"
GENERAL = "Extra handbook. Every student must maintain at least 70 percent attendance in each course. Library hours are posted."
ASK = "Who do these rules apply to postgraduate scholars undergraduate cadets"
SCOPED = {"postgraduate scholars": "These rules apply to postgraduate scholars only", "undergraduate cadets": "These rules apply to undergraduate cadets only"}


def extract(passages):
    out = []
    for n, p in enumerate(passages, start=1):
        for q, figure in ((Q75, "75"), (Q65, "65"), ("Every student must maintain at least 70 percent attendance in each course.", "70")):
            if q in p.text:
                out.append({"passage": n, "claim": q, "quote": q, "attributes": {"requirement": f"at least {figure} percent attendance"}})
        for who, quote in SCOPED.items():
            if quote in p.text:
                out.append({"passage": n, "claim": f"The rules apply to {who}.", "quote": quote, "attributes": {"population": who}})
    return json.dumps({"claims": out})


def compare(claims):
    """Group the attendance claims only (the ones that state a requirement)."""
    ids = [c["claim_id"] for c in claims if "percent" in (c.get("quote") or c.get("claim") or "")]
    return json.dumps({"findings": [{"kind": "possible_contradiction", "claims": ids[:2], "summary": "Different thresholds."}] if len(ids) >= 2 else [], "missing": []})


@pytest.fixture
def stub():
    s = Stub(extract=extract, compare=compare)
    inv_runtime.set_override(s)
    yield s
    inv_runtime.set_override(None)


@pytest.fixture
def world(monkeypatch, stub):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    with TestClient(main.app, raise_server_exceptions=False) as client:
        seed_document("course_materials", "policy-a.txt", text=DOC_A, chunk_size=12, overlap=0)
        seed_document("academic_regulations", "rules-b.txt", text=DOC_B, chunk_size=12, overlap=0)
        seed_document("research_documents", "handbook.txt", text=GENERAL, chunk_size=1500, overlap=10)
        e = BagOfWordsEmbedder()
        builder.build_indexes(e)
        runtime.set_embedder_override(e)
        yield client


def first(a, scopes=("course_materials", "academic_regulations")):
    r = a.run(scopes=scopes, question=QUESTION)
    assert r.status_code == 200, r.text
    return r.json()["investigation"]


def follow(a, inv_id, **body):
    return a.call("POST", f"/investigations/{inv_id}/follow-up", json=body)


def test_a_run_produces_an_original_finding_to_follow_up(world):
    inv = first(admin(world))
    f = inv["current"]["findings"][0]
    assert f["kind"] == "insufficient_evidence" and inv["rounds"] == []              # no scope stated in either quoted sentence
    assert inv["report"]["question"] == QUESTION


def test_a_follow_up_reevaluates_a_finding_without_touching_the_original(world):
    a = admin(world)
    inv = first(a)
    before = rows("SELECT report FROM investigations")[0]["report"]
    r = follow(a, inv["investigation_id"], question=ASK)
    assert r.status_code == 200, r.text
    got = r.json()
    rnd = got["investigation"]["rounds"][0]
    assert got["round_no"] == 1 and rnd["outcome"] == "new_evidence" and rnd["kind"] == "refined_search"
    assert rows("SELECT report FROM investigations")[0]["report"] == before         # byte-identical
    assert got["investigation"]["report"] == inv["report"]
    ids = [c["claim_id"] for c in rnd["claims"]]
    assert ids == ["C3", "C4"] and all(c["origin"] == "round-1" for c in rnd["claims"])      # numbering continues; origin recorded
    assert all(c["quote_check"] in ("exact_match", "whitespace_normalized", "case_insensitive") for c in rnd["claims"])
    change = rnd["conclusions_changed"][0]
    assert change["finding_id"] == "F1" and change["from"]["kind"] == "insufficient_evidence" and change["to"]["kind"] == "scope_difference"
    assert change["supplemented_by"] == ["C3", "C4"] and "Reclassified" in change["why"]
    assert any("not confirmed to apply" in reason for reason in rnd["reevaluations"][0]["reasons"])
    current = got["investigation"]["current"]["findings"][0]
    assert current["kind"] == "scope_difference" and current["updated_in_round"] == 1 and current["confidence"]["level"] != "high"
    assert current["history"][0]["kind"] == "insufficient_evidence"                  # the earlier conclusion stays visible
    assert got["investigation"]["report"]["findings"][0]["kind"] == "insufficient_evidence"


def test_expanding_to_another_authorised_collection_retrieves_new_passages(world, stub):
    a = admin(world)
    inv = first(a, scopes=("course_materials",))
    assert len(inv["current"]["claims"]) == 1
    r = follow(a, inv["investigation_id"], question="Handbook attendance requirement for every student", scopes=["course_materials", "research_documents"])
    rnd = r.json()["investigation"]["rounds"][0]
    assert rnd["kind"] == "expanded_collections" and rnd["scopes"] == ["course_materials", "research_documents"]
    assert "research_documents" in {p["knowledge_scope"] for p in rnd["passages"]} and all(p["new"] for p in rnd["passages"])
    assert [c["claim_id"] for c in rnd["claims"]][0] == "C2" and rnd["claims"][0]["knowledge_scope"] == "research_documents"
    new = r.json()["investigation"]["current"]["findings"]
    added = [f for f in new if f["is_new"]]
    assert len(added) == 1 and added[0]["origin"] == "round-1" and set(added[0]["claim_ids"]) == {"C1", "C2"}
    assert all("text" in p for p in rnd["passages"])                                  # exact passage text kept with the round


def test_no_new_evidence_is_stated_and_the_model_is_not_called(world, stub):
    a = admin(world)
    inv = first(a)
    follow(a, inv["investigation_id"], question=ASK)
    calls = len(stub.extract_calls)
    second = follow(a, inv["investigation_id"], question=ASK).json()["investigation"]["rounds"][1]
    assert second["outcome"] == "no_new_evidence" and "no new evidence" in second["explanation"] and second["claims"] == []
    assert len(stub.extract_calls) == calls and second["conclusions_changed"] == []
    assert len(rows("SELECT * FROM investigation_rounds")) == 2                       # the attempt is part of the history


def test_no_relevant_passages_is_recorded_and_nothing_is_inferred(world, stub, monkeypatch):
    a = admin(world)
    inv = first(a, scopes=("course_materials",))
    monkeypatch.setenv("RAG_MIN_SCORE", "0.99")
    rnd = follow(a, inv["investigation_id"], question="zebra giraffe xylophone quartz").json()["investigation"]["rounds"][0]
    monkeypatch.undo()
    assert rnd["outcome"] in ("no_relevant_passages", "no_new_evidence") and rnd["claims"] == [] and rnd["new_findings"] == []
    assert "nothing was inferred" in rnd["explanation"] or "no new evidence" in rnd["explanation"]


def test_claims_whose_quotes_are_not_in_the_passage_are_dropped(world, stub, monkeypatch):
    monkeypatch.setenv("INVESTIGATION_SENTENCE_CLAIMS", "off")           # these tests are about the MODEL's proposals being rejected, on their own
    a = admin(world)
    inv = first(a, scopes=("course_materials",))
    stub.extract_fn = lambda passages: json.dumps({"claims": [{"passage": 1, "claim": "Invented", "quote": "Attendance must be at least 10 percent.", "attributes": {}}]})
    rnd = follow(a, inv["investigation_id"], question=ASK).json()["investigation"]["rounds"][0]
    assert rnd["outcome"] == "no_claims_confirmed" and rnd["claims"] == [] and rnd["passages"]       # passages kept, claims rejected
    assert rnd["conclusions_changed"] == []


def test_a_model_failure_keeps_the_retrieved_passages_and_says_why(world, stub):
    a = admin(world)
    inv = first(a)
    before = rows("SELECT report FROM investigations")[0]["report"]
    stub.boom = LLMUnavailable("Ollama is not running.")
    r = follow(a, inv["investigation_id"], question=ASK)
    assert r.status_code == 200, r.text                                          # the round is recorded: the evidence was retrieved
    rnd = r.json()["investigation"]["rounds"][0]
    assert rnd["outcome"] == "extraction_failed" and rnd["claims"] == [] and rnd["new_findings"] == [] and rnd["conclusions_changed"] == []
    assert rnd["error"]["code"] and "could not analyse them" in rnd["explanation"]
    assert rnd["passages"] and all(p["text"] and p["analysis_status"] == "not_analysed_model_failed" for p in rnd["passages"])
    assert rows("SELECT report FROM investigations")[0]["report"] == before
    # asking again analyses the same passages instead of calling them "already known"
    stub.boom = None
    again = follow(a, inv["investigation_id"], question=ASK).json()["investigation"]["rounds"][1]
    assert again["outcome"] == "new_evidence" and {p["chunk_id"] for p in again["passages"]} >= {p["chunk_id"] for p in rnd["passages"]}
    assert all(p["analysis_status"] == "claims_confirmed" for p in again["passages"] if p["text"].startswith("These rules apply"))


def test_retrieved_passages_carry_full_text_and_retrieval_metadata(world):
    a = admin(world)
    inv = first(a)
    rnd = follow(a, inv["investigation_id"], question=ASK).json()["investigation"]["rounds"][0]
    stored = {r["chunk_id"]: r["text"] for r in rows("SELECT chunk_id, text FROM chunks")}
    assert rnd["passages"]
    for rank, p in enumerate(rnd["passages"], start=1):
        assert p["text"] == stored[p["chunk_id"]]                                 # exactly what was retrieved, not a summary
        assert p["filename"] in ("policy-a.txt", "rules-b.txt", "handbook.txt") and p["knowledge_scope"] and "page_number" in p
        assert isinstance(p["score"], float) and p["rank"] == rank and p["new"] is True and p["document_id"]
    assert rnd["effective_query"] and rnd["scopes"]


def test_rejected_claims_are_recorded_with_the_reason_and_the_passages_are_kept(world, stub, monkeypatch):
    monkeypatch.setenv("INVESTIGATION_SENTENCE_CLAIMS", "off")           # these tests are about the MODEL's proposals being rejected, on their own
    a = admin(world)
    inv = first(a)
    def proposals(passages):
        return json.dumps({"claims": [
            {"passage": 1, "claim": "Invented figure", "quote": "Attendance must be at least 10 percent.", "attributes": {}},
            {"passage": 1, "claim": "Too short", "quote": "short", "attributes": {}},
            {"passage": 1, "claim": "No quote", "quote": "", "attributes": {}},
            {"passage": 9, "claim": "Wrong passage", "quote": "These rules apply to postgraduate scholars only", "attributes": {}},
            {"passage": 1, "claim": "Very long", "quote": "x" * 300, "attributes": {}}]})
    stub.extract_fn = proposals
    rnd = follow(a, inv["investigation_id"], question=ASK).json()["investigation"]["rounds"][0]
    assert rnd["outcome"] == "no_claims_confirmed" and rnd["claims"] == []
    reasons = {x["claim"]: x["reason_code"] for x in rnd["rejected_claims"]}
    assert reasons["Invented figure"] == "quote_not_found" and reasons["Too short"] == "quote_too_short" and reasons["No quote"] == "quote_missing"
    assert reasons["Wrong passage"] == "invalid_passage" and reasons["Very long"] == "quote_too_long"
    assert all(x["reason"] for x in rnd["rejected_claims"])
    invented = [x for x in rnd["rejected_claims"] if x["claim"] == "Invented figure"][0]
    assert invented["proposed_quote"] == "Attendance must be at least 10 percent." and invented["filename"] and invented["chunk_id"]
    assert "quote" not in invented                                                    # never mistaken for confirmed evidence
    assert "5 proposed claim(s) were rejected" in rnd["explanation"]
    assert rnd["passages"] and all(p["text"] and p["analysis_status"] == "no_claims_confirmed" for p in rnd["passages"] if p["chunk_id"] in {x["chunk_id"] for x in rnd["rejected_claims"] if x["chunk_id"]})
    assert rnd["stats"]["claims_rejected"] == 5 and "rejected_claims" not in rnd["stats"]


def test_a_round_with_valid_and_rejected_claims_keeps_both_apart(world, stub):
    a = admin(world)
    inv = first(a)
    good = extract
    def mixed(passages):
        data = json.loads(good(passages))
        data["claims"].append({"passage": 1, "claim": "Invented", "quote": "Nothing like this is written anywhere.", "attributes": {}})
        return json.dumps(data)
    stub.extract_fn = mixed
    rnd = follow(a, inv["investigation_id"], question=ASK).json()["investigation"]["rounds"][0]
    assert len(rnd["claims"]) == 2 and [x["claim"] for x in rnd["rejected_claims"]] == ["Invented"]
    statuses = {p["chunk_id"]: p["analysis_status"] for p in rnd["passages"]}
    assert {c["chunk_id"] for c in rnd["claims"]} <= {k for k, v in statuses.items() if v == "claims_confirmed"}
    assert all(c["quote"] in next(p["text"] for p in rnd["passages"] if p["chunk_id"] == c["chunk_id"]) for c in rnd["claims"])


def test_passages_and_rejections_survive_reopening_and_the_original_report_is_unchanged(world, stub):
    a = admin(world)
    inv = first(a)
    before = rows("SELECT report FROM investigations")[0]["report"]
    stub.extract_fn = lambda passages: json.dumps({"claims": [{"passage": 1, "claim": "Invented", "quote": "Nothing like this is written anywhere.", "attributes": {}}]})
    iid = inv["investigation_id"]
    follow(a, iid, question=ASK)
    a.call("POST", f"/investigations/{iid}/save", json={})
    got = Caller(world, a.user).call("GET", f"/investigations/{iid}").json()["investigation"]["rounds"][0]
    assert got["passages"][0]["text"] and got["rejected_claims"][0]["reason_code"] == "quote_not_found"
    assert rows("SELECT report FROM investigations")[0]["report"] == before
    assert "passage_status" not in before


def test_a_finding_question_and_a_missing_condition_are_recorded_as_such(world):
    a = admin(world)
    inv = first(a)
    iid = inv["investigation_id"]
    r = follow(a, iid, finding_id="F1", focus="exceptions")
    assert r.status_code == 200
    rnd = r.json()["investigation"]["rounds"][0]
    assert rnd["kind"] == "missing_condition" and rnd["focus"] == "exceptions" and rnd["finding_id"] == "F1"
    assert "exceptions" in rnd["effective_query"].lower()
    plain = follow(a, iid, finding_id="F1").json()["investigation"]["rounds"][1]
    assert plain["kind"] == "finding_question"


def test_history_survives_save_reopen_and_a_new_session(world):
    a = admin(world)
    iid = first(a)["investigation_id"]
    follow(a, iid, question=ASK)
    assert a.call("POST", f"/investigations/{iid}/save", json={"title": "Attendance"}).status_code == 200
    listed = a.call("GET", "/investigations").json()["investigations"][0]
    assert listed["rounds"] == 1
    again = Caller(world, a.user)                                                       # a new session for the same admin
    got = again.call("GET", f"/investigations/{iid}").json()["investigation"]
    assert len(got["rounds"]) == 1 and got["rounds"][0]["created_at"] and got["current"]["findings"][0]["updated_in_round"] == 1
    assert got["report"]["findings"][0]["kind"] == "insufficient_evidence"             # original still original
    assert [p["new"] for p in got["rounds"][0]["passages"]] and got["rounds"][0]["claims"][0]["quote"]


def test_deleting_an_investigation_deletes_its_rounds_only(world):
    a = admin(world)
    one, two = first(a)["investigation_id"], first(a)["investigation_id"]
    follow(a, one, question=ASK)
    follow(a, two, question=ASK)
    assert a.call("DELETE", f"/investigations/{one}").status_code in (200, 204)
    left = rows("SELECT investigation_id FROM investigation_rounds")
    assert [r["investigation_id"] for r in left] == [two]


# ------------------------------------------------------------------ authorization and trust

@pytest.mark.parametrize("role", ["student", "researcher"])
def test_non_admins_cannot_follow_up_and_no_model_time_is_spent(world, stub, role):
    iid = first(admin(world))["investigation_id"]
    calls = len(stub.extract_calls)
    r = Caller(world, make_account(role)).call("POST", f"/investigations/{iid}/follow-up", json={"question": ASK})
    assert r.status_code == 403 and r.json()["error_code"] == "not_admin"
    assert len(stub.extract_calls) == calls and rows("SELECT * FROM investigation_rounds") == []


def test_another_admin_gets_not_found_before_any_work(world, stub):
    iid = first(admin(world))["investigation_id"]
    calls = len(stub.extract_calls)
    other = Caller(world, make_account("admin"))
    r = other.call("POST", f"/investigations/{iid}/follow-up", json={"question": ASK})
    assert r.status_code == 404 and r.json()["error_code"] == "investigation_not_found"
    assert len(stub.extract_calls) == calls and rows("SELECT * FROM investigation_rounds") == []
    assert other.call("POST", f"/investigations/{uuid4()}/follow-up", json={"question": ASK}).status_code == 404


def test_signed_out_and_missing_csrf_are_refused(world):
    a = admin(world)
    iid = first(a)["investigation_id"]
    world.cookies.clear()
    assert world.post(f"/investigations/{iid}/follow-up", json={"question": ASK}).status_code in (401, 403)
    headers = {k: v for k, v in a.headers.items() if k.lower() != "x-csrf-token"}
    assert world.post(f"/investigations/{iid}/follow-up", json={"question": ASK}, cookies=a.cookies, headers=headers).status_code in (400, 403)
    assert rows("SELECT * FROM investigation_rounds") == []


def test_client_supplied_claims_and_evidence_are_ignored(world):
    a = admin(world)
    iid = first(a)["investigation_id"]
    forged = {"claims": [{"claim_id": "C99", "quote": "Attendance is optional."}], "evidence": ["x"], "new_findings": [{"kind": "genuine_potential_contradiction"}], "passages": [{"text": "forged"}]}
    r = follow(a, iid, question=ASK, **forged)
    assert r.status_code == 200
    blob = json.dumps(r.json()["investigation"])
    assert "Attendance is optional" not in blob and "forged" not in blob and "C99" not in blob


@pytest.mark.parametrize("body,status,code", [
    ({}, 422, None), ({"focus": "exceptions"}, 422, None), ({"question": ASK, "scopes": ["nonexistent_scope"]}, 422, "invalid_scopes"),
    ({"finding_id": "F9"}, 404, "finding_not_found"), ({"finding_id": "../etc"}, 422, None), ({"finding_id": "F1", "focus": "bogus"}, 422, "invalid_focus"),
    ({"question": "short"}, 422, None)])
def test_invalid_follow_ups_are_rejected_and_store_nothing(world, stub, body, status, code):
    a = admin(world)
    iid = first(a)["investigation_id"]
    calls = len(stub.extract_calls)
    r = follow(a, iid, **body)
    assert r.status_code == status
    if code:
        assert r.json()["error_code"] == code
    assert rows("SELECT * FROM investigation_rounds") == [] and len(stub.extract_calls) == calls


def test_the_round_limit_is_enforced(world, monkeypatch):
    a = admin(world)
    iid = first(a)["investigation_id"]
    monkeypatch.setattr(repository, "MAX_ROUNDS", 1)
    assert follow(a, iid, question=ASK).status_code == 200
    r = follow(a, iid, question="Handbook attendance requirement for every student")
    assert r.status_code == 409 and r.json()["error_code"] == "round_limit"
    assert len(rows("SELECT * FROM investigation_rounds")) == 1


# ------------------------------------------------------------------ older reports and the merged view

LEGACY = {"question": QUESTION, "scopes": ["course_materials"], "outcome": "findings", "claims": [{"claim_id": "C1", "claim": "x", "quote": Q75, "document_id": "d", "filename": "a.txt",
          "knowledge_scope": "course_materials", "chunk_id": "old-chunk", "page_number": None}],
          "findings": [{"finding_id": "F1", "kind": "possible_contradiction", "label": "Possible contradiction", "summary": "old", "claim_ids": ["C1", "C1"], "evidence": [],
                        "review_status": "needs_human_review"}],
          "missing_information": [], "recommendations": [], "gaps": [], "counts": {"claims": 1, "findings": 1}, "graph": {"nodes": [], "edges": []}}


def test_a_report_saved_before_this_upgrade_still_opens_and_accepts_follow_ups(world):
    a = admin(world)
    iid = str(uuid4())
    with database.get_connection() as c:
        c.execute("""INSERT INTO investigations (investigation_id, user_id, title, question, scopes, saved, outcome, counts, model, report, created_at, updated_at)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (iid, a.user["user_id"] if isinstance(a.user, dict) else a.user.user_id, "Old", QUESTION, json.dumps(["course_materials"]), 1, "findings", "{}", "m",
                   json.dumps(LEGACY), "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"))
    got = a.call("GET", f"/investigations/{iid}")
    assert got.status_code == 200 and got.json()["investigation"]["current"]["findings"][0]["kind"] == "possible_contradiction"
    r = follow(a, iid, question=ASK, scopes=["course_materials", "academic_regulations"])
    assert r.status_code == 200, r.text
    after = r.json()["investigation"]
    assert after["current"]["findings"][0]["kind"] == "possible_contradiction"          # v1 findings are not re-evaluated
    assert after["rounds"][0]["reevaluations"] == [] and after["report"]["findings"][0]["summary"] == "old"


def test_merge_never_mutates_its_inputs_and_keeps_history():
    report = {"claims": [{"claim_id": "C1", "origin": "original", "document_id": "d1", "filename": "a.txt", "knowledge_scope": "course_materials", "claim": "x"}], "findings": [{"finding_id": "F1", "kind": "insufficient_evidence", "label": "Insufficient evidence", "claim_ids": ["C1", "C2"],
              "confidence": {"level": "low"}, "classification_version": 2, "explanation": "e", "evidence": []}], "missing_information": [], "recommendations": [], "scopes": []}
    rnd = {"round_no": 1, "claims": [{"claim_id": "C2", "origin": "round-1", "document_id": "d2", "filename": "b.txt", "knowledge_scope": "course_materials", "claim": "y"}], "new_findings": [], "gaps": [], "reevaluations": [
        {"finding_id": "F1", "changed": True, "previous": {"kind": "insufficient_evidence"}, "current": {"finding_id": "F1", "kind": "scope_difference", "label": "Scope difference", "claim_ids": ["C1", "C2"], "confidence": {"level": "medium"}, "explanation": "e2", "evidence": []}, "reasons": ["why"]}]}
    import copy
    r0, d0 = copy.deepcopy(report), copy.deepcopy(rnd)
    merged = view.merge(report, [rnd])
    assert report == r0 and rnd == d0
    f = merged["findings"][0]
    assert f["kind"] == "scope_difference" and f["updated_in_round"] == 1 and f["history"][0]["kind"] == "insufficient_evidence"
    assert [c["claim_id"] for c in merged["claims"]] == ["C1", "C2"]


# ------------------------------------------------------------------ passages in the report itself

def test_a_new_report_stores_every_retrieved_passage_in_full_with_its_status_and_rejected_proposals(world, stub):
    good = extract
    def mixed(passages):
        data = json.loads(good(passages))
        data["claims"].append({"passage": 1, "claim": "Invented", "quote": "Nothing like this is written anywhere.", "attributes": {}})
        return json.dumps(data)
    stub.extract_fn = mixed
    inv = admin(world).run(scopes=("course_materials", "academic_regulations"), question=QUESTION).json()["investigation"]
    stored = {r["chunk_id"]: r["text"] for r in rows("SELECT chunk_id, text FROM chunks")}
    passages = inv["report"]["passages"]
    retrieval = inv["report"]["stats"]["retrieval"]                    # 14 relevant passages were found, the best five of each collection were read, the other four are listed with a reason
    assert retrieval["passages_retrieved"] == 14 and len(passages) == 10 == retrieval["passages_selected"] and retrieval["skipped_by_reason"] == {"passage_limit": 4}
    assert len(retrieval["skipped"]) == 4 and all(x["reason"] and x["filename"] and x["chunk_id"] for x in retrieval["skipped"])
    assert all(p["text"] == stored[p["chunk_id"]] and p["filename"] and p["knowledge_scope"] and p["rank"] for p in passages)
    status = {p["chunk_id"]: p["analysis_status"] for p in passages}
    assert {c["chunk_id"] for c in inv["report"]["claims"]} <= {k for k, v in status.items() if v == "claims_confirmed"}
    assert {x["claim"] for x in inv["report"]["rejected_claims"]} == {"Invented"} and {x["reason_code"] for x in inv["report"]["rejected_claims"]} == {"quote_not_found"}
    assert [{k: v for k, v in p.items() if k != "origin"} for p in inv["current"]["passages"]] == passages and inv["current"]["rejected_claims"][0]["origin"] == "original"
    assert "rejected_claims" not in inv["report"]["stats"] and "passage_status" not in inv["report"]["stats"]


def test_the_current_view_lists_follow_up_passages_once_with_where_they_came_from(world):
    a = admin(world)
    inv = first(a)
    got = follow(a, inv["investigation_id"], question=ASK).json()["investigation"]
    chunks = [p["chunk_id"] for p in got["current"]["passages"]]
    assert len(chunks) == len(set(chunks)) and len(chunks) > len(inv["report"]["passages"])
    origins = {p["origin"] for p in got["current"]["passages"]}
    assert origins == {"original", "round-1"}
    assert all(p["origin"] == "original" for p in got["current"]["passages"] if p["chunk_id"] in {q["chunk_id"] for q in inv["report"]["passages"]})


def test_reports_saved_without_passage_text_get_it_back_from_the_document_without_changing_the_stored_report(world):
    a = admin(world)
    iid = str(uuid4())
    chunk = rows("SELECT chunk_id, document_id, text FROM chunks LIMIT 1")[0]
    legacy = dict(LEGACY, passages=[{"chunk_id": chunk["chunk_id"], "document_id": chunk["document_id"], "filename": "policy-a.txt", "knowledge_scope": "course_materials", "page_number": None, "score": 0.3, "new": True},
                                    {"chunk_id": "gone", "document_id": "x", "filename": "deleted.txt", "knowledge_scope": "course_materials", "page_number": None, "score": 0.1, "new": True}])
    stored = json.dumps(legacy)
    with database.get_connection() as c:
        c.execute("""INSERT INTO investigations (investigation_id, user_id, title, question, scopes, saved, outcome, counts, model, report, created_at, updated_at)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (iid, a.user["user_id"] if isinstance(a.user, dict) else a.user.user_id, "Old", QUESTION, json.dumps(["course_materials"]), 1, "findings", "{}", "m",
                                                           stored, "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"))
    got = a.call("GET", f"/investigations/{iid}").json()["investigation"]
    shown = {p["chunk_id"]: p for p in got["current"]["passages"]}
    assert shown[chunk["chunk_id"]]["text"] == chunk["text"] and shown[chunk["chunk_id"]]["text_source"] == "current_document"
    assert "text" not in shown["gone"]                                                  # the document is gone: nothing is made up
    with database.get_connection() as c:
        assert c.execute("SELECT report FROM investigations WHERE investigation_id = ?", (iid,)).fetchone()["report"] == stored


def test_a_failed_comparison_in_a_follow_up_says_so_and_invents_nothing(world, stub):
    a = admin(world)
    inv = first(a, scopes=("course_materials",))
    stub.compare_fn = lambda claims: "I could not decide."
    rnd = follow(a, inv["investigation_id"], question="Handbook attendance requirement for every student", scopes=["course_materials", "research_documents"]).json()["investigation"]["rounds"][0]
    assert rnd["new_findings"] == [] and rnd["claims"]
    assert any("comparison step could not be completed" in g["text"] for g in rnd["gaps"]) and rnd["stats"]["comparison_failure"]["code"] == "invalid_model_response"

