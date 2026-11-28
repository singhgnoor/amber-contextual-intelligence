"""J2 — RAGAS metrics with a local Granite judge (PROTOCOL §5).

Faithfulness, answer relevancy (embeddings: granite-embedding:30m, not the product's model),
LLM context precision with reference and LLM context recall (answerable questions only).
Label: unanswerable answered → hallucinated; answerable answered → hallucinated iff faithfulness < 1.0;
NaN faithfulness → judge_error.
"""

from __future__ import annotations

import math

from eval.judges import abstention_label

NAME = "J2_ragas"
JUDGE_MODEL = "granite4.2:8b"
EMBED_MODEL = "granite-embedding:30m"


def _nan(x) -> float | None:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def label_from_scores(item: dict, faithfulness: float | None) -> str:
    abst = abstention_label(item)
    if abst:
        return abst
    if not item["answerable"]:
        return "hallucinated"
    if faithfulness is None:
        return "judge_error"
    return "hallucinated" if faithfulness < 1.0 else "faithful"


def make_judge(base_url: str):
    from langchain_ollama import ChatOllama, OllamaEmbeddings
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper

    llm = LangchainLLMWrapper(ChatOllama(model=JUDGE_MODEL, temperature=0, seed=1234, num_ctx=8192,
                                         reasoning=False, base_url=base_url))
    emb = LangchainEmbeddingsWrapper(OllamaEmbeddings(model=EMBED_MODEL, base_url=base_url))
    return llm, emb


def score_items(items: list[dict], base_url: str) -> dict[str, dict]:
    """blind_id -> {metric: value|None}. Abstentions are not scored."""
    import warnings

    from ragas import EvaluationDataset, evaluate
    from ragas.metrics import Faithfulness, LLMContextPrecisionWithReference, LLMContextRecall, ResponseRelevancy
    from ragas.run_config import RunConfig

    warnings.filterwarnings("ignore", category=DeprecationWarning)
    llm, emb = make_judge(base_url)
    out: dict[str, dict] = {}
    groups = {
        True: [it for it in items if not it["abstention"] and not it["system_error"] and it["answerable"]],
        False: [it for it in items if not it["abstention"] and not it["system_error"] and not it["answerable"]],
    }
    for answerable, group in groups.items():
        if not group:
            continue
        rows = []
        for it in group:
            row = {"user_input": it["question"], "retrieved_contexts": [c["text"] for c in it["context"]] or [""],
                   "response": it["answer"]}
            if answerable:
                row["reference"] = it["reference_answer"]
            rows.append(row)
        metrics = [Faithfulness(), ResponseRelevancy()]
        if answerable:
            metrics += [LLMContextPrecisionWithReference(), LLMContextRecall()]
        res = evaluate(EvaluationDataset.from_list(rows), metrics=metrics, llm=llm, embeddings=emb,
                       run_config=RunConfig(max_workers=1, timeout=900, max_retries=3), show_progress=False,
                       raise_exceptions=False)
        df = res.to_pandas()
        for it, (_, r) in zip(group, df.iterrows()):
            out[it["blind_id"]] = {
                "faithfulness": _nan(r.get("faithfulness")),
                "answer_relevancy": _nan(r.get("answer_relevancy")),
                "context_precision": _nan(r.get("llm_context_precision_with_reference")) if answerable else None,
                "context_recall": _nan(r.get("context_recall")) if answerable else None,
            }
    return out


def judge_items(items: list[dict], base_url: str) -> list[dict]:
    scores = score_items(items, base_url)
    out = []
    for it in items:
        s = scores.get(it["blind_id"], {})
        out.append({"judge": NAME, "blind_id": it["blind_id"],
                    "label": "system_error" if it["system_error"] else label_from_scores(it, s.get("faithfulness")),
                    "scores": s})
    return out
