"""The automatic build's review notes, read back as map flags. Kept apart from autobuild.py so the compiler and
store (which the Site Memory backend also imports) never load the PDF and geometry libraries just to read them."""

from __future__ import annotations

import json
from pathlib import Path

from .models import Citation, Flag

REPORT = "autobuild.json"


def review_flags(root: Path) -> list[Flag]:
    """The automatic build's review notes as map flags (store.py adds them to every version)."""
    path = Path(root) / REPORT
    if not path.is_file():
        return []
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return []
    doc = report.get("drawing_file") or "drawing"
    out = []
    for r in report.get("review", []):
        out.append(Flag(code=r["code"], severity=r["severity"], subject=r["subject"], message=r["message"],
                        citations=[Citation(source_type="drawing", doc=doc, locator=r.get("where") or "page 1",
                                            excerpt=r.get("subject") or r["code"])]))
    return out
