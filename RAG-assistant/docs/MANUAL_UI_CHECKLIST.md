# Manual UI verification (PRD §11)

## Run 1 — Phase 6, 2026-10-10

Setup: `streamlit run app.py` (`.streamlit/config.toml`: address 127.0.0.1, headless, no usage stats, file watcher off), product v0.1.0 (pre-freeze), profile `default` (llama3.1:8b), LettuceDetect on CPU. Driven through the Claude desktop in-app browser. Documents: the 4 test fixture files (PDF, MD, TXT, PY), attached to Streamlit's file input via a JS `DataTransfer` because the automated browser cannot open a native file picker. The upload itself went through the app's normal uploader and the **Save uploaded files** path.

| Item | Result | Evidence |
|---|---|---|
| App starts at http://127.0.0.1:8501 with no errors in the console | **Pass (after fix)** | First start: Streamlit's file watcher forced `transformers` lazy imports and logged tracebacks. Fixed with `server.fileWatcherType = "none"`. Later starts: `preview_logs --level error` → "No server errors found". |
| With Ollama stopped: friendly message, no stack trace | **Pass** | With the user's approval, both Ollama processes were stopped (`/api/tags` unreachable). The sidebar showed "Not reachable at http://127.0.0.1:11434". The main area showed and, after asking a question, again showed "Ollama isn't running. Start it (open the Ollama app or run `ollama serve`) and retry." No `stException` element and no traceback text. Ollama was restarted afterwards (`ollama app.exe`) and is reachable, with models present. |
| Upload 1 PDF, 1 MD, 1 TXT, 1 `.py` → Index → report lists all 4, chunk count shown | **Pass** | "Saved: manual.pdf, install.md, notes.txt, app.py"; "Ingest report: 4 files, 10 chunks"; sidebar "Files: 4 · Chunks: 10". |
| Uploading `.exe` → clear rejection | **Pass** | Streamlit uploader: "Error: application/octet-stream files are not allowed." The server-side `sanitize_filename` also rejects it (unit-tested). |
| Answerable question → draft streams, then checked answer with `[S#]` and ✅/🔁/⚠️; sources show filename + page/lines + excerpt + cited ✓ | **Pass** | A DOM observer recorded 51 incremental updates of "Draft — checking against sources…". Final: "Foo CLI requires Python 3.11 or newer on Windows [S1]. ✅ …"; "[S1] install.md · lines 5–11 · score 0.89 · cited ✓"; the PDF question showed "[S1] manual.pdf · page 2 · … · cited ✓". |
| Each excerpt is found verbatim in the "show full chunk" text | **Pass** | JS check: `<pre>` full-chunk text `includes(excerpt)` → true. |
| "Why this verdict?" shows C1, C2, C3 per sentence | **Pass** | Dataframe with verdict / C1 / C2 / C3 / corrected / reasons columns (columns reordered after the first look, so C3 is no longer off-screen). |
| Unanswerable question → sentinel or pre-gate not-found, no invented content | **Pass** | "What is the monthly price of the Foo CLI enterprise support plan?" → "I could not find the answer in the provided documents." with no other text. |
| Change chunk size → "Reindex required"; Reindex → status updates | **Pass** | 800→400: "Reindex required (chunk settings changed)", "Stale: yes — splitter settings changed…"; Reindex → "Chunks: 11", "Stale: no". Set back to 800 and reindexed → 10 chunks. |
| Restart → index loads from disk without re-embedding (log "loaded index") | **Pass** | Log after restart: `INFO rag_assistant.app: loaded index from …\data\index (built 2026-10-10T17:37:48…)`, with no "built index" line. |
| Timings caption visible | **Pass** | "Timings: embed 1052 ms · search 0 ms · TTFT 575 ms · generation 2074 ms · checks 423 ms · total 3550 ms". These are single interactive runs, **not** benchmark results. |
| Keyword app also starts, answers and shows sources | **N/A yet** | Built in Phase 9. |

### Issues found and fixed during this run
1. **Hugging Face network calls at startup (privacy).** The log showed 4 `GET https://huggingface.co/api/models/KRLabsOrg/…` requests. `harden_env()` imported `huggingface_hub` (to check the cache) *before* setting `HF_HUB_OFFLINE`, and the library reads that flag at import time. Fixed by checking the cache via the filesystem and calling `harden_env()` first in `app.py`. After the fix, no `huggingface.co` requests appear in the log. A regression test is added in Phase 7.
2. **Console tracebacks** from Streamlit's file watcher → `fileWatcherType = "none"`.
3. **A sentence failed only against its own cited source** (LettuceDetect call A flagged it, call B didn't) and was shown as "citation corrected 🔁" S1→S1. It is now `unsupported` (conservative), which triggered the strict retry on the next run.
4. **"Note: The answer only partially answers …"** was treated as factual → now `non_factual`.
