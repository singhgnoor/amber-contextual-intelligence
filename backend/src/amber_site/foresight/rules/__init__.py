"""The readable rule files Site Foresight runs on, and the code that reads them.

- trade_rules.yaml: how a task is recognised (trade) and which trades must precede or physically cover which.
- reversal_costs.yaml: what putting a cover conflict right costs (money, days, method). Never "impossible".
- action_costs.yaml: what each planner option costs and does.

Everything here is plain data checked by code. No model writes these files.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

RULES_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class TradeRule:
    id: str
    before: tuple[str, ...]
    after: str
    relation: str  # "covers" or "depends_on"
    why: str
    min_gap_days: int = 0  # covers only: days between verifying the work under and starting the cover (cure, test)
    gap_reason: str = ""


@dataclass(frozen=True)
class Reversal:
    money: float
    days: int
    method: str
    disruption: str
    assumption: str
    priced: bool  # False when the pair had no rate and the default was used


def _load(name: str, folder: Path | None = None) -> dict[str, Any]:
    return yaml.safe_load(((folder or RULES_DIR) / name).read_text(encoding="utf-8")) or {}


@lru_cache(maxsize=4)
def trade_rules(folder: Path | None = None) -> dict[str, Any]:
    data = _load("trade_rules.yaml", folder)
    rules = []
    for r in data.get("rules") or []:
        if r["relation"] not in {"covers", "depends_on"}:
            raise ValueError(f"trade rule {r['id']}: relation must be covers or depends_on, not {r['relation']!r}")
        unknown = [t for t in [*r["before"], r["after"]] if t not in data["trades"]]
        if unknown:
            raise ValueError(f"trade rule {r['id']} names unknown trades: {unknown}")
        rules.append(TradeRule(r["id"], tuple(r["before"]), r["after"], r["relation"], r.get("why", ""),
                               int(r.get("min_gap_days") or 0), r.get("gap_reason", "")))
    return {"trades": data["trades"], "rules": rules, "requires_any": data.get("requires_any") or {},
            "inspectors": {str(x).upper() for x in data.get("inspectors") or []}}


def rule(rule_id: str) -> TradeRule | None:
    return next((r for r in trade_rules()["rules"] if r.id == rule_id), None)


@lru_cache(maxsize=4)
def reversal_table(folder: Path | None = None) -> dict[str, Any]:
    return _load("reversal_costs.yaml", folder)


@lru_cache(maxsize=4)
def action_costs(folder: Path | None = None) -> dict[str, Any]:
    return _load("action_costs.yaml", folder)


def currency() -> str:
    return reversal_table().get("currency", "INR")


def reversal(covered: str | None, covering: str | None) -> Reversal:
    """Reversal cost for `covering` going on over unfinished `covered`. A pair without a rate falls back to the
    (deliberately not small) default and says so, so an unpriced burial is never reported as cheap or free."""
    table = reversal_table()
    row = ((table.get("reversal") or {}).get(covered or "") or {}).get(covering or "")
    priced = row is not None
    row = row or table["default"]
    return Reversal(float(row["money"]), int(row["days"]), row["method"], row.get("disruption", ""),
                    row.get("assumption", ""), priced)


def gap_rule(covered: str | None, covering: str | None) -> TradeRule | None:
    """The covers rule with the longest wait (`min_gap_days`: cure or test time) between these two trades, if any.
    Looked up by the trades, never by how the edge was made, so the wait applies the same whether the link came from
    a rule alone, a schedule predecessor the rule upgraded, or a person's confirmation."""
    if not covered or not covering:
        return None
    hits = [r for r in trade_rules()["rules"] if r.relation == "covers" and r.after == covering and covered in r.before
            and r.min_gap_days]
    return max(hits, key=lambda r: r.min_gap_days, default=None)


def covering_types() -> set[str]:
    return {r.after for r in trade_rules()["rules"] if r.relation == "covers"}


def buried_types() -> set[str]:
    """Trades some rule says can end up under other work (conduit, pipework, membrane, screed)."""
    return {t for r in trade_rules()["rules"] if r.relation == "covers" for t in r.before}


def trade_label(trade: str | None) -> str:
    if not trade:
        return "unrecognised work"
    return trade_rules()["trades"].get(trade, {}).get("label", trade)


def _phrase_re(phrase: str) -> re.Pattern[str]:
    words = [re.escape(w) for w in re.split(r"[\s\-]+", phrase.strip()) if w]
    return re.compile(r"(?<![a-z0-9])" + r"[\s\-]+".join(words) + r"(?![a-z0-9])", re.IGNORECASE)


@lru_cache(maxsize=1)
def _matchers() -> list[tuple[str, re.Pattern[str]]]:
    return [(trade, _phrase_re(p)) for trade, spec in trade_rules()["trades"].items() for p in spec.get("match") or []]


@lru_cache(maxsize=1)
def _excluders() -> dict[str, list[re.Pattern[str]]]:
    return {trade: [_phrase_re(p) for p in spec.get("exclude") or []] for trade, spec in trade_rules()["trades"].items()}


def classify(name: str, explicit: str | None = None) -> tuple[str | None, str]:
    """(trade, how) for a schedule task. `how` is "schedule" (a trade column), "name" (one trade matched), "ambiguous"
    (two or more trades matched: refused, never guessed) or "unknown" (none matched)."""
    if explicit:
        t = explicit.strip().lower()
        return (t, "schedule") if t in trade_rules()["trades"] else (None, "unknown")
    hits = sorted({trade for trade, rx in _matchers() if rx.search(name or "")
                   and not any(x.search(name or "") for x in _excluders()[trade])})
    if len(hits) == 1:
        return hits[0], "name"
    return None, "ambiguous" if hits else "unknown"
