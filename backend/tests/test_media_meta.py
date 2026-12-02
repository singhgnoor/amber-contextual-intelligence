"""Metadata stripping at intake, and the MCP media guard / error envelope."""

from __future__ import annotations

import io
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from PIL import Image

from amber_site import mcp_server as M
from amber_site import services as S
from amber_site.media_meta import UnsupportedMedia, sniff, strip_metadata

PHOTOS = Path(__file__).resolve().parents[1] / "projects" / "alpha-l3" / "photos"


def _jpeg_with_gps(orientation: int = 6) -> bytes:
    img = Image.new("RGB", (40, 20), (200, 30, 30))
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x010F] = "PhoneMaker"          # Make
    exif[0x013B] = "Owner Name"          # Artist
    exif[0x8825] = {1: "N", 2: (28.0, 36.0, 50.0), 3: "E", 4: (77.0, 12.0, 30.0)}  # GPS IFD
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif, comment=b"secret comment")
    return buf.getvalue()


def test_jpeg_loses_gps_and_names_but_keeps_orientation_and_pixels():
    raw = _jpeg_with_gps()
    assert b"Owner Name" in raw and b"PhoneMaker" in raw
    clean, removed = strip_metadata(raw, "photo", "x.jpg")
    assert "EXIF" in removed and "comment" in removed
    for secret in (b"Owner Name", b"PhoneMaker", b"secret comment"):
        assert secret not in clean
    img = Image.open(io.BytesIO(clean))
    exif = img.getexif()
    assert dict(exif) == {0x0112: 6}  # only the orientation survives
    assert 0x8825 not in exif
    assert img.size == (40, 20)
    assert Image.open(io.BytesIO(raw)).tobytes() == img.tobytes()  # lossless: same pixels


def test_clean_sample_photos_are_byte_identical():
    # the recorded demo responses are keyed by the file's hash, so a clean file must not change
    for p in PHOTOS.glob("*.jpg"):
        data = p.read_bytes()
        assert strip_metadata(data, "photo", p.name) == (data, [])


def test_png_and_webp_text_chunks_removed():
    img = Image.new("RGB", (8, 8), (0, 0, 255))
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo()
    info.add_text("Author", "Owner Name")
    buf = io.BytesIO()
    img.save(buf, "PNG", pnginfo=info)
    clean, removed = strip_metadata(buf.getvalue(), "photo", "x.png")
    assert removed == ["tEXt"] and b"Owner Name" not in clean
    assert Image.open(io.BytesIO(clean)).tobytes() == img.tobytes()

    exif = Image.Exif()
    exif[0x013B] = "Owner Name"
    buf = io.BytesIO()
    img.save(buf, "WEBP", exif=exif, lossless=True)
    assert b"Owner Name" in buf.getvalue()
    clean, removed = strip_metadata(buf.getvalue(), "photo", "x.webp")
    assert "EXIF" in removed and b"Owner Name" not in clean
    assert Image.open(io.BytesIO(clean)).tobytes() == img.tobytes()


def test_heic_is_refused_not_stored():
    heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 64
    assert sniff(heic) == "heif"
    with pytest.raises(UnsupportedMedia, match="Most Compatible"):
        strip_metadata(heic, "photo", "IMG_0001.HEIC")


def test_audio_container_tags_removed():
    from amber_site.pipeline import _ffmpeg
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "memo.m4a"
        r = subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "0.5",
                            "-c:a", "aac", "-metadata", "location=+28.6139+077.2090/", "-metadata", "artist=Owner Name",
                            str(out)], capture_output=True)
        if r.returncode != 0:
            pytest.skip("bundled ffmpeg can't synthesise audio here")
        raw = out.read_bytes()
    assert b"Owner Name" in raw
    clean, removed = strip_metadata(raw, "audio", "memo.m4a")
    assert removed == ["container metadata"]
    assert b"Owner Name" not in clean and b"+28.6139" not in clean


def test_ingest_stores_the_cleaned_photo(app):
    raw = _jpeg_with_gps()
    r = S.ingest_capture(project_id="alpha-l3", kind="photo", media=raw, filename="np.jpg", zone_code="301",
                         process=False)
    cap = S.one(S.get_app().conn, "SELECT media_path, meta FROM captures WHERE id = ?", (r["result"]["capture"]["id"],))
    stored = Path(cap["media_path"]).read_bytes()
    assert b"Owner Name" not in stored and b"PhoneMaker" not in stored
    assert "EXIF" in str(cap["meta"])
    with pytest.raises(S.ServiceError) as err:
        S.ingest_capture(project_id="alpha-l3", kind="photo", media=b"\x00\x00\x00\x18ftypheic" + b"\x00" * 40,
                         filename="a.heic", zone_code="301", process=False)
    assert err.value.status == 415


# --------------------------------------------------------------------------- MCP robustness


@pytest.mark.parametrize("args, reason, text", [
    ({"kind": "photo", "media_base64": "!!not base64!!"}, "request_error", "valid base64"),
    ({"kind": "photo", "media_url": "http://127.0.0.1:8000/docs"}, "request_error", "public address"),
    ({"kind": "photo", "media_url": "http://169.254.169.254/latest/meta-data/"}, "request_error", "public address"),
    ({"kind": "photo", "media_url": "ftp://example.com/a.jpg"}, "request_error", "http(s)"),
    ({"kind": "photo", "media_url": "https://user:pw@example.com/a.jpg"}, "request_error", "user name"),
])
def test_bad_media_gives_the_envelope(app, monkeypatch, args, reason, text):
    monkeypatch.delenv("AMBER_MCP_ALLOW_PRIVATE_URLS", raising=False)
    out = M._call(lambda: M._load_media(args.get("file_path"), args.get("media_url"), args.get("media_base64")))
    assert out["result"] is None and out["needs_human"] is True and out["needs_human_reason"] == reason
    assert text in out["error"]
    assert {"run_id", "cost_usd", "latency_ms", "models", "sources", "confidence_breakdown"} <= set(out)


def test_unexpected_failure_is_an_envelope_not_a_crash():
    def boom():
        raise KeyError("internal detail")
    out = M._call(boom)
    assert out["needs_human_reason"] == "internal_error" and "KeyError" in out["error"]
    assert "internal detail" not in out["error"]


class _Server(BaseHTTPRequestHandler):
    routes: dict[str, tuple[int, dict, bytes]] = {}

    def do_GET(self):  # noqa: N802
        status, headers, body = self.routes[self.path]
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def test_media_url_must_really_be_media(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), _Server)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    jpeg = (PHOTOS / "np-ch1-correct.jpg").read_bytes()
    _Server.routes = {
        "/page": (200, {"Content-Type": "text/html"}, b"<html>secret admin page</html>"),
        "/blob": (200, {"Content-Type": "application/octet-stream"}, b"just some bytes"),
        "/np.jpg": (200, {"Content-Type": "image/jpeg"}, jpeg),
        "/hop": (302, {"Location": "/np.jpg"}, b""),
        "/loop": (302, {"Location": "/loop"}, b""),
    }
    try:
        # without the opt-in, a local server is refused outright
        monkeypatch.delenv("AMBER_MCP_ALLOW_PRIVATE_URLS", raising=False)
        with pytest.raises(S.ServiceError, match="public address"):
            M._load_media(None, f"{base}/np.jpg", None)
        monkeypatch.setenv("AMBER_MCP_ALLOW_PRIVATE_URLS", "1")
        with pytest.raises(S.ServiceError, match="text/html"):
            M._load_media(None, f"{base}/page", None)
        with pytest.raises(S.ServiceError, match="unrecognised"):
            M._load_media(None, f"{base}/blob", None)
        with pytest.raises(S.ServiceError, match="redirected more than"):
            M._load_media(None, f"{base}/loop", None)
        assert M._load_media(None, f"{base}/hop", None) == (jpeg, "np.jpg")
    finally:
        srv.shutdown()
