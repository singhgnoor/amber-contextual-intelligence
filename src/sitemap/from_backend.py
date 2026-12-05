"""Build `projects/alpha-l3` from the Site Memory backend's own sample project.

The backend (`backend/projects/alpha-l3`) is the single source of truth for the demo site. This script
rewrites its files into the layout the Ideal-map compiler reads, so both apps show the same rooms, tags,
positions, models and spec clauses. Re-run it whenever the backend sample changes:

    uv run sitemap-import            # writes projects/alpha-l3/

Only renames and reshapes; it never invents a fact. Geometry placeholders live in
`geometry_defaults.json` and are disclosed as such.
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "backend" / "projects" / "alpha-l3"
OUT = REPO / "projects" / "alpha-l3"

# Display placeholders by element type (metres). Synthetic, like the rest of the sample.
GEOMETRY = {
    "switchboard": ([2.4, 0.9], 2.1),
    "panelboard": ([0.9, 0.3], 1.8),
    "transfer_switch": ([1.2, 0.9], 2.0),
    "ups": ([1.8, 1.0], 1.9),
    "battery": ([2.2, 0.9], 1.8),
    "chiller": ([3.8, 1.6], 2.3),
    "crah": ([1.8, 0.9], 2.0),
    "pdu": ([1.0, 0.8], 1.8),
    "generator": ([6.0, 2.4], 2.6),  # containerised 2.5 MVA set, fits the 10 m x 14 m terrace (311)
}


def _plan() -> dict:
    """Read the `plan:` block of project.yaml without needing PyYAML (flat `key: value` lines only)."""
    plan, inside = {}, False
    for line in (SRC / "project.yaml").read_text(encoding="utf-8").splitlines():
        if line.startswith("plan:"):
            inside = True
            continue
        if inside:
            if not line.startswith("  "):
                break
            key, _, value = line.strip().partition(":")
            plan[key] = value.strip()
    return plan


def _rows(name: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO((SRC / name).read_text(encoding="utf-8-sig"))))


def _write_csv(name: str, fields: list[str], rows: list[dict]) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    (OUT / name).write_text(buf.getvalue(), encoding="utf-8", newline="\n")


def _clause_texts() -> dict[str, tuple[str, str]]:
    """locator ('26 24 13 §2.3.C') -> (article title, clause text), parsed from the spec markdown."""
    out: dict[str, tuple[str, str]] = {}
    for path in sorted((SRC / "docs" / "specs").glob("*.md")):
        lines = path.read_text(encoding="utf-8").splitlines()
        m = re.match(r"# SECTION (\d\d \d\d \d\d)", lines[0])
        if not m:
            continue
        section, article, title, letter, buf = m.group(1), None, "", None, []

        def flush():
            if article and letter and buf:
                out[f"{section} §{article}.{letter}"] = (title, " ".join(s.strip() for s in buf))

        for line in lines[1:]:
            if h := re.match(r"### (\d+\.\d+) (.+)", line):
                flush()
                article, title, letter, buf = h.group(1), h.group(2).title(), None, []
            elif c := re.match(r"([A-Z])\. (.+)", line):
                flush()
                letter, buf = c.group(1), [c.group(2)]
            elif line.startswith("#") or line.strip().upper().startswith("END OF SECTION"):
                flush()
                letter, buf = None, []
            elif letter and line.strip():
                buf.append(line)
        flush()
    return out


def build() -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    plan = _plan()
    zones = json.loads((SRC / "zones.json").read_text(encoding="utf-8"))
    elements = _rows("elements.csv")
    orders = _rows("order_lines.csv")
    order_desc = {o["tag"]: o["description"] for o in orders if o["tag"]}

    # Zone ids are the backend's room codes ("304"), so a backend target_zone_id maps by its code.
    (OUT / "zones.json").write_text(json.dumps([
        {"id": z["code"], "name": z["name"], "kind": z["kind"], "marker_id": z.get("marker_id"),
         "drawing_ref": f"{plan['sheet']} rev {plan['revision']}", "polygon": z["polygon"]}
        for z in zones], indent=2) + "\n", encoding="utf-8", newline="\n")

    _write_csv("equipment_schedule.csv", ["tag", "description", "category", "zone_id", "x_m", "y_m", "drawing_ref"], [
        {"tag": e["tag"], "description": order_desc.get(e["tag"]) or e["aliases"].split("|")[0].capitalize(),
         "category": e["type"], "zone_id": e["zone"], "x_m": e["x_m"], "y_m": e["y_m"], "drawing_ref": e["drawing_ref"]}
        for e in elements])

    _write_csv("po_lines.csv", ["po_id", "line", "tag", "vendor", "manufacturer", "model", "description", "qty", "unit",
                                "promised_date", "attributes"], [
        {"po_id": o["po_number"], "line": o["line_no"], "tag": o["tag"], "vendor": o["vendor"],
         "manufacturer": o["manufacturer"], "model": o["model_no"], "description": o["description"], "qty": o["qty"],
         "unit": o["unit"], "promised_date": o["promised_date"], "attributes": o["attributes"]}
        # PO lines without a tag (bulk conduit, cable) are site materials, not plan items.
        for o in orders if o["tag"]])

    _write_csv("schedule.csv", ["activity_id", "name", "zone_id", "tags", "start", "finish"], [
        {"activity_id": s["code"], "name": s["name"], "zone_id": s["zone"], "tags": s["tags"], "start": s["start"],
         "finish": s["finish"]} for s in _rows("schedule.csv")])

    texts = _clause_texts()
    rules = json.loads((SRC / "spec_rules.json").read_text(encoding="utf-8"))
    clauses = []
    for c in rules["clauses"]:
        if not c["rules"]:
            continue
        title, text = texts.get(c["locator"], ("", "; ".join(r["quote"] for r in c["rules"])))
        clauses.append({
            "id": c["locator"], "title": title, "text": text,
            "applies_to": {"tags": sorted({t for r in c["rules"] for t in r["applies_tags"]}),
                           "categories": sorted({t for r in c["rules"] for t in r["applies_types"]})},
            # Clearances are checked on site, not on the purchase order.
            "requirements": [{"attribute": r["attribute"], "op": r["op"], "value": r["value"], "unit": r["unit"],
                              "scope": "installation" if r["attribute"].endswith("clearance_m") else "product"}
                             for r in c["rules"]],
        })
    (OUT / "spec_clauses.json").write_text(json.dumps(clauses, indent=2, ensure_ascii=False) + "\n",
                                           encoding="utf-8", newline="\n")

    (OUT / "geometry_defaults.json").write_text(json.dumps([
        {"id": k, "note": "Synthetic display placeholder.",
         "dimensions": {"footprint_m": fp, "height_m": h, "rotation_deg": 0}} for k, (fp, h) in GEOMETRY.items()],
        indent=2) + "\n", encoding="utf-8", newline="\n")

    (OUT / "project.json").write_text(json.dumps({
        "id": "alpha-l3",
        "name": "Project Alpha, Data Hall Level 3",
        "synthetic": True,
        "note": "Generated from backend/projects/alpha-l3 by `uv run sitemap-import`; do not edit by hand. "
                "Every vendor, model number, tag and date is invented (see backend/projects/alpha-l3/PROVENANCE.md).",
        "plan": {"level": plan["level"], "width_m": float(plan["width_m"]), "height_m": float(plan["height_m"]),
                 "drawing_ref": f"{plan['sheet']} rev {plan['revision']}", "floor_height_m": 4.5, "elevation_m": 0},
        "geometry_note": "Synthetic wall-height placeholder for the demo. Elevation is relative to the local plan datum.",
        # Site Memory project whose approved decisions become amendments on this map.
        "site_memory_project": "alpha-l3",
        "files": {"zones": "zones.json", "equipment_schedule": "equipment_schedule.csv", "spec": "spec_clauses.json",
                  "po": "po_lines.csv", "schedule": "schedule.csv"},
    }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return OUT


def main() -> None:
    print(f"Wrote {build()}")


if __name__ == "__main__":
    main()
