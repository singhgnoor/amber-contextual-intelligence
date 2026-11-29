"""Spec rules: the LLM extracts them from clause text, plain code checks every one before it is used.

A rule is {applies_types, applies_tags, attribute, op, value, unit, quote}. It is accepted only if:
  1. the attribute is in the vocabulary and is numeric; op is gte | lte | eq
  2. the quote occurs verbatim in the clause (whitespace and case aside)
  3. the value with its unit is in the quote, and converts to the attribute's unit
  4. the comparison words right before that value say the same op ("not less than" → gte, "not exceed" → lte,
     no comparison words → eq)
  5. every element type it applies to is named in the clause or in the section title, and every tag is
     a real element tag named in the clause
The unit is stored in the attribute's canonical unit and the scope comes from the vocabulary, not the model.
A rule that fails is kept as `rejected` with its problems, so a decision on that attribute gets
"there is a rule here we couldn't verify; check it by hand" instead of a silent pass. Clauses whose text
changed since extraction are `stale` and their rules are not used until extraction runs again.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..normalize import norm_code, parse_values, values_equal
from ..vocab import attributes, canonical_attribute, canonical_unit, convert, scope_for, type_pattern

RULES_FILE = "spec_rules.json"
SCHEMA_VERSION = 1
OPS = ("gte", "lte", "eq")

_GTE = re.compile(r"\b(not\s+less\s+than|no\s+less\s+than|at\s+least|minimum(\s+of)?|min\.?|or\s+more|or\s+greater|"
                  r"greater\s+than\s+or\s+equal\s+to)\b|≥|>=", re.I)
_LTE = re.compile(r"\b(not\s+more\s+than|no\s+more\s+than|not\s+(to\s+)?exceed(ing)?|at\s+most|maximum(\s+of)?|max\.?|"
                  r"or\s+less|less\s+than\s+or\s+equal\s+to)\b|≤|<=", re.I)
_AFTER_GTE = re.compile(r"^\s*\S*\s*(or\s+more|or\s+greater|minimum)\b", re.I)
_AFTER_LTE = re.compile(r"^\s*\S*\s*(or\s+less|maximum)\b", re.I)


def clause_sha(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()[:16]


def _ws(s: str) -> str:
    return " ".join(s.split()).lower()


@dataclass
class RuleCheck:
    ok: bool
    problems: list[str] = field(default_factory=list)
    value: float | None = None  # in the attribute's canonical unit
    unit: str | None = None
    scope: str = "product"


def op_in_quote(quote: str, raw_value: str) -> str | None:
    """Which comparison the words around `raw_value` express: gte | lte | eq, or None if contradictory."""
    q = quote
    i = q.find(raw_value)
    if i < 0:
        return None
    before = q[:i]
    prev_num = list(re.finditer(r"\d", before))
    window = before[prev_num[-1].end():] if prev_num else before  # only words since the previous number
    after = q[i + len(raw_value):]
    gte = bool(_GTE.search(window)) or bool(_AFTER_GTE.match(after))
    lte = bool(_LTE.search(window)) or bool(_AFTER_LTE.match(after))
    if gte and lte:
        return None
    return "gte" if gte else "lte" if lte else "eq"


def check_rule(rule: dict[str, Any], clause_text: str, section_title: str, element_types: set[str],
               element_tags: set[str]) -> RuleCheck:
    problems: list[str] = []
    attr = rule.get("attribute")
    spec = attributes().get(attr or "")
    if not spec or canonical_attribute(attr) != attr:
        return RuleCheck(False, [f"attribute '{attr}' is not in the vocabulary"])
    if spec.get("kind") != "number":
        return RuleCheck(False, [f"attribute '{attr}' is not numeric"])
    op = rule.get("op")
    if op not in OPS:
        problems.append(f"op '{op}' is not one of {', '.join(OPS)}")

    quote = (rule.get("quote") or "").strip()
    if not quote or _ws(quote) not in _ws(clause_text):
        return RuleCheck(False, problems + [f"quote '{quote}' is not in the clause text"])

    want_unit = spec.get("unit")
    try:
        value = float(rule.get("value"))
    except (TypeError, ValueError):
        return RuleCheck(False, problems + [f"value '{rule.get('value')}' is not a number"])
    rule_unit = canonical_unit(rule.get("unit"))
    canon_value = convert(value, rule_unit, want_unit)
    if canon_value is None:
        problems.append(f"unit '{rule.get('unit')}' can't be converted to {want_unit}")
    hit = None
    for pv in parse_values(quote):
        if pv.unit is None:
            continue
        conv = convert(pv.value, pv.unit, want_unit)
        if conv is not None and canon_value is not None and values_equal(conv, canon_value):
            hit = pv
            break
    if hit is None:
        heard = ", ".join(pv.raw for pv in parse_values(quote)) or "no number"
        problems.append(f"{value:g} {rule.get('unit') or ''} is not in the quote (it has: {heard})")
    elif op in OPS:
        said = op_in_quote(quote, hit.raw)
        if said is None:
            problems.append(f"the quote says both 'at least' and 'at most' around {hit.raw}")
        elif said != op:
            problems.append(f"the quote says '{said}' around {hit.raw}, the rule says '{op}'")

    types = [t for t in rule.get("applies_types") or [] if t]
    tags = [t for t in rule.get("applies_tags") or [] if t]
    if not types and not tags:
        problems.append("the rule applies to no element type or tag")
    for t in types:
        if t not in element_types:
            problems.append(f"element type '{t}' is not used on this project")
        elif not (type_pattern(t).search(clause_text) or type_pattern(t).search(section_title or "")):
            problems.append(f"element type '{t}' is not named in the clause or section title")
    for tag in tags:
        if norm_code(tag) not in {norm_code(x) for x in element_tags}:
            problems.append(f"tag '{tag}' is not an element on this project")
        elif norm_code(tag) not in norm_code(clause_text):
            problems.append(f"tag '{tag}' is not named in the clause")
    return RuleCheck(not problems, problems, canon_value, want_unit, scope_for(attr))


@dataclass
class ClauseRules:
    locator: str
    clause_sha: str
    status: str  # rules | none (no measurable requirement in the vocabulary)
    rules: list[dict[str, Any]] = field(default_factory=list)
    note: str | None = None


@dataclass
class RulesFile:
    extracted_by: dict[str, Any]
    clauses: list[ClauseRules]

    def by_locator(self) -> dict[str, ClauseRules]:
        return {c.locator: c for c in self.clauses}


def load_rules(project_dir: Path) -> RulesFile | None:
    p = Path(project_dir) / RULES_FILE
    if not p.is_file():
        return None
    data = json.loads(p.read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"{p}: schema_version {data.get('schema_version')} (expected {SCHEMA_VERSION})")
    return RulesFile(data.get("extracted_by", {}),
                     [ClauseRules(c["locator"], c["clause_sha"], c["status"], c.get("rules", []), c.get("note"))
                      for c in data["clauses"]])


def save_rules(project_dir: Path, rf: RulesFile) -> Path:
    p = Path(project_dir) / RULES_FILE
    data = {"schema_version": SCHEMA_VERSION, "extracted_by": rf.extracted_by,
            "clauses": [asdict(c) for c in sorted(rf.clauses, key=lambda c: c.locator)]}
    p.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return p
