"""Slice 1: the relation lexicon and its invariants."""

import copy
import json
from pathlib import Path

import pytest

import grounding.lexicon as lexmod
from grounding.lexicon import get_lexicon, load_lexicon_from, normalise_phrase
from grounding.text import tokenize

DATA = json.loads(Path(lexmod.__file__).with_name("relations.json").read_text(encoding="utf-8"))


def test_lexicon_loads_and_has_the_reviewed_size():
    lex = get_lexicon()
    assert len(lex.relations) == 35
    assert all(r.heads for r in lex.relations.values())


def test_no_phrase_belongs_to_two_relations():
    seen = {}
    for r in get_lexicon().relations.values():
        for h in r.heads:
            assert seen.setdefault(h, r.id) == r.id, (h, seen[h], r.id)


def test_duplicate_phrase_across_relations_is_rejected():
    bad = copy.deepcopy(DATA)
    bad["relations"][3]["heads"].append("attendance")  # pass_mark steals attendance
    with pytest.raises(ValueError):
        load_lexicon_from(bad)


@pytest.mark.parametrize("field,value", [("bound", "sideways"), ("value_types", ["banana"]), ("value_types", [])])
def test_invalid_relation_definitions_are_rejected(field, value):
    bad = copy.deepcopy(DATA)
    bad["relations"][0][field] = value
    with pytest.raises(ValueError):
        load_lexicon_from(bad)


def test_lexicon_declares_itself_a_draft_needing_review():
    assert "REQUIRES" in DATA["status"]


def heads(text):
    toks = tokenize(text)
    return [(m.relation_id, " ".join(t.text for t in toks[m.first:m.last + 1])) for m in get_lexicon().find_heads(toks)]


def test_longest_phrase_wins_inside_overlaps():
    assert heads("minimum CGPA for scholarship") == [("scholarship_cgpa_minimum", "CGPA for scholarship")]
    assert heads("the revaluation fee") == [("fee_revaluation", "revaluation fee")]


def test_generic_words_are_never_heads():
    assert heads("the minimum required fee for the university") == []
    assert heads("minimum requirement") == []


def test_phrase_must_be_contiguous_apart_from_function_words():
    assert heads("tuition, fee") == []          # comma breaks the phrase
    assert heads("tuition fee")[0][0] == "fee_tuition"
    assert heads("tuition fees")[0][0] == "fee_tuition"    # plural
    assert heads("re-evaluation")[0][0] == "revaluation_window"


def test_hyphenated_and_cased_forms_match():
    assert heads("PASSING MARKS")[0][0] == "pass_mark"


def test_normalise_phrase_strips_function_words_and_plurals():
    assert normalise_phrase("last date for fee payment") == ("last", "date", "fee", "payment")
    assert normalise_phrase("credits are required for graduation") == ("credit", "required", "graduation")


def test_scope_tags_ignore_head_spans():
    lex = get_lexicon()
    assert lex.scope_tags_in("hostel fee for B.Tech students") == {"hostel", "btech"}
    assert lex.scope_tags_in("hostel fee for B.Tech students", exclude=((0, 10),)) == {"btech"}


def test_unrecognised_scope_flags_unknown_phrases_only():
    lex = get_lexicon()
    assert lex.unrecognised_scope("minimum attendance for B.Tech students") == ()
    assert lex.unrecognised_scope("in each course for all students at the university") == ()
    assert lex.unrecognised_scope("passing marks to graduate with honours") != ()
    assert lex.unrecognised_scope("attendance for scholarship holders") != ()
