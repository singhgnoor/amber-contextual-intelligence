# Site Foresight: summary for Gurnoor

Branch `site-foresight`, from `main` at 1bb9e32. `main` was never touched. No secrets are committed: the only key
read is `OPENAI_API_KEY` from the environment, and it is never printed.

## What was built

A new package, `backend/src/amber_site/foresight/`, with three layers and a gate:

1. **A site simulator** (`simulator.py`): synthetic sites with hidden causes. It is the training data and the ground
   truth for evaluation.
2. **A world model** (`model.py`, `train.py`): an ensemble of 5 gradient-boosted models. Given a task's observable
   state and an action, it predicts the next day's progress and delivery. It is trained on 360 sites and committed, so
   nothing trains at demo time.
3. **A planner** (`rollout.py`, `planner.py`): 300 Monte Carlo futures per option per day. Options are do nothing,
   expedite, add crew, hold the cover, and resequence. It gives a **decide-by date** and each option's expected cost
   and 10–90% range, and checks whether ±50% on the rates would change the choice.
4. **A gate in plain code** (`gate.py`, `graph.py`, `rules/`): HOLD, UNVERIFIED ("scan before covering") or CLEAR, per
   room. CLEAR needs every task under the cover verified by an inspecting role and every dependency known. No forecast
   and no LLM output can produce CLEAR.

The LLM only proposes dependency links from documents (`extraction.py`), each with a verbatim quote. Code checks each
proposal, and it stays "suggested" until a rule or a person confirms it. There are two providers, the offline Fixture
(the default) and OpenAI.

Outputs are a CLI (`site-foresight run|explain|confirm-link|verify-task|evaluate|reset|train`), a report per room, and
a door brief. Changes to Amber's existing code are small: the `/room/{room}` card in `api.py` and `pages.py`, and a
Foresight page and JSON route. Each is explained in DECISIONS.md (D15).

## Key numbers

All are on held-out synthetic sites (80 for accuracy and calibration, 40 of them for lead time and decisions), from [results/evaluation.json](results/evaluation.json), as written up in
[EVALUATION.md](EVALUATION.md).

| | World model | Best baseline |
|---|---|---|
| Next-day progress error | **0.0528** | 0.0591 (trade average), 0.0643 (plan) |
| Conflict-probability Brier | **0.0924** | 0.0957 (trade-average rollout), 0.1972 (plan's yes/no) |
| Finish-day error (days) | **0.977** | 1.075 (trade average), 1.137 (plan): **slightly better, about a tenth of a day** |

- **Lead time:** 268 of 275 conflicts were flagged before they happened, with an 11-day median steady warning. 82 of
  416 covers without a conflict were flagged anyway, so about one flag in four is a false alarm.
- **Decisions** (573 held-out episodes, the same 5 true futures per policy), mean realised cost:

  | Policy | Mean realised cost |
  |---|---|
  | Planner | **₹49,900** |
  | Always hold | ₹62,261 |
  | Do nothing | ₹70,791 |
  | Plan rule | ₹72,049 |
  | Act now | ₹80,217 |

  Every difference has a 95% CI that excludes zero.
- **What to say carefully:**
  - The planner **never chose to expedite** in the evaluation. It chose do nothing 322 times, hold 247 and add crew 4.
  - Where it acts, always-hold does as well.
  - Probabilities between 10% and 70% are 7–9 points too low.

The demo site, in about 8 s:

| Room | Result |
|---|---|
| 204 | **HOLD**, decide by Wed 16 Dec 2026: expedite (₹82,200) vs do nothing (₹1,49,200 and 4 days). P(conflict) 95%. |
| 203 | HOLD, but waiting is right: re-check by 3 Jan 2027 |
| 302 | **UNVERIFIED**: dependencies known for 1 of 3 tasks |
| 101 | **CLEAR** |

A bad fixture with an invented quote (plus four other bad proposals) is rejected line by line.

## How to run (offline, no key)

```bash
cd backend
```

```bash
uv run site-foresight run
```

```bash
uv run site-foresight explain --room 204
```

The door brief: start `uv run amber-site serve` and open http://127.0.0.1:8000/room/204. The 3-minute script is in
[DEMO_SCRIPT.md](DEMO_SCRIPT.md). The tests: `uv run pytest -q tests/test_foresight_gate.py
tests/test_foresight_extraction.py tests/test_foresight_model.py tests/test_foresight_e2e.py
tests/test_foresight_final_fixes.py` (114 pass). The whole suite with `AMBER_LLM_MODE=replay`: 561 passed, 2 skipped
(2026-12-17, after the final-review fixes, DECISIONS D25, D26 and D27). D27 fixed a simulator bug; the model was retrained
and the evaluation re-run on the fixed code (2026-12-17), and every figure here is from that run.

## Live smoke test (needs your key, a few cents)

```bash
cd backend && OPENAI_API_KEY=sk-... uv run python tools/site_foresight_live_smoke.py
```

On Windows PowerShell: `$env:OPENAI_API_KEY='sk-...'; uv run python tools/site_foresight_live_smoke.py`. Exit 0
means pass. The cloud session got HTTP 401 (its key was invalid).

**Run on your machine on 2026-12-17, model `gpt-6.1-terra`: PASS, exit 0**, for the one-call run and `--all`
(3 calls).
- **Accepted (as suggestions):**
  - `covers(T-302-RAF,T-302-DAT)` (raised floor covers data cabling).
  - `covers(T-101-TIL,T-101-SCR)` and `depends_on(T-101-WPF,T-101-TIL)`. Both match links the rules already know.
- **Rejected:** three copies of the tiling/screed link for rooms 202–204. The quote is real, but its paragraph names
  only Room 101.
- **Not tested live:** the model invented no quote, so that rejection is tested offline only.

The first live run **failed** (3 of 3 runs). The model said `depends_on(T-302-DAT,T-302-RAF)` instead, which is true,
and once a person confirmed it, **Room 302 went CLEAR with the cabling 60% done**. That was a real gate bug: a plain
schedule predecessor could do the same. It is fixed (DECISIONS D24, EVALUATION §6–7, with regression tests). The smoke
test now also checks that Room 302 is never CLEAR with every live link confirmed (it is HOLD). The prompt now asks for
`covers` when one thing is laid over another.

## Limitations

These are in full in EVALUATION.md §8:
- The data is synthetic, so the sim-to-real gap is unmeasured.
- The cost rates are placeholders.
- Expedite is unexercised in the evaluation.
- Mid-range probabilities are low.
- Finish dates are only slightly better than the plan (about a sixth of a day).
- About a quarter of flags are false alarms.
- Cure waits are gated but not forecast.
- The trade library is small, so the raised floor and data cabling are unknown trades.
- An open RFI does not suspend a verification.
- Days are calendar days.

## What you must check before presenting

1. **The live smoke test passed on 2026-12-17** (above). If it fails on the day, say live extraction is optional:
   the demo runs on recorded fixtures by design.
2. **Look at the placeholder rates** in `backend/src/amber_site/foresight/rules/action_costs.yaml` and
   `reversal_costs.yaml`. If you change them, re-run `site-foresight run`, and know that EVALUATION.md was measured
   with the current ones.
3. **Run `uv run site-foresight reset` then `run` once before the talk**, so the output matches the demo script and no
   rehearsal confirmation or verification is left recorded. The first run on a new machine builds the environment.
4. **Be ready for "Room 204 doesn't need a model"** (the panel's judge said it). The answer is in DEMO_SCRIPT (1:20) and
   LEARN: on held-out rooms where the plan already shows the conflict, the planner cost ₹1.29 lakh against ₹1.66 lakh
   for acting every time. Don't claim the model predicts finish dates better: it doesn't.
5. Skim [REVIEW.md](REVIEW.md) (the panel's findings and fixes) and [DECISIONS.md](DECISIONS.md) D18–D23, so nothing
   in them surprises you in Q&A.
