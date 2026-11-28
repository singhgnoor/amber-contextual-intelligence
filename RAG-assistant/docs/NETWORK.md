# Network touchpoints

The product and the evaluation run fully offline once setup is complete. All model calls go to Ollama on a **loopback address**: `privacy.require_loopback` rejects any other `base_url` at config load. No document text, question or answer is ever sent off the machine. The only network access is the one-time setup downloads listed below. None of them sends document content.

| # | Touchpoint | When | Destination | What is sent | Offline afterwards |
|---|---|---|---|---|---|
| 1 | `pip install -e ".[dev]"` (core + dev), later `".[eval]"` | Setup (Phase 0; eval extras in Phase 10) | PyPI (`pypi.org`, `files.pythonhosted.org`) | Package names/versions, standard pip headers | Yes. Pinned in `requirements.lock`; nothing is fetched at runtime. |
| 2 | `ollama pull llama3.1:8b` | Before Phase 0 (done by the user) | Ollama registry (`registry.ollama.ai`) | Model name/tag | Yes. Ollama serves the model locally from its blob store. |
| 3 | `ollama pull llama3.2:3b` | Phase 0 (user approved) | Ollama registry | Model name/tag | Yes |
| 4 | `ollama pull nomic-embed-text` | Phase 0 (user approved) | Ollama registry | Model name/tag | Yes |
| 5 | LettuceDetect model `KRLabsOrg/lettucedect-base-modernbert-en-v1` via `scripts/check_env.py --download` | Phase 0 (user approved) | Hugging Face Hub (`huggingface.co`, CDN) | Repo id, file names, standard HTTP headers. Telemetry is disabled (`HF_HUB_DISABLE_TELEMETRY=1`). | Yes. `harden_env()` sets `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` as soon as the snapshot is in the local cache (filesystem check, done **before** any HF library is imported). |
| 6 | Granite instruct judge: `ollama pull granite4.2:8b` — RAGAS judge (J2) | Phase 10 (user approved, 2026-10-11) | Ollama registry | Model name/tag | Yes |
| 7 | Granite Guardian: `ollama pull granite4.1-guardian:8b` — groundedness judge (J3) | Phase 10 (user approved; the first attempt returned HTTP 503 from the registry and was retried once) | Ollama registry | Model name/tag | Yes |
| 7b | `ollama pull granite-embedding:30m` — embeddings for RAGAS answer relevancy only | Phase 10 (user approved) | Ollama registry | Model name/tag | Yes |
| 8 | `tiktoken` BPE files (`o200k_base`, `cl100k_base`, 5.3 MB) used by RAGAS | Phase 10 setup (user approved): pre-cached into `.cache/tiktoken/`; `eval/env.py` sets `TIKTOKEN_CACHE_DIR` to it | `openaipublic.blob.core.windows.net` | File name only | Yes. The eval-variant network-guard test (`test_privacy.py::test_eval_path_under_guard`) runs generation plus all judges with 0 blocked attempts. |
| 9 | Streamlit UI | Every run | **None.** The page and static assets are served by the local Streamlit server on `127.0.0.1:8501`. | — | `gatherUsageStats = false`; `server.address = "127.0.0.1"`; `toolbarMode = "minimal"` hides the cloud "Deploy" button. |
| 10 | uv documentation corpus: shallow sparse `git clone` of `astral-sh/uv` at tag `0.13.0` (`docs/`, `python/`) | Phase 8 (user chose the corpus) | `github.com` (plus `api.github.com` to look up the latest release tag) | Repository path / tag | Yes. The corpus is committed to `eval/corpus/`. |
| 11 | `pip install ragas` (`[eval]` extras) | Phase 10 (user approved) | PyPI | Package names | Yes (`requirements.lock` re-pinned). RAGAS usage analytics are disabled with `RAGAS_DO_NOT_TRACK=true`, and its OpenAI client is never configured. |
| 12 | Reading `ollama.com/library` pages to verify the judge tags | Phase 10 (agent web reads, no download) | `ollama.com` | Page URLs | — |

## Installed models (recorded 2026-10-10)

Ollama version **0.32.3**.

| Model | Ollama digest (sha256) | Size (bytes) | Format / quantisation | Parameters |
|---|---|---|---|---|
| `llama3.1:8b` | `46e0c10c039e019119339687c3c1757cc81b9da49709a3b3924863ba87ca666e` | 4,920,753,328 | gguf / Q4_K_M | 8.0B |
| `llama3.2:3b` | `a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72` | 2,019,393,189 | gguf / Q4_K_M | 3.2B |
| `nomic-embed-text:latest` | `0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f` | 274,302,450 | gguf / F16 | 137M |

LettuceDetect (Hugging Face, MIT): `KRLabsOrg/lettucedect-base-modernbert-en-v1`, snapshot `bbd77832f52f9bd87546a3924c032467921f5c34`. Files: `model.safetensors` 598,439,784 B, `tokenizer.json` 3,583,228 B, `tokenizer_config.json`, `special_tokens_map.json`, `config.json`, `README.md`, `.gitattributes`. It runs on CPU (`grounding.device: cpu`).

## Runtime safeguards
- **Loopback-only endpoints:** `llm.base_url`, `embeddings.base_url` and `eval.base_url` must be `127.0.0.1`, `localhost` or `::1`, or config loading fails ("refusing to start").
- **Environment hardening** (`privacy.harden_env()`, called first in `app.py`, the CLI and the eval scripts): `LANGCHAIN_TRACING_V2=false`, `LANGSMITH_TRACING=false`, `HF_HUB_DISABLE_TELEMETRY=1`, `RAGAS_DO_NOT_TRACK=true`, `ANONYMIZED_TELEMETRY=false`, plus `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` once the LettuceDetect snapshot is cached. Values the user has already set are not overridden.
- **Network guard** (`privacy.network_guard()`): patches `socket.socket.connect`, `connect_ex`, `socket.create_connection` and `socket.getaddrinfo` to block any non-loopback destination. Used by `tests/test_privacy.py`:
  - unit variant: ingest → index → reload → query → checks with fakes, plus the Streamlit app under AppTest
  - integration variant: real Ollama + LettuceDetect in a fresh process with the offline flags on
  - eval variant: added in Phase 10
- **Data at rest:** documents, the index and outputs are written only under `data/`, `results/` and local logs. Logs contain file names, chunk counts and timings, not document text.
- **Transitive clients:** `lettucedetect` (and later `ragas`) install the `openai` package. It is never configured or called, and the network guard would block it.

## Judge models (recorded 2026-10-11)

| Model | Ollama digest (sha256) | Size (bytes) | Quantisation |
|---|---|---|---|
| `granite4.2:8b` | `f586c02fdecdf151b656207c339aa003997345774a41768bac1fd6d2fb85913b` | 5,347,929,757 | Q4_K_M (8.8B) |
| `granite4.1-guardian:8b` | `f82c0882cec110279601307cdd632d868e29f16eaa59947bef51096e5f740492` | 6879320213 | — |
| `granite-embedding:30m` | `eb4c533ba6f7983afdc681a327251a34667340567bb160adfde1a3e07c468ec7` | 62,534,804 | F16 |

## Known issue found and fixed
- 2026-10-10 (Phase 6 manual run): on first start the app made 4 metadata requests to `huggingface.co/api/models/KRLabsOrg/lettucedect-base-modernbert-en-v1` (no document content). The cause: `HF_HUB_OFFLINE` was set after `huggingface_hub` had been imported. Fixed, and covered by `test_privacy.py::test_harden_env_does_not_import_hf_and_offline_takes_effect`. A later app start showed no `huggingface.co` requests.
