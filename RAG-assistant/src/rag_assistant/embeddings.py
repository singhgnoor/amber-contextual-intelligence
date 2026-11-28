"""Embedding factory: local Ollama embeddings, or a deterministic fake for tests."""

from __future__ import annotations

from langchain_core.embeddings import DeterministicFakeEmbedding, Embeddings

from .config import EmbeddingsCfg

FAKE_DIM = 768
DOC_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "


class PrefixedEmbeddings(Embeddings):
    """nomic-embed-text task prefixes: documents and queries are embedded with different prefixes."""

    def __init__(self, base: Embeddings, doc_prefix: str = DOC_PREFIX, query_prefix: str = QUERY_PREFIX):
        self.base = base
        self.doc_prefix = doc_prefix
        self.query_prefix = query_prefix

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.base.embed_documents([self.doc_prefix + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self.base.embed_query(self.query_prefix + text)


def make_embeddings(cfg: EmbeddingsCfg) -> Embeddings:
    if cfg.provider == "fake":
        base: Embeddings = DeterministicFakeEmbedding(size=FAKE_DIM)
    else:
        from langchain_ollama import OllamaEmbeddings

        base = OllamaEmbeddings(model=cfg.model, base_url=cfg.base_url)
    return PrefixedEmbeddings(base) if cfg.task_prefixes else base


def embedding_id(cfg: EmbeddingsCfg) -> str:
    """Identifier stored in the manifest (a provider/model/prefix change makes the index stale)."""
    base = f"fake:deterministic-{FAKE_DIM}" if cfg.provider == "fake" else cfg.model
    return base + ("+task-prefixes" if cfg.task_prefixes else "")
