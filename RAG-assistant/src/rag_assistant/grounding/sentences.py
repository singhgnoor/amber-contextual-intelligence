"""Sentence splitting (citation markers stay with the sentence they follow) and factual detection."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..citations import is_not_found, parse_labels

_CITE_RE = re.compile(r"\[\s*S\d+(?:\s*[,;]\s*S\d+)*\s*\]")
_CITES_ONLY_RE = re.compile(r"^(?:\s*\[\s*S\d+(?:\s*[,;]\s*S\d+)*\s*\])+[\s.,;:!?]*$")
_LEADING_CITES_RE = re.compile(r"^((?:\s*\[\s*S\d+(?:\s*[,;]\s*S\d+)*\s*\])+[.,;:!?]*)")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_BULLET_RE = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
_ABBREV = ("e.g.", "i.e.", "etc.", "vs.", "approx.", "no.", "fig.", "cf.", "dr.", "mr.", "ms.", "inc.")
# sentence end: . ! ? (optionally followed by closing quote/bracket), then whitespace, then a likely sentence start
_BOUNDARY_RE = re.compile(r"(?<=[.!?])[\"')\]]?\s+(?=[A-Z0-9`\"'(\[*_])")

_NON_FACTUAL_RES = [
    re.compile(r"^(here('s| is| are)|below (is|are)|the following)\b.*:$", re.I),
    re.compile(r"^(according to|based on|from) the (provided )?(context|documents?|documentation|docs|sources?)\s*[:,]?$", re.I),
    re.compile(r"^(sure|certainly|of course|i hope this helps|let me know)\b.*$", re.I),
    # explicit statements of what is missing (PRD prompt rule 4) make no checkable claim
    re.compile(r"\b(context|documents?|documentation|docs|sources?|provided (text|information|blocks?))\b.{0,60}?"
               r"\b(does not|doesn't|do not|don't|did not|does n't|is not|isn't|are not|aren't|no)\b.{0,40}?"
               r"\b(mention|specify|say|state|contain|include|provide|cover|describe|explain|information|details?|answer)",
               re.I),
    re.compile(r"^(there is|there's) no (information|mention|detail)", re.I),
    re.compile(r"^(what('s| is) missing|missing( information| details)?|not (covered|mentioned|specified))\s*:", re.I),
    re.compile(r"^note\s*:.*\b(partial(ly)?|does not|doesn't|do not|don't|not (specified|mentioned|provided|covered))\b",
               re.I),
    re.compile(r"\b(the|this) answer\b.{0,40}\b(partial(ly)?|only|does not|doesn't|cannot|can't)\b", re.I),
    re.compile(r"\b(is|are|was|were)\s+not\s+(mentioned|specified|provided|covered|stated|documented|described|"
               r"included|given|available)\b", re.I),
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
    kind: str = "text"  # text | bullet | code


def strip_citations(s: str) -> str:
    out = _CITE_RE.sub("", s)
    out = re.sub(r"[ \t]+([.,;:!?])", r"\1", out)
    return re.sub(r"[ \t]+", " ", out).strip()


def is_factual(clean: str, kind: str = "text") -> bool:
    if kind == "code":
        return True
    t = _BULLET_RE.sub("", clean).strip()
    if not re.search(r"[A-Za-z0-9]", t):
        return False
    if is_not_found(t):
        return False
    if t.endswith(":") and len(t.split()) <= 12:
        return False
    return not any(r.search(t) for r in _NON_FACTUAL_RES)


def _protect_abbrevs(text: str) -> str:
    """Replace the dot of known abbreviations with a placeholder of the same length."""
    out = text
    for ab in _ABBREV:
        for m in reversed(list(re.finditer(re.escape(ab), out, re.I))):
            seg = out[m.start():m.end()].replace(".", "\x00")
            out = out[:m.start()] + seg + out[m.end():]
    return out


def _mask_inline_code(text: str) -> str:
    return re.sub(r"`[^`\n]*`", lambda m: "`" + "x" * (len(m.group(0)) - 2) + "`", text)


def _split_paragraph(text: str, base: int) -> list[tuple[int, int, str]]:
    """Split one paragraph into (start, end, kind) ranges relative to the whole answer."""
    masked = _protect_abbrevs(_mask_inline_code(text))
    cuts = [0] + [m.end() for m in _BOUNDARY_RE.finditer(masked)] + [len(text)]
    out = []
    for a, b in zip(cuts, cuts[1:]):
        seg = text[a:b]
        lead = len(seg) - len(seg.lstrip())
        trail = len(seg.rstrip())
        if trail > lead:
            out.append((base + a + lead, base + trail + a, "text"))
    return out


def _segments(answer: str) -> list[tuple[int, int, str]]:
    """(start, end, kind) for every sentence-like unit: fenced code blocks, bullet items, sentences."""
    segs: list[tuple[int, int, str]] = []
    lines = answer.split("\n")
    offs = []
    pos = 0
    for ln in lines:
        offs.append(pos)
        pos += len(ln) + 1
    i = 0
    para: list[int] = []

    def flush_para():
        if not para:
            return
        a = offs[para[0]]
        b = offs[para[-1]] + len(lines[para[-1]])
        segs.extend(_split_paragraph(answer[a:b], a))
        para.clear()

    while i < len(lines):
        ln = lines[i]
        if _FENCE_RE.match(ln):
            flush_para()
            j = i + 1
            while j < len(lines) and not _FENCE_RE.match(lines[j]):
                j += 1
            end_line = min(j, len(lines) - 1)
            segs.append((offs[i], offs[end_line] + len(lines[end_line]), "code"))
            i = j + 1
            continue
        if not ln.strip():
            flush_para()
        elif _BULLET_RE.match(ln):
            flush_para()
            a = offs[i] + (len(ln) - len(ln.lstrip()))
            segs.append((a, offs[i] + len(ln.rstrip()), "bullet"))
        else:
            para.append(i)
        i += 1
    flush_para()
    return segs


def _attach_citations(answer: str, segs: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """Move leading markers ('. [S1] Next…') and marker-only segments onto the previous sentence."""
    out: list[list] = []
    for a, b, kind in segs:
        seg = answer[a:b]
        if out and kind != "code" and _CITES_ONLY_RE.match(seg):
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
    """Return the sentences and the clean answer (markers removed) used by the detector."""
    segs = _attach_citations(answer, _segments(answer))
    sents: list[PreparedSentence] = []
    clean_parts: list[str] = []
    cpos = 0
    for i, (a, b, kind) in enumerate(segs):
        text = answer[a:b]
        clean = strip_citations(text) if kind != "code" else _CITE_RE.sub("", text).strip()
        if clean_parts:
            cpos += 1  # joining space / newline
        s = PreparedSentence(i, text, clean, parse_labels(text), is_factual(clean, kind), a, b,
                             cpos, cpos + len(clean), kind)
        clean_parts.append(clean)
        cpos += len(clean)
        sents.append(s)
    clean_answer = ""
    for s, part in zip(sents, clean_parts):
        if clean_answer:
            clean_answer += "\n" if s.kind != "text" else " "
        clean_answer += part
    return sents, clean_answer


def split_sentences(answer: str) -> list[str]:
    return [s.text for s in prepare(answer)[0]]


def split_chunk_sentences(text: str) -> list[str]:
    """Sentences of a context chunk, for the semantic-support check."""
    out = []
    for a, b, _ in _segments(text):
        for line in text[a:b].split("\n") if (b - a) > 400 else [text[a:b]]:
            if line.strip():
                out.append(line.strip())
    return out
