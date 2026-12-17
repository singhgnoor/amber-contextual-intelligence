"""The only place Site Foresight uses a language model: proposing candidate `depends_on` / `covers` links, with a verbatim
quote, from free-text site documents (site notes, method statements, RFIs).

The model proposes; code decides. The model never predicts, schedules, scores, costs or gates. Every proposal goes
through `validate()` and is dropped unless ALL of these hold:
1. the response parses against the schema (pydantic, as in the rest of Amber);
2. the relation is one of `depends_on`, `covers`;
3. both task ids exist in the schedule, and they are two different tasks;
4. the quote appears verbatim in that document (exact match after whitespace normalisation only; no fuzzy match,
   because a fuzzy match is how a paraphrase becomes "evidence");
5. for `covers`, both tasks are in the same room and that room is named in the quote or its paragraph (a real quote
   attached to the wrong room's tasks is rejected);
6. it is not a duplicate, and it doesn't close a loop in the order graph.

What survives is stored with status `suggested` (graph.py) and still clears nothing until a rule matches it or a person
confirms it.

Providers (AMBER_FORESIGHT_PROVIDER):
- `fixture` (default): pre-written responses from `<site>/llm_fixtures/<document>.json`. Offline, free, deterministic.
  Each file says in its header whether it was hand-authored or recorded from a live call, and carries the document's
  SHA-256, so a fixture for an edited document is refused instead of replayed against the wrong text.
- `openai`: a live call through Amber's one model module (llm.py: key from OPENAI_API_KEY, timeouts, retries with
  backoff, cost log). Any failure is logged and returns no proposals; the engine carries on with rules and schedule.
Live calls are opt-in, never implied by a key being set: the demo and the tests must not spend money by accident
(AGENTS.md, ground rules).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from .graph import KINDS, Edge, edge_id, would_cycle
from .site import Site

log = logging.getLogger("amber_site.foresight.extraction")


class LinkCandidate(BaseModel):
    relation: str  # a plain string on purpose: a wrong relation must reach our validator and be rejected there, visibly
    arg1: str
    arg2: str
    quote: str


class LinkCandidates(BaseModel):
    links: list[LinkCandidate]


SYSTEM = (
    "You read construction site documents and list ordering constraints between scheduled tasks. You only report what "
    "the document states. Relations: depends_on(arg1,arg2) means arg2 cannot start until arg1 is finished. "
    "covers(arg1,arg2) means arg1 physically covers or buries arg2 (so arg2 must be finished first). When the later "
    "task is laid, poured, fixed or closed over, on top of or in front of the earlier one, so the earlier work ends up "
    "hidden underneath or behind it (a raised floor over underfloor cabling, screed over conduit, boards over services), "
    "use covers, not depends_on, even if the document words it as an order (\"must not be laid until\"). Use depends_on "
    "only when nothing ends up hidden. Use only task ids "
    "from the list given. For each link, copy the sentence that states it into `quote`, character for character. If the "
    "document states no such constraint, return an empty list."
)


def user_prompt(doc_name: str, doc_text: str, site: Site) -> str:
    tasks = "\n".join(f"{t.code} | room {t.zone} | {t.name}" for t in sorted(site.tasks.values(), key=lambda t: t.code))
    return f"Tasks (id | room | name):\n{tasks}\n\nDocument {doc_name}:\n<<<\n{doc_text}\n>>>"


def doc_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ providers

class LinkProvider(Protocol):
    name: str

    def propose(self, doc_name: str, doc_text: str, site: Site) -> dict[str, Any] | None:
        """Raw JSON-like proposals for one document, or None when nothing could be had (logged, never raised)."""


@dataclass
class FixtureProvider:
    """Replays pre-written responses. Hand-authored fixtures are labelled as such in their `provenance` field."""
    folder: Path
    name: str = "fixture"

    def propose(self, doc_name: str, doc_text: str, site: Site) -> dict[str, Any] | None:
        path = self.folder / f"{doc_name}.json"
        if not path.is_file():
            log.info("no fixture for %s; no proposals from it", doc_name)
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            return {"_refused": f"fixture is not valid JSON ({type(exc).__name__})"}
        if not isinstance(data, dict):
            return {"_refused": "fixture is not a JSON object"}
        if data.get("doc_sha256") != doc_sha(doc_text):
            log.warning("fixture %s was written for a different version of %s; refused", path.name, doc_name)
            return {"_refused": "fixture is for a different version of this document (SHA-256 mismatch)"}
        return data.get("response")


@dataclass
class OpenAIProvider:
    """Live proposals through Amber's model module (llm.py), so the call is logged and priced like every other."""
    llm: Any = None
    name: str = "openai"
    calls: int = 0    # calls that came back with an answer
    failed: int = 0   # attempts that failed (no key, network, refused): nothing usable came back

    def _llm(self):
        if self.llm is None:
            from ..config import get_settings
            from ..llm import build_llm
            st = get_settings()
            # this provider is chosen explicitly, so it is always live, whatever AMBER_LLM_MODE says
            self.llm = build_llm(st)
            self.llm.mode = "openai"
        return self.llm

    def propose(self, doc_name: str, doc_text: str, site: Site) -> dict[str, Any] | None:
        from ..llm import LLMUnavailable
        try:
            out = self._llm().structured(LinkCandidates, system=SYSTEM, user=user_prompt(doc_name, doc_text, site),
                                         purpose="foresight_links")
        except LLMUnavailable as exc:
            msg = scrub(str(exc))
            log.error("live link extraction failed for %s: %s (continuing without model proposals)", doc_name, msg)
            self.failed += 1
            return {"_refused": f"live call failed: {msg}"}
        except Exception as exc:  # noqa: BLE001 - a model failure must never stop the engine
            log.error("live link extraction failed for %s: %s", doc_name, type(exc).__name__)
            self.failed += 1
            return {"_refused": f"live call failed: {type(exc).__name__}"}
        self.calls += 1
        return out.model_dump(mode="json")


def scrub(message: str) -> str:
    """Remove anything key-like from an error message before it is logged or saved (OpenAI's 401 text echoes part of
    the key)."""
    message = re.sub(r"(API key provided:\s*)\S+", r"\1[hidden]", message)
    return re.sub(r"\b(sk|sess|org)-[A-Za-z0-9_\-*]{6,}", "[hidden]", message)


def provider_from_env(site: Site) -> LinkProvider:
    name = os.environ.get("AMBER_FORESIGHT_PROVIDER", "fixture").strip().lower()
    if name == "openai":
        log.warning("Site Foresight link extraction: LIVE OpenAI provider (paid calls)")
        return OpenAIProvider()
    if name != "fixture":
        raise ValueError(f"AMBER_FORESIGHT_PROVIDER must be fixture or openai, not {name!r}")
    log.warning("Site Foresight link extraction: FIXTURE provider (offline, pre-written responses from %s)",
                site.root / "llm_fixtures")
    return FixtureProvider(site.root / "llm_fixtures")


# ------------------------------------------------------------------ validation

def _ws(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text or "")).strip()


def quote_in_doc(quote: str, doc: str) -> bool:
    """Verbatim, after whitespace normalisation only."""
    q = _ws(quote)
    return bool(q) and q in _ws(doc)


def _paragraph_of(quote: str, doc: str) -> str:
    q = _ws(quote)
    return next((p for p in re.split(r"\n\s*\n", doc) if q in _ws(p)), "")


def _names_room(room: str, text: str) -> bool:
    return bool(room) and re.search(rf"(?<![0-9A-Za-z]){re.escape(room)}(?![0-9A-Za-z])", text) is not None


@dataclass
class ExtractionResult:
    accepted: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    provider: str = ""
    calls: int = 0    # live calls answered
    failed: int = 0   # live calls attempted that failed

    def as_dict(self) -> dict[str, Any]:
        return {"provider": self.provider, "calls": self.calls, "failed": self.failed, "accepted": self.accepted,
                "rejected": self.rejected}


def validate(raw: dict[str, Any] | None, doc_name: str, doc_text: str, site: Site, existing: list[Edge],
             result: ExtractionResult) -> None:
    """Check one document's proposals. Accepted ones go to result.accepted (still only `suggested`), every other one to
    result.rejected with the reason, so the log shows what the model said and why it was not used."""
    if raw is None:
        return
    if not isinstance(raw, dict):
        result.rejected.append({"source_doc": doc_name, "reason": "response is not a JSON object", "proposal": None})
        return
    if "_refused" in raw:
        result.rejected.append({"source_doc": doc_name, "reason": raw["_refused"], "proposal": None})
        return
    try:
        parsed = LinkCandidates.model_validate(raw)
    except ValidationError as exc:
        result.rejected.append({"source_doc": doc_name, "reason": f"response does not match the schema: {exc.error_count()} error(s)",
                                "proposal": raw})
        return
    order = [e for e in existing if e.status == "confirmed"]
    seen = {(a["kind"], a["first"], a["then"]) for a in result.accepted}
    for c in parsed.links:
        prop = c.model_dump()

        def reject(reason: str) -> None:
            result.rejected.append({"source_doc": doc_name, "reason": reason, "proposal": prop})

        # harmless normalisation only (stray spaces, letter case of the relation); the quote is never touched here
        rel = c.relation.strip().lower()
        c.arg1, c.arg2 = c.arg1.strip(), c.arg2.strip()
        if rel not in KINDS:
            reject(f"relation {c.relation!r} is not one of {', '.join(KINDS)}")
            continue
        missing = [a for a in (c.arg1, c.arg2) if a not in site.tasks]
        if missing:
            reject(f"task id not in the schedule: {', '.join(missing)}")
            continue
        if c.arg1 == c.arg2:
            reject("a task can't depend on or cover itself")
            continue
        if not quote_in_doc(c.quote, doc_text):
            reject("quote does not appear in the document (checked verbatim after whitespace normalisation)")
            continue
        first, then = (c.arg1, c.arg2) if rel == "depends_on" else (c.arg2, c.arg1)
        if rel == "covers":
            room = site.tasks[first].zone
            if site.tasks[then].zone != room:
                reject("covers links two tasks in different rooms; one thing can only bury another in the same place")
                continue
            if not (_names_room(room, c.quote) or _names_room(room, _paragraph_of(c.quote, doc_text))):
                reject(f"the quote and its paragraph don't name room {room}, so the link may be attached to the wrong tasks")
                continue
        key = (rel, first, then)
        if key in seen:
            reject("duplicate of a link already proposed")
            continue
        if would_cycle(order, first, then):
            reject("would create a dependency loop with the schedule, the rules or another proposal")
            continue
        seen.add(key)
        order.append(Edge(rel, first, then, "llm_suggested", "confirmed"))  # for later loop checks only
        result.accepted.append({"id": edge_id(rel, first, then), "kind": rel, "first": first, "then": then,
                                "quote": _ws(c.quote), "source_doc": doc_name})


def extract_links(site: Site, provider: LinkProvider, existing: list[Edge]) -> ExtractionResult:
    """Run the provider over every document and validate. `existing` = the schedule and rule edges (for loop checks)."""
    result = ExtractionResult(provider=provider.name)
    for doc_name, text in site.docs.items():
        validate(provider.propose(doc_name, text, site), doc_name, text, site, existing, result)
    result.calls = getattr(provider, "calls", 0)
    result.failed = getattr(provider, "failed", 0)
    return result
