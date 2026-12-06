"""Render the keyframes for the site watch eval (eval/watch_cases.yaml): synthetic CCTV stills, one per frame a case
lists, in six rooms of Project Alpha L3. Each frame gets a CCTV look (barrel vignette, slight blur, sensor noise,
muted colour) and the camera/time stamp, and is marked "SAMPLE RENDER". People are plain silhouettes.

    uv run --group dev python tools/make_watch_eval.py            # renders the frames that are missing
    uv run --group dev python tools/make_watch_eval.py --force    # re-renders all of them

Existing frames are left alone by default: recorded model readings in replay/ are keyed by the image bytes.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

import yaml
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

sys.path.insert(0, str(Path(__file__).parent))
from make_cctv_demo import H, W, font, osd, person  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]
OUT = BACKEND / "eval" / "watch_frames"
CASES = BACKEND / "eval" / "watch_cases.yaml"
CAMERAS = {"303": "CAM-L3-303", "304": "CAM-L3-304", "305": "CAM-L3-305", "306": "CAM-L3-306", "308": "CAM-L3-308"}


# ------------------------------------------------------------------ rooms

def corridor(d: ImageDraw.ImageDraw) -> None:
    vx, vy = W // 2, 200
    d.rectangle([0, 0, W, H], fill=(168, 170, 172))
    d.polygon([(0, H), (W, H), (vx + 70, vy + 60), (vx - 70, vy + 60)], fill=(120, 122, 118))
    d.polygon([(0, 30), (vx - 70, vy - 40), (vx - 70, vy + 60), (0, H)], fill=(196, 196, 190))
    d.polygon([(W, 30), (vx + 70, vy - 40), (vx + 70, vy + 60), (W, H)], fill=(188, 188, 182))
    d.rectangle([vx - 70, vy - 40, vx + 70, vy + 60], fill=(150, 152, 150))
    d.rectangle([vx - 30, vy - 25, vx + 30, vy + 60], fill=(90, 95, 100))
    d.rectangle([vx - 28, vy - 40, vx + 28, vy - 28], fill=(20, 150, 60))
    d.text((vx - 20, vy - 40), "EXIT", font=font(11, True), fill=(255, 255, 255))
    for k in range(3):
        y = 60 + k * 45
        d.rectangle([vx - 40 + k * 8, y, vx + 40 - k * 8, y + 8], fill=(250, 250, 235))
    d.line([(vx - 55, vy + 60), (W * 0.30, H)], fill=(220, 200, 40), width=4)
    d.line([(vx + 55, vy + 60), (W * 0.70, H)], fill=(220, 200, 40), width=4)
    d.rectangle([40, 230, 120, 470], fill=(110, 112, 118))
    d.text((48, 240), "RISER", font=font(14, True), fill=(240, 240, 240))


def plant_room(d: ImageDraw.ImageDraw, sign: str) -> None:
    d.rectangle([0, 0, W, H], fill=(205, 205, 200))
    d.rectangle([0, 400, W, H], fill=(130, 130, 128))
    d.rectangle([0, 60, W, 82], fill=(150, 150, 155))
    for x in range(10, W, 40):
        d.line([x, 60, x, 82], fill=(120, 120, 125), width=2)
    d.rectangle([20, 95, 230, 125], fill=(30, 60, 120))
    d.text((30, 100), sign, font=font(18, True), fill=(255, 255, 255))


def bay(d: ImageDraw.ImageDraw) -> None:
    d.rectangle([0, 0, W, H], fill=(180, 182, 185))
    d.rectangle([0, 380, W, H], fill=(110, 110, 112))
    d.rectangle([60, 80, 560, 380], fill=(90, 92, 96))
    d.text((70, 90), "LOADING BAY 308", font=font(18, True), fill=(240, 240, 240))
    for i in range(3):
        x = 640 + i * 100
        d.rectangle([x, 120, x + 80, 380], outline=(200, 120, 30), width=4)
        d.rectangle([x + 8, 300, x + 72, 372], fill=(150, 120, 80))


ROOMS = {"303": corridor, "304": lambda d: plant_room(d, "ELECTRICAL 304"), "305": lambda d: plant_room(d, "UPS ROOM 305"),
         "306": lambda d: plant_room(d, "BATTERY ROOM 306"), "308": bay}


# ------------------------------------------------------------------ props (what a case puts in view)

def cartons(d, rnd, where):
    if where == "walkway":  # stacked on a pallet in the middle of the corridor floor
        x0, y0 = W // 2 - 120 + rnd.randint(-10, 10), 400
    else:  # against the right wall, outside the yellow walkway lines, blocking no door
        x0, y0 = 705, 390
    d.rectangle([x0, y0 + 80, x0 + 240, y0 + 100], fill=(150, 110, 60))
    for r in range(2):
        for c in range(3):
            bx, by = x0 + 8 + c * 76, y0 + 6 - r * 70 + 10
            d.rectangle([bx, by, bx + 70, by + 66], fill=(196, 160, 110), outline=(120, 90, 50), width=2)
    d.text((x0 + 60, y0 + 40), "CONDUIT", font=font(15, True), fill=(70, 45, 20))


def panel(d, rnd, tag, x0=620, y0=160):
    d.rectangle([x0, y0, x0 + 150, y0 + 170], fill=(140, 150, 160), outline=(70, 75, 80), width=3)
    d.rectangle([x0 + 20, y0 + 15, x0 + 130, y0 + 50], fill=(250, 250, 250))
    d.text((x0 + 30, y0 + 18), tag, font=font(24, True), fill=(10, 10, 10))
    d.line([x0 + 75, 82, x0 + 75, y0], fill=(90, 90, 95), width=6)


def corridor_panel(d, rnd, tag):  # wall-mounted on the corridor's right wall, next to the riser door side
    d.polygon([(700, 230), (800, 200), (800, 360), (700, 360)], fill=(140, 150, 160), outline=(70, 75, 80))
    d.rectangle([715, 250, 790, 280], fill=(250, 250, 250))
    d.text((722, 252), tag, font=font(20, True), fill=(10, 10, 10))


def cabinet(d, rnd, tag, x=300):
    d.rectangle([x, 150, x + 200, 400], fill=(120, 130, 140), outline=(70, 75, 80), width=3)
    d.line([x + 100, 150, x + 100, 400], fill=(80, 85, 90), width=2)
    d.rectangle([x + 45, 170, x + 155, 200], fill=(245, 245, 245))
    d.text((x + 65, 172), tag, font=font(22, True), fill=(10, 10, 10))


def batteries(d, rnd):
    for i in range(3):
        x = 60 + i * 190
        d.rectangle([x, 180, x + 160, 400], outline=(60, 60, 60), width=4)
        for j in range(4):
            d.rectangle([x + 10, 195 + j * 50, x + 150, 235 + j * 50], fill=(40, 40, 45))


def drilling(d, rnd, x=780):
    person(d, x + 100, 400, 230, arm=(x + 62, 262))
    d.rectangle([x + 20, 242, x + 70, 266], fill=(70, 75, 80), outline=(30, 30, 30), width=2)
    d.rectangle([x + 50, 266, x + 66, 296], fill=(40, 40, 40))
    d.line([x + 20, 254, x - 2, 254], fill=(30, 30, 30), width=4)
    d.ellipse([x - 4, 250, x + 4, 258], fill=(110, 100, 90))
    d.polygon([(x, 258), (x - 10, 300), (x + 20, 300), (x + 10, 258)], fill=(196, 186, 170))
    d.ellipse([x - 20, 296, x + 32, 310], fill=(190, 180, 165))
    d.text((x + 10, 220), "DRILL", font=font(14, True), fill=(40, 40, 40))


def crate(d, rnd, tag):
    d.rectangle([600, 430, 860, 452], fill=(150, 110, 60))
    d.rectangle([610, 300, 850, 430], fill=(205, 175, 125), outline=(120, 90, 50), width=3)
    for x in (610, 690, 770, 850):
        d.line([x, 300, x, 430], fill=(150, 120, 80), width=3)
    d.rectangle([660, 330, 800, 395], fill=(235, 225, 200))
    d.text((680, 340), tag, font=font(34, True), fill=(20, 20, 20))
    d.text((640, 405), "THIS WAY UP", font=font(13, True), fill=(80, 60, 30))


def smoke(d, rnd):
    d.rectangle([180, 380, 260, 470], fill=(70, 80, 70), outline=(30, 30, 30), width=2)  # skip bin
    d.text((190, 420), "WASTE", font=font(13, True), fill=(220, 220, 220))
    for i in range(14):
        r = 30 + i * 9
        cx, cy = 220 + rnd.randint(-20, 20) + i * 6, 360 - i * 22
        d.ellipse([cx - r, cy - r // 2, cx + r, cy + r // 2], fill=(85 + i * 3, 85 + i * 3, 88 + i * 3))
    for i in range(6):  # flames at the bin
        x = 190 + i * 12
        d.polygon([(x, 382), (x + 6, 340 - rnd.randint(0, 20)), (x + 12, 382)], fill=(240, 120 + rnd.randint(0, 60), 20))


def welding(d, rnd):
    person(d, 430, 470, 200, arm=(470, 380))
    d.rectangle([465, 372, 480, 392], fill=(30, 30, 30))  # torch
    d.rectangle([380, 420, 560, 440], fill=(110, 110, 120))  # steel beam on stands
    d.ellipse([474, 376, 500, 400], fill=(255, 255, 230))  # arc
    for _ in range(40):  # sparks
        a, r = rnd.uniform(0, 6.28), rnd.uniform(10, 70)
        import math
        x, y = 487 + math.cos(a) * r, 388 + abs(math.sin(a)) * r
        d.line([487, 388, x, y], fill=(255, 200 + rnd.randint(0, 55), 60), width=2)


def workers(d, rnd, n):
    for i in range(n):
        person(d, 160 + i * 230 + rnd.randint(-20, 20), 470, 210 + rnd.randint(-15, 15))


PROPS = {"cartons_walkway": lambda d, r: cartons(d, r, "walkway"), "cartons_wall": lambda d, r: cartons(d, r, "wall"),
         "db3c_installed": lambda d, r: panel(d, r, "DB-3C"), "db3c_corridor": lambda d, r: corridor_panel(d, r, "DB-3C"),
         "sb1_installed": lambda d, r: cabinet(d, r, "SB-1"), "batteries": batteries,
         "drilling": lambda d, r: drilling(d, r), "sb2_crate": lambda d, r: crate(d, r, "SB-2"), "smoke": smoke,
         "welding": welding, "workers3": lambda d, r: workers(d, r, 3)}


def cctv_look(img: Image.Image, rnd: random.Random, dark: bool = False) -> Image.Image:
    """What a fixed site camera adds: a little blur, muted colour, noise, a vignette; `dark` = a camera at night."""
    img = img.filter(ImageFilter.GaussianBlur(0.8))
    img = ImageEnhance.Color(img).enhance(0.75)
    if dark:
        img = ImageEnhance.Brightness(img).enhance(0.03)
    px = img.load()
    for _ in range(9000):
        x, y = rnd.randrange(W), rnd.randrange(H)
        v = rnd.randint(-18, 18)
        px[x, y] = tuple(max(0, min(255, c + v)) for c in px[x, y])
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).ellipse([-160, -120, W + 160, H + 120], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(90))
    return Image.composite(img, Image.new("RGB", (W, H), (10, 10, 10)), mask)


def render(frame: dict, zone: str, seed: int) -> Image.Image:
    rnd = random.Random(seed)
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    ROOMS[zone](d)
    for p in frame.get("props", []):
        PROPS[p](d, rnd)
    img = cctv_look(img, rnd, dark="dark" in frame.get("props_flags", []))
    osd(ImageDraw.Draw(img), CAMERAS[zone], frame["at"].replace("T", " ")[:19])
    return img


def main(force: bool = False) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cases = yaml.safe_load(CASES.read_text(encoding="utf-8"))
    seen = set()
    for ci, case in enumerate(cases):
        for fi, fr in enumerate(case["frames"]):
            p = OUT / fr["file"]
            if p.name in seen:
                continue
            seen.add(p.name)
            if force or not p.exists():
                render(fr, case["zone"], seed=1000 + ci * 10 + fi).save(p, optimize=True)
                print("rendered", p.relative_to(BACKEND))


if __name__ == "__main__":
    main(force="--force" in sys.argv)
