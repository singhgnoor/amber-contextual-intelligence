"""Render sample nameplate and delivery-note images for the demo and tests.

These are RENDERED images, clearly synthetic, made so the photo pipeline can be demonstrated before the
team adds real photos (equipment nameplates around campus, no people in frame). Real photos go in the
same folder with an entry in photos.yaml. Requires Pillow (dev dependency).

    uv run --group dev python tools/make_sample_photos.py
"""

from __future__ import annotations

import random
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
    nameplate(OUT / "np-crah-a1-wrong-model.jpg", "BREEZELINE (synthetic)",
              [("MODEL", "BL-CR120"), ("COOLING", "120 kW"), ("SUPPLY", "415 V 3PH 50 Hz"), ("SERIAL", "BZ-7781-A")], 1)
    nameplate(OUT / "np-sb2-35ka.jpg", "VOLTLINE (synthetic)",
              [("TYPE", "VLX-SB3000-35"), ("RATED", "3000 A  480 V"), ("SCCR", "35 kA"), ("SERIAL", "VL-22190")], 2, tilt=-3)
    nameplate(OUT / "np-ch1-correct.jpg", "COOLSTREAM (synthetic)",
              [("MODEL", "CS-AC1500"), ("COOLING", "1500 kW"), ("REFRIG.", "R-1234ze"), ("SERIAL", "CS-0042")], 3)
    delivery_note(OUT / "dn-7734-pdu-short.jpg", 4)
    print("\n".join(str(p.relative_to(BACKEND)) for p in sorted(OUT.glob("*.jpg"))))


if __name__ == "__main__":
    main()
