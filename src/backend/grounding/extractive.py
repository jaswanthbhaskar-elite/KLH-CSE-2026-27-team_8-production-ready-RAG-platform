"""
Extractive answers for questions that are not value questions (Slice 2b, decision D2).

Nothing is generated and no model is called. The reply is built only from sentences copied word for word out of the
retrieved passages, and the reply says so. The sentences are chosen by how many of the question's content words they
contain, so the reply is labelled as quoted text that mentions the question's terms: it is NOT checked to answer the
question and it is not verified to be true. (Its level is "quoted", never "slot_consistent".)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, is_dataclass, replace
from typing import Optional

from .facts import _INJECTION_RE
from .lexicon import Lexicon, get_lexicon
from .text import split_sentences, stem, tokenize
from .validate import _STOP

MAX_SENTENCES = 3
MAX_CHARS = 1200
MIN_SENTENCE_WORDS = 4
_QUESTION_NOISE = frozenset("""explain describe tell give list state mention define meaning procedure process steps step
details detail information regarding please kindly""".split())

HEADER = ("Passages from the documents that mention the terms in your question, quoted exactly. "
          "They have not been checked to answer it; read them in context:")
NO_MATCH_TEXT = ("No sentence in the retrieved passages mentions enough of the terms in the question to quote, "
                 "so no answer was given.")


@dataclass(frozen=True)
class Extract:
    sentences: tuple = ()          # (hit_index, start, end, text) in reading order
    text: str = ""                 # the whole reply: HEADER and the numbered quotations
    considered: int = 0
    reason: str = ""               # "" when there is something to show, else a code

    @property
    def ok(self) -> bool:
        return bool(self.sentences)

    def audit(self) -> dict:
        return {"grounding_extract_sentences": len(self.sentences), "grounding_extract_considered": self.considered,
                "grounding_extract_reason": self.reason}

    def sources(self, hits: list) -> list[dict]:
        """One citation per quoted sentence: the passage's usual source dict, with the quoted sentence as its excerpt."""
        out = []
        for i, start, end, text in self.sentences:
            hit = hits[i]
            shown = replace(hit, text=text) if is_dataclass(hit) else hit
            out.append(shown.to_source(excerpt_chars=max(len(text), 1)) if hasattr(shown, "to_source") else {})
        return out


def _stems(text: str, lex: Lexicon) -> set[str]:
    out = set()
    for t in tokenize(text):
        if t.kind != "word" or len(t.text) < 3:
            continue
        s = stem(t.text)
        if t.lower in _STOP or s in _STOP or t.lower in _QUESTION_NOISE:
            continue
        out.add(s)
    return out


def compose_extract(question: str, hits: list, lexicon: Optional[Lexicon] = None) -> Extract:
    lex = lexicon or get_lexicon()
    wanted = _stems(question, lex)
    if not wanted:
        return Extract(reason="no_question_terms")
    need = max(1, math.ceil(0.5 * len(wanted)))
    scored = []
    considered = 0
    for i, hit in enumerate(hits):
        text = hit.text
        for s in split_sentences(text):
            sentence = text[s.start:s.end]
            if len(sentence.split()) < MIN_SENTENCE_WORDS or s.heading or _INJECTION_RE.search(sentence):
                continue
            considered += 1
            matched = len(wanted & _stems(sentence, lex))
            if matched >= need:
                scored.append((-matched, i, s.start, s.end, sentence))
    if not scored:
        return Extract(considered=considered, reason="no_sentence_matches")
    chosen, size = [], 0
    for item in sorted(scored)[:MAX_SENTENCES * 3]:
        if len(chosen) >= MAX_SENTENCES or size + len(item[4]) > MAX_CHARS:
            continue
        chosen.append(item)
        size += len(item[4])
    if not chosen:
        return Extract(considered=considered, reason="too_long")
    chosen.sort(key=lambda t: (t[1], t[2]))
    sentences = tuple((i, a, b, sentence) for _, i, a, b, sentence in chosen)
    for i, a, b, sentence in sentences:
        assert hits[i].text[a:b] == sentence        # exact by construction; never paraphrased or trimmed
    body = "\n\n".join(f"{n}. “{sentence}” [{n}]" for n, (_, _, _, sentence) in enumerate(sentences, 1))
    return Extract(sentences=sentences, text=f"{HEADER}\n\n{body}", considered=considered)
