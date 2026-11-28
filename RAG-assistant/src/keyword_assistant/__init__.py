"""Keyword-search documentation assistant (baseline product, PRD §7.9).

Shares ingestion, chunking, prompts, citation parsing and the LLM settings with the main product;
differs only in retrieval (BM25) and in having no grounding checks, retry or citation correction.
Must not import rag_assistant.grounding or rag_assistant.retrieval (enforced by a test).
"""

__version__ = "1.0.0"
