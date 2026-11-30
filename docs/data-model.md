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
| `spec_clauses` | id, locator (`26 24 13 §2.3.C`), title, text, section, article, label, level (`paragraph`, `subparagraph`, `item`), parent_locator, lead_in, doc, start_line, end_line, clause_sha, rule_status (`rules`, `none`, `partial`, `unclear`, `stale`, `not_extracted`) |
| `requirements` | clause_id, applies_tags, applies_types, attribute, op, value, unit, scope, status (`active` = passed its check and used; `rejected`; `stale`), quote, problems |
| `order_lines` | po_number, line_no, tag, vendor, manufacturer, model_no, qty, unit, promised_date, attributes |
| `deliveries` / `delivery_lines` | note_no, po_number, received_at / line_no, model_no, qty_received |
| `schedule_tasks` | code, name, zone_id, tags, start, finish |
| `stock_items` | model_no, description, item_type (from `vocab/items.yaml`), qty, unit, zone_id, note: the site store (`stock.csv`), free stock not tied to an order line |
| `codes` | code_norm, kind, ref_id: exact lookup for tags, PO numbers, clause numbers, model numbers, zone codes |
| `chunks` (+ `chunks_fts`, porter-stemmed) | searchable prose only: one per spec clause, one per transcript line; embedding + embedding_model + text_hash. Tables never go here |
| `chunk_labels` | chunk_id, kind (`tag`, `type`, `attribute`, `value`, `spec`, `article`, `clause`, `section`, `xref`, `po`, `order_line`, `delivery`, `task`, `zone`, `model`), value |

Every reference row stores a `citation` that points at its source file and row, and reads by its own key:
`Spec 26 24 13 §2.3.C` (with `doc` and `lines`), `PO-1042 line 1`, `DN-7701 line 2`, `Schedule task A-310`,
`SB-2 on E-301 rev B`, `Room 304 (Electrical Room)` (with `doc` and `row`).

## 2. Evidence (raw input, never edited)

| Table | Key fields |
|---|---|
| `captures` | id, `client_capture_id` (unique), kind (audio, photo, text), media_path, sha256, device_id, captured_at, `captured_zone_id / x / y / marker / loc_source`, status, run_id |
| `spans` | capture_id, kind (`transcript`, `text`, `ocr_verbatim`, `ocr_second`), seq, text, t_start_ms, t_end_ms, speaker_role |

## 3. Derived rows (all carry the trust fields)

| Table | Key fields |
|---|---|
| `decisions` | element_id, element_ref (as said), change_kind (`move`, `substitute`, `quantity`, `requirement`, `install`, `other`), attribute, from_value, to_value, unit, reason, decided_by_role, observed_at, status (`recorded` = confident and consistent, `needs_review` = uncertain, `conflicts` = breaks spec or contradicts another decision, `approved`, `rejected`, `superseded`), verdict, supersedes_id |
| `observations` | kind (`nameplate`, `delivery_note`, `label`), element_id, claims `[{attribute, value, unit, raw, quote, span_id, verified, agreed}]` |
| `flags` | code, severity, status, subject_type/id, element_id, message, suggested_action, `dedupe_key` |
| `actions` | type, decision_id, flag_id, title, payload, status (`draft`, `approved`, `rejected`), decided_by_role, `idem_key` |
| `raises` | the outbox for Amber: kind (`heads_up`, `request`, `notice`), source_type/id (exactly one flag or action), to_role, to_address, cc_roles, urgency, dispatch (`on_create`, `on_approve`), subject, body, payload, status (`held`, `queued`, `picked_up`, `closed`), picked_up_by, external_ref, closed_reason (`source_resolved`, `source_rejected`, `superseded`, `done_by_amber`), webhook_state, `dedupe_key` |
| `raise_events` | raise_id, at, event (`raised`, `held`, `queued`, `picked_up`, `delivery_failed`, `closed`, `webhook_sent`…), actor, note |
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
{"source_type": "spec", "ref_id": "alpha-l3:26 24 13 §2.3.C", "locator": "Spec 26 24 13 §2.3.C",
 "doc": "docs/specs/26-24-13-switchboards.md", "lines": "46", "quote": "Switchboards shall have ..."}
{"source_type": "order_line", "ref_id": "alpha-l3:PO-1042/1", "locator": "PO-1042 line 1",
 "doc": "order_lines.csv", "row": 2, "quote": "PO-1042,1,SB-2,..."}
```

Decisions and observations also store `confidence_breakdown.comparisons`: every value-vs-rule comparison code
made, e.g. `{"element": "SB-2", "attribute": "sccr_kA", "from": "50 kA", "to": 35, "unit": "kA",
"rule": {"op": "gte", "value": 50, "unit": "kA", "source": "Spec 26 24 13 §2.3.C"}, "result": "CONFLICT"}`.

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
| `SPEC_RULE_UNCLEAR` | A spec clause's extracted rule failed its check, or its requirement can't be expressed as a checkable rule; it is not used |
| `SPEC_RULE_STALE` | A spec clause changed after its rules were extracted; its rules are not used until extraction runs again |
| `MOVE_TARGET_CONFLICT` | A move's target room already has something planned: a schedule task on the same days, another open move into it, equipment in a corridor, or less room than the working clearance |
| `INSUFFICIENT_STOCK` | More of an item is needed than the orders and the site store can cover; says how short |
| `NOT_IN_INVENTORY` | A needed item (known type, size and quantity said) isn't on any order or in the site store |
| `STOCK_AVAILABLE` | A need can be covered from the site store; an `issue_from_stock` action is drafted instead of an order |

## Action types

`deviation_request`, `hold_install`, `drawing_revision`, `order_change`, `resolve_contradiction`, `clarify`,
`retake_photo`, `vendor_notice`, `procurement_request` (an item to source, with qty, needed-by date, spec clauses to
meet and similar items we have), `issue_from_stock` (reserves site-store stock; rejecting it gives it back).

## Raises (outbox for Amber)

A raise is the outbound half of one flag or action, routed by `backend/projects/<id>/routing.yaml` to a role (never
a person) and its role mailbox. Requests for a decision and heads-ups are `queued` at once; anything that commits is
`held` until a person approves its action, then `queued`. Amber reads `queued` raises over MCP (`list_raises`),
calls `acknowledge_raise` (`picked_up`) and `close_raise` (`delivered` closes it, `failed` re-queues it). A raise
closes on its own when its source flag resolves or its action is decided or superseded (`sync_raises`).

## Inventory ledger (computed, not stored)

Per item (model number, else description + unit): `ordered` (latest approved `order_change`, else the order line),
`received` (delivery lines), `allocated` (each order line is for a planned element or run), `in_stock` and
`reserved` (site store minus `issue_from_stock`), `free`, `needed_by` (earliest schedule task) and a status
(`late_for_need`, `awaiting_delivery`, `received`, `site_stock`).
