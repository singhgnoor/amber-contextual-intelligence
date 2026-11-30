"""`uv run sitemap init <project-id>`: start a new project from the files a site already has.

    uv run sitemap init riverside-l3 --name "Riverside Tower, Level 3" --drawing-ref "A-301 rev C" \
        --drawing A-301.pdf --po po_register.csv --schedule programme.csv

Then open the setup page it prints, set the scale on the drawing, outline the rooms and drop the tags.
Every flag except the id is optional here: the setup page asks for anything left out.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import DEFAULT_PORT
from .setup import DATE_FORMATS, SetupError, attach_file, create_project


def _ask(label: str, default: str = "") -> str:
    if not sys.stdin.isatty():
        return default
    answer = input(f"{label}{f' [{default}]' if default else ''}: ").strip()
    return answer or default


def _print_report(r: dict) -> None:
    line = f"  + {r['kind']:<9} {r['source_name']} -> {r['file']}"
    if "rows" in r:
        line += f" ({r['rows']} row{'s' if r['rows'] != 1 else ''})"
    if "clauses" in r:
        line += f" ({r['clauses']} clauses)"
    print(line)
    for src, dst in (r.get("columns") or {}).items():
        print(f"      column '{src}' read as {dst}")
    if r.get("missing"):
        print(f"      ! no column for: {', '.join(r['missing'])}. Rename that header in the export and add it again on the setup page.")
    if r.get("date_problem_count"):
        print(f"      ! {r['date_problem_count']} date(s) don't match the date format, e.g. {r['date_problems'][0]}.")
        print("        Pick the matching date format on the setup page (step 1). Nothing else needs redoing.")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="sitemap init", description="Start a new project from the site's own drawing, PO register and programme.")
    parser.add_argument("project_id", help="short id for the folder and URLs, e.g. riverside-l3")
    parser.add_argument("--name", help="project name as people say it, e.g. 'Riverside Tower, Level 3'")
    parser.add_argument("--drawing-ref", help="drawing number and revision from the title block, e.g. 'A-301 rev C'")
    parser.add_argument("--level", default="L1", help="level shown on the map (default L1)")
    parser.add_argument("--drawing", type=Path, help="plan drawing, PDF or image")
    parser.add_argument("--po", type=Path, help="PO register export (CSV)")
    parser.add_argument("--schedule", type=Path, help="programme export (CSV), optional")
    parser.add_argument("--equipment", type=Path, help="equipment / tag list (CSV), optional")
    parser.add_argument("--spec", type=Path, help="spec clauses (JSON), optional")
    parser.add_argument("--date-format", default="iso", choices=list(DATE_FORMATS), help="how dates are written in the CSVs (default iso: 2027-02-24)")
    args = parser.parse_args(argv)

    name = args.name or _ask("Project name", args.project_id)
    drawing_ref = args.drawing_ref or _ask("Drawing number and revision (e.g. A-301 rev C)")
    try:
        created = create_project(name, drawing_ref, args.project_id, level=args.level, date_format=args.date_format)
        print(f"Created project {created['id']} ({created['name']}), drawing {created['drawing_ref']}")
        for kind in ("drawing", "po", "schedule", "equipment", "spec"):
            path: Path | None = getattr(args, kind)
            if path is None:
                continue
            if not path.is_file():
                print(f"  ! {kind}: {path} not found; attach it on the setup page instead.")
                continue
            try:
                _print_report(attach_file(created["id"], kind, path.name, path.read_bytes()))
            except SetupError as exc:
                print(f"  ! {kind}: {exc}")
    except SetupError as exc:
        print(f"Can't create the project: {exc}", file=sys.stderr)
        return 1

    port = int(os.environ.get("SITEMAP_PORT", DEFAULT_PORT))
    print()
    print("Next: start the server and trace the drawing (about 2 minutes):")
    print("  uv run sitemap")
    print(f"  http://127.0.0.1:{port}/setup?project={created['id']}")
    return 0
