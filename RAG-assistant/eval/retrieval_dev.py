"""Dev-split retrieval metrics for embedding-configuration decisions (DEV ONLY).

    .venv\\Scripts\\python.exe -m eval.retrieval_dev --variants plain,prefixes

Builds an index over eval/corpus/docs per variant (data/eval_index_<variant>), runs the product's
dense retriever on every dev question and writes results/retrieval_dev.json with hit@k,
recall@k, MRR (answerable) and the max relevance score of every dev question (used by
calibrate.py for retrieval.min_relevance). The test split is never read.
"""

from __future__ import annotations

import argparse
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path

from rag_assistant.privacy import harden_env

harden_env()

from eval.common import DOCS_DIR, PROJECT, load_questions  # noqa: E402
from eval.metrics import hit_at_k, mrr, recall_at_k  # noqa: E402


def run_variant(name: str, k: int) -> dict:
    from rag_assistant.config import load_config
    from rag_assistant.embeddings import make_embeddings
    from rag_assistant.index import get_or_build_index
    from rag_assistant.retrieval import DenseRetriever

    cfg = load_config(overrides={"paths": {"docs_dir": str(DOCS_DIR), "index_dir": str(PROJECT / "data" / f"eval_index_{name}")},
                                 "embeddings": {"task_prefixes": name == "prefixes"}})
    emb = make_embeddings(cfg.embeddings)
    st = get_or_build_index(cfg, emb)
    retr = DenseRetriever(st.vectorstore, emb)
    rows = []
    for q in load_questions("dev"):
        chunks, _ = retr.retrieve(q["question"], k)
        got = [{"source": c.doc.metadata["source"], "page": c.doc.metadata.get("page")} for c in chunks]
        rows.append({
            "id": q["id"], "type": q["type"], "category": q["category"],
            "max_score": max((c.score for c in chunks), default=0.0),
            "hit": hit_at_k(got, q["gold_sources"]), "recall": recall_at_k(got, q["gold_sources"]),
            "mrr": mrr(got, q["gold_sources"]),
        })
    ans = [r for r in rows if r["type"] == "answerable"]
    return {
        "variant": name, "embedding_task_prefixes": name == "prefixes", "k": k, "n_dev": len(rows),
        "n_answerable": len(ans), "n_chunks": len(st.chunks),
        "hit_at_k": statistics.mean(r["hit"] for r in ans),
        "recall_at_k": statistics.mean(r["recall"] for r in ans),
        "mrr": statistics.mean(r["mrr"] for r in ans),
        "per_question": rows,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", default="plain,prefixes")
    ap.add_argument("--k", type=int, default=4)
    args = ap.parse_args(argv)
    out = {"created_at": datetime.now(timezone.utc).isoformat(), "split": "dev", "variants": {}}
    for v in args.variants.split(","):
        res = run_variant(v, args.k)
        out["variants"][v] = res
        print(f"{v}: hit@{args.k}={res['hit_at_k']:.3f} recall@{args.k}={res['recall_at_k']:.3f} "
              f"MRR={res['mrr']:.3f} (n={res['n_answerable']} answerable dev questions)")
    path = PROJECT / "results" / "retrieval_dev.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("wrote", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
