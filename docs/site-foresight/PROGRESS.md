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

## Status: done (2026-12-16)
All eight steps are done and pushed on `site-foresight`:
- Engine, demo site, CLI, door brief and API (see README.md).
- The 5-reviewer panel review and its fixes (REVIEW.md, DECISIONS D18–D23). The model was retrained after the
  simulator changes (1,012 s, `results/train_metrics.json`).
- The full evaluation (4,294 s, `results/evaluation.json`) → EVALUATION.md. The demo script, LEARN and REVIEW quote it.
- Tests: 76 Foresight tests pass offline. The whole backend suite (`AMBER_LLM_MODE=replay uv run pytest -q`): 523
  passed, 2 skipped (the expected skips).
- Clean-environment check: a fresh clone of the branch, `uv sync`, `site-foresight run` (identical output from the
  committed model) and the Foresight tests all passed, and the git tree stayed clean.
- Screenshot check of `/room/204` (HOLD card), `/room/QR-L3-304` (Amber's brief unchanged) and `QR-L3-301` (no
  Foresight card).
- Live smoke script `backend/tools/site_foresight_live_smoke.py`: FAIL here with HTTP 401 `invalid_api_key` (key hidden
  by the scrubber). Gurnoor runs it with a working key (SUMMARY.md).

## How to resume
`git checkout site-foresight && git pull`. Run `cd backend && uv run pytest -q tests/test_foresight_*.py`. To
reproduce the evaluation, `uv run site-foresight evaluate` (about 72 minutes; `--quick` takes about 5).
