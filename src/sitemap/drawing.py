"""Read a plan drawing into one neutral sheet: the words printed on it and the line segments drawn on it.

Two readers produce the same `Sheet`, so everything after this (scale, rooms, equipment) is plain code that
doesn't care where the sheet came from:

- `read_vector_pdf`: a CAD-exported PDF already holds every line and every word with exact coordinates.
  pdfplumber reads them. No model, no network, no cost, and the result is exact.
- `read_scan` (in vision.py): a scanned or photographed drawing is only pixels. A vision model lists the
  words and lines it sees, in image pixels. That reading is weaker, so everything built from it is marked
  for a person to check.

Units: a vector sheet is in PDF points (1/72 inch), a scan in image pixels. Origin top-left, y down.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from typing import Literal

Point = tuple[float, float]
Segment = tuple[Point, Point]

# A page with fewer drawn segments than this (one closed outline) is treated as a scan (an image placed in a PDF).
MIN_VECTOR_SEGMENTS = 4


@dataclass
class Word:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def center(self) -> Point:
        return ((self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2)

    @property
    def size(self) -> float:
        return max(self.y1 - self.y0, 1e-6)


@dataclass
class Sheet:
    width: float
    height: float
    units: Literal["pt", "px"]
    source: Literal["vector", "vision"]
    phrases: list[Word] = field(default_factory=list)  # words grouped into the phrases a person would read
    segments: list[Segment] = field(default_factory=list)
    page: int = 1
    note: str = ""


class DrawingError(ValueError):
    """The drawing can't be read at all. The message says what to do instead."""


def group_phrases(words: list[Word]) -> list[Word]:
    """Join words on the same baseline into phrases when the gap between them is a normal word space.
    '301 DATA HALL A' stays one phrase; '...HALL A' and '303' further along the line stay apart."""
    rows: list[list[Word]] = []
    for w in sorted(words, key=lambda w: w.center[1]):
        def fits(row: list[Word]) -> bool:
            cy = sum(x.center[1] for x in row) / len(row)
            size = sorted(x.size for x in row)[len(row) // 2]
            return abs(cy - w.center[1]) < 0.45 * max(size, w.size) and 0.6 < size / w.size < 1.65
        row = next((r for r in rows if fits(r)), None)
        if row is None:
            rows.append([w])
        else:
            row.append(w)
    out: list[Word] = []
    for row in rows:
        current: Word | None = None
        for w in sorted(row, key=lambda w: w.x0):
            if current and -0.25 * w.size <= w.x0 - current.x1 < 0.6 * max(w.size, current.size):
                current = Word(f"{current.text} {w.text}", current.x0, min(current.y0, w.y0), w.x1, max(current.y1, w.y1))
            else:
                if current:
                    out.append(current)
                current = Word(w.text, w.x0, w.y0, w.x1, w.y1)
        if current:
            out.append(current)
    return out


def _segments_of(obj: dict) -> list[Segment]:
    pts = obj.get("pts") or []
    pts = [(float(x), float(y)) for x, y in pts]
    if obj.get("object_type") == "rect":
        x0, y0, x1, y1 = obj["x0"], obj["top"], obj["x1"], obj["bottom"]
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    elif obj.get("object_type") == "curve" and obj.get("closed", False) and pts and pts[0] != pts[-1]:
        pts = [*pts, pts[0]]
    return [(a, b) for a, b in zip(pts, pts[1:]) if a != b]


def is_pdf(data: bytes) -> bool:
    return data[:5] == b"%PDF-"


def read_vector_pdf(data: bytes, page_number: int = 1) -> Sheet | None:
    """The sheet of a CAD-exported PDF page, or None if the page is a scan (an image with hardly any lines)."""
    import pdfplumber

    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except Exception as exc:  # pdfminer raises many types for a broken file
        raise DrawingError(f"The drawing PDF can't be opened ({type(exc).__name__}). Export it from CAD again.") from None
    with pdf:
        if not 1 <= page_number <= len(pdf.pages):
            raise DrawingError(f"The drawing has {len(pdf.pages)} page(s); page {page_number} doesn't exist.")
        page = pdf.pages[page_number - 1]
        segments: list[Segment] = []
        for obj in [*page.rects, *page.lines, *page.curves]:
            segments.extend(_segments_of(obj))
        if len(segments) < MIN_VECTOR_SEGMENTS:
            return None
        words = [Word(w["text"], float(w["x0"]), float(w["top"]), float(w["x1"]), float(w["bottom"]))
                 for w in page.extract_words(keep_blank_chars=False, use_text_flow=False)]
        return Sheet(width=float(page.width), height=float(page.height), units="pt", source="vector",
                     phrases=group_phrases(words), segments=segments, page=page_number,
                     note=f"{len(segments)} drawn segments and {len(words)} words read from the PDF")


def render_png(data: bytes, page_number: int = 1, long_side_px: int = 2400) -> tuple[bytes, tuple[int, int]]:
    """The drawing as a PNG (a PDF page rendered, or an image re-encoded), for the underlay and for vision."""
    from PIL import Image

    if is_pdf(data):
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(data)
        try:
            page = doc[page_number - 1]
            w, h = page.get_size()
            image = page.render(scale=long_side_px / max(w, h)).to_pil()
        finally:
            doc.close()
    else:
        try:
            image = Image.open(io.BytesIO(data))
            image.load()
        except Exception:
            raise DrawingError("The drawing image can't be opened. Use a PDF, PNG or JPG.") from None
        if max(image.size) > long_side_px:
            image.thumbnail((long_side_px, long_side_px))
    image = image.convert("RGB")
    buf = io.BytesIO()
    image.save(buf, "PNG", optimize=True)
    return buf.getvalue(), image.size


# ---------------------------------------------------------------- what the printed words say


SCALE_RE = re.compile(r"(?<![\d.])1\s*:\s*(\d{1,4})(?![\d.])")
DRAWING_REF_RE = re.compile(r"\b([A-Z]{1,3}-?\d{2,4}[A-Z]?)\s+REV(?:ISION)?\.?\s*([A-Z0-9]{1,3})\b", re.I)
LEVEL_RE = re.compile(r"\bLEVEL\s+(\d{1,2}|[A-Z]{1,2}\d?)\b", re.I)
HEIGHT_RE = re.compile(r"\b(?:CLEAR|FLOOR[- ]TO[- ]FLOOR|STOREY|CEILING)\s+HEIGHT\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(MM|M)\b", re.I)
# '10 000', '10,000', '12000' (millimetres, as dimensions are printed) or '10 m' / '10.0 m'. A bare number of up
# to four digits ('303', '4500') is read as a room number, never a dimension: a 4500 mm dimension has to be printed
# '4 500' or '4.5 m' to be read.
DIMENSION_RE = re.compile(r"^(?:(\d{1,3}(?:[ ,]\d{3})+|\d{5,6})|(\d+(?:\.\d+)?)\s*m)$", re.I)
PROJECT_RE = re.compile(r"\bPROJECT\s*[:\-]\s*(.+)$", re.I)


def dimension_metres(text: str) -> float | None:
    m = DIMENSION_RE.match(text.strip())
    if not m:
        return None
    if m.group(1):
        value = float(re.sub(r"[ ,]", "", m.group(1))) / 1000
        return value if value >= 0.1 else None
    return float(m.group(2))
