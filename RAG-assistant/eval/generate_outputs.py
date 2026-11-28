"""Stage 1: run every system on every question of a split and save raw outputs (PRD §8.5).

Writes results/outputs_<run>.jsonl and results/run_<run>_meta.json. Runs under the network guard.
The product classes are used unchanged; ablations are configuration overrides (PROTOCOL §3).
"""

from __future__ import annotations

import eval.env  # noqa: F401  (must be first: privacy env, tiktoken cache, shims)

import json
import logging
import subprocess
import time
from datetime import datetime, timezone

from eval.common import DOCS_DIR, EVAL_DIR, PROJECT, RESULTS, load_questions, sha256_file

log = logging.getLogger("eval.generate")
SYSTEMS = ("KW", "PROD", "ABL-1", "ABL-2")


def eval_config(**over):
    from rag_assistant.config import load_config

    base = {"paths": {"docs_dir": str(DOCS_DIR), "index_dir": str(PROJECT / "data" / "eval_index_plain")},
            "llm": {"profile": "default"}}
    for k, v in over.items():
        base[k] = {**base.get(k, {}), **v}
    return load_config(overrides=base)


def build_systems(names, llm=None, checker=None, embeddings=None):
    """name -> object with .ask(question) -> Answer."""
    from keyword_assistant.bm25_index import get_or_build as kw_get_or_build
    from keyword_assistant.pipeline import BM25Retriever, KeywordPipeline
    from rag_assistant.embeddings import make_embeddings
    from rag_assistant.factory import make_checker
    from rag_assistant.generate import SYSTEM_ID, RAGPipeline
    from rag_assistant.index import get_or_build_index
    from rag_assistant.llm import make_llm
    from rag_assistant.retrieval import DenseRetriever

    cfg = eval_config()
    emb = embeddings or make_embeddings(cfg.embeddings)
    llm = llm or make_llm(cfg)
    out = {}
    need_dense = any(n in ("PROD", "ABL-1") for n in names)
    need_kw = any(n in ("KW", "ABL-2") for n in names)
    need_checker = any(n in ("PROD", "ABL-2") for n in names)
    dense = DenseRetriever(get_or_build_index(cfg, emb).vectorstore, emb) if need_dense else None
    bm25 = BM25Retriever(kw_get_or_build(cfg)[0]) if need_kw else None
    chk = (checker or make_checker(cfg, emb)) if need_checker else None
    for n in names:
        if n == "PROD":
            out[n] = RAGPipeline(cfg, dense, llm, chk)  # system id: rag_assistant@1.0.0
        elif n == "ABL-1":
            c = eval_config(grounding={"enabled": False})
            out[n] = RAGPipeline(c, dense, llm, None, system=f"ABL-1[{SYSTEM_ID}, grounding off]")
        elif n == "KW":
            out[n] = KeywordPipeline(cfg, bm25, llm)
        elif n == "ABL-2":
            c = eval_config(retrieval={"min_relevance": -1.0})
            out[n] = RAGPipeline(c, bm25, llm, chk, system=f"ABL-2[BM25 + {SYSTEM_ID} checks]")
        else:
            raise ValueError(f"unknown system {n}")
    return out, cfg


def to_record(run_id, sysname, q, ans) -> dict:
    from rag_assistant.citations import all_label_mentions, parse_labels

    ver = ans.verification
    return {
        "run_id": run_id, "system": sysname, "system_id": ans.system,
        "question_id": q["id"], "split": q["split"], "type": q["type"], "category": q["category"],
        "question": q["question"],
        "answer": ans.text, "raw_text": ans.raw_text, "status": ans.status, "retried": ans.retried,
        "notes": ans.notes, "invalid_citations": ans.invalid_citations,
        "cited_labels": parse_labels(ans.text), "raw_citation_mentions": all_label_mentions(ans.raw_text),
        "context": [{"label": s.label, "chunk_id": s.chunk_id, "source": s.source, "page": s.page,
                     "start_line": s.start_line, "end_line": s.end_line, "score": s.score, "cited": s.cited,
                     "excerpt": s.excerpt, "text": s.text} for s in ans.sources],
        "verification": None if ver is None else {
            "risk": ver.risk, "retrieved_check_skipped": ver.retrieved_check_skipped, "truncated": ver.truncated,
            "sentences": [{"text": s.text, "factual": s.is_factual, "verdict": s.verdict,
                           "corrected_labels": s.corrected_labels, "reasons": s.reasons} for s in ver.sentences]},
        "attempts": ans.attempts, "timings_ms": ans.timings_ms, "tokens_out": ans.tokens_out,
        "dropped_chunks": ans.dropped_chunks,
    }


def ollama_digests(base_url: str) -> dict:
    import urllib.request

    tags = json.load(urllib.request.urlopen(base_url + "/api/tags", timeout=10)).get("models", [])
    return {m["name"]: m["digest"] for m in tags}


def run_meta(run_id, split, systems, cfg) -> dict:
    from importlib import metadata

    git = subprocess.run(["git", "-C", str(PROJECT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    return {
        "run_id": run_id, "split": split, "systems": list(systems),
        "started_at": datetime.now(timezone.utc).isoformat(), "git_commit": git,
        "protocol_sha256": sha256_file(EVAL_DIR / "PROTOCOL.md"),
        "questions_sha256": sha256_file(EVAL_DIR / "questions.jsonl"),
        "config_yaml_sha256": sha256_file(PROJECT / "config.yaml"),
        "product_freeze": json.loads((RESULTS / "product_freeze.json").read_text(encoding="utf-8"))["source_tree_sha256"],
        "corpus_source_sha256": sha256_file(EVAL_DIR / "corpus" / "SOURCE.md"),
        "generator": cfg.llm.active.model, "model_digests": ollama_digests(cfg.llm.base_url),
        "library_versions": {n: metadata.version(n) for n in ("langchain-core", "langchain-community",
                                                                "lettucedetect", "rank-bm25", "ragas")},
    }


def generate(split: str, systems, run_id: str, limit: int | None = None, guard: bool = True) -> dict:
    from rag_assistant.privacy import network_guard

    qs = load_questions(split)[:limit]
    out_path = RESULTS / f"outputs_{run_id}.jsonl"
    attempts: list = []
    with network_guard(attempts) if guard else _null():
        for m in ("granite4.2:8b", "granite4.1-guardian:8b", "llama3.2:3b"):
            subprocess.run(["ollama", "stop", m], capture_output=True)
        pipes, cfg = build_systems(systems)
        meta = run_meta(run_id, split, systems, cfg)
        n = 0
        with out_path.open("w", encoding="utf-8") as f:
            for sysname in systems:
                for q in qs:
                    t = time.perf_counter()
                    ans = pipes[sysname].ask(q["question"])
                    rec = to_record(run_id, sysname, q, ans)
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    f.flush()
                    n += 1
                    log.info("%s %s %s %.1fs", sysname, q["id"], ans.status, time.perf_counter() - t)
    meta.update({"finished_at": datetime.now(timezone.utc).isoformat(), "n_outputs": n,
                 "network_guard": guard, "blocked_network_attempts": attempts})
    (RESULTS / f"run_{run_id}_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    if attempts:
        raise RuntimeError(f"network guard blocked {len(attempts)} non-loopback attempts: {attempts[:3]}")
    return meta


class _null:
    def __enter__(self):
        return None

    def __exit__(self, *a):
        return False
