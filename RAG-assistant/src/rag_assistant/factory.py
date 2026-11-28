"""Wire real components into a pipeline (used by the CLI, the app and the benchmark)."""

from __future__ import annotations

from .config import AppConfig
from .embeddings import make_embeddings
from .generate import RAGPipeline
from .index import IndexState, get_or_build_index
from .llm import make_llm
from .retrieval import DenseRetriever


def make_checker(cfg: AppConfig, embeddings):
    """LettuceDetect-backed checker. Raises LettuceUnavailable if the model can't be loaded."""
    from .grounding.checker import GroundingChecker
    from .grounding.lettuce import get_detector

    return GroundingChecker(cfg.grounding, get_detector(cfg.grounding.lettuce_model, cfg.grounding.device), embeddings)


def build_pipeline(cfg: AppConfig, state: IndexState | None = None, embeddings=None, llm=None,
                   checker=None) -> tuple[RAGPipeline | None, IndexState | str]:
    from .grounding.lettuce import LettuceUnavailable

    embeddings = embeddings or make_embeddings(cfg.embeddings)
    if cfg.grounding.enabled and checker is None:
        try:
            checker = make_checker(cfg, embeddings)
        except LettuceUnavailable as e:
            return None, str(e)
    state = state or get_or_build_index(cfg, embeddings)
    if state.vectorstore is None:
        return None, "No documents indexed yet. Upload files and click Index."
    pipe = RAGPipeline(cfg, DenseRetriever(state.vectorstore, embeddings), llm or make_llm(cfg), checker)
    return pipe, state
