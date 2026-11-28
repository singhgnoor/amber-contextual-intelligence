"""Risk thresholds → accept / flag / retry / remove-or-abstain (PRD §7.4.7)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from ..config import ThresholdsCfg
from .types import VerificationResult

Action = Literal["accept", "flag", "retry", "remove"]

ABSTAIN_MSG = "I couldn't produce an answer I can verify from the documents."
FLAG_NOTE = "Some statements may not be supported by the sources."
REMOVED_NOTE = "Parts of the answer were removed because they could not be verified against the sources."


def decide(risk: float, thresholds: ThresholdsCfg, retries_done: int, max_retries: int) -> Action:
    if risk < thresholds.flag:
        return "accept"
    if risk < thresholds.reject:
        return "flag"
    if retries_done < max_retries:
        return "retry"
    return "remove"


def render(answer: str, ver: VerificationResult, drop_unsupported: bool = False) -> str:
    """Rebuild the answer from per-sentence display texts, keeping the original layout."""
    from .sentences import prepare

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
    text = re.sub(r"(?m)^\s*(?:[-*+•]|\d+[.)])\s*$\n?", "", text)  # bullets left empty
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


@dataclass
class Outcome:
    status: Literal["answered", "answered_flagged", "abstained_unverified"]
    text: str
    notes: list[str] = field(default_factory=list)


def finalize(answer: str, ver: VerificationResult, action: Action) -> Outcome:
    """Turn a non-retry action into the displayed status and text."""
    if action == "accept":
        return Outcome("answered", render(answer, ver))
    if action == "flag":
        return Outcome("answered_flagged", render(answer, ver), [FLAG_NOTE])
    if action == "retry":
        raise ValueError("retry is handled by the pipeline")
    keep = [c for c in ver.sentences if c.is_factual and c.verdict in ("supported", "mis_cited")]
    if keep:
        return Outcome("answered_flagged", render(answer, ver, drop_unsupported=True), [REMOVED_NOTE])
    return Outcome("abstained_unverified", ABSTAIN_MSG)
