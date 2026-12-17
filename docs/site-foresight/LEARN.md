# Learn Site Foresight in an hour

For Gurnoor, before the presentation. Read in this order; each step says what to look for. All paths are under
`backend/src/amber_site/foresight/` unless said otherwise.

## 0. Run it first (5 min)

```bash
cd backend
uv run site-foresight run
uv run site-foresight explain --room 204
```

Keep the Room 204 output open while you read: every number in it is traced below.

## 1. The rules are data (5 min): `rules/trade_rules.yaml`, `rules/reversal_costs.yaml`, `rules/action_costs.yaml`

- `trades:` how a task name becomes a trade ("Floor screed Room 204" → `screed`). Two matches = ambiguous = unknown.
- `rules:` e.g. `R-ROUGHIN-SCREED`: conduit/plumbing **covers**-before screed. `covers` = buried; `depends_on` = order.
- `requires_any:` tiling normally sits on screed; if there's no screed in the room, something is missing.
- Reversal costs: (conduit, screed) = ₹85,000, 4 days, "cut chases…". Placeholder rates, labelled as such.
- Action costs: expedite ₹45,000 (arrives 2 days later), extra crew ₹18,000/day (1.6× rate), hold ₹22,000/day
  standby, delay ₹15,000/day.

## 2. The safety core (15 min): `site.py` → `graph.py` → `gate.py`

- `site.py`: reads the folder; bad data is refused with the file and line. `record_verification` writes a **role** and
  a time to the var dir, never a name, never into the demo folder.
- `graph.py`: `build_graph()` adds edges in trust order: schedule predecessors, then rules, then model suggestions
  (status `suggested`), then people's confirmations. Look at `known()` and `coverage()`: this is "Dependencies known
  for k of n". `covered_by()` follows layers (tile → screed → conduit).
- `gate.py`: read `gate_task()` top to bottom. HOLD if anything under is unverified; else UNVERIFIED if any reason
  remains (coverage incomplete, expected layer missing, nothing recorded under it, unconfirmed suggestion); else CLEAR.
  The gate never looks at a forecast.

Test that proves the loophole is closed: `backend/tests/test_foresight_gate.py`
(`test_removing_a_dependency_gives_unverified_never_clear`,
`test_every_covering_task_without_complete_coverage_is_never_clear`).

## 3. The one LLM call (5 min): `extraction.py`

`validate()` is the whole story: schema → relation enum → task ids exist and differ → quote verbatim (whitespace
only) → for `covers`, same room and the room named → no duplicate → no loop. Open
`backend/demo/site_foresight/llm_fixtures/rfi_017_room_301.txt.json`: five bad proposals, five rejections, each with
its reason in `extraction.json` after a run.

## 4. The "real world" and the world model (15 min): `simulator.py` → `features.py` → `model.py` → `train.py`

- `simulator.py`: `step()` is one day. Progress = planned rate × hidden biases × crew × disruption × noise. Waiting
  material: daily delivery chance that rises after the ETA (hidden supplier reliability). Covering crews start on the
  programmed day **regardless** (that's the failure we stop). `unit_cost()` is the ground-truth bill.
- `features.py`: one `build()` for training and inference (no train/serve skew).
- `model.py`: two heads × 5 members. Residual noise split into persistent (per future) and daily.
- `train.py`: 360 train / 80 validation / 80 test **sites** (split by site, not row); 9 s on an idle 4-core machine, up to about 17 minutes measured on a busy one.

## 5. Imagination and decisions (10 min): `rollout.py` → `planner.py`

- `rollout.py`: `simulate()` runs every option × every action day × 300 futures at once, with the same random draws
  for every option (common random numbers). Each day: actions placed today → does the covering crew start (planned
  day / held / moved) → deliveries (delivery head) → progress (progress head + noise). Then the bill, with the same
  rules as `simulator.unit_cost()`.
- `planner.py`: `choose()` picks the cheapest row but prefers doing nothing if it is within 10% / ₹5,000;
  `decide_day()` is the last day the best option stays within that band; `consequence_chain()` turns the do-nothing
  futures into a sentence.

## 6. Output and wiring (5 min): `report.py`, `engine.py`, `cli.py`, and `api.py` / `pages.py` (two small edits)

`key_line()` is the door's one sentence. `/room/{room}` in `api.py` adds the card; `live_room()` recomputes the gate on
every page load and keeps the last forecast only for tasks still on HOLD.

## Worked example: Room 204, traced through the code

Inputs (`backend/demo/site_foresight/`): `T-204-CON` conduit, planned 10–17 Dec, **60%** done, material
**ordered, ETA 21 Dec**, not verified. `T-204-SCR` screed planned **24 Dec**. `T-204-TIL` tiling 31 Dec. Today = 16 Dec.

1. **Classify** (`rules.classify`): "Electrical conduit rough-in Room 204" → `conduit`; "Floor screed Room 204" →
   `screed`; "Floor tiling Room 204" → `tiling`; "Painting Room 204" → `paint`. All recognised → coverage 4 of 4.
2. **Links** (`graph.build_graph`): rule `R-ROUGHIN-SCREED` gives `covers(T-204-SCR,T-204-CON)`; `R-SCREED-TILE`
   gives `covers(T-204-TIL,T-204-SCR)`; so `covered_by("T-204-TIL")` = screed and conduit.
3. **Gate** (`gate.gate_task`): conduit isn't verified → screed **HOLD**; tiling HOLD (screed and conduit unverified).
4. **Unit** (`planner.unit_for`): covering = screed, cover in 8 days, under = conduit (progress 0.6, material not on
   site, ETA in 5 days), layers above = tiling in 15 days.
5. **Options** (`rollout.combos_for`): do nothing; expedite on day 0…7; add crew on day 0…7; hold; resequence is not
   available (no other room's screed is CLEAR: Room 202's conduit is reported 100% but not verified).
6. **Rollouts** (`rollout.simulate`, 300 futures each): doing nothing, the material arrives about 21 Dec, the conduit
   finishes about 27 Dec (10–90%: 24 Dec–31 Dec), the screed starts 24 Dec → covered unfinished in ~95% of futures →
   ₹85,000 + 4 days × ₹15,000 ≈ ₹1,45,000 each time, more when the tiling also goes on before it's put right (11% of
   futures, ₹1,60,000 + 6 days) → expected ₹1,49,200. Expedite today: arrives by 18 Dec, conflict drops to 26% →
   expected ₹82,200. Add a crew: no help (the conduit waits for material, not people), ₹1,78,200. Hold: no conflict,
   but about 4 days of standby and delay → ₹1,55,000.
7. **Decision** (`planner.choose`, `decide_day`): best = expedite on day 0; expediting on any later day falls outside
   the 10% band, so **decide by today**. `rate_sensitivity()` re-ranks with the costs of acting ±50% and of reversal ∓50%:
   expedite stays best. The key line: *"HOLD — do not screed Room 204 until electrical conduit rough-in is verified.
   Decide by Wed 16 Dec 2026: expedite the late material (expected ₹82,200) vs do nothing (expected ₹1,49,200 and 4
   days)."*
8. **Confidence**: the 5 members, each run alone, give 90–98% for doing nothing → spread ≈ 0.08 → "high", which means
   the members agree, not that the number is right.

A judge may say "the plan already shows this": yes, for Room 204 plain arithmetic (material 21 Dec, 40% of an 8-day
task left, screed 24 Dec) gives the same warning. Room 204 is the easy case that shows the output. Where the model adds
over plan arithmetic is measured in EVALUATION.md: barely on finish dates (about a tenth of a day better, §2), but on the probability (Brier
0.092 vs 0.197 for the plan's yes/no, §3) and on the decision. On held-out rooms where the plan already shows the
conflict, acting on it every time cost ₹1,66,244 on average, and the planner ₹1,29,350 (§5). Be honest that, in the
evaluation, the planner never chose to expedite: Room 204's expedite rests on the same code, not on a held-out
result.

## The five questions a judge is most likely to ask

**1. "Is this really a world model, or a fancy forecast?"** It is a learned, action-conditioned transition model:
given a task's state and an action (through the state it changes), it predicts tomorrow, and the planner composes those
steps into multi-week futures per option. It is deliberately small: RSSM-inspired (stochastic per-future latent,
ensemble uncertainty), predicting only decision variables, the TD-MPC2 / JEPA lesson. In the *Agentic World Modeling*
taxonomy it is an L1 predictor composed into an L2 simulator. A full RSSM needs real logs: that's the roadmap.

**2. "You trained it on your own simulator. Isn't that circular?"** The simulator is the stand-in for real logs, and
it has hidden causes the model never sees (site productivity, supplier reliability, autocorrelated disruption). The
model only gets the observable log and must learn the dynamics; we test on sites it never saw (split by site). What it
proves: the pipeline learns, plans and is calibrated *when the data has this structure* (calibrated at the ends; in
the 10–70% range it under-predicts by 7–9 points, EVALUATION.md §3). What it doesn't prove:
performance on a real site. That's the sim-to-real gap, stated first in our limitations. With real logs, the same code
trains on them instead.

**3. "What stops it from saying a room is clear when data is missing?"** The gate is code, not the model. CLEAR
needs every task under the covering work verified by a person **and** every dependency in the room known. One
unrecognised task, a missing expected layer, nothing recorded under it, or an unconfirmed model suggestion → UNVERIFIED
("scan before covering"). So does unverified work that could be buried with nothing in the room's own schedule over
it (a screed booked for the whole floor, or not scheduled yet). Tests delete dependencies, scramble each task in turn
and delete each covering task in turn; none produces CLEAR. The cure wait holds whatever the schedule format (DECISIONS
D25).

**4. "Where does the LLM come in, and how do you stop it hallucinating?"** Only to propose links from documents.
Code checks the quote is verbatim in the document, both tasks exist, the relation is allowed, the room is named, and
it doesn't create a loop. Even then it's only "suggested": it can never clear anything until a rule or a person
confirms it. The demo includes a deliberately bad response: invented quote, unknown task, wrong relation, self-link,
loop; all five are rejected and logged.

**5. "Why should a site manager trust the costs?"** They shouldn't trust our numbers: they're placeholder rates,
labelled in every report, in YAML files meant to be replaced by the client's own. What they can trust is the
structure: every option is compared with doing nothing, the cost of undoing work is a cost (never "impossible"), the
range is shown (10th–90th percentile), and the decide-by date tells them when waiting stops being free. In the
counterfactual evaluation on held-out sites, the planner's choices cost ₹49,900 per decision on average, against
₹62,261 for holding every cover, ₹70,791 for doing nothing and ₹72,049 for acting whenever the programme shows a
conflict (EVALUATION.md, §5). Those savings are at the placeholder rates; they would move with real ones.
