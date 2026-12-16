# Site Foresight: architecture

## The three layers

| Layer | What it is | Trained? | File |
|---|---|---|---|
| 1. "Real world" | A rule-based site simulator. A stand-in for real company logs, and the ground truth for evaluation. | No, written by hand | `simulator.py` |
| 2. World model | Learns "given today's state of a task (and the action taken), what happens tomorrow". | **Yes: this is what we train** | `model.py`, `train.py`, `features.py` |
| 3. Decision-maker | Searches inside the world model, MPC-style: try each option on each day, roll forward many times, compare. | No, it's search | `planner.py`, `rollout.py` |

Around them, all plain code: `site.py` (load a site), `graph.py` (dependency links, coverage), `gate.py`
(HOLD / UNVERIFIED / CLEAR), `extraction.py` (the one LLM call, and its validators), `report.py`, `engine.py`, `cli.py`.

**What kind of world model this is.** A learned one-step transition model (a gradient-boosted ensemble), rolled out
Monte Carlo for planning, over decision-relevant variables only (the JEPA / TD-MPC2 lesson: don't reconstruct everything). Like an RSSM (DreamerV3, World Models), it is
action-conditioned (actions enter through hand-coded changes to its inputs, shared with the simulator), steps forward one day at a time, has a stochastic part sampled once per imagined future (a
persistent per-task residual, playing the role of the latent *z*: "this one is a slow job") plus day-to-day noise, and
an ensemble whose disagreement measures what the model doesn't know. Unlike an RSSM, it has no learned latent state and
no decoder: its state is the site log's own fields. In the taxonomy of *Agentic World Modeling* (one of the papers in the brief) it is
an **L1 predictor** composed into an **L2 simulator**: multi-step, action-conditioned rollouts that respect domain laws
(trade sequences and the covers graph, enforced by code).

It is **not** a full RSSM trained on real logs, and there is no learned policy (no Dreamer-style actor-critic). Those
are the roadmap below, not this build.

## Data flow

```mermaid
flowchart LR
  subgraph inputs[Site folder]
    S["schedule.csv<br/>Amber format"]
    ST["site_state.csv<br/>progress, material, crew, verified"]
    D["docs/*.txt<br/>notes, method statements, RFIs"]
  end
  R[("trade_rules.yaml")]
  S --> G
  R --> G
  D --> X["extraction.py<br/>LLM proposes links + quote"]
  X --> V{"validators: schema, enum, ids, verbatim quote, room, duplicates, loops"}
  V -- rejected --> LOG[extraction log]
  V -- accepted --> SUG[status: suggested]
  SUG --> G["graph.py<br/>depends_on / covers<br/>+ provenance + coverage"]
  H[("human.json: confirmations, verifications")] --> G
  ST --> GATE
  G --> GATE["gate.py<br/>HOLD / UNVERIFIED / CLEAR"]
  GATE -- HOLD --> P["planner.py<br/>options x days"]
  P <--> RO["rollout.py<br/>Monte Carlo futures"]
  RO <--> WM["model.py<br/>5+5 member ensemble"]
  P --> REP["report.py<br/>JSON, Markdown, door brief"]
  GATE --> REP
  REP --> DOOR["QR door brief /room/204"]
  REP --> API["API /api/foresight/rooms/204"]
  SIM["simulator.py<br/>synthetic sites"] --> T[train.py] --> WM
  SIM --> EV["evaluate.py<br/>ground truth"]
```

## predict → gate → detect → stop

Forecasting alone isn't the differentiator. Stopping the tiler is.

```mermaid
flowchart LR
  PR["PREDICT<br/>world model + planner:<br/>P(conflict), options,<br/>decide-by date"] --> GA["GATE<br/>HOLD on the door brief:<br/>do not cover X until Y<br/>is verified"]
  GA --> DE["DETECT<br/>a person verifies the work<br/>site-foresight verify-task<br/>role + time, never a name"]
  DE --> SG["STOP or GO<br/>the gate re-reads the state:<br/>HOLD lifts only when<br/>everything under is verified"]
  SG -->|next day: re-plan| PR
```

1. **Predict.** Each day, `site-foresight run` re-forecasts every covering task on HOLD from the current state
   (Model Predictive Control: plan ahead, act one step, re-plan).
2. **Gate.** The door brief (`/room/204`, what the QR code at the door opens) shows HOLD, UNVERIFIED or CLEAR and the
   single most important line. The gate is pure code over the graph and the verification state. It never reads the
   forecast, so a forecast can't clear a room.
3. **Detect.** A person checks the work and records it (`verify-task`, by role). In production this is where Amber's
   existing captures plug in: a photo install check or a wall record made before close-up (`walls.py` already records
   what goes into a wall before it is closed). That wiring is roadmap; today it is the command and the state file.
4. **Stop.** The gate is recomputed on every page load. The HOLD lifts only when everything under the covering task
   is verified and the room's dependencies are all known.

## Where the LLM is and isn't used

| Step | Who decides |
|---|---|
| Reading a document for candidate links and a quote | **LLM** (proposes only) |
| Is the proposal well-formed, are the tasks real, is the quote verbatim, is the room named, does it loop? | code (`extraction.validate`) |
| Does a suggestion count? | code (a rule already has it) or a person (`confirm-link`) |
| Trade of a task, rule edges, coverage | code (`rules/`, `graph.py`) |
| HOLD / UNVERIFIED / CLEAR | code (`gate.py`) |
| What happens next under each option | trained model + code (`model.py`, `rollout.py`) |
| Costs, decide-by date, recommendation, consequence chain text | code (`planner.py`, templates) |

## Module map

```
backend/src/amber_site/foresight/
  rules/            trade_rules.yaml, reversal_costs.yaml, action_costs.yaml + loaders and the trade classifier
  site.py           load a site folder; record verifications and link confirmations (var dir, roles only)
  graph.py          depends_on / covers edges with provenance and status; coverage; loop detection
  gate.py           HOLD / UNVERIFIED / CLEAR per covering task and per room
  extraction.py     the one LLM call (fixture and OpenAI providers) and its validators
  simulator.py      layer 1: synthetic sites, hidden causes, actions, cover conflicts, ground-truth costs
  features.py       state → feature vector, one function for training and rollouts
  model.py          layer 2: the ensemble world model; load / save; auto-retrain if missing or incompatible
  train.py          synthetic data, split by site, training, one-step metrics vs baselines
  rollout.py        vectorised Monte Carlo futures for every option and day, common random numbers
  planner.py        layer 3: options table, decide-by date, recommendation, consequence chain, confidence
  report.py         JSON report, Markdown, the door brief card and page
  engine.py         the pipeline used by the CLI and the API
  evaluate.py       accuracy, drift, calibration, lead time, counterfactual value
  cli.py            the site-foresight command
  models/           the trained model (joblib) and its metadata (features, versions, seed, metrics)
backend/demo/site_foresight/   the demo site (synthetic)
backend/tests/test_foresight_*.py
backend/tools/site_foresight_live_smoke.py
```

## What the model sees and predicts

Per task per day (features.py): trade, planned rate and duration, progress, gap to plan, days since start, crew level
(reduced / normal / boosted), recent rate (last 3 days vs plan), material on site, days to the material ETA, expedited,
days until the cover starts.

Two heads, each 5 members bootstrapped by site:
- **progress head** (regression): tomorrow's progress as a multiple of the planned rate, for a working task;
- **delivery head** (classification): the chance late material arrives tomorrow.

Actions act through the state: `add_crew` sets the crew to boosted; `expedite_material` sets the ETA to two days out and
marks it expedited; `hold_cover` and `resequence` move the covering task's start (code, not learned).

## Roadmap (not built)

1. **Real logs.** Replace the simulator's synthetic histories with the company's daily progress and delivery logs
   (Amber's captures already timestamp what is seen on site). Keep the simulator as a test bed.
2. **A real RSSM.** With enough logs: a recurrent state (deterministic *h*, stochastic *z*) learned across tasks and
   rooms, so crew and supplier effects shared between tasks are learned instead of assumed independent; decode only
   decision variables (progress, delivery, slip, cost).
3. **L3: the model revises itself.** Re-train on each week's new evidence, and track calibration on the real site.
4. **A learned policy**, Dreamer-style, only once the model is trusted; the planner's search stays as the check.
5. **Wire detection to Amber's captures** (install check photos, wall records) and add an MCP tool so Amber can call
   Site Foresight directly.
