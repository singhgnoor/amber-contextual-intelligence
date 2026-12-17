"""Make the synthetic document set for the automatic build demo. Everything here is invented.

    uv run python samples/auto-build/make_samples.py

Writes, next to this script:
- A-301_L3_plan.pdf  the Level 3 plan as a CAD export: rooms, equipment symbols, tags, dimension lines and a title
                     block (1:200 on A3, clear height 4.5 m). Same layout as Amber's sample project (alpha-l3).
- A-301_L3_scan.jpg  the same sheet "printed and scanned": slightly rotated, grey paper, noise. Read with vision.
- 26-24-13_spec.pdf  a short specification section with numbered clauses.
- po_register.csv    ERP export: its own header names, day-first dates, one tag spelt 'SB 2'.
- programme.csv      P6 export, day-first dates.
- equipment_list.csv tag list with types and heights.

Planted on purpose, so the build has something to find:
- UPS-2 is ordered at 500 kVA; the spec asks for at least 750 kVA          -> PO_SPEC_CONFLICT
- CH-2 is promised 15/02/2027; setting the chillers starts 25/01/2027      -> LATE_DELIVERY
- PDU-B1 is drawn but nobody ordered it                                    -> NOT_ORDERED
- PDU-B2 is on the equipment list but not on the drawing                   -> AUTO_TAG_NOT_DRAWN
- the PO writes 'SB 2' for SB-2                                            -> TAG_NORMALISED
- clause 3.1.A (cable tray supports) names no equipment on the project     -> left for a person
"""

from __future__ import annotations

import io
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
MM = 72 / 25.4  # PDF points per millimetre
SCALE = 200  # 1:200
M = 1000 / SCALE * MM  # points per metre on paper
PAGE_W, PAGE_H = 420 * MM, 297 * MM  # A3 landscape
OX, OY = 22 * MM, 22 * MM  # plan origin on the sheet, from the top-left

ROOMS = [  # number, label, (x0, y0, x1, y1) in metres
    ("301", "DATA HALL A", (0, 0, 30, 22)), ("302", "DATA HALL B", (34, 0, 64, 22)),
    ("303", "SPINE CORRIDOR", (30, 0, 34, 22)), ("304", "ELECTRICAL ROOM", (0, 26, 18, 40)),
    ("305", "UPS ROOM", (18, 26, 30, 40)), ("306", "BATTERY ROOM", (34, 26, 46, 40)),
    ("307", "MECHANICAL PLANT", (46, 26, 62, 40)), ("308", "LOADING BAY", (64, 0, 72, 22)),
    ("309", "SERVICE CORRIDOR", (0, 22, 72, 26)), ("310", "RISER", (30, 26, 34, 40)),
    ("311", "HOIST LANDING", (62, 26, 72, 40)),
]
SYMBOL = {"switchboard": (2.4, 0.9), "panelboard": (0.9, 0.3), "transfer_switch": (1.2, 0.8), "ups": (1.8, 1.0),
          "battery": (2.2, 0.9), "chiller": (3.8, 1.6), "crah": (1.8, 0.9), "pdu": (1.0, 0.8), "generator": (6.0, 2.4)}
HEIGHT = {"switchboard": 2.1, "panelboard": 1.2, "transfer_switch": 2.0, "ups": 1.9, "battery": 1.8, "chiller": 2.3,
          "crah": 2.0, "pdu": 1.8, "generator": 2.6}
ITEMS = [  # tag, type, x, y (metres), description
    ("SB-1", "switchboard", 4.0, 30.0, "Main switchboard 4000 A"), ("SB-2", "switchboard", 11.0, 30.0, "Distribution switchboard 3000 A"),
    ("DB-3C", "panelboard", 15.5, 38.5, "Panelboard 400 A"), ("ATS-1", "transfer_switch", 6.0, 37.5, "Automatic transfer switch"),
    ("UPS-1", "ups", 21.0, 33.0, "UPS module 750 kVA"), ("UPS-2", "ups", 27.0, 33.0, "UPS module 750 kVA"),
    ("BAT-1", "battery", 40.0, 33.0, "Battery string"), ("CH-1", "chiller", 50.0, 33.0, "Air-cooled chiller 1500 kW"),
    ("CH-2", "chiller", 57.0, 33.0, "Air-cooled chiller 1500 kW"), ("CRAH-A1", "crah", 2.0, 4.0, "CRAH unit"),
    ("CRAH-A2", "crah", 2.0, 18.0, "CRAH unit"), ("CRAH-B1", "crah", 61.5, 4.0, "CRAH unit"), ("CRAH-B2", "crah", 61.5, 18.0, "CRAH unit"),
    ("PDU-A1", "pdu", 15.0, 11.0, "PDU 300 kVA"), ("PDU-A2", "pdu", 24.0, 11.0, "PDU 300 kVA"), ("PDU-B1", "pdu", 48.0, 11.0, "PDU 300 kVA"),
    ("GEN-1", "generator", 67.0, 35.0, "Standby generator 2500 kVA"),
]


class PDF:
    """Just enough PDF: stroked lines and rectangles, Helvetica text. y measured from the top, like the plan."""

    def __init__(self, width: float, height: float):
        self.w, self.h, self.ops = width, height, ["0 G 0 g"]

    def width(self, w: float) -> None:
        self.ops.append(f"{w:.2f} w")

    def rect(self, x: float, y: float, w: float, h: float) -> None:
        self.ops.append(f"{x:.2f} {self.h - y - h:.2f} {w:.2f} {h:.2f} re S")

    def line(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.ops.append(f"{x0:.2f} {self.h - y0:.2f} m {x1:.2f} {self.h - y1:.2f} l S")

    def text(self, x: float, y: float, size: float, s: str) -> None:  # y is the baseline
        s = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        self.ops.append(f"BT /F1 {size:.1f} Tf {x:.2f} {self.h - y:.2f} Td ({s}) Tj ET")

    def save(self, path: Path) -> None:
        stream = "\n".join(self.ops).encode("latin-1")
        objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {self.w:.2f} {self.h:.2f}] /Contents 4 0 R "
                "/Resources << /Font << /F1 5 0 R >> >> >>".encode(),
                b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
                b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
        out, offsets = bytearray(b"%PDF-1.4\n"), []
        for n, body in enumerate(objs, start=1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
        out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
        path.write_bytes(bytes(out))


def P(x: float, y: float) -> tuple[float, float]:
    return OX + x * M, OY + y * M


def plan_pdf(path: Path) -> None:
    pdf = PDF(PAGE_W, PAGE_H)
    pdf.width(0.4)
    pdf.rect(10 * MM, 10 * MM, PAGE_W - 20 * MM, PAGE_H - 20 * MM)  # sheet border
    pdf.width(1.0)
    for number, label, (x0, y0, x1, y1) in ROOMS:
        (px, py), (qx, qy) = P(x0, y0), P(x1, y1)
        pdf.rect(px, py, qx - px, qy - py)
        size = 7.5 if (x1 - x0) >= 8 else 5.5
        if x1 - x0 < 6:  # narrow rooms: number on one line, name below
            lx, ly = P(x0 + 0.5, y0 + 2.0)
            pdf.text(lx, ly, size, number)
            for k, word in enumerate(label.split()):
                pdf.text(lx, ly + (k + 1) * 1.3 * size, size, word)
        else:
            lx, ly = P(x0 + 1.0, y0 + 2.2) if y1 - y0 > 6 else P(x0 + 18.5, y0 + 2.6)
            pdf.text(lx, ly, size, f"{number} {label}")
    pdf.width(0.6)
    for tag, kind, x, y, _ in ITEMS:
        w, d = SYMBOL[kind]
        (px, py) = P(x - w / 2, y - d / 2)
        pdf.rect(px, py, w * M, d * M)
        pdf.text(px, py - 2.0, 5.5, tag)
    # dimension lines: 72 000 along the bottom, 40 000 up the right-hand side
    pdf.width(0.4)
    (ax, ay), (bx, _) = P(0, 43.5), P(72, 43.5)
    pdf.line(ax, ay, bx, ay)
    for x in (ax, bx):
        pdf.line(x, ay - 4, x, ay + 4)
    pdf.text((ax + bx) / 2 - 12, ay - 3, 7, "72 000")
    (cx, cy), (_, dy) = P(74, 0), P(74, 40)
    pdf.line(cx, cy, cx, dy)
    for y in (cy, dy):
        pdf.line(cx - 4, y, cx + 4, y)
    pdf.text(cx + 3, (cy + dy) / 2 + 2, 7, "40 000")
    # title block
    tx, ty = PAGE_W - 10 * MM - 150 * MM, PAGE_H - 10 * MM - 38 * MM
    pdf.width(0.8)
    pdf.rect(tx, ty, 150 * MM, 38 * MM)
    for k, (size, s) in enumerate([(9, "PROJECT: Project Alpha, Data Hall Level 3"), (8, "DRAWING A-301 rev C"),
                                   (8, "LEVEL 3 GENERAL ARRANGEMENT"), (8, "SCALE 1:200 @ A3"), (8, "CLEAR HEIGHT 4.5 M"),
                                   (6, "SYNTHETIC SAMPLE. All names, tags and dates are invented.")]):
        pdf.text(tx + 4 * MM, ty + 8 * MM + k * 5.4 * MM, size, s)
    pdf.save(path)


SPEC = [
    (11, "SECTION 26 24 13"),
    (10, "SWITCHBOARDS, UPS AND COOLING PLANT (SYNTHETIC SAMPLE)"),
    (9, ""), (9, "PART 2 PRODUCTS"),
    (9, "2.3.A Switchboards shall be rated for a short-circuit current of not less than"),
    (9, "50 kA symmetrical at 480 V."),
    (9, "2.4.B UPS modules shall be rated not less than 750 kVA each."),
    (9, "2.5.C Chillers shall have a net cooling capacity of not less than 1500 kW at"),
    (9, "design conditions."),
    (9, "2.6.A Panelboards shall be rated for not less than 22 kA."),
    (9, ""), (9, "PART 3 EXECUTION"),
    (9, "3.1.A Cable trays shall be supported at intervals not exceeding 1.5 m."),
    (9, "3.4.D A clear working space of not less than 1.2 m shall be provided in front of"),
    (9, "all switchboards and UPS modules."),
    (9, ""), (9, "END OF SECTION"),
]


def spec_pdf(path: Path) -> None:
    pdf = PDF(210 * MM, 297 * MM)
    y = 30 * MM
    for size, line in SPEC:
        if line:
            pdf.text(25 * MM, y, size, line)
        y += size * 1.6
    pdf.save(path)


def scan(pdf_path: Path, out: Path) -> None:
    import pypdfium2 as pdfium
    from PIL import Image, ImageFilter

    doc = pdfium.PdfDocument(pdf_path.read_bytes())
    img = doc[0].render(scale=150 / 72).to_pil().convert("L")  # 150 dpi
    doc.close()
    img = img.rotate(0.35, resample=Image.BICUBIC, expand=False, fillcolor=255)
    rnd = random.Random(301)
    px = img.load()
    for _ in range(img.width * img.height // 60):
        x, y = rnd.randrange(img.width), rnd.randrange(img.height)
        px[x, y] = max(0, px[x, y] - rnd.randrange(30, 90))
    img = img.filter(ImageFilter.GaussianBlur(0.6)).point(lambda v: int(40 + v * 0.8))  # grey paper, softer black
    img.save(out, "JPEG", quality=82)


def csvs() -> None:
    (HERE / "po_register.csv").write_text(
        "PO Number,Line No,Supplier,Make,Model No,Tag No,Quantity,UOM,Delivery Date,Ratings\n"
        "PO-1041,1,Voltline Switchgear (synthetic),Voltline (synthetic),VLX-SB4000-50,SB-1,1,ea,20/01/2027,rated_kA=50;voltage_V=480\n"
        "PO-1042,1,Voltline Switchgear (synthetic),Voltline (synthetic),VLX-SB3000-50,SB 2,1,ea,24/01/2027,rated_kA=50;voltage_V=480\n"
        "PO-1043,1,Voltline Switchgear (synthetic),Voltline (synthetic),VLX-PB400-25,DB-3C,1,ea,25/01/2027,rated_kA=25;voltage_V=480\n"
        "PO-1044,1,Voltline Switchgear (synthetic),Voltline (synthetic),VLX-ATS1600,ATS-1,1,ea,25/01/2027,rated_kA=50\n"
        "PO-1050,1,Aurum Power (synthetic),Aurum (synthetic),APX-750,UPS-1,1,ea,01/02/2027,kVA=750\n"
        "PO-1050,2,Aurum Power (synthetic),Aurum (synthetic),APX-500,UPS-2,1,ea,01/02/2027,kVA=500\n"
        "PO-1051,1,Aurum Power (synthetic),Aurum (synthetic),APB-480-40,BAT-1,1,ea,05/02/2027,\n"
        "PO-1060,1,Coolstream (synthetic),Coolstream (synthetic),CS-AC1500,CH-1,1,ea,18/01/2027,kW=1500\n"
        "PO-1060,2,Coolstream (synthetic),Coolstream (synthetic),CS-AC1500,CH-2,1,ea,15/02/2027,kW=1500\n"
        "PO-1070,1,Breezeline (synthetic),Breezeline (synthetic),BL-CR160,CRAH-A1,1,ea,10/02/2027,\n"
        "PO-1070,2,Breezeline (synthetic),Breezeline (synthetic),BL-CR160,CRAH-A2,1,ea,10/02/2027,\n"
        "PO-1070,3,Breezeline (synthetic),Breezeline (synthetic),BL-CR160,CRAH-B1,1,ea,10/02/2027,\n"
        "PO-1070,4,Breezeline (synthetic),Breezeline (synthetic),BL-CR160,CRAH-B2,1,ea,10/02/2027,\n"
        "PO-1080,1,Gridway (synthetic),Gridway (synthetic),GW-PDU300,PDU-A1,1,ea,12/02/2027,kVA=300\n"
        "PO-1080,2,Gridway (synthetic),Gridway (synthetic),GW-PDU300,PDU-A2,1,ea,12/02/2027,kVA=300\n"
        "PO-1090,1,Dynamo (synthetic),Dynamo (synthetic),DG-2000,GEN-1,1,ea,22/01/2027,kVA=2500;voltage_V=480\n",
        encoding="utf-8")
    (HERE / "programme.csv").write_text(
        "Activity ID,Activity Name,Area,Tags,Start,Finish\n"
        "A-310,Set switchboards,304,SB-1;SB-2,01/02/2027,12/02/2027\n"
        "A-312,Set panelboard and ATS,304,DB-3C;ATS-1,01/02/2027,05/02/2027\n"
        "A-320,Set UPS modules,305,UPS-1;UPS-2,15/02/2027,26/02/2027\n"
        "A-321,Install battery strings,306,BAT-1,20/02/2027,05/03/2027\n"
        "A-330,Set chillers,307,CH-1;CH-2,25/01/2027,05/02/2027\n"
        "A-340,Set CRAH units,301,CRAH-A1;CRAH-A2,15/02/2027,19/02/2027\n"
        "A-350,Set standby generator,311,GEN-1,01/02/2027,03/02/2027\n",
        encoding="utf-8")
    rows = [f"{tag},{desc},{kind},{HEIGHT[kind]}" for tag, kind, _, _, desc in ITEMS]
    rows.append("PDU-B2,PDU 300 kVA,pdu,1.8")
    (HERE / "equipment_list.csv").write_text("Tag No,Description,Type,Height\n" + "\n".join(rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    plan_pdf(HERE / "A-301_L3_plan.pdf")
    spec_pdf(HERE / "26-24-13_spec.pdf")
    scan(HERE / "A-301_L3_plan.pdf", HERE / "A-301_L3_scan.jpg")
    csvs()
    print("Wrote the synthetic sample set to", HERE)
