"""File discovery, loaders and document-level metadata (shared with the keyword assistant)."""

from __future__ import annotations

import hashlib
import logging
import warnings
from dataclasses import dataclass, field
from pathlib import Path

from langchain_core.documents import Document

from .config import IngestCfg

log = logging.getLogger(__name__)

SCANNED_MIN_CHARS_PER_PAGE = 20
SCANNED_WARNING = "PDF appears to be scanned; OCR is not supported"

MD_EXTS = {".md", ".markdown"}
TXT_EXTS = {".txt", ".rst"}
CODE_LANGUAGES = {
    ".py": "python", ".js": "js", ".ts": "ts", ".java": "java", ".go": "go", ".rs": "rust",
    ".c": "c", ".cpp": "cpp", ".h": "c", ".cs": "csharp",
    ".json": "json", ".yaml": "yaml", ".yml": "yaml", ".toml": "toml",
}
TEXT_ENCODINGS = ("utf-8", "utf-8-sig", "cp1252")


class SkipFile(Exception):
    """Raised by a loader when a file must be skipped; the message is the reason."""


@dataclass
class IngestReport:
    files_ok: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (source, reason)
    warnings: list[tuple[str, str]] = field(default_factory=list)  # (source, message)
    total_pages: int = 0
    n_documents: int = 0


def file_type_for(ext: str) -> str | None:
    ext = ext.lower()
    if ext == ".pdf":
        return "pdf"
    if ext in MD_EXTS:
        return "md"
    if ext in TXT_EXTS:
        return "txt"
    if ext in CODE_LANGUAGES:
        return "code"
    return None


def rel_source(path: Path, docs_dir: Path) -> str:
    return path.resolve().relative_to(docs_dir.resolve()).as_posix()


def discover_files(docs_dir: Path) -> list[Path]:
    """All regular files under docs_dir, sorted by relative posix path (deterministic)."""
    docs_dir = Path(docs_dir)
    if not docs_dir.exists():
        return []
    return sorted((p for p in docs_dir.rglob("*") if p.is_file()), key=lambda p: rel_source(p, docs_dir))


def decode_text(data: bytes) -> str:
    """Decode with utf-8 → utf-8-sig → cp1252 fallbacks; raise SkipFile when none work."""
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


def _base_metadata(path: Path, docs_dir: Path, data: bytes, file_type: str) -> dict:
    return {
        "source": rel_source(path, docs_dir),
        "filename": path.name,
        "file_type": file_type,
        "language": CODE_LANGUAGES.get(path.suffix.lower()) if file_type == "code" else None,
        "page": None,
        "start_line": None,
        "end_line": None,
        "section": None,
        "file_sha256": hashlib.sha256(data).hexdigest(),
    }


def load_text_file(path: Path, docs_dir: Path, data: bytes, file_type: str) -> list[Document]:
    text = decode_text(data)
    if not text.strip():
        raise SkipFile("empty file (no text)")
    meta = _base_metadata(path, docs_dir, data, file_type)
    meta["start_line"] = 1
    meta["end_line"] = text.count("\n") + (0 if text.endswith("\n") else 1)
    return [Document(page_content=text, metadata=meta)]


def load_pdf(path: Path, docs_dir: Path, data: bytes) -> tuple[list[Document], list[str], int]:
    """Return (page documents, warnings, n_pages). Pages are 1-based in metadata."""
    from langchain_community.document_loaders import PyPDFLoader

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            pages = PyPDFLoader(str(path), mode="page").load()
    except Exception as e:  # noqa: BLE001 - pypdf raises many types on malformed files
        raise SkipFile(f"could not read PDF ({type(e).__name__}: {e})") from e
    n_pages = len(pages)
    if n_pages == 0:
        raise SkipFile("PDF has no pages")
    base = _base_metadata(path, docs_dir, data, "pdf")
    total_chars = sum(len("".join(p.page_content.split())) for p in pages)
    warns: list[str] = []
    if total_chars / n_pages < SCANNED_MIN_CHARS_PER_PAGE:
        warns.append(SCANNED_WARNING)
    docs = []
    for p in pages:
        text = p.page_content.replace("\r\n", "\n").replace("\r", "\n")
        if not text.strip():
            continue
        meta = dict(base)
        meta["page"] = int(p.metadata.get("page", 0)) + 1  # pypdf is 0-based
        if warns:
            meta["possibly_scanned"] = True
        docs.append(Document(page_content=text, metadata=meta))
    return docs, warns, n_pages


def load_documents(docs_dir: str | Path, cfg: IngestCfg) -> tuple[list[Document], IngestReport]:
    """Discover and load every supported file under docs_dir. Never fails the whole run."""
    docs_dir = Path(docs_dir)
    report = IngestReport()
    out: list[Document] = []
    allowed = set(cfg.extensions)
    max_bytes = cfg.max_file_mb * 1024 * 1024
    for path in discover_files(docs_dir):
        src = rel_source(path, docs_dir)
        ext = path.suffix.lower()
        ftype = file_type_for(ext)
        try:
            if ext not in allowed or ftype is None:
                raise SkipFile(f"unsupported extension '{ext or '(none)'}'")
            size = path.stat().st_size
            if size == 0:
                raise SkipFile("empty file (0 bytes)")
            if size > max_bytes:
                raise SkipFile(f"file too large ({size / 1024 / 1024:.1f} MB > {cfg.max_file_mb} MB)")
            data = path.read_bytes()
            if ftype == "pdf":
                docs, warns, n_pages = load_pdf(path, docs_dir, data)
                report.total_pages += n_pages
                for w in warns:
                    report.warnings.append((src, w))
                if not docs:
                    raise SkipFile("no extractable text (possibly scanned PDF)")
            else:
                docs = load_text_file(path, docs_dir, data, ftype)
        except SkipFile as e:
            log.info("skipped %s: %s", src, e)
            report.skipped.append((src, str(e)))
            continue
        except OSError as e:
            log.warning("skipped %s: %s", src, e)
            report.skipped.append((src, f"read error: {e}"))
            continue
        out.extend(docs)
        report.files_ok.append(src)
    report.n_documents = len(out)
    return out, report
