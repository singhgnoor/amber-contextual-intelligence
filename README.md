# Site Memory for Amber

**Reliable eyes on the job site for every manager.** Amber hears what was decided on site, catches the wrong unit, the
short delivery and the pipe behind the wall before they cost a day, and shows the proof behind every answer.

Kaya AI Grand Challenge · **Track 02, Contextual Intelligence** · an MCP server Amber can call directly ·
**[Pitch deck](docs/pitch-deck.pdf)** (10 slides, [PPTX](docs/pitch-deck.pptx))

| It saves you | The proof (sample site, synthetic data) | See it |
|---|---|---|
| **Opening a wall to find pipes and wires** | `check_drill` says **stop**: a DN25 water feed runs 37 mm from the drill point, from the record made before the wall was boarded. A wall nobody recorded gets *"no record, scan it"*, never *"clear"* | [Amber in 6 calls](#amber-in-6-calls), step 3 |
| **Installing the wrong unit** | The SB-2 nameplate photo reads 35 kA; the spec and the PO need 50 kA. A stop-work flag cites the photo line, the spec clause and the order line; a hold and a deviation request are drafted | Dashboard → Today |
| **Signing for a short delivery** | Delivery note DN-7734 shows 2 of 3 PDUs on PO-1080; procurement is told, a supplier notice is drafted | Dashboard → Stock |
| **Decisions that never reach the drawing** | A spoken *"move DB-3C to the corridor"* becomes a pinned decision with its recording timestamp. Once a person approves, the MEP coordinator is told and the 3D Ideal map moves the panel | `tools/amber_story.py --with-person` |
| **Guesses passed off as answers** | Ask what fault rating ATS-1 needs: no clause covers it, so it says so and routes the question to a person | [Amber in 6 calls](#amber-in-6-calls), step 4 |
| **Nobody watching the cameras** | Site watch reads fixed CCTV against the records: DB-3C installed against its move decision, drilling where the wall hides a live water feed, a pallet left in the egress corridor. 17/17 labelled camera sequences, 9 of them traps that must stay quiet | [Site watch](docs/site-watch.md) |
| **Being right only on the demo** | The [Judge Pack](#try-it-on-inputs-it-has-never-seen): 8 new inputs the demo never used, with expected results written from the records | `eval/run_eval.py --suite judge` |

`30/30 capture cases, live` · `8/8 on new inputs` · `0 confidently wrong` · `0 invented values` · `$0.006 and 9.7 s per capture` · `23 MCP tools`

Runs on your machine in three commands, **fully offline** on recorded model responses. An OpenAI key is needed only to
read *your own* photos and voice memos ([what needs a key](#what-needs-a-key)). There is no hosted demo ([why](#why-there-is-no-hosted-demo)).

<img src="docs/img/dashboard.jpg" alt="Site Memory dashboard opening on Today: the plan of Level 3 with pins coloured by status, and the day's summary: 2 items to stop work on (SB-2 breaks the spec, CRAH-A1 is the wrong unit), 11 waiting for an OK, 3 late deliveries" width="100%">

---

## The problem

On a site walk someone says *"move DB-3C out to the spine corridor, the new cable tray clashes with it."* Everyone
agrees, and nobody updates drawing E-301. Three weeks later the next trade installs from the drawing, and the panel
ends up back in the wrong room.

Decisions on site are spoken, photographed and texted. None of that reaches the drawings, the spec checks, the
purchase orders or the next person to stand in that spot. **Site Memory captures those decisions, pins each one to
the spot it is about, checks it against the spec, the orders and the schedule, and keeps the answer ready for a
person, or for Amber over MCP.**

## A superintendent's day with it

| When | What happens |
|---|---|
| **07:30 walk** | The MEP coordinator records a voice memo in the **Eyes of Amber** app. Within a minute the dashboard shows the DB-3C move pinned in the corridor. Fire-stopping work is already planned there on the same days, so the move waits for a person, and a draft revision of drawing E-301 is ready to approve. |
| **09:10 nameplate** | A worker photographs the nameplate on SB-2. It reads **35 kA**, but spec 26 24 13 §2.3.C requires **at least 50 kA**. A critical flag goes up, citing the photo line and the spec clause, and the engineer of record gets a heads-up. |
| **11:00 delivery** | A photo of delivery note DN-7734 shows one PDU short on PO-1080, so a notice to the vendor is drafted. |
| **14:00 "install a fan isolator"** | That isolator is on no order and not in the site store, so a procurement request goes to the bid leveler with the quantity and a needed-by date. If someone just says *"that AC thing"*, it asks a question instead. It never orders a guess. |
| **15:30 before drilling** | A fitter is about to fix a cable-ladder bracket to the Electrical Room's east wall at 1.15 m. The drill check says **stop**: a DN25 water feed to the riser runs 37 mm away, recorded before the wall was boarded. A wall nobody recorded gets *"no record, scan it"*, never *"clear"*. |
| **At any door** | Anyone scans the room's QR sign with a phone camera (no app) and gets the Amber room brief: what's planned in the room, open flags, approvals waiting, what changed recently, notes left there and what's behind the walls. |
| **Any time** | Someone asks *"why is DB-3C here?"* and gets the decision, who made it, the recording timestamp, the drawing row, the spec clause and the order line. |
| **End of day** | The superintendent approves or rejects drafted actions in one tab. **Nothing commits until a person approves it**, and agents can't approve. |

## What's in the box

<table>
<tr>
<td width="62%"><img src="docs/img/photo-on-wall.jpg" alt="3D Ideal map: the SB-2 nameplate photo shown on the electrical room wall with an orange frame, and its flags in the side panel"></td>
<td><b>Photos on the wall (3D).</b> Every site photo appears on the 3D map as a card on the wall it shows. The frame turns red or amber when Amber flagged something. When the phone recorded where the photo was taken, a camera marker shows that spot. Pin it to the exact wall and crop the part that matters. <a href="README.sitemap.md#site-photos-on-walls-3d">More</a></td>
</tr>
<tr>
<td><img src="docs/img/behind-walls-drill.jpg" alt="3D map with pipes and conduits drawn inside the Electrical Room walls and a red STOP marker where someone wants to drill"></td>
<td><b>What's behind this wall (3D).</b> What went into each wall before it was closed (water, sprinkler, electrical and data runs, at their recorded height) is drawn inside the walls. <b>Check before drilling</b>: click a wall and get stop / check / clear / unknown, citing the close-up record. Amber gets the same answer over MCP (<code>check_drill</code>). <a href="README.sitemap.md#behind-the-walls-and-the-drill-check-3d">More</a></td>
</tr>
<tr>
<td><img src="docs/img/room-brief-phone.jpg" alt="Room brief on a phone: Electrical Room 304 with a red Stop badge and a summary" width="170"></td>
<td><b>A QR code on every door.</b> Print the signs from the dashboard (<b>Door QR signs</b>). Scanning one opens the room brief, written by code from the records: what's here, open flags, approvals waiting, recent changes, notes left in the room and what's in the walls. Notes left in a room also show as cards on its wall in 3D, with what Amber did with them.</td>
</tr>
<tr>
<td><img src="docs/img/phone-upload.jpg" alt="Eyes of Amber web capture form on a phone" width="170"></td>
<td><b>Eyes of Amber (Android + web form).</b> Workers scan the dashboard's QR code once, then send a photo, a voice memo or a note with the room they are in. A failed send stays on the phone and can be retried without creating a duplicate. The app sends a random device ID and never a name. <b>A photo nobody could read is refused on the spot</b>: blur, glare over the label, too dark, washed out or too small is caught on the phone the moment the camera returns, with one instruction ("Tilt the phone so the light doesn't reflect, then retake"), and the portal checks again on upload. <b>The site talks back</b>: a decision made about your report, work to hold in the room you're in, a photo to retake or a message from the site manager arrives as a phone notification, and the dashboard (<b>Sent to phones</b>) shows which phones tapped "Got it". <a href="mobile/README.md">App</a> · <a href="https://github.com/singhgnoor/amber-contextual-intelligence/releases/latest">APK</a></td>
</tr>
<tr>
<td><img src="docs/img/flags-approvals-raised.jpg" alt="Problems, Needs your OK and Sent to people panels side by side"></td>
<td><b>Problems, approvals and an outbox for Amber.</b> Every flag cites its evidence (<b>Problems</b>). Drafted actions wait for a person (<b>Needs your OK</b>). What someone off site must hear about is <i>raised</i> to a <b>role</b> (engineer of record, bid leveler, MEP coordinator). Amber's agents pick these up over MCP or a signed webhook (<b>Sent to people</b>).</td>
</tr>
<tr>
<td colspan="2"><b>Seen installed ✓ (install checks).</b> A worker finishes a job, picks the room and sends 1-3 photos of the unit's nameplate or tag sticker (or one short pan). Amber reads the printed text twice, and code decides: the 3D and 2D maps show <b>✓ Seen installed</b> on the planned item, <b>✗ Wrong unit</b> when the model doesn't match the drawing and order, or a dashed <b>ghost</b> where a unit was actually seen, with a line back to its planned spot. A unit installed where the drawing puts it while a recorded decision moves it elsewhere gets <b>⚠ Installed against a move decision</b>, with a line to where the decision puts it: a warning while the move waits for review, critical once it is approved. A wrong unit or a unit in the wrong room opens a flag raised to the site manager. Rooms with identical units (CH-1/CH-2) need a tap or the item's name: a nameplate alone never picks one. Dashboard tab <b>Installs</b>, MCP <code>log_install_check</code> / <code>install_status</code>.</td>
</tr>
<tr>
<td colspan="2"><b>RFIs: Amber answers first, a person when it can't.</b> A site engineer asks for a fact or a decision (dashboard tab <b>Questions</b>, or MCP <code>raise_rfi</code>). Amber answers only when it can cite the source: a checked spec rule built by code ("Spec 26 24 13 §2.3.C requires at least 50 kA … 35 kA would not meet it"), the order line and deliveries ("is it late?"), the unit's last recorded place and the work that still needs it ("Where is the generator stored?"), the element's decision trail with the reason given on the recording ("Why was DB-3C moved?"), or a grounding-checked answer over the decision trail, spec clauses and transcripts. Otherwise the RFI is raised to the site manager through the outbox, with the closest records attached as <i>not an answer</i>. The person answers in the portal; that closes the raise. "Nothing found", "not verified" and "no model available" are kept apart.</td>
</tr>
<tr>
<td colspan="2"><b>Procurement context for Amber.</b> A delivery that will miss the work it is for becomes a <code>LATE_DELIVERY</code> flag raised to the procurement lead, and <i>"Is the SB-2 delivery late?"</i> is answered by code. Every delivery records which room it went into and how that is known; every unit has a <i>last recorded</i> place (never "is at") and, until it reaches its room, the task that needs it there and by when. A unit photographed in the laydown is <i>in storage</i>, not a wrong room. When a unit is moved, <code>record_unit_move</code> says it out loud: <i>"GEN-1 moved from Loading Bay 308 (last recorded there … delivery DN-7741) to Hoist Landing 311"</i>. A flag that resolves and comes back is raised again. MCP <code>check_inventory</code> / <code>record_unit_move</code> / <code>room_brief</code> (<a href="docs/REPORT.md#106-procurement-context-for-amber-late-deliveries-where-goods-are-moves">report §10.6</a>).</td>
</tr>
<tr>
<td><img src="docs/img/cameras.jpg" alt="Cameras tab: CAM-L3-303 in Spine Corridor 303, a keep-clear route, with cable drums on a pallet in the walkway flagged as a possible obstruction after two keyframes"></td>
<td><b>Site watch: fixed CCTV read against the records.</b> An edge worker watches several camera streams with the bundled ffmpeg and sends a keyframe only when a view changes and settles (the sharpest settled frame), plus a slow heartbeat, under an hourly spend cap. One vision call reads each keyframe into a fixed schema: objects and where they sit, printed tags copied exactly, work activities, smoke or water, and a head count only. Code then checks it against scene memory and the records: <b>DB-3C installed at its old spot against the move decision</b>, <b>drilling in a room whose walls hide a live water feed</b>, <b>a pallet left in the egress corridor</b> for over 2 minutes, work with no task scheduled there, a delivery nobody ordered. Everything except smoke, fire and water needs a second keyframe. One flag per episode, citing the keyframe and the record. No faces, no plates, no video stored. MCP <code>get_site_activity</code>. The demo's seven keyframe readings are recorded, so <code>seed --scenes</code> shows all three warnings offline; new footage needs a model key. <a href="docs/site-watch.md">More</a></td>
</tr>
<tr>
<td><img src="docs/img/ideal-map-3d.jpg" alt="3D Ideal Site Map of Level 3 with equipment and photo cards"></td>
<td><b>Ideal Site Map (2D + 3D).</b> The design intent is compiled from drawings, spec, orders and schedule, and every fact is cited. Each approved decision produces a new version. Approving the DB-3C move in the dashboard animates the panel into the corridor. A new site is set up in about 2 minutes by tracing its PDF plan. <a href="README.sitemap.md">More</a></td>
</tr>
</table>

## How it meets every Kaya requirement

| Requirement | How | Where |
|---|---|---|
| Structured output | Every tool returns one JSON envelope: `result, confidence, confidence_breakdown, needs_human, needs_human_reason, sources[], run_id, cost_usd, latency_ms, models[]` | [services.py:136](backend/src/amber_site/services.py#L136) |
| Callable by another agent | MCP server with 23 tools, over streamable HTTP at `/mcp` (same process as the API) or stdio for Claude Desktop. Every failure comes back as the same envelope, never a bare exception | [mcp_server.py](backend/src/amber_site/mcp_server.py) |
| Sources for every answer | Recording + timestamp, photo + reading line, drawing row, spec clause + file lines, PO / delivery line, schedule task | [pipeline.py:123](backend/src/amber_site/pipeline.py#L123) |
| Confidence + handoff | Computed from evidence (ID match, grounding, completeness, agreement between two passes, location) with hard caps. `needs_human_reason` separates *"not sure"* from *"sure, but needs sign-off"* | [confidence.py](backend/src/amber_site/confidence.py) |
| Never make things up | Each extracted field must quote the recording or photo, and code re-checks every number and code against the real text. Photos are read twice. Model-written prose is grounding-checked. **0 invented values in the eval** | [grounding.py](backend/src/amber_site/grounding.py) |
| No tracking of real people | Roles and random device IDs, never names. GPS, device and owner metadata is **stripped from every photo and recording at intake**, losslessly. Where a photo was taken comes only from the spot tapped on the plan | [media_meta.py](backend/src/amber_site/media_meta.py) |
| Easy to run | `uv sync`, `seed`, `serve`. Runs **without an API key** on recorded model responses | [Quick start](#quick-start) |
| Models, cost, speed | Every model call is logged with tokens, cost and latency per run. About $0.006 and 9.7 s median per capture | [Models and cost](#models-cost-and-speed) |

**Going deeper than an API call:** a LangGraph pipeline with checkpoints, so a crashed run resumes from its last finished
node, and every step is logged with its latency · tool use through MCP with no approve tool by design · speech, photos
and text turned into structured records · specs split clause by clause, with the LLM pulling out each rule and **code
checking it** · records linked across drawings, POs, deliveries, schedule and site store (tags, spoken tags like *"S B two"*,
model numbers, aliases), with ambiguity reported and never guessed.

## Quick start

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12+. Windows, macOS or Linux. ffmpeg comes bundled; Node isn't needed.

```bash
git clone https://github.com/singhgnoor/amber-contextual-intelligence.git
cd amber-contextual-intelligence/backend
uv sync
cp .env.example .env                  # optional: put OPENAI_API_KEY in .env
uv run amber-site seed --reset --captures --scenes   # the sample site, its scripted walks, photos and CCTV keyframes
uv run amber-site serve                              # http://127.0.0.1:8000  dashboard · 3D map at /map/ · /upload · /docs · MCP at /mcp
```

The seed prints 16 items, all `"processed"`: 9 site walks and photos, and 7 camera keyframes (drop `--scenes` and
the **Cameras** tab stays empty). `--reset` starts from an empty database.

**`serve` starts the 3D Ideal map too**, at [/map/](http://127.0.0.1:8000/map/) (its own process on port 8001; approvals in
the dashboard flow there). The first start sets up its environment with uv, so give it a minute. `--no-map` skips it;
`uv run sitemap` from the repo root still runs it on its own.

**Reading the dashboard.** It opens on **Today**: what to stop work on, what waits for your OK, late deliveries and open
questions. Each problem card is one line (the worst problem and the next step); tap it for every problem, its evidence
and who to tell. The badge on an answer or a problem says how strong Amber's evidence is:

| Badge | Means | Confidence |
|---|---|---|
| **Sure** | The evidence agrees: the tag matched, the values were found in the source, both readings agree | 85% or more |
| **Likely** | Mostly supported, with a gap (a field not read, a weaker match) | 60 to 85% |
| **Check this** | Weak evidence: read it as a lead, not a fact | under 60% |
| **Needs a person** | Amber may be sure of the facts, but the call isn't its to make (a decision waiting for approval, a conflict) | any |

Hover a badge for the exact number. The breakdown is in `confidence_breakdown` on every API and MCP answer
([confidence.py](backend/src/amber_site/confidence.py)).

**No API key?** It switches to `replay` mode on its own and serves the recorded model responses for the sample walks, so
the whole demo runs offline. If `OPENAI_API_KEY` is set in your shell but you want the recorded demo, set
`AMBER_LLM_MODE=replay`. Otherwise every model call goes live on that key. A new input that has no recording gets `needs_human`, never a guess. The first *"why?"* answer
downloads the LettuceDetect grounding model (about 600 MB). Set `AMBER_GROUNDING=off` to skip it.

**Checking it works?** [docs/NUMBERS.md](docs/NUMBERS.md) lists every expected result and the command that reproduces it.
If something looks wrong, see [When something goes wrong](#when-something-goes-wrong).

**Reviewing it with an agent?** Point it at [AGENTS.md](AGENTS.md): a one-command start, a 10-minute tour, the expected
outputs and a fix for each failure we know of.

### What needs a key

Most of Site Memory is code over the project records, so it needs no model at all. Models read new photos and speech,
and write prose that is then checked.

| | Without a key | With `OPENAI_API_KEY` |
|---|---|---|
| The sample site: walks, photos, flags, approvals, both maps, the Equipment tab ("why is this here?") | Everything, from recorded responses | Same |
| `check_drill`, `whats_behind_wall`, `room_brief`, `check_spot`, `check_inventory`, `check_change_impact`, flags, approvals, raises | Fully: code only | Same |
| A new photo, voice memo or note | Stored (metadata stripped) and marked `needs_human`: not read | Read twice, extracted, checked against spec, orders and schedule |
| Install checks | The sample photos (CH-1, the wrong CRAH unit); a new photo comes back `not_processed` | Any nameplate, tag sticker or short pan |
| RFIs | Answered by code: spec rules, deliveries ("is it late?"), where a unit was last recorded ("where is the generator?") and why it was moved; the rest raised to the site manager | Also answers written from the decision trail and transcripts, grounding-checked |
| `lookup_spec` | Clauses by labels and keyword search (BM25), with the checked rules | Also meaning-based search (embeddings) and a short written answer |
| `ask_why` | The decision trail, built by code: who, when, drawing, spec, orders | Also a written explanation, grounding-checked |
| Site watch (CCTV) | The seven demo keyframes and the 17-case eval, from recorded readings; new footage comes back `not_read` | Any camera stream or clip through `amber-site watch` |
| Every eval suite (capture, site, Judge Pack, site watch) | Replays the recorded run, same result, $0 | Runs live and writes a new result file |
| Reading the rules out of a new spec | Not available | Needed |

### Why there is no hosted demo

`/mcp` and the API have no login, on purpose for the hackathon (see [MCP tools](#mcp-tools)), and every new photo or
memo is paid model calls. A public URL would be an open, paid endpoint anyone could fill. So the demo runs where you run
it: offline on the recorded responses, or with your own key. The [report](docs/REPORT.md#14-reproducing-everything) has the full
setup.

**Phones on site:** run `cloudflared tunnel --url 127.0.0.1:8000`, click **Connect phones** in the dashboard and paste the
tunnel address. Workers scan the QR code. Details in [mobile/README.md](mobile/README.md).

### Install checks and RFIs (try them offline)

With the server running (replay mode works without a key), send the sample chiller nameplate as an install check,
tapped at CH-1, then the same photo from the wrong room:

```bash
cd backend/projects/alpha-l3/photos
curl -X POST 127.0.0.1:8000/api/projects/alpha-l3/install-checks -F files=@np-ch1-correct.jpg -F zone_code=307 -F x=50.3 -F y=33.2 -F reported_by_role=FOREMAN_MECH
curl -X POST 127.0.0.1:8000/api/projects/alpha-l3/install-checks -F files=@np-ch1-correct.jpg -F zone_code=302 -F reported_by_role=FOREMAN_MECH
curl -X POST 127.0.0.1:8000/api/projects/alpha-l3/rfis -H 'content-type: application/json' -d '{"question":"Can we use a 35 kA switchboard for SB-2?","raised_by_role":"SITE_ENGINEER"}'
```

The first gives CH-1 a **✓ Seen installed** on the Ideal map (layer **Install checks**). The second leaves a ghost in Data
Hall B pointing back at CH-1/CH-2. The RFI is answered by code from the checked spec rule. A pan video is cut into three
frames with the bundled ffmpeg; frames from a new video have no recorded readings, so in replay mode they come back
`not_processed`.

**Check it works** (in `backend/`):

```bash
uv run pytest -q                                            # backend: 448 passed, 1 skipped, offline (~4 min)
uv run python tools/mcp_smoke.py http://127.0.0.1:8000/mcp  # call the MCP tools like Amber would
uv run python eval/run_eval.py --suite capture              # 30 labelled captures: 30/30
uv run python eval/run_eval.py --suite site                 # 22 install-check and RFI cases: 22/22
```

Every suite replays offline with no key; with a key it runs live. The site map's own tests run from the repo root:
`uv run pytest -q tests` (76 passed).

**Site watch (CCTV).** The quick start's `--scenes` plays seven synthetic keyframes from three fixed cameras through
site watch: the **Cameras** tab, MCP `get_site_activity` and `GET /api/projects/alpha-l3/site-activity` then show a
pallet left in the egress corridor, drilling over the recorded water feed and DB-3C installed against its move
decision. `amber-site watch --source CAM-L3-303=projects/alpha-l3/cctv/cam-l3-303.mp4` runs the edge worker on a clip
or an RTSP stream (it needs a key and the same `AMBER_CAMERA_TOKEN` as the server). The seven demo readings are
recorded, so replay works offline. New footage without a key comes back `not_read`, never guessed.
See [docs/site-watch.md](docs/site-watch.md). The older YOLO motion pilot is still in the code as an experiment:
[docs/camera-pilot.md](docs/camera-pilot.md).

To connect it to **Claude Desktop** over stdio, use `uv run amber-site mcp`. There's an example config in
[docs/claude_desktop_config.example.json](docs/claude_desktop_config.example.json): it starts in `replay` mode, so it
works with no key; put a real key in `OPENAI_API_KEY` and set `AMBER_LLM_MODE` to `openai` to read new inputs.

### When something goes wrong

| What you see | Why | Fix |
|---|---|---|
| Seed prints `"failed"`; the log shows `401`, `AuthenticationError` or `model_not_found` | A key is in your environment, so it runs live, and that key can't reach the models | Set `AMBER_LLM_MODE=replay` and seed again with `--reset`. `uv run amber-site models-check` tests a key |
| The dashboard is empty, or still shows failed captures | `serve` started before `seed`, or the database came from a failed seed | Stop `serve`, run `uv run amber-site seed --reset --captures --scenes`, start `serve` again |
| **Cameras** says "No keyframes yet" | The seed ran without `--scenes` | Seed again with `--scenes` |
| After a re-seed, the 3D map still shows DB-3C in the corridor (version 2) | The map keeps its own version log, `runtime/alpha-l3/events.jsonl` at the repo root, and `--reset` doesn't touch it | Delete that file and reload `/map/` |
| `Port 8000 is already in use` | An earlier `serve` is still running | Stop it, or `uv run amber-site serve --port 8010`. On Windows, a hard-killed `serve` can leave the processes on 8000 and 8001 running |
| `/map/` says the Ideal map is not running | Its first start is still setting up, or `--no-map` was used | Wait a minute, or run `uv run sitemap` from the repo root |
| The first *"why?"* or RFI answer is slow | It downloads the LettuceDetect grounding model once (about 600 MB) | Wait, or set `AMBER_GROUNDING=off` (answers are then never marked verified) |
| A new photo or memo comes back `needs_human`, an install check `not_processed`, a keyframe `not_read` | Replay mode only has recordings for the sample inputs | Expected: a key is needed to read new media, and it is never guessed |
| `UnicodeEncodeError` on `≥` or `→` (Windows) | The console code page | `PYTHONIOENCODING=utf-8` (the `amber-site` CLI already handles it) |
| `ModuleNotFoundError: amber_site` from pytest at the repo root | The root is a separate uv project (the 3D map) | Run `uv run pytest -q tests` at the root, and the backend tests in `backend/` |

`tools/mcp_smoke.py` and `tools/amber_story.py --with-person` write to the demo database. For a clean demo afterwards,
stop `serve`, seed again with `--reset`, delete `runtime/alpha-l3/events.jsonl` and restart.

## Test Data Centre, Blender and Ask Amber

**Windows, one command:** `.\run.ps1` at the repo root (or double-click `Start-Amber.cmd`). It stops anything an
earlier run left on ports 8000/8001 and any Blender window it opened, keeps its own database in `runtime\demo`
(git-ignored, apart from `backend\var`), seeds the demo and runs Site Foresight the first time only, starts the
dashboard, API, MCP server and 3D map, opens the dashboard and opens Blender for `alpha-l3` and `test-dc`. Ctrl+C stops
all of it. Options: `-Reset` (fresh demo data), `-NoBlender`, `-NoBrowser`, `-Stop` (only stop leftovers), `-Port`.

- **Test Data Centre** (synthetic): four floors, 44 spaces (data halls, electrical, UPS, battery, generator, chiller and
  pump rooms, network rooms, stair cores), about 160 pieces of equipment and five concealed service layers (power, data,
  water, sprinklers, drainage). Generated in `backend/src/amber_site/centre.py`.
- **Ideal vs Current:** Ideal is the drawings plus drawing revisions a person approved; Current is the newest install
  check or CCTV sighting. No evidence is "unchecked", never "missing".
- **Blender edition.** The dashboard is unchanged (2D plan on the left, panel on the right, *3D site* for the
  Ideal map). The Test Data Centre is a project in the map's **Project** dropdown (`projects/test-dc`, generated from
  `centre.py` by `export_map_project`, floors laid two by two). **Open in Blender** (dashboard top bar, or the map's
  header) opens only the project you are on, as a copy of its 3D view: built by `backend/blender/build_map.py` from the
  same Ideal map (the version on screen), in the same light or dark palette, with the same zone floors, translucent
  walls, equipment coloured by its worst flag, critical halos, labels, grid, recorded hidden services and camera angle.
  Every object is named by its tag or room. **Click an object** and the sidebar's *Amber flags* panel (press N) lists
  its flags. **Open a unit in the dashboard** and Blender selects and frames it. One Blender window per project.
  Blender is found on PATH, in the usual install folders, or at `AMBER_BLENDER`; the button works only from the
  computer running the server. The first open of a session compiles Blender's shaders (about half a minute).
- **Ask Amber** (dashboard tab, Project Alpha or Test Data Centre): project updates, equipment history, issues and what
  is waiting for approval. The engineer picks the AI in the tab's settings: **Auto** (OpenAI if a key is known, else
  local), **OpenAI API** (a key pasted there, kept in that browser tab and used per question, or the server's
  `OPENAI_API_KEY`; any model name), **Local model** (any model installed in Ollama, listed from it) or **Records only**
  (no AI). Provider problems are said plainly (Ollama not running, model not pulled, key refused). Code picks the facts;
  the model phrases them, citing each as [1], [2]. Every answer then goes through the same anti-hallucination pipeline
  as the "why?" answers: each sentence must cite a fact, its numbers and site codes must be in that fact, and
  **LettuceDetect** must find no unsupported span. Unsupported sentences are removed; if none survive, the facts are
  shown instead. Prompt manipulation and unrelated questions are refused before any model call. Amber never
  approves: it lists what is waiting, and a person approves in *Needs your OK*.

## Amber in 6 calls

Site Memory is a tool for Amber, Kaya's procurement agent. `backend/tools/amber_story.py` plays Amber against the
running server and prints what it learns, call by call (no model is called, so it is free in replay mode):

```bash
cd backend && uv run python tools/amber_story.py                 # read-only
cd backend && uv run python tools/amber_story.py --with-person   # also: a person approves, Amber delivers, the map updates
```

| # | Amber calls | Site Memory answers (sample site) |
|---|---|---|
| 1 | `list_open_flags(severity="critical")` | 6 critical problems: SB-2 late, wrong unit and below spec; CRAH-A1 wrong unit and below spec |
| 2 | `ask_why(element="DB-3C")` | Still in Electrical Room 304 as drawn. A move to the corridor was said on the 07:30 walk (recording 00:17–00:23) and waits for review; until a person approves it, the drawing stands |
| 3 | `check_drill(18, 33, 1.15)` · `check_drill(46, 30, 1.0)` | **stop**, water feed 37 mm away · **unknown**, no record of that wall: scan it |
| 4 | `lookup_spec("what fault rating does SB-2 need?")` · `lookup_spec("… ATS-1 …")` | `sccr_kA ≥ 50 kA`, Spec 26 24 13 §2.3.C, confidence 0.95 · no clause covers a transfer switch: confidence 0.30, a person decides |
| 5 | `list_raises(status="queued")` · `list_raises(status="held")` | Heads-ups Amber may deliver now · items held because they commit money or change a drawing |
| 6 | *(a person approves in the portal)* → `list_raises` · `acknowledge_raise` · `close_raise` | The drawing revision is released to Amber, delivered to the MEP coordinator, and the Ideal map becomes version 2 |

Every answer is the same envelope: `result`, `confidence`, `needs_human` with a reason, `sources` (file, row or line,
recording timestamp, quote), `cost_usd`, `latency_ms`.

### How independent Amber is: a setting, not code

`backend/projects/alpha-l3/routing.yaml` decides, per problem and per drafted action, who is told and whether Amber may
send it on its own (`dispatch: on_create`) or must wait for a person (`on_approve`). Two files ship:

| File | Amber sends on its own | Waits for a person |
|---|---|---|
| `routing.yaml` (default) | Heads-ups on critical problems and on the listed warnings; questions that need a decision | Order changes, procurement requests, supplier notices, drawing revisions |
| `routing.autonomous.yaml` | The same, plus every warning, and the short-delivery notice to procurement | Order changes, procurement requests, drawing revisions |

Pick one with `AMBER_ROUTING=routing.autonomous.yaml uv run amber-site seed --reset --captures`. In every file, anything
that commits money or changes a drawing waits for a person, and no MCP tool can approve (a test checks both).

### Try it on inputs it has never seen

The **Judge Pack**, [eval/judge_cases.yaml](backend/eval/judge_cases.yaml): 8 inputs the demo never used, with the
expected result of each written from the project records before any run:

- 3 new nameplate photos: a correct UPS, a wrong CRAH, a PDU in a room that has none.
- 2 RFIs: one the spec answers, one nobody recorded the answer to.
- 3 typed site notes: a vague instruction, an ambiguous "the PDU in Data Hall A", and a new fact that reverses an earlier decision.

```bash
cd backend && uv run python eval/run_eval.py --suite judge      # replay: no key needed
```

To try your own input, add a case to that file (a photo under `projects/alpha-l3/photos/`, a question, or a note),
write the result you expect, and run it with a key: `OPENAI_API_KEY=... uv run python eval/run_eval.py --suite judge`.
Without a key, a new photo or note comes back *"needs a key"*: it is never guessed.

## MCP tools

| Tool | Returns |
|---|---|
| `ask_why(element \| x,y \| zone)` | Why it's here and like this: drawn vs current position, decision trail, spec, orders, schedule |
| `check_spot(x,y \| zone \| marker_id)` | `ok / check / stop`, with mismatches, open flags and pending approvals |
| `list_open_flags`, `get_spot_history`, `list_pending_actions` | Open issues by severity · every decision over time · drafts waiting for a person |
| `lookup_spec(question \| clause \| element)` | Matching clauses with file, lines and why each matched, plus the checked rules that apply (`sccr_kA ≥ 50 kA`) |
| `check_inventory`, `check_change_impact` | Ordered / received / free stock, which room each delivery went to, and where each unit was last recorded (`where`, with `move_to` when it still has to go to its room) · dry run of a move (what is already planned there, which tasks go stale) |
| `list_raises`, `acknowledge_raise`, `close_raise` | The outbox Amber delivers from (safe to repeat). A flag that resolves and comes back is raised again, saying *"Open again"* and naming the earlier raise |
| `log_site_observation(text \| media)` | Runs a new capture through the pipeline |
| `room_brief(zone \| marker_id)` | What the QR on the room's door shows: equipment here (and moved in or out), open flags, approvals waiting, recent changes, notes, schedule, what's behind the walls, plus summary sentences written by code |
| `whats_behind_wall(zone)` | Pipes and conduits recorded in the walls before close-up (kind, size, what they carry, path in plan metres and height), and which rooms have no record |
| `check_drill(x, y, z)` | Before drilling: `stop` (within 150 mm), `check` (within 400 mm, or no height given), `clear` (recorded wall, nothing near) or `unknown` (no record: scan it). `flag_if_risky` opens a `DRILL_STRIKE_RISK` flag raised to the site manager |
| `record_unit_move(element, zone \| marker_id, moved_by_role)` | A delivered unit was taken to another room (the laydown to its room). The reply says it out loud: *"GEN-1 moved from Loading Bay 308 (last recorded there 2027-01-29: delivery DN-7741 …) to Hoist Landing 311"*, and `check_inventory` / `room_brief` follow it. By role, never a name. Refused with the reason, nothing saved: a unit already seen installed (that is a decision for a person) or a move dated before the unit's newest record |
| `record_wall_contents(zone, services[])` | Store a close-up before boarding: each service's kind, size and path along the wall. A path that isn't on that room's walls is refused, not snapped |
| `log_install_check(zone \| marker_id, media[], element?, x?, y?)` | A worker's install photos (1-3, or one short pan). One finding per photo: `installed` (seen installed ✓), `installed_with_issue`, `wrong_item`, `wrong_room` / `unknown_unit` (with a ghost where it was seen), `against_decision` (installed where the drawing puts it, but a recorded move puts it elsewhere), `ambiguous` (identical units: give the tap or the item), `unreadable` (retake) or `not_processed` (no model: not the same as not installed). Wrong units, wrong rooms and installs against a move open a flag, raised to a role |
| `install_status(zone? \| element?)` | What has been seen installed per planned item, and the ghosts. Items no check photographed are unchecked, never "missing" |
| `raise_rfi(question, raised_by_role, element?, zone?)` | Answered by Amber with sources (`amber_answer_by` `code` or `model`), or open and raised to the site manager with why (`not_found`, `insufficient`, `unverified`, `low_confidence`, `unavailable`) |
| `get_site_activity(zone? \| camera_id?, since?)` | What the fixed cameras see now (things in view, `confirmed` once a second keyframe shows them), their open flags, and the latest keyframe readings with how each was checked against the schedule, drawings, move decisions, wall records and orders |
| `list_rfis(status?, since?)`, `get_rfi(id)` | RFIs to relay back to the asker: `final_answer` and who gave it (`AMBER` or a role) |

**There is no approve tool, on purpose.** Agents draft actions and people approve them. For the same reason people answer
RFIs in the portal (`POST /api/rfis/{id}/answer`): Amber delivers the open RFI's raise and polls `list_rfis` for the answer.

**Built to be called by an agent.** A bad call (unknown tag, broken base64, a URL that isn't a photo) returns the normal
envelope with `error` and `needs_human_reason: "request_error"`; anything unexpected returns `internal_error`, never a
stack trace. A `media_url` is fetched only from public addresses (internal, private and cloud-metadata addresses are
refused, at every redirect), up to 25 MB, and only if it really is a photo, recording or video.
**`/mcp` and the API have no login, on purpose for the hackathon**, so anyone can connect with no setup. On a real
site we would add a token per MCP client and a signed-in role for approvals, never a named person ([report §10.1](docs/REPORT.md#101-mcp-server)).

## Results

Every figure here, with its file and how to rerun it, is in [docs/NUMBERS.md](docs/NUMBERS.md). Live runs on the final
code, 2026-12-06, `gpt-6.1-terra`, after a red team's six confidently wrong answers and three contradictions were fixed:

| Suite | Result | | Metric (capture) | Result |
|---|---|---|---|---|
| Capture, 30 labelled cases | **30 / 30** ([file](backend/eval/results/20261206-175803.md)) | | Decision recall / precision | 1.00 / 1.00 |
| **Judge Pack**, 8 inputs the demo never used | **8 / 8** ([file](backend/eval/results/20261206-174329-judge.md)) | | Field accuracy · handoff accuracy | 1.00 · 1.00 |
| Install checks and RFIs, 22 cases | **22 / 22** ([file](backend/eval/results/20261206-174603-site.md)) | | Confidently wrong · invented values | **0** · **0** |
| Spec search, held-out questions | **23 / 25** (hit@1 0.89) ([file](backend/eval/results/20261206-180348-rag.md)) | | Flag recall / false alarms | 1.00 / 0 |
| Grounding check: 7 true + 28 corrupted answers | **35 / 35** right | | False drafted actions | 0 |

The 30 capture cases include moves, spec conflicts, a reversal, wrong items and short deliveries in photos, vague and
ambiguous instructions, things that aren't decisions, spoken numbers, mm vs m, Hinglish, a meeting with several
decisions, and spoken install requests. Earlier runs: 15/25 on Nov 29, 20/30, then 28/30 on Nov 30; the
[report](docs/REPORT.md#11-evaluation) covers what changed. **All suites are recorded and replay offline with the same
results**: `uv run python eval/run_eval.py --suite capture` (or `site`, `judge`, `watch`), no key needed.

**Voice memos on a real phone** (live, Dec 8): **10 / 10** fully correct, 0 confidently wrong, 0 invented values, mean
word error rate 0.07 ([file](backend/eval/results/20261208-023056-voice.md)). It is one speaker on one phone, with one
Hinglish memo and one sent from the wrong room. The first run scored 9 / 10, and we fixed what it found. This suite
needs a key and the recordings, so it doesn't replay offline.

**Install checks and RFIs** ([eval/site_cases.yaml](backend/eval/site_cases.yaml)) cover seen installed, identical units,
wrong room, wrong unit, unreadable photos, installs against a pending or approved move, a delivered generator matched
to its order, spec-rule and model-answered RFIs, and RFIs nobody recorded the answer to.

**Site watch (CCTV)** has its own labelled suite, [eval/watch_cases.yaml](backend/eval/watch_cases.yaml): 17 keyframe
sequences (30 synthetic CCTV stills, five cameras) covering every check, plus 9 **traps** that look like a problem and
aren't (cartons against the wall, a pallet there only a minute, one keyframe, a delivery crate waiting in the bay, a
unit where its move puts it, the same unit with no move decided). Two live runs with `gpt-6.1-terra` both scored
**17 / 17, flag recall 1.00, 0 false alarms (9 / 9 traps quiet), 0 confidently wrong**, perception recall 1.00,
**$0.0027 and ~5 s per keyframe** ([run 1](backend/eval/results/20261206-131618-watch.md),
[run 2](backend/eval/results/20261206-131905-watch.md)). The readings are recorded, so it reruns offline with no key:
`uv run python eval/run_eval.py --suite watch` ([offline run](backend/eval/results/20261206-132305-watch.md)).

## Models, cost and speed

| Step | Model |
|---|---|
| Speech to text with timestamps | `whisper-1` |
| Decision extraction (2 independent passes), photo reading (2 readings), spec rules, "why" answers | `gpt-6.1-terra` |
| Picking labels from closed lists when a question names nothing exactly | `gpt-6-luna` |
| Search embeddings | `text-embedding-3-large` |
| Grounding check on model-written prose | LettuceDetect (ModernBERT), local CPU |

Average **$0.0062 per capture** (30 cases cost $0.18 in total), median **9.7 s**, p90 16.0 s (live, 2026-12-06). To see it per run:
`uv run amber-site report`, or the dashboard's **Usage & cost** tab (under **More…**). Models are set in `.env`, and `uv run amber-site models-check`
tests your key against each one.

## Why you can trust it

- **The LLM extracts, code decides.** *35 kA ≥ 50 kA? No → conflict* is worked out in Python, not by a model.
- **Flag, don't guess.** An unknown tag gives `UNLINKED`, two candidates give `AMBIGUOUS_REFERENCE`, and *"shift that thing"* gives `VAGUE_DECISION`. With no requirement to check against, the verdict is `needs_info`, never "compliant".
- **Pins go where the decision applies, not where the phone was.** `LOCATION_MISMATCH` fires only when someone says "this one here" and the item named is somewhere else.
- **Safe to repeat.** Captures, actions, flags and raises all carry idempotency keys, so approving twice returns the stored result.
- **Nothing in a file says where a person was.** Photos and voice memos lose their GPS, device and owner metadata at
  intake, losslessly (pixels and audio untouched). HEIC is refused rather than stored unclean. That location could be
  useful evidence; on a real project it would be an opt-in, checked against the site boundary ([report §13](docs/REPORT.md#13-reliability-and-operations)).
- **All sample data is synthetic.** Vendors, models and voices are invented: [PROVENANCE.md](backend/projects/alpha-l3/PROVENANCE.md).

## Site Foresight: what happens next

> **Amber doesn't just tell you what's late. It tells you the last day you can still fix it, what each option costs,
> and what doing nothing costs.**

The expensive mistakes on a site are the ones that get buried: screed over unfinished conduit, tiles over an untested
membrane. Site Foresight puts a **gate** on each room's door (HOLD, UNVERIFIED or CLEAR, written by plain code from
which work covers which and what an inspector verified, never by a model) and, for every HOLD, a **forecast** from a
small trained world model (an ensemble of gradient-boosted models, rolled forward 300 times per option and day).
In the demo, Room 204's door says *HOLD — do not screed Room 204 until the conduit is verified. Decide by Wed 16 Dec
2026: expedite the late material (expected ₹82,200) vs do nothing (expected ₹1,49,200 and 4 days).* The language model
only proposes dependency links from site documents, each with a verbatim quote, and a person confirms them.

```bash
cd backend && uv run site-foresight run
```

Then open `http://127.0.0.1:8000/foresight/room/204` while `serve` runs. On held-out synthetic sites, following its
recommendations cost **₹49,900** per decision against ₹70,791 for doing nothing and ₹72,049 for acting whenever the
programme shows a conflict; it flagged 268 of 275 cover conflicts before they happened
([numbers](docs/NUMBERS.md#site-foresight-offline-2026-12-17)). All of it is synthetic data at placeholder rates, and
in the evaluation the planner never chose to expedite: [what it doesn't prove](docs/site-foresight/EVALUATION.md#8-limitations).
[Site Foresight README](docs/site-foresight/README.md) · [demo script](docs/site-foresight/DEMO_SCRIPT.md) ·
[evaluation](docs/site-foresight/EVALUATION.md) · [design decisions](docs/site-foresight/DECISIONS.md)

## Learn more

| | |
|---|---|
| **[Pitch deck](docs/pitch-deck.pdf)** ([PPTX](docs/pitch-deck.pptx)) | The product in 10 slides: the problem, what it does, why you can trust it, the measured results, the 23 tools for Amber and what's next. Speaker notes in the PPTX |
| **[Technical report](docs/REPORT.md)** ([PDF, 23 pages](docs/REPORT.pdf)) | Architecture, every design decision and why, code walkthrough with line references, evaluation, full reproduction guide |
| [Numbers](docs/NUMBERS.md) | Every figure we quote, with the file it comes from and the command that reruns it |
| [Architecture](docs/architecture.md) · [Data model](docs/data-model.md) | The decisions we locked in, and the SQLite schema with every flag code and action type |
| [Decision log](docs/DECISIONS.md) | Every gap we found, the number that made it critical, what we changed and what it measured afterwards, from the first commit to the Dec 6 freeze run |
| [Site watch](docs/site-watch.md) | Fixed CCTV read against the records: what it catches, what it never does, its eval and its limits |
| [Site Maps](README.sitemap.md) · [Eyes of Amber](mobile/README.md) | The Ideal map, 3D view, photos on walls, new-site setup · the Android app |
| [Camera pilot](docs/camera-pilot.md) | The older YOLO motion pilot: experimental, outside MCP and the eval, no licence plates |
| [Site Foresight](docs/site-foresight/README.md) | The gate on each door, the world model and planner, the evaluation and the 3-minute demo |

```
backend/   the product: pipeline, API, dashboard (web/dist), MCP server, site watch, eval   (port 8000)
docs/      the report (and its PDF), numbers, architecture, data model, decision log, site watch
web/       dashboard source (React + Leaflet)
mobile/    Eyes of Amber Android app (Kotlin + Compose)
src/sitemap/, projects/, tests/   Site Maps: Ideal map compiler, 2D/3D viewer, setup   (port 8001)
RAG-assistant/   our earlier project (Oct 2026), kept for reference; parts ported into backend/src/amber_site/rag/
```

**Team** (Student division): **Gurnoor Singh**, B.Tech CSE, IIT Ropar · **Parv Singla**, B.Tech AI, IIT Ropar

## License

Copyright © 2026 KAYA. Written by Gurnoor Singh and Parv Singla for the Superdawn Hackathon (Kaya AI Grand Challenge).
Under the hackathon's IP terms, submitting this repository assigns all rights, title and interest in it to KAYA. No license is granted to anyone else, and any other use needs permission from KAYA. Third-party open source components stay under their own licenses. Full terms are in [LICENSE](LICENSE).
