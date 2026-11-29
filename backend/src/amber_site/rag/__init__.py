"""Retrieval for site data: documents with file/line provenance, clause-level spec chunks, label-aware
hybrid search (exact labels + BM25 + FAISS), and a LettuceDetect grounding check on model-written prose.

Ported from the separate RAG-assistant project (loader, FAISS index, grounding check, eval metrics) and
reshaped for this product: specs are split by clause, tables never enter the index (they are queried
with SQL), and every hit says why it was found.
"""
