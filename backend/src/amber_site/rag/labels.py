"""Site labels in text: the same extractor reads documents (at index time) and queries (at search time).

Embeddings are poor at site labels: SB-1 and SB-2 embed almost identically, model numbers break into
meaningless word pieces, and 'fault rating' may not land near 'SCCR'. So every chunk and every query is
first reduced to labels, matched exactly:

  tag       element id      'SB-2', 'S B two', model number VLX-SB3000-50, alias 'the corridor panel' (queries)
  type      element type    'switchboards', 'UPS modules', 'CRAH units'
  attribute vocabulary name 'fault rating' / 'SCCR' / 'kA rating' -> sccr_kA (longest phrase wins, so
                            'short-circuit current rating' is never read as 'current rating')
  value     unit:number     '35 kA' -> kA:35, '1200 mm' -> m:1.2, 'thirty five K A' -> kA:35
  spec      clause id       '26 24 13 §2.3.C', '262413 2.3.C', 'section 26 24 13 clause 2.3.C'
  article   section+article '26 24 13 §2.3'
  clause    article.label   '§2.3.C' without a section number
  section   spec section    '26 24 13'
  xref      cross-reference a section or clause a document mentions (weaker than its own number)
  po / order_line / delivery / task / zone / model   exact codes and room names

Documents get only strong signals (exact codes, type names, multi-word attribute names); queries also
use aliases, generic attribute words and units ('35 kA' implies sccr_kA). Labels come from the project's
own `codes` table and vocabulary, so nothing here is guessed by a model.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Literal

from ..db import rows
from ..normalize import norm_code, parse_values, simplify_text, words_to_numbers
from ..resolve import find_codes
from ..vocab import TYPE_NAMES, attributes, convert, type_pattern

# single generic words that mean an attribute only when a person asks about it, not when a document uses them
WEAK_ATTRIBUTE_NAMES = {"type", "model", "position", "location", "place", "quantity", "qty", "length", "amount",
                        "number of", "cooling", "clearance", "capacity", "rating"}
# generic words that name 'the rating' of something; resolved only through an element with exactly one rating
GENERIC_ATTRIBUTE_WORDS = ("capacity", "rating", "rated", "size", "output")
# a value's unit implies the attribute when the unit belongs to exactly one numeric attribute
UNIT_TO_ATTRIBUTE = {"kA": "sccr_kA", "kVA": "rated_kVA", "kW": "cooling_kW", "V": "voltage_V", "A": "rated_current_A",
                     "min": "runtime_min"}
# values are compared in one base unit per dimension
BASE_UNIT = {"A": "kA", "kA": "kA", "V": "V", "kV": "V", "W": "kW", "kW": "kW", "MW": "kW", "VA": "kVA", "kVA": "kVA",
             "mm": "m", "cm": "m", "m": "m", "ft": "m", "min": "min"}

CLAUSE_FULL = re.compile(r"(?<![\d.])(\d{2})\s?(\d{2})\s?(\d{2})(?![\d])"
                          r"(?:\s*(?:§|section|sec\.?|clause|para(?:graph)?|article|art\.?)?\s*"
                          r"(\d{1,2}\.\d{1,2}(?:\.[A-Za-z0-9]{1,3}){0,3})(?![\w]))?", re.I)
CLAUSE_PARTIAL = re.compile(r"(?:§|\bclause\s+|\bpara(?:graph)?\s+|\barticle\s+)\s*(\d{1,2}\.\d{1,2}(?:\.[A-Za-z0-9]{1,3}){0,3})(?![\w])",
                             re.I)
ANCHOR_KINDS = ("tag", "type", "attribute", "spec", "article", "clause", "section", "po", "order_line", "delivery", "task",
                "model")
_ROOM = re.compile(r"\b(?:room|rm|zone|area)\s*(?:no\.?|number)?\s*(\d{3})\b", re.I)


@dataclass
class Labels:
    found: dict[str, dict[str, str]] = field(default_factory=dict)  # kind -> {value: what was said / how}
    suggested: set[tuple[str, str]] = field(default_factory=set)  # (kind, value) proposed by a model, not read from text

    def add(self, kind: str, value: str, said: str) -> None:
        if value:
            self.found.setdefault(kind, {}).setdefault(value, said)

    def get(self, kind: str) -> set[str]:
        return set(self.found.get(kind, {}))

    def said(self, kind: str, value: str) -> str:
        return self.found.get(kind, {}).get(value, value)

    def rows(self) -> list[tuple[str, str]]:
        return sorted((k, v) for k, vals in self.found.items() for v in vals)

    def summary(self) -> list[dict[str, Any]]:
        return [{"kind": k, "value": v, "said": s, **({"suggested_by_model": True} if (k, v) in self.suggested else {})}
                for k, vals in sorted(self.found.items()) for v, s in vals.items()]

    def anchored(self) -> bool:
        """Does the text name anything exactly (a code, clause, type or attribute)? Rooms and bare values don't count."""
        return any(self.found.get(k) for k in ANCHOR_KINDS)

    def __bool__(self) -> bool:
        return any(self.found.values())


def _norm_clause_ref(ref: str) -> str:
    parts = ref.split(".")
    return ".".join(p.upper() if p.isalpha() else p for p in parts)


def value_label(value: float, unit: str) -> str | None:
    base = BASE_UNIT.get(unit)
    if base is None:
        return None
    v = convert(value, unit, base)
    if v is None:
        return None
    return f"{base}:{round(v, 6):g}"


def find_attributes(text: str, query: bool) -> dict[str, str]:
    """{attribute: phrase} for every attribute named in the text, longest phrase first, no overlaps."""
    simple = f" {simplify_text(text)} "
    cands: list[tuple[int, str, str]] = []
    for attr, spec in attributes().items():
        names = {spec.get("label", ""), *spec.get("synonyms", [])}
        for n in names:
            s = simplify_text(n)
            if not s or (not query and s in WEAK_ATTRIBUTE_NAMES):
                continue
            cands.append((len(s), s, attr))
    taken: list[tuple[int, int]] = []
    out: dict[str, str] = {}
    for _, phrase, attr in sorted(cands, key=lambda c: -c[0]):
        for m in re.finditer(rf"(?<= ){re.escape(phrase)}(?= )", simple):
            a, b = m.start(), m.end()
            if any(a < tb and b > ta for ta, tb in taken):
                continue
            taken.append((a, b))
            out.setdefault(attr, phrase)
    return out


def _known_sections(conn: sqlite3.Connection, project_id: str) -> set[str]:
    return {r["section"] for r in rows(conn, "SELECT DISTINCT section FROM spec_clauses WHERE project_id = ?", (project_id,))
            if r["section"]}


def extract_labels(conn: sqlite3.Connection, project_id: str, text: str, query: bool) -> Labels:
    lab = Labels()
    if not text or not text.strip():
        return lab
    digits = words_to_numbers(text)

    # spec references
    sections = _known_sections(conn, project_id)
    clause_ids = {norm_code(r["locator"]): r["id"] for r in
                  rows(conn, "SELECT id, locator FROM spec_clauses WHERE project_id = ?", (project_id,))}
    consumed: list[tuple[int, int]] = []
    for m in CLAUSE_FULL.finditer(digits):
        sec = f"{m.group(1)} {m.group(2)} {m.group(3)}"
        if sec not in sections:
            continue
        consumed.append(m.span())
        ref = m.group(4)
        if not ref:
            lab.add("section" if query else "xref", sec, m.group(0).strip())
            continue
        ref = _norm_clause_ref(ref)
        cid = clause_ids.get(norm_code(f"{sec} {ref}"))
        if cid:
            lab.add("spec" if query else "xref", cid, m.group(0).strip())
        elif query:
            # an article (26 24 13 §2.3) or a clause we don't have: keep what can be matched
            if re.fullmatch(r"\d{1,2}\.\d{1,2}", ref):
                lab.add("article", f"{sec} §{ref}", m.group(0).strip())
            else:
                lab.add("section", sec, m.group(0).strip())
                lab.add("clause", ref, m.group(0).strip())
    for m in CLAUSE_PARTIAL.finditer(digits):
        if any(a <= m.start() < b for a, b in consumed):
            continue
        if query:
            lab.add("clause", _norm_clause_ref(m.group(1)), m.group(0).strip())

    # exact codes from the project's code table
    for h in find_codes(conn, project_id, text, ("element", "model", "po", "delivery", "task", "marker")):
        kind, ref = h["kind"], h["ref_id"]
        if kind == "element":
            lab.add("tag", ref, h["said"])
        elif kind == "model":
            lab.add("model", h["code_norm"], h["said"])
            if "/" not in ref and query:  # a model number names the element it is drawn for
                lab.add("tag", ref, f"model {h['said']}")
        elif kind == "po":
            lab.add("po", h["code_norm"], h["said"])
            lab.add("order_line", ref, h["said"])
        elif kind == "delivery":
            lab.add("delivery", h["code_norm"], h["said"])
        elif kind == "task":
            lab.add("task", ref, h["said"])
        elif kind == "marker":
            lab.add("zone", ref, h["said"])

    # element aliases (queries only: documents say 'distribution switchboards' about all of them)
    simple = f" {simplify_text(text)} "
    used_aliases: list[str] = []
    if query:
        for el in rows(conn, "SELECT id, tag, aliases FROM elements WHERE project_id = ?", (project_id,)):
            for a in el["aliases"]:
                s = simplify_text(a)
                if len(s) >= 4 and f" {s} " in simple:
                    lab.add("tag", el["id"], a)
                    used_aliases.append(s)
                    break

    # rooms: 'room 304', names and aliases (not a word inside an element alias: 'corridor' in 'corridor panel')
    for m in _ROOM.finditer(digits):
        for z in rows(conn, "SELECT id FROM zones WHERE project_id = ? AND code = ?", (project_id, m.group(1))):
            lab.add("zone", z["id"], m.group(0))
    for z in rows(conn, "SELECT id, name, aliases FROM zones WHERE project_id = ?", (project_id,)):
        for n in [z["name"], *z["aliases"]]:
            s = simplify_text(n)
            if len(s) >= 4 and f" {s} " in simple and not any(f" {s} " in f" {u} " for u in used_aliases):
                lab.add("zone", z["id"], n)
                break

    # element types
    for t in TYPE_NAMES:
        m = type_pattern(t).search(text)
        if m:
            lab.add("type", t, m.group(0))
    if query:
        for eid in lab.get("tag"):
            for el in rows(conn, "SELECT type, tag FROM elements WHERE id = ?", (eid,)):
                lab.add("type", el["type"], f"{el['tag']} is a {el['type'].replace('_', ' ')}")

    # attributes and values
    for attr, phrase in find_attributes(text, query).items():
        lab.add("attribute", attr, phrase)
    if query and not lab.get("attribute") and lab.get("tag"):
        # 'CRAH-A1 capacity': a generic word means the named element's only rating, if it has exactly one
        word = next((w for w in GENERIC_ATTRIBUTE_WORDS if f" {w} " in simple), None)
        if word:
            rated: set[str] = set()
            for eid in lab.get("tag"):
                for el in rows(conn, "SELECT design FROM elements WHERE id = ?", (eid,)):
                    rated |= {a for a in el["design"] if attributes().get(a, {}).get("unit")}
            if len(rated) == 1:
                attr = rated.pop()
                lab.add("attribute", attr, f"'{word}' of an element whose only rating is {attr}")
    for pv in parse_values(text):
        if not pv.unit:
            continue
        vl = value_label(pv.value, pv.unit)
        if vl:
            lab.add("value", vl, pv.raw)
        if query and pv.unit in UNIT_TO_ATTRIBUTE:
            lab.add("attribute", UNIT_TO_ATTRIBUTE[pv.unit], f"unit of {pv.raw}")
    return lab


def spec_chunk_labels(conn: sqlite3.Connection, project_id: str, clause: dict[str, Any], search_text: str) -> Labels:
    """A spec clause's own numbers plus what its text names; sections/clauses it mentions are cross-references."""
    lab = extract_labels(conn, project_id, search_text, query=False)
    found_xrefs = lab.found.pop("xref", {})
    lab.add("spec", clause["id"], clause["locator"])
    lab.add("section", clause["section"], clause["section"])
    lab.add("article", f"{clause['section']} §{clause['article']}", clause["locator"])
    lab.add("clause", f"{clause['article']}.{clause['label']}", clause["locator"])
    for v, said in found_xrefs.items():
        if v not in (clause["section"], clause["id"]):
            lab.add("xref", v, said)
    for r in rows(conn, "SELECT attribute FROM requirements WHERE clause_id = ? AND status IN ('active', 'rejected')",
                  (clause["id"],)):
        lab.add("attribute", r["attribute"], "rule on this clause")
    return lab


def store_labels(conn: sqlite3.Connection, project_id: str, chunk_id: str, lab: Labels) -> None:
    conn.execute("DELETE FROM chunk_labels WHERE chunk_id = ?", (chunk_id,))
    conn.executemany("INSERT OR IGNORE INTO chunk_labels(chunk_id, project_id, kind, value) VALUES (?,?,?,?)",
                     [(chunk_id, project_id, k, v) for k, v in lab.rows()])


SUGGEST_SYSTEM = """A person on a construction site asked a question. From the lists given, pick only the items the
question clearly refers to. If it does not clearly refer to any item, return empty lists and nothing_fits = true.
Never pick an item because it is likely or typical; only because the question points at it."""


def suggest_labels(conn: sqlite3.Connection, llm: Any, project_id: str, text: str) -> Labels:
    """Fallback when a question names nothing exactly: a small model picks tags, types, attributes and rooms from
    the project's closed lists (strict JSON enums, so it can't invent one). Every pick is marked as suggested."""
    from pydantic import create_model

    from ..schemas import _Strict

    els = rows(conn, "SELECT id, tag, type, aliases FROM elements WHERE project_id = ? ORDER BY tag", (project_id,))
    zones = rows(conn, "SELECT id, code, name FROM zones WHERE project_id = ? ORDER BY code", (project_id,))
    tag_of = {e["tag"]: e for e in els}
    zone_of = {f"{z['name']} {z['code']}": z for z in zones}
    lit = lambda vals: Literal[tuple(vals)]  # noqa: E731
    Suggestion = create_model("LabelSuggestion", __base__=_Strict,
                              tags=(list[lit(tag_of)], ...), types=(list[lit(TYPE_NAMES)], ...),
                              attributes=(list[lit(attributes())], ...), rooms=(list[lit(zone_of)], ...),
                              nothing_fits=(bool, ...))
    listing = ("Equipment: " + "; ".join(f"{e['tag']} ({e['type'].replace('_', ' ')}"
                                         + (f", also called {', '.join(e['aliases'])}" if e["aliases"] else "") + ")" for e in els)
               + "\nAttributes: " + "; ".join(f"{a} ({s.get('label')})" for a, s in attributes().items())
               + "\nRooms: " + "; ".join(zone_of))
    res = llm.structured(Suggestion, system=SUGGEST_SYSTEM, user=f"{listing}\n\nQuestion: {text}", purpose="suggest_labels",
                         model_role="labels")
    lab = Labels()
    if res.nothing_fits:
        return lab
    model = llm.models.get("labels", "model")
    for t in res.tags:
        lab.add("tag", tag_of[t]["id"], f"suggested by {model}")
        lab.add("type", tag_of[t]["type"], f"{t} is a {tag_of[t]['type'].replace('_', ' ')} (suggested by {model})")
    for t in res.types:
        lab.add("type", t, f"suggested by {model}")
    for a in res.attributes:
        lab.add("attribute", a, f"suggested by {model}")
    for r in res.rooms:
        lab.add("zone", zone_of[r]["id"], f"suggested by {model}")
    lab.suggested = {(k, v) for k, vals in lab.found.items() for v in vals}
    return lab
