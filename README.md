# Site Maps for Amber

Kaya AI Grand Challenge, Track 02 (Contextual Intelligence).

There are two 2D maps of the same site:

- **Ideal map** (built): what should be where, to what spec and by when. It is compiled from drawings, spec, POs and schedule, and it changes only when someone approves a decision.
- **Current map** (next): what the evidence (photos, WhatsApp, voice, cameras) says is actually on site.

The product is the difference between them. Both maps share one data model ([src/sitemap/models.py](src/sitemap/models.py)).

## Run

```powershell
uv sync
uv run sitemap            # http://127.0.0.1:8000
uv run pytest -q
```

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer (tested on 3.12 and 3.14). No model calls yet, so cost per run is $0.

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

## API

| Method | Path | |
|---|---|---|
| GET | `/api/projects` | List sample projects |
| GET | `/api/projects/{id}/ideal?version=N` | Ideal map (latest by default) |
| GET | `/api/projects/{id}/ideal/versions` | Version history |
| POST | `/api/projects/{id}/ideal/amendments` | Approve an amendment and get the new version (409 if it is a duplicate or can't apply; 422 if the body is malformed) |
| POST | `/api/projects/{id}/citations/resolve` | Return the source text behind a citation |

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
