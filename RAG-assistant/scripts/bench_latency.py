"""Latency benchmark (PRD §9).

    .venv\\Scripts\\python.exe scripts\\bench_latency.py --system PROD --profile default --split dev --runs 3 --warmup 2

Runs every question of the split `runs` times against the evaluation corpus index, after
`warmup` unrecorded questions and one cold-start question (first call after `ollama stop`).
Writes results/latency_<system>_<profile>_<timestamp>.json and .md.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rag_assistant.privacy import harden_env  # noqa: E402

harden_env()

from rag_assistant.timing import summarize  # noqa: E402

STAGES = ["embed", "search", "ttft", "generate", "verify", "check_heuristics", "check_lettuce_cited",
          "check_lettuce_retrieved", "total"]


def sh(cmd: list[str], timeout: int = 30) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return (r.stdout or r.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return f"<failed: {e}>"


def ollama_json(base_url: str, path: str, payload: dict | None = None) -> dict:
    req = urllib.request.Request(base_url.rstrip("/") + path, method="POST" if payload else "GET",
                                 data=json.dumps(payload).encode() if payload else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def environment(cfg, model: str) -> dict:
    ps = "powershell -NoProfile -Command"
    tags = {m["name"]: m for m in ollama_json(cfg.llm.base_url, "/api/tags").get("models", [])}
    m = tags.get(model) or tags.get(model + ":latest") or {}
    import hashlib

    import rag_assistant

    files = {q.relative_to(ROOT).as_posix(): hashlib.sha256(q.read_bytes()).hexdigest()
             for q in sorted((ROOT / "src" / "rag_assistant").rglob("*.py"))}
    tree = hashlib.sha256("".join(f"{k}:{v}\n" for k, v in files.items()).encode()).hexdigest()
    return {
        "product_version": rag_assistant.__version__,
        "product_source_tree_sha256": tree,
        "config_yaml_sha256": hashlib.sha256((ROOT / "config.yaml").read_bytes()).hexdigest(),
        "cpu": sh(ps.split() + ["(Get-CimInstance Win32_Processor).Name"]),
        "ram_bytes": sh(ps.split() + ["(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory"]),
        "gpu": sh(["nvidia-smi", "--query-gpu=name,memory.total,memory.used,driver_version", "--format=csv,noheader"]),
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "ollama_version": ollama_json(cfg.llm.base_url, "/api/version").get("version"),
        "model": model,
        "model_digest": m.get("digest"),
        "model_quantization": (m.get("details") or {}).get("quantization_level"),
        "model_parameters": (m.get("details") or {}).get("parameter_size"),
        "embedding_model": cfg.embeddings.model,
        "num_ctx": cfg.llm.active.num_ctx,
        "num_predict": cfg.llm.num_predict,
        "top_k": cfg.retrieval.top_k,
        "temperature": cfg.llm.temperature,
        "lettuce_device": cfg.grounding.device,
        "grounding_enabled": cfg.grounding.enabled,
    }


def build(system: str, cfg):
    if system == "PROD":
        from rag_assistant.factory import build_pipeline

        pipe, st = build_pipeline(cfg)
        if pipe is None:
            raise SystemExit(f"cannot build pipeline: {st}")
        return pipe
    if system == "KW":
        from keyword_assistant.pipeline import build_keyword_pipeline

        return build_keyword_pipeline(cfg)
    raise SystemExit(f"unknown system {system}")


def record(ans) -> dict:
    t = ans.timings_ms
    gen = t.get("generate")
    tok = ans.tokens_out
    ver = ans.verification
    return {
        "question": ans.question, "status": ans.status, "retried": ans.retried,
        **{f"{s}_ms": t.get(s) for s in STAGES},
        "tokens_out": tok,
        # decode speed: output tokens / (generation time after the first token)
        "tokens_per_sec": (tok / ((gen - t["ttft"]) / 1000.0)) if tok and gen and t.get("ttft") and gen > t["ttft"] else None,
        "call_b_skipped": (ver.retrieved_check_skipped if ver is not None else None),
        "llm_called": t.get("ttft") is not None,
    }


def targets(stages: dict) -> dict:
    """PRD §9 targets (hypotheses). End-to-end is shown both over all answers and over answers
    where the LLM was actually called (pre-gate not-found answers take ~30 ms and lower the median)."""
    def t(stage, limit):
        p50 = stages[stage]["p50"]
        return {"stage": stage, "p50_ms": p50, "target_ms": limit, "met": p50 is not None and p50 < limit}
    return {
        "TTFT p50 < 2 s": t("ttft", 2000),
        "retrieval p50 < 200 ms": t("retrieval (embed+search)", 200),
        "end-to-end p50 < 2 s (all answers, no retry)": t("end_to_end (no retry)", 2000),
        "end-to-end p50 < 2 s (LLM called, no retry)": t("end_to_end (LLM called, no retry)", 2000),
    }


def rerender(path: Path) -> None:
    """Recompute the targets from the stored stage summaries and rewrite the .json/.md (no re-measurement)."""
    res = json.loads(path.read_text(encoding="utf-8"))
    res["targets"] = targets(res["stages"])
    res["rerendered_at"] = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(res, indent=2), encoding="utf-8")
    path.with_suffix(".md").write_text(report_md(res), encoding="utf-8")
    print("re-rendered", path)


def report_md(res: dict) -> str:
    env = res["environment"]
    lines = [f"# Latency — {res['system']} / profile `{res['profile']}`", "",
             f"Generated {res['created_at']} by `scripts/bench_latency.py` · split `{res['split']}` · "
             f"{res['n_questions']} questions × {res['runs']} runs (warmup {res['warmup']} excluded) · "
             f"n = {res['n_recorded']} recorded answers.", "",
             "## Environment", "", "| Item | Value |", "|---|---|"]
    for k, v in env.items():
        lines.append(f"| {k} | {v} |")
    lines += ["", "`ollama ps` after warm-up:", "", "```", res["ollama_ps_after_warmup"], "```", "",
              "## Stage latency (ms)", "", "| Stage | n | p50 | p95 | mean | max |", "|---|---|---|---|---|---|"]
    fmt = lambda x: "—" if x is None else f"{x:.0f}"  # noqa: E731
    for name, s in res["stages"].items():
        lines.append(f"| {name} | {s['n']} | {fmt(s['p50'])} | {fmt(s['p95'])} | {fmt(s['mean'])} | {fmt(s['max'])} |")
    tps = res["tokens_per_sec"]
    lines += ["", f"Decode tokens/sec (tokens_out / (generation − TTFT)): p50 {fmt(tps['p50'])}, mean {fmt(tps['mean'])} (n={tps['n']}).",
              f"Retry rate: {res['retry_rate']['retried']}/{res['retry_rate']['n']} "
              f"({100 * res['retry_rate']['rate']:.1f}%).",
              f"Call B (retrieved-chunks check) skipped: {res['call_b_skip']['skipped']}/{res['call_b_skip']['n']} "
              f"verified answers.",
              f"Pre-gate not-found without an LLM call: {res['pregate_not_found']}/{res['n_recorded']}.",
              f"Cold start (first question after `ollama stop`): end-to-end {fmt(res['cold_start']['total_ms'])} ms, "
              f"TTFT {fmt(res['cold_start']['ttft_ms'])} ms.", "",
              "## Targets (hypotheses, PRD §9)", ""]
    for k, v in res["targets"].items():
        lines.append(f"- {k}: measured p50 = {fmt(v['p50_ms'])} ms (`{v.get('stage', '')}`) → "
                     f"**{'meets' if v['met'] else 'misses'}** target < {v['target_ms']} ms")
    lines += ["", f"These figures apply to profile `{res['profile']}` ({env['model']}, {env['model_quantization']}) on the "
              "machine above, the dev split of the uv evaluation corpus, and the configuration listed. They are "
              "single-machine measurements, not general claims."]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rerender", type=Path, default=None, help="re-render an existing result JSON (no new runs)")
    ap.add_argument("--system", choices=["PROD", "KW"])
    ap.add_argument("--profile", choices=["default", "fast"], default="default")
    ap.add_argument("--split", choices=["dev"], default="dev")  # the test split is reserved for Phase 11
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--warmup", type=int, default=2)
    ap.add_argument("--limit", type=int, default=None, help="only the first N questions (smoke runs)")
    args = ap.parse_args(argv)
    if args.rerender:
        rerender(args.rerender)
        return 0
    if not args.system:
        ap.error("--system is required")

    from eval.common import DOCS_DIR, PROJECT, load_questions
    from rag_assistant.config import load_config

    cfg = load_config(overrides={"paths": {"docs_dir": str(DOCS_DIR), "index_dir": str(PROJECT / "data" / "eval_index_plain")},
                                 "llm": {"profile": args.profile}})
    model = cfg.llm.active.model
    qs = load_questions(args.split)[: args.limit]
    # stop every generator model so the cold start is real and VRAM is free
    for prof in cfg.llm.profiles.values():
        sh(["ollama", "stop", prof.model])
    pipe = build(args.system, cfg)
    env = environment(cfg, model)

    t0 = time.perf_counter()
    cold = pipe.ask(qs[0]["question"], on_token=lambda t: None)
    cold_rec = record(cold)
    cold_rec["wall_ms"] = (time.perf_counter() - t0) * 1000.0
    for q in qs[1:1 + args.warmup]:
        pipe.ask(q["question"], on_token=lambda t: None)
    ps_after = sh(["ollama", "ps"])

    recs = []
    for r in range(args.runs):
        for q in qs:
            ans = pipe.ask(q["question"], on_token=lambda t: None)
            rec = record(ans)
            rec.update({"run": r, "question_id": q["id"], "type": q["type"]})
            recs.append(rec)
            print(f"run {r} {q['id']} {rec['status']:<22} total={rec['total_ms']:.0f}ms "
                  f"ttft={rec['ttft_ms'] or 0:.0f}ms retried={rec['retried']}", flush=True)
    ps_end = sh(["ollama", "ps"])

    stages = {s: summarize([x[f"{s}_ms"] for x in recs]) for s in STAGES}
    llm = [x for x in recs if x["llm_called"]]
    stages["end_to_end (no retry)"] = summarize([x["total_ms"] for x in recs if not x["retried"]])
    stages["end_to_end (with retry)"] = summarize([x["total_ms"] for x in recs if x["retried"]])
    stages["end_to_end (LLM called, no retry)"] = summarize([x["total_ms"] for x in llm if not x["retried"]])
    retrieval = [(x["embed_ms"] or 0) + (x["search_ms"] or 0) for x in recs]
    stages["retrieval (embed+search)"] = summarize(retrieval)
    verified = [x for x in recs if x["call_b_skipped"] is not None]
    ttft_p50 = stages["ttft"]["p50"]
    ret_p50 = stages["retrieval (embed+search)"]["p50"]
    res = {
        "created_at": datetime.now(timezone.utc).isoformat(), "system": args.system, "profile": args.profile,
        "split": args.split, "runs": args.runs, "warmup": args.warmup, "n_questions": len(qs),
        "n_recorded": len(recs), "environment": env,
        "ollama_ps_after_warmup": ps_after, "ollama_ps_end": ps_end,
        "stages": stages,
        "tokens_per_sec": summarize([x["tokens_per_sec"] for x in recs if x["tokens_per_sec"]]),
        "retry_rate": {"retried": sum(x["retried"] for x in recs), "n": len(recs),
                       "rate": sum(x["retried"] for x in recs) / len(recs)},
        "call_b_skip": {"skipped": sum(1 for x in verified if x["call_b_skipped"]), "n": len(verified)},
        "pregate_not_found": sum(1 for x in recs if not x["llm_called"] and x["status"] == "not_found"),
        "cold_start": cold_rec,
        "targets": targets(stages),
        "records": recs,
    }
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = PROJECT / "results" / f"latency_{args.system}_{args.profile}_{stamp}"
    out.with_suffix(".json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    out.with_suffix(".md").write_text(report_md(res), encoding="utf-8")
    print("wrote", out.with_suffix(".json"), "and .md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
