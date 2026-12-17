# Site Foresight: the 3-minute live demo

Everything here runs offline (fixture provider, committed model). The live OpenAI call is optional and comes last.

## Before you go on stage (10 minutes, once)

From `backend/`:

```bash
uv run site-foresight reset
uv run site-foresight run
```

Check the output has these four lines (the start of each):

```
101   CLEAR      5/5 known  CLEAR: everything under Floor tiling Room 101 ...
203   HOLD       3/3 known  HOLD — do not screed Room 203 ... no action is needed now ... Re-check by Sun 03 Jan 2027 ...
204   HOLD       4/4 known  HOLD — do not screed Room 204 ... Decide by Wed 16 Dec 2026: expedite the late material ...
302   UNVERIFIED 1/3 known  UNVERIFIED — scan before covering. Dependencies known for 1 of 3 tasks in this room.
```

Then start Amber for the door brief (`AGENTS.md`, "Run it"; macOS / Linux / Git Bash shown):

```bash
export AMBER_LLM_MODE=replay && uv run amber-site seed --reset --captures && uv run amber-site serve
```

`seed --reset` keeps Site Foresight's saved forecast (`var/foresight/`), so the order of these two steps doesn't
matter. If the door on Room 204 has no Options table, it says "No forecast saved yet": run `uv run site-foresight run`
again and reload.

Open `http://127.0.0.1:8000/room/204` on the laptop (or on a phone through the tunnel). Optional: check the live
OpenAI path works with your key (one call, a few cents; see the end).

## The script (≈ 3 minutes)

**0:00 — The line.** "Amber already remembers why things are where they are. Site Foresight looks forward: *Amber
doesn't just tell you what's late. It tells you the last day you can still fix it, what each option costs, and what
doing nothing costs.*"

**0:20 — The problem.** "On site, the expensive mistakes get buried. Conduit has to go in before the floor is screeded
and tiled. Screed over half-finished conduit isn't impossible to fix, it's expensive: cut chases, re-screed, about
₹85,000 and four days, more if tiles go on top. And the screed gang follows the programme, not the state of the room."

**0:45 — Room 204 on the door** (`/room/204`, or show the terminal line). "In this scenario today is 16 December.
Room 204: conduit 60% done, the rest of the material promised for the 21st, screed booked for the 24th. The door says
**HOLD — do not screed Room 204 until the conduit is verified.** And the decision: *decide by today: expedite the
material, about ₹82,000 expected, versus doing nothing, about ₹1.49 lakh and four days.*" Open "Options": "Doing
nothing, meaning the screed gang turns up as programmed, is always on the table. Obeying the door with no other action
means the screed waits about four days: ₹1.55 lakh of standby and delay at these rates. An extra crew doesn't help:
the conduit is waiting for material, not people. And the choice stays the same if our placeholder rates are 50% off
either way."

**1:20 — How it knows.** `uv run site-foresight explain --room 204` (or scroll the report). "This is a trained world
model: given today's state of a task and an action, what happens tomorrow. We roll it forward 300 times per option and
per day: in 95% of the futures where nothing is done, the screed covers unfinished conduit. The five models in the
ensemble agree (90 to 98%)." Point at the consequence chain. If asked "doesn't the plan already show that?": "Yes, here
it does: this room is the easy case. On held-out rooms where the programme already shows the conflict, acting on it
every time cost ₹1.66 lakh on average; following the planner cost ₹1.29 lakh. Knowing there's a problem isn't the same
as knowing what to do about it, and when."

**1:50 — Waiting is sometimes right** (Room 203 line). "It doesn't always shout 'act now'. Room 203 is also behind,
but the screed is three weeks out: the forecast says no action is needed now, and tells you when to look again: *re-check
by 3 January*, early enough that a two-day expedite could still land before the screed."

**2:10 — It never says clear when it doesn't know** (Room 302). "Room 302 has a raised floor and data cabling: our
rule library doesn't know those trades. So it says **UNVERIFIED — scan before covering**: dependencies known for 1 of
3 tasks. A site note says the floor waits for the cabling. A recorded extraction (hand-written for this demo, in exactly
the shape a model returns) proposes that link with a verbatim quote, but it's only a suggestion until a person confirms
it. The language model's only job is to extract; code decides." (Optional: the RFI fixture plants five bad proposals,
an invented quote, an unknown task, a made-up relation, a self-link and a loop, and the validators reject all five.)

```bash
uv run site-foresight confirm-link "covers(T-302-RAF,T-302-DAT)" --role SITE_ENGINEER
uv run site-foresight run
```

"Now we know what's under the floor: HOLD until the cabling is verified. When the engineer verifies it, the gate
lifts. Predict, gate, detect, stop."

**2:40 — Proof.** "We test on synthetic sites the model never saw. On 40 of them it flagged 268 of 275 conflicts
before they happened, with a steady warning of 11 days, at the price of about one false alarm in four. When we apply
its recommendations in the simulator, they cost on average ₹50,000 per decision, against ₹71,000 for doing nothing and
₹72,000 for acting whenever the programme shows a conflict. It predicts finish dates only a little better than the
plan, about a tenth of a day: its value is in the probability and the decision." ([EVALUATION.md](EVALUATION.md) §4, §5, §2.) "All costs are placeholder
rates and all data is synthetic; the roadmap is a real RSSM on real site logs."

## If something fails

| Problem | Do this |
|---|---|
| The browser page doesn't load | Show the terminal: `uv run site-foresight explain --room 204` has the same content |
| `run` is slow | `uv run site-foresight run --rollouts 100` (same story, a little noisier) |
| Numbers differ from this script | Re-run `site-foresight reset` then `run` (a verification or confirmation from a rehearsal is still recorded) |
| The live OpenAI call fails | Say: "live extraction is optional; the demo runs on recorded fixtures by design, so it can't spend money or change its answer". Everything above uses fixtures anyway |
| The model file is refused (another scikit-learn version) | It retrains itself into `backend/var/` automatically (up to about 17 minutes, same seed). Do it before going on stage |

## Optional: the live OpenAI call (before the demo, not on stage)

```bash
OPENAI_API_KEY=sk-... uv run python tools/site_foresight_live_smoke.py
```

Windows PowerShell:

```powershell
$env:OPENAI_API_KEY='sk-...'; uv run python tools/site_foresight_live_smoke.py
```

One call on the site note, through the same validators; prints PASS or FAIL and writes the recorded response (labelled
"recorded from a live OpenAI call on <date>, model <name>") to a temp folder. To make `run` itself call the model:
`AMBER_FORESIGHT_PROVIDER=openai uv run site-foresight run` (3 calls). It was **not** possible to run this in the build
session: the session's key was rejected by OpenAI (HTTP 401), see PROGRESS.md.
