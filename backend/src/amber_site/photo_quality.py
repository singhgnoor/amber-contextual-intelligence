"""Photo quality gate: refuse a photo nobody could read, at the door, and say how to retake it.

A worker who sends a blurred nameplate or a delivery note lost under glare finds out hours later, if at all, and the
pipeline can only say "illegible". This gate measures the pixels before anything is stored or any model is called,
and refuses the photo with one plain instruction ("Hold still and tap to focus").

The Eyes of Amber app runs the same checks on the phone the moment the camera returns (`PhotoGate.kt`), so the
worker is asked to retake while still standing at the equipment. The server runs them again for the web form and
for older app versions. Code decides, with fixed thresholds; no model is involved.

What is measured, on a grayscale copy scaled so its long side is ANALYSIS_SIZE (box filtered):
  * too_small   the original is smaller than MIN_SIDE px on its short side
  * too_dark    mean brightness under DARK_MEAN and even the brightest tenth under DARK_P90
  * washed_out  mean brightness over BRIGHT_MEAN and sharpness under WASHED_SHARP: blown out, with almost no edge
                left. A white delivery note with black print is bright but full of edges, so it passes.
  * blurry      sharpness under BLUR_MIN. Sharpness is measured per tile of an 8x8 grid as the variance of the
                second derivative in the weaker of the two directions (across and down), and the 90th percentile
                over tiles is kept. The weaker direction because hand shake smears one way only: edges along the
                shake stay crisp, and a plain Laplacian scored a real shaken phone photo 32.7, as "sharp" as a
                light blur. The percentile, not the mean, so a sharp nameplate on a plain wall passes.
                Calibrated on a real 50 MP phone photo pair (Dec 17): shaken, label unreadable, 5.0; steady,
                128.6. The line is 12, not higher: a wrong refusal is a dead end on site, while a borderline photo
                still goes to the model's reading, which asks the phone for a retake when it can't read the text
                (ILLEGIBLE / retake_photo).
  * glare       one connected patch of clipped white (>= GLARE_LEVEL) covers GLARE_AREA of the frame and touches
                the middle of it, where the subject is. Measured on a coarse grid of box averages, so printed text
                pulls a white label's cells under the level while a specular blob stays clipped. Lamps at the edge
                of the frame and white paint do not count.

Keep the numbers in step with mobile/app/src/main/java/com/amber/eyes/PhotoGate.kt.
"""

from __future__ import annotations

import io
from collections import deque
from typing import Any

import numpy as np

ANALYSIS_SIZE = 1024
GLARE_GRID = 128
MIN_SIDE = 480
DARK_MEAN = 45.0
DARK_P90 = 90.0
BRIGHT_MEAN = 235.0
WASHED_SHARP = 15.0
BLUR_MIN = 12.0
GLARE_LEVEL = 252
GLARE_AREA = 0.04
TILES = 8

MESSAGES = {
    "unreadable_file": "This file isn't a photo the portal can open. Take the photo again with the phone camera.",
    "too_small": "The photo is too small to read. Retake it with the phone camera at full size.",
    "too_dark": "Too dark to read. Turn on the flash or a work light, then retake.",
    "washed_out": "The photo is washed out. Step out of the direct light, then retake.",
    "blurry": "The photo is blurry. Hold the phone still, tap the screen on the label to focus, then retake.",
    "glare": "Glare is covering part of the photo. Tilt the phone or step to one side so the light doesn't reflect, then retake.",
}


def _gray(data: bytes) -> tuple[np.ndarray, tuple[int, int]]:
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as im:
        im = ImageOps.exif_transpose(im)
        size = im.size
        g = im.convert("L")
        scale = ANALYSIS_SIZE / max(size)
        if scale < 1:
            g = g.resize((max(1, round(size[0] * scale)), max(1, round(size[1] * scale))), Image.Resampling.BOX)
        return np.asarray(g, dtype=np.float32), size


def _sharpness(g: np.ndarray) -> float:
    if g.shape[0] < 3 or g.shape[1] < 3:
        return 0.0
    dxx = g[1:-1, :-2] - 2 * g[1:-1, 1:-1] + g[1:-1, 2:]  # across
    dyy = g[:-2, 1:-1] - 2 * g[1:-1, 1:-1] + g[2:, 1:-1]  # down
    h, w = dxx.shape
    th, tw = max(1, h // TILES), max(1, w // TILES)
    v = [min(float(dxx[r:r + th, c:c + tw].var()), float(dyy[r:r + th, c:c + tw].var()))
         for r in range(0, th * TILES, th) for c in range(0, tw * TILES, tw) if dxx[r:r + th, c:c + tw].size]
    return float(np.percentile(v, 90)) if v else 0.0


def _glare(g: np.ndarray) -> float:
    """Share of the frame covered by the largest clipped-white patch that reaches the middle third; 0 if none."""
    h, w = g.shape
    scale = GLARE_GRID / max(h, w)
    gh, gw = max(1, round(h * scale)), max(1, round(w * scale))
    # box average onto a coarse grid: printed text inside a bright label pulls a cell under the level, a glare blob doesn't
    ys = np.linspace(0, h, gh + 1).astype(int)
    xs = np.linspace(0, w, gw + 1).astype(int)
    cells = np.add.reduceat(np.add.reduceat(g, ys[:-1], axis=0), xs[:-1], axis=1)
    counts = np.outer(np.diff(ys), np.diff(xs))
    mask = (cells / np.maximum(counts, 1)) >= GLARE_LEVEL
    seen = np.zeros_like(mask)
    best = 0
    y0, y1, x0, x1 = gh // 3, gh - gh // 3, gw // 3, gw - gw // 3
    for sy, sx in zip(*np.nonzero(mask)):
        if seen[sy, sx]:
            continue
        seen[sy, sx] = True
        q, size, central = deque([(sy, sx)]), 0, False
        while q:
            y, x = q.popleft()
            size += 1
            central = central or (y0 <= y < y1 and x0 <= x < x1)
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < gh and 0 <= nx < gw and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    q.append((ny, nx))
        if central:
            best = max(best, size)
    return best / float(gh * gw)


def assess(data: bytes) -> dict[str, Any]:
    """Measure one photo. Returns {"ok", "problems": [{"code", "message"}], "metrics"}; never raises."""
    try:
        g, (w, h) = _gray(data)
    except Exception:
        return {"ok": False, "problems": [{"code": "unreadable_file", "message": MESSAGES["unreadable_file"]}], "metrics": {}}
    mean, p10, p90 = float(g.mean()), float(np.percentile(g, 10)), float(np.percentile(g, 90))
    m = {"width": w, "height": h, "brightness": round(mean, 1), "brightness_p10": round(p10, 1), "brightness_p90": round(p90, 1),
         "sharpness": round(_sharpness(g), 1), "glare_share": round(_glare(g), 4)}
    codes = []
    if min(w, h) < MIN_SIDE:
        codes.append("too_small")
    if mean < DARK_MEAN and p90 < DARK_P90:
        codes.append("too_dark")
    elif mean > BRIGHT_MEAN and m["sharpness"] < WASHED_SHARP:
        codes.append("washed_out")
    if m["glare_share"] >= GLARE_AREA:
        codes.append("glare")
    # a dark or blown-out frame has no edges to measure, so "blurry" would only repeat it
    if m["sharpness"] < BLUR_MIN and not {"too_dark", "washed_out"} & set(codes):
        codes.append("blurry")
    return {"ok": not codes, "problems": [{"code": c, "message": MESSAGES[c]} for c in codes], "metrics": m}


def retake_message(problems: list[dict[str, Any]]) -> str:
    """One line for the worker: the first problem is the one to fix first."""
    return "Photo not accepted. " + (problems[0]["message"] if problems else MESSAGES["blurry"])
