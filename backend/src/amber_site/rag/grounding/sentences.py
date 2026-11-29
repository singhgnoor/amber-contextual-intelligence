"""Sentence splitting with citation markers kept on the sentence they follow, and factual detection
(ported from RAG-assistant grounding/sentences.py; citation labels are numbers here: [1], [2][3], [1, 3])."""

from __future__ import annotations

import re
from dataclasses import dataclass

_CITE_GROUP_RE = re.compile(r"\[\s*(\d+(?:\s*[,;]\s*\d+)*)\s*\]")
_CITE_RE = _CITE_GROUP_RE
_CITES_ONLY_RE = re.compile(r"^(?:\s*\[\s*\d+(?:\s*[,;]\s*\d+)*\s*\])+[\s.,;:!?]*$")
_LEADING_CITES_RE = re.compile(r"^((?:\s*\[\s*\d+(?:\s*[,;]\s*\d+)*\s*\])+[.,;:!?]*)")
_BULLET_RE = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
_ABBREV = ("e.g.", "i.e.", "etc.", "vs.", "approx.", "no.", "fig.", "cf.", "rev.", "min.", "max.")
# a sentence ends at . ! ? followed by whitespace and a likely sentence start. "§2.3.C" and "1.2 m" never
# match: there is no whitespace right after their dots.
_BOUNDARY_RE = re.compile(r"(?<=[.!?])[\"')\]]?\s+(?=[A-Z0-9\"'(\[§])")

_NOT_FOUND_RE = re.compile(r"\b(sources?|records?|documents?)\b.{0,40}\b(do not|don't|does not|doesn't)\b.{0,30}"
                           r"\b(explain|say|mention|show|cover|contain)", re.I)
_NON_FACTUAL_RES = [
    re.compile(r"^(here('s| is| are)|below (is|are)|the following)\b.*:$", re.I),
    re.compile(r"^(sure|certainly|of course|i hope this helps|let me know)\b.*$", re.I),
    _NOT_FOUND_RE,
    re.compile(r"^(there is|there's) no (information|mention|detail|record)", re.I),
    re.compile(r"\b(is|are|was|were)\s+not\s+(mentioned|specified|provided|covered|stated|documented|recorded)\b", re.I),
]


@dataclass
class PreparedSentence:
    index: int
    text: str  # original text including citation markers
    clean: str  # markers removed, whitespace collapsed
    labels: list[str]
    is_factual: bool
    orig_start: int  # [orig_start, orig_end) in the original answer
    orig_end: int
    clean_start: int = 0  # [clean_start, clean_end) in the clean answer
    clean_end: int = 0
    kind: str = "text"  # text | bullet


def parse_labels(text: str) -> list[str]:
    """Labels in order of first appearance: '[1][3]' and '[1, 3]' -> ['1', '3']."""
    out: list[str] = []
    for grp in _CITE_GROUP_RE.findall(text):
        for lab in re.findall(r"\d+", grp):
            if lab not in out:
                out.append(lab)
    return out


def strip_citations(s: str) -> str:
    out = _CITE_RE.sub("", s)
    out = re.sub(r"[ \t]+([.,;:!?])", r"\1", out)
    return re.sub(r"[ \t]+", " ", out).strip()


def tidy_punctuation(s: str) -> str:
    s = re.sub(r"[ \t]+([.,;:!?])", r"\1", s)
    return re.sub(r"[ \t]{2,}", " ", s)


def remove_labels(text: str, labels: set[str]) -> str:
    """Remove the given labels from every citation group; drop groups left empty."""
    if not labels:
        return text

    def fix(m: re.Match) -> str:
        keep = [lab for lab in re.findall(r"\d+", m.group(1)) if lab not in labels]
        return "".join(f"[{lab}]" for lab in keep)
    return tidy_punctuation(_CITE_GROUP_RE.sub(fix, text))


def is_not_found(text: str) -> bool:
    return bool(_NOT_FOUND_RE.search(text))


def is_factual(clean: str) -> bool:
    t = _BULLET_RE.sub("", clean).strip()
    if not re.search(r"[A-Za-z0-9]", t):
        return False
    if t.endswith(":") and len(t.split()) <= 12:
        return False
    return not any(r.search(t) for r in _NON_FACTUAL_RES)


def _protect_abbrevs(text: str) -> str:
    out = text
    for ab in _ABBREV:
        for m in reversed(list(re.finditer(re.escape(ab), out, re.I))):
            out = out[:m.start()] + out[m.start():m.end()].replace(".", "\x00") + out[m.end():]
    return out


def _split_paragraph(text: str, base: int) -> list[tuple[int, int, str]]:
    masked = _protect_abbrevs(text)
    cuts = [0] + [m.end() for m in _BOUNDARY_RE.finditer(masked)] + [len(text)]
    out = []
    for a, b in zip(cuts, cuts[1:]):
        seg = text[a:b]
        lead = len(seg) - len(seg.lstrip())
        trail = len(seg.rstrip())
        if trail > lead:
            out.append((base + a + lead, base + a + trail, "text"))
    return out


def _segments(answer: str) -> list[tuple[int, int, str]]:
    """(start, end, kind) for every sentence-like unit: bullet items and sentences."""
    segs: list[tuple[int, int, str]] = []
    lines = answer.split("\n")
    offs, pos = [], 0
    for ln in lines:
        offs.append(pos)
        pos += len(ln) + 1
    para: list[int] = []

    def flush() -> None:
        if para:
            a = offs[para[0]]
            b = offs[para[-1]] + len(lines[para[-1]])
            segs.extend(_split_paragraph(answer[a:b], a))
            para.clear()

    for i, ln in enumerate(lines):
        if not ln.strip():
            flush()
        elif _BULLET_RE.match(ln):
            flush()
            a = offs[i] + (len(ln) - len(ln.lstrip()))
            segs.append((a, offs[i] + len(ln.rstrip()), "bullet"))
        else:
            para.append(i)
    flush()
    return segs


def _attach_citations(answer: str, segs: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """Move leading markers ('. [1] Next…') and marker-only segments onto the previous sentence."""
    out: list[list] = []
    for a, b, kind in segs:
        seg = answer[a:b]
        if out and _CITES_ONLY_RE.match(seg):
            out[-1][1] = b
            continue
        m = _LEADING_CITES_RE.match(seg) if out and kind == "text" else None
        if m:
            out[-1][1] = a + m.end()
            rest = seg[m.end():]
            a = a + m.end() + (len(rest) - len(rest.lstrip()))
            if a >= b:
                continue
        out.append([a, b, kind])
    return [tuple(x) for x in out]


def prepare(answer: str) -> tuple[list[PreparedSentence], str]:
    """The sentences, and the clean answer (markers removed) that the detector sees."""
    segs = _attach_citations(answer, _segments(answer))
    sents: list[PreparedSentence] = []
    clean_answer = ""
    for i, (a, b, kind) in enumerate(segs):
        text = answer[a:b]
        clean = strip_citations(text)
        if clean_answer:
            clean_answer += "\n" if kind != "text" else " "
        start = len(clean_answer)
        clean_answer += clean
        sents.append(PreparedSentence(i, text, clean, parse_labels(text), is_factual(clean), a, b, start,
                                      start + len(clean), kind))
    return sents, clean_answer
