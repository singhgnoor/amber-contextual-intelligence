"""Risk → accept / flag / remove (ported from RAG-assistant grounding/policy.py).

There is no retry here: when a model-written answer can't be verified, the caller shows the deterministic,
code-built explanation instead. Without the detector an answer is at best "flag", never verified.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from .sentences import prepare
from .types import VerificationResult

Action = Literal["accept", "flag", "remove"]

FLAG_NOTE = "Some statements may not be fully supported by the sources."
REMOVED_NOTE = "Parts of the answer were removed because they could not be verified against the sources."
FLAG_THRESHOLD = 0.5
REJECT_THRESHOLD = 0.5


def decide(ver: VerificationResult, flag: float = FLAG_THRESHOLD, reject: float = REJECT_THRESHOLD) -> Action:
    if ver.risk >= reject or ver.n_unsupported:
        return "remove"
    if ver.risk >= flag or not ver.detector.startswith("lettucedetect") \
            or any(c.verdict == "mis_cited" for c in ver.sentences):
        return "flag"
    return "accept"


def render(answer: str, ver: VerificationResult, drop_unsupported: bool = False) -> str:
    """Rebuild the answer from per-sentence display texts (corrected citations), keeping the layout."""
    sents, _ = prepare(answer)
    disp = {c.index: c for c in ver.sentences}
    out, pos = [], 0
    for s in sents:
        out.append(answer[pos:s.orig_start])
        c = disp.get(s.index)
        if c is None:
            out.append(s.text)
        elif drop_unsupported and c.verdict == "unsupported":
            out.append("")
        else:
            out.append(c.display)
        pos = s.orig_end
    out.append(answer[pos:])
    text = "".join(out)
    text = re.sub(r"(?m)^\s*(?:[-*+•]|\d+[.)])\s*$\n?", "", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


@dataclass
class Outcome:
    status: Literal["verified", "flagged", "unverified"]
    text: str | None
    notes: list[str] = field(default_factory=list)


def finalize(answer: str, ver: VerificationResult, action: Action, allow_partial: bool = False) -> Outcome:
    if action == "accept":
        return Outcome("verified", render(answer, ver))
    if action == "flag":
        return Outcome("flagged", render(answer, ver), [FLAG_NOTE])
    keep = [c for c in ver.sentences if c.is_factual and c.verdict in ("supported", "mis_cited")]
    if allow_partial and keep:
        return Outcome("flagged", render(answer, ver, drop_unsupported=True), [REMOVED_NOTE])
    return Outcome("unverified", None, [REMOVED_NOTE])
