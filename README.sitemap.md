# Site Maps for Amber

Kaya AI Grand Challenge, Track 02 (Contextual Intelligence).

There are two maps of the same site:

- **Ideal map** (built): what should be where, to what spec and by when. It is compiled from drawings, spec, POs and schedule, and it changes only when someone approves a decision.
- **Current map** (next): what the evidence (photos, WhatsApp, voice, cameras) says is actually on site.

The product is the difference between them. Both maps share one data model ([src/sitemap/models.py](src/sitemap/models.py)).

## Run

```powershell
uv sync
uv run sitemap            # http://127.0.0.1:8001  (new project: http://127.0.0.1:8001/setup)
uv run sitemap init <id>  # start a new project from the terminal (see "Starting a new project")
uv run sitemap build <files...>  # build the map automatically from the drawing and documents (see "Automatic build")
uv run pytest -q tests
```

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer (tested on 3.12 and 3.14). No model calls yet, so cost per run is $0.

**With the dashboard you don't need to start it yourself:** `uv run amber-site serve` (in `backend/`) starts the map
on 8001 alongside the backend, and the dashboard serves it at `http://127.0.0.1:8000/map/`, so one tunnel carries both.
`serve --no-map` skips it, and if something already answers on 8001, `serve` uses that instead. Run `uv run sitemap`
yourself for setup work or a map without the backend.

### Ports

| Server | Command | Default URL | Override |
|---|---|---|---|
| Site Memory dashboard | `uv run amber-site serve` (in `backend/`) | `http://127.0.0.1:8000` | `--port N` or `AMBER_PORT` |
| Site Maps | started by `serve`, or `uv run sitemap` (repo root) | `http://127.0.0.1:8001` (also `:8000/map/`) | `--port N` or `SITEMAP_PORT` (both commands read it) |

The two defaults differ, so both servers can run side by side with no flags. Keep the dashboard on 8000:
the phone app, the cloudflared tunnel and the web dev proxy all expect it there.

## How the Ideal map is built

```
project.json ─┬─ zones.json              (rooms, traced from the architectural drawing)
              ├─ equipment_schedule.csv  (tag, zone, x/y in metres, from the drawings)
              ├─ spec_clauses.json       (clause → requirements; optional)
              ├─ po_lines.csv            (PO line → tag, model, attributes, promised date)
              └─ schedule.csv            (activity → tags, zone, dates; optional)
                          │
                 compile_baseline()  ── joins records by normalised tag
                          │
     derive_flags()  ── checks the joined records against each other:
                        PO vs spec, promised date vs need-by date, position vs zone
                          │
     + approved amendments (append-only event log)  →  Ideal map vN
```

These rules hold everywhere:

- **Every fact carries a citation**: file, row or id, and the exact excerpt. An uncited fact can't be built. `POST /api/projects/{id}/citations/resolve` returns the source text a citation points at, and the viewer shows it when you click a citation.
- **Flag, don't guess.** A record we can't place (unknown zone, a PO line for a tag nobody drew) goes to `unplaced` with a reason. It is never dropped or defaulted.
- **One bad row never breaks the map.** A malformed record (a date of `TBD`, a blank start date, an unknown zone kind, a CSV saved from Excel with a BOM) becomes a `BAD_RECORD` flag that cites the row. Everything else still compiles.
- **Confidence drops** when the evidence is weaker. One example is a PO that writes `PDU A1` instead of `PDU-A1`. Another is an item drawn outside its own room.
- **Versions are never edited.** v1 is the baseline. Each approved amendment, which must cite the decision behind it, produces v(N+1). Old versions can be rebuilt from the log. If the source files are edited later, the map shows `SOURCES_CHANGED`, and any amendment that no longer applies is flagged `AMENDMENT_NOT_APPLICABLE` instead of failing. The same amendment ID is rejected if submitted twice.
- **Geometry is in metres**, origin top-left, y pointing down. The SVG viewBox is the plan frame, and a 3D view can extrude the same polygons.
- **The code contains no project-specific logic.** File names come from `project.json` and CSV columns are read by name
  (a project can map its own header names with `columns` and declare `date_format` for non-ISO dates). `house-g1` uses different file names, a different column order, L-shaped rooms and no schedule. It compiles with the same code (see the tests).

### Flag codes

| Code | Meaning |
|---|---|
| `PO_SPEC_CONFLICT` | What was ordered breaks a spec clause (e.g. 500 kVA ordered, 750 required) |
| `LATE_DELIVERY` | Promised date is after the first activity that needs the item |
| `NOT_ORDERED` | The item is drawn but no PO line matches it |
| `UNKNOWN_ZONE` / `NO_POSITION` | The item can't be placed on this plan |
| `PO_LINE_UNPLACED` | A PO line has no matching drawn item |
| `TAG_NORMALISED` | Matched only after normalising the tag (lower confidence) |
| `POSITION_OUTSIDE_ZONE` | Drawn coordinates fall outside the item's own zone |
| `SPEC_REF_UNRESOLVED` / `SCHEDULE_REF_UNRESOLVED` | A clause or activity names a tag that isn't drawn |
| `SCHEDULE_ZONE_MISMATCH` | An activity's zone differs from where the item is drawn |
| `SPEC_UNVERIFIABLE` | The PO doesn't state an attribute the spec requires |
| `SOURCES_CHANGED` | Source files were edited after the baseline was recorded |
| `BAD_RECORD` | A row or record couldn't be read; it's cited and left off the map |
| `DUPLICATE_ZONE` / `DUPLICATE_TAG` / `MULTIPLE_PO_LINES` | The same id appears twice; the first is kept |
| `SPEC_NO_TARGET` / `PROMISE_DATE_MISSING` | A clause applies to nothing drawn / a PO line has no promised date |
| `AMENDMENT_NOT_APPLICABLE` | An approved change no longer fits the current source files |

## Automatic build: drop in the documents, the map builds itself

The site manager drops in the final plan drawing and whatever else they have. Nothing is labelled, traced or typed.
Open `/build` (or **Build from documents** in the map header; `:8000/map/build` with `amber-site serve`), drop the
files and press **Build the Ideal map**. The page streams each step as it happens: the drawing appears, the scale
is found, rooms rise in 3D one by one, equipment drops onto its symbols, then the checks light up. The pace is
adjustable (Presentation, Normal, Instant).

```
dropped files ─ docsort.classify ─┬─ drawing (CAD PDF) ── drawing.read_vector_pdf ──┐   words + line segments
                                  ├─ drawing (scan)   ── vision.read_scan ─────────┘   (same "sheet" either way)
                                  ├─ spec PDF ── docsort.read_spec_pdf (numbered clauses, fixed phrasing)
                                  └─ PO / programme / equipment CSV, spec JSON (setup's header table)
                                                   │
          interpret.interpret: title block, scale, rooms, equipment symbols  (plain code)
                                                   │
          setup.save_trace + compiler: the same path as the manual tracer  →  Ideal map v1 + flags
```

**The model reads; code decides.** A CAD-exported PDF already holds every line and word with exact coordinates, so
it is read with no model at all ([drawing.py](src/sitemap/drawing.py), pdfplumber). A scan is only pixels: a vision
model transcribes the words and lines it sees ([vision.py](src/sitemap/vision.py)), and from there the same code
decides everything ([interpret.py](src/sitemap/interpret.py)):

| Step | Rule |
|---|---|
| File kind | PDF with drawn lines → drawing; mostly-text portrait PDF → spec; CSV by its headers (setup's fixed table); a file that fits nothing is refused with the reason |
| Dates | Read off the files only when the dates prove the layout (`24/02/2027` can only be day-first). If every date fits two layouts, the build stops and asks |
| Scale | Title block `1:N` (vector PDFs) checked against every dimension line (`10 000` over a line with end ticks). Must agree within 1%, or the build stops and asks which to trust. One source alone: used, flagged `AUTO_SCALE_UNCHECKED`. None: hand over to the tracer. On a scan, two dimension lines check each other |
| Rooms | A room label (`304 ELECTRICAL ROOM`, or `303` with its name stacked below) becomes a room when exactly one smallest closed outline holds it. No outline: `AUTO_ROOM_NO_OUTLINE`. Two numbered labels in one outline: `AUTO_ROOM_AMBIGUOUS`. Neither is made a room |
| Equipment | A tag is pinned to the centre of the small symbol it labels; the symbol gives the footprint. Height comes from the equipment list when it has one. No symbol near: `AUTO_TAG_NO_SYMBOL`. Two symbols equally near: `AUTO_TAG_AMBIGUOUS`. Neither is placed. On a list but not on the drawing: `AUTO_TAG_NOT_DRAWN` |
| Wall height | Only when the drawing prints it (`CLEAR HEIGHT 4.5 M`); otherwise the 3D view shows no walls |
| Spec PDF | Numbered clauses under `SECTION nn nn nn`; requirements only in fixed phrasing (`not less than 50 kA`, `at 480 V`). Any other clause is listed for a person (`AUTO_SPEC_UNREAD`) |
| Scans | Everything read from a scan is placed and flagged `AUTO_READ_FROM_SCAN`, so a person checks each room and pin in the tracer |
| Frame | The map is framed on the plan itself, so coordinates start at the plan's corner (the sample comes out at 0–72 × 0–40 m, the same as Amber's `alpha-l3`) |

The build writes `autobuild.json` in the project folder: where each room and tag was read on the drawing, the scale
evidence and every review note. Those notes appear on the map as flags that cite the drawing. A rebuild replaces the
baseline until the first change is approved, then it is refused, like re-tracing.

**Vision mode.** `AMBER_LLM_MODE=replay` (the default) serves recorded readings from `replay/sitemap/`; a scan
with no recording stops with "trace it by hand" and is never guessed. `AMBER_LLM_MODE=openai` reads live (model: `gpt-6-luna`, or
`SITEMAP_VISION_MODEL`; recordings are keyed on the model); a key in the environment alone never turns it on. With
`AMBER_RECORD=1` the reading is saved so the demo runs offline afterwards. Calls are logged to
`runtime/model_calls.jsonl` (tokens and latency).

**Sample set:** [samples/auto-build](samples/auto-build), made by `make_samples.py`: the Level 3 plan as a CAD PDF and
as a scan, a spec section PDF, and ERP/P6-style exports with day-first dates. Built, it gives 11 rooms and 17 items,
with planted findings: UPS-2 ordered at 500 kVA against a 750 kVA spec clause, CH-2 promised 21 days after the
chillers are set, PDU-B1 drawn but not ordered, PDU-B2 listed but not drawn.

```powershell
uv run sitemap build samples/auto-build/A-301_L3_plan.pdf samples/auto-build/26-24-13_spec.pdf samples/auto-build/po_register.csv samples/auto-build/programme.csv samples/auto-build/equipment_list.csv
```

**Limits.** Rooms must be closed outlines (or, on a scan, nearly closed). Equipment symbols are read as their outline,
square to the sheet or rotated. Dimensions printed as a bare 4-digit number (`4500`) are read as room numbers, so
they need a separator (`4 500`) or a unit. Vertical text is not read.

**The sample scan, read by gpt-6-luna** (one live call on Dec 17, recorded in `replay/sitemap/`, so it replays
offline): 87 of 87 words transcribed correctly; the code then built all 11 rooms (corners within 0.41 m) and placed 16
of 17 items (median 0.28 m from the true position, worst 0.42 m). The model printed CRAH-B1's label about 15 m from
its symbol, so CRAH-B1 was flagged `AUTO_TAG_NO_SYMBOL` and left for a person instead of being placed. One synthetic
scan, one model, one run: a demonstration, not a measured accuracy.

## Starting a new project (tracing by hand)

A site manager sets up a new site map in about two minutes, using only what they already have. There is no new
form to fill in, no CAD tool to learn and no spreadsheet to retype. **Contextual intelligence should work with the
site team, not add to their load.** Set up the project, get the workers on their phones, and it's ready.

### What you bring (and nothing else)

| You already have | Needed? | What it gives the map |
|---|---|---|
| The plan drawing (PDF, PNG or JPG) | **Yes** | Rooms and equipment positions, traced over the drawing |
| The PO register export from Amber or your ERP (CSV) | Recommended | Tags to place, plus vendor, model and promised dates. Enables `NOT_ORDERED` and `PO_SPEC_CONFLICT` |
| The programme export from P6 or MS Project (CSV) | Optional | Need-by dates and `LATE_DELIVERY` |
| An equipment or tag list from the drawing schedule (CSV) | Optional | Tags that haven't been ordered yet |
| Spec clauses (JSON, same shape as `projects/dc-alpha/spec_clauses.json`) | Optional | Requirements and `PO_SPEC_CONFLICT` |

Files are **copied byte for byte** and stay the cited source, so a citation on the map opens the row in the site's
own export. Column headers are matched to the names the compiler reads (`PO Number` → `po_id`, `Tag No` → `tag`,
`Delivery Date` → `promised_date`, `Start`/`Finish` and so on). The matching uses a fixed table of common export
names, with exact matches only (ignoring case and punctuation) and no fuzzy guessing. The matches are written to
`columns` in `project.json`, where anyone can read them. If a required column can't be matched, setup says so, and
the fix is renaming one header, not reworking a spreadsheet.

**Dates are declared, never guessed.** `03/04/2027` is March in one country and April in another. (The automatic
build reads the layout off the files only when the dates prove it, and asks otherwise.) Here you pick the layout
once (ISO, `dd/mm/yyyy`, `mm/dd/yyyy`, `dd-mm-yyyy`, Primavera's `dd-Mon-yy`, or `dd-Mon-yyyy`). Setup then checks
every date column and lists the rows it can't read. A date that still can't be read becomes a `BAD_RECORD` flag on
the map, as before.

### Two minutes, five steps

Open `http://127.0.0.1:8001/setup`, or click **New project** in the map header:

1. **Files.** Name the project, type the drawing number and revision from the title block, and add the files. A PDF
   page is rendered in the browser.
2. **Scale.** Click both ends of a length you know, such as a dimension line or a grid spacing, and type it in metres.
   On the sample drawing, two clicks gave 83.6 × 59.1 m against a true 84 × 59.4 m (A3 at 1:200), within 0.5%.
3. **Rooms.** Click the corners, then click the first corner again (or press Enter) to close the room.
   **Shift + drag** draws a rectangle. Name each room and, optionally, give its number from the drawing.
4. **Equipment.** The tags from the PO register, programme and equipment list are already listed. Pick one and click
   where the drawing shows it; the next tag is picked for you. You can also add a tag that isn't on any list.
5. **Save.** The Ideal map opens with every check running.

The rules of the rest of the map apply here too:

- **Flag, don't guess.** A pin outside every room keeps a blank zone and is flagged `UNKNOWN_ZONE`. It is never
  snapped to the nearest room. A tag that was ordered but never placed is flagged `PO_LINE_UNPLACED`.
- When lists spell a tag differently (`SB 2` on the PO, `SB-2` on the programme), the pin takes the spelling from the
  equipment list first, then the programme, then the PO. The PO line is flagged `TAG_NORMALISED`.
- Each traced room gets a printed-marker id (`QR-<PROJECT>-<ROOM>`) that photos can use to locate themselves.
- You can re-trace as often as you like **until the first change is approved** on the map. After that the baseline
  is frozen and changes are recorded as amendments, which keeps every past version reproducible.

### From the command line

`uv run sitemap init` does step 1 from a terminal and prints the link for the rest:

```powershell
uv run sitemap init riverside-l3 --name "Riverside Tower, Level 3" --drawing-ref "A-301 rev C" --level L3 --drawing A-301.pdf --po po_register.csv --schedule programme.csv --date-format dd/mm/yyyy
```

Every flag except the id is optional; anything left out can be added on the setup page. Setup never overwrites an
existing project, and it never edits the sample or imported projects (`dc-alpha`, `house-g1`, `alpha-l3`).

To try it, use the synthetic starter files in [samples/new-project](samples/new-project): an A3 plan at 1:200 with a
10 m dimension line, a PO register with ERP column names and day-first dates, and a one-line programme. Once traced,
they produce a real finding: SB-2 is promised 23 days after task A-310 needs it.

### What a new project contains

```
projects/<id>/
  project.json              name, drawing ref, date format, column matches, scale calibration
  drawing.pdf               the drawing as received (provenance)
  underlay.png              the rendered page, shown under the trace and faintly under the 2D map
  zones.json                traced rooms, in metres
  equipment_schedule.csv    traced pins, in metres
  po_<name>.csv             the PO register, byte for byte
  schedule_<name>.csv       the programme, byte for byte (optional)
```

Real project data doesn't belong in git. When setting up a real site, point `SITEMAP_PROJECTS` and
`SITEMAP_RUNTIME` at folders outside the repo.

**Not covered yet:** a project created here exists only in Site Maps. The phone app and the Site Memory dashboard read
`backend/projects/<id>`, which uses a different layout, and the link currently runs one way, from the backend to the
site map (`sitemap-import`). The next step is an export from a traced project into `backend/projects/<id>`. Until
then, workers can't capture against the new site on their phones.

## Why we trace the PDF (and why CAD/BIM import is Phase 2)

We compared three ways to build the map for a new project and chose the simplest one a site manager can actually do.

| | Trace the PDF in the browser **(chosen)** | Import CAD/BIM (DXF, or IFC from Revit) | Build it from site walks (QR scans) |
|---|---|---|---|
| What the site manager needs | The PDF they already have | The model file, often held by the design consultant | People on site walking every room |
| Time to a working map | About 2 minutes per floor | Depends on how clean the model is | Days, and only room-level |
| Works on every project | Yes, every project has drawings | Only where a model exists and is shared | Yes, but slowly |
| What we have to build | One page, no new dependencies | `ifcopenshell` or `ezdxf`, plus each firm's layer, symbol and unit conventions | The Current map first |
| Accuracy | About 0.5% from the scale clicks; positions as good as the drawing | Exact dimensions and real equipment sizes | Room-level only |
| Demo risk | Low: works with a synthetic PDF | High: we have no real model we may show | High |

**Why the PDF, for now.** Every site has a PDF of the plan, and it's the drawing the superintendent actually works
from. Tracing it needs nothing installed and nothing from the designers. It also keeps the person in control: they
confirm every room and every pin. That fits "flag, don't guess" better than a converter that quietly drops what it
can't read. And for a hackathon, it's the version we can finish, test and demo reliably.

**Why not CAD/BIM import yet.** It's the right answer for large projects, and data centres nearly always have a Revit
model. It doesn't belong in the first version, for three reasons:

- The model often sits with the design consultant, not the site team. Asking for it is exactly the extra hassle we
  want to remove.
- Real CAD files vary widely between firms: layer names, block names, units, and rooms drawn as loose lines instead
  of closed shapes. A robust importer is a project of its own, and we have no real model we're allowed to demo.
- It adds heavy dependencies before the core loop (drawing → map → evidence → decision) is proven.

**Why not site walks.** Scanning a room's QR code tells you which room an item is in, not where in it, and every room
has to be visited first. That suits the Current map (what is actually on site). It complements tracing rather than
replacing it.

### Phase 2: high-fidelity import from CAD and Revit

The compiler doesn't care where its input files come from. `sitemap-import` already relies on this to turn the
backend's files into a site map. A CAD/BIM importer is one more adapter: it writes the same `zones.json` and
`equipment_schedule.csv`, with each fact citing the model object it came from. Everything downstream (flags,
versions, amendments, 2D, 3D, the Site Memory link) works unchanged.

- **IFC (exported from Revit, ArchiCAD and others)** via `ifcopenshell`:
  - `IfcSpace` gives zones with their true outlines and room numbers.
  - Equipment (`IfcDistributionElement` and its subtypes) gives tags, positions, **real dimensions and rotation**.
    These replace the `geometry_defaults.json` placeholders.
  - Property sets give ratings such as kVA and kA to check against the spec.
  - Storeys give real levels and elevations for a multi-level 3D view.
- **DXF/DWG** via `ezdxf`: closed polylines on a rooms layer become zones, and equipment blocks with a tag attribute
  become pins. Layer and attribute names are settings, never hard-coded.
- **Scans read by a vision model:** built (see "Automatic build"). The model only transcribes words and lines; code
  decides rooms and positions, and everything read from a scan is flagged for a person to check.
- **Revisions:** importing a newer drawing revision produces a diff against the current baseline. The diff goes
  through approval like any other change, so the map is never silently replaced.

## 3D view

Click **3D** in the viewer header. Both modes use the same versioned Ideal map response at
`GET /api/projects/{id}/ideal?version=N`. Plan x maps to Three.js x, plan y maps to Three.js z,
and vertical height maps to Three.js y. Three.js r180, its OrbitControls and PDF.js 4.4.168 (for tracing a PDF
drawing in `/setup`) are served from `src/sitemap/static/vendor/`, not from a CDN: some site and campus networks
block CDNs, and a site office may be offline. Versions, sources, licences and checksums are in
[vendor/README.md](src/sitemap/static/vendor/README.md). The browser needs WebGL; no internet access is needed.

- Set `floor_height_m` and `elevation_m` in the `plan` object in `project.json`. The renderer
  extrudes each zone boundary to the floor height and groups frame geometry by elevation.
  Both samples use synthetic wall-height placeholders and a local elevation datum of 0 m.
  Missing wall heights leave the floor visible without walls. Missing elevations are labelled and
  shown at the datum. The slab lip is a display edge with no measured thickness.
- Item positions are box centres in plan. Optional equipment CSV columns are `width_m` and
  `depth_m` (both needed for `footprint_m`), `height_m`, and `rotation_deg` (clockwise from
  plan x). When a field is missing, the compiler checks the item's category against
  `geometry_defaults.json`. Each record has a category `id`, a placeholder disclosure, and a
  `dimensions` object with any of `footprint_m`, `height_m`, and `rotation_deg`. The sample
  dimensions are synthetic display placeholders. Any applied default adds a resolvable citation
  and sets `geometry_assumed`; the 3D view marks its tag with an asterisk and shows **assumed size**
  in the detail panel. An item with incomplete dimensions uses a location diamond. When only
  rotation is missing, the box is aligned to the plan axes and its detail says rotation is unstated.
- Drag to orbit, right-drag to pan, and scroll to zoom. Click an item to fly to it and open the
  same detail panel and citations as in 2D. **Reset view** returns to the overview and
  **Top down** matches the 2D axes. The grid has 1 m spacing with heavier lines every 5 m.
  **Explode levels** is disabled while the project has one level.
- For the finale, choose **Present** to hide the side panel and start a slow orbit. Use the same
  **Version** picker to replay changes from the version on screen. Moved items travel between
  positions and other amended items are highlighted. **Download PNG** exports the current scene
  with its project, version, and geometry notes. The viewer respects the OS reduced-motion setting.

## Linked to Site Memory

`projects/alpha-l3` is the same site as the Site Memory backend, and approvals made in the dashboard become
new Ideal-map versions here.

- **One source of truth.** `projects/alpha-l3` is generated from `backend/projects/alpha-l3` by
  `uv run sitemap-import` (rooms, tags, positions, models, POs, schedule and spec rules). Don't edit it by hand;
  re-run the import when the backend sample changes. A test fails if the two drift apart.
  `dc-alpha` and `house-g1` stay as Parv's standalone samples and are not linked.
- **One way, read only.** The site map polls the dashboard's REST API (`SITE_MEMORY_URL`, default
  `http://127.0.0.1:8000`) at most every 3 s. The backend never calls the site map. Each approved action becomes
  one amendment whose id is the action id, so a replay never applies it twice:

  | Approved in the dashboard | Ideal map amendment |
  |---|---|
  | `drawing_revision` (a move, e.g. ACT-0001 DB-3C → Spine Corridor 303) | `move_item` to the decision's room and recorded position |
  | `deviation_request` (e.g. accept SB-2 at 35 kA) | `set_requirement` to the approved value |
  | `resolve_contradiction` (e.g. keep SB-2 at 50 kA) | `set_requirement` to the newer decision's value |
  | anything else (order changes, holds, clarify) or rejected | nothing; listed as skipped with a reason |

- The amendment cites the decision's own words (`source_type: decision`, `doc: Site Memory`), and clicking it
  shows the quote. The header chip shows **Site Memory · live** or **offline**. When the backend is down, the map
  keeps the last synced version.
- The viewer polls every 5 s. When you're on the latest version it follows new ones, so approving ACT-0001 in
  the dashboard animates DB-3C into the corridor in 3D.
- The dashboard has a **3D site** button in the header, **See it in 3D** on each element in its Equipment tab and
  **View on 3D map** on each photo in its Site log. They open the map through the dashboard's own address,
  `<dashboard>/map/?project=alpha-l3&tag=<TAG>&view=3d`, so one tunnel carries both (override with
  `VITE_SITEMAP_URL` at build time).
- **Reset:** the log is in `runtime/alpha-l3/events.jsonl`. **Delete it whenever you re-seed the backend**
  (`amber-site seed --reset` doesn't touch it), otherwise it keeps amendments for approvals that no longer exist: the
  map would still show DB-3C in the corridor while the dashboard shows the move waiting for approval.

Demo order: start the dashboard (`uv run amber-site serve` in `backend/`, which starts this map too). Open the
Ideal map in 3D, then approve ACT-0001 and ACT-0005 in the dashboard.

## Site photos on walls (3D)

(Typed notes appear on the walls too: see [Notes on walls](#notes-on-walls-3d).)

Photos taken with the Eyes of Amber app, the `/upload` form or the dashboard show up on the 3D map as cropped
cards on the wall they show. You can see that someone photographed it, and from where.

- **Where they come from.** The site map reads the dashboard's captures feed (same `SITE_MEMORY_URL` link,
  read only) and proxies each image through `api/projects/{id}/photos/{capture}/image`. Images are same-origin,
  so they work behind the dashboard's `/map/` route and **Download PNG** still works. With Site Memory offline,
  photos disappear and pins are kept.
- **Placement.** A pinned photo sits exactly where a person put it. An unpinned photo goes on the nearest wall
  of the room it was taken in, marked `*` and **assumed wall**. A photo with no room recorded is listed under
  **Site photos** and not drawn. Walls exist only when the plan has `floor_height_m`.
- **Pin and crop.** Select a photo (a card, the list, or **View on 3D map** in the dashboard's Site log). Choose
  **Pin to a wall**, then click a wall. Choose **Crop**, drag a box over the part that matters, and save it.
- **Frame colour.** The card's frame is red or amber when Amber flagged something in the photo, and green when
  it read the photo with no flags. When a tap position was recorded, a camera at eye height marks where the
  photo was taken, with a dashed line to the card.
- **Storage.** Pins live in `runtime/<project>/photo_pins.json`, keyed by the capture's `client_capture_id`, so
  they survive a re-seed. They are display context only: they never change the Ideal map or its versions.

## Layers (2D and 3D)

On a big site the plan gets crowded, so the **Layers** panel (top right of the map, folds away) shows or hides groups:

- **Equipment (planned)**, grouped by the category the compiler gives each item: *Electrical distribution*
  (switchboards, panelboards, transfer switches, generators, transformers), *UPS, batteries & PDUs*, *Cooling &
  mechanical* (chillers, CRAH/CRAC, AHUs, pumps, fans, water heaters) and *Other equipment* for any category not in
  those lists. Hover a group to see which categories it holds. Only groups the project has are listed.
- **From site:** photos and notes on the walls (3D).
- **Install checks:** the ✓ / ✗ marks on planned items and the dashed ghosts (see below).
- **Behind the walls:** all recorded services, or one kind at a time (water, electrical, data, drain, sprinkler...).

Hiding a layer only changes the view: flags, lists and the detail panel still cover everything. The choice is remembered
per project in this browser. Hidden things can't be clicked in 3D.

## Notes on walls (3D)

Context pinned to the spot it's about. A note someone left in a room (typed in Eyes of Amber or the `/upload` form, or a
one-line voice note) shows as a paper-coloured card on that room's wall, next to the photos. The card shows the note and
**what Amber did with it**: what it read, the flags it raised and who it raised them to. Notes pin and move exactly like
photos (same `photo_pins.json`, keyed by `client_capture_id`). Recorded site walks and phone calls aren't notes and stay
off the walls; they're in the dashboard's Site log.

## Seen installed ✓ and ghost markers (2D and 3D)

When a worker finishes a job they send an **install check** to Site Memory: the room, 1-3 photos of the unit's nameplate
or tag sticker (or a short pan) and, if they know it, the item or a tap on the plan. Site Memory reads the printed text
twice and decides in code; this map only shows the result.

- **✓ Seen installed** over a planned item: its printed model (or tag) matches the drawing and order, and it is in the
  room the plan puts it in (recorded moves count). **!** means installed but an issue is open on it (for example it breaks
  the spec), **✗** a different model at that spot, **?** that the photo couldn't say which unit or couldn't be read.
- **Ghost marker:** a dashed box (3D) or ring (2D) where a unit was photographed in a room it isn't planned for, with a
  dashed line back to each planned spot it could be. It sits where the worker tapped, or, with no tap, at a free spot near
  the room's middle, marked `*` (approximate). Click it for what was read, where it is planned and the citations.
- **⚠ Installed against a move decision:** the unit was photographed where the drawing puts it, but a recorded move
  decision puts it in another room. Its ghost (amber while the move waits for review, red once it's approved) has a
  dashed line to where the decision puts it, and clicking it shows the decision.
- Items no check has photographed show nothing: **unchecked is not missing**. Seen-on-site is evidence, so it never
  changes the Ideal map; a move still needs its decision approved in Site Memory. Offline, nothing is drawn.

## Behind the walls and the drill check (3D)

A record of what went into each wall before it was closed, so nobody drills into a pipe they can't see.

- **Where it comes from.** Site Memory holds it (`backend/projects/<id>/wall_records.csv` and `hidden_services.csv`, plus
  close-ups recorded on site with the MCP tool `record_wall_contents`). Each service has a kind (water, sprinkler, gas,
  electrical, data, drain), a size, what it carries and its path along the wall in plan metres with the height above the
  floor. The site map only relays it, so the 3D view and Amber's MCP tools give the same answer.
- **Behind walls.** The services are drawn by default (turn them off, or one kind at a time, in **Layers**): inside the walls in 3D at their recorded
  height, and as coloured lines along the walls in 2D. Blue is water, red sprinkler, orange electrical, purple data, grey
  drain. Pipes are drawn thicker than they are so they show on a 70 m plan; click one for the real size, the close-up
  record and its citations. A room's panel lists what's in its walls, or says that nobody recorded them.
- **Check before drilling.** In 3D, choose **Check before drilling** and click the wall where you want to drill. Site
  Memory works out the distance from that spot to every recorded service: **stop** within 150 mm, **check** within 400 mm,
  **clear** when the wall was recorded and nothing is near, and **unknown** when nobody recorded that wall before it was
  closed. **No record never means empty.** With Site Memory offline the answer is "couldn't ask, scan before drilling".
  **Flag it to the site team** opens a `DRILL_STRIKE_RISK` flag that is raised to the site manager (once per spot).
- **Room brief.** A room's panel also shows its brief, the same one the QR sign on its door opens on a phone
  (`/room/<marker>` on the dashboard; print the signs at `/rooms/qr`).
- Deep links: `?project=alpha-l3&view=3d&zone=304&layer=walls` opens the Electrical Room with the services showing.

## API

| Method | Path | |
|---|---|---|
| GET | `/api/projects` | List sample projects |
| GET | `/api/projects/{id}/ideal?version=N` | Ideal map (latest by default) |
| GET | `/api/projects/{id}/ideal/versions` | Version history |
| POST | `/api/projects/{id}/ideal/amendments` | Approve an amendment and get the new version (409 if it is a duplicate or can't apply; 422 if the body is malformed) |
| POST | `/api/projects/{id}/citations/resolve` | Return the source text behind a citation |
| GET | `/api/projects/{id}/site-memory?sync=true` | Link status: connected, last sync, approvals applied or skipped (`sync=true` skips the throttle) |
| GET | `/api/setup/options` | What setup accepts: room kinds, date formats, file kinds and the upload size limit |
| POST | `/api/setup/projects` | Create a project (`name`, `drawing_ref`, optional `id`, `level`, `date_format`); 409 if it exists |
| GET | `/api/setup/projects/{id}` | Setup state: files, column matches, date checks, tags to place, current trace |
| PUT | `/api/setup/projects/{id}/files/{kind}?filename=` | Attach a file as the raw body (`drawing`, `underlay`, `po`, `schedule`, `equipment`, `spec`) |
| DELETE | `/api/setup/projects/{id}/files/{kind}` | Remove an attached file |
| PUT | `/api/setup/projects/{id}/date-format` | Declare how dates are written in the exports |
| POST | `/api/setup/projects/{id}/trace` | Save the traced rooms and pins (metres); 422 with a reason if invalid or if a change is already approved |
| GET | `/api/projects/{id}/files/drawing`, `/api/projects/{id}/files/underlay` | The drawing as received, and its rendered page |
| GET | `/api/projects/{id}/photos` | Site photos from Site Memory (newest first) and their wall pins; `connected: false` when offline |
| GET | `/api/projects/{id}/photos/{capture_id}/image` | The photo's image, proxied from Site Memory (404 if it isn't this project's photo) |
| PUT | `/api/projects/{id}/photos/{key}/pin` | Pin a photo: `zone_id`, `wall` (edge index), `along_m`, `height_m`, optional `width_m`, `crop` `[x, y, w, h]` as fractions; 422 if it isn't on a real wall |
| DELETE | `/api/projects/{id}/photos/{key}/pin` | Remove a pin |
| GET | `/api/projects/{id}/hidden-services` | Pipes and conduits recorded in the walls, from Site Memory; `connected: false` when offline |
| GET | `/api/projects/{id}/drill-check?x=&y=&z=` | Drill check at a wall spot (plan metres, z = height above the floor); saves nothing |
| POST | `/api/projects/{id}/drill-checks` | The same check; a risky result opens a `DRILL_STRIKE_RISK` flag in Site Memory |
| GET | `/api/projects/{id}/rooms/{zone}/brief` | The room brief from Site Memory (what the door QR shows) |
| GET | `/api/projects/{id}/installs` | Install checks from Site Memory: status per planned item and ghost markers (zone ids as on this map); `connected: false` when offline |

The event log lives in `runtime/<project>/events.jsonl`, which git ignores. Delete it to reset to v1.

## How the sample data was built

All sample data is **synthetic**. It was written by hand for this repo, and no client or confidential data is used. Vendors, manufacturers and model numbers are invented and marked "(synthetic)". They don't refer to real companies or products. Tags follow common industry patterns (SB, UPS, CRAH, PDU). The figures (kA, kVA, kW, lead times) are typical public values for data-centre equipment and only need to be plausible.

- `projects/dc-alpha`: one data-hall level. It has deliberate problems so the main checks fire in the demo: SB-2 arrives 23 days after it is needed, UPS-2 is under-rated, BAT-1 has no PO line, CRAH-B1 is drawn outside its room, PO tags are written inconsistently, and the generator sits on another drawing.
- `projects/house-g1`: a G+1 house ground floor with a different file layout. It is used to check that nothing is hard-coded.
- The remaining checks are exercised by a deliberately broken project that the tests generate (`tests/test_ideal.py`).

## Next

1. Observation pipeline: photos (nameplate, tag or challan), voice notes and text already go through Site Memory's
   pipeline, and install checks already show as ✓ and ghosts here. Still to do: WhatsApp exports
2. Current map: merge observations into item status and location, with confidence that fades as evidence ages
3. Diff engine: Current vs Ideal, plus a time slider
4. MCP for the Ideal map itself: `zone_status`, `diff_zone`, `what_if_move`. Amber already reaches the same site facts
   through Site Memory's 23 MCP tools (`ask_why`, `room_brief`, `install_status`, `whats_behind_wall`, `check_change_impact`…);
   the Ideal map's versions and diffs aren't on MCP yet
5. Export a traced project into `backend/projects/<id>`, so a site set up in `/setup` is live on the phones and in Site Memory
6. Phase 2: IFC/DXF import (see "Why we trace the PDF")
