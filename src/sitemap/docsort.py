"""Sort what a site manager drops in, without asking them to label anything.

- `classify`: which kind each file is. A PDF with drawn lines (or a scan) is the drawing; a PDF that is mostly
  text is a specification; a CSV is the PO register, programme or equipment list by its headers (the same fixed
  header table the setup page uses); a JSON list is spec clauses. A file we can't place is reported, not guessed.
- `infer_date_format`: the date layout is read off the files only when the dates themselves prove it ('24/02/2027'
  can only be day-first). When every date fits two layouts (03/04/2027), the build stops and asks.
- `read_spec_pdf`: numbered clauses out of a specification PDF, and the requirements a clause states in a fixed
  phrasing ('not less than 50 kA'). Plain code. A clause with a number we can't read as a requirement is listed for
  a person; it never becomes a guessed requirement.
"""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from typing import Any

from .drawing import MIN_VECTOR_SEGMENTS, _segments_of, is_pdf
from .setup import DATE_COLUMNS, DATE_FORMATS, REQUIRED_COLUMNS, map_columns

IMAGE_EXT = (".png", ".jpg", ".jpeg")


def _pdf_profile(data: bytes) -> dict[str, int]:
    import pdfplumber

    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            first = pdf.pages[0]
            text = "".join((p.extract_text() or "") for p in pdf.pages[:3])
            segments = sum(len(_segments_of(o)) for o in [*first.rects, *first.lines, *first.curves])
            return {"pages": len(pdf.pages), "chars": len(text), "segments": segments,
                    "images": len(first.images), "landscape": int(first.width > first.height)}
    except Exception:
        return {"pages": 0, "chars": 0, "segments": 0, "images": 0, "landscape": 0}


def classify(filename: str, data: bytes) -> tuple[str | None, str]:
    """(kind or None, why). Kinds: drawing, spec_pdf, po, schedule, equipment, spec."""
    name = filename.lower()
    if name.endswith(IMAGE_EXT):
        return "drawing", "an image: read as a scanned drawing"
    if name.endswith(".pdf") or is_pdf(data):
        prof = _pdf_profile(data)
        if not prof["pages"]:
            return None, "a PDF that can't be opened"
        if prof["chars"] >= 400 and not prof["landscape"] and prof["chars"] > 20 * prof["segments"]:
            return "spec_pdf", f"a {prof['pages']}-page text PDF: a specification"
        if prof["segments"] >= MIN_VECTOR_SEGMENTS:
            return "drawing", f"a PDF with {prof['segments']} drawn line segments on page 1: the plan drawing"
        if prof["images"]:
            return "drawing", "a PDF holding a scanned image: read as a scanned drawing"
        return None, "a PDF with neither drawn lines nor much text"
    if name.endswith(".csv"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return None, "a CSV that isn't UTF-8 (in Excel use Save As > CSV UTF-8)"
        headers = [h.strip() for h in next(csv.reader(io.StringIO(text)), []) if h.strip()]
        fits = []
        for kind in ("po", "schedule", "equipment"):
            mapping, missing = map_columns(kind, headers)
            if not missing:
                matched = len(set(mapping.values()) | ({h for h in headers} & set(REQUIRED_COLUMNS[kind])))
                fits.append((matched + (10 if kind != "equipment" else 0), kind))
        if not fits:
            return None, f"a CSV whose headers ({', '.join(headers[:6])}) match no PO register, programme or equipment list"
        kind = max(fits)[1]
        return kind, {"po": "a PO register (has PO number, line and tag columns)",
                      "schedule": "a programme (has activity, start and finish columns)",
                      "equipment": "an equipment list (has a tag column)"}[kind]
    if name.endswith(".json"):
        try:
            items = json.loads(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError):
            return None, "a JSON file that doesn't parse"
        if isinstance(items, list) and items and all(isinstance(i, dict) and "text" in i for i in items):
            return "spec", f"{len(items)} spec clauses"
        return None, "a JSON file that isn't a list of spec clauses"
    return None, "a file type the build doesn't read (use PDF, PNG, JPG, CSV or JSON)"


# ---------------------------------------------------------------- dates


def _date_cells(tables: list[tuple[str, bytes, str]]) -> list[str]:
    cells: list[str] = []
    for kind, data, filename in tables:
        if kind not in DATE_COLUMNS:
            continue
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        headers = [h.strip() for h in reader.fieldnames or []]
        mapping, _ = map_columns(kind, headers)
        back = {c: h for h, c in mapping.items()} | {h: h for h in headers if h not in mapping}
        for row in reader:
            row = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
            for col in DATE_COLUMNS[kind]:
                if (v := row.get(back.get(col, ""), "")):
                    cells.append(v)
    return cells


def infer_date_format(tables: list[tuple[str, bytes, str]]) -> dict[str, Any]:
    """{"format": key or None, "reason": str, "ambiguous": [keys] (when the build must ask)}."""
    cells = _date_cells(tables)
    if not cells:
        return {"format": "iso", "reason": "no dates in the files", "ambiguous": []}
    fits = []
    for key, fmt in DATE_FORMATS.items():
        try:
            parsed = [datetime.strptime(c, fmt).date() if fmt else datetime.fromisoformat(c).date() for c in cells]
        except ValueError:
            continue
        fits.append((key, parsed))
    if not fits:
        return {"format": None, "reason": f"dates such as '{cells[0]}' match none of the known layouts", "ambiguous": list(DATE_FORMATS)}
    if len(fits) == 1 or all(p == fits[0][1] for _, p in fits):
        key = fits[0][0]
        proof = next((c for c in cells if any(_fails(c, other) for other in DATE_FORMATS if other != key)), cells[0])
        return {"format": key, "reason": f"'{proof}' can only be read as {key}" if len(fits) == 1 else "every date reads the same either way",
                "ambiguous": []}
    return {"format": None, "ambiguous": [k for k, _ in fits],
            "reason": f"all {len(cells)} dates fit {' and '.join(k for k, _ in fits)} (e.g. '{cells[0]}')"}


def _fails(cell: str, key: str) -> bool:
    fmt = DATE_FORMATS[key]
    try:
        datetime.strptime(cell, fmt) if fmt else datetime.fromisoformat(cell)
        return False
    except ValueError:
        return True


# ---------------------------------------------------------------- specification PDFs

SECTION_RE = re.compile(r"^SECTION\s+(\d{2}\s?\d{2}\s?\d{2})\b", re.I | re.M)
CLAUSE_RE = re.compile(r"^(\d+\.\d+(?:\.[A-Z0-9]+)*)\s+(.+)$")
NUMBER_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(kVA|kA|kW|V|mm|m)\b")
OPS = [("gte", r"not less than|no less than|at least|a minimum of|minimum"), ("lte", r"not more than|no more than|not exceed|at most|a maximum of|maximum")]
ATTRIBUTE = {"kA": ("rated_kA", "product"), "kVA": ("kVA", "product"), "kW": ("kW", "product"), "V": ("voltage_V", "product")}


def _requirements(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    reqs, unread = [], []
    for m in NUMBER_UNIT_RE.finditer(text):
        value, unit = float(m.group(1)), m.group(2)
        before = text[max(0, m.start() - 40):m.start()].lower()
        op = next((o for o, pat in OPS if re.search(rf"(?:{pat})\s*$", before.strip())), None)
        if op is None and re.search(r"(?:shall be|rated|rated at|rated for|of|\bat)\s*$", before.strip()):
            op = "eq"
        if unit in ("m", "mm") and re.search(r"clear|working space", text, re.I):
            attr, scope = "front_clearance_m", "installation"
            value = value / 1000 if unit == "mm" else value
            unit = "m"
        elif unit in ATTRIBUTE:
            attr, scope = ATTRIBUTE[unit]
        else:
            attr = None
        if op is None or attr is None:
            unread.append(m.group(0))
            continue
        reqs.append({"attribute": attr, "op": op, "value": int(value) if value.is_integer() else value, "unit": unit, "scope": scope,
                     "quote": text[max(0, m.start() - 40):m.end()].strip()})
    return reqs, unread


def read_spec_pdf(data: bytes, filename: str, known_tags: dict[str, dict[str, str]], categories: set[str]) -> dict[str, Any]:
    """{"clauses": [...spec_clauses.json shape...], "unread": [{"clause", "text", "why"}]}"""
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = [(n, p.extract_text() or "") for n, p in enumerate(pdf.pages, start=1)]
    full = "\n".join(t for _, t in pages)
    section = (m.group(1) if (m := SECTION_RE.search(full)) else "").replace(" ", "")
    section = f"{section[:2]} {section[2:4]} {section[4:]}" if len(section) == 6 else ""
    title_line = next((ln.strip() for ln in full.splitlines() if ln.strip() and not SECTION_RE.match(ln.strip())), "")
    clauses: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for page, text in pages:
        for raw in text.splitlines():
            line = raw.strip()
            if not line or SECTION_RE.match(line):
                continue
            if m := CLAUSE_RE.match(line):
                current = {"number": m.group(1), "text": m.group(2).strip(), "page": page}
                clauses.append(current)
            elif current and not re.match(r"^(PART|END OF SECTION)\b", line, re.I):
                current["text"] += " " + line
    out, unread = [], []
    for c in clauses:
        text = re.sub(r"\s+", " ", c["text"]).strip()
        if "shall" not in text.lower():
            continue
        cid = f"{section} §{c['number']}" if section else c["number"]
        reqs, missed = _requirements(text)
        tags = [info["tag"] for key, info in known_tags.items() if re.search(rf"(?<![A-Z0-9]){re.escape(info['tag'])}(?![A-Z0-9])", text, re.I)]
        cats = sorted(cat for cat in categories if cat and re.search(rf"\b{re.escape(cat)}s?\b", text, re.I))
        if missed:
            unread.append({"clause": cid, "text": text, "why": f"couldn't read {', '.join(missed)} as a requirement"})
        if not reqs:
            continue
        if not tags and not cats:
            unread.append({"clause": cid, "text": text, "why": "it doesn't name a tag or an equipment type on this project"})
            continue
        out.append({"id": cid, "title": title_line[:80], "text": text,
                    "applies_to": {"tags": tags, "categories": cats},
                    "requirements": [{k: r[k] for k in ("attribute", "op", "value", "unit", "scope")} for r in reqs],
                    "source": {"doc": filename, "page": c["page"], "read_by": "plain-code clause reader"}})
    return {"clauses": out, "unread": unread, "section": section}
