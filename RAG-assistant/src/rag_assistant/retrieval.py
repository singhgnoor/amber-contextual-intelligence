"""Dense retrieval with cosine relevance scores (FAISS)."""

from __future__ import annotations

import time

from langchain_community.vectorstores import FAISS
from langchain_core.embeddings import Embeddings

from .citations import RetrievedChunk, label_chunks
from .index import cosine_relevance

__all__ = ["DenseRetriever", "RetrievedChunk"]


class DenseRetriever:
    def __init__(self, vectorstore: FAISS, embeddings: Embeddings):
        self.vs = vectorstore
        self.embeddings = embeddings

    def retrieve(self, question: str, k: int) -> tuple[list[RetrievedChunk], dict[str, float]]:
        t0 = time.perf_counter()
        vec = self.embeddings.embed_query(question)
        t1 = time.perf_counter()
        hits = self.vs.similarity_search_with_score_by_vector(vec, k=k)
        t2 = time.perf_counter()
        pairs = [(d, cosine_relevance(s)) for d, s in hits]
        timings = {"embed": (t1 - t0) * 1000.0, "search": (t2 - t1) * 1000.0}
        return label_chunks(pairs), timings
