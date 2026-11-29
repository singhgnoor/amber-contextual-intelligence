# Site Maps for Amber

Kaya AI Grand Challenge, Track 02 (Contextual Intelligence).

There are two maps of the same site:

- **Ideal map** (built): what should be where, to what spec and by when. It is compiled from drawings, spec, POs and schedule, and it changes only when someone approves a decision.
- **Current map** (next): what the evidence (photos, WhatsApp, voice, cameras) says is actually on site.

The product is the difference between them. Both maps share one data model ([src/sitemap/models.py](src/sitemap/models.py)).

## Run

```powershell
uv sync
uv run sitemap            # http://127.0.0.1:8001
uv run pytest -q tests
```

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer (tested on 3.12 and 3.14). No model calls yet, so cost per run is $0.

### Ports

| Server | Command | Default URL | Override |
|---|---|---|---|
| Site Memory dashboard | `uv run amber-site serve` (in `backend/`) | `http://127.0.0.1:8000` | `--port N` or `AMBER_PORT` |
| Site Maps | `uv run sitemap` (repo root) | `http://127.0.0.1:8001` | `--port N` or `SITEMAP_PORT` |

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
- **The code contains no project-specific logic.** File names come from `project.json` and CSV columns are read by name. `house-g1` uses different file names, a different column order, L-shaped rooms and no schedule. It compiles with the same code (see the tests).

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

## 3D view

Click **3D** in the viewer header. Both modes use the same versioned Ideal map response at
`GET /api/projects/{id}/ideal?version=N`. Plan x maps to Three.js x, plan y maps to Three.js z,
and vertical height maps to Three.js y. The pinned Three.js module loads from cdnjs and the
matching OrbitControls module loads from jsDelivr. The browser needs WebGL and access to both CDNs.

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
- The dashboard has an **Ideal map** button in the header and **View on Ideal map (3D)** on each element. They
  open `http://<host>:8001/?project=alpha-l3&tag=<TAG>&view=3d` (override with `VITE_SITEMAP_URL` at build time).
- **Reset:** the log is in `runtime/alpha-l3/events.jsonl`. **Delete it whenever you re-seed the backend**,
  otherwise it keeps amendments for approvals that no longer exist.

Demo order: start the dashboard (`uv run amber-site serve` in `backend/`), then `uv run sitemap` here. Open the
Ideal map in 3D, then approve ACT-0001 and ACT-0005 in the dashboard.

## API

| Method | Path | |
|---|---|---|
| GET | `/api/projects` | List sample projects |
| GET | `/api/projects/{id}/ideal?version=N` | Ideal map (latest by default) |
| GET | `/api/projects/{id}/ideal/versions` | Version history |
| POST | `/api/projects/{id}/ideal/amendments` | Approve an amendment and get the new version (409 if it is a duplicate or can't apply; 422 if the body is malformed) |
| POST | `/api/projects/{id}/citations/resolve` | Return the source text behind a citation |
| GET | `/api/projects/{id}/site-memory?sync=true` | Link status: connected, last sync, approvals applied or skipped (`sync=true` skips the throttle) |

The event log lives in `runtime/<project>/events.jsonl`, which git ignores. Delete it to reset to v1.

## How the sample data was built

All sample data is **synthetic**. It was written by hand for this repo, and no client or confidential data is used. Vendors, manufacturers and model numbers are invented and marked "(synthetic)". They don't refer to real companies or products. Tags follow common industry patterns (SB, UPS, CRAH, PDU). The figures (kA, kVA, kW, lead times) are typical public values for data-centre equipment and only need to be plausible.

- `projects/dc-alpha`: one data-hall level. It has deliberate problems so the main checks fire in the demo: SB-2 arrives 23 days after it is needed, UPS-2 is under-rated, BAT-1 has no PO line, CRAH-B1 is drawn outside its room, PO tags are written inconsistently, and the generator sits on another drawing.
- `projects/house-g1`: a G+1 house ground floor with a different file layout. It is used to check that nothing is hard-coded.
- The remaining checks are exercised by a deliberately broken project that the tests generate (`tests/test_ideal.py`).

## Next

1. Observation pipeline: photo (nameplate, tag or challan), WhatsApp export and voice note in, `Observation` records out
2. Current map: merge observations into item status and location, with confidence that fades as evidence ages
3. Diff engine: Current vs Ideal, plus a time slider
4. MCP server wrapping the same functions: `zone_status`, `diff_zone`, `why_is_this_here`, `what_if_move`
