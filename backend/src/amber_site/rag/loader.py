"""Document discovery and loading with file and line provenance (ported from RAG-assistant ingest.py).

Only text formats are loaded (.md, .markdown, .txt, .rst). Every file keeps its sha256 and its text with
normalised newlines, so any character offset can be turned back into a 1-based line number.
A file that can't be read is skipped with a reason; one bad file never fails the whole load.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

TEXT_EXTS = {".md", ".markdown", ".txt", ".rst"}
TEXT_ENCODINGS = ("utf-8", "utf-8-sig", "cp1252")
MAX_FILE_MB = 20


class SkipFile(Exception):
    """Raised when a file must be skipped; the message is the reason."""


@dataclass(frozen=True)
class SourceFile:
    rel_path: str  # posix path relative to the project folder, e.g. "docs/specs/26-24-13-switchboards.md"
    text: str  # decoded, newlines normalised to \n
    sha256: str

    def line_at(self, offset: int) -> int:
        """1-based line number of a character offset."""
        return self.text.count("\n", 0, max(0, offset)) + 1

    @property
    def n_lines(self) -> int:
        return self.text.count("\n") + (0 if self.text.endswith("\n") or not self.text else 1)


@dataclass
class IngestReport:
    files_ok: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (rel_path, reason)


def rel_path(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def discover_files(folder: Path) -> list[Path]:
    """All regular files under folder, sorted by path (deterministic order)."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.rglob("*") if p.is_file()), key=lambda p: p.as_posix())


def decode_text(data: bytes) -> str:
    """utf-8 → utf-8-sig → cp1252; NUL bytes mean binary. Newlines become \\n."""
    if b"\x00" in data:
        raise SkipFile("binary file (contains NUL bytes)")
    for enc in TEXT_ENCODINGS:
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        if text.startswith("﻿"):
            text = text[1:]
        return text.replace("\r\n", "\n").replace("\r", "\n")
    raise SkipFile(f"could not decode as {', '.join(TEXT_ENCODINGS)}")


def load_file(path: Path, root: Path, max_file_mb: float = MAX_FILE_MB) -> SourceFile:
    path = Path(path)
    if path.suffix.lower() not in TEXT_EXTS:
        raise SkipFile(f"unsupported extension '{path.suffix or '(none)'}'")
    size = path.stat().st_size
    if size == 0:
        raise SkipFile("empty file (0 bytes)")
    if size > max_file_mb * 1024 * 1024:
        raise SkipFile(f"file too large ({size / 1024 / 1024:.1f} MB > {max_file_mb} MB)")
    data = path.read_bytes()
    text = decode_text(data)
    if not text.strip():
        raise SkipFile("empty file (no text)")
    return SourceFile(rel_path(path, root), text, hashlib.sha256(data).hexdigest())


def load_folder(folder: Path, root: Path, max_file_mb: float = MAX_FILE_MB) -> tuple[list[SourceFile], IngestReport]:
    """Load every supported file under `folder`; paths are reported relative to `root`."""
    report = IngestReport()
    out: list[SourceFile] = []
    for path in discover_files(folder):
        rp = rel_path(path, root)
        try:
            out.append(load_file(path, root, max_file_mb))
        except SkipFile as exc:
            log.info("skipped %s: %s", rp, exc)
            report.skipped.append((rp, str(exc)))
            continue
        except OSError as exc:
            log.warning("skipped %s: %s", rp, exc)
            report.skipped.append((rp, f"read error: {exc}"))
            continue
        report.files_ok.append(rp)
    return out, report
