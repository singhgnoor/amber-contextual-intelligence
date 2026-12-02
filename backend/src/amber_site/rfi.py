"""Requests for information (RFI): a site engineer asks for a decision or a fact about a thing.

Amber answers first, from what the project already holds, and only when it can show where the answer comes from:

  1. code   a checked spec rule that applies to the element or type asked about, on the attribute asked about
            (and, if the question gives a value, whether that value meets it). Built by code, works offline.
  2. model  a short answer written only from the numbered records found (decision trail, spec clauses, transcript
            lines, orders), then grounding-checked; anything short of `verified` isn't used.
  3. person when neither holds (nothing found, nothing checkable, no model available), the RFI goes to the site
            manager as an RFI_OPEN flag, raised through the outbox for Amber's mail agent to deliver. The closest records
            Amber found travel with it, labelled as not an answer. When a person answers, the flag resolves and the
            raise closes by itself (raises.sync_raises).

"Not found", "not sure" and "no model available" are kept apart in `amber_status` / `amber_reason`.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from .checks import meets
from .db import dumps, next_id, now_iso
from .rag.labels import BASE_UNIT
from .vocab import attributes, convert

OP_WORDS = {"gte": "at least", "lte": "at most", "eq": "exactly"}
ANSWER_THRESHOLD = 0.8  # search confidence a model answer needs, on top of passing the grounding check
# a rule answers "what is required / does this value meet it", never who decided, why, when or where something moved
REQUIREMENT_CUE = re.compile(r"\b(min(imum)?|max(imum)?|at least|at most|not less|not more|requir\w*|rating|rated|spec\w*|"
                             r"allow\w*|meets?|compl\w*|acceptable|enough|must|need(s|ed)?( to be)?|can (we|it|i) (use|fit|install|take|go)|"
                             r"ok(ay)?)\b", re.I)
NOT_A_REQUIREMENT = re.compile(r"\b(who|whom|why|when|where|how come|approv\w*|decid\w*|decision|mov(e|ed|ing)|chang\w*|"
                               r"reason|happened)\b", re.I)


def _num(v: float) -> str:
    return f"{v:g}"


def asks_requirement(question: str) -> bool:
    return bool(REQUIREMENT_CUE.search(question)) and not NOT_A_REQUIREMENT.search(question)


def code_answer(sr: Any, question: str) -> dict[str, Any] | None:
    """Answer from checked spec rules alone, when the question asks what is required (or whether a value meets it)
    of an element or type, on the attribute the rule is about: 'minimum fault rating for SB-2?', 'can we use a 35 kA
    board for SB-2?'. None otherwise: 'who approved the 35 kA board for SB-2, and why?' names the same rule but asks
    something the rule can't answer (the rule still goes to the person as a closest record)."""
    asked = sr.labels.get("attribute")
    if not asked or sr.labels.suggested or not asks_requirement(question):
        return None
    rules = [r for r in sr.records["rules"] if r["attribute"] in asked and not r.get("suggested_by_model")
             and r["op"] in OP_WORDS and isinstance(r["value"], (int, float))
             and not any(w.startswith("rule on ") for w in r["applies_because"])]
    if not rules:
        return None
    values = []
    for v in sr.labels.get("value"):
        base, _, num = v.partition(":")
        try:
            values.append((base, float(num)))
        except ValueError:
            continue
    sentences, verdicts = [], []
    for r in rules:
        label = attributes().get(r["attribute"], {}).get("label") or r["attribute"]
        unit = f" {r['unit']}" if r["unit"] else ""
        sentences.append(f"{r['clause']} requires the {label} to be {OP_WORDS.get(r['op'], r['op'])} {_num(float(r['value']))}{unit} "
                         f"({'; '.join(r['applies_because'])}).")
        base = BASE_UNIT.get(r["unit"] or "")
        for vb, vv in values:
            if base and vb == base:
                req = convert(float(r["value"]), r["unit"], base)
                if req is None:
                    continue
                ok = meets(r["op"], vv, req)
                shown = convert(vv, base, r["unit"])
                verdicts.append(ok)
                sentences.append(f"{_num(shown if shown is not None else vv)}{unit} would {'meet' if ok else 'not meet'} it.")
    return {"text": " ".join(dict.fromkeys(sentences)), "by": "code", "status": "verified", "confidence": 0.9,
            "sources": [r["citation"] for r in rules], "rules": [{k: r[k] for k in ("clause", "rule", "applies_because")} for r in rules],
            "meets": (all(verdicts) if verdicts else None)}


def rfi_citation(rfi: dict[str, Any]) -> dict[str, Any]:
    return {"source_type": "rfi", "ref_id": rfi["id"], "locator": f"{rfi['id']} raised by {rfi['raised_by_role']}",
            "quote": rfi["question"][:300]}


def open_flag(conn: sqlite3.Connection, pid: str, rfi: dict[str, Any], why: str, partial: list[dict[str, Any]],
              run_id: str | None) -> str:
    """The RFI_OPEN flag that sends an RFI to a person (routing.yaml picks the role). Call inside a transaction."""
    key = f"RFI_OPEN:{rfi['id']}"
    row = conn.execute("SELECT id FROM flags WHERE dedupe_key = ?", (key,)).fetchone()
    if row:
        conn.execute("UPDATE flags SET status = 'open' WHERE id = ?", (row[0],))
        return row[0]
    found = "; ".join(dict.fromkeys(c.get("locator") or c.get("ref_id") for c in partial[:4] if c))
    suggested = f"Answer {rfi['id']} in the Amber portal (RFIs)."
    if found:
        suggested += f" Closest records Amber found (not an answer): {found}."
    fid = next_id(conn, "FLG")
    conn.execute("INSERT INTO flags(id, project_id, code, severity, status, subject_type, subject_id, element_id, message, "
                 "suggested_action, subject_zone_id, subject_x, subject_y, confidence, needs_human, needs_human_reason, citations, "
                 "run_id, created_at, dedupe_key) VALUES (?,?, 'RFI_OPEN', 'warning', 'open', 'rfi', ?,?,?,?,?,?,?,?,1, 'rfi_open', ?,?,?,?)",
                 (fid, pid, rfi["id"], rfi["element_id"], f"{rfi['id']} from {rfi['raised_by_role']}: {rfi['question']} ({why})",
                  suggested, rfi["zone_id"], rfi["subject_x"], rfi["subject_y"], rfi["amber_confidence"],
                  dumps([rfi_citation(rfi), *partial[:4]]), run_id, now_iso(), key))
    return fid
