# Site watch: fixed CCTV cameras, read against the records

Amber knows every PO, delivery, schedule line and decision, but nobody watches the site's cameras against them. Site
watch does. It turns several fixed CCTV streams into a few readings a minute, checks each reading against what the
records say should be in that room that day, and raises what doesn't fit, citing the keyframe and the record.

```
 CCTV streams (RTSP / file)      edge worker (site_watch.py)                    backend (scene.py, pipeline.py)
 ─────────────────────────       ─────────────────────────────────────          ─────────────────────────────────────────
 CAM-L3-303 ─┐                   ffmpeg → 960x540 frames at 2 fps               read_scene: one vision call per keyframe
 CAM-L3-304 ─┼─ one thread each ─► KeyframeGate: scene changed and settled? ─► into a closed schema (objects + placement,
 CAM-L3-308 ─┘                     sharpest settled frame; else heartbeat;     printed tags verbatim, activities,
                                   hourly spend cap                            conditions, a head count)
                                 → PNG keyframe → POST /scene-frames          check_scene: scene memory + records → flags
```

## What it catches

All checks are plain Python over the model's reading. Every warning except smoke, fire and water needs a **second
keyframe** that shows the same thing (two independent readings, minutes apart): the model's own confidence is never
used.

| Seen on camera | Checked against | Flag (raised to) |
|---|---|---|
| A printed tag (`DB-3C`) on a unit installed where the drawing puts it | A move decision that sends it elsewhere (`installs.open_move`) | `INSTALLED_AGAINST_DECISION`: critical once the move is approved, warning while it waits (MEP coordinator) |
| A printed tag in a room that is not its room | The drawing, or the move decision | `CAMERA_ITEM_IN_WRONG_ROOM` (site manager) |
| Drilling or cutting | The room's wall records: live services recorded before boarding (`wall_records`, `hidden_services`) | `CAMERA_DRILLING_NEAR_SERVICES`, at once (site manager, cc MEP coordinator) |
| An object left in the walkway or a doorway of a keep-clear route | How long it has stayed (`dwell_seconds` in `cameras.yaml`) | `CAMERA_POSSIBLE_OBSTRUCTION` (site manager) |
| Work (installing, cable, drilling, hot work, moving material) | The schedule: a task in that room on that day | `CAMERA_UNSCHEDULED_WORK`: info, or a warning for hot work (planner) |
| A delivery being unloaded | Open order lines due within ±7 days | A note naming them, or `CAMERA_UNEXPECTED_DELIVERY` (procurement lead). Nothing is marked received: the delivery-note photo does that |
| Smoke, fire, water leaking | (nothing: raised on the first keyframe, marked unconfirmed) | `CAMERA_SAFETY_CONDITION`, critical (site manager) |
| An unguarded opening | (nothing: needs a second keyframe like any warning) | `CAMERA_SAFETY_CONDITION`, warning (site manager) |

What fits the records is evidence too: a tag seen where it belongs, or work that matches a scheduled task, is linked
to the element or task (`seen_by_camera`, `consistent_with`), so `ask_why` and the room brief can show it.

## What it never does

- **Identify anyone.** The model is told to count people and describe nobody. The schema has no field for a
  person's appearance, and no licence plates are read. (Plate reading was removed from the older camera pilot for the
  same reason.)
- **Guess.** An unreadable keyframe changes nothing and needs a person. A thing the latest keyframe doesn't show is
  `not_seen`, never "gone". A camera whose keyframes no model could read reports `not_read`, not "all clear". A printed
  tag that matches no drawn element is noted, not matched by similarity.
- **Change the records.** Scene memory (`scene_items`) is evidence. Design, stock and delivery records change only
  through the existing captures and approvals.
- **Flood the outbox.** A condition that persists raises one flag per episode (`dedupe_key` = code + camera + item
  + the keyframe that started the episode), however many keyframes show it.
- **Store or send video.** Only keyframes leave the edge, and only keyframes are stored, like photos.

**Keyframes are stored and served like photos** (`/api/captures/{id}/media`), and the API has no login in this
hackathon build. On a real camera feed that means stills of real people on an open endpoint. Use the synthetic clips
for demos. A real deployment needs the access control in REPORT §10.1, plus blurring or retention limits on stored
keyframes.

## Does it work? The eval

[`eval/watch_cases.yaml`](../backend/eval/watch_cases.yaml) holds 17 labelled keyframe sequences: 30 synthetic CCTV
stills from five cameras, rendered by [`tools/make_watch_eval.py`](../backend/tools/make_watch_eval.py) with a CCTV look
(blur, noise, vignette, muted colour, timestamp). [`eval/watch_eval.py`](../backend/eval/watch_eval.py) runs each case
on a fresh database, through the real pipeline, and scores what the site manager would be told. Expected outcomes come
from the records, never from a model. Every check has a positive case, and 9 cases are **traps**: a good camera agent
stays quiet on them.

| Metric | Live run 1 | Live run 2 (recorded) |
|---|---|---|
| Cases fully correct | 17 / 17 | 17 / 17 |
| Flag recall (warnings that should fire) | 1.00 | 1.00 |
| False alarms / traps quiet | 0 / 9 of 9 | 0 / 9 of 9 |
| Severity right (warning vs critical) | 1.00 | 1.00 |
| Perception recall (tags, activities, conditions) | 1.00 | 1.00 |
| Head count exact | 1.00 | 1.00 |
| Unreadable frame handed to a person | 1.00 | 1.00 |
| Confidently wrong | 0 | 0 |
| Cost per keyframe / median latency | $0.0026 / 4.4 s | $0.0027 / 5.1 s |

Results: [run 1](../backend/eval/results/20261206-131618-watch.md),
[run 2](../backend/eval/results/20261206-131905-watch.md), and the same suite replayed offline from the recordings
([offline](../backend/eval/results/20261206-132305-watch.md)): `uv run python eval/run_eval.py --suite watch`.

**What the first live run caught.** Before these two runs, a run scored 16/17. Trap W05 (cartons stacked against the
corridor wall) raised a false obstruction: the model's caption was right ("on the right side of a corridor"), but our
definition of `walkway` ("the floor of a passage") covered the whole corridor floor. It now means the clear path
inside the marked lines, and `against_wall` means pushed to the side. Planning the cases also caught a rule bug: a crate
stencilled SB-2 waiting in the loading bay would have been flagged as "SB-2 in the wrong room". Only an *installed*
unit in the wrong room is flagged now (W13 vs W14).

**What the eval does not show.** These are clean synthetic renders with large, legible tags. Real CCTV has glare, night,
occlusion and tags too small to read from a ceiling camera. Each case is one scene type, so it measures the checks
end to end, not detection accuracy at scale.

## Cost and speed

The gate decides what the model reads, so cost depends on how much happens, not on hours of video. In the eval a keyframe costs about
$0.0027 and takes about 5 s to read. On the demo
clips (4 minutes each at 2 fps), the worker looks at 480 frames per camera at about 100 frames a second on a laptop
CPU and sends 3 keyframes: the baseline, the change and one heartbeat. A quiet camera costs one reading per
`heartbeat_seconds`. `max_keyframes_per_hour` caps a busy camera. Each keyframe is one structured vision call to the
configured vision model, logged in `model_calls` like every other call (`amber-site report`).

## Run it

Cameras are listed per project in [`backend/projects/alpha-l3/cameras.yaml`](../backend/projects/alpha-l3/cameras.yaml):
the room each one covers, whether it is a keep-clear route, `dwell_seconds`, `heartbeat_seconds` and the hourly cap.
Stream URLs stay out of Git (`source: env:AMBER_CAM_303_URL`).

**Scripted demo (no camera needed).** Seven synthetic keyframes from three cameras, in story order
([`scenes.yaml`](../backend/projects/alpha-l3/scenes.yaml)): a pallet left in the egress corridor, DB-3C installed at
its old spot while someone drills over the recorded water feed, and a delivery at the loading bay.

```bash
uv run --directory backend amber-site seed --reset --captures --scenes
uv run --directory backend amber-site serve
curl "http://127.0.0.1:8000/api/projects/alpha-l3/site-activity"     # or MCP get_site_activity
```

The seven readings were recorded live with `gpt-6.1-terra` on Dec 6 (`backend/replay/`), so this runs offline with
no key. Expect, in order: nothing, nothing, `CAMERA_POSSIBLE_OBSTRUCTION` (303), `CAMERA_DRILLING_NEAR_SERVICES` then
`INSTALLED_AGAINST_DECISION` (304), nothing, nothing (308). The loading bay raises nothing: the model describes "a
forklift holding a crate beside a delivery truck" as objects and reports no unloading activity, so the delivery check
doesn't run (see Limits). A keyframe with no recorded reading comes back `not_read`: stored, nothing guessed, raised as
`NOT_READ`.

**Live streams or clips through the edge worker.** Set the same random `AMBER_CAMERA_TOKEN` on the backend and the
worker, start `serve`, then:

```bash
cd backend
uv run amber-site watch --source CAM-L3-303=projects/alpha-l3/cctv/cam-l3-303.mp4 \
                        --source CAM-L3-304=projects/alpha-l3/cctv/cam-l3-304.mp4 --realtime
AMBER_CAM_303_URL=rtsp://user:pass@10.0.0.5/stream1 uv run amber-site watch     # every camera with a source
```

`amber-site watch` always needs a live model key (`AMBER_LLM_MODE=openai`) to read what it sends. Frames decoded from
a clip don't match the recorded keyframes byte for byte, so replay has nothing for them, and they come back `not_read`.
The worker needs only the bundled ffmpeg and numpy (no OpenCV). It reconnects to a dropped live stream, keeps network
retries off the frame loop, and logs each keyframe's reason, clip time and the flags it produced.

## Where it lives

| Part | File |
|---|---|
| Edge worker: ffmpeg reader, `KeyframeGate`, PNG, sender, `amber-site watch` | [site_watch.py](../backend/src/amber_site/site_watch.py) |
| Schema, prompt, scene memory, the checks | [scene.py](../backend/src/amber_site/scene.py) |
| Pipeline nodes `read_scene` → `check_scene` → `score` → `persist` | [pipeline.py](../backend/src/amber_site/pipeline.py) |
| `ingest_scene_frame`, `site_activity`, `seed_demo_scenes` | [services.py](../backend/src/amber_site/services.py) |
| `POST /api/projects/{id}/scene-frames` (camera token), `GET /api/projects/{id}/site-activity`, MCP `get_site_activity` | [api.py](../backend/src/amber_site/api.py), [mcp_server.py](../backend/src/amber_site/mcp_server.py) |
| Synthetic footage | [tools/make_cctv_demo.py](../backend/tools/make_cctv_demo.py) → `backend/projects/alpha-l3/cctv/` |
| Tests (offline, scripted readings) | [test_site_watch.py](../backend/tests/test_site_watch.py) |

## Limits

- **What the first live run taught us.** On the first recording the model listed the corridor's doors as objects
  "in the doorway", which raised a false obstruction warning. Doors, signs and lights are now `fixture`, which the
  keep-clear check ignores. A drill drawn with white dust read as "sparks / welding", so the render was redrawn. A
  forklift lifting a crate off a truck is reported as objects, not as unloading: activities in single stills are
  under-reported, and an object rule (a truck plus a forklift in a loading bay) would be more reliable than the
  activity label.
- Synthetic footage only. The rendered scenes are flat drawings. Real CCTV is harder: glare, night, and tags too
  small to read from a ceiling camera. Tags are matched only when read exactly, so a far camera mostly contributes
  objects and activities, not tags.
- Objects are remembered by category and placement ("material in the walkway"), not tracked individually. Two
  different pallets left one after the other in the same walkway count as one episode.
- The schedule check is per room and day. It can't tell which trade is working, or whether that trade belongs to
  the task.
- One reading per keyframe. Temporal agreement (a second keyframe) stands in for a second reading. A model that
  misreads the same thing the same way twice is not caught.
