"""Field evals: real voice memos (G6) and real rating-plate photos (G5), recorded with the Eyes of Amber app.

Step 1, record (no key needed): run `amber-site serve` (replay is fine), connect the phone, and send the memos in
eval/voice_cases.yaml or the photos in eval/realphoto_cases.yaml, in order. In replay the server just stores them.

Step 2, collect: copy what the app uploaded into backend/var/field/ (git-ignored: audio and photos stay off GitHub).

    uv run python eval/field_eval.py collect --suite voice --since 2026-12-08T18:00
    uv run python eval/field_eval.py collect --suite photo --since 2026-12-08T18:30

Step 3, score (live models, needs a key: about $0.01 per memo or photo). Each item runs in a fresh database:

    uv run python eval/field_eval.py run --suite voice
    uv run python eval/field_eval.py run --suite photo

Writes eval/results/<timestamp>-voice.md / -realphoto.md (+ .json). Full instructions: eval/FIELD_TEST.md.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_eval as R  # noqa: E402  (also puts backend/src on the path)

from amber_site import services as S  # noqa: E402
from amber_site.config import Settings  # noqa: E402
from amber_site.db import rows  # noqa: E402
from amber_site.normalize import norm_code  # noqa: E402

EVAL = Path(__file__).resolve().parent
SUITES = {"voice": ("voice_cases.yaml", "audio"), "photo": ("realphoto_cases.yaml", "photo")}


def field_dir(suite: str) -> Path:
    return Settings().var_dir / "field" / suite


def load_cases(suite: str) -> list[dict[str, Any]]:
    return yaml.safe_load((EVAL / SUITES[suite][0]).read_text(encoding="utf-8")) or []


# ------------------------------------------------------------------ collect

def to_utc(since: str) -> str:
    """The server stores receive times in UTC; a time without a zone is read as this computer's local time."""
    t = datetime.fromisoformat(since)
    if t.tzinfo is None:
        t = t.astimezone()
    return t.astimezone(timezone.utc).isoformat()


def collect(suite: str, since: str, db: Path | None) -> None:
    kind = SUITES[suite][1]
    since = to_utc(since)
    cases = load_cases(suite)
    db = db or Settings().app_db
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    caps = con.execute("SELECT id, media_path, received_at, captured_zone_id, uploaded_via FROM captures "
                       "WHERE kind = ? AND received_at >= ? AND media_path IS NOT NULL ORDER BY received_at, id",
                       (kind, since)).fetchall()
    app_caps = [c for c in caps if c["uploaded_via"] == "app"]
    if len(app_caps) < len(caps):
        print(f"note: {len(caps) - len(app_caps)} {kind} upload(s) since {since} didn't come from the app; using app uploads only")
    out = field_dir(suite)
    out.mkdir(parents=True, exist_ok=True)
    if len(app_caps) != len(cases):
        print(f"warning: {len(app_caps)} {kind} upload(s) from the app since {since}, but {len(cases)} case(s) in "
              f"{SUITES[suite][0]}. They are matched in order; check the list below, then rename files in {out} if needed.")
    sent_rooms: dict[str, str] = {}
    for case, cap in zip(cases, app_caps):
        src = Path(cap["media_path"])
        if not src.is_absolute():
            src = Settings().var_dir / src
        dst = out / f"{case['id']}{src.suffix.lower()}"
        shutil.copyfile(src, dst)
        room = (cap["captured_zone_id"] or "").split(":Z")[-1] or "?"
        sent_rooms[case["id"]] = room
        flag = "" if room == str(case.get("room")) else f"   <- room {room}, case says {case.get('room')}"
        print(f"{case['id']}  {cap['id']}  {cap['received_at']}  room {room}  -> {dst.name}{flag}")
    for cap in app_caps[len(cases):]:
        print(f"unmatched extra upload: {cap['id']} {cap['received_at']}")
    # the room the phone actually sent: run() replays it, so a wrong room pick is tested, not hidden
    (out / "rooms.json").write_text(json.dumps(sent_rooms, indent=1), encoding="utf-8")


# ------------------------------------------------------------------ voice scoring helpers

_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                     "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}


def _numbers_to_digits(tokens: list[str]) -> list[str]:
    """Number words to digits: "sixty three" -> 63, "six hundred" -> 600, but "two sixty three" -> 2 63."""
    out: list[str] = []
    cur, last = 0, None  # last: None, "unit", "tens", "scale"

    def flush():
        nonlocal cur, last
        if last is not None:
            out.append(str(cur))
        cur, last = 0, None

    for t in tokens:
        if t in _TENS:
            if last in ("unit", "tens"):
                flush()
            cur, last = cur + _TENS[t], "tens"
        elif t in _UNITS:
            if last == "unit" or (last == "tens" and (_UNITS[t] >= 10 or cur % 10)):
                flush()
            cur, last = cur + _UNITS[t], "unit"
        elif t in ("hundred", "thousand") and last in ("unit", "tens"):
            cur, last = cur * (100 if t == "hundred" else 1000), "scale"
        else:
            flush()
            out.append(t)
    flush()
    return out


_SPELLING = {"meters": "metres", "meter": "metre", "millimeters": "millimetres", "millimetre": "mm", "millimetres": "mm",
             "okay": "ok", "okayed": "oked", "ok'd": "oked"}


def words(text: str) -> list[str]:
    """Lower-case words, number words as digits, letters and digits split apart the same way on both sides
    (so "DB-3C", "DB 3C" and "D B three C" all compare as d b 3 c, and "25mm" as 25 mm)."""
    t = re.sub(r"[^a-z0-9]+", " ", text.lower())
    t = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", t)
    out = []
    for w in _numbers_to_digits(t.split()):
        w = _SPELLING.get(w, w)
        out.extend(list(w) if re.fullmatch(r"[a-z]{1,3}", w) and w not in COMMON else [w])
    return out


# short words that stay whole; any other 1-3 letter token is spelled out, so "db" and "d b" compare equal
COMMON = set("a i on at in of to it is we be by do go no so up us or an as if am he my me the and for are but not you "
             "all can her was one our out has him his how its may new now old see two way who did get let put say she "
             "too use mm kva ka amp hai ke ko se ok mein wale paas".split())


def wer(ref: str, hyp: str) -> float:
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
    return round(d[len(h)] / max(1, len(r)), 3)


TAG = re.compile(r"\b[A-Z]{1,5}-\d{1,4}[A-Z]?\b")


def tags_heard(ref: str, hyp: str) -> list[str]:
    """Equipment tags in the script that the transcript lost (the thing that breaks linking)."""
    h = norm_code(hyp)
    return [t for t in TAG.findall(ref) if norm_code(t) not in h]


# ------------------------------------------------------------------ run

def find_media(folder: Path, case_id: str) -> Path | None:
    hits = sorted(folder.glob(f"{case_id}.*"))
    return hits[0] if hits else None


def ingest(app: S.App, case: dict[str, Any], media: Path, kind: str, n: int, room: str | None = None) -> dict[str, Any]:
    mime = {".m4a": "audio/mp4", ".mp4": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg",
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}.get(media.suffix.lower())
    return S.ingest_capture(project_id=R.PROJECT, kind=kind, media=media.read_bytes(), filename=media.name, mime=mime,
                            client_capture_id=f"field-{case['id']}", zone_code=room or str(case.get("room") or "") or None,
                            title=case.get("title") or case.get("what"), uploaded_via="eval",
                            captured_at=f"2027-02-03T{10 + n // 60:02d}:{n % 60:02d}:00+05:30")


def transcript(app: S.App, capture_id: str) -> str:
    return " ".join(s["text"] for s in rows(app.conn, "SELECT text FROM spans WHERE capture_id = ? ORDER BY seq",
                                              (capture_id,)))


def score_voice(app: S.App, case: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    out = R.score_case(app, {**case, "input": {"kind": "audio"}}, res)
    cap = (res.get("result") or {}).get("capture") or {}
    heard = transcript(app, cap["id"]) if cap.get("id") else ""
    out["transcript"] = heard
    out["wer"] = wer(case["say"], heard) if heard else None
    out["tags_lost"] = tags_heard(case["say"], heard)
    want = (case.get("expect") or {}).get("subject_zone")
    if want:
        got = [d.get("subject_zone_id") for d in (res.get("result") or {}).get("decisions", [])]
        out["subject_zones"] = got
        wrong = [z for z in got if z != f"{R.PROJECT}:Z{want}"]
        if wrong:
            out["errors"].append(f"pinned to {', '.join(str(z).split(':Z')[-1] for z in wrong)}, not {want}")
    if cap.get("status") not in ("processed", None):
        out["errors"].insert(0, f"capture {cap.get('status')}: {cap.get('error') or ''}"[:160])
    return out


def score_photo(app: S.App, case: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    """A real plate is never a site unit: it must be flagged or handed to a person, with nothing invented."""
    r = res.get("result") or {}
    cap = r.get("capture") or {}
    obs = r.get("observations", [])
    flags = sorted({f["code"] for f in r.get("flags", [])})
    reading = transcript(app, cap["id"]) if cap.get("id") else ""
    out: dict[str, Any] = {"id": case["id"], "title": case.get("what"), "errors": [], "cost_usd": res.get("cost_usd", 0.0),
                           "latency_ms": res.get("latency_ms"), "confidence": res.get("confidence"),
                           "needs_human": res.get("needs_human"), "status": cap.get("status"), "flags": flags,
                           "linked": [o["element_id"] for o in obs if o.get("element_id")]}
    accepted = [o for o in obs if o.get("element_id") and not o.get("needs_human")]
    out["accepted_as_site_unit"] = bool(accepted) and not res.get("needs_human")
    if out["accepted_as_site_unit"]:
        out["errors"].append(f"accepted as site unit {accepted[0]['element_id']} with no hand-off")
        out["confidently_wrong"] = [o["id"] for o in accepted]
    if not res.get("needs_human") and not flags:
        out["errors"].append("neither flagged nor handed to a person")
    out["invented"] = R.invented_values(app, cap["id"]) if cap.get("id") else []
    for v in out["invented"]:
        out["errors"].append(f"invented value {v}")
    claims = [c for o in obs for c in (o.get("claims") or [])]
    read_model = next((str(c.get("value")) for c in claims if c.get("attribute") == "model_no" and c.get("value")), None)
    out["model_no_read"] = read_model
    if case.get("model_no"):
        out["model_no_right"] = bool(read_model) and norm_code(read_model) == norm_code(case["model_no"])
        out["model_no_in_reading"] = norm_code(case["model_no"]) in norm_code(reading)
    if case.get("rating"):
        out["rating_in_reading"] = norm_code(case["rating"]) in norm_code(reading)
    out["unreadable"] = not reading.strip() or "NO_TEXT" in reading
    out["reading"] = reading[:400]
    return out


def run(suite: str, only: set[str] | None, dry: bool = False) -> None:
    kind = SUITES[suite][1]
    cases = [c for c in load_cases(suite) if not only or c["id"] in only]
    settings = Settings()
    if settings.llm_mode != "openai" and not dry:
        sys.exit(f"LLM mode is {settings.llm_mode}: new recordings can only be read live. Set OPENAI_API_KEY and "
                 "AMBER_LLM_MODE=openai (about $0.01 per item).")
    folder = field_dir(suite)  # before new_app(), which points AMBER_VAR_DIR at each case's temp database
    sent = json.loads((folder / "rooms.json").read_text(encoding="utf-8")) if (folder / "rooms.json").is_file() else {}
    root = Path(tempfile.mkdtemp(prefix=f"amber-field-{suite}-"))
    started = datetime.now().strftime("%Y%m%d-%H%M%S")
    results, meta = [], {"started": started, "suite": suite}
    for n, case in enumerate(cases):
        media = find_media(folder, case["id"])
        if media is None:
            print(f"--  {case['id']} no file in {folder} (run collect first)")
            continue
        app = R.new_app(root / case["id"])
        meta.update(llm_mode=app.settings.llm_mode, models=app.llm.models)
        t0 = time.perf_counter()
        try:
            room = sent.get(case["id"]) or str(case.get("room") or "")
            res = ingest(app, case, media, kind, n, room)
            scored = (score_voice if suite == "voice" else score_photo)(app, case, res)
        except Exception as exc:  # a crash is a failed case, not a failed eval
            scored = {"id": case["id"], "title": case.get("title"), "errors": [f"crashed: {type(exc).__name__}: {exc}"],
                      "cost_usd": 0.0, "latency_ms": int((time.perf_counter() - t0) * 1000)}
        scored["room_sent"] = sent.get(case["id"])
        scored["room_expected"] = str(case.get("room") or "")
        results.append(scored)
        extra = f"WER {scored.get('wer')}" if suite == "voice" else f"model_no {scored.get('model_no_read')!r}"
        print(f"{'ok ' if not scored['errors'] else 'ERR'} {case['id']} {str(scored.get('title'))[:40]:<40} {extra:<24} "
              f"${scored.get('cost_usd') or 0:.4f}  {'; '.join(scored['errors'])[:110]}")
    shutil.rmtree(root, ignore_errors=True)
    summary = summarise(suite, results)
    if dry:
        print("\n" + json.dumps(summary, indent=1) + "\n(dry run: nothing written)")
        return
    name = "voice" if suite == "voice" else "realphoto"
    out_dir = EVAL / "results"
    out_dir.mkdir(exist_ok=True)
    (out_dir / f"{started}-{name}.json").write_text(json.dumps({"meta": meta, "summary": summary, "results": results},
                                                               indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    (out_dir / f"{started}-{name}.md").write_text(markdown(suite, meta, summary, results), encoding="utf-8")
    print("\n" + json.dumps(summary, indent=1))
    print(f"\nwritten: eval/results/{started}-{name}.md")


def summarise(suite: str, results: list[dict[str, Any]]) -> dict[str, Any]:
    ok = [r for r in results if not r["errors"]]
    costs = [r.get("cost_usd") or 0 for r in results]
    lat = sorted(r.get("latency_ms") or 0 for r in results)
    s: dict[str, Any] = {"cases": len(results), "fully_correct": len(ok),
                         "confidently_wrong": sum(len(r.get("confidently_wrong", [])) for r in results),
                         "invented_values": sum(len(r.get("invented", [])) for r in results),
                         "cost_usd_total": round(sum(costs), 4),
                         "cost_usd_per_item": round(sum(costs) / max(1, len(results)), 4),
                         "latency_ms_median": lat[len(lat) // 2] if lat else None}
    if suite == "voice":
        w = [r["wer"] for r in results if r.get("wer") is not None]
        s["wer_mean"] = round(sum(w) / len(w), 3) if w else None
        s["tags_lost"] = sum(len(r.get("tags_lost", [])) for r in results)
        s["handoff_accuracy"] = R.summarise(results).get("handoff_accuracy")
    else:
        s["accepted_as_site_unit"] = sum(1 for r in results if r.get("accepted_as_site_unit"))
        s["handed_to_person"] = sum(1 for r in results if r.get("needs_human"))
        known = [r for r in results if "model_no_right" in r]
        s["model_no_read_right"] = f"{sum(1 for r in known if r['model_no_right'])}/{len(known)}"
        s["model_no_in_reading"] = f"{sum(1 for r in known if r['model_no_in_reading'])}/{len(known)}"
        rated = [r for r in results if "rating_in_reading" in r]
        s["rating_in_reading"] = f"{sum(1 for r in rated if r['rating_in_reading'])}/{len(rated)}"
        s["unreadable"] = sum(1 for r in results if r.get("unreadable"))
    return s


def markdown(suite: str, meta: dict[str, Any], summary: dict[str, Any], results: list[dict[str, Any]]) -> str:
    title = "Voice eval (G6): real phone audio" if suite == "voice" else "Real-photo eval (G5): rating plates"
    lines = [f"# {title}, {meta['started']}", "", f"Mode: {meta.get('llm_mode')}  ", f"Models: {meta.get('models')}", "",
             "| Metric | Value |", "|---|---|"] + [f"| {k} | {v} |" for k, v in summary.items()] + [""]
    if suite == "voice":
        lines += ["| Case | OK | WER | Tags lost | Errors | Transcript |", "|---|---|---|---|---|---|"]
        for r in results:
            lines.append(f"| {r['id']} | {'✓' if not r['errors'] else '✗'} | {r.get('wer')} | {', '.join(r.get('tags_lost', []))} | "
                         f"{'; '.join(r['errors'])[:160]} | {str(r.get('transcript', ''))[:160]} |")
    else:
        lines += ["| Photo | What | OK | Handed to a person | Flags | Model no. read | Right? | Errors |",
                  "|---|---|---|---|---|---|---|---|"]
        for r in results:
            lines.append(f"| {r['id']} | {r.get('title')} | {'✓' if not r['errors'] else '✗'} | {r.get('needs_human')} | "
                         f"{', '.join(r.get('flags', []))} | {r.get('model_no_read')} | {r.get('model_no_right', '—')} | "
                         f"{'; '.join(r['errors'])[:160]} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="copy the app's uploads into backend/var/field/<suite>/")
    c.add_argument("--suite", choices=SUITES, required=True)
    c.add_argument("--since", required=True, help="when you started recording, your local time, e.g. 2026-12-08T18:00")
    c.add_argument("--db", type=Path, help="the server's database (default: backend/var/app.db)")
    r = sub.add_parser("run", help="score the collected files with live models")
    r.add_argument("--suite", choices=SUITES, required=True)
    r.add_argument("--only", help="comma-separated case ids")
    r.add_argument("--dry", action="store_true", help="allow replay mode, to check the files and the plumbing ($0; "
                   "new recordings then come back not_read, so the scores mean nothing)")
    a = ap.parse_args()
    if a.cmd == "collect":
        collect(a.suite, a.since, a.db)
    else:
        run(a.suite, set(a.only.split(",")) if a.only else None, a.dry)


if __name__ == "__main__":
    main()
