"""`uv run sitemap build <files...>`: the automatic build from a terminal. Drop in the final drawing and every
document you have; it sorts them, reads the drawing and builds the Ideal map, printing each step.

    uv run sitemap build samples/auto-build/*.pdf samples/auto-build/*.csv --name "Alpha Tower, Level 3"
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import DEFAULT_PORT, autobuild
from .setup import DATE_FORMATS, SetupError


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="sitemap build", description="Build the Ideal map automatically from a site's final drawing and documents.")
    parser.add_argument("files", nargs="+", type=Path, help="the plan drawing (PDF, or a scan as PNG/JPG) and any CSV, JSON or spec PDF")
    parser.add_argument("--name", default="", help="project name (default: read from the drawing's title block)")
    parser.add_argument("--date-format", choices=list(DATE_FORMATS), help="only if the build asks: how dates are written in the CSVs")
    parser.add_argument("--scale", choices=["title", "dimension"], help="only if the build asks: which scale to trust")
    parser.add_argument("--pace", type=float, default=0.0, help="seconds between steps, to watch it happen")
    args = parser.parse_args(argv)

    try:
        created = autobuild.create(args.name)
    except SetupError as exc:
        print(f"Can't create the project: {exc}", file=sys.stderr)
        return 1
    pid = created["id"]
    print(f"Project {pid}")
    for path in args.files:
        if not path.is_file():
            print(f"  ! {path} not found")
            continue
        try:
            r = autobuild.add_file(pid, path.name, path.read_bytes())
            print(f"  + {path.name}: {r['why']}")
            if r.get("project_id", pid) != pid:
                pid = r["project_id"]
                print(f"    the title block names the project '{r['name']}', so it is now {pid}")
        except SetupError as exc:
            print(f"  ! {exc}")
    print()
    ok = False
    for ev in autobuild.run(pid, pace=args.pace, date_format=args.date_format, scale=args.scale):
        if ev["type"] in ("map", "plan") or not ev.get("say"):
            continue
        mark = {"question": "?", "error": "!", "flag": " ", "done": "="}.get(ev["type"], "-")
        print(f"{mark} {ev['say']}")
        if ev["type"] == "question" and ev.get("options"):
            print(f"  Answer with: sitemap build ... {'--scale' if ev['code'].startswith('SCALE') else '--date-format'} <{'|'.join(o for o in ev['options'] if o != 'trace')}>"
                  if any(o != "trace" for o in ev["options"]) else f"  Trace it by hand: /setup?project={pid}")
        ok = ok or ev["type"] == "done"
    port = int(os.environ.get("SITEMAP_PORT", DEFAULT_PORT))
    if ok:
        print(f"\nOpen it: http://127.0.0.1:{port}/?project={pid}  (or :8000/map/?project={pid} with amber-site serve)")
    return 0 if ok else 2
