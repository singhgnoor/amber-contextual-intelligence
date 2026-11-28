# Kaya AI Hack : Research Brief



## TL;DR

- Data centers are delayed by equipment, not concrete. Transformers take 52–78 weeks and generators 72–104+, and more than half of projects slip 3+ months.
- The costliest site-level pain is wrong materials accepted on trust (~30% of rework) and field info that never reaches the office.
- Kaya, YC startups and Edition 1 all work on office documents or forecasts. Nobody connects what is physically on site to the PO, spec and submittal.
- Track 2 is exactly that gap. Our two ideas cover all four of its suggested directions.
- Decision: Track 2. Product = a 2D site decision map, fed by Site Memory (chat/voice → decisions) and Delivery Check (photo → cited verdict). 3D is a stretch.

## My Plan on the build "Amber's eyes and memory on site"

Have a cheap copy of track one plumbing, not majorly it, one demo moment where Amber, as conductor, calls your tools mid-job (for example, it checks the site before releasing a payment).

### Things to include USP

1. "dark data"
2. Long term memory
3. Traceability and trust. Keep, as our defining trait. This is literally a judging criterion (trustworthiness). Citations on every fact, confidence scores and "flag, don't guess" are our answer, so put it on its own slide
### Tagline :

Connecting a verbal agreement made on-site to an outdated spec and a pending supplier delay

### Demo :

That's our demo scenario, and it shows the two ideas work better joined than as a core plus an optional stretch:
1.  Voice note or WhatsApp: the foreman says, "50 kA panel is delayed, we agreed to take the 35 kA one from stock."
2.  Site Memory records that as a decision, cited to the message and timestamp.
3.  The system links it to spec §2.3.C, which requires 50 kA, and to the PO line and vendor delay record.
4.  Verdict: this decision conflicts with the spec, so engineer approval is needed. It drafts the request, and nothing is sent automatically.
5.  Later, the photo of the delivered panel gets checked against both the spec and the recorded decision.


## Data center construction 101

A data center is a building that exists mostly to hold power and cooling equipment, so the electrical gear is what holds the schedule. Source: NAES

- The bottleneck is equipment, not concrete. Lead times: generators 72–104+ weeks, transformers 52–78, chillers 48–60, UPS 30–40. Developers order up to 24 months ahead.
- Electrical gear is under 10% of the cost but blocks everything. No switchgear means no energized building. Source: GlobeSt
- Delays are the norm. More than half of 2025 data center projects slipped 3+ months. The biggest risk is execution: procurement delays and coordination breakdowns. Source: Construction Executive
- Scale multiplies everything. Hyperscale campuses build several halls at once, so one late delivery or trade shortage delays the whole program. Weekly site visits and emailed photo reports are too slow. Source: OxBlue

### Who's involved:

| Role | Where | Cares about |
|---|---|---|
| Owner (hyperscaler, e.g. Meta, Microsoft) | Office | Go-live date |
| General contractor PM / procurement manager | Office | POs, submittals, lead times, cost |
| Superintendent / field engineer | Site | Deliveries, crews, installation, daily log |
| Vendor / OEM (Schneider, Eaton, Vertiv) | Factory | Shipping on the promised date |

Kaya sits between the office and the vendors. The site is the side its product doesn't see.
## Real pain points

The pains that fit a 1-week build cluster around the gap between the site and the office. Wrong deliveries and lost field information keep coming up.

| # | Pain | Evidence | Fits a 1-week build? |
|---|---|---|---|
| 1 | Wrong or incomplete deliveries accepted on site | Incorrect materials cause ~30% of on-site rework (Qflow). 94% of webinar attendees had seen material discrepancies cause rework (Qflow). Materials "still arrive largely on trust" (Qflow). | Yes |
| 2 | Field info reaches the office late, or never | 70% of construction pros blame poor jobsite communication for delays (Fieldwire). Logs rely on "memory, scattered texts, or half-finished updates" (Buildern). | Yes |
| 3 | Rework is expensive | Rework is ~5% of project cost direct, ~9% including indirect (Procore). | Context only |
| 4 | Bad data | Inaccurate or incomplete data cost the industry ~$1.85T in 2020 (CURT, citing Autodesk/FMI). | Context only |
| 5 | Crews waste time handling material | Electricians spend up to 40% of shift time on material handling, including delivery mistakes and returns (Remarcable). | Partly ("where is it?") |
| 6 | Long-lead equipment slips | Lead times above; more than half of projects delayed (NAES). | Risky: needs real data, and Edition 1 already did it (below) |
| 7 | Daily logs are evidence in disputes | Daily logs can be used in mediation or lawsuits (Procore). A same-day entry strengthens delay claims (Datagrid). | Yes: strong "why it matters" |

The India angle (from your house build): the same problems, but the system of record is WhatsApp, phone calls and handwritten challans (delivery slips). That's your personal story for the pitch.

## What already exists
Kaya and most startups work on office documents and pre-construction. Physical verification on site, linked back to the office records, is the least crowded space.

| Who | What they do | Implication for us |
|---|---|---|
| Kaya / Amber | RFP drafting, bid leveling, equipment tracking, delivery scheduling, Q&A over project docs (datadrivenaec) | Don't rebuild bid leveling. Amber has no eyes on site. |
| YC construction batch (2025–26) | Mostly pre-construction and back office: drawing clash detection, estimating, takeoff, permitting (MarketScale, YC list) | The field side is less crowded. |
| YC data center startups | Design (Marengo), power (Voxel Energy), ops robots (Proprio) (Marengo, Voxel, Proprio) | None do site-to-office verification. |
| Qflow (UK) | Captures delivery tickets at the gate: PO number, quantities, certifications (Qflow) | Proves the delivery pain is real and paid for. Our edge: nameplate-level checks against the spec and submittal, and callable by Amber. |
| Procore / Buildertrend | Digital daily logs, filled in by hand (Buildertrend) | Manual entry. No AI turning chat into a structured record. |
| Edition 1: ROJ Guard | Predicts which materials will miss their required-on-job date (XGBoost + LLM extraction) (Devpost) | Lead-time risk is already done. Skip it. |

Edition 1 tracks were Physical AI, Supply Chain, Procurement and Open Ended. Its gallery isn't published, so winners are unknown (gallery).
## Track 2 fit: shortlisted ideas
Both shortlisted ideas are Track 2 ideas. Track 2's four suggested directions map onto them directly.

| Track 2 direction (from the brief) | Our idea that covers it |
|---|---|
| Is the right item in the right place? | Delivery Check |
| Capture decisions from site walks and calls | Site Memory |
| Locate materials, crews, equipment | Both (delivery log + zone) |
| Turn site observations into next actions | Both (NCR, vendor email, action items) |

### Scores out of 5

| Criterion | Delivery Check (photo → verdict) | Site Memory (WhatsApp/voice → record) | Combined |
|---|---|---|---|
| Evidence the pain is real | 5 (30% of rework; Qflow is a paid product) | 4 (70% blame communication) | 5 |
| Uniqueness vs Kaya, YC, Edition 1 | 4 | 5 (nobody treats chat as the system of record) | 5 |
| Accuracy judges can verify in a demo | 5 (field-by-field pass/fail) | 3 (harder to grade) | 4 |
| Buildable in 6 days by 2–4 people | 4 | 5 | 3 |
| Demo "wow" | 5 | 4 | 5 |
| Your edge (CV, multi-agent, house build) | 5 (CV) | 5 (house-build story) | 5 |
| Total | 28 | 26 | 27 |

Key risk for both: the rule against fabricated data. Mitigation: ground every extracted value in OCR/transcript evidence, and flag rather than guess.

## Product: the 2D site decision map
The main view of our Track 2 product is a 2D site plan where every decision, delivery and spec requirement is pinned to its location, so anyone can ask "why is this here?" before changing it.
Why it matters: a new engineer moves a panel without knowing it sits there for a clearance rule or a cable route agreed months ago. That's rework. Today the "why" lives in someone's head or a WhatsApp chat.
### How it fits together:

| Layer | Input | What it pins to the map |
|---|---|---|
| Site Memory | WhatsApp export, voice notes, call notes | Decisions + who/when/why, cited to message and timestamp |
| Delivery Check | Photo of nameplate, tag or challan | What arrived, pass/mismatch vs PO, spec, submittal |
| Project records | Spec PDF, POs, submittals, zones | Requirements and planned location for each item |
| Decision map (UI) | All of the above, joined by location | Pins with the full "why" chain and sources |

### Questions it answers:
• "Why is SB-2 here?" → spec clause + decision on date X + PO install zone, each cited.
• "Can I move it 2 m left?" → lists what it conflicts with (clearance rule, cable route decision), gives a confidence score, and asks for engineer approval.
• "What's unresolved in Zone L3?" → open mismatches, decisions that conflict with the spec, unmatched deliveries.
### Demo scenario:
1.  WhatsApp voice note: "50 kA panel delayed, we agreed to take the 35 kA one from stock."
2.  Site Memory logs the decision and pins it to the panel's location.
3.  The system links it to spec §2.3.C (requires 50 kA) and the vendor delay on the PO, and flags "conflicts with spec, engineer approval needed."
4.  The panel arrives. A photo check verifies it against both the spec and the recorded decision.
5.  A new engineer clicks the pin and sees the whole story with sources.
### What's different:

Existing tools let people pin comments by hand. Our pins fill themselves from chats, voice and photos, carry citations, and can reason about proposed changes.

### Scope
2D floor plan (image or PDF with zones) for Round 1. 3D view only as a stretch, or for the Mumbai finale. Synthetic names and IDs only, per Track 2 rules.

## Recommendation and next decisions

Go Track 2. Build the 2D site decision map, fed by Site Memory (decisions) and Delivery Check (physical facts). Build the core pipeline first, then the map on top.
One-line pitch: The site remembers why. Every decision, delivery and requirement is pinned to its place, with a source for every fact, so Amber and any new engineer can ask "why is this here?" or "what breaks if I move it?"
Why this shape:

- Delivery Check has the hardest evidence (30% of rework) and the most verifiable demo.
- Site Memory adds the unique, India-flavoured story. The 2D map joins everything by location, which is the cross-system linking judges reward.
- Neither overlaps Kaya's product or Edition 1's ROJ Guard.

### Decisions to make now:

- [ ] Confirm Track 2 + the 2D decision map scope above
- [ ] Lock the team (2–4) and owners: perception · data & rules · app + MCP + demo
- [ ] Pick the equipment domain: electrical gear (data center fit) vs house materials (TMT bars, cement, tiles), which are easy to photograph at home
- [ ] Ask Kaya mentors at office hours: what does Amber miss about the site today?
- [ ] Start collecting photos this weekend (nameplates, bag prints, challans; no people)
## Sources
All pages linked inline above were opened or read from search results on 28 Nov 2026. Challenge rules: Devpost.