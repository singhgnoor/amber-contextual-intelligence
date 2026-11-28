"""Stages 1–2: generate outputs for every system, then blind them.

    .venv\\Scripts\\python.exe -m eval.run --split test --systems KW,PROD,ABL-1,ABL-2
"""

from __future__ import annotations

import eval.env  # noqa: F401  (first)

import argparse
import json
import logging
from datetime import datetime

from eval.blind import blind
from eval.generate_outputs import SYSTEMS, generate


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--systems", default=",".join(SYSTEMS))
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--limit", type=int, default=None, help="first N questions only (smoke runs)")
    ap.add_argument("--allow-unfrozen-protocol", action="store_true",
                    help="permit a test-split run before PROTOCOL.md is frozen (never used for the real run)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpcore", "faiss"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if args.split == "test" and not args.allow_unfrozen_protocol:
        from eval.common import EVAL_DIR

        text = (EVAL_DIR / "PROTOCOL.md").read_text(encoding="utf-8")
        if "FROZEN: (not yet)" in text:
            raise SystemExit("PROTOCOL.md is not frozen; refusing to run on the test split")
    systems = [s.strip() for s in args.systems.split(",") if s.strip()]
    run_id = args.run_id or f"{args.split}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    meta = generate(args.split, systems, run_id, limit=args.limit)
    info = blind(run_id)
    print(json.dumps({"run_id": run_id, "n_outputs": meta["n_outputs"], **info,
                      "blocked_network_attempts": len(meta["blocked_network_attempts"])}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
