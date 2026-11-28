"""Build / save / load the FAISS index, its manifest, and staleness detection.

Security: FAISS.load_local unpickles the docstore. Only load indexes this app created
in its own index_dir; never load an index from an untrusted source.
"""

from __future__ import annotations

import hashlib
import json
import logging
import warnings
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Callable

from langchain_community.vectorstores import FAISS
from langchain_community.vectorstores.utils import DistanceStrategy
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from .chunking import chunk_documents, splitter_signature
from .config import AppConfig
from .embeddings import embedding_id, make_embeddings
from .ingest import IngestReport, discover_files, load_documents, rel_source

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
MANIFEST_NAME = "manifest.json"
_LIB_VERSIONS = ("langchain-core", "langchain-community", "faiss-cpu")


def cosine_relevance(score: float) -> float:
    """Vectors are L2-normalised and searched by inner product, so the raw score is the
    cosine similarity. LangChain's default MAX_INNER_PRODUCT relevance function maps
    positive similarities to 1 - s, which inverts the ranking, so we override it.
    Clamped to [0, 1] (the range LangChain expects); negative similarity -> 0."""
    return min(1.0, max(0.0, float(score)))


def _faiss_kwargs() -> dict:
    return dict(
        distance_strategy=DistanceStrategy.MAX_INNER_PRODUCT,
        normalize_L2=True,
        relevance_score_fn=cosine_relevance,
    )


@contextmanager
def _quiet():
    # normalize_L2 + MAX_INNER_PRODUCT works (vectors are normalised) but LangChain warns anyway
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Normalizing L2 is not applicable")
        yield


@dataclass
class IndexState:
    vectorstore: FAISS | None
    manifest: dict
    chunks: list[Document] = field(default_factory=list)
    report: IngestReport | None = None
    built: bool = False  # True if (re)built in this call, False if loaded from disk
    stale_reason: str | None = None


def file_hashes(docs_dir: Path) -> dict[str, str]:
    return {rel_source(p, docs_dir): hashlib.sha256(p.read_bytes()).hexdigest() for p in discover_files(docs_dir)}


def _lib_versions() -> dict[str, str]:
    out = {}
    for name in _LIB_VERSIONS:
        try:
            out[name] = importlib_metadata.version(name)
        except importlib_metadata.PackageNotFoundError:
            out[name] = "unknown"
    return out


def make_manifest(cfg: AppConfig, chunks: list[Document], docs_dir: Path, embedding_dim: int) -> dict:
    n_chunks: dict[str, int] = {}
    sha: dict[str, str] = {}
    for c in chunks:
        n_chunks[c.metadata["source"]] = n_chunks.get(c.metadata["source"], 0) + 1
        sha[c.metadata["source"]] = c.metadata["file_sha256"]
    all_files = file_hashes(docs_dir)
    return {
        "schema_version": SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "embedding_model": embedding_id(cfg.embeddings),
        "embedding_dim": embedding_dim,
        "splitter": splitter_signature(cfg.splitter),
        "distance": "cosine",
        "ingest": {"extensions": sorted(cfg.ingest.extensions), "max_file_mb": cfg.ingest.max_file_mb},
        "files": {s: {"sha256": sha[s], "n_chunks": n_chunks[s]} for s in sorted(n_chunks)},
        # every discovered file (incl. skipped ones), so adding/removing/changing any file is detected
        "all_files": all_files,
        "n_chunks": len(chunks),
        "library_versions": _lib_versions(),
    }


def read_manifest(index_dir: Path) -> dict | None:
    p = Path(index_dir) / MANIFEST_NAME
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def is_stale(cfg: AppConfig, index_dir: Path | None = None, docs_dir: Path | None = None) -> tuple[bool, str]:
    """(stale?, reason). A missing index counts as stale."""
    index_dir = Path(index_dir or cfg.resolve(cfg.paths.index_dir))
    docs_dir = Path(docs_dir or cfg.resolve(cfg.paths.docs_dir))
    m = read_manifest(index_dir)
    if m is None or not (index_dir / "index.faiss").exists():
        return True, "no index found"
    if m.get("schema_version") != SCHEMA_VERSION:
        return True, f"schema version changed ({m.get('schema_version')} → {SCHEMA_VERSION})"
    if m.get("embedding_model") != embedding_id(cfg.embeddings):
        return True, f"embedding model changed ({m.get('embedding_model')} → {embedding_id(cfg.embeddings)})"
    if m.get("splitter") != splitter_signature(cfg.splitter):
        return True, f"splitter settings changed ({m.get('splitter')} → {splitter_signature(cfg.splitter)})"
    want_ingest = {"extensions": sorted(cfg.ingest.extensions), "max_file_mb": cfg.ingest.max_file_mb}
    if m.get("ingest") != want_ingest:
        return True, "ingest settings changed"
    old = m.get("all_files", {})
    new = file_hashes(docs_dir)
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = sorted(s for s in set(old) & set(new) if old[s] != new[s])
    if added or removed or changed:
        parts = []
        if added:
            parts.append("added: " + ", ".join(added))
        if removed:
            parts.append("removed: " + ", ".join(removed))
        if changed:
            parts.append("changed: " + ", ".join(changed))
        return True, "documents changed (" + "; ".join(parts) + ")"
    return False, "up to date"


EMBED_BATCH = 32


def build_vectorstore(chunks: list[Document], embeddings: Embeddings,
                      progress: Callable[[float, str], None] | None = None) -> FAISS:
    """Embed in batches (so the UI can show progress), then build the cosine FAISS index."""
    ids = [c.metadata["chunk_id"] for c in chunks]
    texts = [c.page_content for c in chunks]
    vectors: list[list[float]] = []
    for i in range(0, len(texts), EMBED_BATCH):
        vectors.extend(embeddings.embed_documents(texts[i:i + EMBED_BATCH]))
        if progress:
            done = min(i + EMBED_BATCH, len(texts))
            progress(done / len(texts), f"Embedding chunks {done}/{len(texts)}")
    with _quiet():
        return FAISS.from_embeddings(list(zip(texts, vectors)), embeddings,
                                     metadatas=[c.metadata for c in chunks], ids=ids, **_faiss_kwargs())


def clear_index(index_dir: Path) -> None:
    for name in ("index.faiss", "index.pkl", MANIFEST_NAME):
        p = Path(index_dir) / name
        if p.exists():
            p.unlink()


def save_index(vs: FAISS, manifest: dict, index_dir: Path) -> None:
    index_dir = Path(index_dir)
    index_dir.mkdir(parents=True, exist_ok=True)
    vs.save_local(str(index_dir))
    (index_dir / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def load_vectorstore(index_dir: Path, embeddings: Embeddings) -> FAISS:
    # Pickle-based: only ever called on this app's own index_dir.
    with _quiet():
        return FAISS.load_local(str(index_dir), embeddings, allow_dangerous_deserialization=True, **_faiss_kwargs())


def all_chunks(vs: FAISS) -> list[Document]:
    """Chunks in index order (needed by the keyword assistant and the UI)."""
    return [vs.docstore.search(vs.index_to_docstore_id[i]) for i in range(len(vs.index_to_docstore_id))]


def build_index(cfg: AppConfig, embeddings: Embeddings | None = None,
                index_dir: Path | None = None, docs_dir: Path | None = None,
                progress: Callable[[float, str], None] | None = None) -> IndexState:
    index_dir = Path(index_dir or cfg.resolve(cfg.paths.index_dir))
    docs_dir = Path(docs_dir or cfg.resolve(cfg.paths.docs_dir))
    embeddings = embeddings or make_embeddings(cfg.embeddings)
    if progress:
        progress(0.0, "Loading documents")
    docs, report = load_documents(docs_dir, cfg.ingest)
    chunks = chunk_documents(docs, cfg.splitter)
    if not chunks:
        clear_index(index_dir)  # an old index would otherwise stay "stale" forever
        return IndexState(None, {}, [], report, built=False, stale_reason="no documents to index")
    vs = build_vectorstore(chunks, embeddings, progress)
    manifest = make_manifest(cfg, chunks, docs_dir, vs.index.d)
    save_index(vs, manifest, index_dir)
    log.info("built index: %d chunks from %d files", len(chunks), len(report.files_ok))
    return IndexState(vs, manifest, chunks, report, built=True)


def get_or_build_index(cfg: AppConfig, embeddings: Embeddings | None = None, force: bool = False,
                       index_dir: Path | None = None, docs_dir: Path | None = None) -> IndexState:
    """Load the index if it exists and is not stale; otherwise (or if force) rebuild it."""
    index_dir = Path(index_dir or cfg.resolve(cfg.paths.index_dir))
    docs_dir = Path(docs_dir or cfg.resolve(cfg.paths.docs_dir))
    embeddings = embeddings or make_embeddings(cfg.embeddings)
    if not force:
        stale, reason = is_stale(cfg, index_dir, docs_dir)
        if not stale:
            vs = load_vectorstore(index_dir, embeddings)
            log.info("loaded index from %s", index_dir)
            return IndexState(vs, read_manifest(index_dir), all_chunks(vs), None, built=False)
        log.info("index stale: %s; rebuilding", reason)
    return build_index(cfg, embeddings, index_dir, docs_dir)
