"""`site-foresight`: train the world model, run the pipeline on a site, explain a room, record what people confirm.

    site-foresight train                      generate synthetic sites, train, evaluate one-step accuracy, save the model
    site-foresight run [--site DIR]           links → gate → forecast → reports and door briefs for every room
    site-foresight explain --room 204         the readable report for one room
    site-foresight confirm-link "<edge id>" --role SITE_ENGINEER    a person confirms a link a model suggested
    site-foresight verify-task <task> --role SITE_ENGINEER          a person has seen the work finished
    site-foresight evaluate                   the full evaluation (docs/site-foresight/EVALUATION.md)
    site-foresight reset                      forget confirmations, verifications and saved runs for a site

Outputs go to the var dir (backend/var/foresight/<site>/), which git ignores; the committed demo data is never changed.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from pathlib import Path

import yaml


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def main(argv: list[str] | None = None) -> None:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252, which can't print ₹ or →
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.WARNING, format="%(message)s", stream=sys.stderr)
    from .engine import DEFAULT_SITE
    p = argparse.ArgumentParser(prog="site-foresight", description="Site Foresight for Amber: the last day you can still fix it")
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train", help="Generate synthetic site data, train the world model, save it with its metrics")
    t.add_argument("--results", type=Path, help="Also write train_metrics.json here")
    r = sub.add_parser("run", help="Full pipeline on a site: reports and door briefs for every room")
    r.add_argument("--site", type=Path, default=DEFAULT_SITE)
    r.add_argument("--rollouts", type=int, default=None, help="Imagined futures per option and day (default 300)")
    r.add_argument("--out", type=Path, help="Write the reports here instead of the var dir")
    e = sub.add_parser("explain", help="The readable report for one room")
    e.add_argument("--room", required=True)
    e.add_argument("--site", type=Path, default=DEFAULT_SITE)
    e.add_argument("--json", action="store_true", help="Print the JSON report instead of the text")
    c = sub.add_parser("confirm-link", help="A person confirms a link a model suggested (by its id, as the report prints it)")
    c.add_argument("edge_id")
    c.add_argument("--role", default="SITE_ENGINEER", help="Who confirms, as a role (never a name)")
    c.add_argument("--site", type=Path, default=DEFAULT_SITE)
    v = sub.add_parser("verify-task", help="A person has seen this work finished (the 'detect' step)")
    v.add_argument("task")
    v.add_argument("--role", default="SITE_ENGINEER", help="Who verified, as a role (never a name)")
    v.add_argument("--method", default="inspection")
    v.add_argument("--site", type=Path, default=DEFAULT_SITE)
    ev = sub.add_parser("evaluate", help="Run the full evaluation and write the results files")
    ev.add_argument("--out", type=Path, default=None, help="Results folder (default docs/site-foresight/results)")
    ev.add_argument("--quick", action="store_true", help="Fewer episodes (a smoke run; numbers are not the reported ones)")
    rs = sub.add_parser("reset", help="Forget confirmations, verifications and saved runs for a site")
    rs.add_argument("--site", type=Path, default=DEFAULT_SITE)
    args = p.parse_args(argv)
    try:
        _run(args)
    except (ValueError, KeyError, OSError, yaml.YAMLError) as exc:  # bad data, a broken human.json, an unwritable folder
        p.exit(2, f"site-foresight: {type(exc).__name__}: {exc}\n" if not isinstance(exc, ValueError)
               else f"site-foresight: {exc}\n")


def _run(args) -> None:
    from . import engine as E
    if args.cmd == "train":
        from .train import train
        meta = train(results=args.results)
        m = meta["metrics"]["test"]
        print(f"trained in {meta['train_seconds']} s on {meta['train_rows']['progress']} progress rows and "
              f"{meta['train_rows']['delivery']} delivery rows (seed {meta['seed']})")
        print("held-out sites, next-day progress MAE: " + ", ".join(f"{k} {v:.4f}" for k, v in m["progress_next_day_mae"].items()))
        print("held-out sites, next-day delivery Brier: " + ", ".join(f"{k} {v:.4f}" for k, v in m["delivery_next_day_brier"].items()))
    elif args.cmd == "run":
        from .report import plain_status_line
        res = E.analyse(args.site, n=args.rollouts)
        folder = E.save(res, args.out)
        ex = res["extraction"]
        print(f"{res['site']} as of {res['as_of']} · links from documents: {len(ex['accepted'])} suggested, "
              f"{len(ex['rejected'])} rejected ({ex['provider']} provider, {ex['calls']} live calls answered"
              + (f", {ex['failed']} failed" if ex.get("failed") else "") + ")")
        for rep in res["rooms"].values():
            print(plain_status_line(rep))
        for prob in res["problems"]:
            print(f"data problem: {prob}")
        print(f"reports and door briefs: {folder}")
    elif args.cmd == "explain":
        from .report import room_markdown
        res = E.analyse(args.site, rooms=[args.room], fresh_links=False)
        rep = res["rooms"][args.room]
        _print(rep) if args.json else print(room_markdown(rep))
    elif args.cmd == "confirm-link":
        from .graph import edge_id, parse_edge_id
        from .site import load_site, record_link_confirmation
        site = load_site(args.site)
        graph, _ = E.links(site)
        kind, first, then = parse_edge_id(args.edge_id)
        eid = edge_id(kind, first, then)
        edge = graph.find(eid)
        if edge is None or edge.status != "suggested":
            known = ", ".join(e.id for e in graph.suggested()) or "none"
            raise ValueError(f"{eid} is not a suggested link waiting for confirmation (waiting: {known})")
        entry = record_link_confirmation(site, eid, args.role, edge.quote, edge.source_doc)
        print(f"confirmed {eid} as {entry['by_role']} at {entry['at']}. Re-run `site-foresight run` to update the forecast.")
    elif args.cmd == "verify-task":
        from .site import load_site, record_verification
        site = load_site(args.site)
        entry = record_verification(site, args.task, args.role, args.method)
        t = site.tasks[args.task]
        if t.start > site.as_of:
            print(f"note: {t.label()} is planned to start {t.start.isoformat()}, after the site's date "
                  f"{site.as_of.isoformat()}. Recorded as finished; if you meant another task, verify that one, or run "
                  "`site-foresight reset` to forget every check.", file=sys.stderr)
        print(f"verified {entry['task']} as {entry['by_role']} at {entry['at']} ({entry['method']}). "
              "The gate uses it now; re-run `site-foresight run` to update the forecast.")
    elif args.cmd == "evaluate":
        from .evaluate import evaluate
        out = args.out or Path(__file__).resolve().parents[4] / "docs" / "site-foresight" / "results"
        res = evaluate(out, quick=args.quick)
        print(json.dumps(res["headline"], indent=2))
        print(f"results: {out}")
    elif args.cmd == "reset":
        from .site import load_site
        site = load_site(args.site)
        folder = E.out_dir(site)
        shutil.rmtree(folder, ignore_errors=True)
        print(f"removed {folder}")


if __name__ == "__main__":
    main()
