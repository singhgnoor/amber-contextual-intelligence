"""Canonical attribute vocabulary and unit conversion."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

_HERE = Path(__file__).parent

UNIT_ALIASES = {
    "ka": "kA", "kiloamp": "kA", "kiloamps": "kA", "kilo amp": "kA", "kilo amps": "kA", "k a": "kA", "kay": "kA",
    "a": "A", "amp": "A", "amps": "A", "ampere": "A", "amperes": "A",
    "v": "V", "volt": "V", "volts": "V", "kv": "kV",
    "kva": "kVA", "va": "VA", "kw": "kW", "kilowatt": "kW", "kilowatts": "kW", "kilo watt": "kW", "kilo watts": "kW", "w": "W", "mw": "MW",
    "m": "m", "metre": "m", "metres": "m", "meter": "m", "meters": "m", "mtr": "m", "mtrs": "m",
    "mm": "mm", "millimetre": "mm", "millimetres": "mm", "millimeter": "mm", "millimeters": "mm",
    "cm": "cm", "ft": "ft", "foot": "ft", "feet": "ft",
    "min": "min", "mins": "min", "minute": "min", "minutes": "min",
    "ea": "ea", "each": "ea", "no": "ea", "nos": "ea", "pcs": "ea", "units": "ea", "unit": "ea",
}

# (from, to) -> factor
_FACTORS = {
    ("A", "kA"): 0.001, ("kA", "A"): 1000.0,
    ("V", "kV"): 0.001, ("kV", "V"): 1000.0,
    ("VA", "kVA"): 0.001, ("kVA", "VA"): 1000.0,
    ("W", "kW"): 0.001, ("kW", "W"): 1000.0, ("MW", "kW"): 1000.0, ("kW", "MW"): 0.001,
    ("mm", "m"): 0.001, ("m", "mm"): 1000.0, ("cm", "m"): 0.01, ("m", "cm"): 100.0,
    ("ft", "m"): 0.3048, ("m", "ft"): 1 / 0.3048,
}


@lru_cache(maxsize=1)
def attributes() -> dict[str, dict[str, Any]]:
    return yaml.safe_load((_HERE / "attributes.yaml").read_text(encoding="utf-8"))


def attribute_names() -> list[str]:
    return list(attributes())


def _simplify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def canonical_attribute(name: str | None) -> str | None:
    """'SCCR', 'interrupting rating (AIC)', 'sccr_kA' -> 'sccr_kA'. Unknown -> None (never guessed)."""
    if not name:
        return None
    attrs = attributes()
    if name in attrs:
        return name
    simple = _simplify(name)
    for key, spec in attrs.items():
        if simple == _simplify(key) or simple == _simplify(spec.get("label", "")):
            return key
        for syn in spec.get("synonyms", []):
            if simple == _simplify(syn):
                return key
    # contained synonym, longest first ('interrupting rating (aic)' contains 'interrupting rating')
    best: tuple[int, str] | None = None
    for key, spec in attrs.items():
        for syn in spec.get("synonyms", []):
            s = _simplify(syn)
            if len(s) >= 3 and re.search(rf"\b{re.escape(s)}\b", simple):
                if best is None or len(s) > best[0]:
                    best = (len(s), key)
    return best[1] if best else None


def canonical_unit(unit: str | None) -> str | None:
    if unit is None:
        return None
    u = unit.strip()
    if not u:
        return None
    return UNIT_ALIASES.get(re.sub(r"\s+", " ", u.lower()), u)


def convert(value: float, from_unit: str | None, to_unit: str | None) -> float | None:
    """Convert between units. Same or missing unit -> unchanged. Unknown pair -> None (can't compare)."""
    f, t = canonical_unit(from_unit), canonical_unit(to_unit)
    if f is None or t is None or f == t:
        return value
    factor = _FACTORS.get((f, t))
    return None if factor is None else value * factor


# Words a document or a person uses for each element type (singular; plurals are matched too).
TYPE_NAMES: dict[str, list[str]] = {
    "switchboard": ["switchboard", "switchgear"],
    "panelboard": ["panelboard", "panel board", "distribution board", "panel"],
    "transfer_switch": ["transfer switch", "automatic transfer switch", "ats"],
    "ups": ["ups", "ups module", "uninterruptible power supply"],
    "battery": ["battery", "battery string"],
    "chiller": ["chiller", "water chiller"],
    "crah": ["crah", "crah unit", "computer room air handler"],
    "pdu": ["pdu", "power distribution unit"],
}


def type_pattern(element_type: str) -> re.Pattern:
    """Word-bounded, case-insensitive, plural-tolerant pattern for an element type's names."""
    names = TYPE_NAMES.get(element_type, [element_type.replace("_", " ")])
    alts = "|".join(re.escape(n).replace(r"\ ", r"[\s-]+") for n in sorted(names, key=len, reverse=True))
    return re.compile(rf"\b(?:{alts})(?:s|es)?\b", re.I)


def scope_for(attribute: str) -> str:
    return attributes().get(attribute, {}).get("scope", "product")


def unit_for(attribute: str | None) -> str | None:
    if not attribute:
        return None
    return attributes().get(attribute, {}).get("unit")
