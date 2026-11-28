"""Test doubles: a recording fake chat model, a keyword-hashing embedding, a fixed retriever."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Callable

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.messages import AIMessageChunk

from rag_assistant.citations import RetrievedChunk, label_chunks


class FakeChat:
    """Streams scripted responses token by token and records every call's messages."""

    def __init__(self, responses: list[str | Callable[[list], str]]):
        self.responses = list(responses)
        self.calls: list[list] = []

    def _text(self, messages) -> str:
        r = self.responses[min(len(self.calls) - 1, len(self.responses) - 1)]
        return r(messages) if callable(r) else r

    def stream(self, messages):
        self.calls.append(messages)
        text = self._text(messages)
        for tok in re.findall(r"\S+\s*|\s+", text):
            yield AIMessageChunk(content=tok)
        yield AIMessageChunk(content="", usage_metadata={"input_tokens": 1, "output_tokens": len(text.split()),
                                                         "total_tokens": 1 + len(text.split())})

    def invoke(self, messages):
        return "".join(c.content for c in self.stream(messages))


class KeywordEmbeddings(Embeddings):
    """Deterministic bag-of-words hashing embedding: texts sharing words are similar."""

    STOP = {"the", "a", "an", "is", "of", "to", "and", "in", "on", "for", "with", "it", "how", "do", "i",
            "what", "which", "are", "be", "by", "from", "at", "as", "this", "that"}

    def __init__(self, dim: int = 256):
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for w in re.findall(r"[a-z0-9]+(?:\.[0-9]+)*", text.lower()):
            if w in self.STOP:
                continue
            h = int(hashlib.md5(w.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)


def doc(text: str, source: str = "doc.md", idx: int = 0, page=None, start_line=1, **extra) -> Document:
    md = {
        "chunk_id": f"{'ab' * 8}:{idx:04d}", "source": source, "filename": source.split("/")[-1],
        "file_type": "md", "language": None, "page": page,
        "start_line": None if page is not None else start_line,
        "end_line": None if page is not None else start_line + text.count("\n"),
        "section": None, "chunk_index": idx, "file_sha256": "ab" * 32, "char_len": len(text),
    }
    md.update(extra)
    return Document(page_content=text, metadata=md)


class FixedRetriever:
    def __init__(self, pairs: list[tuple[Document, float]]):
        self.pairs = pairs
        self.calls: list[tuple[str, int]] = []

    def retrieve(self, question: str, k: int) -> tuple[list[RetrievedChunk], dict[str, float]]:
        self.calls.append((question, k))
        return label_chunks(self.pairs[:k]), {"embed": 0.1, "search": 0.1}


class FailingRetriever:
    def __init__(self, exc: BaseException):
        self.exc = exc

    def retrieve(self, question, k):
        raise self.exc


FOUR_CHUNKS = [
    (doc("Foo CLI requires Python 3.11 or newer on Windows.", "guides/install.md", 0), 0.82),
    (doc("Install it with `pip install foo-cli` from a virtual environment.", "guides/install.md", 1), 0.74),
    (doc("The `--workers` flag sets the number of parallel workers; the default is 4.", "guides/config.md", 2), 0.55),
    (doc("Backups are encrypted with AES-256.", "manual.pdf", 3, page=2), 0.41),
]
