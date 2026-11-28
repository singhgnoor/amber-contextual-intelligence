"""Stage 3: run the automatic judges on a blinded run (PROTOCOL §5, PRD §8.5).

    .venv\\Scripts\\python.exe -m eval.judge --run <run_id> [--judges J1,J3,J2]

Reads only results/blind_<run>.jsonl and the question set (never the blind key). Unloads the
generator first, then runs each judge in turn (stopping the previous model), under the network
guard. Results: results/judgments_<run>.jsonl (one line per judge and blind item); judges already
present in the file are skipped (resumable).
"""

from __future__ import annotations

import eval.env  # noqa: F401  (first)

import argparse
import json
import logging
import subprocess
import time

from eval.blind import load_blind
from eval.common import RESULTS, load_questions

log = logging.getLogger("eval.judge")
GENERATORS = ("llama3.1:8b", "llama3.2:3b", "nomic-embed-text")


def stop(*models: str) -> None:
    for m in models:
        subprocess.run(["ollama", "stop", m], capture_output=True)


def run_judges(run_id: str, judges: list[str], guard: bool = True) -> dict:
    from rag_assistant.config import load_config
    from rag_assistant.privacy import network_guard

    from eval.judges import guardian_judge, ragas_judge, reference

    base_url = load_config().eval.base_url
    items = load_blind(run_id)
    qs = {q["id"]: q for q in load_questions()}
    path = RESULTS / f"judgments_{run_id}.jsonl"
    done = set()
    if path.exists():
        done = {json.loads(line)["judge"] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}
    attempts: list = []
    timing = {}
    with network_guard(attempts) if guard else _null():
        stop(*GENERATORS)
        for j in judges:
            name = {"J1": reference.NAME, "J2": ragas_judge.NAME, "J3": guardian_judge.NAME}[j]
            if name in done:
                log.info("%s already in %s; skipping", name, path.name)
                continue
            t = time.perf_counter()
            if j == "J1":
                res = [_sys_err(it, name) or reference.judge_item(it, qs[it["question_id"]]) for it in items]
            elif j == "J3":
                res = []
                for it in items:
                    res.append(_sys_err(it, name) or guardian_judge.judge_item(it, base_url))
                stop(guardian_judge.MODEL)
            else:
                res = _ragas_checkpointed(run_id, items, base_url)
                stop(ragas_judge.JUDGE_MODEL, ragas_judge.EMBED_MODEL)
            timing[name] = time.perf_counter() - t
            with path.open("a", encoding="utf-8") as f:
                for r in res:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            log.info("%s: %d items in %.0fs", name, len(res), timing[name])
    meta = {"run_id": run_id, "judges": judges, "seconds": timing, "network_guard": guard,
            "blocked_network_attempts": attempts}
    (RESULTS / f"judge_{run_id}_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    if attempts:
        raise RuntimeError(f"network guard blocked {len(attempts)} attempts: {attempts[:3]}")
    return meta


RAGAS_BATCH = 10


def _ragas_checkpointed(run_id: str, items: list[dict], base_url: str) -> list[dict]:
    """J2 in batches, checkpointed to judgments_<run>.J2.partial.jsonl so a long run can resume."""
    from eval.judges import ragas_judge

    part = RESULTS / f"judgments_{run_id}.J2.partial.jsonl"
    done = {}
    if part.exists():
        for line in part.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                done[r["blind_id"]] = r
    todo = [it for it in items if it["blind_id"] not in done]
    for i in range(0, len(todo), RAGAS_BATCH):
        batch = todo[i:i + RAGAS_BATCH]
        res = ragas_judge.judge_items(batch, base_url)
        with part.open("a", encoding="utf-8") as f:
            for r in res:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
                done[r["blind_id"]] = r
        log.info("J2 progress: %d/%d", len(done), len(items))
    out = [done[it["blind_id"]] for it in items]
    part.unlink()
    return out


def _sys_err(item: dict, name: str):
    if item.get("system_error"):
        return {"judge": name, "blind_id": item["blind_id"], "label": "system_error", "scores": {}}
    return None


class _null:
    def __enter__(self):
        return None

    def __exit__(self, *a):
        return False


def load_judgments(run_id: str) -> list[dict]:
    p = RESULTS / f"judgments_{run_id}.jsonl"
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()] if p.exists() else []


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--judges", default="J1,J3,J2")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    meta = run_judges(args.run, [j.strip() for j in args.judges.split(",")])
    print(json.dumps(meta, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
