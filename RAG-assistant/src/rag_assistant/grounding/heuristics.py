"""Model-free checks of an answer sentence against its cited chunks (PRD §7.4.3).

Literal check: numbers, versions, paths, URLs, CLI flags and `code` spans must appear verbatim.
Semantic support: max cosine(sentence, chunk sentences) ≥ sim_threshold, with the product's
own embedding model (no new model).
"""

from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np
from langchain_core.embeddings import Embeddings

from .sentences import split_chunk_sentences

_BULLET_PREFIX = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
_BACKTICK = re.compile(r"`([^`\n]+)`")
_URL = re.compile(r"https?://[^\s<>()\[\]`\"']+")
_FLAG = re.compile(r"(?<![\w-])(--?[A-Za-z][\w-]*)")
_PATH = re.compile(r"(?<![\w@])((?:~|\.{1,2})?(?:[\w.-]+)?(?:[/\\][\w.-]+)+[/\\]?|[\w-]+\.(?:py|md|txt|json|ya?ml|toml|"
                   r"cfg|ini|sh|ps1|bat|exe|js|ts|java|go|rs|c|cpp|h|cs|pdf|csv|log|lock|html|xml))(?![\w])")
_NUMBER = re.compile(r"(?<![\w.])v?\d+(?:[.,]\d+)*(?![\w])")


def _ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def extract_literals(sentence: str) -> list[str]:
    """Literal tokens that must appear verbatim in the supporting text."""
    s = _BULLET_PREFIX.sub("", sentence)
    found: list[str] = []
    code = [_ws(m) for m in _BACKTICK.findall(s)]
    found.extend(code)
    rest = _BACKTICK.sub(" ", s)
    urls = _URL.findall(rest)
    found.extend(u.rstrip(".,;:") for u in urls)
    rest = _URL.sub(" ", rest)
    found.extend(_FLAG.findall(rest))
    found.extend(p.rstrip(".") for p in _PATH.findall(rest) if not re.fullmatch(r"[\d.,/]+", p))
    rest2 = _PATH.sub(" ", rest)
    found.extend(n.rstrip(".,") for n in _NUMBER.findall(rest2))
    out: list[str] = []
    for f in found:
        if f and f not in out:
            out.append(f)
    return out


def _number_in(lit: str, text: str) -> bool:
    core = lit.lstrip("vV")
    return re.search(rf"(?<![\w.]){re.escape(core)}(?![\w]|\.\d)", text) is not None or \
        re.search(rf"(?<![\w.])v{re.escape(core)}(?![\w]|\.\d)", text, re.I) is not None


def literal_in(lit: str, text: str) -> bool:
    """Verbatim (whitespace-normalised) occurrence with token boundaries, so `pip install foo`
    does not match inside `pip install foo-cli` and 3.1 does not match 3.11."""
    t = _ws(text)
    lit = _ws(lit)
    if _NUMBER.fullmatch(lit):
        return _number_in(lit, t)
    pat = re.escape(lit)
    if re.match(r"[\w]", lit):
        pat = r"(?<![\w-])" + pat
    if re.search(r"[\w]$", lit):
        pat = pat + r"(?![\w-]|\.\w)"
    if re.search(pat, t):
        return True
    # case-insensitive fallback for prose-like literals (paths, URLs); flags/code stay exact
    return not lit.startswith("-") and re.search(pat, t, re.I) is not None


def literal_check(sentence: str, texts: list[str]) -> tuple[bool, list[str]]:
    """(ok, missing literals). Each literal must appear in at least one of the texts."""
    missing = [lit for lit in extract_literals(sentence) if not any(literal_in(lit, t) for t in texts)]
    return not missing, missing


@dataclass
class SemanticScore:
    best: float
    best_index: int  # index into the texts list


class SemanticSupport:
    """Cosine similarity between an answer sentence and the sentences of chunks (cached)."""

    def __init__(self, embeddings: Embeddings, cache_size: int = 4096):
        self.embeddings = embeddings
        self._cache: OrderedDict[str, np.ndarray] = OrderedDict()
        self.cache_size = cache_size

    def _embed(self, texts: list[str]) -> list[np.ndarray]:
        keys = [hashlib.sha1(t.encode("utf-8")).hexdigest() for t in texts]
        todo = [t for t, k in zip(texts, keys) if k not in self._cache]
        todo = list(dict.fromkeys(todo))
        if todo:
            vecs = self.embeddings.embed_documents(todo)
            for t, v in zip(todo, vecs):
                a = np.asarray(v, dtype=np.float32)
                n = float(np.linalg.norm(a)) or 1.0
                self._cache[hashlib.sha1(t.encode("utf-8")).hexdigest()] = a / n
                while len(self._cache) > self.cache_size:
                    self._cache.popitem(last=False)
        out = []
        for k in keys:
            self._cache.move_to_end(k)
            out.append(self._cache[k])
        return out

    def warm(self, sentences: list[str], chunk_texts: list[str]) -> None:
        """Embed every sentence and chunk unit in a single batched call (one Ollama request)."""
        self._embed(list(sentences) + [u for t in chunk_texts for u in self.units(t)])

    @staticmethod
    def units(chunk_text: str) -> list[str]:
        """Chunk sentences plus adjacent pairs (an answer sentence may merge two)."""
        sents = split_chunk_sentences(chunk_text) or [chunk_text]
        pairs = [f"{a} {b}" for a, b in zip(sents, sents[1:])]
        return sents + pairs

    def max_similarity(self, sentence: str, chunk_texts: list[str]) -> SemanticScore:
        """Best cosine over the units of each chunk; best_index = which chunk."""
        if not chunk_texts:
            return SemanticScore(0.0, -1)
        unit_lists = [self.units(t) for t in chunk_texts]
        flat = [u for us in unit_lists for u in us]
        vecs = self._embed([sentence] + flat)
        q, rest = vecs[0], vecs[1:]
        best, best_i, pos = -1.0, -1, 0
        for ci, us in enumerate(unit_lists):
            for _ in us:
                sim = float(np.dot(q, rest[pos]))
                pos += 1
                if sim > best:
                    best, best_i = sim, ci
        return SemanticScore(best, best_i)

    def per_chunk(self, sentence: str, chunk_texts: list[str]) -> list[float]:
        return [self.max_similarity(sentence, [t]).best for t in chunk_texts]
