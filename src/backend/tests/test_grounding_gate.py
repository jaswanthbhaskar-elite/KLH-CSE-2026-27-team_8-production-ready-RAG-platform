"""
Slice 2a: the grounding gate in /query. Rule-based structural consistency checks only: not semantic entailment and
not verification that anything is true. Claim checking, quoting and frontend changes are Slice 2b and later.
Ollama is a counting stub; no network and no model.
"""

import json
from dataclasses import dataclass

import pytest
from auth_helpers import LegacyClient as TestClient

import main
from fake_embedder import BagOfWordsEmbedder
from grounding import config, pipeline
from grounding.lexicon import get_lexicon
from grounding.windows import build_window
from llm import runtime as llm_runtime
from llm.service import Answer
from retrieval import builder, runtime
from retrieval_helpers import seed_document

ATTENDANCE = ("Attendance policy. Every student must maintain at least 75 percent attendance in each course. "
              "Students with shortage may apply for condonation. The library is open until 9 pm.")
Q_ATT = "What is the minimum attendance requirement?"
Q_PASS = "What is the minimum passing score for the university?"


@dataclass(frozen=True)
class Hit:                      # a real dataclass, like retrieval.service.RetrievedChunk
    text: str
    chunk_id: str = "c0"


def hit(text, cid="c0"):
    return Hit(text=text, chunk_id=cid)


# ---------------------------------------------------------------- run_gate (pure)

def test_pass_returns_windows_not_whole_chunks():
    text = ("Intro sentence one. Intro sentence two. Intro three. Every student must maintain at least 75 percent "
            "attendance in each course. Next sentence. Another one. Far away tail one. Far away tail two.")
    g = pipeline.run_gate(Q_ATT, [hit(text)], mode="shadow")
    assert g.decision == "pass" and g.answer_scope == "exact"
    w = g.evidence[0].text
    assert "75 percent" in w and "Intro three." in w and "Next sentence." in w
    assert "Intro sentence one" not in w and "Far away tail two" not in w


def test_the_incident_is_refused_with_a_reason_code():
    g = pipeline.run_gate(Q_PASS, [hit(ATTENDANCE)], mode="enforce")
    assert g.decision == "refuse" and g.reason == "relation_mismatch" and g.evidence == ()
    assert g.closest_relation == "attendance_minimum"


def test_conflict_decision_has_no_evidence():
    g = pipeline.run_gate(Q_ATT, [hit("Students must maintain at least 75 percent attendance. "
                                      "Students must maintain at least 80 percent attendance.")], mode="shadow")
    assert g.decision == "conflict" and g.reason == "conflicting_evidence" and g.evidence == ()


def test_non_value_questions_are_extractive_only_never_passed():          # D2
    g = pipeline.run_gate("Explain how the library borrowing process works", [hit(ATTENDANCE)], mode="enforce")
    assert g.decision == "extractive_only" and g.evidence == ()


def test_general_rule_label_is_carried():
    g = pipeline.run_gate("What is the minimum attendance requirement for engineering students?", [hit(ATTENDANCE)], mode="shadow")
    assert g.decision == "pass" and g.answer_scope == "general_rule"


def test_run_gate_never_raises_and_fails_closed():
    class Boom:
        @property
        def text(self):
            raise RuntimeError("boom")
    g = pipeline.run_gate(Q_ATT, [Boom()], mode="enforce")
    assert g.decision == "error" and g.reason == "grounding_error"
    assert g.audit()["grounding_error_type"] == "RuntimeError"


def test_empty_hits_are_refused_not_errors():
    assert pipeline.run_gate(Q_ATT, [], mode="shadow").decision == "refuse"


# ---------------------------------------------------------------- windows

def test_window_is_verbatim_and_separates_distant_runs():
    text = "A one. B two. C three. D four. E five. F six. G seven. H eight."
    starts = {text.index("B two"), text.index("H eight")}
    w = build_window(text, starts)
    assert w == "A one. B two. C three.\n\nG seven. H eight."
    assert build_window(text, {9999}) is None


# ---------------------------------------------------------------- mode and audit fields

def test_mode_defaults_to_shadow_and_has_no_off_switch(monkeypatch):
    monkeypatch.delenv("GROUNDING_MODE", raising=False)
    assert config.mode() == "shadow" and config.mode_valid()
    for v in ("off", "0", "false", "disabled", ""):
        monkeypatch.setenv("GROUNDING_MODE", v)
        assert config.mode() == "shadow" and not config.mode_valid()
    monkeypatch.setenv("GROUNDING_MODE", " Enforce ")
    assert config.mode() == "enforce" and config.mode_valid()


def test_audit_fields_are_flat_scalar_codes_only():
    g = pipeline.run_gate(Q_PASS, [hit(ATTENDANCE)], mode="shadow")
    fields = g.audit()
    assert all(k.startswith("grounding_") for k in fields)
    assert all(isinstance(v, (bool, int, float, str)) or v is None for v in fields.values())
    blob = json.dumps(fields)
    for text in ("passing", "attendance policy", "library", "75"):
        assert text not in blob.lower()
    assert fields["grounding_relation"] != "fee_tuition"
    import re
    assert all(re.fullmatch(r"R\d\d", fields[k]) for k in ("grounding_relation", "grounding_closest_relation") if fields[k])


def test_relation_codes_are_stable_and_unique():
    from grounding.lexicon import get_lexicon
    lex = get_lexicon()
    codes = [lex.code(r) for r in lex.relations]
    assert len(set(codes)) == len(codes) == 35 and codes[0] == "R01" and codes[-1] == "R35"
    assert lex.code(None) is None


def test_audit_filter_drops_free_text_in_grounding_fields():
    from governance.audit import _clean_context
    c = _clean_context({"grounding_reason": "relation_mismatch", "grounding_evil": "What is MY tuition?",
                        "grounding_other": "x\ny", "grounding_n": 3})
    assert c == {"grounding_reason": "relation_mismatch", "grounding_n": 3}
    assert _clean_context({"grounding_relation": "R07"}) == {"grounding_relation": "R07"}


# ---------------------------------------------------------------- end to end through /query

class CountingGenerator:
    """Counts calls. Its answer is a grounded sentence by default, so enforce mode (Slice 2b) can accept it."""

    def __init__(self, text="The minimum attendance requirement is 75 percent."):
        self.calls, self.seen, self.text = 0, [], text

    def generate(self, question, hits):
        self.calls += 1
        self.seen.append([h.text for h in hits])
        return Answer(text=self.text, sufficient=True, cited_hits=list(hits[:1]), context_hits=list(hits),
                      model="stub", diagnostics=None)


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def stub():
    g = CountingGenerator()
    llm_runtime.set_generator_override(g)
    return g


def index(text=ATTENDANCE):
    seed_document("course_materials", "policy.txt", text=text, chunk_size=1500, overlap=10)
    e = BagOfWordsEmbedder()
    builder.build_indexes(e)
    runtime.set_embedder_override(e)


def ask(api, q):
    return api.post("/query", json={"question": q, "user_id": "student001", "purpose": "academic",
                                    "knowledge_scope": ["course_materials"]})


def grounding_ctx(audit_log):
    ev = [e for e in audit_log.events if e.get("event") == "request_decision" and (e.get("context") or {}).get("grounding_mode")]
    return ev[-1]["context"] if ev else None


def test_shadow_mode_changes_nothing_but_logs(api, stub, monkeypatch, audit_log):
    monkeypatch.delenv("GROUNDING_MODE", raising=False)
    index()
    body = ask(api, Q_PASS).json()
    assert body["status"] == "answered" and stub.calls == 1                 # same as before the gate existed
    ctx = grounding_ctx(audit_log)
    assert ctx["grounding_mode"] == "shadow" and ctx["grounding_enforced"] is False and ctx["grounding_decision"] == "refuse"
    assert "passing" not in json.dumps(audit_log.events).lower().replace("passing_", "")


def test_shadow_mode_sends_the_model_the_original_passages(api, stub, monkeypatch):
    monkeypatch.delenv("GROUNDING_MODE", raising=False)
    index()
    ask(api, "What is the minimum attendance requirement")
    assert stub.seen and stub.seen[0][0] == ATTENDANCE


def test_enforce_refuses_the_incident_with_no_model_call_and_no_slot(api, stub, monkeypatch, audit_log):
    monkeypatch.setenv("GROUNDING_MODE", "enforce")
    index()
    taken = []
    real = main.get_generation_gate

    def spy():
        g = real()
        orig = g.slot
        g.slot = lambda: (taken.append(1), orig())[1]
        return g
    monkeypatch.setattr(main, "get_generation_gate", spy)
    body = ask(api, Q_PASS).json()
    assert body["status"] == "refused" and body["error_code"] == "insufficient_context"
    assert stub.calls == 0 and taken == []
    ctx = grounding_ctx(audit_log)
    assert ctx["grounding_enforced"] is True and ctx["grounding_reason"] == "relation_mismatch"
    assert ctx["grounding_relation"] == "R" + "%02d" % (list(get_lexicon().relations).index("pass_mark") + 1) \
        and ctx["grounding_closest_relation"] == "R01"       # opaque codes survive the audit filter


def test_enforce_passes_supported_questions_with_windows(api, stub, monkeypatch, audit_log):
    monkeypatch.setenv("GROUNDING_MODE", "enforce")
    index()
    body = ask(api, "What is the minimum attendance requirement").json()
    assert body["status"] == "answered" and stub.calls == 1
    assert "75 percent" in stub.seen[0][0]
    assert grounding_ctx(audit_log)["grounding_decision"] == "pass"


def test_enforce_conflict_is_needs_review_and_never_calls_the_model(api, stub, monkeypatch):
    monkeypatch.setenv("GROUNDING_MODE", "enforce")
    index("Students must maintain at least 75 percent attendance. Students must maintain at least 80 percent attendance.")
    body = ask(api, "What is the minimum attendance requirement").json()
    assert body["status"] == "needs_review" and body["error_code"] == "conflicting_evidence" and stub.calls == 0


def test_enforce_non_value_questions_get_quoted_sentences_and_no_model_call(api, stub, monkeypatch):    # D2, D6
    """Slice 2b replaced the 2a placeholder (needs_review/extractive_unavailable) with the extractive composer."""
    monkeypatch.setenv("GROUNDING_MODE", "enforce")
    index()
    body = ask(api, "Explain the attendance policy and condonation process").json()
    assert body["status"] == "answered" and stub.calls == 0 and body["model"] is None
    assert "Students with shortage may apply for condonation." in body["answer"]


def test_enforce_error_fails_closed(api, stub, monkeypatch):
    monkeypatch.setenv("GROUNDING_MODE", "enforce")
    index()
    monkeypatch.setattr(main.grounding_pipeline, "_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    body = ask(api, "What is the minimum attendance requirement").json()
    assert body["status"] == "needs_review" and body["error_code"] == "grounding_error" and stub.calls == 0


def test_shadow_error_does_not_break_the_query(api, stub, monkeypatch):
    monkeypatch.delenv("GROUNDING_MODE", raising=False)
    index()
    monkeypatch.setattr(main.grounding_pipeline, "_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert ask(api, "What is the minimum attendance requirement").json()["status"] == "answered"


def test_invalid_mode_is_shadow_and_visible(api, stub, monkeypatch, audit_log):
    monkeypatch.setenv("GROUNDING_MODE", "off")
    index()
    assert ask(api, Q_PASS).json()["status"] == "answered"
    ctx = grounding_ctx(audit_log)
    assert ctx["grounding_mode"] == "shadow" and ctx["grounding_mode_valid"] is False


def test_authorization_still_comes_before_the_gate(api, stub, monkeypatch, audit_log):
    monkeypatch.setenv("GROUNDING_MODE", "enforce")
    index()
    r = api.post("/query", json={"question": "What is the minimum attendance requirement", "user_id": "student001",
                                 "purpose": "academic", "knowledge_scope": ["administrative_documents"]}).json()
    assert r["status"] == "refused" and stub.calls == 0 and grounding_ctx(audit_log) is None
