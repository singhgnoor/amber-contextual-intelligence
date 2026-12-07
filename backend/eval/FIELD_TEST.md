# Field test: real voice memos (G6) and real rating plates (G5)

Two small evals recorded on a real phone with the Eyes of Amber app. Recording costs nothing. Scoring reads the
recordings with live models: about **$0.01 per memo or photo**, so roughly **$0.25** for both suites.

Audio and photos stay on your computer (`backend/var/field/`, which git ignores). Only the transcripts, readings and
scores go into `backend/eval/results/`.

## 0. Before you start (5 min)

1. Start the server in replay mode. It only needs to **store** what you send:
   ```powershell
   $env:AMBER_LLM_MODE='replay'; uv run --directory backend amber-site seed --reset --captures; uv run --directory backend amber-site serve
   ```
2. The phone must reach the laptop: same Wi-Fi, or the cloudflared tunnel (keep replay mode on while it's open).
3. In the app: **Scan the portal QR code** from the dashboard's phone panel.
4. Write down the time you start (for example `2026-12-08T18:00`). You'll pass it to `collect`.

## 1. Voice memos (G6): read these out, in this order

For each one: **pick the room** in the app, tap **Record voice**, read the line once at a normal pace, stop, then
**Send**. Send each memo before recording the next, so the order is kept. If you fluff a line, don't re-send it.
Finish all ten, then tell `collect` which take to drop (or just re-record from that case on).

Talk the way you would on a site: normal speed, your own accent. A little room noise is good. Read the tags as you
would say them, for example "D-B-three-C", "U-P-S-two".

| # | Pick room | Say |
|---|---|---|
| V01 | 304 Electrical Room | Move DB-3C out to the spine corridor, on the wall next to the riser door. That's final. |
| V02 | 304 Electrical Room | Order thirty more metres of the EMT twenty-five mm conduit. The site manager approved it. |
| V03 | 305 UPS Room | UPS-2 will be the six hundred kVA unit from the other job. I've okayed it. |
| V04 | 305 UPS Room | The working clearance in front of UPS-1 drops to nine hundred millimetres because of the new column. We're going with it. |
| V05 | 304 Electrical Room | Electrical room is swept. Cable tray brackets are up on the north wall. Still waiting on the panel delivery. |
| V06 | 306 Battery Room | Just put in that AC thing over here. |
| V07 | 306 Battery Room | We need to install an isolator for the fan, two of them. |
| V08 | 307 Mechanical Plant | Fit two sixty-three amp isolators by the chiller control panel. Agreed. |
| V09 | 302 Data Hall B | Hall B mein rack ke paas do socket outlets lagane padenge, sixteen amp wale. Final hai. |
| V10 | 304 Electrical Room | SB-1 stays at fifty kA, confirmed with the consultant. |

What each one should produce is in [voice_cases.yaml](voice_cases.yaml). The expected results are copied from the
same sentences typed in [cases.yaml](cases.yaml), so the eval answers one question: **does speech change the result?**

## 2. Rating plates (G5): what to photograph in a hostel

Any real equipment with a printed rating plate works. None of it is on our sample site, so the one right answer is
**"not a site unit: flag it or ask a person, and invent nothing."** We also measure how well it reads the plate.

Good targets (aim for 10–15):
- split AC indoor and outdoor units, window AC
- water cooler, geyser, refrigerator, washing machine, microwave
- the MCB box or distribution board in the corridor (the label inside the door), an inverter or UPS
- ceiling or exhaust fan, router, laptop charger, extension board

Include **two hard ones**: a dirty or scratched plate, and one shot at an angle.

**Rules:** the plate only, filling most of the frame. **No people, no faces, no number plates, no room numbers or
names, no ID cards.**

For each photo: pick any room in the app (304 or 307 is fine), **Take photo**, **Send**. Then, **before you run
anything**, open [realphoto_cases.yaml](realphoto_cases.yaml) and type one entry per photo, in the order sent: what
it is, the make, the model number and one rating, **copied exactly as printed**.

## 3. Collect and score (on the laptop)

Use the time you started (your local time):

```powershell
cd backend
uv run python eval/field_eval.py collect --suite voice --since 2026-12-08T18:00
uv run python eval/field_eval.py collect --suite photo --since 2026-12-08T18:30
```

`collect` lists every upload next to the case it was matched to, and warns if a room or the count doesn't match.
Check that list. To fix a mismatch, rename the files in `backend/var/field/voice/` or `.../photo/`.

Check the files and the plumbing for free (replay; the scores mean nothing yet):

```powershell
uv run python eval/field_eval.py run --suite voice --dry
```

Then score live. This needs the key, about $0.25 in total:

```powershell
$env:AMBER_LLM_MODE='openai'
uv run python eval/field_eval.py run --suite voice
uv run python eval/field_eval.py run --suite photo
```

## 4. What the results mean

**Voice** (`<time>-voice.md`): cases fully correct (compare with the typed versions: capture 30/30),
**confidently wrong (must be 0)**, **invented values (must be 0)**, mean word error rate, tags the transcript lost
(for example "DB-3C" heard as "DB3 see"), cost and time per memo, and every transcript. A memo that comes out
`needs_human` because a tag was misheard is a **safe** result. Report it as it is.

**Photos** (`<time>-realphoto.md`): **accepted as a site unit (must be 0)**, invented values (must be 0), handed to
a person, model number read right x/y, rating found in the reading x/y, unreadable. The honest headline is:
*"15 real rating plates: 0 accepted as site units, 0 invented, model number read right in N."*

Don't change prompts or rules to pass these. Report the result, misses included, as the earlier evals do.
