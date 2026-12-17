"""Photo quality gate: a photo nobody could read is refused at the door with how to retake it.

The blur line comes from a real phone (Dec 17, 50 MP): a shaken photo whose label couldn't be read scored 5.0, a
steady one 128.6; the line is 12. Not tighter: a wrong refusal leaves a worker stuck on site, while a borderline
photo still goes to the model's reading, which asks the phone for a retake."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFilter

from amber_site import services as S
from amber_site.db import one
from amber_site.photo_quality import assess

PHOTOS = Path(__file__).resolve().parents[1] / "projects" / "alpha-l3" / "photos"
SHARP = PHOTOS / "np-db3c-correct.jpg"
BLURRED = PHOTOS / "np-crah-blurred.jpg"


def jpg(im: Image.Image) -> bytes:
    b = io.BytesIO()
    im.convert("RGB").save(b, "JPEG", quality=90)
    return b.getvalue()


def phone_size(path: Path = SHARP) -> Image.Image:
    """A sample photo at a phone camera's size (4032 px wide), where the gate does most of its work."""
    im = Image.open(path).convert("RGB")
    return im.resize((4032, round(4032 * im.height / im.width)), Image.Resampling.BICUBIC)


def codes(data: bytes) -> list[str]:
    return [p["code"] for p in assess(data)["problems"]]


def test_every_sample_photo_passes_except_the_blurred_one():
    verdicts = {p.name: codes(p.read_bytes()) for p in sorted(PHOTOS.rglob("*.jpg"))}
    assert verdicts.pop("np-crah-blurred.jpg") == ["blurry"]
    assert len(verdicts) == 9 and all(v == [] for v in verdicts.values()), verdicts


@pytest.mark.parametrize("sigma,ok", [(0, True), (2, True), (4, True), (8, False), (16, False), (24, False)])
def test_blur_is_refused_once_it_is_heavy(sigma, ok):
    im = phone_size()
    assert (codes(jpg(im.filter(ImageFilter.GaussianBlur(sigma)) if sigma else im)) == []) is ok


def _shake(im: Image.Image, px: int, across: bool) -> Image.Image:
    a = np.asarray(im, dtype=np.float32)
    out = sum(np.roll(a, k - px // 2, axis=1 if across else 0) for k in range(px)) / px
    return Image.fromarray(out.astype(np.uint8))


@pytest.mark.parametrize("px,ok", [(10, True), (20, True), (40, False), (80, False)])
@pytest.mark.parametrize("across", [True, False])
def test_hand_shake_is_refused(px, across, ok):
    # Shake smears one way: edges along it stay crisp. Before Dec 17 a plain Laplacian passed an 80 px smear (199)
    # and a real shaken phone photo (32.7); the weaker-direction measure gives that photo 5.0.
    assert (codes(jpg(_shake(phone_size(), px, across))) == []) is ok


def _blob(im: Image.Image, share: float, centre: bool) -> Image.Image:
    im = im.copy()
    w, h = im.size
    r = (share * w * h / np.pi) ** 0.5
    cx, cy = (w / 2, h / 2) if centre else (r + 10, r + 10)
    ImageDraw.Draw(im).ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255))
    return im


def test_glare_over_the_subject_is_refused():
    assert codes(jpg(_blob(phone_size(), 0.08, centre=True).filter(ImageFilter.GaussianBlur(3)))) == ["glare"]


@pytest.mark.parametrize("share", [0.02, 0.12])
def test_a_lamp_at_the_edge_or_a_small_highlight_is_not_glare(share):
    im = _blob(phone_size(), share, centre=False) if share > 0.05 else _blob(phone_size(), share, centre=True)
    assert "glare" not in codes(jpg(im))


def test_a_white_delivery_note_full_of_print_passes():
    im = Image.new("RGB", (3000, 4000), (250, 250, 250))
    d = ImageDraw.Draw(im)
    for i in range(60):
        d.text((200, 200 + i * 60), "DELIVERY NOTE DN-7734  PDU  qty 3 received  " * 2, fill=(20, 20, 20))
    assert codes(jpg(im)) == []
    assert codes(DN := (PHOTOS / "dn-7734-pdu-short.jpg").read_bytes()) == [] and DN


def test_dark_washed_out_small_and_not_a_photo():
    dark = np.asarray(phone_size(), dtype=np.float32) * 0.25
    assert codes(jpg(Image.fromarray(dark.astype(np.uint8)))) == ["too_dark"]
    half = np.asarray(phone_size(), dtype=np.float32) * 0.5  # dim but readable
    assert codes(jpg(Image.fromarray(half.astype(np.uint8)))) == []
    blown = np.asarray(phone_size().filter(ImageFilter.GaussianBlur(6)), dtype=np.float32) * 0.1 + 240
    assert "washed_out" in codes(jpg(Image.fromarray(np.clip(blown, 0, 255).astype(np.uint8))))
    assert codes(jpg(Image.open(SHARP).resize((400, 255)))) == ["too_small"]
    assert codes(b"\xff\xd8\xff\xe0not-a-real-jpeg") == ["unreadable_file"]


def test_every_problem_says_what_to_do():
    r = assess(BLURRED.read_bytes())
    assert not r["ok"] and "Hold the phone still" in r["problems"][0]["message"]
    assert r["metrics"]["sharpness"] < 12 < assess(SHARP.read_bytes())["metrics"]["sharpness"]


# ---- the upload route ---------------------------------------------------------------------------------------------

def _post(c, data: bytes, cid: str, **extra):
    return c.post("/api/projects/alpha-l3/captures", files={"file": ("p.jpg", data, "image/jpeg")},
                  data={"kind": "photo", "client_capture_id": cid, "device_id": "EOA-TEST0001", "zone_code": "301",
                        "uploaded_via": "app", **extra})


def test_upload_refuses_an_unreadable_photo_and_stores_nothing(app):
    from amber_site.api import app as api
    c = TestClient(api)
    r = _post(c, BLURRED.read_bytes(), "eoa-blurred")
    assert r.status_code == 422
    body = r.json()
    assert body["retake"] is True and body["problems"][0]["code"] == "blurry"
    assert body["error"].startswith("Photo not accepted. The photo is blurry.")
    assert one(app.conn, "SELECT COUNT(*) AS n FROM captures")["n"] == 0
    assert not list(app.settings.media_dir.glob("*")) if app.settings.media_dir.exists() else True

    ok = _post(c, SHARP.read_bytes(), "eoa-sharp")
    assert ok.status_code == 200
    meta = ok.json()["result"]["capture"]["meta"]["photo_quality"]
    assert meta["ok"] is True and meta["override"] is False and meta["metrics"]["sharpness"] > 12


def test_send_anyway_is_stored_and_marked(app):
    from amber_site.api import app as api
    r = _post(TestClient(api), BLURRED.read_bytes(), "eoa-blurred-anyway", quality_override="1")
    assert r.status_code == 200
    q = r.json()["result"]["capture"]["meta"]["photo_quality"]
    assert q == {**q, "ok": False, "override": True, "problems": ["blurry"]}


def test_scripted_inputs_are_not_gated(app):
    # the seed's blurred photo exists to test the ILLEGIBLE path behind the gate; scripts call the service directly
    r = S.ingest_capture(project_id="alpha-l3", kind="photo", media=BLURRED.read_bytes(), filename="b.jpg",
                         zone_code="301", uploaded_via="seed")
    assert r["result"]["capture"]["id"] and "photo_quality" not in r["result"]["capture"]["meta"]


def test_mcp_photos_are_gated_too(app):
    with pytest.raises(S.ServiceError) as e:
        S.ingest_capture(project_id="alpha-l3", kind="photo", media=BLURRED.read_bytes(), filename="b.jpg",
                         zone_code="301", uploaded_via="mcp", check_quality=True)
    assert e.value.status == 422 and e.value.details["retake"] is True
