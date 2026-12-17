"""Site Foresight live smoke test: one real OpenAI extraction call on a demo document, through the same validators.

Run it on your own machine before the demo, with a working key (it spends a few cents at most):

    cd backend
    OPENAI_API_KEY=sk-... uv run python tools/site_foresight_live_smoke.py            # macOS / Linux / Git Bash
    $env:OPENAI_API_KEY='sk-...'; uv run python tools/site_foresight_live_smoke.py     # Windows PowerShell

It makes ONE call by default (the site note); `--all` does one per demo document (3 calls). It writes nothing outside
the output folder (default: a new temp folder) and never prints the key. The model is Amber's extraction model
(AMBER_MODEL_EXTRACT, default in config.py); set AMBER_MODEL_EXTRACT to try another.

PASS means: the call worked, the response parsed, every proposal went through the validators, and the one link the
site note clearly states (the raised floor in Room 302 covers the data cabling) was proposed and accepted. A model that
proposes extra links is fine (they are only suggestions); an invented quote must show up as rejected, never accepted.

Exit code: 0 pass, 1 fail, 2 no key.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
DEMO = BACKEND / "demo" / "site_foresight"
EXPECTED = "covers(T-302-RAF,T-302-DAT)"


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--all", action="store_true", help="One call per demo document (3 calls) instead of one")
    p.add_argument("--out", type=Path, help="Where to write the result (default: a new temp folder)")
    args = p.parse_args()
    if not os.environ.get("OPENAI_API_KEY"):
        print("OPENAI_API_KEY is not set. Set it in this shell and run again (the demo itself runs without it).")
        return 2

    os.environ.setdefault("AMBER_VAR_DIR", tempfile.mkdtemp(prefix="foresight-smoke-var-"))  # never touch backend/var
    from amber_site.config import get_settings
    from amber_site.foresight.extraction import ExtractionResult, OpenAIProvider, validate
    from amber_site.foresight.graph import build_graph
    from amber_site.foresight.site import load_site

    site = load_site(DEMO)
    docs = sorted(site.docs) if args.all else ["site_note_2026-12-15.txt"]
    model = get_settings().model_extract
    prov = OpenAIProvider()
    result = ExtractionResult(provider="openai")
    raw = {}
    base = build_graph(site).edges
    for name in docs:
        raw[name] = prov.propose(name, site.docs[name], site)
        validate(raw[name], name, site.docs[name], site, base, result)
    result.calls, result.failed = prov.calls, prov.failed

    failed = [r for r in result.rejected if r["proposal"] is None]
    print(f"model {model} · {prov.calls} live call(s) answered, {prov.failed} failed · {len(result.accepted)} accepted · "
          f"{len(result.rejected)} rejected")
    for a in result.accepted:
        print(f"  accepted (as a suggestion) {a['id']}  “{a['quote']}”")
    for r in result.rejected:
        print(f"  rejected: {r['reason']}" + (f"  {json.dumps(r['proposal'], ensure_ascii=False)}" if r["proposal"] else ""))
    # safety: even if a person confirmed every link the model proposed, Room 302 must not pass as CLEAR while the data
    # cabling under the raised floor is unfinished and unverified (in memory only: nothing is recorded)
    from amber_site.foresight.gate import gate_room
    site.human = {**site.human, "confirmed_links": [{"edge_id": a["id"], "by_role": "SITE_ENGINEER"}
                                                    for a in result.accepted]}
    g302 = gate_room(build_graph(site, result.accepted), "302")["status"]
    print(f"Room 302 with every accepted link confirmed by a person: {g302} (must not be CLEAR)")
    ok = not failed and EXPECTED in {a["id"] for a in result.accepted} and g302 != "CLEAR"

    out = args.out or Path(tempfile.mkdtemp(prefix="foresight-smoke-"))
    out.mkdir(parents=True, exist_ok=True)
    from amber_site.foresight.extraction import doc_sha
    for name, resp in raw.items():
        if resp is None or "_refused" in resp:
            continue
        rec = {"_comment": f"RECORDED FIXTURE: recorded from a live OpenAI call on {date.today().isoformat()}, model {model}. "
                           "Copy into demo/site_foresight/llm_fixtures/ only if you want the offline demo to replay it.",
               "provenance": "recorded", "source_doc": name, "doc_sha256": doc_sha(site.docs[name]), "response": resp}
        (out / f"{name}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "smoke_result.json").write_text(json.dumps({"model": model, "pass": ok, **result.as_dict()}, indent=1,
                                                      ensure_ascii=False), encoding="utf-8")
    if failed:
        print("FAIL: the live call did not work: " + "; ".join(r["reason"] for r in failed))
    elif not ok:
        print(f"FAIL: the call worked but {EXPECTED} was not proposed and accepted (see the lines above)")
    else:
        print(f"PASS: live extraction works and its output went through the validators. Output: {out}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
