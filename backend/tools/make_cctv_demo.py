"""Render the synthetic CCTV footage for the site watch demo: keyframes (PNG) and short clips (MP4).

These are RENDERED, clearly synthetic scenes (flat shapes, "SAMPLE RENDER" in the corner) for three fixed cameras on
Project Alpha L3. People are plain silhouettes: nobody real is recorded. Requires Pillow (dev dependency).

    uv run --group dev python tools/make_cctv_demo.py            # renders what is missing
    uv run --group dev python tools/make_cctv_demo.py --force    # re-renders everything

Existing keyframes are left alone by default: recorded model readings in replay/ are keyed by the image bytes.

  projects/alpha-l3/cctv/<camera>-<n>.png   the keyframes listed in scenes.yaml (what `seed --scenes` feeds in)
  projects/alpha-l3/cctv/<camera>.mp4       a clip per camera for `amber-site watch --source CAM=...` (the worker
                                            decodes it, picks its own keyframes and sends them to the backend)
"""

from __future__ import annotations

import random
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BACKEND = Path(__file__).resolve().parents[1]
OUT = BACKEND / "projects" / "alpha-l3" / "cctv"
W, H = 960, 540


def font(size: int, bold: bool = False):
    for name in (["DejaVuSans-Bold.ttf", "arialbd.ttf"] if bold else ["DejaVuSans.ttf", "arial.ttf"]) + ["LiberationSans-Regular.ttf"]:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def osd(d: ImageDraw.ImageDraw, camera: str, stamp: str) -> None:
    d.rectangle([0, 0, W, 30], fill=(0, 0, 0))
    d.text((10, 6), f"{camera}   {stamp}", font=font(16, True), fill=(235, 235, 235))
    d.text((W - 150, 6), "SAMPLE RENDER", font=font(14), fill=(255, 200, 0))


def person(d: ImageDraw.ImageDraw, x: int, y: int, h: int, arm: tuple[int, int] | None = None) -> None:
    """A plain dark silhouette (no features), x,y = feet."""
    c = (35, 38, 45)
    head = h // 8
    d.ellipse([x - head // 2, y - h, x + head // 2, y - h + head], fill=c)
    d.rectangle([x - h // 9, y - h + head, x + h // 9, y - h // 2 + head // 2], fill=c)
    d.rectangle([x - h // 9, y - h // 2 + head // 2, x - 2, y], fill=c)
    d.rectangle([x + 2, y - h // 2 + head // 2, x + h // 9, y], fill=c)
    if arm:
        d.line([x, y - h + head * 2, arm[0], arm[1]], fill=c, width=max(4, h // 20))


def corridor(rnd: random.Random, pallet: bool) -> Image.Image:
    img = Image.new("RGB", (W, H), (168, 170, 172))
    d = ImageDraw.Draw(img)
    vx, vy = W // 2, 200  # vanishing point
    d.polygon([(0, H), (W, H), (vx + 70, vy + 60), (vx - 70, vy + 60)], fill=(120, 122, 118))  # floor
    d.polygon([(0, 30), (vx - 70, vy - 40), (vx - 70, vy + 60), (0, H)], fill=(196, 196, 190))  # left wall
    d.polygon([(W, 30), (vx + 70, vy - 40), (vx + 70, vy + 60), (W, H)], fill=(188, 188, 182))  # right wall
    d.rectangle([vx - 70, vy - 40, vx + 70, vy + 60], fill=(150, 152, 150))  # far wall
    d.rectangle([vx - 30, vy - 25, vx + 30, vy + 60], fill=(90, 95, 100))  # far door
    d.rectangle([vx - 28, vy - 40, vx + 28, vy - 28], fill=(20, 150, 60))
    d.text((vx - 20, vy - 40), "EXIT", font=font(11, True), fill=(255, 255, 255))
    for k in range(3):  # ceiling lights
        y = 60 + k * 45
        d.rectangle([vx - 40 + k * 8, y, vx + 40 - k * 8, y + 8], fill=(250, 250, 235))
    d.line([(vx - 55, vy + 60), (W * 0.30, H)], fill=(220, 200, 40), width=4)  # walkway lines
    d.line([(vx + 55, vy + 60), (W * 0.70, H)], fill=(220, 200, 40), width=4)
    d.rectangle([40, 230, 120, 470], fill=(110, 112, 118))  # riser door (left wall)
    d.text((48, 240), "RISER", font=font(14, True), fill=(240, 240, 240))
    if pallet:
        px, py = W // 2 - 150, 380
        d.rectangle([px, py + 70, px + 300, py + 95], fill=(150, 110, 60))  # pallet
        for i in range(3):
            cx = px + 55 + i * 95
            d.ellipse([cx - 45, py - 20, cx + 45, py + 75], fill=(110, 75, 40), outline=(60, 40, 20), width=3)
            d.ellipse([cx - 14, py + 13, cx + 14, py + 42], fill=(60, 40, 20))
        d.text((px + 60, py + 74), "CABLE DRUMS", font=font(14, True), fill=(30, 20, 10))
    for _ in range(400):  # sensor noise, so every frame differs a little like real video
        x, y = rnd.randrange(W), rnd.randrange(31, H)
        v = rnd.randint(-12, 12)
        p = img.getpixel((x, y))
        img.putpixel((x, y), tuple(max(0, min(255, c + v)) for c in p))
    return img


def electrical_room(rnd: random.Random, drilling: bool) -> Image.Image:
    img = Image.new("RGB", (W, H), (205, 205, 200))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 400, W, H], fill=(130, 130, 128))  # floor
    d.rectangle([0, 60, W, 82], fill=(150, 150, 155))  # cable tray
    for x in range(10, W, 40):
        d.line([x, 60, x, 82], fill=(120, 120, 125), width=2)
    for i, (x, tag) in enumerate([(40, "SB-1"), (250, "SB-2")]):  # switchboards (floor standing)
        d.rectangle([x, 150, x + 180, 400], fill=(120, 130, 140), outline=(70, 75, 80), width=3)
        d.line([x + 90, 150, x + 90, 400], fill=(80, 85, 90), width=2)
        d.rectangle([x + 40, 170, x + 140, 200], fill=(245, 245, 245))
        d.text((x + 58, 172), tag, font=font(22, True), fill=(10, 10, 10))
    x0 = 620  # DB-3C: wall mounted panelboard at its drawn spot
    d.rectangle([x0, 160, x0 + 150, 330], fill=(140, 150, 160), outline=(70, 75, 80), width=3)
    d.rectangle([x0 + 20, 175, x0 + 130, 210], fill=(250, 250, 250))
    d.text((x0 + 30, 178), "DB-3C", font=font(24, True), fill=(10, 10, 10))
    d.line([x0 + 75, 82, x0 + 75, 160], fill=(90, 90, 95), width=6)  # conduit into it
    if drilling:
        # a hammer drill held against the bare wall right of the panel: grey body, pistol grip, long bit, plaster dust
        person(d, 880, 400, 230, arm=(842, 262))
        d.rectangle([800, 242, 850, 266], fill=(70, 75, 80), outline=(30, 30, 30), width=2)  # drill body
        d.rectangle([830, 266, 846, 296], fill=(40, 40, 40))  # pistol grip
        d.line([800, 254, 778, 254], fill=(30, 30, 30), width=4)  # bit, into the wall
        d.ellipse([776, 250, 784, 258], fill=(110, 100, 90))  # the hole
        d.polygon([(780, 258), (770, 300), (800, 300), (790, 258)], fill=(196, 186, 170))  # plaster dust falling
        d.ellipse([760, 296, 812, 310], fill=(190, 180, 165))  # dust on the floor below
        d.text((790, 220), "DRILL", font=font(14, True), fill=(40, 40, 40))
        d.polygon([(915, 400), (935, 260), (955, 400)], outline=(150, 120, 40), width=5)  # ladder
    for _ in range(400):
        x, y = rnd.randrange(W), rnd.randrange(31, H)
        v = rnd.randint(-12, 12)
        p = img.getpixel((x, y))
        img.putpixel((x, y), tuple(max(0, min(255, c + v)) for c in p))
    return img


def loading_bay(rnd: random.Random, unloading: bool) -> Image.Image:
    img = Image.new("RGB", (W, H), (180, 182, 185))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 380, W, H], fill=(110, 110, 112))
    d.rectangle([60, 80, 560, 380], fill=(90, 92, 96))  # bay door opening
    d.text((70, 90), "LOADING BAY 308", font=font(18, True), fill=(240, 240, 240))
    for i in range(3):  # racking with stock
        x = 640 + i * 100
        d.rectangle([x, 120, x + 80, 380], outline=(200, 120, 30), width=4)
        d.rectangle([x + 8, 300, x + 72, 372], fill=(150, 120, 80))
    if unloading:
        # a box truck backed up to the bay, rear doors open, crates inside; a forklift lifting a crated pallet off it
        d.rectangle([70, 150, 400, 350], fill=(235, 235, 235), outline=(80, 80, 80), width=3)  # truck box, rear open
        d.rectangle([90, 170, 380, 330], fill=(60, 60, 62))  # open rear: dark inside
        for i in range(3):
            d.rectangle([105 + i * 90, 260, 180 + i * 90, 330], fill=(200, 170, 120), outline=(120, 90, 50), width=2)
        d.ellipse([110, 330, 170, 390], fill=(30, 30, 30))
        d.ellipse([310, 330, 370, 390], fill=(30, 30, 30))
        d.text((150, 120), "DELIVERY TRUCK", font=font(16, True), fill=(30, 30, 30))
        fx = 470  # forklift: yellow body, overhead guard, mast, forks under a pallet with a crate
        d.rectangle([fx + 60, 370, fx + 200, 450], fill=(235, 190, 20), outline=(60, 50, 10), width=3)  # body
        d.line([fx + 80, 370, fx + 80, 290], fill=(40, 40, 40), width=6)  # overhead guard
        d.line([fx + 180, 370, fx + 180, 290], fill=(40, 40, 40), width=6)
        d.line([fx + 80, 290, fx + 180, 290], fill=(40, 40, 40), width=6)
        d.rectangle([fx + 40, 250, fx + 56, 455], fill=(50, 50, 50))  # mast
        d.line([fx + 48, 400, fx - 90, 400], fill=(50, 50, 50), width=8)  # forks
        d.rectangle([fx - 95, 380, fx + 35, 398], fill=(150, 110, 60))  # pallet
        d.rectangle([fx - 85, 310, fx + 25, 380], fill=(205, 175, 125), outline=(120, 90, 50), width=3)  # crate
        d.text((fx - 70, 335), "CRATE", font=font(16, True), fill=(60, 40, 20))
        d.ellipse([fx + 70, 430, fx + 110, 470], fill=(25, 25, 25))
        d.ellipse([fx + 150, 430, fx + 190, 470], fill=(25, 25, 25))
        d.text((fx + 85, 395), "FORKLIFT", font=font(14, True), fill=(40, 30, 0))
        person(d, fx + 130, 370, 90)  # driver, seated
    for _ in range(400):
        x, y = rnd.randrange(W), rnd.randrange(31, H)
        v = rnd.randint(-12, 12)
        p = img.getpixel((x, y))
        img.putpixel((x, y), tuple(max(0, min(255, c + v)) for c in p))
    return img


# camera, render fn, [(file stem, state, stamp), ...]: the keyframes listed in scenes.yaml
KEYFRAMES = [
    ("CAM-L3-303", corridor, [("cam-l3-303-1", False, "2027-02-03 09:00:00"), ("cam-l3-303-2", True, "2027-02-03 09:02:30"),
                              ("cam-l3-303-3", True, "2027-02-03 09:05:30")]),
    ("CAM-L3-304", electrical_room, [("cam-l3-304-1", True, "2027-02-03 10:00:00"), ("cam-l3-304-2", True, "2027-02-03 10:03:00")]),
    ("CAM-L3-308", loading_bay, [("cam-l3-308-1", True, "2027-02-03 11:00:00"), ("cam-l3-308-2", True, "2027-02-03 11:03:00")]),
]


def render(camera: str, fn, state: bool, stamp: str, seed: int) -> Image.Image:
    img = fn(random.Random(seed), state)
    osd(ImageDraw.Draw(img), camera, stamp)
    return img


def clip(camera: str, fn, path: Path, story: list[tuple[float, bool]], seconds: float) -> None:
    """A low-frame-rate clip: states change at the given times; a walking silhouette crosses for movement."""
    import imageio_ffmpeg
    fps = 4
    with tempfile.TemporaryDirectory() as tmp:
        for n in range(int(seconds * fps)):
            t = n / fps
            state = [s for at, s in story if at <= t][-1]
            img = fn(random.Random(n), state)
            stamp = f"2027-02-03 {9 + KEYFRAMES.index(next(k for k in KEYFRAMES if k[0] == camera)):02d}:{int(t) // 60:02d}:{int(t) % 60:02d}"
            osd(ImageDraw.Draw(img), camera, stamp)
            moving = [(at, s) for at, s in story if at - 4 <= t < at]
            if moving:  # someone carries it in just before it appears: motion, then the scene settles
                frac = (t - (moving[0][0] - 4)) / 4
                person(ImageDraw.Draw(img), int(100 + frac * 500), 500, 220)
            img.save(Path(tmp) / f"f{n:05d}.png")
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-framerate", str(fps), "-i",
                        str(Path(tmp) / "f%05d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "30", str(path)],
                       check=True)


def main(force: bool = False) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for ci, (camera, fn, frames) in enumerate(KEYFRAMES):
        for fi, (stem, state, stamp) in enumerate(frames):
            p = OUT / f"{stem}.png"
            if force or not p.exists():
                render(camera, fn, state, stamp, seed=ci * 100 + fi).save(p, optimize=True)
                print("rendered", p.relative_to(BACKEND))
    stories = {"CAM-L3-303": [(0, False), (40, True)], "CAM-L3-304": [(0, False), (20, True)],
               "CAM-L3-308": [(0, False), (30, True)]}
    for camera, fn, _ in KEYFRAMES:
        p = OUT / f"{camera.lower()}.mp4"
        if force or not p.exists():
            clip(camera, fn, p, stories[camera], seconds=240)
            print("rendered", p.relative_to(BACKEND))


if __name__ == "__main__":
    main(force="--force" in sys.argv)
