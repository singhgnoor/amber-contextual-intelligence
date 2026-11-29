"""Dense index: FAISS inner-product search over L2-normalised vectors, i.e. cosine similarity
(ported from RAG-assistant index.py / retrieval.py).

Storage: each chunk's vector is saved in SQLite (`chunks.embedding`, float32 bytes) together with the
embedding model and a hash of the exact text it embedded. Only new or changed chunks are embedded again.
The FAISS index itself is rebuilt in memory from those vectors whenever the set of chunks or the model
changes; for a project's prose (hundreds to a few thousand clauses) that takes milliseconds. Nothing is
unpickled, so the original's `allow_dangerous_deserialization` risk is gone.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import faiss
import numpy as np

log = logging.getLogger(__name__)

EMBED_BATCH = 64


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def normalise(vectors: np.ndarray) -> np.ndarray:
    v = np.asarray(vectors, dtype=np.float32)
    if v.ndim == 1:
        v = v[None, :]
    v = np.ascontiguousarray(v)
    faiss.normalize_L2(v)
    return v


def to_blob(vector: Sequence[float]) -> bytes:
    return np.asarray(vector, dtype=np.float32).tobytes()


def from_blob(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)


@dataclass
class VectorIndex:
    ids: list[str]
    index: faiss.IndexFlatIP
    model: str
    key: str  # identifies the exact (model, ids, texts) the index was built from

    @classmethod
    def build(cls, ids: list[str], vectors: np.ndarray, model: str, key: str) -> VectorIndex:
        if len(ids) != len(vectors):
            raise ValueError("ids and vectors differ in length")
        mat = normalise(vectors)
        index = faiss.IndexFlatIP(mat.shape[1])
        index.add(mat)
        return cls(list(ids), index, model, key)

    @property
    def dim(self) -> int:
        return self.index.d

    def __len__(self) -> int:
        return len(self.ids)

    def search(self, query_vector: Sequence[float], k: int, allowed: set[str] | None = None) -> list[tuple[str, float]]:
        """Top-k (chunk id, cosine) pairs. Cosine is clamped to [0, 1] (negative similarity means unrelated).
        `allowed` restricts results to a subset of ids (searches the whole index, then filters)."""
        if not self.ids or k <= 0:
            return []
        q = normalise(np.asarray(query_vector, dtype=np.float32))
        if q.shape[1] != self.dim:
            raise ValueError(f"query vector has dim {q.shape[1]}, index has {self.dim}")
        n = len(self.ids) if allowed is not None else min(k, len(self.ids))
        scores, idx = self.index.search(q, n)
        out: list[tuple[str, float]] = []
        for s, i in zip(scores[0], idx[0]):
            if i < 0:
                continue
            cid = self.ids[i]
            if allowed is not None and cid not in allowed:
                continue
            out.append((cid, min(1.0, max(0.0, float(s)))))
            if len(out) >= k:
                break
        return out


def index_key(model: str, items: list[tuple[str, str]]) -> str:
    h = hashlib.sha256(model.encode())
    for cid, th in sorted(items):
        h.update(f"{cid}\x00{th}\n".encode())
    return h.hexdigest()


class IndexCache:
    """Process-wide cache: one VectorIndex per project, rebuilt only when its key changes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_project: dict[str, VectorIndex] = {}

    def get(self, project_id: str, key: str, build: Callable[[], VectorIndex | None]) -> VectorIndex | None:
        with self._lock:
            cur = self._by_project.get(project_id)
            if cur is not None and cur.key == key:
                return cur
            built = build()
            if built is not None:
                self._by_project[project_id] = built
            return built

    def clear(self) -> None:
        with self._lock:
            self._by_project.clear()
