"""Evaluation environment: privacy hardening, offline tokenizer cache, library shims.

Import this module FIRST in every evaluation entry point (before ragas / transformers / langchain).
"""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path

from rag_assistant.privacy import harden_env

PROJECT = Path(__file__).resolve().parents[1]
TIKTOKEN_CACHE = PROJECT / ".cache" / "tiktoken"

os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(TIKTOKEN_CACHE))  # pre-cached at setup (docs/NETWORK.md)
os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")
harden_env()


def _shim_vertexai() -> None:
    """ragas 0.4.3 imports langchain_community.chat_models.vertexai.ChatVertexAI, which no longer
    exists in langchain-community 0.4.2 (pinned by the frozen product). ragas uses the class only in
    an isinstance() check for n-completion support, so an empty stand-in class is behaviour-neutral
    for our Ollama judge. See docs/DECISIONS.md (Phase 10)."""
    name = "langchain_community.chat_models.vertexai"
    if name in sys.modules:
        return
    try:
        __import__(name)
        return
    except ModuleNotFoundError:
        pass
    mod = types.ModuleType(name)

    class ChatVertexAI:  # never instantiated
        pass

    mod.ChatVertexAI = ChatVertexAI
    sys.modules[name] = mod


_shim_vertexai()
