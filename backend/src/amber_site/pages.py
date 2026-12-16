"""Small server-rendered pages for people on site: the room brief behind each door's QR code, and the
printable sheet of door QR codes. Both read the same service functions Amber calls over MCP."""

from __future__ import annotations

from html import escape
from typing import Any
from urllib.parse import quote

# The dashboard's icon (web/index.html): a location pin on the Amber orange.
FAVICON = ("<link rel=icon href=\"data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
           "<rect width='32' height='32' rx='7' fill='%23c2571a'/><path d='M16 6c-4.4 0-8 3.4-8 7.7C8 19.5 16 26 16 26s8-6.5 "
           "8-12.3C24 9.4 20.4 6 16 6zm0 10.6a2.9 2.9 0 110-5.8 2.9 2.9 0 010 5.8z' fill='white'/></svg>\">")

STYLE = """
:root{--bg:#f6f5f2;--fg:#1c1b19;--muted:#6b6862;--card:#fff;--line:#dedbd4;--accent:#b4531f;--crit:#c0392b;--warn:#b7791f;--ok:#2f855a}
@media (prefers-color-scheme:dark){:root{--bg:#161513;--fg:#ecebe7;--muted:#a19d95;--card:#201f1c;--line:#34322e;--accent:#e08a50;
--crit:#ef6b5b;--warn:#e0a84a;--ok:#5fbf8a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.45 system-ui,sans-serif}
main{max-width:620px;margin:0 auto;padding:18px 16px 40px}h1{font-size:1.35rem;margin:0}h2{font-size:1rem;margin:22px 0 8px}
.sub{color:var(--muted);font-size:.9rem;margin:2px 0 14px}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;
padding:12px 14px;margin:0 0 10px}.verdict{display:inline-block;border-radius:999px;padding:2px 10px;font-weight:600;font-size:.85rem;
color:#fff}.v-ok{background:var(--ok)}.v-check{background:var(--warn)}.v-stop{background:var(--crit)}
ul{margin:0;padding-left:18px}li{margin:4px 0}.muted{color:var(--muted)}.small{font-size:.85rem}
.crit{border-left:4px solid var(--crit)}.warn{border-left:4px solid var(--warn)}.code{font:600 .78rem ui-monospace,monospace;color:var(--muted)}
a{color:var(--accent)}.btns{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}.btns a{background:var(--accent);color:#fff;text-decoration:none;
border-radius:8px;padding:9px 14px;font-weight:600;font-size:.92rem}.btns a.alt{background:transparent;color:var(--accent);border:1px solid var(--accent)}
details{margin-top:6px}summary{cursor:pointer;color:var(--muted);font-size:.85rem}
"""


def _e(v: Any) -> str:
    return escape("" if v is None else str(v))


def _sources(sources: list[dict[str, Any]]) -> str:
    if not sources:
        return ""
    items = "".join(f"<li><span class=code>{_e(s.get('doc'))}</span> {_e(s.get('locator'))}</li>" for s in sources[:40])
    return f"<details><summary>Sources ({len(sources)})</summary><ul class=small>{items}</ul></details>"


def room_page(env: dict[str, Any], project_id: str, map_url: str | None, foresight_html: str = "") -> str:
    r = env["result"]
    z = r["zone"]
    v = r["verdict"]
    words = {"ok": "Nothing open", "check": "Check before work", "stop": "Stop: critical issue open"}[v]
    flags = "".join(
        f"<div class='card {'crit' if f['severity'] == 'critical' else 'warn' if f['severity'] == 'warning' else ''}'>"
        f"<div class=code>{_e(f['severity'].upper())} · {_e(f['code'])}</div>{_e(f['message'])}</div>" for f in r["open_flags"][:8])
    more = len(r["open_flags"]) - 8
    changes = "".join(f"<li><span class=code>{_e((c['at'] or '')[:10])}</span> {_e(c['summary'])} "
                      f"<span class='muted small'>({_e(c['status'])})</span></li>" for c in r["recent_changes"])
    notes = "".join(f"<div class=card><div class=code>{_e((n['at'] or '')[:16].replace('T', ' '))}</div>“{_e(n['text'])}”"
                    + (f"<div class='muted small'>Amber: {_e('; '.join(n['amber_did']))}</div>" if n["amber_did"] else "")
                    + "</div>" for n in r["notes"])
    svc = r["behind_walls"]["services"]
    walls = "".join(
        f"<div class='card {'crit' if s['criticality'] == 'critical' else 'warn'}'><b>{_e(s['label'])}</b>"
        f"<div class='muted small'>{_e(s['kind_label'])} · {_e(s['carries'] or '')} · {s['height_m'][0]:g}"
        f"{'' if s['height_m'][0] == s['height_m'][1] else '–' + format(s['height_m'][1], 'g')} m above the floor"
        + (f" · recorded {_e(s['record']['closed_on'])} by {_e((s['record']['recorded_by_role'] or '').replace('_', ' ').lower())}"
           if s["record"] else "") + "</div></div>" for s in svc)
    if not svc:
        walls = ("<p class=muted>Recorded before close-up: nothing in these walls. Still scan before drilling.</p>"
                 if r["behind_walls"]["documented"] else
                 "<p class=muted>No record of what went into these walls before they were closed. That doesn't mean they're "
                 "empty: scan before drilling.</p>")
    sched = "".join(f"<li><span class=code>{_e(t['code'])}</span> {_e(t['name'])} <span class='muted small'>{_e(t['start'])} → "
                    f"{_e(t['finish'])}</span></li>" for t in r["schedule"])
    items = ", ".join(f"<b>{_e(e['tag'])}</b>" for e in r["elements_here"]) or "none"
    btns = ""
    if map_url:
        btns += f"<a href='{_e(map_url)}'>See it in 3D</a>"
    btns += f"<a class=alt href='/upload?project={quote(project_id)}&zone={quote(z['code'])}'>Leave a note or photo</a>"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_e(z['name'])} {_e(z['code'])}</title>{FAVICON}<style>{STYLE}</style></head><body><main>
<div class=code>ROOM {_e(z['code'])}{' · ' + _e(z['marker_id']) if z['marker_id'] else ''}</div>
<h1>{_e(z['name'])}</h1><div class=sub>Amber room brief · <span class='verdict v-{v}'>{words}</span></div>
<div class=card><ul>{''.join(f'<li>{_e(line)}</li>' for line in r['summary'])}</ul>
<div class='muted small' style='margin-top:6px'>Written by code from the site records (no model) · confidence {env['confidence']:.2f}</div></div>
{foresight_html}<div class=btns>{btns}</div>
<h2>Open flags ({len(r['open_flags'])})</h2>{flags or '<p class=muted>None.</p>'}{f'<p class="muted small">…and {more} more.</p>' if more > 0 else ''}
<h2>What's planned here</h2><p>{items}</p>
{''.join(f"<p class=small>↪ {_e(m['tag'])} moved here from {_e(m['from'])}</p>" for m in r['moved_in'])}
{''.join(f"<div class='card warn'>{_e(m['tag'])} is drawn here but was moved to {_e(m['now_in'])}. Don't install it from the old drawing.</div>" for m in r['drawn_here_but_moved'])}
<h2>Behind the walls</h2>{walls}
<h2>What changed recently</h2>{f'<ul>{changes}</ul>' if changes else '<p class=muted>No recorded decisions or observations yet.</p>'}
<h2>Notes left here</h2>{notes or '<p class=muted>No notes.</p>'}
<h2>Waiting for approval ({len(r['pending_actions'])})</h2>
{'<ul>' + ''.join(f"<li>{_e(a['title'])}</li>" for a in r['pending_actions']) + '</ul>' if r['pending_actions'] else '<p class=muted>Nothing.</p>'}
<h2>Schedule here</h2>{f'<ul>{sched}</ul>' if sched else '<p class=muted>No tasks in this room.</p>'}
{_sources(env['sources'])}
</main></body></html>"""


def qr_sheet(project: dict[str, Any], zones: list[dict[str, Any]], base: str) -> str:
    """One printable sign per room with a QR marker. Scanning opens /room/<marker> on this server."""
    import segno
    cards = []
    for z in sorted(zones, key=lambda z: z["code"]):
        if not z.get("marker_id"):
            continue
        link = f"{base}/room/{quote(z['marker_id'])}?project={quote(project['id'])}"
        svg = segno.make(link, error="m").svg_inline(border=3, dark="#000", light="#fff", omitsize=True)
        cards.append(f"<div class=sign id='{_e(z['marker_id'])}' tabindex=0 role=button "
                     f"aria-label='Show only the {_e(z['name'])} code'><div class=code>ROOM {_e(z['code'])}</div><h2>{_e(z['name'])}</h2>{svg}"
                     f"<p class=small>Scan for the Amber room brief: what's here, open flags, what changed, what's behind the walls.</p>"
                     f"<p class='code url'>{_e(z['marker_id'])}</p></div>")
    skipped = [z for z in zones if not z.get("marker_id")]
    note = (f"<p class='muted small'>No QR marker on the drawing for: {', '.join(_e(z['name'] + ' ' + z['code']) for z in skipped)}. "
            "Add a marker id to the room to print its sign.</p>" if skipped else "")
    local = "localhost" in base or "127.0.0.1" in base
    warn = ("<p class='card warn small'>These codes point at <b>" + _e(base) + "</b>, which phones on site can't reach. Set "
            "<code>AMBER_PUBLIC_URL</code> to the tunnel or server address and reload before printing.</p>") if local else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Door QR codes</title>{FAVICON}<style>{STYLE}
main{{max-width:1000px}}.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px}}
.sign{{background:#fff;color:#111;border:2px solid #111;border-radius:12px;padding:14px;text-align:center;break-inside:avoid;
min-width:0;cursor:zoom-in}}.sign:hover,.sign:focus-visible{{outline:3px solid var(--accent);outline-offset:2px}}
.sign h2{{margin:2px 0 8px;font-size:1.15rem}}.sign svg{{display:block;width:100%;max-width:200px;height:auto;margin:0 auto}}
.sign .code{{color:#555}}.url{{word-break:break-all}}.focusbar{{display:none}}
body.focus .grid{{display:block}}body.focus .sign{{display:none}}body.focus .sign.on{{display:block;max-width:480px;margin:0 auto;cursor:zoom-out}}
body.focus .sign.on svg{{max-width:min(420px,80vw,62vh)}}body.focus .intro{{display:none}}
body.focus .focusbar{{display:flex;gap:10px;align-items:center;justify-content:space-between;margin:0 0 12px}}
.focusbar button{{background:var(--accent);color:#fff;border:0;border-radius:8px;padding:9px 14px;font:inherit;font-weight:600;cursor:pointer}}
@media print{{.noprint{{display:none!important}}body{{background:#fff}}main{{padding:0}}.sign{{outline:none!important}}}}
</style></head><body><main><div class='noprint intro'><h1>Door QR codes · {_e(project['name'])}</h1>
<p class=sub>Print and fix one to each room's door. Anyone on site scans it with the phone camera (no app needed) to get
the room brief. {len(cards)} sign{'s' * (len(cards) != 1)}. Tap a sign to show only that code (phone scanners pick
whichever code they see first).</p>{warn}{note}</div>
<div class='noprint focusbar'><span class=muted id=focusname></span><button type=button id=showall>Show all rooms</button></div>
<div class=grid>{''.join(cards)}</div></main>
<script>
// One code on screen at a time, so a phone scanner can't pick the neighbouring room. #<marker> keeps it on reload/back.
const signs=[...document.querySelectorAll('.sign')];
function show(id){{const on=signs.find(s=>s.id===id);document.body.classList.toggle('focus',!!on);
signs.forEach(s=>s.classList.toggle('on',s===on));
document.getElementById('focusname').textContent=on?'Showing only '+on.querySelector('h2').textContent+'. Print prints just this sign.':'';
if(on)scrollTo(0,0)}}
function go(id){{if(id)location.hash=encodeURIComponent(id);else history.pushState('',document.title,location.pathname+location.search);show(id)}}
signs.forEach(s=>{{s.onclick=()=>go(document.body.classList.contains('focus')?null:s.id);
s.onkeydown=e=>{{if(e.key==='Enter'||e.key===' '){{e.preventDefault();s.click()}}}}}});
document.getElementById('showall').onclick=()=>go(null);
addEventListener('keydown',e=>{{if(e.key==='Escape'&&document.body.classList.contains('focus'))go(null)}});
addEventListener('hashchange',()=>show(decodeURIComponent(location.hash.slice(1))));
show(decodeURIComponent(location.hash.slice(1)));
</script></body></html>"""
