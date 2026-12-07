# Data model

**One SQLite file, four layers: reference data from the project's own files, raw evidence that is never edited,
derived rows that always carry their sources and confidence, and a run log that makes cost per run a query.**

The schema is defined in [db.py](../backend/src/amber_site/db.py). Why we chose SQLite, and how the rows are produced,
is covered in [architecture.md](architecture.md) and the [technical report](REPORT.md).

| Convention | Rule |
|---|---|
| **Geometry** | Metres in the plan frame: origin top-left, x to the right, y down. The dashboard converts to Leaflet `CRS.Simple` in one helper, `[x, y] → [-y, x]` ([api.js:64](../web/src/api.js#L64)) |
| **IDs** | Readable prefixes (`CAP-0031`, `DEC-0007`, `FLG-0012`, `ACT-0001`, `RSE-0005`), allocated in the same transaction as the row, so they read well in citations |
| **Safe to repeat** | `captures.client_capture_id`, `actions.idem_key`, and a `dedupe_key` on decisions, observations, flags and raises |
| **JSON columns** | Lists and objects (`polygon`, `aliases`, `design`, `citations`, `confidence_breakdown`, `payload`) are stored as JSON text |

## How the layers connect

```mermaid
flowchart LR
  subgraph R[Reference · read only]
    Z[zones] --- E[elements]
    SC[spec_clauses] --- RQ[requirements]
    OL[order_lines] --- DL[delivery_lines]
    ST[schedule_tasks]
    SI[stock_items]
  end
  subgraph V[Evidence · never edited]
    C[captures] --> S[spans]
  end
  subgraph D[Derived · always cited]
    DEC[decisions]
    OBS[observations]
    F[flags]
    A[actions]
    RA[raises] --> RE[raise_events]
    L[links]
    SM[scene_items]
  end
  S -->|quoted by| DEC & OBS
  DEC & OBS --> F --> A
  F & A -->|one source each| RA
  L -.->|element, order line, clause| R
  RUN[runs → run_steps → model_calls] -.-> C
```

## 1. Reference data

Seeded from `backend/projects/<id>/` by [seed.py](../backend/src/amber_site/seed.py) and read only after that.

| Table | Key fields |
|---|---|
| `projects` · `plans` | id, name, synthetic · sheet, revision, level, width_m, height_m |
| `zones` | code, name, kind, polygon, aliases, marker_id (the room's QR code) |
| `elements` | tag (`SB-2`), type, zone_id, x, y, manufacturer, model_no, design (`{rated_kA, …}`), drawing_ref, aliases |
| `spec_clauses` | locator (`26 24 13 §2.3.C`), title, text, section, article, label, level (`paragraph` / `subparagraph` / `item`), parent_locator, lead_in, doc, start_line, end_line, clause_sha, rule_status (`rules`, `none`, `partial`, `unclear`, `stale`, `not_extracted`) |
| `requirements` | clause_id, applies_tags, applies_types, attribute, op, value, unit, scope, status (`active` = passed its check and used, `rejected`, `stale`), quote, problems |
| `order_lines` | po_number, line_no, tag, vendor, manufacturer, model_no, description, qty, unit, promised_date, attributes |
| `delivery_lines` | note_no, po_number, line_no, model_no, description, qty_received, unit, received_at, capture_id (when it came from a photo), zone_id (the room it went into) and located_by (`photo_location`, `delivery_note`, `recorded`, or `order`: only the order's receiving point) |
| `schedule_tasks` | code, name, zone_id, tags, start, finish |
| `stock_items` | The site store (`stock.csv`), free stock not tied to an order line: model_no, description, item_type (from `vocab/items.yaml`), qty, unit, zone_id |
| `codes` | code_norm, kind, ref_id, raw: exact lookup for tags, POs, clause numbers, model numbers and room codes |
| `chunks` + `chunks_fts` | **Searchable prose only**: one per spec clause and one per transcript line, with embedding, embedding_model and text_hash. FTS5 uses the porter stemmer. Tables never go here |
| `chunk_labels` | chunk_id, kind (`tag`, `type`, `attribute`, `value`, `spec`, `article`, `clause`, `section`, `xref`, `po`, `order_line`, `delivery`, `task`, `zone`, `model`), value |

Every reference row stores a `citation` pointing at its source file and row. It reads by its own key:
`Spec 26 24 13 §2.3.C` (with `doc` and `lines`), `PO-1042 line 1`, `DN-7701 line 2`, `Schedule task A-310`,
`SB-2 on E-301 rev B`, `Room 304 (Electrical Room)`.

## 2. Evidence

Raw input, never edited.

| Table | Key fields |
|---|---|
| `captures` | `client_capture_id` (unique per project), kind (`audio`, `photo`, `text`; `scene` for a site watch CCTV keyframe, stored like a photo with its reading in `meta.scene_reading`; `camera` for the experimental camera pilot), title, media_path, media_sha256, text, device_id (never a name), captured_at, uploaded_via (`app` for the phone app, `api`, `mcp`, `seed`, `eval`, `camera`), where the person was (`captured_zone_id`, `captured_x`, `captured_y`, `captured_marker`, `captured_loc_source`), status, run_id, error, meta. The stored media and its hash are **after** metadata stripping ([media_meta.py](../backend/src/amber_site/media_meta.py)): no GPS, device or owner data is kept, and `meta.metadata_removed` lists what was taken out (e.g. `["EXIF", "comment"]`) |
| `wall_records` | One close-up of a room's walls before boarding: zone_id, closed_on, recorded_by_role, method, capture_id (the pre-close photo), note, origin (`reference` from `wall_records.csv`, replaced on re-seed · `site` recorded over MCP/REST, kept), citation, dedupe_key |
| `hidden_services` | Each pipe or conduit a close-up found: record_id, kind (`water_pipe`, `gas_pipe`, `sprinkler_pipe`, `electrical_conduit`, `drain_pipe`, `data_conduit`, `other`), label, path `[[x, y, z], ...]` in plan metres with z = height above the floor, diameter_mm, material, carries, criticality, origin, citation. `check_drill` measures against these ([walls.py](../backend/src/amber_site/walls.py)) |
| `spans` | capture_id, kind (`transcript`, `text`, `ocr_verbatim`, `ocr_second`), seq, text, t_start_ms, t_end_ms, speaker_role. These are the units every quote is checked against |

## 3. Derived rows

| Table | Key fields |
|---|---|
| `decisions` | element_id, element_ref (as said), change_kind (`move`, `substitute`, `quantity`, `requirement`, `install`, `other`), attribute, from_value, to_value, unit, target_zone_id, reason, decided_by_role, observed_at, summary, status, verdict, supersedes_id |
| `observations` | kind (`nameplate`, `delivery_note`, `label`, `scene` for a CCTV keyframe reading), element_id, claims `[{attribute, value, unit, raw, quote, span_id, verified, agreed}]` |
| `flags` | code, severity, status, subject_type/id, element_id, message, suggested_action, reopen_count (how often it was resolved and came back; each time is raised again) |
| `actions` | type, title, decision_id, flag_id, element_id, payload, status (`draft`, `approved`, `rejected`), decided_by_role, decided_at, note, citations |
| `raises` | The outbox for Amber: kind (`heads_up`, `request`, `notice`), source_type/id (exactly one flag or action), to_role, to_address, cc_roles, urgency, dispatch (`on_create`, `on_approve`), subject, body, payload, status (`held`, `queued`, `picked_up`, `closed`), picked_up_by, external_ref, closed_reason (`source_resolved`, `source_rejected`, `superseded`, `done_by_amber`), webhook_state. One raise per flag, role and episode: a flag that comes back gets a new raise (`payload.reopened`: count, earlier_raise) |
| `raise_events` | raise_id, at, event (`raised`, `held`, `queued`, `picked_up`, `delivery_failed`, `closed`, `webhook_sent`, …), actor, note |
| `links` | from_type/id → to_type/id, relation (including `seen_by_camera` for a tag a camera read where it belongs and `consistent_with` for camera work that matches a scheduled task), method (`exact`, `normalized`, `fuzzy`, `alias`, `human`, …), score |
| `scene_items` | Site watch's scene memory, one row per thing per camera: camera_id, zone_id, item_key (category + placement, or a printed tag), kind (`object`, `tag`, `activity`, `condition`; people are a count on the reading, never an item), label, detail, first_seen / last_seen and the keyframes that showed them, sightings, status (`present`, or `not_seen` when the latest keyframe doesn't show it: never "gone"). Evidence only: it never changes design, stock or delivery records ([scene.py](../backend/src/amber_site/scene.py)) |
| `install_checks` | A worker's photos of finished work: client_check_id (idempotent), zone_id (the room picked), element_id (the item named, optional), x/y (tap, optional), reported_by_role, capture_ids (each photo is a normal photo capture). What each photo proves (`installed`, `installed_with_issue`, `wrong_item`, `wrong_room`, `unknown_unit`, `against_decision`, `ambiguous`, `unreadable`, `not_processed`) and the ghost markers are worked out from those captures and the open flags on every read ([installs.py](../backend/src/amber_site/installs.py)), never stored |
| `unit_moves` | A delivered unit taken to another room, recorded from site: element_id, from_zone_id and from_note (where it was last recorded when the move came in, and that record), to_zone_id, moved_at, moved_by_role (never a name), capture_id (optional photo), note, client_move_id (idempotent), uploaded_via, citation. `where_is` reads these with deliveries, nameplate photos and install checks; the newest record wins |
| `rfis` | Requests for information: client_rfi_id (idempotent), question, element_id, zone_id, raised_by_role, needed_by, status (`answered`, `open`), answered_by (`AMBER` or a role), amber_answer + amber_answer_by (`code`: a checked spec rule; `model`: a grounding-checked answer), amber_status / amber_reason (why Amber didn't answer: `not_found`, `insufficient`, `unverified`, `low_confidence`, `unavailable`, `asked_for_person`), amber_confidence, amber_sources, answer, answered_by_role, answered_at, flag_id (the `RFI_OPEN` flag that raised it) |

**Decision status:** `recorded` (confident and consistent) · `needs_review` (uncertain) · `conflicts` (breaks the spec or
contradicts another decision) · `approved` · `rejected` · `superseded`.

**Trust fields.** Decisions, observations and raises carry `confidence`, `confidence_breakdown`, `needs_human`,
`needs_human_reason`, `citations` (at least one) and `run_id`. Flags carry the same fields except the breakdown, and
actions carry their `citations`.

**Subject location.** Decisions and observations store `subject_zone_id`, `subject_x`, `subject_y` and
`subject_loc_source` (`element_ref`, `zone_ref`, `capture`, `none`): *what the row is about*, not where the phone was.
The map's pins are a query, and the unplaced tray is the rows with no subject location.

## 4. Run log

| Table | Key fields |
|---|---|
| `runs` | capture_id, trigger (`api`, `mcp`, `eval`, `seed`), status, started_at, finished_at, error |
| `run_steps` | run_id, node, status, latency_ms, output summary, error. One row per pipeline node |
| `model_calls` | run_id, node, provider, model, purpose, input_tokens, output_tokens, audio_seconds, cost_usd, latency_ms, cached |

LangGraph checkpoints live in a separate file, `var/checkpoints.db`, so a crashed run can resume from its last finished node.

## Citation shape

```json
{"source_type": "span", "ref_id": "SPN-0042", "locator": "walk-03 01:23–01:31",
 "quote": "take the 35 kA board from stock", "capture_id": "CAP-0007", "t_start_ms": 83000, "t_end_ms": 91000}
{"source_type": "spec", "ref_id": "alpha-l3:26 24 13 §2.3.C", "locator": "Spec 26 24 13 §2.3.C",
 "doc": "docs/specs/26-24-13-switchboards.md", "lines": "46", "quote": "Switchboards shall have ..."}
{"source_type": "order_line", "ref_id": "alpha-l3:PO-1042/1", "locator": "PO-1042 line 1",
 "doc": "order_lines.csv", "row": 2, "quote": "PO-1042,1,SB-2,..."}
```

`source_type` is one of `span`, `spec`, `element`, `order_line`, `delivery_line`, `schedule_task`, `zone`,
`decision`, `observation` or `capture`. Decisions and observations also record every value-vs-rule comparison the
code made, in `confidence_breakdown.comparisons`:

```json
{"element": "SB-2", "attribute": "sccr_kA", "from": "50 kA", "to": 35, "unit": "kA",
 "rule": {"op": "gte", "value": 50, "unit": "kA", "source": "Spec 26 24 13 §2.3.C"}, "result": "CONFLICT"}
```

## Flag codes

| Group | Code | Meaning |
|---|---|---|
| **Spec and records** | `DECISION_CONFLICTS_SPEC` | A decided value breaks a spec requirement |
| | `OBSERVED_SPEC_CONFLICT` | An observed rating breaks the spec |
| | `WRONG_ITEM_AT_LOCATION` | The nameplate doesn't match what is drawn or ordered for that element |
| | `CONTRADICTORY_DECISIONS` | Two open decisions on the same element and attribute disagree |
| | `DECISION_NEEDS_INFO` | No requirement or traceable value to check a decision against |
| **Moves** | `MOVE_TARGET_CONFLICT` | The target room already has something planned: a task on the same days, another move into it, equipment in a corridor, or less space than the working clearance |
| | `MOVE_POSITION_APPROX` | A relative move inside a room; the exact new position isn't on the plan yet |
| | `SCHEDULE_ZONE_STALE` | A schedule task still plans an element in the room it moved out of |
| | `LOCATION_MISMATCH` | The speech says "here", but the named thing is somewhere else; or the memo names another room than the one picked in the app (the decision goes where it was said) |
| **Deliveries and stock** | `SHORT_DELIVERY` / `OVER_DELIVERY` | The delivered quantity differs from what was ordered |
| | `UNMATCHED_DELIVERY_LINE` | A delivery-note line matches no order line |
| | `NOT_IN_INVENTORY` | A needed item (type, size and quantity given) is on no order and not in the site store |
| | `INSUFFICIENT_STOCK` | More is needed than the orders and the store can cover; says how short |
| | `STOCK_AVAILABLE` | The site store covers it, so an `issue_from_stock` action is drafted instead of an order |
| **Flag, don't guess** | `UNLINKED` | The capture names something that matches no element |
| | `AMBIGUOUS_REFERENCE` | Several elements match equally well |
| | `VAGUE_DECISION` | A decision lacks an element, a value or a direction |
| | `UNPLACED` | The subject location can't be worked out |
| | `ILLEGIBLE` | A critical field couldn't be read, or the two readings disagree |
| **Install checks** (subject `install_check`) | `WRONG_ITEM_AT_LOCATION` | A worker's install photos show a different model at a named or tapped item, and the photo pipeline hadn't already flagged that photo. Raised to the site manager |
| | `INSTALLED_IN_WRONG_ROOM` | An identified unit (its tag sticker or the item named) was photographed in a room it isn't planned for. Critical, raised to the site manager |
| | `INSTALLED_AGAINST_DECISION` | A unit was photographed where the drawing puts it, but an open move decision (not rejected or superseded) puts it in another room. Warning while the move waits for review, critical once approved. Raised to the MEP coordinator, site manager copied |
| **Behind the walls** | `DRILL_STRIKE_RISK` | `check_drill` with `flag_if_risky` found a recorded pipe or conduit within 400 mm of where someone wants to drill (critical within 150 mm). Raised to the site team |
| **RFIs** | `RFI_OPEN` | An RFI Amber couldn't answer from the records (or the asker wanted a person). Raised to the site manager as a `request`; answering the RFI resolves it and closes the raise |
| **Procurement context** | `LATE_DELIVERY` | An order line promised after the first task that needs it, or overdue. Critical when far behind the need or overdue once the work has started; raised to the procurement lead ([record_checks.py](../backend/src/amber_site/record_checks.py)) |
| | `SCHEDULE_ZONE_MISMATCH` | Warning: a schedule task plans an item in a different room than the drawing |
| | `DELIVERY_LOCATION_MISMATCH` | Warning: the delivery note's *Deliver to* line and the photo's location disagree on where the goods went |
| **Site watch** (subject `capture`: the keyframe) | `CAMERA_POSSIBLE_OBSTRUCTION` | Warning: an object left in a keep-clear route's walkway or doorway past `dwell_seconds`. Also used by the camera pilot, in zones opted in with `AMBER_CAMERA_OBSTRUCTION_ZONES` ([camera-pilot.md](camera-pilot.md)) |
| | `CAMERA_DRILLING_NEAR_SERVICES` | Warning: drilling or cutting in a room whose wall record lists live services |
| | `CAMERA_ITEM_IN_WRONG_ROOM` | Warning: a printed tag, installed, in a room it isn't planned for |
| | `CAMERA_UNSCHEDULED_WORK` | Info (warning for hot work): work with no task scheduled in that room that day |
| | `CAMERA_UNEXPECTED_DELIVERY` | Info: unloading with no open order line due within ±7 days |
| | `CAMERA_SAFETY_CONDITION` | Critical for smoke, fire or water, on the first keyframe; warning for an unguarded opening once a second keyframe confirms it |
| | `INSTALLED_AGAINST_DECISION` | The same rule as install checks, from a printed tag a camera read. Every site watch warning except smoke, fire and water needs a second keyframe ([site-watch.md](site-watch.md)) |
| **System** | `NOT_READ` | Info: a capture was stored but no model could read it (no key, no replay recording, service down). Nothing was guessed; a later successful run resolves it |
| **System** | `PROCESSING_FAILED` | Warning: processing stopped with a real error; the message names the run, the exception is in the run log; a later successful run resolves it |
| | `SPEC_RULE_UNCLEAR` | A clause's extracted rule failed its check, or can't be expressed as a checkable rule; it is not used |
| | `SPEC_RULE_STALE` | The clause changed after its rules were extracted; they aren't used until extraction runs again |

## Action types

| Type | Drafted when |
|---|---|
| `deviation_request` · `resolve_contradiction` | A decision breaks the spec · two decisions disagree |
| `drawing_revision` · `hold_install` | An element moves · a unit breaks the spec or doesn't match the order, so don't install it yet |
| `order_change` · `vendor_notice` | A quantity changes · a delivery arrives short |
| `procurement_request` | An item must be sourced: quantity, needed-by date, spec clauses to meet, similar items we already have |
| `issue_from_stock` | The site store covers a need; it reserves the stock, and rejecting the action gives it back |
| `clarify` · `retake_photo` | Something is vague, ambiguous or unlinked · a photo field is unreadable |

Actions start as `draft`. Only a person approves or rejects them, and never over MCP.

## Raises: the outbox for Amber

A raise is the outbound half of one flag or action. It is routed by
[routing.yaml](../backend/projects/alpha-l3/routing.yaml) to a **role** and its role mailbox, never to a person.

- Heads-ups and requests for a decision are `queued` at once. Anything that commits is `held` until a person approves
  its action, and then becomes `queued`.
- Amber reads queued raises over MCP (`list_raises`), then calls `acknowledge_raise` (`picked_up`) and `close_raise`
  (`delivered` closes it, `failed` puts it back in the queue).
- A raise closes on its own when its source flag resolves or its action is decided or superseded (`sync_raises` in
  [raises.py](../backend/src/amber_site/raises.py)).

## Inventory ledger

The ledger is computed on every call, never stored ([inventory.py](../backend/src/amber_site/inventory.py)). It keys
each item by model number, or by description + unit when there's no model number:

| Field | Source |
|---|---|
| `ordered` | The latest approved `order_change`, otherwise the order line |
| `received` | Delivery lines |
| `allocated` | The planned element or run each order line is for |
| `in_stock` · `reserved` | The site store, minus `issue_from_stock` reservations |
| `free` · `needed_by` | What's left · the earliest schedule task that needs it |
| `status` | `late_for_need`, `awaiting_delivery`, `received`, `site_stock` |
