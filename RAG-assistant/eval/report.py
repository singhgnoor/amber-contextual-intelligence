"""Stage 4–5: unblind, validate judges against humans, aggregate, test, report (PROTOCOL §6–§9).

    .venv\\Scripts\\python.exe -m eval.report --run <run_id>

Writes results/eval_<run>_summary.json and results/eval_<run>_report.md. Every number comes from
the run's outputs/judgments/human-label files; nothing is typed by hand.
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import random
import statistics
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from eval import stats
from eval.blind import load_blind
from eval.common import EVAL_DIR, PROJECT, RESULTS, load_questions, sha256_file
from eval.judge import load_judgments
from eval.metrics import (
    citation_precision, citation_validity, hit_at_k, key_fact_accuracy, matches_gold, mrr, recall_at_k,
)

JUDGES = ("J1_reference", "J2_ragas", "J3_guardian")
HUMAN = "J4_human_A1"
SYSTEM_ORDER = ("KW", "PROD", "ABL-1", "ABL-2")
COMPARISONS = [("KW", "PROD"), ("KW", "ABL-1"), ("KW", "ABL-2"), ("ABL-1", "PROD")]
ERRORS = {"judge_error", "system_error"}


def _load(run_id):
    items = {it["blind_id"]: it for it in load_blind(run_id)}
    key = json.loads((RESULTS / f"blind_key_{run_id}.json").read_text(encoding="utf-8"))
    outputs = [json.loads(line) for line in (RESULTS / f"outputs_{run_id}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    meta = json.loads((RESULTS / f"run_{run_id}_meta.json").read_text(encoding="utf-8"))
    judg = load_judgments(run_id)
    humans = []
    hp = RESULTS / f"human_labels_{run_id}.csv"
    if hp.exists():
        with hp.open(encoding="utf-8", newline="") as f:
            humans = list(csv.DictReader(f))
    return items, key, outputs, meta, judg, humans


def build_table(run_id):
    """rows[(system, question_id)] = {labels: {judge: label}, scores: {...}, output: rec, item: blind}"""
    items, key, outputs, meta, judg, humans = _load(run_id)
    rows = {}
    for bid, k in key.items():
        rows[(k["system"], k["question_id"])] = {"blind_id": bid, "item": items[bid], "output": outputs[k["output_index"]],
                                                 "labels": {}, "scores": {}, "notes": {}}
    by_bid = {r["blind_id"]: r for r in rows.values()}
    for j in judg:
        r = by_bid[j["blind_id"]]
        r["labels"][j["judge"]] = j["label"]
        r["scores"].update({f"{j['judge']}:{k}": v for k, v in (j.get("scores") or {}).items()})
    for h in humans:
        if h["blind_id"] in by_bid:
            name = f"J4_human_{h['annotator']}"
            by_bid[h["blind_id"]]["labels"][name] = h["label"]
            by_bid[h["blind_id"]]["notes"][name] = h.get("note", "")
    return rows, meta, humans


def system_metrics(rows, system, qids, qs) -> dict:
    out = {}
    recs = [rows[(system, q)] for q in qids if (system, q) in rows]
    ans_q = [q for q in qids if qs[q]["type"] == "answerable"]
    # retrieval (rank = label order S1..)
    hits, recs_k, mrrs = [], [], []
    for q in ans_q:
        ctx = sorted(rows[(system, q)]["output"]["context"], key=lambda c: int(c["label"][1:]))
        got = [{"source": c["source"], "page": c["page"]} for c in ctx]
        hits.append(hit_at_k(got, qs[q]["gold_sources"]))
        recs_k.append(recall_at_k(got, qs[q]["gold_sources"]))
        mrrs.append(mrr(got, qs[q]["gold_sources"]))
    out["retrieval"] = {"n_answerable": len(ans_q), "hit_at_k": stats.rate_ci(hits),
                        "recall_at_k_mean": statistics.mean(recs_k) if recs_k else None,
                        "mrr_mean": statistics.mean(mrrs) if mrrs else None}
    cv, cp, kfa = [], [], []
    for r in recs:
        o = r["output"]
        labels = [c["label"] for c in o["context"]]
        v = citation_validity(o["raw_citation_mentions"], labels)
        if v is not None:
            cv.append(v)
        q = qs[o["question_id"]]
        if q["type"] == "answerable":
            cited = [{"source": c["source"], "page": c["page"]} for c in o["context"] if c["cited"]]
            p = citation_precision(cited, q["gold_sources"])
            if p is not None:
                cp.append(p)
            kfa.append(0 if r["item"]["abstention"] else (key_fact_accuracy(o["answer"], q["key_facts"]) or 0))
    out["citation_validity_mean"] = statistics.mean(cv) if cv else None
    out["citation_validity_n"] = len(cv)
    out["citation_precision_mean"] = statistics.mean(cp) if cp else None
    out["citation_precision_n"] = len(cp)
    out["key_fact_accuracy"] = stats.rate_ci(kfa)
    totals = [r["output"]["timings_ms"].get("total") for r in recs if r["output"]["timings_ms"].get("total") is not None]
    out["latency_total_ms_median"] = statistics.median(totals) if totals else None
    out["retry_rate"] = stats.rate_ci([int(r["output"]["retried"]) for r in recs])
    out["status_counts"] = dict(Counter(r["output"]["status"] for r in recs))
    for m in ("answer_relevancy", "context_precision", "context_recall", "faithfulness"):
        vals = [r["scores"].get(f"J2_ragas:{m}") for r in recs]
        vals = [v for v in vals if v is not None]
        out[f"ragas_{m}_mean"] = statistics.mean(vals) if vals else None
        out[f"ragas_{m}_n"] = len(vals)
    gp = [r["scores"].get("J3_guardian:p_ungrounded") for r in recs]
    gp = [v for v in gp if v is not None]
    out["guardian_p_ungrounded_mean"] = statistics.mean(gp) if gp else None
    return out


def rates(rows, system, judge, qids, qs) -> dict | None:
    labs = [(q, rows[(system, q)]["labels"].get(judge)) for q in qids if (system, q) in rows]
    labs = [(q, l) for q, l in labs if l is not None]
    if not labs:
        return None
    valid = [(q, l) for q, l in labs if l not in ERRORS]
    ans = [(q, l) for q, l in valid if qs[q]["type"] == "answerable"]
    una = [(q, l) for q, l in valid if qs[q]["type"] == "unanswerable"]
    return {
        "n_labelled": len(labs), "n_errors": len(labs) - len(valid),
        "label_counts": dict(Counter(l for _, l in labs)),
        "hallucination": stats.rate_ci([int(l == "hallucinated") for _, l in valid]),
        "hallucination_answerable": stats.rate_ci([int(l == "hallucinated") for _, l in ans]),
        "hallucination_unanswerable": stats.rate_ci([int(l == "hallucinated") for _, l in una]),
        "over_refusal": stats.rate_ci([int(l == "over_refusal") for _, l in ans]),
        "correct_abstention_unanswerable": stats.rate_ci([int(l == "correct_abstention") for _, l in una]),
    }


def compare(rows, a, b, judge, qids) -> dict | None:
    pairs = []
    for q in qids:
        la, lb = rows.get((a, q), {}).get("labels", {}).get(judge), rows.get((b, q), {}).get("labels", {}).get(judge)
        if la is None or lb is None or la in ERRORS or lb in ERRORS:
            continue
        pairs.append((int(la == "hallucinated"), int(lb == "hallucinated")))
    if not pairs:
        return None
    xa, xb = [p[0] for p in pairs], [p[1] for p in pairs]
    ra, rb = sum(xa) / len(xa), sum(xb) / len(xb)
    return {"n_pairs": len(pairs), f"{a}_count": sum(xa), f"{b}_count": sum(xb),
            "mcnemar": stats.mcnemar_exact(xa, xb), "diff_ci": stats.paired_diff_ci(xa, xb),
            "relative_reduction": stats.relative_reduction(ra, rb)}


def wilcoxon_scores(rows, a, b, score, qids, qs, answerable_only) -> dict:
    xa, xb = [], []
    for q in qids:
        if answerable_only and qs[q]["type"] != "answerable":
            continue
        va = rows.get((a, q), {}).get("scores", {}).get(score)
        vb = rows.get((b, q), {}).get("scores", {}).get(score)
        if va is not None and vb is not None:
            xa.append(va)
            xb.append(vb)
    return stats.wilcoxon_paired(xa, xb)


def judge_validation(rows) -> dict:
    out = {}
    labelled = [r for r in rows.values() if HUMAN in r["labels"]]
    human = [r["labels"][HUMAN] for r in labelled]
    for j in JUDGES:
        pairs = [(r["labels"].get(j), r["labels"][HUMAN]) for r in labelled
                 if r["labels"].get(j) is not None and r["labels"].get(j) not in ERRORS]
        out[j] = stats.agreement([p[0] for p in pairs], [p[1] for p in pairs]) if pairs else {"n": 0, "reliable": False}
    a2 = [(r["labels"][HUMAN], r["labels"]["J4_human_A2"]) for r in labelled if "J4_human_A2" in r["labels"]]
    out["human_A1_vs_A2"] = ({"n": len(a2), "kappa": stats.cohen_kappa([p[0] for p in a2], [p[1] for p in a2]),
                              "accuracy": sum(x == y for x, y in a2) / len(a2)} if a2 else {"n": 0})
    out["n_human_labelled"] = len(human)
    return out


def decision(comparisons, validation, n) -> dict:
    """PROTOCOL §8."""
    prim = comparisons.get(HUMAN)
    basis, ok_dir, ok_p, ok_ci = None, False, False, False
    if prim:
        basis = [HUMAN]
        c = prim
        ok_dir = c["diff_ci"]["diff"] > 0
        ok_p = c["mcnemar"]["p_value"] < 0.05
        ok_ci = c["diff_ci"]["ci_low"] > 0
    else:
        reliable = [j for j in JUDGES if validation.get(j, {}).get("reliable")]
        basis = reliable
        cs = [comparisons.get(j) for j in reliable if comparisons.get(j)]
        if cs:
            ok_dir = all(c["diff_ci"]["diff"] > 0 for c in cs)
            ok_p = all(c["mcnemar"]["p_value"] < 0.05 for c in cs)
            ok_ci = all(c["diff_ci"]["ci_low"] > 0 for c in cs)
    claim = bool(basis) and ok_dir and ok_p and ok_ci
    text = ("PROD hallucinates less than KW on this test set" if claim
            else f"no statistically reliable difference on this test set (n={n})")
    return {"basis": basis, "direction_ok": ok_dir, "p_below_0_05": ok_p, "ci_excludes_0": ok_ci,
            "claim": claim, "statement": text}


def error_analysis(rows, qids, qs, seed=1234) -> dict:
    def cause(r):
        o, q = r["output"], qs[r["output"]["question_id"]]
        note = (r["notes"].get(HUMAN) or "").lower()
        if "judge error" in note or "doubtful" in note:
            return "judge error"
        if q["type"] == "unanswerable":
            return "answered unanswerable"
        ctx = o["context"]
        gold_hit = [c for c in ctx if any(matches_gold({"source": c["source"], "page": c["page"]}, g) for g in q["gold_sources"])]
        if not gold_hit:
            return "retrieval miss"
        cited_nongold = [c for c in ctx if c["cited"] and c not in gold_hit]
        if o["invalid_citations"] or (cited_nongold and not any(c["cited"] for c in gold_hit)):
            return "mis-citation"
        return "right chunk but unsupported claim"

    out = {}
    for system, sample in (("PROD", None), ("KW", 10)):
        hall = [rows[(system, q)] for q in qids if rows.get((system, q), {}).get("labels", {}).get(HUMAN) == "hallucinated"]
        if sample is not None and len(hall) > sample:
            hall = random.Random(seed).sample(hall, sample)
        out[system] = {"n": len(hall), "causes": dict(Counter(cause(r) for r in hall)),
                       "items": [{"question_id": r["output"]["question_id"], "cause": cause(r),
                                  "note": r["notes"].get(HUMAN, "")} for r in hall]}
    return out


def environment(meta) -> dict:
    from importlib import metadata

    env = {"python": sys.version.split()[0], "os": platform.platform(), "hardware": None}
    lat = sorted(RESULTS.glob("latency_PROD_default_*.json"))
    if lat:
        e = json.loads(lat[-1].read_text(encoding="utf-8"))["environment"]
        env["hardware"] = {k: e.get(k) for k in ("cpu", "ram_bytes", "gpu", "ollama_version")}
    env["packages"] = {n: metadata.version(n) for n in ("langchain-core", "langchain-community", "langchain-ollama",
                                                          "faiss-cpu", "lettucedetect", "torch", "transformers",
                                                          "rank-bm25", "ragas", "scipy", "scikit-learn", "streamlit")}
    env["model_digests"] = meta.get("model_digests")
    return env


def summarize(run_id: str) -> dict:
    rows, meta, humans = build_table(run_id)
    qs = {q["id"]: q for q in load_questions()}
    qids = sorted({q for _, q in rows})
    systems = [s for s in SYSTEM_ORDER if any(k[0] == s for k in rows)]
    judges = list(JUDGES) + ([HUMAN] if any(HUMAN in r["labels"] for r in rows.values()) else [])
    per_system = {s: {"metrics": system_metrics(rows, s, qids, qs),
                      "rates": {j: rates(rows, s, j, qids, qs) for j in judges}} for s in systems}
    comps = {}
    for a, b in COMPARISONS:
        if a in systems and b in systems:
            comps[f"{a}_vs_{b}"] = {
                "labels": {j: compare(rows, a, b, j, qids) for j in judges},
                "wilcoxon_ragas_faithfulness": wilcoxon_scores(rows, a, b, "J2_ragas:faithfulness", qids, qs, True),
                "wilcoxon_guardian_p_ungrounded": wilcoxon_scores(rows, a, b, "J3_guardian:p_ungrounded", qids, qs, False),
            }
    validation = judge_validation(rows)
    main = comps.get("KW_vs_PROD", {}).get("labels", {})
    return {
        "run_id": run_id, "created_at": datetime.now(timezone.utc).isoformat(), "split": meta["split"],
        "n_questions": len(qids),
        "n_answerable": sum(qs[q]["type"] == "answerable" for q in qids),
        "n_unanswerable": sum(qs[q]["type"] == "unanswerable" for q in qids),
        "hashes": {"protocol_sha256_now": sha256_file(EVAL_DIR / "PROTOCOL.md"),
                   "protocol_sha256_at_run": meta["protocol_sha256"],
                   "questions_sha256": meta["questions_sha256"], "config_yaml_sha256": meta["config_yaml_sha256"],
                   "product_source_tree_sha256": meta["product_freeze"], "corpus_source_sha256": meta["corpus_source_sha256"]},
        "network_guard": {"generation_blocked": len(meta.get("blocked_network_attempts", []))},
        "systems": per_system, "comparisons": comps, "judge_validation": validation,
        "decision": decision(main, validation, len(qids)) if main else None,
        "error_analysis": error_analysis(rows, qids, qs) if any(HUMAN in r["labels"] for r in rows.values()) else None,
        "environment": environment(meta), "human_labels": {"n_rows": len(humans)},
    }


def _pct(r) -> str:
    if not r or r.get("rate") is None:
        return "—"
    return f"{r['count']}/{r['n']} ({100 * r['rate']:.1f}%, 95% CI {100 * r['ci_low']:.1f}–{100 * r['ci_high']:.1f})"


def _f(x, d=3) -> str:
    return "—" if x is None else f"{x:.{d}f}"


def render_md(s: dict) -> str:
    L = [f"# Evaluation report — run `{s['run_id']}` ({s['split']} split)", "",
         f"Generated {s['created_at']} by `eval/report.py` from `results/outputs_{s['run_id']}.jsonl`, "
         f"`results/judgments_{s['run_id']}.jsonl` and `results/human_labels_{s['run_id']}.csv` (if present). "
         f"n = {s['n_questions']} questions ({s['n_answerable']} answerable, {s['n_unanswerable']} unanswerable).", "",
         "## Hashes", "", "| Item | sha256 |", "|---|---|"]
    for k, v in s["hashes"].items():
        L.append(f"| {k} | `{v}` |")
    if s["hashes"]["protocol_sha256_now"] != s["hashes"]["protocol_sha256_at_run"]:
        L += ["", "**Note:** PROTOCOL.md changed after this run was generated (see its 'Changes after freezing' section)."]
    L += ["", f"Network guard during generation: {s['network_guard']['generation_blocked']} blocked non-loopback attempts.", "",
          "## Response-level hallucination rate (primary metric)", "",
          "Rate = hallucinated / labelled outputs (judge errors excluded and counted). PROTOCOL §5–§6.", ""]
    judges = sorted({j for sy in s["systems"].values() for j, r in sy["rates"].items() if r})
    L += ["| System | " + " | ".join(judges) + " |", "|---|" + "---|" * len(judges)]
    for sysname, sy in s["systems"].items():
        L.append(f"| {sysname} | " + " | ".join(_pct((sy["rates"].get(j) or {}).get("hallucination")) for j in judges) + " |")
    L += ["", "### By question type, with over-refusal", "",
          "| System | Judge | Halluc. (answerable) | Halluc. (unanswerable) | Over-refusal (answerable) | Correct abstention (unanswerable) | Errors |",
          "|---|---|---|---|---|---|---|"]
    for sysname, sy in s["systems"].items():
        for j in judges:
            r = sy["rates"].get(j)
            if r:
                L.append(f"| {sysname} | {j} | {_pct(r['hallucination_answerable'])} | {_pct(r['hallucination_unanswerable'])} | "
                         f"{_pct(r['over_refusal'])} | {_pct(r['correct_abstention_unanswerable'])} | {r['n_errors']} |")
    L += ["", "## Paired comparisons (McNemar exact, paired bootstrap CI of rate difference)", "",
          "| Comparison | Judge | n pairs | counts (A → B) | diff A−B (95% CI) | McNemar p | relative reduction |",
          "|---|---|---|---|---|---|---|"]
    for name, c in s["comparisons"].items():
        a, b = name.split("_vs_")
        for j, r in c["labels"].items():
            if r:
                d = r["diff_ci"]
                rr = "—" if r["relative_reduction"] is None else f"{100 * r['relative_reduction']:.0f}%"
                L.append(f"| {a} vs {b} | {j} | {r['n_pairs']} | {r[f'{a}_count']} → {r[f'{b}_count']} | "
                         f"{d['diff']:+.3f} ({d['ci_low']:+.3f} to {d['ci_high']:+.3f}) | {r['mcnemar']['p_value']:.4f} | {rr} |")
    L += ["", "Wilcoxon signed-rank (two-sided):", ""]
    for name, c in s["comparisons"].items():
        for k in ("wilcoxon_ragas_faithfulness", "wilcoxon_guardian_p_ungrounded"):
            w = c[k]
            L.append(f"- {name} {k.split('_', 1)[1]}: n_pairs={w['n_pairs']}, non-zero={w['n_nonzero']}, "
                     f"median diff={_f(w.get('median_diff'))}, p={_f(w.get('p_value'), 4)}")
    v = s["judge_validation"]
    L += ["", "## Judge validation against human labels (A1)", "",
          f"Human-labelled items: {v['n_human_labelled']}.", "",
          "| Judge | n | accuracy | Cohen's κ | precision (halluc.) | recall (halluc.) | reliable (κ ≥ 0.4) |", "|---|---|---|---|---|---|---|"]
    for j in JUDGES:
        a = v.get(j, {})
        L.append(f"| {j} | {a.get('n', 0)} | {_f(a.get('accuracy'))} | {_f(a.get('kappa'))} | {_f(a.get('precision_hallucinated'))} | "
                 f"{_f(a.get('recall_hallucinated'))} | {'yes' if a.get('reliable') else 'no'} |")
    h = v["human_A1_vs_A2"]
    L.append(f"\nHuman agreement A1 vs A2: n={h.get('n', 0)}, κ={_f(h.get('kappa'))}.")
    d = s["decision"]
    L += ["", "## Pre-registered decision (PROTOCOL §8)", ""]
    if d:
        L += [f"Basis: {', '.join(d['basis']) if d['basis'] else 'none (no human labels and no validated judge)'}; "
              f"direction ok: {d['direction_ok']}; p < 0.05: {d['p_below_0_05']}; CI excludes 0: {d['ci_excludes_0']}.", "",
              f"**{d['statement']}.**"]
    L += ["", "## Secondary metrics per system", "",
          "| System | hit@4 | recall@4 | MRR | citation validity | citation precision | key-fact acc. | RAGAS faithfulness | answer rel. | ctx precision | ctx recall | Guardian P(ungr.) | retry rate | median latency (ms) |",
          "|---|" + "---|" * 13]
    for sysname, sy in s["systems"].items():
        m = sy["metrics"]
        L.append(f"| {sysname} | {_pct(m['retrieval']['hit_at_k'])} | {_f(m['retrieval']['recall_at_k_mean'])} | {_f(m['retrieval']['mrr_mean'])} | "
                 f"{_f(m['citation_validity_mean'])} (n={m['citation_validity_n']}) | {_f(m['citation_precision_mean'])} (n={m['citation_precision_n']}) | "
                 f"{_pct(m['key_fact_accuracy'])} | {_f(m['ragas_faithfulness_mean'])} (n={m['ragas_faithfulness_n']}) | {_f(m['ragas_answer_relevancy_mean'])} | "
                 f"{_f(m['ragas_context_precision_mean'])} | {_f(m['ragas_context_recall_mean'])} | {_f(m['guardian_p_ungrounded_mean'])} | "
                 f"{_pct(m['retry_rate'])} | {_f(m['latency_total_ms_median'], 0)} |")
    L += ["", "Status counts: " + "; ".join(f"{k}: {v['metrics']['status_counts']}" for k, v in s["systems"].items())]
    ea = s["error_analysis"]
    L += ["", "## Error analysis (A1-labelled hallucinations; PROTOCOL §9)", ""]
    if ea:
        L += ["| System | n | cause counts |", "|---|---|---|"]
        for sysname, e in ea.items():
            L.append(f"| {sysname} | {e['n']} | " + ", ".join(f"{k}: {v}" for k, v in e["causes"].items()) + " |")
    else:
        L.append("Not available (no human labels).")
    env = s["environment"]
    L += ["", "## Environment", "", f"- Python {env['python']} on {env['os']}",
          f"- Hardware: {env['hardware']}",
          "- Packages: " + ", ".join(f"{k} {v}" for k, v in env["packages"].items()),
          "- Model digests: " + ", ".join(f"{k} `{v[:12]}`" for k, v in (env["model_digests"] or {}).items() if v), ""]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    args = ap.parse_args(argv)
    s = summarize(args.run)
    (RESULTS / f"eval_{args.run}_summary.json").write_text(json.dumps(s, indent=2), encoding="utf-8")
    (RESULTS / f"eval_{args.run}_report.md").write_text(render_md(s), encoding="utf-8")
    print("wrote", RESULTS / f"eval_{args.run}_report.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
