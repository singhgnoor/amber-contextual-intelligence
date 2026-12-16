# Site Foresight

> **Amber doesn't just tell you what's late. It tells you the last day you can still fix it, what each option costs,
> and what doing nothing costs.**

Site Memory knows what is true on site. Site Foresight works out what will happen next, and what happens under each
thing the team could do, including nothing. On a construction site the expensive mistakes are the ones that get
buried: conduit that should have gone in before the screed, pipework before the membrane, rough-in before the
boarding. Site Foresight finds those before they happen, puts a **HOLD** on the room's door brief, and gives the
person deciding a **decide-by date** and a table of options with their costs.

It is a small **world model** (trained on synthetic site histories), a **planner** that searches inside it, and a
**gate** written in plain code that no prediction can talk out of a HOLD. The language model has one job: propose
dependency links it reads in site documents, each with a verbatim quote, which code checks and a person confirms.

| | |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | The three layers, data flow, the predict → gate → detect → stop loop, where the LLM is and isn't used |
| [DECISIONS.md](DECISIONS.md) | Every design choice: context, decision, why, alternatives rejected |
| [EVALUATION.md](EVALUATION.md) | How we prove it works, with the numbers and how to reproduce them |
| [LEARN.md](LEARN.md) | A one-hour guided tour of the code, a worked example (Room 204), likely judge questions |
| [DEMO_SCRIPT.md](DEMO_SCRIPT.md) | The 3-minute live demo, word for word, with a fallback |
| [REVIEW.md](REVIEW.md) | The panel review of this feature: findings, verdicts, fixes |
| [SUMMARY.md](SUMMARY.md) | What was built, key numbers, what to check before presenting |

## Quickstart (5 minutes, offline, no key)

You need [uv](https://docs.astral.sh/uv/), as for the rest of Amber. From `backend/`:

```bash
uv run site-foresight run
```

```bash
uv run site-foresight explain --room 204
```

`run` reads the demo site (`backend/demo/site_foresight/`: a 3-floor block, 8 rooms, 27 tasks), builds the dependency
links, gates every room, forecasts every covering task on HOLD and writes a report and a door brief per room to
`backend/var/foresight/foresight-demo-block/`. It prints one line per room:

```
204   HOLD       4/4 known  HOLD — do not screed Room 204 until electrical conduit rough-in is verified. Decide by Wed 16 Dec 2026: expedite the late material (expected ₹90,900) vs do nothing (expected ₹1,55,700 and 4.1 days). Today is the last day it is near its best cost.
```

With the committed model and fixed seeds the figures are the same on every run.

To see it on the door brief, start Amber as usual (`AGENTS.md`, "Run it") and open
`http://127.0.0.1:8000/room/204`. The trained model is committed (`backend/src/amber_site/foresight/models/`); to train it
again from scratch (up to about 17 minutes, fixed seed): `uv run site-foresight train`.

### The four demo rooms

| Room | Status | What it shows |
|---|---|---|
| **204** | HOLD | Conduit 60% done, the rest of its material promised for 21 Dec, screed booked for 24 Dec. Doing nothing: the screed covers unfinished conduit in ~95% of imagined futures (≈ ₹85,000 and 4 days to put right). Expediting today is cheapest, and stays cheapest with the placeholder rates 50% higher or lower. |
| **203** | HOLD, but **wait** | Conduit a little behind, screed not until 6 Jan. "The forecast says no action is needed now … Re-check by Sun 03 Jan 2027", early enough for the slowest action (a 2-day expedite lead or crew mobilisation) to still help. |
| **302** | UNVERIFIED | Two tasks the rule library doesn't recognise (data cabling, raised floor): "Dependencies known for 1 of 3 tasks". A site note says the floor must wait for the cabling; the suggested link (from a hand-authored fixture in the shape a model returns) is shown but not used until a person confirms it. |
| **101** | CLEAR | Everything under the tiling (conduit, plumbing, screed, waterproofing) verified by the site engineer; every dependency known. |

Close the loop on Room 302 (UNVERIFIED → HOLD → CLEAR):

```bash
uv run site-foresight confirm-link "covers(T-302-RAF,T-302-DAT)" --role SITE_ENGINEER
uv run site-foresight verify-task T-302-DAT --role SITE_ENGINEER
uv run site-foresight run
uv run site-foresight reset
```

## How to read the output

- **Gate status** (per covering task, and the worst one for the room):
  - **HOLD — do not cover**: something under it, directly or through other layers, isn't verified done, or its cure
    or test time hasn't passed. More than 14 days ahead the headline says it's normal sequence.
  - **UNVERIFIED — scan before covering**: nothing known is unfinished, but we can't show nothing else is under it
    (an unrecognised task in the room, an expected layer missing, nothing recorded under it, or an unconfirmed link).
  - **CLEAR**: everything under it verified **and** every dependency in the room known. Nothing less. A room is
    CLEAR only if, in addition, no unverified conduit, pipework, membrane or screed in it is left with nothing in the
    room's own schedule over it (covering work booked under another zone, with no zone, or not scheduled yet could
    still go over it: UNVERIFIED, with the work to scan named).
- **Coverage**: "Dependencies known for 9 of 12 tasks in this room." The tasks we can't place are listed.
- **Options table**: always includes *do nothing*. For each option: the best day to take it, the decide-by date, the
  chance of a cover conflict, the expected cost with a 10–90% range, and the schedule impact in days.
- **Decide-by date**: the last day the best option is still within 10% (or ₹5,000) of its best expected cost.
- **Consequence chain**: what most likely happens if nothing is done, from the imagined futures.
- **Confidence**: high / medium / low, from how much the 5 ensemble members disagree; lowered when state is missing.
  "High" means the members agree, not that the forecast is right.
- **Verification**: only an inspecting role (`trade_rules.yaml` `inspectors`) counts; a trade can't sign off its own work.
- **Assumptions**: every cost is a **placeholder rate** (`rules/*.yaml`) until replaced by the client's own.

## Commands

| Command | What it does |
|---|---|
| `site-foresight train [--results DIR]` | Generate synthetic sites, train the 5+5 member ensemble, check it against two baselines on held-out sites, save it |
| `site-foresight run [--site DIR] [--rollouts N] [--out DIR]` | Links → gate → forecast → `report.json`, `extraction.json`, `rooms/<room>.md` and `.html` |
| `site-foresight explain --room R [--json]` | The readable report for one room |
| `site-foresight confirm-link "<edge id>" --role ROLE` | A person confirms a link a model suggested |
| `site-foresight verify-task <task> --role ROLE` | A person has seen the work finished (the "detect" step) |
| `site-foresight evaluate [--quick]` | The full evaluation; writes `docs/site-foresight/results/evaluation.json` |
| `site-foresight reset` | Forget confirmations, verifications and saved runs for the site |

API (while `amber-site serve` runs): `GET /api/foresight/rooms/{room}` (JSON: live gate + last forecast),
`GET /foresight/room/{room}` (the door brief). `/room/{room}` serves the Foresight door brief for a room Amber's project
doesn't have, and adds the Site Foresight card to Amber's own brief only when the Foresight site's `site.yaml` names
that project (`project: alpha-l3`); the stand-alone demo site names none, so Amber's own rooms 301 and 302 are untouched.

Environment: `AMBER_FORESIGHT_SITE` (another site folder), `AMBER_FORESIGHT_PROVIDER=fixture|openai` (default
`fixture`: live calls only when asked), `OPENAI_API_KEY` (only for `openai`).

## A site folder

`schedule.csv` in Amber's format (`code,name,zone,tags,start,finish`; optional `predecessors` and `trade` columns),
optional `site_state.csv` (`code,progress_pct,material,material_eta,crew,verified_by_role,verified_on,recent_progress_pct`),
optional `site.yaml` (`name`, `as_of`, `project`), optional `docs/*.txt|md`, and `llm_fixtures/` for the offline provider.
