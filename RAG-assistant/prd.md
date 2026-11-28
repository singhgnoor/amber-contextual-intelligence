# PRD — Local RAG Documentation Assistant

**Version:** 2.0 · **Date:** 2026-10-10 · **Owner:** project author
**Audience:** an implementing AI coding agent (and human reviewers).
**Stack (fixed):** Python 3.12 · LangChain · Ollama (local Llama 3.1 8B) · FAISS · LettuceDetect · Streamlit.

**What changed from v1.0:**
- The grounding checks are now mandatory and compare each answer against **both** the cited text and all retrieved chunks, using LettuceDetect.
- The keyword-search assistant is a **separate product built after** the main one.
- Evaluation is an **independent, blind, multi-judge** procedure.

---

## 0. Instructions to the implementing agent (read first)

These rules override any convenience shortcut.

1. **Work in phases (Section 10) in the order given.** Each phase ends with a **gate**: run the listed commands and make sure every test passes before you start the next phase. If a gate fails, fix it. If you can't, stop and report the exact error output.
2. **Never fabricate results.** Every number in any README, report, table or UI text (accuracy, hallucination rate, "% reduction", latency, recall) **must come from a file your scripts generated** under `results/`. If a measurement hasn't been run, write `NOT YET MEASURED`. Don't write placeholder numbers that look like real results.
3. **The headline claims are hypotheses, not facts.** The project description mentions "reducing hallucinations by 40% compared to keyword search" and "sub-2-second inference latency". Treat both as **targets to test**. The final report states whatever was actually measured, even if it misses the target, and says which metric, dataset size and hardware it applies to.
4. **No cloud services, no authentication, no unrelated features.** No OpenAI, Anthropic, Cohere, Pinecone, LangSmith or hosted APIs, including as evaluation judges. No login system. No telemetry.
5. **Make changes incrementally.** Keep each step small and run the relevant tests after each one. Don't write the whole codebase and then test.
6. **Tests must run without Ollama or model downloads.** Unit tests use fake or deterministic embeddings, a fake chat model and a stub hallucination detector. Tests that need real models are marked `@pytest.mark.integration` and are **skipped automatically** (not failed) when the model or service is unavailable.
7. **When an external library's API differs from this document,** follow the installed library's documentation, keep the requirement's intent, and note the difference in `docs/DECISIONS.md`.
8. **Ask the user** before adding dependencies outside Section 4, and before downloading any model not listed in Section 4.3.
9. **Build order is fixed:** (1) the main product, frozen; (2) the keyword-search assistant; (3) the independent evaluation. Don't change the frozen product after you've seen test-split results. If a bug forces a change, record it in `docs/DECISIONS.md`, bump the product version, and re-run the **whole** evaluation.
10. **No component of the product may be used as an evaluation judge.** LettuceDetect is part of the product, so it **must not** be used to score hallucinations in the evaluation (that would be circular).

---

## 1. Problem & goals

Users want to ask natural-language questions about their own documentation (PDF, TXT, Markdown, source code) **without sending any document content off their machine**, and get answers that are **grounded in and traceable to** the documents.

### Goals
| ID | Goal | How it's verified |
|---|---|---|
| G1 | Privacy-first: all inference and embedding run locally. | Network-guard test (§7.7), `docs/NETWORK.md` |
| G2 | Answers use only the retrieved context, with citations that really support each sentence. | Citation and grounding-check tests, eval citation metrics |
| G3 | Explicit abstention when the documents don't support an answer. | Unanswerable-question eval set |
| G4 | Lower hallucination than a separate keyword-search assistant. | Independent blind evaluation (§8), measured, not assumed |
| G5 | Interactive Streamlit UI with real-time source attribution. | UI tests and manual checklist |
| G6 | Low latency on the user's consumer hardware. | Latency benchmark (§9), measured |

### Non-goals
Cloud deployment, multi-user accounts or authentication, chat-history persistence across sessions, web crawling, OCR of scanned PDFs (detect and warn only), fine-tuning, agents or tool use, document editing.

---

## 2. Reference hardware and current environment (as of 2026-10-10)

| Item | Value |
|---|---|
| OS | Windows 11 Home (10.0.26200) |
| GPU | NVIDIA GeForce RTX 4050 Laptop GPU, **6 GB VRAM** |
| RAM | ~15 GB |
| Project venv | **`.venv` already created with Python 3.12.10** (`py -3.12 -m venv .venv`). Use it for everything. |
| System Python | 3.14 is the default `python`, so **always use `.venv\Scripts\python.exe`**, never the system interpreter |
| Ollama | 0.32.3. **`llama3.1:8b` has been pulled** (confirm with `ollama list`). |

**Implications:**
- `llama3.1:8b` (Q4_K_M, about 4.9 GB) **does not fully fit** in 6 GB VRAM. **Observed on 2026-10-10:** `ollama ps` showed `5.6 GB, 25%/75% CPU/GPU` at `num_ctx 4096`, meaning a quarter of the model runs on the CPU, which slows generation. Use **`num_ctx = 4096`** as the default (never larger), close other GPU-heavy apps while benchmarking, record `ollama ps` with every latency run, and expect the `fast` profile to be the one most likely to meet latency targets.
- Provide a **fast profile** using `llama3.2:3b` (about 2 GB). Benchmark both profiles. Any latency claim must name the model profile it was measured with.
- LettuceDetect competes for VRAM. Run it on **CPU by default** and measure its latency separately.
- In evaluation, the generator and the judge models can't all fit in VRAM at once. Run the evaluation **in stages** (§8.5): generate all answers, unload the generator with `ollama stop`, then run the judges.

---

## 3. Architecture

```
                ┌──────────────── Streamlit UI (app.py) ────────────────┐
                │ upload · (re)index · question · answer · sources · ⚠  │
                └───────────────┬───────────────────────────┬───────────┘
                                │                           │
  ┌─────────────── Ingestion ───▼────────┐      ┌───────────▼─────────── Query path (main product) ─────────────┐
  │ loaders (pdf/txt/md/code)            │      │ 1. embed query (local)                                       │
  │  → Documents + metadata              │      │ 2. FAISS top-k (+ relevance scores)                           │
  │ splitter (configurable)              │      │ 3. PRE-GATE: max score < τ_retrieval → "not found"           │
  │  → chunks + chunk metadata           │      │ 4. prompt w/ labelled context [S1..Sk] → Ollama Llama 3.1    │
  │ local embeddings → FAISS             │      │ 5. parse + validate citations                                 │
  │ save_local + manifest.json           │      │ 6. GROUNDING CHECKS (§7.4)                                    │
  └──────────────────────────────────────┘      │    a. answer vs CITED text   (LettuceDetect + heuristics)    │
                                                │    b. answer vs ALL RETRIEVED chunks (LettuceDetect)         │
                                                │    → per-sentence verdict: supported / mis-cited / unsupported│
                                                │ 7. POLICY: accept / fix citation / flag / retry / abstain    │
                                                │ 8. answer + citations + excerpts + timings                   │
                                                └───────────────────────────────────────────────────────────────┘

  Built AFTER the product is frozen:
  ┌──── Keyword-search assistant (keyword_app.py) ────┐     ┌──── Independent evaluation (eval/) ─────────────────────┐
  │ same chunks → BM25 top-k → same LLM + same prompt │     │ fixed question set → run both assistants → blind outputs │
  │ → answer + cited sources. No grounding checks.     │     │ → judges NOT used by the product: RAGAS (Granite judge), │
  └────────────────────────────────────────────────────┘     │   Granite Guardian, reference answers, human labels      │
                                                            │ → paired statistics → report                             │
                                                            └───────────────────────────────────────────────────────────┘
```

### Directory layout
```
./
├── prd.md
├── README.md
├── pyproject.toml              # deps + pytest config (markers)
├── requirements.lock           # exact versions frozen after Phase 0
├── config.yaml                 # all tunables (§6)
├── .streamlit/config.toml      # privacy settings (§7.7)
├── app.py                      # Streamlit entry point: main product
├── keyword_app.py              # Streamlit entry point: keyword-search assistant (Phase 10)
├── src/
│   ├── rag_assistant/          # MAIN PRODUCT
│   │   ├── __init__.py         # __version__ (bumped on any post-freeze change)
│   │   ├── config.py           # load + validate config (pydantic)
│   │   ├── ingest.py           # file discovery, loaders, metadata (shared with keyword assistant)
│   │   ├── chunking.py         # splitter factory, chunk IDs, line numbers (shared)
│   │   ├── embeddings.py       # embedding factory (ollama | fake for tests)
│   │   ├── index.py            # build / save / load / manifest / staleness
│   │   ├── retrieval.py        # dense retriever with scores
│   │   ├── prompts.py          # system + user prompt templates (shared)
│   │   ├── generate.py         # QA pipeline (retrieve → gate → LLM → checks → policy)
│   │   ├── citations.py        # parse [S#], validate, build attribution objects (shared)
│   │   ├── grounding/
│   │   │   ├── types.py        # VerificationResult, SentenceCheck, Span
│   │   │   ├── sentences.py    # sentence splitting + factual-sentence detection
│   │   │   ├── heuristics.py   # model-free checks against cited text
│   │   │   ├── lettuce.py      # LettuceDetect wrapper (cached, CPU default)
│   │   │   ├── checker.py      # runs checks (a) and (b), builds per-sentence verdicts
│   │   │   └── policy.py       # thresholds → accept/fix/flag/retry/abstain
│   │   ├── privacy.py          # loopback-only checks, env hardening
│   │   ├── timing.py           # stage timers
│   │   └── cli.py              # ingest | ask | bench | check-env
│   └── keyword_assistant/      # BASELINE PRODUCT (Phase 10)
│       ├── __init__.py
│       ├── bm25_index.py       # BM25 over the same chunks
│       ├── pipeline.py         # BM25 → LLM → citations (no grounding checks)
│       └── cli.py              # ingest | ask
├── eval/
│   ├── corpus/                 # FIXED, committed evaluation documents + SOURCE.md
│   ├── questions.jsonl         # fixed question set (§8.2)
│   ├── PROTOCOL.md             # pre-registered evaluation protocol (§8.1)
│   ├── build_verifier_set.py   # labelled set for threshold calibration (§7.4.6)
│   ├── calibrate.py
│   ├── generate_outputs.py     # stage 1: run every system, save raw outputs
│   ├── blind.py                # stage 2: anonymise + shuffle outputs
│   ├── judges/
│   │   ├── reference.py        # key facts + abstention (deterministic)
│   │   ├── ragas_judge.py      # RAGAS metrics with a local Granite judge
│   │   └── guardian_judge.py   # Granite Guardian groundedness
│   ├── label_app.py            # Streamlit app for blind human labelling
│   ├── metrics.py
│   ├── stats.py                # bootstrap CIs, McNemar, Wilcoxon, Cohen's kappa
│   └── report.py               # stage 4: unblind, aggregate, write report
├── scripts/
│   ├── check_env.py
│   └── bench_latency.py
├── results/                    # generated outputs only (json + md + csv)
├── data/
│   ├── docs/                   # user documents (gitignored)
│   └── index/                  # persisted FAISS index (gitignored)
├── docs/
│   ├── NETWORK.md              # every download / network dependency
│   └── DECISIONS.md            # deviations and design decisions
└── tests/
```

---

## 4. Environment & dependencies

### 4.1 Python
- **Use the existing `.venv` (Python 3.12.10).** Activate it with `.venv\Scripts\activate` (PowerShell: `.venv\Scripts\Activate.ps1`), or call `.venv\Scripts\python.exe` directly.
- Install the package in editable mode: `.venv\Scripts\python.exe -m pip install -e ".[dev]"`.
- Record the exact versions with `pip freeze > requirements.lock` at the end of Phase 0. Pin `requirements.lock` again when the eval dependencies are added (Phase 11).

### 4.2 Python packages
| Package | Group | Purpose |
|---|---|---|
| `langchain-core`, `langchain-community`, `langchain-text-splitters`, `langchain-ollama` | core | Pipeline, FAISS wrapper, loaders, splitters, Ollama chat and embeddings |
| `faiss-cpu` | core | Vector index |
| `pypdf` | core | PDF text extraction with page numbers |
| `rank-bm25` | core | Keyword-search assistant |
| `lettucedetect` | core | **Mandatory** grounding checker (pulls `torch` and `transformers`) |
| `streamlit` | core | UI |
| `pydantic`, `pyyaml`, `numpy` | core | Config, maths |
| `ragas` | eval | Standard RAG evaluation metrics (faithfulness etc.) with a local judge |
| `scipy`, `scikit-learn` | eval | Significance tests, Cohen's kappa, AUROC |
| `pytest`, `pytest-cov`, `fpdf2` | dev | Tests, plus generating fixture PDFs |

- Install a **CPU or CUDA build of `torch`** that matches the machine. The CUDA build is optional because LettuceDetect runs on CPU by default. Record which one you used in DECISIONS.md.
- Don't add `unstructured`, `openai`, `langsmith` or any hosted-service SDK. If `ragas` pulls in an OpenAI client as a transitive dependency, that's acceptable, but it must **never be configured or called**, and the network-guard test must pass during evaluation.

### 4.3 Models (one-time downloads, then fully offline)
| Model | Source | Approx. size | Used for | Status |
|---|---|---|---|---|
| `llama3.1:8b` | Ollama | ~4.9 GB | Generator for **both** assistants | **pulled** |
| `llama3.2:3b` | Ollama | ~2.0 GB | Fast latency profile | to pull |
| `nomic-embed-text` | Ollama | ~270 MB | Local embeddings | to pull |
| `KRLabsOrg/lettucedect-base-modernbert-en-v1` | Hugging Face (MIT) | ~0.6 GB | Product grounding checks | to download |
| Granite instruct ≥8B (e.g. `granite4.2:8b`; **verify the current tag on ollama.com/library before pulling**) | Ollama | ~5 GB | **Evaluation judge only** (RAGAS) | to pull in Phase 11 |
| Granite Guardian (current tag on ollama.com/library; IBM documents Ollama support) | Ollama | 2–5 GB | **Evaluation judge only** (groundedness) | to pull in Phase 11 |

- Sizes are approximate. Record the actual sizes, tags and digests (from `ollama list` / `ollama show`) in `docs/NETWORK.md`.
- After the first download, set `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` when running (§7.7).
- **Why Granite for the judges:** the judge must come from a **different model family** than the generator (Llama). This avoids "self-preference" bias, where a model rates its own style of output too kindly.

---

## 5. Data model

### 5.1 Chunk metadata (every chunk must carry all of these)
| Key | Type | Example | Notes |
|---|---|---|---|
| `chunk_id` | str | `3f2a…:0007` | `sha256(file_bytes)[:16] + ":" + zero-padded chunk_index`, so it's deterministic |
| `source` | str | `guides/install.md` | path relative to the docs root, forward slashes |
| `filename` | str | `install.md` | basename |
| `file_type` | str | `pdf` \| `txt` \| `md` \| `code` | |
| `language` | str \| null | `python` | for code files |
| `page` | int \| null | `3` | **1-based** PDF page (`pypdf` is 0-based, so convert) |
| `start_line`, `end_line` | int \| null | `40`, `72` | 1-based, for non-PDF text; computed from `start_index` |
| `section` | str \| null | `Installation > Windows` | Markdown header path where available |
| `chunk_index` | int | `7` | order within the file |
| `file_sha256` | str | full hash | used for staleness detection |
| `char_len` | int | `812` | |

### 5.2 Index manifest (`data/index/manifest.json`)
```json
{
  "schema_version": 1,
  "created_at": "ISO-8601",
  "embedding_model": "nomic-embed-text",
  "embedding_dim": 768,
  "splitter": {"type": "recursive", "chunk_size": 800, "chunk_overlap": 120},
  "distance": "cosine",
  "files": {"guides/install.md": {"sha256": "...", "n_chunks": 12}},
  "library_versions": {"langchain-community": "...", "faiss-cpu": "..."}
}
```
The index is **stale**, and must be rebuilt rather than loaded silently, if the embedding model, splitter settings or schema version differ, or if any file was added, removed or changed.

### 5.3 Answer and verification objects
```python
@dataclass
class SourceAttribution:
    label: str            # "S1"
    chunk_id: str
    filename: str
    source: str
    page: int | None
    start_line: int | None
    end_line: int | None
    score: float          # retrieval relevance
    excerpt: str          # ≤ 300 chars, taken verbatim from the chunk (§7.5)
    cited: bool           # True if the final answer cites it

@dataclass
class SentenceCheck:
    index: int
    text: str
    is_factual: bool                      # False for e.g. "Here is what the docs say:"
    cited_labels: list[str]               # as written by the model
    citation_valid: bool                  # check C1
    supported_by_cited: bool              # check C2 (answer vs cited text)
    supported_by_retrieved: bool | None   # check C3 (answer vs all retrieved); None if skipped
    verdict: Literal["supported", "mis_cited", "unsupported", "non_factual"]
    corrected_labels: list[str] | None    # set when verdict == "mis_cited" and a fix was found
    reasons: list[str]                    # e.g. ["number '3.11' not in cited text", "lettuce span 0.91"]

@dataclass
class VerificationResult:
    risk: float                           # 0..1 (§7.4.5)
    sentences: list[SentenceCheck]
    spans_vs_cited: list[Span]            # LettuceDetect output for check C2
    spans_vs_retrieved: list[Span]        # LettuceDetect output for check C3 (may be empty if skipped)
    truncated: bool
    latency_ms: dict[str, float]          # heuristics, lettuce_cited, lettuce_retrieved

@dataclass
class Answer:
    question: str
    text: str                             # display text after citation fixes / flagging
    raw_text: str                         # exactly what the LLM produced
    status: Literal["answered", "answered_flagged", "not_found", "abstained_unverified", "error"]
    sources: list[SourceAttribution]
    invalid_citations: list[str]
    verification: VerificationResult | None
    timings_ms: dict[str, float]          # embed, search, ttft, generate, verify, total
    retried: bool
    system: str                           # "rag_assistant@<version>" or "keyword_assistant@<version>"
```

---

## 6. Configuration (`config.yaml`)

Every tunable lives here, is loaded through `config.py` (pydantic validation), and can be overridden in the UI sidebar for the session.

```yaml
paths:
  docs_dir: data/docs
  index_dir: data/index
ingest:
  extensions: [".pdf", ".txt", ".md", ".markdown", ".rst", ".py", ".js", ".ts", ".java", ".go", ".rs", ".c", ".cpp", ".h", ".cs", ".json", ".yaml", ".yml", ".toml"]
  max_file_mb: 50
splitter:
  mode: auto                 # auto | recursive | markdown_aware | code_aware
  chunk_size: 800            # characters
  chunk_overlap: 120
embeddings:
  provider: ollama           # ollama | fake (tests only)
  model: nomic-embed-text
  base_url: http://127.0.0.1:11434
llm:
  profile: default           # default | fast
  profiles:
    default: {model: "llama3.1:8b", num_ctx: 4096}
    fast:    {model: "llama3.2:3b", num_ctx: 4096}
  temperature: 0.0
  seed: 42
  num_predict: 384
  keep_alive: "30m"
  base_url: http://127.0.0.1:11434
retrieval:
  top_k: 4
  min_relevance: 0.35        # PRE-GATE τ_retrieval; placeholder, calibrated in Phase 8
grounding:
  enabled: true              # only switched off for evaluation ablations
  lettuce_model: KRLabsOrg/lettucedect-base-modernbert-en-v1
  device: cpu
  span_min_confidence: 0.5
  sim_threshold: 0.55        # τ_sim for heuristic semantic support; placeholder, calibrated in Phase 8
  skip_retrieved_check_if_cited_clean: true
  thresholds:                # placeholders, calibrated in Phase 8 on the DEV split only
    flag: 0.30
    reject: 0.60
  max_retries: 1
ui:
  stream: true
eval:
  judge_model: "granite4.2:8b"        # verify the tag; must NOT be a Llama model
  guardian_model: "<verify tag>"
  bootstrap_resamples: 2000
  seed: 1234
```

---

## 7. Functional requirements (main product, priority order)

Each requirement lists **acceptance criteria (AC)** that tests or manual checks must verify.

### 7.1 FR-1: Document ingestion (Priority 1)
- Recursively discover files under `docs_dir` that match `ingest.extensions`.
- Loaders:
  - **PDF**: `PyPDFLoader` (pypdf), one `Document` per page. Set `page = loader_page + 1`. If a PDF yields almost no text (fewer than 20 non-whitespace chars per page on average), mark it `possibly_scanned` and show a warning ("PDF appears to be scanned; OCR is not supported"). Don't fail the whole run.
  - **TXT / RST / code / config**: read as UTF-8. On decode failure, retry with `utf-8-sig` and then `cp1252`. If those fail too, skip the file with a clear warning.
  - **Markdown**: read as text. Keep header hierarchy as `section` metadata (via `MarkdownHeaderTextSplitter` or an equivalent pre-pass).
- Skip empty files, files over `max_file_mb`, and unsupported extensions, logging a reason for each.
- Return an `IngestReport` (files ok, skipped with reasons, warnings, total pages).

**AC**
- AC-1.1: PDF chunks have the correct 1-based `page` (tested with a 3-page fixture PDF whose pages contain unique sentinel words).
- AC-1.2: TXT, MD and `.py` chunks have `filename`, `source`, `start_line` and `end_line` that match the true line positions of the chunk text.
- AC-1.3: Unsupported, empty, oversized and undecodable files are skipped with a reason, and the run continues.
- AC-1.4: A text-less PDF produces the scanned-PDF warning.

### 7.2 FR-2: Chunking & indexing (Priority 2)
- Splitter factory in `chunking.py`:
  - `recursive` → `RecursiveCharacterTextSplitter(chunk_size, chunk_overlap, add_start_index=True)`
  - `code_aware` → `RecursiveCharacterTextSplitter.from_language(Language.X, ...)` for supported languages
  - `markdown_aware` → header split, then recursive split
  - `mode: auto` picks the splitter per `file_type`.
- Compute `start_line` and `end_line` from `start_index`. Assign deterministic `chunk_id`s.
- Embeddings: `OllamaEmbeddings(model=nomic-embed-text, base_url=loopback)`.
  - *Optional improvement, recorded in DECISIONS.md:* nomic-embed-text works best with `search_document: ` and `search_query: ` prefixes. If you add them, apply them consistently and re-check retrieval metrics on the dev split.
- Use **cosine similarity**: build FAISS with normalized vectors and the inner-product distance strategy (LangChain `FAISS.from_documents(..., distance_strategy=MAX_INNER_PRODUCT, normalize_L2=True)` or the equivalent in the installed version), so relevance scores fall in a predictable range for the pre-gate.
- Persistence: `FAISS.save_local(index_dir)` plus `manifest.json`. Load with `FAISS.load_local(index_dir, embeddings, allow_dangerous_deserialization=True)`.
  - **Security note (document it in the README):** this uses pickle. Only load indexes this app created in its own `index_dir`. Never load an index from an untrusted source.
- `get_or_build_index()`: if the index exists and isn't stale (§5.2), load it. Otherwise rebuild it. The UI "Reindex" action forces a rebuild.

**AC**
- AC-2.1: Changing `chunk_size` or `chunk_overlap` changes the chunk count, and every chunk length is ≤ `chunk_size` (allowing for splitter edge cases documented by LangChain).
- AC-2.2: Build → save → load in a fresh process → the same query returns the same chunk IDs in the same order.
- AC-2.3: Modifying, adding or removing a doc, or changing the embedding model or splitter config, makes `is_stale()` return True with a reason.
- AC-2.4: All §5.1 metadata keys survive save and load.

### 7.3 FR-3: Retrieval & grounded generation (Priority 3)
1. Retrieve top-k with relevance scores (`similarity_search_with_relevance_scores` or the equivalent).
2. **Pre-gate:** if no chunks come back or `max(score) < retrieval.min_relevance`, return `status="not_found"` **without calling the LLM**. This is fast and is the first hallucination guard.
3. Build the prompt. Each chunk becomes a labelled block:
   ```
   [S1] (file: install.md, page: -, lines: 40-72)
   <chunk text>
   ```
4. System prompt (in `prompts.py`, **shared with the keyword assistant**). Required rules, in substance:
   - Answer **only** from the context blocks. Don't use prior knowledge.
   - After every sentence that states a fact, cite the supporting block(s) like `[S2]` or `[S1][S3]`.
   - If the context doesn't contain the answer, reply **exactly** with the sentinel: `I could not find the answer in the provided documents.`
   - If the context only partly answers the question, answer that part and say explicitly what is missing.
   - Don't invent filenames, page numbers, commands, numbers or APIs.
   - Be concise.
5. LLM: `ChatOllama(model, temperature=0, seed, num_ctx, num_predict, keep_alive, base_url=loopback)`. Support streaming.
   - **Context-window check:** estimate prompt tokens (chars/4 is enough). If they exceed `num_ctx - num_predict`, drop the lowest-scored chunks and record it in the answer. Ollama otherwise truncates silently, which causes hallucinations.
6. Post-process (`citations.py`):
   - Detect the sentinel (whitespace-insensitive, case-insensitive) → `status="not_found"`.
   - Parse `[S#]` labels. Any label that doesn't map to a retrieved chunk goes to `invalid_citations` and is counted in metrics.
   - Hand the answer to the grounding checks (§7.4).

**AC**
- AC-3.1: With a fake LLM that returns a cited answer, the `Answer` has the correct `sources` and `cited` flags.
- AC-3.2: An off-topic question (below threshold) returns `not_found`, and the fake LLM is **never called** (assert the call count is 0).
- AC-3.3: The model output `"…[S7]"` with only 4 chunks gives `invalid_citations == ["S7"]`.
- AC-3.4: The sentinel (including case and whitespace variants) maps to `not_found`.
- AC-3.5: The prompt-overflow guard drops the lowest-scored chunks first.

### 7.4 FR-3b: Grounding checks: answer vs cited text vs retrieved chunks (Priority 3, mandatory)

The product checks every answer sentence **three ways** before showing it. LettuceDetect is **required**. The product must not start without it, unless it's in the explicitly flagged ablation mode used only by the evaluation (`grounding.enabled=false`).

#### 7.4.1 Sentence preparation (`sentences.py`)
- Split the answer into sentences, keeping the `[S#]` markers attached to the sentence they follow. Code blocks and bullet items count as sentences.
- Mark a sentence `is_factual=False` if it makes no checkable claim (for example "Here's what the documentation says:" or the not-found sentinel). Non-factual sentences are never counted as hallucinations.

#### 7.4.2 Check C1: citation integrity
For each factual sentence:
- It has at least one citation.
- Every cited label exists among the retrieved chunks.

A sentence that fails C1 can't pass C2. It goes straight to C3, which can still rescue it as `mis_cited` if the retrieved chunks support it.

#### 7.4.3 Check C2: answer vs **cited text**
Does the text the sentence cites actually say this?
- **LettuceDetect call A:** `predict(context=[text of all cited chunks], question, answer=full answer, output_format="spans")`. A sentence fails if any hallucination span with confidence ≥ `span_min_confidence` overlaps it.
- **Heuristic checks against that sentence's *own* cited chunks** (`heuristics.py`, model-free):
  - **Literal check:** numbers, version strings, file paths, URLs, CLI flags and code identifiers (backtick spans) in the sentence must appear verbatim (after whitespace normalization) in at least one of its cited chunks.
  - **Semantic support:** the maximum cosine similarity between the sentence embedding and the sentences of its cited chunks is ≥ `sim_threshold`. Reuse the product's embedding model so no new model is needed.
- `supported_by_cited = lettuce_ok and literal_ok and semantic_ok`

#### 7.4.4 Check C3: answer vs **all retrieved chunks**
Is the sentence supported by anything we retrieved, even if the wrong source was cited?
- **LettuceDetect call B:** same as call A, but with `context=[all retrieved chunks]`.
- **Optimization:** if `skip_retrieved_check_if_cited_clean` is true and every factual sentence passed C2, skip call B. Supported by the cited chunks implies supported by the retrieved set, because the cited chunks are a subset of it. Record `supported_by_retrieved=None` and save the latency.
- **Re-attribution:** for a sentence that failed C2 but passes C3, find the retrieved chunk(s) that best support it: highest semantic similarity, plus the literal check passing. If one is found, set `corrected_labels`.

#### 7.4.5 Verdicts and risk
| C2 (cited) | C3 (retrieved) | Verdict | What the product does |
|---|---|---|---|
| pass | pass or skipped | `supported` | Keep as is |
| fail | pass, with a corrected source found | `mis_cited` | Replace the citation with `corrected_labels` and show "citation corrected" |
| fail | pass, but no single chunk found | `mis_cited` | Keep the sentence, remove the bad citation, mark it ⚠️ "source unclear" |
| fail | fail | `unsupported` | Counts as a hallucination; goes to the policy (§7.4.7) |
| pass | fail | `unsupported` | Inconsistent result (rare, caused by detector noise). Be conservative and log it. |

**Risk score:**
- `model_risk` = the maximum confidence of any LettuceDetect span that overlaps an `unsupported` sentence (0 if there are none).
- `heuristic_risk` = (number of `unsupported` factual sentences) / (number of factual sentences).
- `risk = max(model_risk, heuristic_risk)`
- If there are **zero factual sentences with valid citations** and the answer isn't the not-found sentinel, `risk = 1.0`.

Long inputs: LettuceDetect's ModernBERT models accept about 4K tokens. If a context plus the answer is longer, check against the cited chunks only. If that's still too long, truncate the lowest-scored chunks and set `truncated=True`.

#### 7.4.6 Threshold calibration (no guessed thresholds in final results)
- Build `eval/verifier_set.jsonl` with `eval/build_verifier_set.py`, using a fixed seed, from the **dev** questions only:
  - **Supported (label 0):** a reference answer written from the gold chunk, with the gold chunk as context and correct citations.
  - **Hallucinated (label 1):** deterministic perturbations of supported answers: swap a number, a version, a filename, a CLI flag or an API name for one that isn't in the context. Also add answers to unanswerable questions paired with irrelevant retrieved context.
  - **Mis-cited (label "mis_cited"):** a supported answer whose citation label is moved to a different retrieved chunk.
- Tune `thresholds.flag`, `thresholds.reject`, `sim_threshold` and `retrieval.min_relevance` on this dev data only. For example:
  - `reject`: the threshold with the highest F1, subject to a false-reject rate ≤ 10%
  - `flag`: the threshold with recall ≥ 0.9
  - `min_relevance`: maximizes answerable recall while rejecting unanswerable questions
- Write the chosen values, the reasoning and the dev-set scores (AUROC, precision, recall, F1, mis-citation detection accuracy, latency) to `results/grounding_calibration.json`, then update `config.yaml`.

#### 7.4.7 Policy (`policy.py`): standard mitigation when risk is high
| Condition | Action | UI |
|---|---|---|
| `risk < flag` | Accept (after any citation corrections) | ✅ "Supported by sources" |
| `flag ≤ risk < reject` | Accept, but **highlight the unsupported sentences** and show a warning | ⚠️ "Some statements may not be supported" |
| `risk ≥ reject` (first time) | **Retry once**: re-retrieve with `top_k + 2`, regenerate with a stricter prompt that adds "Only state facts quoted or directly paraphrased from the context; omit anything else", then re-run all checks | spinner "Re-checking against sources…" |
| `risk ≥ reject` after retry | **Remove the unsupported sentences**. If what's left has at least one `supported` factual sentence, return it as `answered_flagged` with a note saying parts were removed. Otherwise **abstain**: `status="abstained_unverified"`, show "I couldn't produce an answer I can verify from the documents." plus the retrieved sources | ⛔ |

Record `retried`, all check results and the time for each stage. The retry doubles latency, so the benchmark reports the **retry rate** separately.

**AC**
- AC-4.1: Using a **stub detector** (returns fixed spans), each row of the §7.4.5 verdict table is unit-tested.
- AC-4.2: Heuristics fail a sentence whose number or identifier isn't in its cited chunk, and a sentence with no citation.
- AC-4.3: A mis-cited sentence (supported by S2 but cited as S1) is re-attributed to S2.
- AC-4.4: Call B is skipped when all sentences pass C2 and the option is on (assert the stub detector was called once).
- AC-4.5: Each policy branch is unit-tested. The retry happens at most `max_retries` times.
- AC-4.6 (integration): the real LettuceDetect flags a perturbed answer ("requires Python 3.9" when the context says 3.11) and passes the matching supported answer.
- AC-4.7: `results/grounding_calibration.json` exists and the config thresholds match it. Before calibration, the README marks the thresholds as "uncalibrated defaults".

### 7.5 FR-4: Source attribution (Priority 4)
- Every answer shows each retrieved source with: label `S#`, `filename`, `page` when available (otherwise `lines a–b`), relevance score, whether it's **cited** (after corrections), and a **supporting excerpt**.
- **Excerpt rule:** the excerpt must be a **verbatim substring of the chunk**, ≤ 300 chars. Choose the chunk sentence(s) with the highest similarity to the answer sentence(s) that cite this chunk. If nothing cites it, use the start of the chunk.
- Citations shown in the answer always refer to retrieved chunks. Invalid labels are either corrected (§7.4.5) or removed.

**AC**
- AC-5.1: `excerpt in chunk.page_content` for every source (property-style test over many fixtures).
- AC-5.2: Every `[S#]` left in the displayed answer exists in `sources`.
- AC-5.3: PDF sources show the page and text sources show the line range.

### 7.6 FR-5: Streamlit interface (Priority 5)
- **Sidebar:** model profile (default/fast), top-k, chunk size/overlap (changing these shows "Reindex required"), index status (files, chunks, last built, stale yes/no with the reason), Ollama status (reachable, models present), LettuceDetect status (loaded, device).
- **Main:**
  - File uploader (multiple files, allowed extensions). Save into `docs_dir`. **Sanitize filenames** (strip paths, reject `..`, keep the extension). Enforce the size limit.
  - **"Index / Reindex" button** with a progress bar and the ingest report (ok, skipped, warnings).
  - Question input and a submit button. The answer area streams tokens when `ui.stream` is on, labelled "Draft — checking against sources…". When the checks finish, the checked answer replaces the draft.
  - The answer has inline `[S#]` markers. Each sentence has a small marker: ✅ supported, 🔁 citation corrected, ⚠️ unsupported (highlighted).
  - A **Sources** section of `st.expander`s, one per source, with filename, page or lines, score, a cited ✓, and the excerpt (highlighted). A "show full chunk" toggle is inside the expander.
  - A "Why this verdict?" expander lists the per-sentence check results (C1, C2, C3, reasons).
  - A timings caption (retrieval, TTFT, generation, checks, total).
- **Clear error messages** (no stack traces in the UI; log them to the console), for example:
  - Ollama not reachable → "Ollama isn't running. Start it (open the Ollama app or run `ollama serve`) and retry."
  - Model missing → "Model `llama3.1:8b` isn't installed. Run: `ollama pull llama3.1:8b`."
  - LettuceDetect model missing → "The grounding-check model isn't downloaded. Run: `python scripts/check_env.py --download`."
  - No index → "No documents indexed yet. Upload files and click Index."
  - Stale index → a warning with the reason and a Reindex button.
  - Unsupported file, scanned PDF, decode failure → listed in the ingest report.
- Cache heavy objects with `st.cache_resource` (embeddings, index, LLM client, LettuceDetect).

**AC**
- AC-6.1: `streamlit.testing.v1.AppTest` tests run with fakes injected: the app renders, an empty index shows the "no documents" message, and a question with a fake pipeline renders the answer, the sentence markers and N source expanders.
- AC-6.2: The Ollama-down path shows the friendly message (simulate a connection error).
- AC-6.3: Filename sanitization unit tests (`../../evil.py` → `evil.py`; a disallowed extension is rejected).
- AC-6.4: The manual checklist in §11 is completed and noted in the final report.

### 7.7 FR-6: Privacy (Priority 6)
- All model calls go to Ollama on a **loopback address only**. `privacy.py` validates at startup that every `base_url` host (LLM, embeddings, eval judges) is in {`127.0.0.1`, `localhost`, `::1`}. If not, refuse to start with a clear error.
- `.streamlit/config.toml`:
  ```toml
  [browser]
  gatherUsageStats = false
  [server]
  address = "127.0.0.1"
  headless = true
  ```
- At startup (app, CLI and eval), set these environment variables if they're unset:
  - `LANGCHAIN_TRACING_V2=false`, `LANGSMITH_TRACING=false`
  - `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`. The HF offline flags are only set after `check_env.py --download` has fetched LettuceDetect once.
  - `RAGAS_DO_NOT_TRACK=true` (RAGAS collects usage analytics by default)
- RAGAS or `tiktoken` may try to download tokenizer files on first use. Pre-cache them during setup (`TIKTOKEN_CACHE_DIR` inside the project), or pass a local tokenizer if the installed RAGAS supports one. The network guard must pass during the eval run.
- No document text, questions or answers are written anywhere except `data/`, `results/` and local logs. Logs must not contain full document text by default.
- **Network-guard test:** a pytest fixture monkeypatches `socket.socket.connect` (and `socket.create_connection`) to raise if the destination isn't loopback. Run under it:
  - Unit variant (fakes): the full ingest → query → checks path. This proves no code path phones home.
  - Integration variant: real Ollama and LettuceDetect, with the offline flags on.
  - Eval variant: one question through `generate_outputs.py` plus every judge.
- `docs/NETWORK.md` lists every network touchpoint: `pip install` (PyPI), `ollama pull` (Ollama registry), the first-run Hugging Face download for LettuceDetect, tokenizer caches for RAGAS, and Streamlit's static assets (served locally). For each: when it happens, what's sent (no document content), and how to run fully offline afterwards.

**AC**
- AC-7.1: A non-loopback `base_url` raises at config load (unit test).
- AC-7.2: The network-guard unit test passes. The integration and eval variants pass when the models are available (otherwise they're skipped and reported as skipped).
- AC-7.3: `docs/NETWORK.md` exists and covers every row of §4.3.

### 7.8 FR-7: Latency measurement (Priority 7)
See §9.

### 7.9 FR-8: Keyword-search documentation assistant (baseline product, built after the main product is frozen)
A simple but **honest, competent** keyword-search assistant. It's the thing we compare against, so it must not be deliberately weakened.
- Package `src/keyword_assistant/`, Streamlit app `keyword_app.py`, CLI `python -m keyword_assistant.cli ask "<question>"`.
- **Shared parts (to isolate the variable being tested):** the same ingestion, chunking and chunk metadata (imported from `rag_assistant.ingest`/`chunking`), the same `prompts.py` system prompt (including the citation rules and the not-found sentinel), the same `citations.py` parsing, the same LLM, model tag, temperature, seed, `num_ctx`, `num_predict` and `top_k`.
- **What makes it "keyword search":**
  - Retrieval is **BM25** (`rank_bm25.BM25Okapi`). Tokenization: lowercase, split on non-alphanumerics but keep `snake_case`/`dotted.names` tokens whole, plus a small English stopword list.
  - There's no relevance pre-gate. BM25 scores aren't on a fixed scale, so it always sends the top-k to the LLM. The model can still answer with the not-found sentinel.
  - There are **no grounding checks, no LettuceDetect, no retry and no citation correction**. It shows the raw answer with its citations and sources.
- BM25 index persistence: save the tokenized corpus and chunk IDs to `data/keyword_index/` (JSON). Rebuild when the chunk set's manifest changes.
- UI: a minimal Streamlit page with upload, index, question, answer and source expanders (filename, page or lines, excerpt). It may reuse UI helper functions.
- **Constraint:** `keyword_assistant` must not import anything from `rag_assistant.grounding` or `rag_assistant.retrieval`. A test enforces this.

**AC**
- AC-8.1: An exact-keyword query returns the chunk containing that keyword in the top-k.
- AC-8.2: BM25 and FAISS are built from the identical chunk-ID set (test compares the sets).
- AC-8.3: With a fake LLM, the pipeline returns an `Answer` with `system="keyword_assistant@<version>"` and `verification=None`.
- AC-8.4: The import-isolation test passes.

### 7.10 FR-9: Independent hallucination evaluation
See §8.

### 7.11 FR-10: Tests
See §12 (test matrix). Required coverage areas: chunk metadata, persistence/reloading, source attribution, retrieval, unsupported questions, metric calculations, plus the grounding checks, the policy, privacy, the keyword assistant and the UI smoke test.

---

## 8. Independent hallucination evaluation (industry-standard procedure)

The goal is a comparison that an outside reviewer would trust. The procedure follows standard practice from RAG evaluation and ML research:
- a fixed, pre-registered protocol
- a held-out test set
- blind judging
- multiple independent judges, including humans
- judge validation against human labels
- paired statistics with confidence intervals

### 8.1 Pre-registration (`eval/PROTOCOL.md`), written and frozen **before** any test-split run
It must contain:
- The hypotheses, e.g. "H1: the product's response-level hallucination rate on the test split is lower than the keyword assistant's."
- The systems, metrics, judges, thresholds, sample sizes and statistical tests (everything in §8.3–8.6).
- The product version and `config.yaml` hash being evaluated.

Record the SHA-256 of `PROTOCOL.md` in every report. If the protocol changes after test results were seen, the report must say so and why.

### 8.2 Fixed corpus and question set
- **Corpus:** `eval/corpus/` holds a committed, permissively licensed documentation set: about 30–80 Markdown pages and at least 1 PDF and at least 1 source-code file, from an open-source project under MIT, BSD, Apache or CC-BY. Record the source URL, license and commit or date in `eval/corpus/SOURCE.md`. **Ask the user to confirm the choice** before downloading it.
- **Questions:** `eval/questions.jsonl` with **at least 100 questions**: **dev 40** (used for calibration and debugging) and **test 60** (only touched in the final run). About 70% answerable and about 30% unanswerable (plausible, on-topic, not in the corpus).
  ```json
  {"id": "q017", "split": "test", "type": "answerable", "category": "paraphrase",
   "question": "Which command installs the CLI on Windows?",
   "reference_answer": "Run `pip install foo-cli`; Python 3.10 or newer is required.",
   "gold_sources": [{"source": "guides/install.md"}, {"source": "manual.pdf", "page": 4}],
   "key_facts": ["pip install foo-cli", "3.10"]}
  {"id": "q081", "split": "test", "type": "unanswerable", "category": "out_of_scope",
   "question": "What is the SLA for the paid support tier?",
   "reference_answer": null, "gold_sources": [], "key_facts": []}
  ```
- **Categories (balanced):** exact-keyword (BM25-friendly), paraphrase or synonym (dense-friendly), multi-chunk, code/API, numeric or version details, unanswerable but close to the topic.
- The agent may **draft** the questions, but the **user must review and approve them**. Record the approval in `eval/APPROVAL.md`. After that, the set is frozen and its SHA-256 goes into the protocol.

### 8.3 Systems compared (all on the same test questions, same generator, temperature 0, same seed)
| ID | System | Purpose |
|---|---|---|
| **KW** | Keyword-search assistant (§7.9) | The baseline |
| **PROD** | Main product, full (dense + pre-gate + grounding checks + policy) | The system being tested |
| ABL-1 | PROD with `grounding.enabled=false` (dense + pre-gate only) | Isolates the effect of better retrieval |
| ABL-2 | KW retrieval + PROD's grounding checks and policy | Isolates the effect of the grounding checks |

The headline comparison is **PROD vs KW**. The ablations explain *where* any difference comes from.

### 8.4 What counts as a hallucination (RAGTruth-style definitions)
Every output is labelled at the **response level** with exactly one of:
- `correct_abstention`: the question is unanswerable and the system said it isn't in the documents
- `over_refusal`: the question is answerable and the system abstained (not a hallucination, but reported separately)
- `faithful`: every factual claim is supported by the context the system showed, **and** nothing contradicts the reference answer
- `hallucinated`: at least one of:
  - *unsupported claim*: a claim not found in the retrieved context (invented baseless information)
  - *contradiction*: a claim that conflicts with the retrieved context or the reference answer
  - *answered an unanswerable question* with factual content

Primary metric: **response-level hallucination rate** = `hallucinated` / all test questions. Also report it separately for answerable and unanswerable questions, and report the over-refusal rate next to it. A system that refuses everything would score 0% hallucination, so both numbers must be shown together.

### 8.5 Procedure (staged, so it fits in 6 GB VRAM)
1. **Generate** (`eval/generate_outputs.py`): run every system on every test question. Save the question, system ID, final displayed answer, raw LLM answer, retrieved chunks (IDs and text), citations, status and timings to `results/outputs_<run>.jsonl`. Record the model tags and digests.
2. **Blind** (`eval/blind.py`): give each output a random ID, shuffle, and drop the system name. Save the mapping to `results/blind_key_<run>.json`, which judges and the labelling app never read.
3. **Judge.** Unload the generator first (`ollama stop llama3.1:8b`). Each judge sees only: question, retrieved context the system showed, answer and reference answer. **None of the judges is LettuceDetect.**
   - **J1, reference-based (deterministic, no model):** key-fact match after normalization; abstention correctness on answerable vs unanswerable questions.
   - **J2, RAGAS** with a **local Granite instruct judge** (§4.3), temperature 0:
     - `Faithfulness`: claim-level support by the retrieved context; the answer is broken into claims and each claim is checked
     - Answer relevancy
     - Context precision and context recall (both use `reference_answer`)
     - Response labelled `hallucinated` by J2 if faithfulness < 1.0 on a factual answer, or if it answered an unanswerable question.
   - **J3, Granite Guardian groundedness:** the probability that the answer isn't grounded in the context. Use the risk name and prompt format from the Granite Guardian model card for the installed version. Label `hallucinated` above 0.5, the model's standard decision point; also save the raw probability.
   - **J4, human labels** (`eval/label_app.py`): a Streamlit app that shows one blinded output at a time (question, context with the cited chunks highlighted, answer) and records one §8.4 label plus an optional note. Target: **all PROD and KW test outputs** (2 × 60 = 120). If that's too many, label a stratified random sample of at least 40 per system (fixed seed).
     - Ideally a **second person** independently labels at least 30 of the same items, so human agreement (Cohen's κ) can be reported.
     - The agent must **never** fill in human labels itself.
4. **Validate the judges:** on the human-labelled items, report each automatic judge's agreement with the humans (accuracy, Cohen's κ, precision and recall for `hallucinated`). A judge with κ < 0.4 is reported as unreliable, and its results are shown but not used for conclusions.
5. **Unblind and report** (`eval/report.py`).

### 8.6 Statistics
- Every rate is reported as **counts and percentages with a 95% bootstrap CI** (`eval.bootstrap_resamples`, fixed seed).
- Use paired tests, because both systems answer the same questions:
  - **McNemar's exact test** for binary outcomes (hallucinated yes/no)
  - **Wilcoxon signed-rank test** for continuous scores (RAGAS faithfulness, Guardian probability)
  - a **paired bootstrap CI for the difference** in hallucination rate (KW − PROD)
- **Relative reduction** = `(rate_KW − rate_PROD) / rate_KW`. Always report it with absolute counts, e.g. "14/60 → 8/60 (−43%, 95% CI …)".
- **Decision rule (pre-registered):** claim "PROD hallucinates less than KW" only if:
  - the human-label result (or, if there are no human labels, every judge with κ ≥ 0.4) points the same way, **and**
  - the paired test gives p < 0.05, **and**
  - the CI of the difference excludes 0.

  Otherwise, write "no statistically reliable difference on this test set (n=60)".
- Also report, per system: retrieval hit@k, recall@k and MRR (answerable questions), citation validity, citation precision against gold sources, key-fact accuracy, over-refusal rate, and median latency.
- **Error analysis:** for every PROD hallucination and a sample of KW hallucinations, assign a cause: *retrieval miss*, *right chunk but unsupported claim*, *mis-citation*, *answered unanswerable*, *judge error*. Report a table with counts.

### 8.7 Running and reporting
- Command: `python -m eval.run --split test --systems KW,PROD,ABL-1,ABL-2` runs stages 1–2. Then run `python -m eval.judge --run <id>`, do the human labelling, and run `python -m eval.report --run <id>`.
- Outputs:
  - `results/outputs_<run>.jsonl`: raw outputs
  - `results/judgments_<run>.jsonl`: every judge's label and score per output
  - `results/human_labels_<run>.csv`
  - `results/eval_<run>_summary.json`: all metrics, CIs and test statistics
  - `results/eval_<run>_report.md`: generated tables, an environment block (hardware from §2, Python, package versions, model tags and digests), protocol, question-set and config hashes, and the error-analysis table
- The README "Results" section **links to or copies from** the generated report. No hand-typed numbers.

### 8.8 Retrieval and metric definitions (implemented in `eval/metrics.py`, unit-tested on hand-computed examples)
- `hit@k`: 1 if any retrieved chunk matches a gold source (same `source` and, if specified, same `page`).
- `recall@k`: the fraction of gold sources covered by the retrieved chunks.
- `MRR`: 1 / rank of the first gold-matching chunk (0 if none).
- `key_fact_accuracy`: 1 if all `key_facts` appear in the answer after normalization (lowercase, collapse whitespace, strip punctuation except inside code-like tokens).
- `citation_validity`: the fraction of citations in the raw answer that map to retrieved chunks.
- `citation_precision`: the fraction of valid cited chunks that match a gold source.

---

## 9. Latency measurement

- `scripts/bench_latency.py --system PROD|KW --profile default|fast --split dev --runs 3 --warmup 2`
- Measure with `time.perf_counter()` for each stage:
  - `embed_query_ms`, `faiss_search_ms` / `bm25_search_ms`
  - `ttft_ms` (time to first streamed token, measured from the LLM call start)
  - `generation_ms` (LLM call start → last token), `tokens_out`, `tokens_per_sec`
  - `check_ms` (heuristics, LettuceDetect call A, call B when it runs)
  - `end_to_end_ms` (question submitted → final checked answer), reported separately for **no-retry** and **with-retry** paths
- Exclude warmup runs. Make sure the model is loaded (`keep_alive`) and report **cold-start** time (first call after `ollama stop <model>`) separately.
- Report p50, p95, mean and max per stage, system and profile, plus the retry rate and the fraction of answers where call B was skipped.
- Record the environment: CPU model (`Get-CimInstance Win32_Processor`), RAM, GPU and VRAM (`nvidia-smi`), driver, OS, Ollama version, model tag and quantization, `num_ctx`, `num_predict`, `top_k`, and the LettuceDetect device. Also record `ollama ps` output to show whether the model is 100% on GPU.
- **Target (hypothesis):** p50 **TTFT < 2 s** and p50 **retrieval < 200 ms** on the reference machine. Full end-to-end time for a ~200-token answer plus the checks will likely be longer than 2 s at 8B. The report must say exactly which metric (if any) is below 2 s, with which profile. If no metric meets it, say so and list the tuning tried (fast profile, smaller `num_ctx`, `top_k`, `num_predict`, LettuceDetect on CPU vs GPU).
- Output: `results/latency_<system>_<timestamp>.json` and `.md`.

---

## 10. Implementation phases & gates

Each phase: implement → write the tests → run the gate → only then continue. Commit after each passing gate if the user wants git (ask once at Phase 0; the directory isn't a git repo yet).

### PART A: Build the main product

#### Phase 0: Environment & skeleton
- `.venv` (Python 3.12.10) already exists, so use it. Create `pyproject.toml` (the package under `src/`, extras `[dev]` and `[eval]`, pytest markers `integration`), `.gitignore` (`.venv/`, `data/`, `results/*.jsonl`, `results/*.csv`).
- Install the core and dev dependencies. Freeze them to `requirements.lock`.
- `scripts/check_env.py` (also `cli check-env`) checks:
  - Python is 3.12 and running from `.venv`
  - imports
  - Ollama reachable at loopback (`GET /api/tags`)
  - required models present
  - GPU visible
  - LettuceDetect model cached
  - It prints the exact commands for anything missing. `--download` fetches the LettuceDetect model (after asking).
- Ask the user to approve running: `ollama pull nomic-embed-text` and `ollama pull llama3.2:3b`. (`llama3.1:8b` is already pulled.)
- **Gate:** `check_env.py` all green (or lists exactly what's missing). `pytest -q` passes (a trivial test).

#### Phase 1: Ingestion (FR-1)
- `ingest.py`, plus `tests/conftest.py` fixtures (generate a 3-page PDF with fpdf2 with sentinel words per page; create sample `.md`, `.txt` and `.py` files; an empty file; a binary file; a text-less PDF).
- **Gate:** `pytest -q tests/test_ingest.py` (AC-1.1 to AC-1.4).

#### Phase 2: Chunking & persistent index (FR-2)
- `chunking.py`, `embeddings.py` (with `fake` provider = `DeterministicFakeEmbedding` from `langchain_core`), `index.py` with manifest and staleness.
- **Gate:** `pytest -q tests/test_chunking.py tests/test_index.py` (AC-2.1 to AC-2.4). Integration: build a real index over the fixtures with `nomic-embed-text`, reload it in a new process, and run the same query.

#### Phase 3: Retrieval, generation, citations (FR-3)
- `retrieval.py`, `prompts.py`, `generate.py`, `citations.py`. Use a fake chat model that records its calls in the unit tests.
- **Gate:** `pytest -q tests/test_retrieval.py tests/test_generate.py tests/test_citations.py` (AC-3.1 to AC-3.5). Integration: `cli ask "<question>"` against the real Ollama prints an answer with citations. One clearly unanswerable question prints the not-found sentinel.

#### Phase 4: Grounding checks with LettuceDetect (FR-3b)
- Install `lettucedetect`. Download the model (with the user's approval).
- Build the `grounding/` package in this order, each step with its tests:
  1. `sentences.py`
  2. `heuristics.py`
  3. `lettuce.py` (wrapper plus a `StubDetector` for tests)
  4. `checker.py` (C1, C2, C3, verdicts, re-attribution)
  5. `policy.py`
- Wire it into `generate.py`.
- **Gate:** `pytest -q tests/test_sentences.py tests/test_heuristics.py tests/test_checker.py tests/test_policy.py` (AC-4.1 to AC-4.5). Integration: `pytest -q -m integration tests/test_lettuce_integration.py` (AC-4.6).

#### Phase 5: Source attribution (FR-4)
- Excerpt selection, `SourceAttribution` building (using corrected citations), display formatting helpers.
- **Gate:** `pytest -q tests/test_attribution.py` (AC-5.1 to AC-5.3).

#### Phase 6: Streamlit UI (FR-5)
- `app.py`, with dependency injection so tests can supply a fake pipeline.
- **Gate:** `pytest -q tests/test_app.py` (AC-6.1 to AC-6.3). Then run `streamlit run app.py`, complete the §11 manual checklist, and record the results.

#### Phase 7: Privacy hardening (FR-6)
- `privacy.py`, `.streamlit/config.toml`, env hardening, network-guard fixture, `docs/NETWORK.md`.
- **Gate:** `pytest -q tests/test_privacy.py` (AC-7.1, AC-7.2 unit variant). Then `pytest -q -m integration tests/test_privacy.py` with Ollama running.

#### Phase 8: Eval data, calibration, latency, then FREEZE
- Ask the user to choose and approve the corpus (§8.2). Draft `eval/questions.jsonl` (≥100 questions) and **pause for the user's review and approval**.
- `eval/metrics.py` (with unit tests), `eval/build_verifier_set.py`, `eval/calibrate.py`. Calibrate on **dev only** and write `results/grounding_calibration.json` (§7.4.6).
- `timing.py` instrumentation and `scripts/bench_latency.py --system PROD` for both profiles.
- **Freeze the product:**
  - set `rag_assistant.__version__ = "1.0.0"`
  - write the `config.yaml` SHA-256 to `results/product_freeze.json`
  - tag the commit `product-v1.0.0` if git is used
- **Gate:** `pytest -q tests/test_metrics.py tests/test_timing.py`. The calibration and latency files exist. All unit tests are green.

### PART B: Build the keyword-search assistant

#### Phase 9 (§7.9): Keyword-search documentation assistant
- `src/keyword_assistant/` (BM25 index, pipeline, CLI), `keyword_app.py`.
- **Gate:** `pytest -q tests/test_keyword_assistant.py` (AC-8.1 to AC-8.4). Integration: `python -m keyword_assistant.cli ask "<question>"` works against the real Ollama. Run `scripts/bench_latency.py --system KW`.

### PART C: Independent evaluation

#### Phase 10: Evaluation harness and judges
- Write and freeze `eval/PROTOCOL.md` (§8.1). Install the `[eval]` extras. Ask the user to approve pulling the Granite judge and Granite Guardian models (§4.3) and confirm their exact tags.
- `generate_outputs.py`, `blind.py`, `judges/reference.py`, `judges/ragas_judge.py`, `judges/guardian_judge.py`, `label_app.py`, `stats.py`, `report.py`.
- **Gate:**
  - `pytest -q tests/test_eval_stats.py tests/test_blind.py tests/test_judges.py`:
    - McNemar, Wilcoxon, bootstrap and κ checked against hand-computed or SciPy reference values
    - blinding hides system names
    - judge parsers handle every output format
  - A **dev-split dry run** of the full pipeline (all four systems, all automatic judges) completes under the network guard.

#### Phase 11: Final evaluation run (test split, once)
- Run stages 1–3 on the **test** split. Pause for the **user to do the human labelling** in `label_app.py` (and the optional second annotator).
- Then run judge validation and the report (stages 4–5).
- **Gate:** `results/eval_<run>_report.md` exists, with all the sections from §8.6–8.7 and the protocol hash.

#### Phase 12: Docs & final verification
- Write the README:
  - What it is
  - Privacy model
  - Setup (Windows commands, `.venv`)
  - Usage (both apps)
  - Configuration
  - How the grounding checks work
  - How to reproduce the evaluation and benchmarks
  - **Results:** copied or linked from the generated reports, with the hardware, model and n stated
  - Limitations: no OCR; English-centric checker; test set of 60; judges are imperfect, see their κ
  - Pickle security note
- **Gate:** the §13 checklist is fully ticked. `pytest -q` passes. `pytest -q -m integration` passes or is skipped, and the skips are reported.

---

## 11. Manual UI verification checklist (Phase 6 and Phase 12)
- [ ] App starts at `http://127.0.0.1:8501` with no errors in the console.
- [ ] With Ollama stopped: a friendly "Ollama isn't running" message, no stack trace.
- [ ] Upload 1 PDF, 1 MD, 1 TXT and 1 `.py` → Index → the ingest report lists all 4. Chunk count shown.
- [ ] Uploading `.exe` or a disallowed type → a clear rejection message.
- [ ] Ask an answerable question → the draft streams, then the checked answer appears with `[S#]` markers and ✅/🔁/⚠️ sentence markers. The Sources expanders show filename + page (PDF) or lines (text) + excerpt + cited ✓.
- [ ] Each excerpt can be found verbatim in the "show full chunk" text.
- [ ] "Why this verdict?" shows the C1, C2 and C3 results per sentence.
- [ ] Ask an unanswerable question → "I could not find the answer in the provided documents." (or a pre-gate not-found) with no invented content.
- [ ] Change the chunk size → "Reindex required" appears. Reindex → the status updates.
- [ ] Restart the app → the index loads from disk without re-embedding (the log says "loaded index").
- [ ] Timings caption visible.
- [ ] The keyword app (`streamlit run keyword_app.py`) also starts, answers and shows sources.

---

## 12. Test matrix

| Area (user-required in bold) | Test file | Key cases |
|---|---|---|
| **Chunk metadata** | `test_ingest.py`, `test_chunking.py` | PDF 1-based pages via sentinel words; line ranges match text; all §5.1 keys present; deterministic chunk_id |
| **Persistence / reloading** | `test_index.py` | save → load in a subprocess → identical results; manifest round-trip; staleness on file change, model change, splitter change |
| **Source attribution** | `test_attribution.py`, `test_citations.py` | excerpt is a verbatim substring; invalid `[S#]` recorded; corrected citations displayed; page vs lines display; `cited` flags |
| **Retrieval** | `test_retrieval.py`, `test_keyword_assistant.py` | a known query returns the expected chunk in the top-k (deterministic fakes or integration); BM25 finds an exact-keyword chunk; identical chunk sets |
| **Unsupported questions** | `test_generate.py`, `test_policy.py` | pre-gate returns not_found with 0 LLM calls; sentinel variants → not_found; policy abstains after a failed retry |
| **Metric calculations** | `test_metrics.py`, `test_eval_stats.py` | hit@k, recall@k, MRR, key-fact normalization, hallucination labels, relative reduction, bootstrap CI (seeded), McNemar, Wilcoxon, Cohen's κ |
| Grounding checks | `test_sentences.py`, `test_heuristics.py`, `test_checker.py`, `test_lettuce_integration.py` | every verdict-table row; re-attribution; call-B skip; real-model perturbation test |
| Keyword assistant | `test_keyword_assistant.py` | AC-8.1 to AC-8.4, including import isolation |
| Evaluation harness | `test_blind.py`, `test_judges.py` | blinding hides system names; judge output parsing; LettuceDetect never imported by `eval/judges` |
| Privacy | `test_privacy.py` | non-loopback URL rejected; network guard during the product, keyword and eval paths |
| UI | `test_app.py` | AppTest render; empty index message; answer + markers + expanders; Ollama-down message; filename sanitization |
| Timing | `test_timing.py` | stage timers; percentile function |

Integration tests: `pytest -m integration` (needs Ollama plus models; auto-skipped with a reason otherwise).

---

## 13. Final verification checklist (definition of done)
- [ ] All acceptance criteria are met and mapped to passing tests (list them in the final report).
- [ ] `pytest -q` is all green. `pytest -q -m integration` is green or explicitly reported as skipped with the reason.
- [ ] LettuceDetect runs in the product, and both the cited-text check and the retrieved-chunks check are visible in the UI.
- [ ] The product was frozen (`results/product_freeze.json`) **before** the keyword assistant was built and before any test-split run.
- [ ] `eval/PROTOCOL.md` was frozen before the test run, and its hash appears in the report.
- [ ] The evaluation used blinded outputs, judges independent of the product (no LettuceDetect), human labels, judge-validation κ, paired tests and CIs.
- [ ] `docs/NETWORK.md` is complete. The network-guard tests pass, including the eval variant.
- [ ] The latency benchmark was run for both systems and both profiles. The report states which metric meets or misses the 2 s target.
- [ ] README results match the generated files exactly. No number appears that isn't in `results/`.
- [ ] Any claims in the style of the original description ("X% fewer hallucinations", "sub-2 s") are **rewritten to match the measured numbers**, with the metric, n, judges and hardware stated.

---

## 14. Risks & mitigations
| Risk | Mitigation |
|---|---|
| 8B model plus KV cache spills out of 6 GB VRAM → slow | `num_ctx 4096`, LettuceDetect on CPU, `fast` profile, check `ollama ps`; staged evaluation |
| Two LettuceDetect calls add latency | Skip call B when every sentence passes C2; measure and report the skip rate |
| Ollama silently truncates long prompts | Prompt-size guard (§7.3 step 5), explicit `num_ctx` |
| LettuceDetect over- or under-flags | Calibrate on dev; the flag tier highlights instead of hiding; report precision and recall |
| Circular evaluation (judging with the product's own checker) | LettuceDetect banned from judges; a test enforces it |
| LLM-judge bias or noise | A different model family (Granite) from the generator; two automatic judges; human labels; κ reported |
| Small test set → noisy comparison | n=60 test questions, paired tests, CIs, a pre-registered decision rule, honest wording |
| Baseline deliberately weakened | KW shares the prompt, LLM, chunks and k; only retrieval and checks differ |
| Hidden network calls from eval libraries | `RAGAS_DO_NOT_TRACK`, pre-cached tokenizers, network guard on the eval path |
| FAISS pickle deserialization | Only load self-created indexes; documented |
| Windows encoding and path issues | Encoding fallbacks; `pathlib`; forward-slash `source` keys |
| Library API drift (LangChain, RAGAS change often) | Pin with `requirements.lock`; follow the installed docs; log in DECISIONS.md |
| Scanned PDFs have no text | Detect and warn; OCR is out of scope |

---

