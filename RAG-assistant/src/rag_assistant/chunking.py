"""Splitter factory, deterministic chunk IDs, line numbers and Markdown sections (shared)."""

from __future__ import annotations

import re
from collections import defaultdict

from langchain_core.documents import Document
from langchain_text_splitters import Language, RecursiveCharacterTextSplitter

from .config import SplitterCfg

LANGUAGE_MAP = {
    "python": Language.PYTHON, "js": Language.JS, "ts": Language.TS, "java": Language.JAVA,
    "go": Language.GO, "rust": Language.RUST, "c": Language.C, "cpp": Language.CPP,
    "csharp": Language.CSHARP,
}

CHUNK_METADATA_KEYS = (
    "chunk_id", "source", "filename", "file_type", "language", "page", "start_line",
    "end_line", "section", "chunk_index", "file_sha256", "char_len",
)

_HEADER_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t#]*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")


def splitter_kind(mode: str, file_type: str, language: str | None) -> str:
    """Which splitter a file gets: 'recursive' | 'markdown_aware' | 'code_aware'."""
    if mode == "recursive":
        return "recursive"
    if file_type == "md" and mode in ("auto", "markdown_aware"):
        return "markdown_aware"
    if file_type == "code" and mode in ("auto", "code_aware") and language in LANGUAGE_MAP:
        return "code_aware"
    return "recursive"


def make_splitter(kind: str, cfg: SplitterCfg, language: str | None = None) -> RecursiveCharacterTextSplitter:
    kw = dict(chunk_size=cfg.chunk_size, chunk_overlap=cfg.chunk_overlap, add_start_index=True)
    if kind == "code_aware" and language in LANGUAGE_MAP:
        return RecursiveCharacterTextSplitter.from_language(LANGUAGE_MAP[language], **kw)
    # markdown_aware: header split happens in _sections(); then a plain recursive split
    return RecursiveCharacterTextSplitter(**kw)


def markdown_headers(text: str) -> list[tuple[int, int, str]]:
    """(char_offset, level, title) for every ATX header outside fenced code blocks."""
    out = []
    offset = 0
    in_fence = False
    for line in text.split("\n"):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
        elif not in_fence:
            m = _HEADER_RE.match(line)
            if m:
                out.append((offset, len(m.group(1)), m.group(2).strip()))
        offset += len(line) + 1
    return out


def section_at(headers: list[tuple[int, int, str]], offset: int) -> str | None:
    """Header path ('A > B > C') in effect at a character offset."""
    stack: list[tuple[int, str]] = []
    for pos, level, title in headers:
        if pos > offset:
            break
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
    return " > ".join(t for _, t in stack) or None


def _sections(text: str, headers: list[tuple[int, int, str]]) -> list[tuple[int, str]]:
    """Split text at header lines: [(offset, section_text)]."""
    cuts = sorted({0, *(pos for pos, _, _ in headers)})
    cuts.append(len(text))
    out: list[tuple[int, str]] = []
    pending: int | None = None  # start of header-only sections merged into the next one
    for a, b in zip(cuts, cuts[1:]):
        seg = text[a:b]
        body = [ln for ln in seg.split("\n") if ln.strip() and not _HEADER_RE.match(ln)]
        start = a if pending is None else pending
        if not body and b != len(text):
            pending = start
            continue
        pending = None
        if text[start:b].strip():
            out.append((start, text[start:b]))
    return out


def _pieces(doc: Document, kind: str, cfg: SplitterCfg) -> list[tuple[int, str]]:
    """[(char_offset_in_doc, chunk_text)] for one document."""
    text = doc.page_content
    splitter = make_splitter(kind, cfg, doc.metadata.get("language"))
    parts = _sections(text, markdown_headers(text)) if kind == "markdown_aware" else [(0, text)]
    out = []
    for base, part in parts:
        for c in splitter.create_documents([part]):
            out.append((base + c.metadata["start_index"], c.page_content))
    return out


def chunk_documents(docs: list[Document], cfg: SplitterCfg) -> list[Document]:
    """Split loaded documents into chunks carrying all §5.1 metadata keys."""
    chunks: list[Document] = []
    counters: dict[str, int] = defaultdict(int)
    for doc in docs:
        md = doc.metadata
        kind = splitter_kind(cfg.mode, md["file_type"], md.get("language"))
        text = doc.page_content
        headers = markdown_headers(text) if md["file_type"] == "md" else []
        for offset, chunk_text in _pieces(doc, kind, cfg):
            idx = counters[md["source"]]
            counters[md["source"]] += 1
            meta = {
                "chunk_id": f"{md['file_sha256'][:16]}:{idx:04d}",
                "source": md["source"],
                "filename": md["filename"],
                "file_type": md["file_type"],
                "language": md.get("language"),
                "page": md.get("page"),
                "start_line": None,
                "end_line": None,
                "section": section_at(headers, offset) if headers else md.get("section"),
                "chunk_index": idx,
                "file_sha256": md["file_sha256"],
                "char_len": len(chunk_text),
            }
            if md.get("start_line") is not None:
                start = md["start_line"] + text.count("\n", 0, offset)
                meta["start_line"] = start
                meta["end_line"] = start + chunk_text.count("\n")
            chunks.append(Document(page_content=chunk_text, metadata=meta))
    return chunks


def splitter_signature(cfg: SplitterCfg) -> dict:
    """What goes into the manifest; any change makes the index stale."""
    return {"type": cfg.mode, "chunk_size": cfg.chunk_size, "chunk_overlap": cfg.chunk_overlap}
