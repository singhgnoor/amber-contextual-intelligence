# Final sprint: vision, decisions and build plan (Dec 2 – Dec 6, 2026)

_Written 2026-12-01 from a planning discussion between Gurnoor and Claude. For Gurnoor and Parv._
_Track 02 · Contextual Intelligence · Students division_

> **How to read this file.** Every item has a status, and the difference matters:
>
> | Status | Meaning |
> |---|---|
> | ✅ **Decided** | Gurnoor said so in the discussion. Build on it. |
> | 🟡 **Recommended** | Claude proposed it and Gurnoor hasn't confirmed it yet. Confirm before you build it. |
> | ❓ **Open** | A question the team has to answer. Don't settle it silently in code. |
> | 🔍 **Verified fact** | Checked against the repo on 2026-12-01, with the file named. |
>
> Names marked *(new)* don't exist in the code yet. They are proposed names.

> **Progress, Dec 2 (evening).**
> - ✅ **Install checks** built (commit `84f8bb0`): several photos per check, `wrong_item` / `wrong_room` / ghosts, Seen
>   layer in 2D and 3D, MCP `log_install_check` + `install_status` (Q3 settled: new tools).
> - ✅ **Q1 settled and built:** `INSTALLED_IN_WRONG_ROOM` and `INSTALLED_AGAINST_DECISION`. A unit photographed at its
>   drawn spot while an open move (recorded, needs review or approved) puts it elsewhere is `against_decision`: ⚠ ghost
>   with a line to the decision's spot, **warning** while the move awaits review, **critical** once approved, raised to
>   the MEP coordinator (site manager cc). At the move's target before approval: installed, but `approval_required`.
>   Rejected move: the drawing stands. `element_position` is unchanged ([installs.py](../backend/src/amber_site/installs.py)).
>   The §5.9 demo story now shows ⚠, not ✓.
> - ✅ **Eval cases for install checks and RFIs:** `--suite site`, 14 cases. Offline 8/8 runnable correct, 0 confidently
>   wrong, 0 false flags. **6 need a live run with a key** (S05–S09 new photos, R03 model answer):
>   `AMBER_RECORD=1 uv run python eval/run_eval.py --suite site` (in `backend/`), then put the numbers in README Results
>   and REPORT §11.3.
> - ✅ **G4 / Q5:** README says what works without a key, what needs one, and why there's no hosted demo (open API +
>   paid model calls). No hosted instance.
> - ✅ **G2 one-command 3D:** `amber-site serve` starts the map (port 8001, served at `/map/`); `--no-map` skips it.
> - ✅ **RFIs** built (was a stretch): Amber answers from a checked rule or a grounded answer, otherwise raises to the
>   site manager. MCP `raise_rfi`, `list_rfis`, `get_rfi`.
> - ✅ **G6 metadata stripping** done: every photo and recording, lossless, HEIC refused
>   ([media_meta.py](../backend/src/amber_site/media_meta.py)). Documented in the report §13, including why we give
>   up useful location data and how it could come back as an opt-in.
> - ✅ **MCP hardening:** 21 tools, one error envelope for every failure, `media_url` fetched only from public
>   addresses and only if it's real media. No login on `/mcp` or the API, on purpose for the hackathon; production auth
>   is written up in the report §10.1.
> - ❓ **New: Q7, the camera pilot** ([§8](#8-open-questions)). Moved out of the README into
>   [docs/camera-pilot.md](../docs/camera-pilot.md) until the team decides.
> - Still open: the live site-eval run above, Q7.
>
> **Dec 2 (night): judge panel review → [panel-review-2026-12-02.md](panel-review-2026-12-02.md).** Reproduced on a
> fresh clone: concurrent reads give HTTP 500s (B1), REST approval takes any role and approves a reversed deviation
> (B2), `lookup_spec` gives 0.9–0.95 for questions the spec doesn't cover (B3), the repo is private (B4). Its §6 has
> the fix plan for Dec 3–6 and recommends settling Q7 by dropping plate reading (B8).

---

## Contents

1. [Deadline and dates](#1-deadline-and-dates)
2. [The vision in one paragraph](#2-the-vision-in-one-paragraph)
3. [Decisions so far](#3-decisions-so-far)
4. [Where the current build differs from the problem statement](#4-where-the-current-build-differs-from-the-problem-statement)
5. [The headline feature: install check from photos](#5-the-headline-feature-install-check-from-photos)
6. [Every idea we discussed, and what happens to it](#6-every-idea-we-discussed-and-what-happens-to-it)
7. [Build plan, day by day](#7-build-plan-day-by-day)
8. [Open questions](#8-open-questions)
9. [Rules every change must keep](#9-rules-every-change-must-keep)
10. [Verified facts this plan relies on](#10-verified-facts-this-plan-relies-on)

---

## 1. Deadline and dates

| | |
|---|---|
| Devpost deadline | **Sunday, Dec 6, 2026, 11:45 PM IST** ([hackathon_info.md](hackathon_info.md)) |
| Our internal deadline | **Dec 6, 11:00 PM IST** ([target.txt](target.txt)). Plan to this one and keep the 45 minutes as a buffer. |
| Build days | **Dec 2, 3, 4 and 5.** Dec 6 is for the video, the deck and submitting. |

**What we have to submit** (missing a repo or video makes the entry ineligible):
1. Track and the problem we chose, plus our division (Students).
2. Repo link with a README that covers setup and how to run it.
3. **Demo video, at most 5 minutes**, solving a realistic example end to end.
4. **Pitch deck, 8 to 10 slides.**
5. Names and colleges of both team members.

**How judging works:** accuracy 40%, customer value 30%, trustworthiness 20%, build quality 10%. Judges try each agent on **their own realistic examples**. *"Not sure, check with a human" scores better than a confident wrong answer.*

---

## 2. The vision in one paragraph

✅ **Decided.** Amber started as Kaya's procurement agent. **Track 02's job is to make Amber aware of the whole physical site**: "Amber knows every PO, delivery, schedule and submittal, but it can't see the job site." So we don't frame our product as procurement only. Site Memory is **Amber's eyes and memory on site**. It knows what was decided at each spot and why, what is actually there now, and whether that matches what was drawn, specified, ordered and scheduled.

It serves **two audiences from one source of truth**:

| Who | Interface | Why it matters |
|---|---|---|
| **Amber and other agents** | **MCP** (`/mcp`, JSON envelope with sources and confidence) | Amber has to plug in **the next day** with no glue code. Every capability must be reachable over MCP. |
| **Superintendents and workers** | **3D map** (plus the dashboard) | ✅ **Decided:** 3D is first class, not decoration. A 3D view that looks like the real site is the most intuitive way for a person on site to see an issue and where it is. |

**Architecture rule that follows:** the backend (`backend/src/amber_site`) holds the truth. MCP gives it to Amber, and the 3D map *reads the same data* for people. No feature may exist only in the 3D map.

The product in one line (unchanged, from [target.txt](target.txt)):
> Every site decision is pinned to the spot where it was made, and linked to the drawing and the order it changes. So the next person who stands there knows why.

The headline feature adds a second half: **and what was actually installed there is checked against all of that.**

---

## 3. Decisions so far

| # | Decision | Status |
|---|---|---|
| D1 | **Build the install check from photos** ("worker takes a photo or pans the phone after installing something, and the system checks it and reflects it in 3D"). Details in [§5](#5-the-headline-feature-install-check-from-photos). | ✅ Decided |
| D2 | Amber's scope is the **whole site**, not just procurement. Product framing, README and deck should say "site awareness for Amber". | ✅ Decided |
| D3 | **3D matters to the people who use Amber.** It is a first-class deliverable for superintendents and workers. | ✅ Decided |
| D4 | **Every new capability must work over MCP**, so Amber can plug in the next day. | ✅ Decided |
| D5 | Before adding any feature, ask: is it really worth it for a real site, and does it fit Track 02? Only build it if yes. | ✅ Decided (working principle) |
| D6 | Build the install check **MCP first**: backend + MCP tools first, 3D "Seen" layer reads from the backend. | 🟡 Recommended (follows from D3 + D4) |
| D7 | Identify equipment **only from a tag or nameplate we can read**, never from how it looks. | 🟡 Recommended (follows from §9 rules) |
| D8 | **Photos first; video (pan) is a stretch goal.** | 🟡 Recommended |
| D9 | Sightings go on a **separate "Seen" layer** and never change the Ideal (design) map. | 🟡 Recommended |
| D10 | The rest of the idea list: see [§6](#6-every-idea-we-discussed-and-what-happens-to-it). | 🟡 Mostly recommended, not decided |

---

## 4. Where the current build differs from the problem statement

We checked the current repo against Track 02 and the rules for all tracks. **Things we already meet are left out.** Each gap has a proposed fix and a priority.

| # | Gap | Evidence | Proposed fix | Priority |
|---|---|---|---|---|
| G1 | **The site map (Ideal map, 2D/3D, setup) has no MCP.** Its README "Next" section lists `zone_status`, `diff_zone`, `why_is_this_here`, `what_if_move`, and none of them exist. Amber can't reach the Ideal map's versions or diffs. | [README.sitemap.md](../README.sitemap.md) "Next" item 4. All 12 MCP tools are in [mcp_server.py](../backend/src/amber_site/mcp_server.py) (backend only). | For the new feature: put the data in the backend (D6). For the Ideal map itself: ❓ open whether to expose a few site map reads over MCP this round ([§8](#8-open-questions) Q4). | **P0 for the new feature**, Q4 for the rest |
| G2 | **3D is an optional second process** (`uv run sitemap`, port 8001) and not part of the default run. That clashes with D3. | [README.md](../README.md) Quick start: "The 3D Ideal map (optional, a second terminal…)". | One command, or `serve` starting both, so the 3D view is always there behind the dashboard's `/map/` route. | ✅ **Done Dec 2**: `serve` starts it; `--no-map` skips it |
| G3 | **A site traced in `/setup` doesn't export to the backend**, so phones can't capture against a new site. Two copies of the sample project exist (`projects/alpha-l3` and `backend/projects/alpha-l3`), which can drift apart. | [docs/REPORT.md](../docs/REPORT.md) §16 (limitations; roadmap item 2). | Export from setup to `backend/projects/<id>`. | 🟡 P2 (stretch). Mention honestly in the README and deck if not done |
| G4 | **With no API key, every new input gets `needs_human`** (replay mode only covers recorded inputs). Judges test with *their own* inputs. | [README.md](../README.md) Quick start: "A new input that has no recording gets `needs_human`, never a guess." | Say at the top of the README that **a key is needed to test new captures**, and how to set it. ❓ Q5: offer judges a hosted instance? | ✅ **Done Dec 2**: key table + "no hosted demo" in README and REPORT §14.1 |
| G5 | **No video input.** The rules list "site speech, photos **and video** turned into structured records" as something that sets entries apart. | No video kind in the pipeline: `route` sends audio and photo to their own steps and everything else to text ([pipeline.py:199](../backend/src/amber_site/pipeline.py)). MCP `log_site_observation` accepts only `text`, `audio` and `photo`. | Short pan video → take a few sharp frames with ffmpeg (already bundled) → reuse photo reading. | 🟡 Stretch (D8) |
| G6 | **Uploaded photos aren't stripped of metadata.** A photo from a phone's own camera app (for example via the `/upload` form) can carry GPS in its EXIF, and we would store it. The rules say: don't collect or infer the location of real people. | No EXIF stripping found in `backend/src`. The Android app reads EXIF only for orientation ([MainActivity.kt:425](../mobile/app/src/main/java/com/amber/eyes/MainActivity.kt)). | Strip all metadata from images at intake. Small change. | ✅ **Done Dec 2**: photos (JPEG/PNG/WebP, lossless; HEIC/TIFF refused) and recordings (`ffmpeg -c copy`) |
| G7 | **The voice path isn't in the eval.** Whisper works in the app, but the eval uses transcript segments, so live voice accuracy isn't measured. | [docs/REPORT.md](../docs/REPORT.md) §16. | Phase 2 (roadmap item 5). State it honestly. | Phase 2 |
| G8 | **Lead times are single dates, not honest ranges.** "Forecasting: honest ranges" is listed as something that sets entries apart. | [docs/REPORT.md](../docs/REPORT.md) §16: "`LATE_DELIVERY` today is a single date comparison." | Phase 2 (roadmap item 3). | Phase 2 |
| G9 | **We don't record where deliveries are put.** Track 02 asks "where is it, and what is around it?", and the organizers' prompts include matching a delivered generator to "its order line, **its laydown area** and the work that needs it." The site store has a room (`stock.csv` → `zone`), but deliveries don't (`deliveries.csv` has no location column). | [deliveries.csv](../backend/projects/alpha-l3/deliveries.csv), [stock.csv](../backend/projects/alpha-l3/stock.csv). | Record the room where a delivery-note photo was taken as "received into room X", and show it in `check_inventory`. | 🟡 Stretch |
| G10 | **"Current position" already counts *recorded* (not yet approved) moves.** That sits uneasily with "nothing commits until a person approves". It also decides what the new flag `INSTALLED_AGAINST_DECISION` means. | [resolve.py:159](../backend/src/amber_site/resolve.py) `element_position`: `status IN ('recorded', 'approved')`. | ❓ Q1: decide before building §5. | ✅ **Settled Dec 2** (see Q1) |

**Already fine, so don't change it:** structured JSON envelope, MCP server (12 tools on Dec 1, 21 on Dec 2; HTTP + stdio), sources on every answer, confidence + `needs_human`, no-invention checks, models named with cost and latency, README quick start, 131 offline tests, labelled eval (28/30, 0 confidently wrong).

---

## 5. The headline feature: install check from photos

### 5.1 The idea (✅ Decided, D1)

A worker finishes installing something. They take a photo (or, as a stretch goal, pan the phone) and pick the room. Site Memory finds the equipment in the photo, checks it against what was drawn, decided, specified, ordered and scheduled for that spot, **shows it on the 3D map**, and raises any problem to the right person.

### 5.2 Why it is worth it, and why it fits Track 02

- Track 02's first direction is *"Is this the right thing in the right place? Match what is in front of you with what was ordered, specified and drawn for that spot."*
- Track 02's first example is *"the right chiller model about to be installed on the 3rd floor, but it was meant for the 4th"*. That is exactly the wrong-room check below.
- One of the organizers' prompts: *"How could a worker point a phone at equipment and know straight away whether it belongs in that room?"*
- It closes our own loop (capture → understand → link → pin → ask/act), and **it is the first slice of our Round 2 roadmap item 1, "Current map vs Ideal map"**.
- The strongest part: **catching an install that ignores a decision made on site.** A photo-on-a-plan tool (OpenSpace, Procore photos) can't do this, because only we store the decision. It is the brief's own opening story (the next trade installs from the old drawing), caught at the moment of install.

### 5.3 What already exists (🔍 Verified)

| Exists today | Where |
|---|---|
| Reading a nameplate photo, finding the element from the tag, the spot tapped on the plan, or the room. A critical `WRONG_ITEM_AT_LOCATION` when the model number belongs to another element, plus a drafted `hold_install` action. | [checks.py:581](../backend/src/amber_site/checks.py) `check_nameplate` |
| "What's already planned in that room": overlapping schedule tasks, other moves into the room, equipment already in a corridor, clearance against the spec. **Today it only runs on spoken move decisions.** | [checks.py:348](../backend/src/amber_site/checks.py) `move_target_conflicts` |
| An `observations` table with element and room. | [db.py](../backend/src/amber_site/db.py) |
| MCP `log_site_observation` already accepts photos (`kind="photo"` plus a file path, URL or base64). | [mcp_server.py](../backend/src/amber_site/mcp_server.py) |
| Photos shown on walls in 3D, pinning to a wall, cropping. Pins are display context only and never change the Ideal map. | [src/sitemap/photos.py](../src/sitemap/photos.py), [README.sitemap.md](../README.sitemap.md) "Site photos on walls (3D)" |

**What's missing:** (a) one photo can only identify **one** element; (b) a sighting **never shows on the 3D map** (the map only shows the design); (c) no wrong-room or against-a-decision checks for installed items; (d) no MCP read for "where has this item actually been seen?"; (e) no video.

### 5.4 Three positions per element. Keep these words straight.

| Name | Meaning | Source today |
|---|---|---|
| **Drawn** | Where the drawing puts it | `elements` table |
| **Intended** (the code calls it "current") | Drawn, unless a move decision placed it elsewhere | `element_position` in [resolve.py:159](../backend/src/amber_site/resolve.py) (see Q1 about recorded vs approved) |
| **Seen** *(new)* | Where a photo actually showed it, with the photo, time and confidence | Sightings from this feature |

### 5.5 Checks and flags

| Situation | Flag | Status |
|---|---|---|
| The nameplate model belongs to a different element | `WRONG_ITEM_AT_LOCATION` (critical) | exists |
| Right element, wrong room ("DB-3C seen in 301, planned in 303") | `INSTALLED_IN_WRONG_ROOM` *(new)* | new, small |
| Installed at the drawn spot although a move decision sends it elsewhere | `INSTALLED_AGAINST_DECISION` *(new)*. **Depends on Q1** | new, small |
| Seen in a room where other work is planned for the same days | reuse `move_target_conflicts` on the sighting | reuse |
| Equipment seen that matches nothing drawn or ordered | `UNLINKED` | exists |
| Tag or nameplate unreadable | `ILLEGIBLE` → `needs_human`, "retake the photo closer" | exists |
| Equipment visible but no readable tag | treat as unidentified → `needs_human`. **Never identify by appearance** (D7). | 🟡 |
| A planned item **not** seen in a photo or pan | **No flag.** Not seeing something doesn't prove it's missing. | rule |

### 5.6 What Amber gets over MCP (D4, D6)

Everything uses the existing JSON envelope (`result, confidence, confidence_breakdown, needs_human, needs_human_reason, sources[], run_id, cost_usd, latency_ms, models[]`).

| Tool | Change |
|---|---|
| `log_site_observation` (exists) | Returns **several sightings per photo**, each with element, room, verdict, flags and sources. |
| `get_install_status(element \| po \| zone)` *(new)* | For each item: drawn and intended room, last **seen** (room, photo, time, confidence), status `seen_as_planned / seen_elsewhere / not_yet_seen`, the order line it fulfils, and open flags. Useful to Amber for progress *and* procurement (ordered → delivered → installed, in the right place). |
| `list_open_flags` (exists) | Includes the two new flag codes. |
| Raise outbox (exists: `list_raises`, `acknowledge_raise`, `close_raise`) | Wrong unit → procurement role. Installed against a decision → MEP coordinator. Uses existing routing ([routing.yaml](../backend/projects/alpha-l3/routing.yaml)). |

❓ **Q3:** should `get_install_status` be a new tool, or an extension of `check_spot` / `ask_why`? Recommendation: a new tool, because looking things up by **PO** is how Amber thinks. But it adds a 13th tool, so the README's "12 MCP tools" must change.

### 5.7 What people see in 3D (D3)

- **Seen layer** on the 3D map, read from the backend (D6, D9):
  - a ✓ on items **seen where intended**,
  - a **ghost marker** plus a dashed line from the intended spot when an item is **seen elsewhere**, coloured by flag severity,
  - click → the photo, the flags, the sources.
- A sighting is placed by **room**, or by **wall** once someone pins the photo (existing pin feature). Never by guessed coordinates.
- The Seen layer never edits the Ideal map. The design changes only through approved decisions, as today.

### 5.8 Accuracy and trust guardrails

- Identify only from readable tags or nameplates (D7). Photos are already read twice, and disagreement → `ILLEGIBLE`.
- Add **3–4 eval cases** to [backend/eval/cases.yaml](../backend/eval/cases.yaml), or the "28/30, 0 confidently wrong" claim won't cover the headline feature:
  1. installed where intended → `seen_as_planned`, no flag,
  2. wrong room → `INSTALLED_IN_WRONG_ROOM`,
  3. installed against a move decision → `INSTALLED_AGAINST_DECISION`,
  4. unreadable tag → `needs_human`, no guess.
- Synthetic photos via [backend/tools/make_sample_photos.py](../backend/tools/make_sample_photos.py). All data stays synthetic.
- **Video (stretch):** keep only the few frames we read, **never store the video**, and say so in the README. Pans will catch people.

### 5.9 Demo story for the video

1. A site walk records the move decision for DB-3C (existing capture 01: the cable tray clashes, so DB-3C moves to the spine corridor).
2. Days later, someone installs DB-3C at the **old** drawn spot anyway.
3. They take a photo. Within a minute: a ghost marker in 3D at the old spot, a dashed line to the intended corridor spot, and a critical `INSTALLED_AGAINST_DECISION` raised to the MEP coordinator, citing the recording timestamp and the photo.
4. **Show the same thing over MCP**: run `tools/mcp_smoke.py` (or an equivalent call) for `log_site_observation` → `get_install_status`, exactly as Amber would. This is the "plugs into Amber tomorrow" proof.

---

## 6. Every idea we discussed, and what happens to it

| Idea | What we found | Verdict | Status |
|---|---|---|---|
| **Install check from photos/pan** | 60–70% of the logic exists ([§5.3](#53-what-already-exists--verified)). Fits Track 02 almost word for word. | **Headline feature** | ✅ Decided |
| **Notes pinned to walls** | Text notes are already captured with the room (Eyes of Amber) and go through the pipeline. Wall pinning exists, but only photos reach the 3D map: [photos.py:128](../src/sitemap/photos.py) keeps only `kind == "photo"`. | Build it small. The note card must show **what Amber did with the note** (flags, raises), not just the text. It shares the wall-pin code with the Seen layer. **Built Dec 1:** typed or one-line notes show as cards on the room's wall in 3D with what Amber did (findings, flags, raises); pinned like photos. | ✅ Done |
| **Drawing debt** ("E-301 has 3 field changes not on the drawing") | Can be worked out from decisions and drawing-revision actions we already store. | Build it as an **MCP tool** `drawing_debt` *(new)* + a dashboard number. | 🟡 Recommended (stretch) |
| **QR code on each room door** ("what changed in this room?") | Reuses per-room answers and existing QR setup. Since 3D and people matter (D3), "only people use it" no longer rules it out. | **Built Dec 1** (Gurnoor's call in [target-for-v2.txt](target-for-v2.txt)): MCP `room_brief`, phone page `/room/<marker>`, printable signs `/rooms/qr`, dashboard **Door QR codes** button. Summary written by code, no model. | ✅ Done |
| **Photos before walls close** ("what's behind this wall?") | Real pain (the brief mentions drilling into a hidden pipe). Uses schedule + photo pins. | **Built Dec 1** as wall records + `check_drill` (stop / check / clear / unknown; an unrecorded wall is never "clear"), pipes drawn inside the 3D walls, MCP `whats_behind_wall` / `check_drill` / `record_wall_contents`, `DRILL_STRIKE_RISK` flag. | ✅ Done |
| **General visible wiring in 3D** | No cable or conduit routes exist anywhere. Bulk conduit/tray PO lines have no location and are deliberately left out of the plan ([from_backend.py:119](../src/sitemap/from_backend.py)). Drawing wiring would mean inventing data. | Don't build it. | 🟡 Recommended: skip |
| **One traced, cited cable tray run** (just the DB-3C clash, cited to capture 01) | It would explain *why* DB-3C moved, and it is sourced. Needs a polyline trace tool. | Only if everything else is done. | 🟡 Recommended: optional |
| **Formatting outbox items as RFIs** | Raises to the engineer of record already carry sources. RFI is the standard site document. | If time allows (mostly a template). | 🟡 Recommended: stretch |
| **Importing WhatsApp chat exports** | Only a `"message"` source type exists ([src/sitemap/models.py:37](../src/sitemap/models.py)); no importer. A live bot needs Meta Business API approval, so not this round. | High value, but messy text risks the eval numbers. | 🟡 Recommended: Phase 2 |
| **Exporting a traced site to the backend** | Known limitation (G3). | Stretch. | 🟡 Recommended: stretch |
| **Current vs Ideal map with a time slider** | Roadmap item 1. §5 is its first slice. | The full version is the Round 2 pitch. | 🟡 Recommended: Round 2 |
| **Auto daily reports** | Real pain, but common and doesn't use our location advantage. | Skip. | 🟡 Recommended: skip |
| **BIM/IFC import, IoT sensors, live purchasing hookups** | Too big, or would need invented data. | Skip this round. IFC/DXF is roadmap item 4. | 🟡 Recommended: skip / Phase 2 |
| **Recording where deliveries are put** (G9) | Delivery-note photos already carry the room. | Stretch. | 🟡 Recommended: stretch |

---

## 7. Build plan, day by day

> 🟡 **Recommended schedule.** Owners are for the team to choose. The two tracks below barely touch the same files, so two people can work in parallel.
>
> - **Track A, backend + eval:** `backend/src/amber_site/*`, `backend/eval/*`, `backend/tools/*`
> - **Track B, 3D + product + submission:** `src/sitemap/*`, `web/src/*`, README, deck, video

| Day | Track A (backend + eval) | Track B (3D + product + submission) |
|---|---|---|
| **Wed Dec 2** | Settle **Q1** first. Several sightings per photo (reuse `observations`). `INSTALLED_IN_WRONG_ROOM`, `INSTALLED_AGAINST_DECISION`. Run `move_target_conflicts` on sightings. **Strip image metadata at intake (G6).** | Design the Seen layer (✓ / ghost marker / dashed line / click-through). Agree with Track A on the JSON shape the 3D map reads. README line: **key needed for new inputs (G4)**. |
| **Thu Dec 3** | `get_install_status` MCP tool (Q3). Update `tools/mcp_smoke.py` to call `log_site_observation` → `get_install_status`. Synthetic photos + **3–4 eval cases** ([§5.8](#58-accuracy-and-trust-guardrails)). Keep all existing tests passing. | Build the Seen layer in 3D, reading from the backend. Start the deck outline (8–10 slides). |
| **Fri Dec 4** | Run the full eval live and record the new numbers. Fix misses. Stretch: video frames (G5) or `drawing_debt`. | Finish the Seen layer. One-command 3D (G2) if time allows. Stretch: notes on walls. Write the demo script ([§5.9](#59-demo-story-for-the-video)). |
| **Sat Dec 5** | **Freeze features by evening.** Update README numbers (tool count, eval results, cost/latency), [REPORT.md](../docs/REPORT.md), [architecture.md](../docs/architecture.md). | Dry run of the full demo from a clean clone. Record a first take of the video. Finish the deck. |
| **Sun Dec 6** | Final checks, only fixes that block the demo. | Final video (**≤ 5 min**), deck, names, submit **before 11:00 PM IST**. |

**Must have (P0):** Q1 decided · several sightings per photo · the two new flags · `get_install_status` over MCP · Seen layer in 3D · metadata stripping · README key note · new eval cases with honest numbers · video + deck submitted.

**Should have (P1):** one-command 3D (G2) · run "what's planned here" on sightings.

**Done since:** install checks (most of P0, see the progress note at the top) · RFIs · metadata stripping · notes on walls · video frames (a pan is cut into 3 frames).

**Stretch:** video frames · notes on walls · `drawing_debt` · delivery location (G9) · RFI format · setup export (G3).

---

## 8. Open questions

| # | Question | Why it matters | Claude's recommendation |
|---|---|---|---|
| **Q1** | Does `INSTALLED_AGAINST_DECISION` fire against **recorded** move decisions, or only **approved** ones? And should "current position" ([resolve.py:159](../backend/src/amber_site/resolve.py)) keep counting recorded moves? | Decides the flag's meaning and our "nothing commits until approved" claim. **Blocks Dec 2 work.** | Fire on both, but word it differently: approved → critical "installed against an approved decision"; recorded-only → warning "a move was recorded here, check before closing up". Leave `element_position` as it is this round and write the behaviour down. ✅ **Settled Dec 2, as proposed**, plus: installed at the move's target before approval → installed with `approval_required`; rejected move → the drawing stands. |
| **Q2** | Video in Round 1, or Round 2? | Rules call video a differentiator; reading tags from a pan is error-prone. | Photos first; video only if P0 is done by Dec 4. |
| **Q3** | New `get_install_status` tool, or extend `check_spot` / `ask_why`? | Tool count and how Amber discovers it. | New tool (lookup by PO / element / room). |
| **Q4** | Expose any site map (Ideal map) reads over MCP this round (G1)? | All-tracks rule: callable as MCP. The Ideal map is currently people-only. | Not this round, unless everything else is done. State it as roadmap in the README. |
| **Q5** | Give judges a hosted instance (so they can test without their own key), or just document the key? | Judges test unseen inputs; replay mode answers `needs_human` to them (G4). | At least the README line (P0). A hosted instance costs money and needs uptime, so it's a team call. ✅ **Settled Dec 2: no hosted instance**; the README explains why and what runs without a key. |
| **Q6** | ~~QR code on room doors: build, or skip?~~ | Settled Dec 1: built, and Amber uses it too (`room_brief` over MCP). | ✅ Done |
| **Q7** | **The fixed-camera pilot** (Parv, Dec 1: `amber-site camera`, motion-triggered YOLO on an edge box, object sightings, anonymous people counts, optional licence-plate reading, an obstruction flag). Keep it in Round 1, or park it for Round 2? And if it stays, does **plate reading** stay? | It isn't reachable over MCP (D4), wasn't in this plan (D5), and plate reading sits uneasily with "no tracking of real people" (§9) even with masked, keyed fingerprints. It is fixed cameras, not the phone-first loop the demo tells. | ❓ **Pending team decision.** Until then: code and tests stay, the README shows one line, details are in [docs/camera-pilot.md](../docs/camera-pilot.md). Claude's suggestion: park it for Round 2 and drop plate reading; if it stays, add an MCP read (`camera_sightings`) so Amber can use it. |

---

## 9. Rules every change must keep

From the Track 02 rules and the rules for all tracks:

- **Structured output** in the existing JSON envelope. **Callable over MCP.**
- **Cite sources** for every answer: order line, drawing, record, photo, moment in a recording.
- **Confidence on every answer, and hand off to a person when unsure.**
- **Never make things up.** No invented model numbers, products, vendors, positions or wiring. *"Flag, don't guess."*
- **No tracking or recording of real people.** Synthetic voices, random device IDs, no inferring where a real person is. (Strip image metadata, don't keep video.)
- **Name the models**, with cost and response time per run.
- **Easy to run** from the README.

From our own architecture:

- **The model extracts, the code decides.** Comparisons happen in Python.
- **Nothing commits until a person approves.** There's no approve tool over MCP, on purpose.
- **Safe to repeat:** captures, actions, flags and raises carry idempotency keys.
- **The Ideal map changes only through approved decisions.** Photos, pins and sightings are context, never design.
- After changing the dashboard, `web/dist/` must be rebuilt and committed ([integration-plan.md](integration-plan.md) §7).

---

## 10. Verified facts this plan relies on

Checked in the repo on 2026-12-01.

| Fact | Where |
|---|---|
| 12 MCP tools: `ask_why`, `check_spot`, `list_open_flags`, `get_spot_history`, `lookup_spec`, `list_pending_actions`, `list_raises`, `acknowledge_raise`, `close_raise`, `check_inventory`, `check_change_impact`, `log_site_observation` | [mcp_server.py](../backend/src/amber_site/mcp_server.py) |
| `log_site_observation` takes `kind` of `text`, `audio` or `photo` | [mcp_server.py](../backend/src/amber_site/mcp_server.py) |
| `WRONG_ITEM_AT_LOCATION` + `hold_install` come from nameplate photos | [checks.py:581](../backend/src/amber_site/checks.py) |
| `move_target_conflicts` checks schedule overlap, other moves, corridor equipment, clearance | [checks.py:348](../backend/src/amber_site/checks.py) |
| `element_position` counts move decisions with status `recorded` or `approved` | [resolve.py:159](../backend/src/amber_site/resolve.py) |
| Decision statuses used in code: `recorded`, `needs_review`, `approved`, `rejected`, `superseded` | [services.py](../backend/src/amber_site/services.py), [checks.py](../backend/src/amber_site/checks.py) |
| The 3D map only shows captures with `kind == "photo"` | [photos.py:128](../src/sitemap/photos.py) |
| **The photo "camera marker" is the spot tapped on the plan** (`captured_x`, `captured_y`, `captured_marker`, set from a marker ID, room code or plan x/y), **not GPS**. Devices are random IDs. | [photos.py](../src/sitemap/photos.py) `_photo`, `capture_location` call in [services.py](../backend/src/amber_site/services.py) |
| No EXIF/GPS stripping in the backend; the Android app reads EXIF only for orientation | [MainActivity.kt:425](../mobile/app/src/main/java/com/amber/eyes/MainActivity.kt) |
| Bulk conduit/cable PO lines are deliberately left out of the plan | [from_backend.py:119](../src/sitemap/from_backend.py) |
| `deliveries.csv` has no location column; `stock.csv` has `zone` | [backend/projects/alpha-l3/](../backend/projects/alpha-l3/) |
| A `"message"` (WhatsApp/chat) source type exists, with no importer | [src/sitemap/models.py:37](../src/sitemap/models.py) |
| The site map has no MCP server of its own; its README lists MCP tools under "Next" | [README.sitemap.md](../README.sitemap.md) |
| The 3D map runs as a separate process (`uv run sitemap`, port 8001) | [README.md](../README.md) Quick start |
| With no key, unrecorded inputs get `needs_human` | [README.md](../README.md) Quick start |
| Current results: 28/30 correct, 0 confidently wrong, 0 invented values, $0.0063 per capture, median 13.5 s, 131 offline tests | [README.md](../README.md) Results, Quick start |
