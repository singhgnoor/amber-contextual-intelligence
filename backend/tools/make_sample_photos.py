"""Render sample nameplate and delivery-note images for the demo and tests.

These are RENDERED images, clearly synthetic, made so the photo pipeline can be demonstrated before the
team adds real photos (equipment nameplates around campus, no people in frame). Real photos go in the
same folder with an entry in photos.yaml. Requires Pillow (dev dependency).

    uv run --group dev python tools/make_sample_photos.py            # renders the images that are missing
    uv run --group dev python tools/make_sample_photos.py --force    # re-renders all of them

Existing images are left alone by default: the recorded model responses in replay/ are keyed by the image bytes, and
a font that differs between machines would change them. np-db3c-*, np-crah-blurred and np-gen1-laydown are used by the site eval
(eval/site_cases.yaml) only; they are not in photos.yaml, so the demo seed doesn't load them.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

BACKEND = Path(__file__).resolve().parents[1]
OUT = BACKEND / "projects" / "alpha-l3" / "photos"


def font(size: int, bold: bool = False):
    for name in (["DejaVuSans-Bold.ttf"] if bold else ["DejaVuSans.ttf"]) + ["LiberationSans-Regular.ttf"]:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def nameplate(path: Path, maker: str, lines: list[tuple[str, str]], seed: int, tilt: float = 2.5, blur: float = 0.6) -> None:
    rnd = random.Random(seed)
    W, H = 1100, 700
    img = Image.new("RGB", (W, H), (rnd.randint(70, 90), rnd.randint(75, 95), rnd.randint(80, 100)))
    plate = Image.new("RGB", (860, 520), (198, 200, 196))
    d = ImageDraw.Draw(plate)
    d.rectangle([6, 6, 853, 513], outline=(60, 60, 60), width=4)
    d.text((40, 30), maker, fill=(20, 20, 20), font=font(46, True))
    d.text((40, 92), "SAMPLE RENDER - NOT A REAL PRODUCT", fill=(120, 40, 40), font=font(20))
    y = 150
    for k, v in lines:
        d.text((40, y), k, fill=(40, 40, 40), font=font(30))
        d.text((360, y), v, fill=(10, 10, 10), font=font(34, True))
        y += 58
    for _ in range(4):
        cx, cy = rnd.choice([(20, 20), (840, 20), (20, 500), (840, 500)])
        d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], fill=(120, 120, 120))
    plate = plate.rotate(tilt, expand=True, fillcolor=img.getpixel((0, 0)))
    img.paste(plate, ((W - plate.width) // 2, (H - plate.height) // 2))
    glare = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glare).ellipse([rnd.randint(500, 800), 80, rnd.randint(850, 1050), 300], fill=60)
    img = Image.composite(Image.new("RGB", (W, H), (255, 255, 255)), img, glare.filter(ImageFilter.GaussianBlur(60)))
    img.filter(ImageFilter.GaussianBlur(blur)).save(path, quality=88)


def delivery_note(path: Path, seed: int) -> None:
    rnd = random.Random(seed)
    W, H = 1000, 1300
    img = Image.new("RGB", (W, H), (244, 241, 230))
    d = ImageDraw.Draw(img)
    d.text((60, 50), "GRIDWAY ELECTRICALS (synthetic)", fill=(30, 30, 90), font=font(40, True))
    d.text((60, 105), "SAMPLE RENDER - NOT A REAL DOCUMENT", fill=(120, 40, 40), font=font(20))
    d.text((60, 170), "DELIVERY NOTE  DN-7734", fill=(20, 20, 20), font=font(36, True))
    d.text((60, 230), "PO: PO-1080        Date: 2027-01-27", fill=(20, 20, 20), font=font(30))
    d.text((60, 280), "Deliver to: Project Alpha L3, Loading Bay", fill=(20, 20, 20), font=font(28))
    d.line([60, 340, 940, 340], fill=(0, 0, 0), width=3)
    d.text((60, 360), "Item      Model         Description         Qty", fill=(0, 0, 0), font=font(28, True))
    d.line([60, 405, 940, 405], fill=(0, 0, 0), width=2)
    d.text((60, 425), "1         GW-PDU300     PDU 300 kVA          2", fill=(0, 0, 0), font=font(28))
    d.text((60, 520), "Received by (role): STORES_LEAD", fill=(20, 20, 20), font=font(26))
    d.text((60, 570), "Signature: ________", fill=(20, 20, 20), font=font(26))
    img = img.rotate(rnd.uniform(-2, 2), expand=False, fillcolor=(200, 200, 200))
    img.filter(ImageFilter.GaussianBlur(0.5)).save(path, quality=88)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    force = "--force" in sys.argv[1:]

    def make(name: str, render, *args, **kw) -> None:
        if force or not (OUT / name).exists():
            render(OUT / name, *args, **kw)

    make("np-crah-a1-wrong-model.jpg", nameplate, "BREEZELINE (synthetic)",
         [("MODEL", "BL-CR120"), ("COOLING", "120 kW"), ("SUPPLY", "415 V 3PH 50 Hz"), ("SERIAL", "BZ-7781-A")], 1)
    make("np-sb2-35ka.jpg", nameplate, "VOLTLINE (synthetic)",
         [("TYPE", "VLX-SB3000-35"), ("RATED", "3000 A  480 V"), ("SCCR", "35 kA"), ("SERIAL", "VL-22190")], 2, tilt=-3)
    make("np-ch1-correct.jpg", nameplate, "COOLSTREAM (synthetic)",
         [("MODEL", "CS-AC1500"), ("COOLING", "1500 kW"), ("REFRIG.", "R-1234ze"), ("SERIAL", "CS-0042")], 3)
    make("dn-7734-pdu-short.jpg", delivery_note, 4)
    # site eval only: the panel DB-3C (its drawn spot is in 304; a move to corridor 303 is being decided) and a photo
    # too blurred to read
    make("np-db3c-correct.jpg", nameplate, "VOLTLINE (synthetic)",
         [("MODEL", "VLX-PB400-25"), ("RATED", "400 A  480 V"), ("SCCR", "25 kA"), ("SERIAL", "VL-31877")], 5, tilt=1.5)
    make("np-crah-blurred.jpg", nameplate, "BREEZELINE (synthetic)",
         [("MODEL", "BL-CR160"), ("COOLING", "160 kW"), ("SUPPLY", "415 V 3PH 50 Hz"), ("SERIAL", "BZ-7790-C")], 6, blur=14)
    # site eval only: the standby generator GEN-1, delivered and photographed in the Loading Bay (the organisers' own
    # example: a delivered generator matched to its order line, its laydown area and the work that needs it)
    make("np-gen1-laydown.jpg", nameplate, "DYNAMO (synthetic)",
         [("MODEL", "DG-2000"), ("RATED", "2500 kVA  480 V"), ("PRIME", "2000 kW"), ("SERIAL", "DY-5521")], 7, tilt=-2)
    # Judge Pack (eval/judge_cases.yaml): new renders the demo never used, with their own seeds and layouts, so a
    # judge can see how the pipeline does on inputs it wasn't tuned on. Expected outcomes come from the records.
    judge = OUT / "judge"
    judge.mkdir(exist_ok=True)

    def make_judge(name: str, *args, **kw) -> None:
        if force or not (judge / name).exists():
            nameplate(judge / name, *args, **kw)

    make_judge("np-ups1-correct.jpg", "AURUM POWER (synthetic)",
               [("MODEL", "APX-750"), ("OUTPUT", "750 kVA"), ("INPUT", "415 V 3PH"), ("SERIAL", "AU-60311")], 11, tilt=-1.5)
    make_judge("np-crah-b1-120kw.jpg", "BREEZELINE (synthetic)",
               [("MODEL", "BL-CR120"), ("COOLING", "120 kW"), ("SUPPLY", "415 V 3PH 50 Hz"), ("SERIAL", "BZ-8104-B")], 12, tilt=3.5)
    make_judge("np-pdu-in-battery-room.jpg", "GRIDWAY (synthetic)",
               [("MODEL", "GW-PDU300"), ("RATED", "300 kVA"), ("OUTPUT", "415/240 V"), ("SERIAL", "GW-11873")], 13, tilt=-2.5)
    print("\n".join(str(p.relative_to(BACKEND)) for p in sorted(OUT.rglob("*.jpg"))))


if __name__ == "__main__":
    main()
