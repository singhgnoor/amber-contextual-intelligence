"""Strip metadata from uploaded media before it is stored or sent to a model.

Phones write GPS position, device serials, owner names and capture software into photos (EXIF, XMP, IPTC) and into
recordings (container tags such as an iPhone voice memo's location). The rules say we don't collect or infer where
real people are, so every photo and recording is cleaned at intake, whichever door it came in by (dashboard upload,
Eyes of Amber, install check, MCP). What we keep is only what the file needs to display: image data, the colour
profile, and the photo's orientation (rewritten as a one-tag EXIF block). Where a photo was taken comes from the spot
the worker tapped on the plan, never from the file.

Cleaning is lossless: the image data is copied byte for byte, so a file with no metadata comes out unchanged (the
recorded demo responses, which are keyed by file hash, still match). Photo formats we can't clean without re-encoding
(HEIC/AVIF, TIFF) are refused with a clear message instead of being stored as they are.
"""

from __future__ import annotations

import logging
import struct
import subprocess
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)


class UnsupportedMedia(ValueError):
    """A photo format we can't clean of metadata."""


# --------------------------------------------------------------------------- detection

def sniff(data: bytes) -> str | None:
    """Rough file type from the first bytes: jpeg, png, webp, gif, heif, tiff, audio, video, or None."""
    head = data[:16]
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in {b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"avis"}:
            return "heif"
        if brand in {b"M4A ", b"M4B ", b"M4P "}:
            return "audio"
        return "video"  # mp4 / mov / 3gp: may hold audio only, ffmpeg handles both
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio"
    if head[:4] in (b"OggS", b"fLaC") or head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return "audio"
    if head[:4] == b"\x1a\x45\xdf\xa3":  # Matroska / WebM
        return "video"
    return None


# --------------------------------------------------------------------------- JPEG

_KEEP_APP2 = (b"ICC_PROFILE\x00",)


def _jpeg_orientation(exif_payload: bytes) -> int | None:
    """Orientation tag (0x0112) from an APP1 'Exif\\0\\0' payload, or None."""
    tiff = exif_payload[6:]
    if len(tiff) < 8 or tiff[:2] not in (b"II", b"MM"):
        return None
    e = "<" if tiff[:2] == b"II" else ">"
    try:
        ifd = struct.unpack(e + "I", tiff[4:8])[0]
        count = struct.unpack(e + "H", tiff[ifd:ifd + 2])[0]
        for i in range(count):
            off = ifd + 2 + 12 * i
            tag, typ = struct.unpack(e + "HH", tiff[off:off + 4])
            if tag == 0x0112 and typ == 3:
                value = struct.unpack(e + "H", tiff[off + 8:off + 10])[0]
                return value if 1 <= value <= 8 else None
    except struct.error:
        return None
    return None


def _orientation_app1(orientation: int) -> bytes:
    tiff = b"MM\x00*" + struct.pack(">I", 8) + struct.pack(">H", 1) + struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0) \
        + struct.pack(">I", 0)
    payload = b"Exif\x00\x00" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def strip_jpeg(data: bytes) -> tuple[bytes, list[str]]:
    out, removed, orientation = bytearray(b"\xff\xd8"), [], None
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return _damaged_jpeg(data)
        marker = data[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:  # standalone markers
            out += data[i:i + 2]
            i += 2
            continue
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        seg = data[i:i + 2 + length]
        payload = seg[4:]
        if marker == 0xDA:  # start of scan: image data follows; keep it up to the first end-of-image
            end = data.find(b"\xff\xd9", i + 2 + length)
            end = len(data) if end < 0 else end + 2
            if orientation and orientation != 1:
                # put the orientation back right after the JFIF/APP0 header (or first, if there is none)
                pos = 2
                if out[2:4] == b"\xff\xe0":
                    pos = 4 + struct.unpack(">H", bytes(out[4:6]))[0]
                out[pos:pos] = _orientation_app1(orientation)
            out += data[i:end]
            if end < len(data):
                removed.append("trailing data (embedded preview/extra images)")
            return bytes(out), removed
        drop = None
        if marker == 0xE1:
            if payload.startswith(b"Exif\x00\x00"):
                orientation = _jpeg_orientation(payload)
                drop = "EXIF"
            else:
                drop = "XMP" if b"adobe" in payload[:40].lower() else "APP1"
        elif marker == 0xE2 and not payload.startswith(_KEEP_APP2):
            drop = "APP2 (" + payload[:4].decode("latin-1", "replace").strip("\x00") + ")"
        elif marker == 0xED:
            drop = "IPTC"
        elif marker == 0xFE:
            drop = "comment"
        elif 0xE3 <= marker <= 0xEF and marker != 0xEE:  # vendor APPn (0xEE Adobe colour transform is kept)
            drop = f"APP{marker - 0xE0}"
        if drop:
            removed.append(drop)
        else:
            out += seg
        i += 2 + length
    return _damaged_jpeg(data)


def _damaged_jpeg(data: bytes) -> tuple[bytes, list[str]]:
    """A JPEG we can't walk (cut short or corrupt). No model can read it either, so it is kept as it is for the
    record, unless it carries a metadata block somewhere: then it is refused rather than stored."""
    if any(sig in data for sig in (b"Exif\x00\x00", b"http://ns.adobe.com/xap", b"Photoshop 3.0")):
        raise UnsupportedMedia("That JPEG is damaged and carries metadata we can't safely remove. Send the photo again.")
    return data, []


# --------------------------------------------------------------------------- PNG / WebP

_PNG_DROP = {b"eXIf", b"tEXt", b"zTXt", b"iTXt", b"tIME"}


def strip_png(data: bytes) -> tuple[bytes, list[str]]:
    out, removed, i = bytearray(data[:8]), [], 8
    while i + 8 <= len(data):
        length = struct.unpack(">I", data[i:i + 4])[0]
        ctype = data[i + 4:i + 8]
        chunk = data[i:i + 12 + length]
        if ctype in _PNG_DROP:
            removed.append(ctype.decode("latin-1"))
        else:
            out += chunk
        i += 12 + length
        if ctype == b"IEND":
            break
    return bytes(out), removed


def strip_webp(data: bytes) -> tuple[bytes, list[str]]:
    body, removed, i = bytearray(), [], 12
    while i + 8 <= len(data):
        ctype = data[i:i + 4]
        size = struct.unpack("<I", data[i + 4:i + 8])[0]
        chunk = data[i:i + 8 + size + (size & 1)]
        if ctype in (b"EXIF", b"XMP "):
            removed.append(ctype.decode("latin-1").strip())
        else:
            if ctype == b"VP8X" and len(chunk) >= 9:
                chunk = chunk[:8] + bytes([chunk[8] & ~0x0C]) + chunk[9:]  # clear the EXIF and XMP flags
            body += chunk
        i += 8 + size + (size & 1)
    if not removed:
        return data, removed
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + bytes(body), removed


# --------------------------------------------------------------------------- audio / video

def strip_av(data: bytes, suffix: str) -> tuple[bytes, list[str]]:
    """Copy the streams into a new container with no metadata or chapters (ffmpeg -c copy: no re-encoding).
    If ffmpeg can't read the file, it is returned unchanged (it can't be transcribed either)."""
    from .pipeline import _ffmpeg
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = Path(tmp) / f"in{suffix}", Path(tmp) / f"out{suffix}"
        src.write_bytes(data)
        try:
            r = subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-i", str(src), "-map", "0", "-map_metadata", "-1",
                                "-map_chapters", "-1", "-c", "copy", "-fflags", "+bitexact", str(dst)],
                               capture_output=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("metadata strip skipped (%s)", type(exc).__name__)
            return data, []
        if r.returncode != 0 or not dst.is_file() or not dst.stat().st_size:
            log.warning("metadata strip skipped: ffmpeg couldn't remux the %s file", suffix or "media")
            return data, []
        return dst.read_bytes(), ["container metadata"]


# --------------------------------------------------------------------------- entry point

def _av_suffix(data: bytes, filename: str | None) -> str:
    """Container to write back into: the same kind as the input, whatever the file is called."""
    head = data[:12]
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm" if b"webm" in data[:64] else ".mkv"
    if head[:4] == b"OggS":
        return ".ogg"
    if head[:4] == b"fLaC":
        return ".flac"
    if head[:4] == b"RIFF":
        return ".wav"
    if head[:3] == b"ID3" or head[:1] == b"\xff":
        return ".mp3"
    if head[4:8] == b"ftyp":
        return ".mov" if head[8:10] == b"qt" else ".m4a"
    return Path(filename or "").suffix.lower() or ".m4a"


def strip_metadata(data: bytes, kind: str, filename: str | None = None) -> tuple[bytes, list[str]]:
    """→ (clean bytes, what was removed). kind is the capture kind ('photo' or 'audio').
    Raises UnsupportedMedia for a photo format that can't be cleaned without re-encoding."""
    t = sniff(data)
    if kind == "photo":
        if t == "jpeg":
            return strip_jpeg(data)
        if t == "png":
            return strip_png(data)
        if t == "webp":
            return strip_webp(data)
        if t in {"heif", "tiff"}:
            raise UnsupportedMedia("HEIC/TIFF photos can carry location data we can't remove without re-encoding. "
                                   "Send a JPEG, PNG or WebP (on an iPhone: Settings → Camera → Formats → Most Compatible).")
        return data, []  # GIF (no location fields) or unrecognised bytes, which no model can read either
    if kind == "audio" and t in {"audio", "video"}:
        return strip_av(data, _av_suffix(data, filename))
    return data, []
