"""Fallback splitter for prose that has no numbering to split on (ported from RAG-assistant chunking.py).

Recursive character splitting (paragraph → line → sentence → word → character) into pieces of at most
`size` characters with up to `overlap` characters carried over, keeping exact character offsets so every
piece maps back to its file lines. Specs never use this: they are split by clause (spec_parser.py).
"""

from __future__ import annotations

from dataclasses import dataclass

from .loader import SourceFile

SEPARATORS = ("\n\n", "\n", ". ", " ", "")
CHUNK_SIZE = 800
CHUNK_OVERLAP = 120


@dataclass(frozen=True)
class Piece:
    start: int  # character offsets into the file text, [start, end)
    end: int
    text: str
    start_line: int
    end_line: int


def _atoms(text: str, start: int, end: int, size: int, seps: tuple[str, ...]) -> list[tuple[int, int]]:
    """Cut [start, end) into spans of at most `size`, preferring the earliest separator in `seps`."""
    if end - start <= size:
        return [(start, end)]
    for i, sep in enumerate(seps):
        if sep == "":
            return [(p, min(p + size, end)) for p in range(start, end, size)]
        cuts, pos = [start], start
        while True:
            j = text.find(sep, pos, end)
            if j < 0:
                break
            pos = j + len(sep)
            if pos < end:
                cuts.append(pos)
        if len(cuts) == 1:
            continue
        cuts.append(end)
        out: list[tuple[int, int]] = []
        for a, b in zip(cuts, cuts[1:]):
            if b > a:
                out.extend(_atoms(text, a, b, size, seps[i + 1:]) if b - a > size else [(a, b)])
        return out
    return [(start, end)]


def split_spans(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[tuple[int, int]]:
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")
    atoms = _atoms(text, 0, len(text), size, SEPARATORS)
    spans: list[tuple[int, int]] = []
    i = 0
    while i < len(atoms):
        a, b = atoms[i]
        j = i + 1
        while j < len(atoms) and atoms[j][1] - a <= size:
            b = atoms[j][1]
            j += 1
        spans.append((a, b))
        if j >= len(atoms):
            break
        # next piece starts with trailing atoms of this one that fit in `overlap`
        k = j
        while k - 1 > i and b - atoms[k - 1][0] <= overlap:
            k -= 1
        i = k
    # trim surrounding whitespace, keep offsets exact
    out = []
    for a, b in spans:
        seg = text[a:b]
        lead = len(seg) - len(seg.lstrip())
        trail = len(seg.rstrip())
        if trail > lead:
            out.append((a + lead, a + trail))
    return out


def split_file(src: SourceFile, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[Piece]:
    return [Piece(a, b, src.text[a:b], src.line_at(a), src.line_at(b - 1)) for a, b in split_spans(src.text, size, overlap)]
