"""BM25 index over the same chunks as the main product, persisted as JSON."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from langchain_core.documents import Document
from rank_bm25 import BM25Okapi

from rag_assistant.chunking import chunk_documents, splitter_signature
from rag_assistant.config import AppConfig
from rag_assistant.index import file_hashes
from rag_assistant.ingest import IngestReport, load_documents

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
TOKENIZER_VERSION = 1
INDEX_FILE = "bm25_index.json"

# lowercase; split on non-alphanumerics but keep snake_case and dotted.names whole
_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[._][a-z0-9]+)*")
STOPWORDS = frozenset("""
a an the and or but if then else of to in on for with at by from as is are was were be been being it its
this that these those there here which who whom what when where why how do does did can could should would
will shall may might must not no yes i you he she we they me him her us them my your our their so than too
very just also into over under about after before up down out off only own same such both each few more most
other some any all nor
""".split())


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(text.lower()) if t not in STOPWORDS]


def keyword_index_dir(cfg: AppConfig) -> Path:
    """data/index -> data/keyword_index ; data/<name> -> data/<name>_keyword."""
    idx = cfg.resolve(cfg.paths.index_dir)
    return idx.parent / ("keyword_index" if idx.name == "index" else f"{idx.name}_keyword")


@dataclass
class KeywordIndex:
    chunk_ids: list[str]
    docs: list[Document]
    tokens: list[list[str]]
    manifest: dict

    def __post_init__(self):
        self.bm25 = BM25Okapi(self.tokens) if self.tokens else None

    def search(self, query: str, k: int) -> list[tuple[Document, float]]:
        """Top-k chunks by BM25 score (always k results if the corpus has k chunks)."""
        if self.bm25 is None:
            return []
        scores = self.bm25.get_scores(tokenize(query))
        order = sorted(range(len(scores)), key=lambda i: (-scores[i], i))[:k]
        return [(self.docs[i], float(scores[i])) for i in order]


def _manifest(cfg: AppConfig, chunks: list[Document], docs_dir: Path) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "tokenizer_version": TOKENIZER_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "splitter": splitter_signature(cfg.splitter),
        "ingest": {"extensions": sorted(cfg.ingest.extensions), "max_file_mb": cfg.ingest.max_file_mb},
        "all_files": file_hashes(docs_dir),
        "n_chunks": len(chunks),
    }


def is_stale(cfg: AppConfig, out_dir: Path | None = None, docs_dir: Path | None = None) -> tuple[bool, str]:
    out_dir = Path(out_dir or keyword_index_dir(cfg))
    docs_dir = Path(docs_dir or cfg.resolve(cfg.paths.docs_dir))
    p = out_dir / INDEX_FILE
    if not p.exists():
        return True, "no keyword index found"
    m = json.loads(p.read_text(encoding="utf-8"))["manifest"]
    if m.get("schema_version") != SCHEMA_VERSION or m.get("tokenizer_version") != TOKENIZER_VERSION:
        return True, "keyword index format changed"
    if m.get("splitter") != splitter_signature(cfg.splitter):
        return True, "splitter settings changed"
    if m.get("ingest") != {"extensions": sorted(cfg.ingest.extensions), "max_file_mb": cfg.ingest.max_file_mb}:
        return True, "ingest settings changed"
    if m.get("all_files") != file_hashes(docs_dir):
        return True, "documents changed"
    return False, "up to date"


def build(cfg: AppConfig, out_dir: Path | None = None, docs_dir: Path | None = None) -> tuple[KeywordIndex, IngestReport]:
    out_dir = Path(out_dir or keyword_index_dir(cfg))
    docs_dir = Path(docs_dir or cfg.resolve(cfg.paths.docs_dir))
    docs, report = load_documents(docs_dir, cfg.ingest)
    chunks = chunk_documents(docs, cfg.splitter)
    toks = [tokenize(c.page_content) for c in chunks]
    idx = KeywordIndex([c.metadata["chunk_id"] for c in chunks], chunks, toks, _manifest(cfg, chunks, docs_dir))
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {"manifest": idx.manifest, "chunk_ids": idx.chunk_ids, "tokens": toks,
               "docs": [{"text": c.page_content, "metadata": c.metadata} for c in chunks]}
    (out_dir / INDEX_FILE).write_text(json.dumps(payload), encoding="utf-8")
    log.info("built keyword index: %d chunks", len(chunks))
    return idx, report


def load(out_dir: Path) -> KeywordIndex:
    data = json.loads((Path(out_dir) / INDEX_FILE).read_text(encoding="utf-8"))
    docs = [Document(page_content=d["text"], metadata=d["metadata"]) for d in data["docs"]]
    return KeywordIndex(data["chunk_ids"], docs, data["tokens"], data["manifest"])


def get_or_build(cfg: AppConfig, force: bool = False, out_dir: Path | None = None,
                 docs_dir: Path | None = None) -> tuple[KeywordIndex, IngestReport | None, bool]:
    """(index, ingest report or None, built?)"""
    out_dir = Path(out_dir or keyword_index_dir(cfg))
    if not force:
        stale, reason = is_stale(cfg, out_dir, docs_dir)
        if not stale:
            log.info("loaded keyword index from %s", out_dir)
            return load(out_dir), None, False
        log.info("keyword index stale: %s; rebuilding", reason)
    idx, report = build(cfg, out_dir, docs_dir)
    return idx, report, True
