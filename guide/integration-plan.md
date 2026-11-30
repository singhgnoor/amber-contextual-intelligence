# Raising things to Amber: plan

_Drafted Nov 30, 2026. Companion to [repo-state.md](repo-state.md). Status: **built on Nov 30, tiers A and B** (tier C, the
geometric what-if through the site map, is still Round 2). Code: `backend/src/amber_site/raises.py`, `inventory.py`, the
move and install checks in `checks.py`, tests in `backend/tests/test_raises_inventory.py`. Differences from this plan:
INSUFFICIENT_STOCK is raised as a heads-up too, a quantity the site store covers drafts `issue_from_stock` instead of an
order change, and deviation requests go to the engineer at once (approving one in the portal **is** the engineer's answer)._

## 1. What we're adding, in one line

When the context shows something a person should know about, contextual intelligence **raises** it. A raise
is a routed, cited notice addressed to a **role**, such as the bid leveler / procurement, the engineer of
record or the MEP coordinator. Amber (its MCP client, mail agent, bid leveler or Client Connect) picks it up
and delivers it.

**We don't build the mail sender, the bid leveler or Client Connect.** Our job ends when a raise sits in the
outbox, correct, cited and addressed, and Amber can read it over MCP (or get it pushed by webhook).

We want to raise three kinds of thing:

| Trigger | Example | Goes to |
|---|---|---|
| **Change impact.** A decided change runs into something already planned | "Move DB-3C to the spine corridor", but corridor 303 already has drawn elements, a schedule task or another open move into it | Who decided it + the owner of the affected thing (MEP coordinator, planner) |
| **Inventory gap.** Something is needed that we don't have, haven't ordered, or won't get in time | "+20 m of 25 mm conduit": 120 m ordered, 120 m delivered, none spare. "Install an AC supply here": no such item on any order | Bid leveler / procurement |
| **Existing flags and drafts** that need a person outside the site | Deviation request for SB-2 at 35 kA, short delivery notice to Voltline, install hold | Engineer of record, vendor contact (via procurement), site manager |

## 2. Rules (they follow the locked architecture)

1. **A raise is not a second approval system.** We already have `flags` (what's wrong) and `actions`
   (`draft → approved/rejected`, `idem_key`, citations, and a `to_role` on `deviation_request`).
   `vendor_notice` is already a raise in all but name. What's missing is the **outbound half**: who receives
   it, whether Amber has picked it up, and Amber's reference for it.
2. **Anything that commits waits for a person.** An order change, a deviation or a procurement request
   reaches Amber **only after someone approves the action in the portal**. Agents still can't approve:
   `acknowledge_raise` is on MCP, `approve` is not.
3. **Heads-ups can go out without approval, labelled as heads-ups.** A critical flag (wrong item at
   location, spec conflict, move into an occupied spot) can be raised right away as `kind = heads_up`. It
   commits nobody to anything, and its body says so.
4. **Every raise carries the trust envelope:** `citations[]`, `confidence`, `confidence_breakdown`,
   `needs_human`, `needs_human_reason`, `run_id`. Amber can always show *why* it was raised.
5. **A raise lives and dies with its source.** When the source flag closes or the action is rejected or
   superseded, the raise closes too, and Amber sees `closed` with the reason. (Otherwise we repeat gap 2's
   problem: `PROCESSING_FAILED` flags that never close.)
6. **Roles, never names.** Recipients are roles mapped to role mailboxes in project config
   (`procurement@alpha.example`). This is the Track 02 rule: no tracking of real people.
7. **Flag, don't guess, applies doubly here.** A false procurement request to the bid leveler does more harm
   than a missed one. See section 5.

## 3. Data model

### 3.1 New table `raises`

| Field | Notes |
|---|---|
| `id` | `RSE-0001` |
| `kind` | `heads_up`, `request` (procurement, deviation, drawing revision), `notice` (vendor) |
| `source_type`, `source_id` | `flag` / `action`. Exactly one source per raise |
| `to_role`, `cc_roles[]` | From the routing table (3.2) |
| `channel_hint` | `mail` by default. A hint for Amber, not something we act on |
| `urgency` | `critical` / `normal` / `fyi`, from flag severity or action type |
| `subject`, `body` | **Built by code** from the flag or action and its citations. If a model polishes the prose later, it goes through the existing grounding check |
| `payload` | The structured part Amber's agents act on: item, qty, unit, spec clause, needed-by date, location, PO line |
| `status` | `held` (waiting for approval) → `queued` → `picked_up` → `closed` |
| `picked_up_by`, `picked_up_at`, `external_ref` | Set by `acknowledge_raise` (Amber's mail ID, bid-leveler request ID…) |
| `closed_reason` | `source_resolved`, `source_rejected`, `superseded`, `done_by_amber` |
| trust fields + `dedupe_key` | Same as every derived row. `dedupe_key = <source_type>:<source_id>:<to_role>` |

A raise is created **in the same transaction** as its source flag or action, so it can't be lost.
`decide_action()` in `services.py` moves it from `held` to `queued` on approve, or to `closed` on reject.
Closing a flag closes its raise.

### 3.2 Routing (`backend/projects/<id>/routing.yaml`, new)

```yaml
contacts:            # role mailboxes only
  PROCUREMENT_LEAD: procurement@alpha.example     # the bid leveler's inbox on the Amber side
  ENGINEER_OF_RECORD: eor@alpha.example
  MEP_COORDINATOR: mep@alpha.example
  SITE_MANAGER: site-manager@alpha.example
  PLANNER: planning@alpha.example
rules:
  - {action: order_change,        to: PROCUREMENT_LEAD, kind: request}
  - {action: procurement_request, to: PROCUREMENT_LEAD, kind: request}
  - {action: vendor_notice,       to: PROCUREMENT_LEAD, kind: notice}
  - {action: deviation_request,   to: ENGINEER_OF_RECORD, cc: [SITE_MANAGER], kind: request}
  - {action: drawing_revision,    to: MEP_COORDINATOR, kind: request}
  - {flag: MOVE_TARGET_CONFLICT,  to: MEP_COORDINATOR, cc: [decided_by_role, PLANNER], kind: heads_up}
  - {flag: WRONG_ITEM_AT_LOCATION, to: SITE_MANAGER, cc: [PROCUREMENT_LEAD], kind: heads_up}
  - {flag: DECISION_CONFLICTS_SPEC, to: ENGINEER_OF_RECORD, kind: heads_up}
  - {flag: NOT_IN_INVENTORY,      to: PROCUREMENT_LEAD, kind: heads_up}
default: {to: SITE_MANAGER, kind: heads_up, min_severity: critical}
```

`decided_by_role` resolves to the role on the decision. Anything not matched and below `min_severity`
isn't raised; it stays a flag on the dashboard.

### 3.3 Inventory ledger (computed, not stored)

One query, one row per item key (tag where there is one, otherwise `model_no`, otherwise normalised
description + unit):

| Column | From |
|---|---|
| `ordered` | `order_lines.qty` (after approved `order_change` actions) |
| `received` | `delivery_lines.qty_received` |
| `on_site_free` | `received − allocated` + `stock.csv` (**new synthetic file**, list it in `PROVENANCE.md`) |
| `allocated` | Lines tied to a drawn element, plus quantities decided in approved decisions |
| `outstanding` | `ordered − received` |
| `promised_date` vs `needed_by` | Order promised date vs the earliest schedule task in the element's zone (the check that `_order_and_schedule_context` already half-does) |

There's no stock source today. Until `stock.csv` exists, "on site" means "delivered against an order".

## 4. New checks (all plain Python in `checks.py`, no model calls)

### 4.1 Move into a spot where something else is planned → `MOVE_TARGET_CONFLICT`

Runs in the `move` branch, right after the target zone resolves (next to the `SCHEDULE_ZONE_STALE` loop):

- **Elements already drawn in the target zone** of a type that needs the same wall or clearance (from
  installation-scope spec requirements, e.g. 1.2 m working space).
- **Schedule tasks planned in the target zone** whose window overlaps the element's install date
  (two trades in one corridor at once).
- **Other open move decisions into the same zone** (two people moved two boards to the same wall).
- **Pending deliveries staged there** (later, once deliveries carry a location).

Each hit is a flag with citations to both sides (the decision's transcript span and the drawn element, task
or other decision), a `heads_up` raise to the MEP coordinator and the person who decided, and **no change to
the decision itself**. A person decides.

This is zone-level, not geometric. **Round 2:** ask the site map for a real what-if. It already has
`apply_amendment` + `derive_flags` (`src/sitemap/compiler.py`), so `POST /api/what-if` on port 8001 would
return the footprint clashes. We keep it out of Round 1 because it would make a core check depend on a
second server.

### 4.2 Inventory gaps → `NOT_IN_INVENTORY`, `INSUFFICIENT_STOCK`, `LATE_FOR_NEED`

- **On `quantity` decisions (works today, no new extraction):** after "+20 m of 25 mm conduit" resolves to
  PO-1085 line 1, compare the extra quantity with `on_site_free`. Today that's 0 (120 ordered, 120
  delivered), so `INSUFFICIENT_STOCK` is raised. The existing `order_change` draft becomes the procurement
  request the bid leveler receives once approved.
- **On `substitute` decisions:** is the substitute item on any order or in stock? For SB-2 at 35 kA it isn't.
  Capture 02 says *the vendor* has it in stock, not us, so this is `NOT_IN_INVENTORY` plus a note that the
  vendor claims stock. A reasonable extra demo beat, but it doesn't replace the existing deviation flow.
- **On "install X here" (needs new extraction, section 6):** an `install`/`add` decision with item type,
  attributes and quantity, each quoted from the transcript. Code matches it against the ledger.

## 5. Not in inventory vs. couldn't tell what they meant

This split matters most for trust:

| Situation | Outcome |
|---|---|
| Item type resolved **confidently** against `vocab/attributes.yaml` + labels, quantity quoted, nothing on any order or in stock | `NOT_IN_INVENTORY` + draft `procurement_request` (held until approved) |
| Resolved, on order, but not enough or arriving after the schedule needs it | `INSUFFICIENT_STOCK` / `LATE_FOR_NEED` + draft `order_change` |
| Type unclear ("that AC thing"), or quantity missing | `UNLINKED` / `VAGUE_DECISION` + `clarify` action. **No procurement request** |
| Several catalogue items match | `AMBIGUOUS_REFERENCE` + clarify |

A procurement request always carries the spec clause the item must meet (for example "AC supply" → the
isolator/circuit clause in 26 05 00, if one applies) and the needed-by date from the schedule, so the bid
leveler can level bids without asking back.

## 6. What Amber gets (MCP + optional push)

New MCP tools, same envelope as the existing seven:

| Tool | Hint | Does |
|---|---|---|
| `list_raises(status?, to_role?, since?, kind?)` | read-only | Queued and open raises with payload + citations. Amber's mail agent polls this |
| `acknowledge_raise(raise_id, picked_up_by, external_ref?)` | idempotent write | `queued → picked_up`. Records Amber's mail or request ID |
| `close_raise(raise_id, reason)` | idempotent write | Amber reports it's done (sent, bid issued). Only `done_by_amber`; it can't resolve the underlying flag |
| `check_inventory(item? \| tag? \| po?)` | read-only | Ledger row(s) + flags. "Do we have 20 m of 25 mm conduit?" |
| `check_change_impact(element, target_zone)` | read-only | Dry-run of 4.1 **without saving a decision**. Amber can ask before anyone commits |

Optional **webhook**: `RAISE_WEBHOOK_URL` + HMAC secret in `.env`. We POST the raise JSON when it becomes
`queued`. Polling stays the default, so the demo doesn't depend on a reachable Amber endpoint.

No `send_mail` tool, and no approve tool. Sending is Amber's job; approving is a person's.

## 7. Portal (web dashboard)

- **New "Raised" tab:** grouped by recipient role. Each card shows the subject, the code-built body, the
  citations, its status chip (`held` / `queued` / `picked up by Amber at 10:42, ref …` / `closed`) and the
  source flag or action. `held` cards link to the Approvals panel; nothing is approved from two places.
- **New "Inventory" tab:** the ledger table, with gap flags inline and a filter for "needed in the next 14
  days".
- **Flags panel:** a "Raise to…" button for a person to raise any flag by hand (`kind = heads_up`,
  `decided_by_role = HUMAN`).
- **Map:** a small outbox badge on pins whose flag has an open raise.
- `web/dist/` must be rebuilt and recommitted after these changes.

## 8. Tiers and timing

**Deadline check:** feature freeze is **Thu Dec 3**. Gap 1 (the SB-2 reversal isn't linked) still breaks
demo act 3, and gaps 2–6 are open. **Nothing here goes ahead of gap 1.** Tier A is "after gap 1, if the team
agrees". Otherwise it moves to Round 2 with the rest.

| Tier | What | Risk | When |
|---|---|---|---|
| **A: pure code** | `raises` table + `routing.yaml` + creation in the same transaction as flags/actions + lifecycle in `decide_action`; `list_raises` / `acknowledge_raise` / `close_raise` / `check_inventory`; ledger query; `INSUFFICIENT_STOCK` on quantity decisions; zone-level `MOVE_TARGET_CONFLICT`; Raised + Inventory tabs | Low. No prompt changes, so `backend/replay/*.json` stays valid and the eval numbers stay true. Needs tests and a re-seed | Dec 1–2, after gap 1 |
| **B: touches extraction** | New `install`/`add` decision kind ("we need an AC supply here") with quoted item/qty, `NOT_IN_INVENTORY` + `procurement_request`, a 5th scripted capture | **High this week.** Prompt changes alter the request hashes that replay is keyed on, so no-key replay breaks until re-recorded, and the README's eval numbers go stale until re-run | Round 2, unless replay is re-recorded and the eval re-run before Dec 3 |
| **C: cross-server** | Geometric what-if through the site map (`/api/what-if`), webhook push, delivery staging locations | Medium. A second server in the core path | Round 2 |

**Demo beat if Tier A lands (about 30 s):** after act 1, open the Raised tab. The conduit +20 m shows
`INSUFFICIENT_STOCK` → `order_change` held → approve → it flips to `queued` → in Claude Desktop,
`list_raises(to_role="PROCUREMENT_LEAD")` returns it with the transcript quote and the PO line →
`acknowledge_raise` → the card shows "picked up by Amber". This shows the hand-off to Amber's verticals
without building any of them.

## 9. Open questions for the team

1. Tier A this week (after gap 1), or all of this in Round 2 and only the pitch slide now?
2. Should a `heads_up` really go out without approval, or does everything wait for a person in Round 1?
3. Who is "the bid leveler" on Amber's side: one role mailbox (`PROCUREMENT_LEAD`), or an MCP tool name Amber
   will give us? This changes `channel_hint`, not our design.
4. Do we add a synthetic `stock.csv` (site store) now, or keep "on site = delivered against an order"?
