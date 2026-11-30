"""
Grounding: offline text analysis used to check that an answer is consistent
with the evidence it cites.

Pure functions only. Slice 2a/2b: main.py (and only main.py) imports
grounding.config and grounding.pipeline. Nothing here imports llm/, the
retrieval or auth code or the frontend, makes a network call, or reads the
database or the FAISS indexes. Slice 2b adds validate.py (answer validation)
and extractive.py (quoted answers for non-value questions).

Vocabulary (see docs/GROUNDING.md): the checks in this package are RULE-BASED
STRUCTURAL CONSISTENCY checks over a reviewed relation lexicon and clause
windows. They are NOT semantic entailment and NOT proof that a statement is
true. Keyword overlap and verbatim-quote presence are necessary safeguards
only; nothing here ever reports support on those alone. Anything the rules
cannot parse or attach unambiguously FAILS CLOSED (no fact, no support).
"""

__all__ = ["text", "lexicon", "question", "facts", "match"]
