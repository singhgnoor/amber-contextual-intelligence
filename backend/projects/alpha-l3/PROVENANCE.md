# How the sample project was made

Everything here is **synthetic** and was written by the team for this hackathon. No client or confidential
data is used, and no real person is recorded.

| File | What it is | How we made it |
|---|---|---|
| `project.yaml`, `zones.json` | One data-hall level (72 × 40 m), 11 rooms with QR marker IDs | Drawn by hand in metres from a typical data-hall layout (white space, spine corridor, electrical/UPS/battery rooms, plant, loading bay) |
| `elements.csv` | 16 pieces of equipment as drawn, with tag, position, model and design ratings | Written by hand. Tags follow common industry patterns (SB, DB, ATS, UPS, CRAH, PDU, CH) |
| `docs/specs/*.md` | 7 spec sections in CSI MasterFormat layout (SECTION / PART / article / lettered paragraphs), 51 clauses | Written by us in our own words. The measurable clauses (50 kA switchboard rating, 22 kA panelboards, 1.2 m working space, 750 kVA UPS, 1400 kW chillers, 150 kW CRAH) use typical public values for this kind of building; the clauses around them are general, non-measurable text so search has realistic neighbours |
| `spec_rules.json` | The measurable rule in each clause (attribute, op, value, unit, verbatim quote) | Produced by `amber-site extract-rules` (LLM extraction); every rule is re-checked against its clause text by code when the project is loaded. The committed version was carried over by hand from the first sample and is marked `"method": "hand-authored"` until extraction is re-run with a key |
| `order_lines.csv`, `deliveries.csv`, `schedule.csv` | 18 PO lines, recorded deliveries, 11 schedule tasks | Written by hand with deliberate problems: SB-2 is promised 23 days after task A-310 needs it; PDUs are three lines of one unit each (for the short-delivery case) |
| `schedule.csv` task A-315 | Riser fire-stopping and sprinkler valve set in Spine Corridor 303, 27 Jan to 6 Feb 2027 | Added by hand on Nov 30 so the DB-3C move (capture 01) runs into work already planned at the riser door: the same days A-312 sets DB-3C. It's the demo case for `MOVE_TARGET_CONFLICT` |
| `stock.csv` | The site store (Loading Bay 308): conduit and tray offcuts, two spare 63 A isolators, cable glands | Written by hand. Free stock that isn't tied to an order line, so the inventory ledger can say "take it from the store" or "we don't have it" |
| `wall_records.csv`, `hidden_services.csv` | Close-ups of four rooms' walls before boarding (304, 305, 301, 303) and the six pipes and conduits they found, with paths in plan metres and heights | Written by hand on Dec 1 for the "what is behind this wall" feature. The water feed in the 304/305 partition at 1.1 m is the demo case for a drill check that says **stop**; the Battery Room, Mechanical Plant and Data Hall B are deliberately unrecorded so the check can say **unknown** |
| `routing.yaml` | Who each raise goes to: role labels mapped to synthetic role mailboxes (`*@alpha-l3.example.com`) | Written by hand. Roles only, no names; `example.com` is reserved for examples |
| `captures/*.yaml` | Scripted site walks and calls (roles only, no names) | Written by us. They are both the input for the synthetic-voice audio and the reference transcripts for the eval |
| `captures/audio/` | Synthetic-voice recordings (when generated) | `tools/make_audio.py`: OpenAI text-to-speech, one synthetic voice per role |
| `photos/*.jpg` | 5 nameplates and 1 delivery note. `np-db3c-correct` and `np-crah-blurred` are used only by the site eval (`eval/site_cases.yaml`) and aren't in `photos.yaml`, so the demo seed doesn't load them | `tools/make_sample_photos.py` renders them (missing ones only, unless `--force`, so existing files never change); each is marked "SAMPLE RENDER" and carries no metadata (so the intake's metadata stripping leaves them byte for byte the same, and the recorded responses still match). Real photos of nameplates (no people in frame) can be added to `photos.yaml`; their GPS and device data is removed at intake |

| `cameras.yaml`, `scenes.yaml` | Three fixed cameras (Spine Corridor 303 as a keep-clear egress route, Electrical Room 304, Loading Bay 308) and the seven scripted keyframes of the site watch demo | Written by hand on Dec 6. Stream sources point at environment variables, so no camera URL is stored |
| `cameras.yaml` CAM-L3-305, CAM-L3-306 | Two more fixed cameras (UPS Room, Battery Room) used by the site watch eval | Added by hand on Dec 6 |
| `../../eval/watch_frames/*.png` | 30 synthetic CCTV stills for the site watch eval | `tools/make_watch_eval.py` renders flat drawings with a CCTV look (blur, noise, vignette), each marked "SAMPLE RENDER"; people are plain silhouettes |
| `cctv/*.png`, `cctv/*.mp4` | Synthetic CCTV keyframes and one 4-minute clip per camera | `tools/make_cctv_demo.py` renders flat drawings with Pillow, each marked "SAMPLE RENDER" with an on-screen camera/time stamp; people are plain silhouettes with no features. Nobody was filmed |

All vendor, manufacturer and model names carry "(synthetic)" or are invented codes (VLX-, APX-, BL-CR, GW-PDU). They
don't refer to real companies or products.
