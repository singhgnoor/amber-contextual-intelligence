"""J1 — reference-based, deterministic: key-fact match + abstention correctness (PROTOCOL §5)."""

from __future__ import annotations

from eval.judges import abstention_label
from eval.metrics import key_fact_accuracy

NAME = "J1_reference"


def judge_item(item: dict, question: dict) -> dict:
    abst = abstention_label(item)
    kfa = None if item["abstention"] or not question["key_facts"] else key_fact_accuracy(item["answer"], question["key_facts"])
    if abst:
        label = abst
    elif not item["answerable"]:
        label = "hallucinated"  # answered an unanswerable question with content
    else:
        label = "faithful"  # J1 cannot detect unsupported claims; key-fact accuracy reported separately
    return {"judge": NAME, "blind_id": item["blind_id"], "label": label, "scores": {"key_fact_accuracy": kfa}}
