"""
Slice 2b end to end through /query: answer validation, citation rebuild and extractive answers.
Shadow mode (default) only logs; enforce mode withholds the whole answer on any unsupported claim.
Rule-based structural consistency checks only: not semantic entailment, not verification of truth.
Ollama is a counting stub; no network and no model.
"""

import json

import pytest
from auth_helpers import LegacyClient as TestClient

import main
from fake_embedder import BagOfWordsEmbedder
from grounding import pipeline
from llm import runtime as llm_runtime
from llm.service import Answer
from retrieval import builder, runtime
from retrieval_helpers import seed_document

ATT = ("Attendance policy. Every student must maintain at least 75 percent attendance in each course. "
       "Students with shortage may apply for condonation. The library is open until 9 pm.")
Q = "What is the minimum attendance requirement"
GOOD = "The minimum attendance requirement is 75 percent."


class Generator:
    def __init__(self, text=GOOD, sufficient=True, cite=True):
        self.calls, self.text, self.sufficient, self.cite = 0, text, sufficient, cite

    def generate(self, question, hits):
        self.calls += 1
        return Answer(text=self.text, sufficient=self.sufficient, cited_hits=list(hits[:1]) if self.cite else [],
                      context_hits=list(hits), model="stub", diagnostics=None)


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    with TestClient(main.app) as c:
        yield c


def setup(monkeypatch, mode, gen, text=ATT):
    if mode:
        monkeypatch.setenv("GROUNDING_MODE", mode)
    else:
        monkeypatch.delenv("GROUNDING_MODE", raising=False)
    seed_document("course_materials", "policy.txt", text=text, chunk_size=1500, overlap=10)
    e = BagOfWordsEmbedder()
    builder.build_indexes(e)
    runtime.set_embedder_override(e)
    llm_runtime.set_generator_override(gen)
    return gen


def ask(api, q=Q):
    return api.post("/query", json={"question": q, "user_id": "student001", "purpose": "academic",
                                    "knowledge_scope": ["course_materials"]})


def ctx(audit_log):
    ev = [e for e in audit_log.events if e.get("event") == "request_decision" and (e.get("context") or {}).get("grounding_mode")]
    return ev[-1]["context"]


# ---------------------------------------------------------------- shadow: log, never change

@pytest.mark.parametrize("text", [GOOD, "The minimum attendance requirement is 80 percent.",
                                  "The minimum attendance requirement is 75 percent and students who fail are expelled."])
def test_shadow_never_changes_the_response(api, monkeypatch, audit_log, text):
    gen = setup(monkeypatch, None, Generator(text))
    body = ask(api).json()
    assert body["status"] == "answered" and body["answer"] == text and gen.calls == 1
    c = ctx(audit_log)
    assert c["grounding_mode"] == "shadow" and c["grounding_action"] == "passthrough"
    assert c["grounding_val_outcome"] == ("accepted" if text == GOOD else "rejected")


def test_shadow_keeps_the_original_citations(api, monkeypatch):
    setup(monkeypatch, None, Generator())
    body = ask(api).json()
    assert body["citations"][0]["excerpt"].startswith("Attendance policy.")     # whole chunk, as before 2b


def test_shadow_does_not_label_general_rules(api, monkeypatch):
    setup(monkeypatch, None, Generator())
    body = ask(api, Q + " for engineering students").json()
    assert body["answer"] == GOOD


def test_shadow_validator_failure_is_logged_not_raised(api, monkeypatch, audit_log):
    setup(monkeypatch, None, Generator())
    monkeypatch.setattr(pipeline, "validate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    body = ask(api).json()
    assert body["status"] == "answered" and ctx(audit_log)["grounding_val_outcome"] == "error"


def test_shadow_still_logs_what_the_extractive_answer_would_be(api, monkeypatch, audit_log):
    gen = setup(monkeypatch, None, Generator("Students may apply for condonation if short of attendance."))
    body = ask(api, "Explain the condonation process for attendance shortage").json()
    assert body["status"] == "answered" and gen.calls == 1
    assert ctx(audit_log)["grounding_extract_sentences"] >= 1


# ---------------------------------------------------------------- enforce

def test_enforce_serves_a_supported_answer_with_exact_citations(api, monkeypatch, audit_log):
    gen = setup(monkeypatch, "enforce", Generator())
    body = ask(api).json()
    assert body["status"] == "answered" and body["answer"] == GOOD and gen.calls == 1
    assert [c["excerpt"] for c in body["citations"]] == ["Every student must maintain at least 75 percent attendance in each course."]
    c = ctx(audit_log)
    assert c["grounding_action"] == "served" and c["grounding_val_outcome"] == "accepted"
    assert c["grounding_val_level"] == "slot_consistent" and c["grounding_val_claims_ok"] == 1


@pytest.mark.parametrize("text,reason", [
    ("The minimum attendance requirement is 80 percent.", "claim_unsupported"),
    ("The maximum attendance requirement is 75 percent.", "claim_unresolved"),
    ("The minimum attendance requirement is 75 percent and students who fail are expelled.", "unexplained_content"),
    ("The minimum attendance requirement is 75 percent. The tuition fee is Rs. 5000.", "claim_unsupported"),
    ("Students who are short of attendance can request condonation.", "unchecked_statement"),
])
def test_enforce_withholds_the_whole_answer(api, monkeypatch, audit_log, text, reason):
    gen = setup(monkeypatch, "enforce", Generator(text))
    body = ask(api).json()
    assert body["status"] == "needs_review" and body["error_code"] == "unsupported_answer" and body["answer"] is None
    assert body["citations"] and gen.calls == 1                      # sources are still listed
    c = ctx(audit_log)
    assert c["grounding_action"] == "withheld" and c["grounding_val_reason"] == reason


def test_enforce_withholds_an_answer_cited_to_nothing_it_uses(api, monkeypatch):
    setup(monkeypatch, "enforce", Generator(cite=False))
    assert ask(api).json()["error_code"] == "uncited_answer"        # the existing check still comes first


def test_enforce_validator_failure_fails_closed(api, monkeypatch, audit_log):
    setup(monkeypatch, "enforce", Generator())
    monkeypatch.setattr(pipeline, "validate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    body = ask(api).json()
    assert body["status"] == "needs_review" and body["error_code"] == "validation_error" and body["answer"] is None
    assert ctx(audit_log)["grounding_val_reason"] == "validator_error"


def test_enforce_labels_a_general_rule_for_a_subgroup(api, monkeypatch):
    setup(monkeypatch, "enforce", Generator())
    body = ask(api, Q + " for engineering students").json()
    assert body["status"] == "answered"
    assert body["answer"].startswith(pipeline.GENERAL_RULE_LABEL) and body["answer"].endswith(GOOD)


def test_enforce_conflicting_evidence_never_reaches_the_model(api, monkeypatch):
    gen = setup(monkeypatch, "enforce", Generator(),
                text="Students must maintain at least 75 percent attendance. Students must maintain at least 80 percent attendance.")
    body = ask(api).json()
    assert body["error_code"] == "conflicting_evidence" and gen.calls == 0


def test_enforce_the_original_incident_never_reaches_the_model(api, monkeypatch):
    gen = setup(monkeypatch, "enforce", Generator("The minimum passing score is 75 percent."))
    body = ask(api, "What is the minimum passing score for the university?").json()
    assert body["status"] == "refused" and gen.calls == 0


def test_enforce_a_rejected_answer_releases_the_generation_slot(api, monkeypatch):
    gen = setup(monkeypatch, "enforce", Generator("The minimum attendance requirement is 80 percent."))
    assert ask(api).json()["error_code"] == "unsupported_answer"
    gen.text = GOOD
    assert ask(api).json()["status"] == "answered"                  # a leaked A1 slot would make this a 503


def test_enforce_insufficient_answers_are_still_refused_as_before(api, monkeypatch):
    setup(monkeypatch, "enforce", Generator(sufficient=False))
    assert ask(api).json()["error_code"] == "insufficient_context"


# ---------------------------------------------------------------- enforce: non-value questions are extractive only

def test_enforce_non_value_question_returns_exact_sentences_and_no_model_call(api, monkeypatch, audit_log):
    gen = setup(monkeypatch, "enforce", Generator("A generated paraphrase that must never be shown."))
    body = ask(api, "Explain the condonation process for attendance shortage").json()
    assert body["status"] == "answered" and gen.calls == 0 and body["model"] is None
    assert "paraphrase" not in body["answer"]
    quoted = "Students with shortage may apply for condonation."
    assert quoted in body["answer"] and quoted in [c["excerpt"] for c in body["citations"]]
    assert all(c["excerpt"] in ATT for c in body["citations"])
    c = ctx(audit_log)
    assert c["grounding_action"] == "extractive" and c["grounding_extract_sentences"] >= 1


def test_enforce_non_value_question_with_nothing_to_quote_is_refused(api, monkeypatch):
    gen = setup(monkeypatch, "enforce", Generator())
    body = ask(api, "Explain the scholarship renewal workflow for attendance").json()
    assert body["status"] == "refused" and body["error_code"] == "insufficient_context" and gen.calls == 0


# ---------------------------------------------------------------- audit privacy and existing controls

def test_the_audit_log_holds_no_answer_or_question_text(api, monkeypatch, audit_log):
    setup(monkeypatch, "enforce", Generator("The minimum attendance requirement is 80 percent and expulsions follow."))
    ask(api, "What is the minimum attendance requirement for engineering students")
    blob = "\n".join(audit_log.raw)
    for secret in ("expulsions", "engineering", "80 percent", "Every student must", "condonation"):
        assert secret not in blob
    c = ctx(audit_log)
    assert all(isinstance(v, (bool, int, float, str)) or v is None for v in c.values())
    assert all(k.startswith("grounding_") for k in c if k.startswith("grounding"))


def test_authorization_still_comes_before_validation(api, monkeypatch, audit_log):
    gen = setup(monkeypatch, "enforce", Generator())
    r = api.post("/query", json={"question": Q, "user_id": "student001", "purpose": "academic",
                                 "knowledge_scope": ["administrative_documents"]}).json()
    assert r["status"] == "refused" and gen.calls == 0
    assert not any((e.get("context") or {}).get("grounding_val_outcome") for e in audit_log.events)


def test_the_response_schema_is_unchanged(api, monkeypatch):
    setup(monkeypatch, "enforce", Generator())
    assert set(ask(api).json()) == {"status", "answer", "citations", "refusal_reason", "error_code", "model", "trace_id"}
