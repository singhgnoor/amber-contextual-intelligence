"""Calibrate grounding thresholds and the retrieval pre-gate on the DEV split (PRD §7.4.6).

    .venv\\Scripts\\python.exe -m eval.calibrate [--write-config]

Inputs : eval/verifier_set.jsonl (dev only), results/retrieval_dev.json (dev max scores).
Outputs: results/grounding_calibration.json; with --write-config also updates config.yaml.

Procedure (pre-specified here, before any test-split run):
  1. sim_threshold τ: grid 0.40..0.80 (step 0.05). For each τ, run the real checker (LettuceDetect,
     product embeddings) on every supported (label 0) and hallucinated (label 1) item and compute
     the AUROC of `risk`. Choose the τ with the highest AUROC (ties: the value closest to the
     default 0.55).
  2. thresholds.reject: among candidate thresholds, the one with the highest F1 for
     `risk >= reject` → hallucinated, subject to false-reject rate (supported items with
     risk >= reject) <= 10%.
  3. thresholds.flag: the largest threshold <= reject with recall >= 0.90 for hallucinated items.
  4. retrieval.min_relevance: over dev questions, the threshold on max retrieval score that
     maximises (answerable pass rate - unanswerable pass rate) subject to answerable pass
     rate >= 0.95.
  5. Report AUROC, precision, recall, F1, false-reject rate, mis-citation detection accuracy
     (mis_cited items whose moved sentence is verdict 'mis_cited' with corrected_labels equal to
     the true label(s), or contained in them) and checker latency.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
from datetime import datetime, timezone

from rag_assistant.privacy import harden_env

harden_env()

from eval.common import EVAL_DIR, PROJECT, RESULTS, sha256_file  # noqa: E402

TAU_GRID = [round(0.40 + 0.05 * i, 2) for i in range(9)]
MAX_FALSE_REJECT = 0.10
FLAG_RECALL = 0.90
MIN_ANSWERABLE_PASS = 0.95


class CachingDetector:
    """Memoises detector calls so the τ grid re-uses LettuceDetect spans (spans don't depend on τ)."""

    def __init__(self, det):
        self.det = det
        self.max_length = det.max_length
        self._cache: dict = {}
        self.calls = 0

    def count_tokens(self, context, question, answer):
        return self.det.count_tokens(context, question, answer)

    def predict_spans(self, context, question, answer):
        key = (tuple(context), question, answer)
        if key not in self._cache:
            self.calls += 1
            self._cache[key] = self.det.predict_spans(context, question, answer)
        return self._cache[key]


def to_chunks(ctx):
    from langchain_core.documents import Document

    from rag_assistant.citations import RetrievedChunk

    out = []
    for c in ctx:
        md = {"chunk_id": c["chunk_id"], "source": c["source"], "filename": c["filename"], "page": c.get("page"),
              "start_line": c.get("start_line"), "end_line": c.get("end_line")}
        out.append(RetrievedChunk(c["label"], Document(page_content=c["text"], metadata=md), c["score"]))
    return out


def auroc(scores, labels) -> float | None:
    from sklearn.metrics import roc_auc_score

    if len(set(labels)) < 2:
        return None
    return float(roc_auc_score(labels, scores))


def prf(scores, labels, thr):
    tp = sum(1 for s, y in zip(scores, labels) if y == 1 and s >= thr)
    fp = sum(1 for s, y in zip(scores, labels) if y == 0 and s >= thr)
    fn = sum(1 for s, y in zip(scores, labels) if y == 1 and s < thr)
    n0 = sum(1 for y in labels if y == 0)
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"threshold": thr, "precision": p, "recall": r, "f1": f1, "false_reject_rate": fp / n0 if n0 else 0.0,
            "tp": tp, "fp": fp, "fn": fn}


def candidate_thresholds(scores):
    grid = {round(0.05 * i, 2) for i in range(1, 20)}
    grid |= {round(s, 4) for s in scores if 0 < s <= 1}
    return sorted(grid)


def run_checker(items, gcfg, detector, semantic):
    from rag_assistant.grounding.checker import GroundingChecker

    ch = GroundingChecker(gcfg, detector, semantic.embeddings)
    ch.semantic = semantic  # share the embedding cache across the τ grid
    out = []
    for it in items:
        ver = ch.check(it["question"], it["answer"], to_chunks(it["context"]))
        out.append(ver)
    return out


def miscite_detected(item, ver) -> bool:
    mc = item["mis_cited"]
    fact = [s for s in ver.sentences if s.is_factual]
    # map by sentence order: the builder's sentence index refers to the reference sentences
    if mc["sentence_index"] >= len(fact):
        return False
    s = fact[mc["sentence_index"]]
    return s.verdict == "mis_cited" and bool(s.corrected_labels) and set(s.corrected_labels) <= set(mc["true_labels"])


def calibrate_min_relevance():
    data = json.loads((RESULTS / "retrieval_dev.json").read_text(encoding="utf-8"))
    rows = data["variants"]["plain"]["per_question"]
    ans = [r["max_score"] for r in rows if r["type"] == "answerable"]
    una = [r["max_score"] for r in rows if r["type"] == "unanswerable"]
    best = None
    for t in sorted({0.0, *ans, *una}):
        pa = sum(s >= t for s in ans) / len(ans)
        pu = sum(s >= t for s in una) / len(una)
        if pa >= MIN_ANSWERABLE_PASS and (best is None or (pa - pu) > best["j"] + 1e-12):
            best = {"threshold": t, "answerable_pass": pa, "unanswerable_pass": pu, "j": pa - pu}
    return best, {"answerable_max_scores": sorted(ans), "unanswerable_max_scores": sorted(una),
                  "n_answerable": len(ans), "n_unanswerable": len(una)}


def write_config(values: dict) -> None:
    path = PROJECT / "config.yaml"
    text = path.read_text(encoding="utf-8")
    subs = {
        r"(min_relevance:\s*)[0-9.]+(\s*#.*)?": rf"\g<1>{values['min_relevance']}        # calibrated on dev (results/grounding_calibration.json)",
        r"(sim_threshold:\s*)[0-9.]+(\s*#.*)?": rf"\g<1>{values['sim_threshold']}        # calibrated on dev (results/grounding_calibration.json)",
        r"(\n\s+flag:\s*)[0-9.]+": rf"\g<1>{values['flag']}",
        r"(\n\s+reject:\s*)[0-9.]+": rf"\g<1>{values['reject']}",
        r"(thresholds:\s*)#.*": r"\g<1># calibrated on the DEV split (results/grounding_calibration.json)",
    }
    for pat, rep in subs.items():
        text, n = re.subn(pat, rep, text, count=1)
        if n != 1:
            raise RuntimeError(f"could not update config.yaml for pattern {pat}")
    path.write_text(text, encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write-config", action="store_true")
    args = ap.parse_args(argv)

    from rag_assistant.config import load_config
    from rag_assistant.embeddings import make_embeddings
    from rag_assistant.grounding.heuristics import SemanticSupport
    from rag_assistant.grounding.lettuce import get_detector

    cfg = load_config()
    items = [json.loads(line) for line in (EVAL_DIR / "verifier_set.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(it["question_id"] for it in items)
    det = CachingDetector(get_detector(cfg.grounding.lettuce_model, cfg.grounding.device))
    semantic = SemanticSupport(make_embeddings(cfg.embeddings), cache_size=200000)
    binary = [it for it in items if it["label"] in (0, 1)]
    mis = [it for it in items if it["label"] == "mis_cited"]

    grid = []
    first_pass_latency = None
    for tau in TAU_GRID:
        g = cfg.grounding.model_copy(update={"sim_threshold": tau})
        vers = run_checker(binary + mis, g, det, semantic)
        if first_pass_latency is None:
            first_pass_latency = [sum(v.latency_ms.values()) for v in vers]
        bv, mv = vers[:len(binary)], vers[len(binary):]
        scores = [v.risk for v in bv]
        labels = [it["label"] for it in binary]
        grid.append({"sim_threshold": tau, "auroc": auroc(scores, labels),
                     "miscite_detection_accuracy": sum(miscite_detected(i, v) for i, v in zip(mis, mv)) / len(mis),
                     "scores": scores, "mis_risks": [v.risk for v in mv],
                     "skip_rate": sum(v.retrieved_check_skipped for v in bv + mv) / len(bv + mv)})
        print(f"tau={tau:.2f} AUROC={grid[-1]['auroc']:.3f} miscite_acc={grid[-1]['miscite_detection_accuracy']:.3f}")
    best = max(grid, key=lambda r: (r["auroc"] or 0, -abs(r["sim_threshold"] - 0.55)))
    scores, labels = best["scores"], [it["label"] for it in binary]
    cands = [prf(scores, labels, t) for t in candidate_thresholds(scores)]
    ok = [c for c in cands if c["false_reject_rate"] <= MAX_FALSE_REJECT]
    reject = max(ok, key=lambda c: (c["f1"], -c["threshold"])) if ok else max(cands, key=lambda c: c["threshold"])
    flags = [c for c in cands if c["recall"] >= FLAG_RECALL and c["threshold"] <= reject["threshold"]]
    flag = max(flags, key=lambda c: c["threshold"]) if flags else reject
    mr, mr_data = calibrate_min_relevance()

    chosen = {"sim_threshold": best["sim_threshold"], "reject": round(reject["threshold"], 4),
              "flag": round(flag["threshold"], 4), "min_relevance": round(mr["threshold"], 4)}
    result = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "split": "dev",
        "inputs": {"verifier_set": "eval/verifier_set.jsonl", "verifier_set_sha256": sha256_file(EVAL_DIR / "verifier_set.jsonl"),
                   "retrieval_dev": "results/retrieval_dev.json",
                   "questions_sha256": sha256_file(EVAL_DIR / "questions.jsonl")},
        "n_items": {"supported": labels.count(0), "hallucinated": labels.count(1), "mis_cited": len(mis)},
        "procedure": __doc__.split("Procedure")[1].strip(),
        "chosen": chosen,
        "previous_defaults": {"sim_threshold": 0.55, "flag": 0.30, "reject": 0.60, "min_relevance": 0.35},
        "sim_threshold_grid": [{k: v for k, v in r.items() if k not in ("scores", "mis_risks")} for r in grid],
        "at_chosen_sim_threshold": {
            "auroc": best["auroc"],
            "reject": reject, "flag": flag,
            "miscite_detection_accuracy": best["miscite_detection_accuracy"],
            "mis_cited_mean_risk": statistics.mean(best["mis_risks"]),
            "call_b_skip_rate": best["skip_rate"],
            "risk_supported": sorted(s for s, y in zip(scores, labels) if y == 0),
            "risk_hallucinated": sorted(s for s, y in zip(scores, labels) if y == 1),
        },
        "min_relevance": {**mr, **mr_data},
        "checker_latency_ms_first_pass": {
            "n": len(first_pass_latency), "mean": statistics.mean(first_pass_latency),
            "median": statistics.median(first_pass_latency), "max": max(first_pass_latency),
            "note": "heuristics + LettuceDetect (CPU) per verified answer; includes embedding calls to Ollama",
        },
        "lettuce_calls": det.calls,
        "config_updated": bool(args.write_config),
    }
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "grounding_calibration.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print("chosen:", chosen)
    print(f"reject: P={reject['precision']:.3f} R={reject['recall']:.3f} F1={reject['f1']:.3f} FRR={reject['false_reject_rate']:.3f}")
    print(f"flag:   P={flag['precision']:.3f} R={flag['recall']:.3f} FRR={flag['false_reject_rate']:.3f}")
    print(f"min_relevance: {mr}")
    if args.write_config:
        write_config(chosen)
        print("config.yaml updated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
