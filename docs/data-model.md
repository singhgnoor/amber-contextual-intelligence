# Data model (locked Nov 29, 2026)

One SQLite database. Geometry is in **metres** in the plan frame: origin top-left, x to the right,
y pointing down. The web viewer converts to Leaflet `CRS.Simple` in one helper: `[x, y] → [-y, x]`.

IDs are readable and prefixed (`DEC-0007`, `FLG-0012`, `CAP-0031`), so they read well in citations
and in the demo.

## 1. Reference data (seeded from `backend/projects/<id>/`, read-only)

| Table | Key fields |
|---|---|
| `projects` | id, name, synthetic |
| `plans` | id, sheet, revision, level, width_m, height_m |
| `zones` | id, code, name, kind, polygon, aliases, marker_id (QR) |
| `elements` | id, tag (`SB-2`), type, zone_id, x, y, design (`{model_no, rated_kA, …}`), drawing_ref, aliases |
| `spec_clauses` | id, locator (`26 24 13 §2.3.C`), title, text |
| `requirements` | clause_id, applies_tags, applies_types, attribute, op, value, unit, scope |
| `order_lines` | po_number, line_no, tag, vendor, manufacturer, model_no, qty, unit, promised_date, attributes |
| `deliveries` / `delivery_lines` | note_no, po_number, received_at / line_no, model_no, qty_received |
| `schedule_tasks` | code, name, zone_id, tags, start, finish |
| `codes` | code_norm, kind, ref_id: exact lookup for tags, PO numbers, clause numbers, model numbers, zone codes |
| `chunks` (+ `chunks_fts`) | searchable prose: spec text, transcripts, with an optional embedding |

Every reference row stores a `citation` that points at its source file and row.

## 2. Evidence (raw input, never edited)

| Table | Key fields |
|---|---|
| `captures` | id, `client_capture_id` (unique), kind (audio, photo, text), media_path, sha256, device_id, captured_at, `captured_zone_id / x / y / marker / loc_source`, status, run_id |
| `spans` | capture_id, kind (`transcript`, `text`, `ocr_verbatim`, `ocr_second`), seq, text, t_start_ms, t_end_ms, speaker_role |

## 3. Derived rows (all carry the trust fields)

| Table | Key fields |
|---|---|
| `decisions` | element_id, element_ref (as said), change_kind (`move`, `substitute`, `quantity`, `requirement`, `other`), attribute, from_value, to_value, unit, reason, decided_by_role, observed_at, status (`recorded` = confident and consistent, `needs_review` = uncertain, `conflicts` = breaks spec or contradicts another decision, `approved`, `rejected`, `superseded`), verdict, supersedes_id |
| `observations` | kind (`nameplate`, `delivery_note`, `label`), element_id, claims `[{attribute, value, unit, raw, quote, span_id, verified, agreed}]` |
| `flags` | code, severity, status, subject_type/id, element_id, message, suggested_action, `dedupe_key` |
| `actions` | type, decision_id, flag_id, title, payload, status (`draft`, `approved`, `rejected`), decided_by_role, `idem_key` |
| `links` | from_type/id → to_type/id, relation, method (`exact`, `normalized`, `fuzzy`, `alias`, `human`), score |

**Trust fields:** `confidence`, `confidence_breakdown` (JSON), `needs_human`, `needs_human_reason`,
`citations` (JSON, ≥ 1 for every derived row), `run_id`.

**Subject location:** `subject_zone_id`, `subject_x`, `subject_y`, `subject_loc_source`
(`element_ref`, `zone_ref`, `capture`, `none`). The map's pins are a query; the unplaced tray is the
rows with no subject location.

## 4. Run log

| Table | Key fields |
|---|---|
| `runs` | id, capture_id, trigger (`api`, `mcp`, `eval`, `seed`), status, started_at, finished_at |
| `run_steps` | run_id, node, status, latency_ms, output summary, error |
| `model_calls` | run_id, node, model, purpose, input_tokens, output_tokens, audio_seconds, cost_usd, latency_ms, cached |

## Citation shape

```json
{"source_type": "span|spec|element|order_line|delivery_line|schedule_task|zone|decision|observation|capture",
 "ref_id": "SPN-0042", "locator": "walk-03 01:23–01:31", "quote": "take the 35 kA board from stock",
 "capture_id": "CAP-0007", "t_start_ms": 83000, "t_end_ms": 91000}
```

## Flag codes

| Code | Meaning |
|---|---|
| `DECISION_CONFLICTS_SPEC` | A decided value breaks a spec requirement |
| `DECISION_NEEDS_INFO` | No requirement or design value to check the decision against |
| `CONTRADICTORY_DECISIONS` | Two open decisions on the same element and attribute disagree |
| `WRONG_ITEM_AT_LOCATION` | The nameplate doesn't match what's drawn or ordered for that element |
| `OBSERVED_SPEC_CONFLICT` | An observed rating breaks the spec |
| `SHORT_DELIVERY` / `OVER_DELIVERY` | Delivered quantity differs from what was ordered |
| `UNMATCHED_DELIVERY_LINE` | A delivery-note line matches no order line |
| `UNLINKED` | The capture names something that matches no element |
| `AMBIGUOUS_REFERENCE` | Several elements match equally well |
| `UNPLACED` | The subject location can't be worked out |
| `LOCATION_MISMATCH` | The speech says "here", but the named thing is somewhere else |
| `ILLEGIBLE` | A critical field couldn't be read or the two readings disagree |
| `VAGUE_DECISION` | A decision lacks an element, a value or a direction |
| `MOVE_POSITION_APPROX` | A relative move inside a room; the exact new position is not on the plan yet |
| `SCHEDULE_ZONE_STALE` | A schedule task still plans an element in the room it was moved out of |
| `DECISION_NEEDS_INFO` | No requirement or traceable value to check a decision against |
| `PROCESSING_FAILED` | A capture could not be processed (e.g. model unavailable) |
