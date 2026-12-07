"""Requests for information (RFI): a site engineer asks for a decision or a fact about a thing.

Amber answers first, from what the project already holds, and only when it can show where the answer comes from:

  1. code   a checked spec rule that applies to the element or type asked about, on the attribute asked about
            (and, if the question gives a value, whether that value meets it); or, for "is it late / when does it
            arrive / how many have we received", the order line, its deliveries and the schedule task that needs it;
            for "where is it?", the unit's last recorded place (delivery, photo, move or install check) and where it
            still has to go; for "why was it moved?", the element's decision trail. Built by code, works offline.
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


# "is SB-2 late?", "when do the UPS modules arrive?", "how many PDUs have we received?": the records answer these.
# "why is it late?", "who agreed the date?" they don't, so those still go to a person.
DELIVERY_CUE = re.compile(r"\b(late|delay\w*|arriv\w*|deliver\w*|receiv\w*|ship\w*|dispatch\w*|due|eta|promis\w*|on order|"
                          r"outstanding|overdue|on time|(get|be|come) here)\b", re.I)
NOT_DELIVERY_STATUS = re.compile(r"\b(why|who|whom|how come|approv\w*|decid\w*|reason|blame|penalt\w*|cost|price|instead|"
                                 r"substitut\w*|spec\w*|requir\w*)\b", re.I)
_PO = re.compile(r"\bPO[\s-]?(\d{3,})\b", re.I)


def asks_delivery(question: str) -> bool:
    return bool(DELIVERY_CUE.search(question)) and not NOT_DELIVERY_STATUS.search(question)


def delivery_answer(conn: sqlite3.Connection, pid: str, sr: Any, question: str, element: dict[str, Any] | None) -> dict[str, Any] | None:
    """Answer a delivery-status question from the order lines it names (by tag, by PO, else by equipment type), what
    has arrived against them, and the schedule task that needs them. None when the question asks something else, or
    names nothing the records can tie to an order line (a suggested label is never enough)."""
    if not asks_delivery(question) or sr.labels.suggested:
        return None
    from .normalize import norm_code
    from .record_checks import delivery_status, late_sentence
    tag_ids = ({element["id"]} if element else set()) | set(sr.labels.get("tag"))
    tags = {norm_code(r[0]) for r in conn.execute(f"SELECT tag FROM elements WHERE id IN ({','.join('?' * len(tag_ids)) or "''"})",
                                                  list(tag_ids))}
    pos = {norm_code(f"PO-{n}") for n in _PO.findall(question)}
    if not tags and not pos and sr.labels.get("type"):
        types = list(sr.labels.get("type"))
        tags = {norm_code(r[0]) for r in conn.execute(f"SELECT tag FROM elements WHERE project_id = ? AND type IN "
                                                      f"({','.join('?' * len(types))})", [pid, *types])}
    picked = [s for s in delivery_status(conn, pid) if (s["order_line"]["tag"] and norm_code(s["order_line"]["tag"]) in tags)
              or norm_code(s["order_line"]["po_number"]) in pos]
    if not picked:
        return None
    from .inventory import where_is
    sentences, sources, places = [], [], where_is(conn, pid)
    for s in picked:
        ol, task, u = s["order_line"], s["task"], s["order_line"]["unit"] or ""
        what = f"{ol['tag'] or ol['description']} ({ol['po_number']} line {ol['line_no']}, {ol['vendor']})"
        notes = ", ".join(dict.fromkeys(f"{d['note_no']} on {(d['received_at'] or '')[:10]}" for d in s["deliveries"]))
        if s["late"]:
            sentences.append(late_sentence(s) + " Raised to procurement as LATE_DELIVERY.")
        elif s["outstanding"] <= 1e-9:
            sentences.append(f"{what}: all {s['ordered']:g} {u} received ({notes}).".replace("  ", " "))
            w = places.get(norm_code(ol["tag"])) if ol["tag"] else None
            if w:  # where it was last recorded, and the work that needs it where it is planned
                sentences.append(w["sentence"].split(": ", 1)[1])
        else:
            got = f"{s['received']:g} of {s['ordered']:g} {u} received" + (f" ({notes})" if notes else "")
            on_time = f"; {task['code']} {task['name']} needs it from {task['start']}, so it is on time for that work" if task else ""
            sentences.append(f"{what} is promised {ol['promised_date'] or '(no date on record)'}, {got}{on_time}.".replace("  ", " "))
        sources += [ol["citation"], *(d["citation"] for d in s["deliveries"]), *([task["citation"]] if task else [])]
    return {"text": " ".join(sentences), "by": "code", "status": "verified", "confidence": 0.9,
            "sources": list({(c.get("ref_id"), c.get("locator")): c for c in sources}.values())}


def _num(v: float) -> str:
    return f"{v:g}"


def asks_requirement(question: str) -> bool:
    return bool(REQUIREMENT_CUE.search(question)) and not NOT_A_REQUIREMENT.search(question)


# Which limit the question asks for. A rule answers only the direction its op sets: gte is a floor, lte a ceiling,
# eq both. "What is the maximum fault rating for SB-2?" against "sccr_kA >= 50 kA" has no answer in the spec (it sets
# a minimum, no maximum), so code must not answer it with the minimum (red-team review).
ASKS_MAX = re.compile(r"\b(max(imum|imal)?|upper[\s-]+(limit|bound)|at most|no more than|not more than|not (to )?exceed\w*|"
                      r"cap(s|ped)?|ceiling|highest|largest|biggest|most allowed)\b", re.I)
ASKS_MIN = re.compile(r"\b(min(imum|imal)?|lower[\s-]+(limit|bound)|at least|no less than|not less than|not below|"
                      r"lowest|smallest)\b", re.I)
OP_DIRECTIONS = {"gte": {"min"}, "lte": {"max"}, "eq": {"min", "max"}}


def asked_directions(question: str) -> set[str]:
    """'max', 'min', both, or neither (no direction asked: 'can we use a 35 kA board?')."""
    return ({"max"} if ASKS_MAX.search(question) else set()) | ({"min"} if ASKS_MIN.search(question) else set())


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
    # the question asks for a maximum (or a minimum): only rules that set that limit answer it, and every limit asked
    # for must be set by some rule; else the spec doesn't say, and that is a person's call, never the other limit
    wanted = asked_directions(question)
    if wanted:
        rules = [r for r in rules if OP_DIRECTIONS[r["op"]] & wanted]
        if not rules or not wanted <= set().union(*(OP_DIRECTIONS[r["op"]] for r in rules)):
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


# "why was DB-3C moved?": the element's own decision trail answers it, with the reason the person gave on the recording.
WHY_CUE = re.compile(r"\b(why|reason|how come|what for)\b", re.I)
NOT_FROM_TRAIL = re.compile(r"\b(who|whom|when|approv\w*)\b", re.I)  # the trail records reasons, not who approved or when
# what the question is about → the decision kinds that answer it: where it is, what it is (model or rating), how many
KIND_CUES = (({"move"}, re.compile(r"\b(mov\w*|relocat\w*|shift\w*|where|go(es|ing)? to)\b", re.I)),
             ({"substitute", "requirement"}, re.compile(r"\b(swap\w*|substitut\w*|replac\w*|instead|model|rating|rated|"
                                                        r"\d+\s*k?A|requirement|spec\w*)\b", re.I)),
             ({"quantity", "install"}, re.compile(r"\b(quantit\w*|how many|more|fewer|extra)\b", re.I)))
STATUS_SAID = {"approved": "Approved.", "recorded": "Recorded; not approved yet, so the drawing still shows it as drawn.",
               "needs_review": "Not reviewed yet, so the drawing still shows it as drawn.",
               "conflicts": "It conflicts with another decision, which a person has to settle.",
               "rejected": "It was rejected later.", "superseded": "A later decision replaced it."}


def why_answer(conn: sqlite3.Connection, element: dict[str, Any] | None, question: str) -> dict[str, Any] | None:
    """Answer "why …?" about a known element from its recorded decisions and the reason given for each (code, no model;
    the source is the recording itself). None when the question isn't a why, names no element, asks about a delivery,
    doesn't say what changed (moved, swapped, rating, quantity), or no decision of that kind has a recorded reason: then
    the model or a person answers. "Why is SB-2 late?" is never answered with SB-2's rating decisions."""
    if element is None or not WHY_CUE.search(question) or DELIVERY_CUE.search(question) or NOT_FROM_TRAIL.search(question):
        return None
    kinds = set().union(*(ks for ks, cue in KIND_CUES if cue.search(question)))
    if not kinds:
        return None
    from .db import rows
    decs = [d for d in rows(conn, "SELECT * FROM decisions WHERE element_id = ? ORDER BY observed_at DESC, id DESC", (element["id"],))
            if (d["reason"] or "").strip() and d["change_kind"] in kinds][:3]
    if not decs:
        return None
    lines = [f"{d['id']} ({d['observed_at'][:10]}" + (f", {d['decided_by_role'].replace('_', ' ').lower()}" if d["decided_by_role"] else "")
             + f"): {d['summary'].rstrip('.')}. Reason given: {d['reason'].strip().rstrip('.')}. {STATUS_SAID.get(d['status'], '')}".rstrip()
             for d in decs]
    return {"text": f"From {element['tag']}'s decision trail: " + " ".join(lines), "by": "code", "status": "verified",
            "confidence": 0.9, "sources": [c for d in decs for c in (d["citations"] or [])[:2]]}


# "where is the generator stored?", "where are the PDUs?", "which room is SB-1 in?": the warehouse lead's question.
# where_is (inventory.py) already holds each unit's last recorded place and where it still has to go; this says it.
WHERE_CUE = re.compile(r"\b(where(?:'s|s)?|whereabouts|located|last seen|which (?:room|zone|area|bay|level|floor)|"
                       r"(?:can i|do i|to|we) find)\b", re.I)
# asks for advice, a decision, the plan or the spec, not for where a unit is: left to the other answers or a person
NOT_WHERE = re.compile(r"\b(why|reason|how come|who|whom|when|approv\w*|decid\w*|decision|should|supposed|must|"
                       r"allowed|requir\w*|spec\w*|clearance|drawing|drawn|plan\w*|go(es|ing)?|belong\w*|mov(e|ed|ing)|"
                       r"relocat\w*|shift\w*|route\w*|run|cable|conduit|note)\b", re.I)
PENDING = {"recorded", "needs_review", "conflicts"}
MAX_WHERE = 8


def asks_where(question: str) -> bool:
    return bool(WHERE_CUE.search(question)) and not NOT_WHERE.search(question)


def where_answer(conn: sqlite3.Connection, pid: str, sr: Any, question: str, element: dict[str, Any] | None) -> dict[str, Any] | None:
    """Answer "where is X?" from each unit's last recorded place: the newest install check, nameplate photo, recorded
    move or delivery (inventory.where_is), and the room and work that still need it. Always "last recorded", never
    "is at". A move someone recorded but nobody has approved yet is said next to it, so the drawn room is never given
    as the whole story. Asked by type ('where are the PDUs?'), every unit of that type is listed, and one with no record
    is said to have none. None when the question asks something else, names no unit, or no unit it names has a record
    with a source: then the model or a person answers."""
    if not asks_where(question) or sr.labels.suggested:
        return None
    from .db import rows
    from .inventory import where_is
    from .normalize import norm_code
    tag_ids = ({element["id"]} if element else set()) | set(sr.labels.get("tag"))
    if tag_ids:
        els = rows(conn, f"SELECT * FROM elements WHERE id IN ({','.join('?' * len(tag_ids))}) ORDER BY tag", list(tag_ids))
    elif sr.labels.get("type"):
        types = sorted(sr.labels.get("type"))
        els = rows(conn, f"SELECT * FROM elements WHERE project_id = ? AND type IN ({','.join('?' * len(types))}) ORDER BY tag",
                   [pid, *types])
    else:
        return None
    if not els:
        return None
    places = where_is(conn, pid)
    sentences, sources, known = [], [], 0
    for el in els[:MAX_WHERE]:
        w = places.get(norm_code(el["tag"]))
        cite = w and (w["citation"] or {"source_type": "record", "ref_id": el["id"], "locator": w["source"]})
        if w:
            known += 1
            sentences.append(w["sentence"])
            sources.append(cite)
        else:
            sentences.append(f"{el['tag']}: no delivery, photo, install check or move is recorded for it yet, so it has no "
                             "last recorded place.")
        # a move whose drawing revision a person rejected is not pending: the drawing stands (installs.open_move)
        pend = [d for d in rows(conn, "SELECT * FROM decisions WHERE element_id = ? AND change_kind = 'move' AND NOT EXISTS "
                                      "(SELECT 1 FROM actions a WHERE a.decision_id = decisions.id AND a.type = 'drawing_revision' "
                                      "AND a.status = 'rejected') ORDER BY observed_at DESC, id DESC", (el["id"],))
                if d["status"] in PENDING][:1]
        for d in pend:
            by = f", {d['decided_by_role'].replace('_', ' ').lower()}" if d["decided_by_role"] else ""
            sentences.append(f"A move recorded for it is not approved: {d['id']} ({d['observed_at'][:10]}{by}): "
                             f"{(d['summary'] or 'move').rstrip('.')}. {STATUS_SAID.get(d['status'], '')}".rstrip())
            sources += (d["citations"] or [])[:1]
    if not known:
        return None
    if len(els) > MAX_WHERE:
        sentences.append(f"{len(els) - MAX_WHERE} more of that kind not listed here; ask for one by its tag.")
    return {"text": "Last recorded, from the project records: " + " ".join(sentences), "by": "code", "status": "verified",
            "confidence": 0.9, "sources": list({(c.get("ref_id"), c.get("locator")): c for c in sources if c}.values())}


def rfi_citation(rfi: dict[str, Any]) -> dict[str, Any]:
    return {"source_type": "rfi", "ref_id": rfi["id"], "locator": f"{rfi['id']} raised by {rfi['raised_by_role']}",
            "quote": rfi["question"][:300]}


def open_flag(conn: sqlite3.Connection, pid: str, rfi: dict[str, Any], why: str, partial: list[dict[str, Any]],
              run_id: str | None) -> str:
    """The RFI_OPEN flag that sends an RFI to a person (routing.yaml picks the role). Call inside a transaction."""
    key = f"RFI_OPEN:{rfi['id']}"
    row = conn.execute("SELECT id FROM flags WHERE dedupe_key = ?", (key,)).fetchone()
    if row:
        conn.execute("UPDATE flags SET status = 'open', reopen_count = reopen_count + (status != 'open') WHERE id = ?", (row[0],))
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
