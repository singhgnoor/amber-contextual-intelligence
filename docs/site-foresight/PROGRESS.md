# Site Foresight: progress and handoff

Branch: `site-foresight`, created from `main` at 1bb9e32. `main` is never touched.

## Start-of-session checks (2026-12-16)
- `main` = 1bb9e32 (remote default branch). Round2 branch read: its two docs commits (R1–R4 plan, the world-models
  note in `guide/round-2-guide.txt`) are the motivation for this feature; nothing of it is code.
- OpenAI check: `api.openai.com` was first blocked by this cloud session's network policy; the host was added to the
  environment's allow-list. The call then reached OpenAI and was refused: **HTTP 401 `invalid_api_key`** for the
  `OPENAI_API_KEY` set in this session (the key value was never printed). So no live call could be made here: every
  fixture in this build is hand-authored and labelled as such, and the live smoke test is left for Gurnoor to run
  locally with a working key (`docs/site-foresight/DEMO_SCRIPT.md`).

## Plan (build order)
1. rules + graph + coverage + gate (safety core), with tests
2. extraction (providers, fixtures, validators), with tests
3. simulator + features + model + train, with metrics
4. rollout + planner + report, with tests
5. demo site + CLI + door brief + API, with an end-to-end test
6. evaluation + EVALUATION.md
7. docs
8. panel review → fixes → re-test → clean-environment check

## Status (updated during session 1)
Done and committed on `site-foresight` (pushed to origin):
- Engine: rules, graph + coverage, gate, extraction (fixture + OpenAI providers, validators, key scrubbing), simulator,
  features, model (trained, committed under `backend/src/amber_site/foresight/models/`), rollouts, planner, report,
  engine, CLI (`site-foresight train|run|explain|confirm-link|verify-task|evaluate|reset`).
- Demo site `backend/demo/site_foresight/` with hand-authored fixtures (one deliberately bad).
- Door brief + API: `/room/{room}` card, `/foresight/room/{room}`, `GET /api/foresight/rooms/{room}`.
- Tests: `backend/tests/test_foresight_*.py` (offline). Existing suite: 500 passed, 2 skipped (expected skips) with the
  Foresight tests included, after one fix (no TestClient lifespan in the Foresight API test).
- Docs: README, ARCHITECTURE, DECISIONS, LEARN, DEMO_SCRIPT.
- Live smoke script `backend/tools/site_foresight_live_smoke.py`: run here, FAIL with HTTP 401 (`Incorrect API key
  provided`, key hidden by the scrubber). Recorded in EVALUATION.md.

In progress: the full evaluation (`site-foresight evaluate`, ~40 min) → `docs/site-foresight/results/evaluation.json`;
the 5-reviewer panel review → REVIEW.md.

Next: EVALUATION.md from the results; panel fixes; full re-test; clean-environment check; SUMMARY.md.

## How to resume
`git checkout site-foresight && git pull`. Run `cd backend && uv run pytest -q tests/test_foresight_*.py`. If
`docs/site-foresight/results/evaluation.json` is missing, run `uv run site-foresight evaluate` (about 40 minutes).
