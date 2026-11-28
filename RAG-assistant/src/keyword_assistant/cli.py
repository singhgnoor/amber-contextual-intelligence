"""Keyword-search assistant CLI: ingest | ask.

    .venv\\Scripts\\python.exe -m keyword_assistant.cli ingest [--force]
    .venv\\Scripts\\python.exe -m keyword_assistant.cli ask "How do I install it?"
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from rag_assistant.privacy import harden_env


def _cfg(args):
    from rag_assistant.config import load_config

    over: dict = {}
    if args.docs_dir or args.index_dir:
        over["paths"] = {k: v for k, v in (("docs_dir", args.docs_dir), ("index_dir", args.index_dir)) if v}
    if args.profile:
        over["llm"] = {"profile": args.profile}
    return load_config(args.config, over)


def main(argv: list[str] | None = None) -> int:
    harden_env()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(prog="keyword_assistant")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("ingest", "ask"):
        p = sub.add_parser(name)
        p.add_argument("--config", default=None)
        p.add_argument("--docs-dir", default=None)
        p.add_argument("--index-dir", default=None, help="the main product's index dir; the BM25 index goes next to it")
        p.add_argument("--profile", default=None, choices=["default", "fast"])
        if name == "ingest":
            p.add_argument("--force", action="store_true")
        else:
            p.add_argument("question")
    args = ap.parse_args(argv)
    cfg = _cfg(args)
    if args.cmd == "ingest":
        from .bm25_index import get_or_build

        idx, report, built = get_or_build(cfg, force=args.force)
        print("built keyword index" if built else "loaded keyword index (up to date)", f"chunks: {len(idx.chunk_ids)}")
        return 0
    from rag_assistant.cli import print_answer

    from .pipeline import build_keyword_pipeline

    ans = build_keyword_pipeline(cfg).ask(args.question)
    print_answer(ans)
    return 0 if ans.status != "error" else 2


if __name__ == "__main__":
    sys.exit(main())
