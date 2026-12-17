"""Site Foresight output: a JSON report per room, a readable Markdown rendering, and the door brief page.

Everything here is written by code from the gate and the planner (templates, no model), so it can't say anything the
numbers don't. Two words it never uses: "impossible" (covering work is a cost to undo, see reversal_costs.yaml) and
"safe" (CLEAR means "everything under it is verified and every dependency is known", nothing more).
"""

from __future__ import annotations

from html import escape
from typing import Any

from . import rules as R
from .graph import Graph
from .planner import money
from .site import Site

VERB = {"screed": "screed", "tiling": "tile", "plaster": "plaster", "drywall": "board", "waterproofing": "waterproof"}
SCHEMA_VERSION = 1


def _short(site: Site, codes: list[str]) -> str:
    names = list(dict.fromkeys(R.trade_label(site.tasks[c].trade) if site.tasks[c].trade else site.tasks[c].name
                               for c in codes))  # two conduit tasks read "electrical conduit rough-in", once
    if not names:
        return "the work under it"
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def key_line(site: Site, room: str, gate: dict[str, Any], forecasts: list[dict[str, Any]]) -> str:
    """The single most important line for the door: the gate, then the decision for the most urgent covering task."""
    holds = [g for g in gate["gates"] if g["status"] == "HOLD"]
    if gate["status"] == "HOLD" and holds:
        g = min(holds, key=lambda g: (not g["started"], g["starts"]))  # work already going on over it comes first
        if g["started"] or not g["unverified_under"]:
            # already started, or a HOLD for a cure or test wait (everything under it is verified): the gate's own
            # headline says what to wait for and until when
            return g["headline"]
        k = site.tasks[g["task"]]
        what = f"{VERB[k.trade]} Room {room}" if k.trade in VERB else f"start {k.name} ({k.code})"
        un = g["unverified_under"]
        line = f"HOLD — do not {what} until {_short(site, un)} {'is' if len(un) == 1 else 'are'} verified."
        f = next((f for f in forecasts if f["task"] == g["task"]), None)
        if f and f.get("forecast") == "ok":
            line += " " + f["recommendation"]["text"]
        elif f:
            line += " " + f["summary"]
        return line
    if gate["status"] == "UNVERIFIED":
        if gate.get("finished"):
            return gate["headline"]  # a finished room: the reason is the check it asks for, not coverage
        if gate["coverage"]["complete"]:
            # every dependency is known, so the reason is in a gate: say it rather than "known for 3 of 3"
            g = next((g for g in gate["gates"] if g["status"] == "UNVERIFIED" and g["reasons"]), None)
            if g:
                return f"UNVERIFIED — scan before covering. {g['reasons'][-1]}"
            return gate["headline"]  # a reason about the room, not one covering task (gate_room)
        return f"UNVERIFIED — scan before covering. {gate['coverage']['text']}"
    return gate["headline"]


def room_report(site: Site, graph: Graph, gate: dict[str, Any], forecasts: list[dict[str, Any]]) -> dict[str, Any]:
    room = gate["room"]
    codes = {t.code for t in site.room_tasks(room)}
    suggested = [e.as_dict() for e in graph.suggested() if e.first in codes or e.then in codes]
    edges = [e.as_dict() for e in graph.edges if e.first in codes or e.then in codes]
    return {"schema": SCHEMA_VERSION, "room": room, "as_of": site.as_of.isoformat(), "status": gate["status"],
            "key_line": key_line(site, room, gate, forecasts), "headline": gate["headline"], "coverage": gate["coverage"],
            "gates": gate["gates"], "forecasts": forecasts, "suggested_links": suggested, "links": edges,
            "tasks": [{"code": t.code, "name": t.name, "trade": t.trade, "start": t.start.isoformat(),
                       "finish": t.finish.isoformat(), "progress": round(t.progress, 3), "verified_by_role": t.verified_by_role,
                       "material": t.material, "material_eta": t.material_eta.isoformat() if t.material_eta else None}
                      for t in site.room_tasks(room)],
            "room_reasons": gate.get("reasons", []), "problems": gate["problems"], "currency": R.currency()}


# ------------------------------------------------------------------ Markdown (site-foresight explain)

def room_markdown(rep: dict[str, Any]) -> str:
    out = [f"# Room {rep['room']}: {rep['status']}", "", f"**{rep['key_line']}**", "",
           f"As of {rep['as_of']}. {rep['coverage']['text']}"]
    for u in rep["coverage"]["unknown"]:
        out.append(f"- unknown: {u['name']} ({u['code']}): {u['why']}")
    out += ["", "## Gate (no model: the dependency graph and what people verified)", ""]
    for r in rep.get("room_reasons") or []:
        out.append(f"- **Room:** {r}")
    for g in rep["gates"]:
        out.append(f"- **{g['status']}** {g['headline']}")
        for r in g["reasons"]:
            out.append(f"  - {r}")
    if not rep["gates"]:
        out.append("- No covering work in this room.")
    for f in rep["forecasts"]:
        out += ["", f"## Forecast for {f['task']}", ""]
        if f.get("forecast") != "ok":
            out.append(f["summary"])
            continue
        out += [f"Chance the cover goes on over unfinished work if nothing is done: **{f['p_conflict']:.0%}** "
                f"(confidence {f['confidence']['label']}: ensemble members say {', '.join(f'{p:.0%}' for p in f['confidence']['p_conflict_by_member'])}).",
                "", f"**{f['recommendation']['text']}**", "",
                "| Option | Best day | Decide by | P(conflict) | Expected cost | 10–90% range | Schedule impact |",
                "|---|---|---|---|---|---|---|"]
        for o in f["options"]:
            if o.get("available") is False:
                out.append(f"| {o['label']} | — | — | — | — | — | {o['note']} |")
                continue
            out.append(f"| {o['label']}{' (' + o['note'] + ')' if o.get('note') else ''} | {o['best_date'] or 'n/a'} | "
                       f"{o['decide_by'] or 'n/a'} | {o['p_conflict']:.0%} | {money(o['expected_cost'])} | "
                       f"{money(o['cost_range'][0])}–{money(o['cost_range'][1])} | {o['schedule_impact_days']:g} "
                       f"day{'' if o['schedule_impact_days'] == 1 else 's'} |")
        out += ["", "_Expected cost is the average over the imagined futures; when a costly conflict is unlikely it "
                    "can sit outside the 10–90% range._"]
        out += ["", "If nothing is done, most likely: " + f["consequence_chain"]["text"], "", "Assumptions:"]
        out += [f"- {a}" for a in f["assumptions"]]
        out.append(f"\n_{f['rollouts']} imagined futures per option and day, seed {f['seed']}._")
    if rep["suggested_links"]:
        out += ["", "## Links a model suggested (not used until confirmed)", ""]
        for e in rep["suggested_links"]:
            out.append(f"- `{e['id']}` from {e['source_doc']}: “{e['quote']}” → confirm with "
                       f"`site-foresight confirm-link \"{e['id']}\" --role SITE_ENGINEER`")
    if rep["problems"]:
        out += ["", "## Data problems", ""] + [f"- {p}" for p in rep["problems"]]
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ the door brief (HTML)

def _e(v: Any) -> str:
    return escape("" if v is None else str(v))


CSS = ".v-hold{background:var(--crit)}.v-unverified{background:var(--warn)}.v-clear{background:var(--ok)}" \
      "table{border-collapse:collapse;width:100%;font-size:.85rem}td,th{border-bottom:1px solid var(--line);padding:4px 6px;text-align:left}"


def foresight_card(rep: dict[str, Any], made_at: str | None = None) -> str:
    """The Site Foresight block for a room brief: the gate status and the single most important line."""
    st = rep["status"]
    cls = {"HOLD": "crit", "UNVERIFIED": "warn", "CLEAR": ""}[st]
    rows = "".join(f"<li>{_e(g['headline'])}</li>" for g in rep["gates"]
                   if not ((g["verified"] or (g["done"] and g["status"] == "CLEAR")) and g["status"] != "HOLD"))
    fc = ""
    for f in rep["forecasts"]:
        if f.get("forecast") != "ok":
            continue
        opts = "".join(f"<tr><td>{_e(o['label'])}</td><td>{_e(o['decide_by'] or '—')}</td><td>{o['p_conflict']:.0%}</td>"
                       f"<td>{_e(money(o['expected_cost']))}</td><td>{o['schedule_impact_days']:g} d</td></tr>"
                       for o in f["options"] if o.get("available") is not False)
        fc += (f"<details><summary>Options for {_e(f['task'])} (if nothing is done: {f['p_conflict']:.0%} chance it is covered "
               f"unfinished)</summary><table><tr><th>Option</th><th>Decide by</th><th>P(conflict)</th><th>Expected</th>"
               f"<th>Delay</th></tr>{opts}</table><p class=small>If nothing is done: {_e(f['consequence_chain']['text'])}</p>"
               f"<p class='muted small'>Costs are placeholder rates. Confidence {_e(f['confidence']['label'])}.</p></details>")
    age = f" · forecast made {_e((made_at or '')[:16].replace('T', ' '))} UTC" if made_at else ""
    if not made_at and not rep["forecasts"] and any(g["status"] == "HOLD" and g["unverified_under"] for g in rep["gates"]):
        # the gate is live, but no forecast was saved (no `site-foresight run` yet, or its folder was deleted): say so,
        # so a door with no options and no decide-by date is never mistaken for "nothing to decide"
        fc += ("<p class='muted small'>No forecast saved yet, so no options or decide-by date: run "
               "<code>site-foresight run</code>.</p>")
    # the coverage line, unless the key line already is it (Room 302 printed it twice)
    cov_line = ("" if rep["coverage"]["text"] in rep["key_line"]
                else f"<div class='muted small'>{_e(rep['coverage']['text'])}</div>")
    return (f"<div class='card {cls}'><div class=code>SITE FORESIGHT · <span class='verdict v-{st.lower()}'>{_e(st)}</span></div>"
            f"<p><b>{_e(rep['key_line'])}</b></p>{cov_line}"
            f"{f'<ul class=small>{rows}</ul>' if rows else ''}{fc}"
            f"<div class='muted small'>Gate written by code from the dependency graph and what people verified; forecast "
            f"from the trained world model{age}.</div></div>")


def error_card(message: str) -> str:
    """Shown instead of the gate when Site Foresight can't read its data: never silence, never CLEAR."""
    return (f"<div class='card warn'><div class=code>SITE FORESIGHT · <span class='verdict v-unverified'>UNVERIFIED</span></div>"
            f"<p><b>UNVERIFIED — scan before covering.</b> Site Foresight could not read its site data, so it can't say "
            f"what is under the work here.</p><div class='muted small'>{_e(message)}</div></div>")


def error_page(room: str, message: str) -> str:
    from ..pages import FAVICON, STYLE
    return (f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Room {_e(room)} · Site Foresight</title>{FAVICON}<style>{STYLE}{CSS}</style></head><body><main>"
            f"<div class=code>ROOM {_e(room)}</div><h1>Room {_e(room)}</h1>{error_card(message)}</main></body></html>")


def door_page(rep: dict[str, Any], made_at: str | None = None) -> str:
    """A standalone door brief for a Site Foresight room, in the same style as Amber's room brief (pages.py)."""
    from ..pages import FAVICON, STYLE
    tasks = "".join(f"<li><span class=code>{_e(t['code'])}</span> {_e(t['name'])} <span class='muted small'>{_e(t['start'])} → "
                    f"{_e(t['finish'])} · {t['progress']:.0%}{' · verified by ' + _e(t['verified_by_role'].replace('_', ' ').lower()) if t['verified_by_role'] else ''}"
                    f"</span></li>" for t in rep["tasks"])
    sug = "".join(f"<li><span class=code>{_e(e['id'])}</span> “{_e(e['quote'])}” <span class='muted small'>({_e(e['source_doc'])}; "
                  f"not used until a person confirms it)</span></li>" for e in rep["suggested_links"])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Room {_e(rep['room'])} · Site Foresight</title>{FAVICON}<style>{STYLE}{CSS}</style></head><body><main>
<div class=code>ROOM {_e(rep['room'])}</div><h1>Room {_e(rep['room'])}</h1><div class=sub>Amber door brief · Site Foresight · as of {_e(rep['as_of'])}</div>
{foresight_card(rep, made_at)}
<h2>Work in this room</h2><ul>{tasks}</ul>
{f'<h2>Suggested links</h2><ul class=small>{sug}</ul>' if sug else ''}
</main></body></html>"""


def plain_status_line(rep: dict[str, Any]) -> str:
    return f"{rep['room']:<6}{rep['status']:<11}{rep['coverage']['known']}/{rep['coverage']['total']} known  {rep['key_line']}"

