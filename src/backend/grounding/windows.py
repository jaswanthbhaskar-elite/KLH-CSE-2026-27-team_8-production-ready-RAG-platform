"""Evidence windows: the supporting sentence of a chunk with one neighbour on each side."""

from __future__ import annotations

from .text import split_sentences


def build_window(text: str, keep_starts: set[int], neighbours: int = 1) -> str | None:
    """
    Verbatim text of the sentences that start at the offsets in `keep_starts`, plus `neighbours` sentences on
    each side. Runs that are not next to each other are separated by a blank line. Returns None if nothing matches.
    Nothing is rewritten, summarised or shortened.
    """
    sents = split_sentences(text)
    chosen: set[int] = set()
    for i, s in enumerate(sents):
        if s.start in keep_starts:
            chosen.update(range(max(0, i - neighbours), min(len(sents), i + neighbours + 1)))
    if not chosen:
        return None
    runs: list[list[int]] = []
    for i in sorted(chosen):
        if runs and i == runs[-1][-1] + 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    return "\n\n".join(text[sents[r[0]].start:sents[r[-1]].end] for r in runs)
