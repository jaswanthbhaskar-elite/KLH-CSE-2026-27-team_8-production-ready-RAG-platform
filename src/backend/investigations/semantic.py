"""
Does the quoted passage actually support the claim?

A quote that is found word for word proves only that the model copied real text. It does not prove that the claim says what
the quote says. These checks run on every proposed claim, in code, before the model is asked for a second opinion (see
verify in analysis.py). They are structural and lexical: they catch invented negatives, flipped meaning, figures that are not
in the text, claims too vague to be compared, and evidence that has nothing to do with the question. They are NOT a proof of
entailment, so a claim that passes is still shown with its quote for a person to read.
"""

from __future__ import annotations

import re

from investigations import attributes as attr
from investigations import comparison

MIN_COVERAGE = 0.5
MAX_SUPPORT_CHARS = 700

REASONS = {
    "not_atomic_claim": "The claim compares this passage with another document or says two rules conflict. A claim must state only what its own passage says; the system makes the comparisons.",
    "unsupported_negative": "The claim says something is not required, not allowed or does not apply, but the quoted sentence contains no negation or limit to support that.",
    "polarity_mismatch": "The claim states the opposite of what the quoted sentence says (it is negated in the passage).",
    "figure_not_in_quote": "The claim contains a number that does not appear in the quoted sentence.",
    "vague_claim": "The claim is too vague to be checked or compared: it states no figure, obligation, condition, exception or other specific rule.",
    "weak_support": "Too few of the claim's key words appear in the quoted sentence, so the quote does not show that the passage says this.",
    "irrelevant_to_question": "The claim and its quote share no key terms with the question, so this passage is not evidence for it.",
    "model_not_supported": "A second check by the language model found that the quote does not support the claim as worded.",
    "model_contradicted": "A second check by the language model found that the quote says something different from the claim.",
    "model_vague": "A second check by the language model found the claim too vague to rely on.",
    "model_irrelevant": "A second check by the language model found the passage irrelevant to the question.",
    "support_unchecked": "The language model could not check whether the quote supports this claim, so it was not accepted. Asking again will check it.",
}

_NEG = re.compile(r"\b(?:not|no|never|neither|nor|cannot|without|none|nothing|nobody|unable|ineligible|debarred|barred|prohibit\w*|forbid\w*|forbidden|"
                  r"denied|deny|disallow\w*|refus\w*|detained|exclud\w*|\w+n't|isnt|arent|dont|doesnt|wont|cant)\b", re.IGNORECASE)
# Limits and lower bounds that make a "not ..." claim fair even without the word "not" in the quote.
_LIMIT = re.compile(r"\b(?:below|under|less\s+than|fewer\s+than|at\s+most|up\s+to|maximum|unless|only|except|other\s+than|failing|fail\w*|short\w*)\b", re.IGNORECASE)
_FLIP = re.compile(r"\b(?:not|never|no\s+longer|cannot)\s+(?:be\s+)?(required|mandatory|necessary|allowed|permitted|eligible|needed|compulsory)\b", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
# A claim that talks about ANOTHER source or about a conflict is a comparison, not something one passage states.
_COMPARISON = re.compile(r"\b(?:(?:the\s+)?(?:other|another|second|first|previous|earlier|later|different)\s+(?:document|policy|policies|regulations?|source|passage|collection|text|handbook)s?"
                         r"|(?:both|two)\s+(?:documents|policies|sources|passages|regulations)|conflicts?\s+with|conflicting|contradict\w*|inconsisten\w*|differs?\s+(?:from|with)|"
                         r"compared\s+(?:to|with)|in\s+contrast|whereas|versus|vs\.?|unlike\s+the|higher\s+than\s+the|lower\s+than\s+the|stricter\s+than|more\s+lenient\s+than)\b", re.IGNORECASE)
_WORD_NUMBERS = {"ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100}
_UNITS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
_SPELLED = re.compile(r"\b(ten|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred)(?:[\s-]+(one|two|three|four|five|six|seven|eight|nine))?\b", re.IGNORECASE)
# Words that tie an exception, document or approval sentence to the rule just before it.
_FOLLOWS_RULE = re.compile(r"\b(?:such|this|these|the\s+same|the\s+student|student\s+must|approv\w*|certificate|documents?|documentation|submit\w*|dean|registrar|head\s+of|committee|"
                           r"authority|granted|request|application|proof|evidence|medical|exempt\w*|condon\w*)\b", re.IGNORECASE)
# Subjects that belong to attendance without using the word: shortage, condonation, leave, medical grounds.
_ATTENDANCE_ADJACENT = re.compile(r"\b(?:condon\w*|shortage|short\s+of|falls?\s+short|medical\s+(?:certificate|grounds?|reasons?|leave|conditions?|exemption)|leave\s+of\s+absence|detain\w*)\b", re.IGNORECASE)
# Words that describe who or where, not what the question is about. Sharing one of these never makes a passage relevant.
_BROAD = frozenset(w[:5] for w in ("student", "students", "course", "courses", "academic", "university", "college", "school", "institution", "people", "person", "faculty",
                                   "programme", "program", "programmes", "programs", "department", "learner", "learners", "candidate", "candidates"))

_CANON = {"need": "must", "needs": "must", "require": "must", "requires": "must", "required": "must", "requirement": "must", "shall": "must", "should": "must",
          "mandatory": "must", "compulsory": "must", "obligatory": "must", "minimum": "least", "min": "least", "maintain": "have", "maintained": "have",
          "keep": "have", "secure": "have", "obtain": "have", "attain": "have", "eligible": "eligib", "eligibility": "eligib", "allowed": "permit", "permitted": "permit",
          "permit": "permit", "allow": "permit", "pct": "percent", "per": "percent", "cent": "percent", "%": "percent"}
_FILLER = frozenset({"state", "states", "say", "says", "mention", "mentions", "specify", "specifies", "indicate", "indicates", "note", "notes", "document", "policy",
                     "policies", "text", "passage", "according", "also", "must", "least", "have", "percent", "will", "can", "may", "one", "every", "each", "all", "any"})
_GENERIC_QUESTION = frozenset({"rule", "rules", "policy", "policies", "document", "documents", "agree", "agrees", "disagree", "differ", "differs", "conflict", "conflicts",
                               "contradict", "contradicts", "contradiction", "compare", "consistent", "consistency", "requirement", "requirements", "say", "state", "mention",
                               "what", "which", "who", "how", "does", "do", "is", "are", "there", "between", "across", "any", "about", "find", "show", "check", "information",
                               "specific", "different", "difference", "same", "similar", "regarding", "collection", "collections"})
_CONCRETE = re.compile(r"\b(?:must|shall|required?|requires?|needs?|needed|eligible|ineligible|permitted|allowed|may|exempt\w*|barred|debarred|prohibit\w*|minimum|maximum|"
                       r"at\s+least|at\s+most|deadline|within|before|after|unless|except\w*|only|if|waive\w*|condon\w*|apply|applies|applicable|valid|governs?|covers?)\b", re.IGNORECASE)


def collapse(text: str | None) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def support_text(passage_text: str, quote: str) -> str:
    """The sentence (or sentences) of the passage that hold the quote. The quote alone can be a fragment; the claim is read against its sentence."""
    flat, wanted = collapse(passage_text), collapse(quote)
    at = flat.lower().find(wanted.lower()) if wanted else -1
    if at < 0:
        return wanted
    # work on the collapsed text so offsets agree with `at`
    start = max(flat.rfind(". ", 0, at), flat.rfind("; ", 0, at), flat.rfind("? ", 0, at), flat.rfind("! ", 0, at))
    start = 0 if start < 0 else start + 2
    after = at + len(wanted)
    if wanted.endswith((".", "?", "!", ";")):
        end = after                                   # the quote already ends the sentence; do not run on into the next one (and its figures)
    else:
        ends = [i for i in (flat.find(". ", after), flat.find("; ", after), flat.find("? ", after), flat.find("! ", after)) if i >= 0]
        end = min(ends) + 1 if ends else len(flat)
    return flat[start:end][:MAX_SUPPORT_CHARS]


def numbers_in(text: str | None) -> set[str]:
    """Figures in the text as plain numbers: 80, 80.0, "80 %", "80 percent" and "eighty" all give 80."""
    flat = str(text or "")
    found = {str(float(n)).rstrip("0").rstrip(".") if "." in n else str(int(n)) for n in _NUMBER.findall(flat.replace(",", ""))}
    for m in _SPELLED.finditer(flat):
        found.add(str(_WORD_NUMBERS[m.group(1).lower()] + _UNITS.get((m.group(2) or "").lower(), 0)))
    return found


def lead_in(passage_text: str, quote: str) -> str:
    """The heading line directly above the sentence that holds the quote ("3. ATTENDANCE REQUIREMENTS"), if the sentence starts its own paragraph. Short, no closing punctuation."""
    words = collapse(quote).split(" ")
    if not words or not words[0]:
        return ""
    found = re.search(r"\s+".join(re.escape(w) for w in words), str(passage_text or ""), re.IGNORECASE)
    if not found:
        return ""
    before = str(passage_text)[:found.start()]
    if before.strip() and not before.rstrip(" \t").endswith("\n"):
        return ""                                    # the quote starts mid-line, so nothing sits above it as a heading
    lines = [x.strip() for x in before.split("\n") if x.strip()]
    head = lines[-1] if lines else ""
    return head if head and len(head) <= 80 and not head.endswith((".", "?", "!", ";", ",")) else ""


def previous_sentence(passage_text: str, quote: str) -> str:
    flat, wanted = collapse(passage_text), collapse(quote)
    at = flat.lower().find(wanted.lower()) if wanted else -1
    if at <= 0:
        return ""
    head = flat[:at].rstrip()
    start = max(head.rfind(". ", 0, len(head) - 1), head.rfind("; "), head.rfind("? "), head.rfind("! "))
    return head[start + 2:] if start >= 0 else head


_SPLIT = re.compile(r"(?<=[.?!])(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bDr\.)(?<!\bMr\.)(?<!\bMrs\.)(?<!\bMs\.)(?<!\bProf\.)(?<!\bSec\.)(?<!\bvs\.)(?<!\bFig\.)\s+(?=[A-Z(\d])|\n\s*\n|\n(?=\s*(?:\(?\w{1,3}[.)]|[-\u2022*])\s)")
_HEADING = re.compile(r"^(?:\(?\d+(?:\.\d+)*[.)]?\s+)?(?:[A-Z][A-Z&/\-]{2,}\s+){1,6}(?=[A-Z][a-z]|A\s+[a-z])")      # a single-letter "A student ..." may follow the heading
_MARK = re.compile(r"^\s*(?:\(?[A-Za-z0-9]{1,3}[.)]|[-\u2022*])\s+")


def sentences(passage_text: str) -> list[str]:
    """Each sentence or list item of a passage, word for word (list markers removed). Every one is a substring of the passage, so it can be quoted."""
    out = []
    for part in _SPLIT.split(str(passage_text or "")):
        piece = collapse(_MARK.sub("", part))
        stripped = _HEADING.sub("", piece)                       # "ATTENDANCE REQUIREMENTS Students shall..." -> "Students shall..."
        piece = stripped if len(stripped) >= 12 else piece
        if 12 <= len(piece) <= 240:
            out.append(piece)
    return out


def complete_quote(quote: str, passage_text: str) -> str:
    """
    A quote the model shortened ("... to qualify for that course") is widened to the whole sentence of the passage that holds it
    ("... to qualify for that course's end-semester examination."), so a condition or exception at the end of the sentence is never lost.
    The result is always word for word from the passage. A quote that already is the sentence, spans several sentences, or sits in a
    sentence over the 240-character limit is returned unchanged.
    """
    wanted = collapse(quote)
    if not wanted:
        return quote
    low = wanted.lower()
    for sentence in sentences(passage_text):
        full = sentence.lower()
        if low in full:
            return sentence if len(sentence) > len(wanted) else quote
    return quote


def is_cut_off(sentence: str, passage_text: str) -> bool:
    """
    True when the sentence is the very end of the passage and has no closing punctuation: the passage was cut in the middle of it (a chunk
    boundary), so it is a fragment ("... to qualify for that course") and must not become a claim. The next passage normally repeats it whole.
    """
    flat = collapse(passage_text)
    return len(sentence.split()) >= 6 and not sentence.rstrip().endswith((".", "?", "!", ";", ":", '"', "'", ")", "]", "\u201d", "\u2019")) and flat.endswith(sentence)


def is_condition_sentence(sentence: str) -> bool:
    """An eligibility condition, an exception, a document to supply or an approval needed: the statements that sit beside a numeric rule and are easy to leave out."""
    return bool(re.search(r"\b(?:exempt\w*|condon\w*|waive\w*|waiver|medical|certificate|documents?|documentation|proof|submit\w*|approv\w*|permission|sanction\w*|eligib\w*|qualif\w*|barred|detain\w*|(?:appear|sit)\s+(?:for|in))\b", sentence, re.IGNORECASE))


def requirement_phrase(sentence: str) -> str | None:
    m = re.search(r"(?:(?:at\s+least|not\s+less\s+than|minimum(?:\s+of)?|at\s+most|maximum(?:\s+of)?|below|under|above|less\s+than|more\s+than)\s+)?\d+(?:\.\d+)?\s*(?:%|per\s?cent|percent)", sentence, re.IGNORECASE)
    return collapse(m.group(0)) if m else None


def passage_relevant(question: str, text: str) -> bool:
    """
    Should a retrieved passage be read at all? A passage that never mentions what the question is about (its subject, or something that belongs to it)
    is kept in the report as evidence but is not sent to the model, so it cannot produce claims or findings.
    """
    wanted = comparison.topics_in(question)
    if wanted:
        mentioned = set(comparison.topics_in(text))
        return bool(set(wanted) & mentioned) or ("attendance" in wanted and bool(_ATTENDANCE_ADJACENT.search(text)))
    return _relevant(question, text)


def stems(text: str | None) -> frozenset[str]:
    out = set()
    for word in attr.tokens(re.sub(r"%", " percent ", str(text or ""))):
        word = _CANON.get(word, word)
        if word in _FILLER:
            continue
        out.add(word[:5] if not word.isdigit() else word)
    return frozenset(out)


def is_negative(text: str) -> bool:
    return bool(_NEG.search(text or ""))


def _relevant(question: str, evidence: str, heading: str = "", previous: str = "") -> bool:
    """
    Is the quoted sentence about what the question asks? Judged on the EVIDENCE, not on the claim's wording, and never on broad words
    such as "students". If the question names a known subject (attendance, fees, marks...), the evidence must mention that subject or something
    that belongs to it (attendance: shortage, condonation, medical grounds). Two kinds of neighbouring text may help, never when the sentence is
    itself about another known subject (a fee rule under an attendance heading is still a fee rule):
      * the heading above a sentence that states a rule (a figure, a must/may) - "ATTENDANCE REQUIREMENTS / Students shall have a minimum of 80 per cent...";
      * the sentence before an exception, document or approval that is attached to it - "...condonation on medical grounds. The Dean must approve it."
    Otherwise at least one specific (non-broad, non-generic) word of the question must appear in the evidence.
    """
    wanted = comparison.topics_in(question)
    if wanted:
        def on_topic(text: str) -> bool:
            return bool(set(wanted) & set(comparison.topics_in(text))) or ("attendance" in wanted and bool(_ATTENDANCE_ADJACENT.search(text)))
        if on_topic(evidence):
            return True
        if comparison.topics_in(evidence):
            return False
        if heading and on_topic(heading) and (numbers_in(evidence) or _CONCRETE.search(evidence)):
            return True
        return bool(previous) and bool(_FOLLOWS_RULE.search(evidence)) and on_topic(previous)
    specific = [t for t in stems(question) if t[:5] not in {w[:5] for w in _GENERIC_QUESTION} and t[:5] not in _BROAD and not t.isdigit()]
    if not specific:
        return True                       # the question names nothing specific, so relevance cannot be judged by words; the other checks still apply
    pool = stems(f"{evidence} {previous if _FOLLOWS_RULE.search(evidence) else ''}")
    return any(t[:5] == p[:5] for t in specific for p in pool)


def check_claim(claim: str, quote: str, passage_text: str, question: str) -> tuple[str | None, dict]:
    """(rejection code or None, details). Details are kept with an accepted claim so a reviewer can see what was checked."""
    sentence = support_text(passage_text, quote)
    both = f"{sentence} {quote}"
    details = {"checked_against": "the sentence containing the quote"}
    claim_stems, support_stems = stems(claim), stems(both)
    covered = claim_stems & support_stems
    coverage = round(len(covered) / len(claim_stems), 2) if claim_stems else 0.0
    details["coverage"] = coverage

    if _COMPARISON.search(claim):
        return "not_atomic_claim", details
    numbers = numbers_in(claim)
    if numbers - numbers_in(quote):                      # figures are compared inside the quoted evidence itself, never against neighbouring text
        return "figure_not_in_quote", details
    if is_negative(claim) and not (is_negative(both) or _LIMIT.search(both)):
        return "unsupported_negative", details
    flip = _FLIP.search(both)
    if flip and not is_negative(claim) and re.search(rf"\b{flip.group(1)}\b", claim, re.IGNORECASE):
        return "polarity_mismatch", details
    previous = previous_sentence(passage_text, quote)
    heading = lead_in(passage_text, quote) or (previous if 0 < len(previous) <= 80 and not previous.endswith((".", "?", "!", ";")) else "")
    body = f"{_HEADING.sub('', sentence)} {quote}"            # a heading that ended up inside the sentence is context, not the sentence's own subject
    if not _relevant(question, body, heading, previous):
        return "irrelevant_to_question", details
    details["topic_hint"] = next(iter(comparison.topics_in(f"{sentence} {quote}") or comparison.topics_in(heading) or comparison.topics_in(previous)), None)
    if len(claim_stems) < 2 or not (_CONCRETE.search(claim) or numbers) or not (_CONCRETE.search(both) or _NUMBER.search(both) or _ATTENDANCE_ADJACENT.search(both)):
        return "vague_claim", details
    if claim_stems and coverage < MIN_COVERAGE:
        return "weak_support", details
    return None, details


MODEL_VERDICT_CODES = {"not_supported": "model_not_supported", "contradicted": "model_contradicted", "vague": "model_vague", "irrelevant": "model_irrelevant"}
