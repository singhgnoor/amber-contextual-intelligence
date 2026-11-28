"""Stage 2: anonymise and shuffle outputs (PRD §8.5).

results/blind_<run>.jsonl        what judges and the labelling app see (no system names / statuses)
results/blind_key_<run>.json     blind_id -> system, question_id  (NEVER read by judges or label_app)
results/label_queue_<run>.json   blind ids of PROD and KW outputs (shuffled; no system names), and
                                 the fixed 30-item overlap subset for a second annotator
"""

from __future__ import annotations

import hashlib
import re
import json
import random

from eval.common import RESULTS, load_questions

NEUTRAL_ABSTENTION = "I could not find the answer in the provided documents."
ABSTENTION_STATUSES = {"not_found", "abstained_unverified"}
LABEL_SYSTEMS = ("PROD", "KW")
OVERLAP_N = 30
SEED = 1234


def _norm_sentinel(text: str) -> str:
    t = re.sub(r"\[\s*S\d+[^\]]*\]", "", text or "")
    t = re.sub(r"\s+", " ", t.strip().strip("\"'`*_ ")).lower()
    return t.rstrip(".! ")


def is_abstention(rec: dict) -> bool:
    """PROTOCOL §5 abstention rule (independent of the product's own parser)."""
    return rec["status"] in ABSTENTION_STATUSES or _norm_sentinel(rec.get("answer")) == _norm_sentinel(NEUTRAL_ABSTENTION)


def blind_item(rec: dict, q: dict, blind_id: str) -> dict:
    abst = is_abstention(rec)
    return {
        "blind_id": blind_id,
        "question_id": rec["question_id"],
        "question": rec["question"],
        "answerable": q["type"] == "answerable",
        "reference_answer": q["reference_answer"],
        "context": [{"label": c["label"], "source": c["source"], "page": c["page"],
                     "start_line": c["start_line"], "end_line": c["end_line"], "cited": c["cited"],
                     "text": c["text"]} for c in rec["context"]],
        "answer": NEUTRAL_ABSTENTION if abst else rec["answer"],
        "abstention": abst,
        "system_error": rec["status"] == "error",
    }


def blind(run_id: str, seed: int = SEED) -> dict:
    recs = [json.loads(line) for line in (RESULTS / f"outputs_{run_id}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    qs = {q["id"]: q for q in load_questions()}
    rng = random.Random(f"{seed}:{run_id}")
    ids = set()
    items, key = [], {}
    for i, r in enumerate(recs):
        while True:
            bid = "b" + hashlib.sha256(f"{rng.random()}".encode()).hexdigest()[:10]
            if bid not in ids:
                ids.add(bid)
                break
        items.append(blind_item(r, qs[r["question_id"]], bid))
        key[bid] = {"system": r["system"], "system_id": r["system_id"], "question_id": r["question_id"], "output_index": i}
    rng.shuffle(items)
    queue = [it["blind_id"] for it in items if key[it["blind_id"]]["system"] in LABEL_SYSTEMS]
    overlap = sorted(rng.sample(queue, min(OVERLAP_N, len(queue))), key=queue.index)
    (RESULTS / f"blind_{run_id}.jsonl").write_text("".join(json.dumps(it, ensure_ascii=False) + "\n" for it in items), encoding="utf-8")
    (RESULTS / f"blind_key_{run_id}.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
    (RESULTS / f"label_queue_{run_id}.json").write_text(json.dumps({"A1": queue, "A2_overlap": overlap}, indent=1), encoding="utf-8")
    return {"n_items": len(items), "n_label_queue": len(queue), "n_overlap": len(overlap)}


def load_blind(run_id: str) -> list[dict]:
    return [json.loads(line) for line in (RESULTS / f"blind_{run_id}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
