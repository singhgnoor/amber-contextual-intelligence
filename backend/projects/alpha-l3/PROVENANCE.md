# How the sample project was made

Everything here is **synthetic** and was written by the team for this hackathon. No client or confidential
data is used, and no real person is recorded.

| File | What it is | How we made it |
|---|---|---|
| `project.yaml`, `zones.json` | One data-hall level (72 × 40 m), 11 rooms with QR marker IDs | Drawn by hand in metres from a typical data-hall layout (white space, spine corridor, electrical/UPS/battery rooms, plant, loading bay) |
| `elements.csv` | 16 pieces of equipment as drawn, with tag, position, model and design ratings | Written by hand. Tags follow common industry patterns (SB, DB, ATS, UPS, CRAH, PDU, CH) |
| `spec_clauses.json` | 7 spec clauses in CSI style with structured requirements | Written by us in our own words. Values (50 kA switchboard rating, 1.2 m working space, 750 kVA UPS) are typical public values for this kind of building |
| `order_lines.csv`, `deliveries.csv`, `schedule.csv` | 18 PO lines, recorded deliveries, 10 schedule tasks | Written by hand with deliberate problems: SB-2 is promised 23 days after task A-310 needs it; PDUs are three lines of one unit each (for the short-delivery case) |
| `captures/*.yaml` | Scripted site walks and calls (roles only, no names) | Written by us. They are both the input for the synthetic-voice audio and the reference transcripts for the eval |
| `captures/audio/` | Synthetic-voice recordings (when generated) | `tools/make_audio.py`: OpenAI text-to-speech, one synthetic voice per role |
| `photos/*.jpg` | 3 nameplates and 1 delivery note | `tools/make_sample_photos.py` renders them; each is marked "SAMPLE RENDER". Real photos of nameplates (no people in frame) can be added to `photos.yaml` |

All vendor, manufacturer and model names carry "(synthetic)" or are invented codes (VLX-, APX-, BL-CR, GW-PDU). They
don't refer to real companies or products.
