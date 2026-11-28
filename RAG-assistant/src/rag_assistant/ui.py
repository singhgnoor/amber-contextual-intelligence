"""Streamlit UI for the main product (FR-5). `app.py` calls main().

Dependency injection: tests put a services object into st.session_state["services"] before
the first run; otherwise RealServices (Ollama + FAISS + LettuceDetect) is used.
"""

from __future__ import annotations

import html
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import streamlit as st

from .attribution import sentence_marker, source_title
from .config import AppConfig, load_config

log = logging.getLogger("rag_assistant.app")

SERVICES_KEY = "services"
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
NO_DOCS_MSG = "No documents indexed yet. Upload files and click Index."


# -- uploads ------------------------------------------------------------------------------
def sanitize_filename(name: str, allowed_exts: list[str]) -> tuple[str | None, str | None]:
    """(safe_name, None) or (None, reason). Strips paths, rejects '..', keeps the extension."""
    base = re.split(r"[\\/]", name or "")[-1].strip()
    base = re.sub(r'[<>:"|?*\x00-\x1f]', "_", base)
    if not base or ".." in base or base.strip(".") == "":
        return None, "invalid file name"
    stem, ext = os.path.splitext(base)
    if not stem:
        return None, "invalid file name"
    if ext.lower() not in allowed_exts:
        return None, f"file type '{ext or '(none)'}' is not allowed"
    if stem.upper() in WINDOWS_RESERVED:
        stem = "_" + stem
    return stem + ext, None


def save_uploads(files, docs_dir: Path, cfg: AppConfig) -> tuple[list[str], list[tuple[str, str]]]:
    saved, rejected = [], []
    docs_dir.mkdir(parents=True, exist_ok=True)
    limit = cfg.ingest.max_file_mb * 1024 * 1024
    for f in files or []:
        safe, why = sanitize_filename(f.name, cfg.ingest.extensions)
        if safe is None:
            rejected.append((f.name, why))
            continue
        data = f.getvalue()
        if len(data) > limit:
            rejected.append((f.name, f"file too large (> {cfg.ingest.max_file_mb} MB)"))
            continue
        (docs_dir / safe).write_bytes(data)
        saved.append(safe)
    return saved, rejected


# -- services -----------------------------------------------------------------------------
@dataclass
class IndexStatus:
    exists: bool
    stale: bool
    reason: str
    n_files: int = 0
    n_chunks: int = 0
    built_at: str | None = None
    splitter: dict = field(default_factory=dict)


class UIError(RuntimeError):
    """An error with a user-facing message (no stack trace in the UI)."""


@st.cache_resource(show_spinner=False)
def _cached_embeddings(emb_cfg_json: str):
    from .config import EmbeddingsCfg
    from .embeddings import make_embeddings

    return make_embeddings(EmbeddingsCfg.model_validate_json(emb_cfg_json))


@st.cache_resource(show_spinner="Loading the grounding-check model (LettuceDetect)…")
def _cached_detector(model: str, device: str):
    from .grounding.lettuce import get_detector

    return get_detector(model, device)


@st.cache_resource(show_spinner=False)
def _cached_llm(cfg_json: str, profile: str):
    from .llm import make_llm

    return make_llm(AppConfig.model_validate_json(cfg_json), profile)


@st.cache_resource(show_spinner="Loading index…")
def _cached_vectorstore(index_dir: str, created_at: str, emb_cfg_json: str):
    from .index import load_vectorstore

    vs = load_vectorstore(Path(index_dir), _cached_embeddings(emb_cfg_json))
    log.info("loaded index from %s (built %s)", index_dir, created_at)
    return vs


class RealServices:
    def _emb(self, cfg: AppConfig):
        return _cached_embeddings(cfg.embeddings.model_dump_json())

    def index_status(self, cfg: AppConfig) -> IndexStatus:
        from .index import is_stale, read_manifest

        idx = cfg.resolve(cfg.paths.index_dir)
        m = read_manifest(idx)
        stale, reason = is_stale(cfg)
        if m is None:
            return IndexStatus(False, True, reason)
        return IndexStatus(True, stale, reason, len(m.get("files", {})), m.get("n_chunks", 0),
                           m.get("created_at"), m.get("splitter", {}))

    def build_index(self, cfg: AppConfig, progress):
        from .index import build_index

        state = build_index(cfg, self._emb(cfg), progress=progress)
        _cached_vectorstore.clear()
        return state

    def ollama_status(self, cfg: AppConfig) -> tuple[bool, dict[str, bool]]:
        from .envcheck import model_present, ollama_tags

        tags = ollama_tags(cfg.llm.base_url, timeout=2.0)
        needed = [cfg.llm.active.model, cfg.embeddings.model]
        if tags is None:
            return False, {m: False for m in needed}
        return True, {m: model_present(m, tags) for m in needed}

    def lettuce_status(self, cfg: AppConfig) -> tuple[bool, str, str]:
        from .grounding.lettuce import LettuceUnavailable

        try:
            det = _cached_detector(cfg.grounding.lettuce_model, cfg.grounding.device)
            return True, str(det.device), ""
        except LettuceUnavailable as e:
            return False, cfg.grounding.device, str(e)

    def pipeline(self, cfg: AppConfig):
        from .generate import RAGPipeline
        from .grounding.checker import GroundingChecker
        from .grounding.lettuce import LettuceUnavailable
        from .index import read_manifest
        from .retrieval import DenseRetriever

        try:
            det = _cached_detector(cfg.grounding.lettuce_model, cfg.grounding.device)
        except LettuceUnavailable as e:
            raise UIError(str(e)) from e
        idx = cfg.resolve(cfg.paths.index_dir)
        m = read_manifest(idx)
        if m is None:
            raise UIError(NO_DOCS_MSG)
        vs = _cached_vectorstore(str(idx), m["created_at"], cfg.embeddings.model_dump_json())
        emb = self._emb(cfg)
        checker = GroundingChecker(cfg.grounding, det, emb)
        llm = _cached_llm(cfg.model_dump_json(), cfg.llm.profile)
        return RAGPipeline(cfg, DenseRetriever(vs, emb), llm, checker)


# -- rendering helpers ------------------------------------------------------------------------
def sentence_html(check) -> str:
    """One answer sentence with its marker; unsupported sentences highlighted. HTML-escaped."""
    text = html.escape(check.display)
    if check.verdict == "unsupported":
        return f'<mark title="Not supported by the sources">{text}</mark> ⚠️'
    if check.verdict == "mis_cited":
        if check.corrected_labels:
            return f'{text} <span title="Citation corrected">🔁</span>'
        return f'{text} <span title="Source unclear">⚠️ <i>source unclear</i></span>'
    mark = sentence_marker(check.verdict)
    return f"{text} {mark}" if mark else text


def answer_html(answer) -> str:
    """The checked answer with per-sentence markers, keeping the line structure.
    Everything that came from the LLM is HTML-escaped before it is shown."""
    if answer.verification is None or answer.status in ("not_found", "abstained_unverified", "error"):
        return html.escape(answer.text).replace("\n", "  \n")
    from .grounding.policy import REMOVED_NOTE
    from .grounding.sentences import prepare

    raw = answer.raw_text
    sents, _ = prepare(raw)
    checks = {c.index: c for c in answer.verification.sentences}
    drop = REMOVED_NOTE in answer.notes
    out, pos = [], 0
    for s in sents:
        out.append(html.escape(raw[pos:s.orig_start]))
        c = checks.get(s.index)
        if c is None:
            out.append(html.escape(s.text))
        elif not (drop and c.verdict == "unsupported"):
            out.append(sentence_html(c))
        pos = s.orig_end
    out.append(html.escape(raw[pos:]))
    text = re.sub(r"\n{3,}", "\n\n", "".join(out).strip())
    return text.replace("\n", "  \n")


STATUS_BANNERS = {
    "answered": ("success", "✅ Supported by sources"),
    "answered_flagged": ("warning", "⚠️ Some statements may not be supported"),
    "abstained_unverified": ("error", "⛔ I couldn't produce an answer I can verify from the documents."),
    "not_found": ("info", "No supporting passage was found in the indexed documents."),
}


def render_answer(answer) -> None:
    if answer.status == "error":
        st.error(answer.text)
        return
    kind, msg = STATUS_BANNERS.get(answer.status, ("info", ""))
    getattr(st, kind)(msg)
    st.markdown(answer_html(answer), unsafe_allow_html=True)
    for n in answer.notes:
        st.caption(n)
    if answer.retried:
        st.caption("The first draft failed the grounding checks and was regenerated with a stricter prompt.")

    if answer.sources:
        st.subheader("Sources")
    for i, s in enumerate(answer.sources):
        with st.expander(source_title(s), expanded=s.cited):
            if s.section:
                st.caption(s.section)
            st.markdown(f"<mark>{html.escape(s.excerpt)}</mark>", unsafe_allow_html=True)
            if st.toggle("show full chunk", key=f"full_{i}_{s.chunk_id}"):
                st.code(s.text, language=None, wrap_lines=True)

    if answer.verification is not None:
        ver = answer.verification
        with st.expander("Why this verdict?"):
            st.caption(f"risk = {ver.risk:.2f} · call B (retrieved chunks) "
                       f"{'skipped' if ver.retrieved_check_skipped else 'ran'}"
                       f"{' · context truncated' if ver.truncated else ''}")
            rows = []
            for c in ver.sentences:
                rows.append({
                    "#": c.index + 1, "verdict": c.verdict,
                    "C1 citation valid": c.citation_valid if c.is_factual else None,
                    "C2 vs cited": c.supported_by_cited if c.is_factual else None,
                    "C3 vs retrieved": c.supported_by_retrieved,
                    "corrected": ", ".join(c.corrected_labels or []),
                    "sentence": c.text, "reasons": "; ".join(c.reasons),
                })
            st.dataframe(rows, hide_index=True, width="stretch")

    t = answer.timings_ms
    parts = []
    for key, label in (("embed", "embed"), ("search", "search"), ("ttft", "TTFT"), ("generate", "generation"),
                       ("verify", "checks"), ("total", "total")):
        if t.get(key) is not None:
            parts.append(f"{label} {t[key]:.0f} ms")
    st.caption("Timings: " + " · ".join(parts) + (" · retried" if answer.retried else ""))


# -- page ---------------------------------------------------------------------------------------
def _session_cfg(base: AppConfig, ov: dict) -> AppConfig:
    from .config import _deep_merge

    try:
        return AppConfig.model_validate(_deep_merge(base.model_dump(), ov))
    except Exception as e:  # noqa: BLE001 - invalid sidebar combination
        st.sidebar.error(f"Invalid settings: {e}")
        return base


def sidebar(base: AppConfig, svc) -> AppConfig:
    sb = st.sidebar
    sb.header("Settings")
    profiles = list(base.llm.profiles)
    profile = sb.selectbox("Model profile", profiles, index=profiles.index(base.llm.profile),
                           format_func=lambda p: f"{p} ({base.llm.profiles[p].model})")
    top_k = sb.number_input("Top-k chunks", 1, 12, base.retrieval.top_k)
    size = sb.number_input("Chunk size (chars)", 100, 4000, base.splitter.chunk_size, step=50)
    overlap = sb.number_input("Chunk overlap (chars)", 0, 2000, base.splitter.chunk_overlap, step=10)
    cfg = _session_cfg(base, {"llm": {"profile": profile}, "retrieval": {"top_k": int(top_k)},
                              "splitter": {"chunk_size": int(size), "chunk_overlap": int(overlap)}})

    sb.subheader("Index")
    stt = svc.index_status(cfg)
    if not stt.exists:
        sb.write("No index yet.")
    else:
        built = stt.built_at
        try:
            built = datetime.fromisoformat(built).astimezone().strftime("%Y-%m-%d %H:%M") if built else "?"
        except ValueError:
            pass
        sb.write(f"Files: {stt.n_files} · Chunks: {stt.n_chunks}")
        sb.write(f"Last built: {built}")
        sb.write(f"Stale: {'yes' if stt.stale else 'no'}" + (f" — {stt.reason}" if stt.stale else ""))
        if stt.splitter and (stt.splitter.get("chunk_size") != cfg.splitter.chunk_size
                             or stt.splitter.get("chunk_overlap") != cfg.splitter.chunk_overlap):
            sb.warning("Reindex required (chunk settings changed)")

    sb.subheader("Ollama")
    ok, models = svc.ollama_status(cfg)
    if not ok:
        sb.error("Not reachable at " + cfg.llm.base_url)
    else:
        sb.write("Reachable at " + cfg.llm.base_url)
        for m, present in models.items():
            sb.write(("✅ " if present else "❌ ") + m)

    sb.subheader("Grounding checks")
    lok, device, msg = svc.lettuce_status(cfg)
    if lok:
        sb.write(f"LettuceDetect loaded · device: {device}")
    else:
        sb.error(msg)
    st.session_state["_status"] = {"index": stt, "ollama": (ok, models), "lettuce": (lok, device, msg)}
    return cfg


def main() -> None:
    from .privacy import harden_env

    harden_env()
    st.set_page_config(page_title="Local Docs Assistant", page_icon="📄", layout="wide")
    svc = st.session_state.get(SERVICES_KEY)
    if svc is None:
        svc = st.session_state[SERVICES_KEY] = RealServices()
    try:
        base = st.session_state.get("_base_cfg") or load_config()
    except ValueError as e:  # e.g. a non-loopback base_url: refuse to start
        st.error(f"Configuration error, refusing to start: {e}")
        st.stop()
    cfg = sidebar(base, svc)
    status = st.session_state["_status"]

    st.title("📄 Local Documentation Assistant")
    st.caption("Answers come only from your indexed documents. Everything runs locally.")

    # upload + index
    with st.container(border=True):
        files = st.file_uploader("Add documents", accept_multiple_files=True,
                                 type=[e.lstrip(".") for e in cfg.ingest.extensions])
        if files and st.button("Save uploaded files"):
            saved, rejected = save_uploads(files, cfg.resolve(cfg.paths.docs_dir), cfg)
            if saved:
                st.success("Saved: " + ", ".join(saved))
            for name, why in rejected:
                st.error(f"Rejected {name}: {why}")
        if st.button("Index / Reindex", type="primary"):
            bar = st.progress(0.0, text="Starting…")
            try:
                state = svc.build_index(cfg, lambda f, msg: bar.progress(min(1.0, f), text=msg))
            except Exception as e:  # noqa: BLE001
                log.exception("indexing failed")
                from .llm import friendly_error
                st.error(friendly_error(e, cfg.embeddings.model))
                state = None
            if state is not None:
                bar.progress(1.0, text="Done")
                st.session_state["_ingest_report"] = (state.report, len(state.chunks))
                st.session_state.pop("last_answer", None)
                st.rerun()
        rep = st.session_state.get("_ingest_report")
        if rep:
            report, n_chunks = rep
            with st.expander(f"Ingest report: {len(report.files_ok)} files, {n_chunks} chunks", expanded=True):
                for f in report.files_ok:
                    st.write("✅ " + f)
                for src, why in report.skipped:
                    st.write(f"⏭️ {src}: {why}")
                for src, w in report.warnings:
                    st.warning(f"{src}: {w}")

    stt = status["index"]
    if not stt.exists:
        st.info(NO_DOCS_MSG)
    elif stt.stale:
        st.warning(f"The index is out of date ({stt.reason}). Click **Index / Reindex** to rebuild it.")

    ollama_ok, models = status["ollama"]
    if not ollama_ok:
        st.error("Ollama isn't running. Start it (open the Ollama app or run `ollama serve`) and retry.")
    for m, present in models.items():
        if ollama_ok and not present:
            st.error(f"Model `{m}` isn't installed. Run: `ollama pull {m}`.")
    lok, _, lmsg = status["lettuce"]
    if not lok:
        st.error(lmsg)

    with st.form("ask", clear_on_submit=False):
        q = st.text_input("Question", placeholder="Ask something about your documents…")
        submitted = st.form_submit_button("Ask", disabled=not (stt.exists and lok))
    if submitted and q.strip():
        draft = st.empty()
        tokens: list[str] = []

        def on_token(t: str) -> None:
            tokens.append(t)
            if cfg.ui.stream:
                draft.markdown("**Draft — checking against sources…**\n\n" + html.escape("".join(tokens)))

        try:
            pipe = svc.pipeline(cfg)
            with st.spinner("Answering…"):
                ans = pipe.ask(q.strip(), on_token=on_token, top_k=cfg.retrieval.top_k,
                               on_status=lambda m: draft.info(m))
        except UIError as e:
            ans = None
            st.error(str(e))
        except Exception as e:  # noqa: BLE001 - never show a stack trace
            log.exception("question failed")
            from .llm import friendly_error
            ans = None
            st.error(friendly_error(e, cfg.llm.active.model))
        draft.empty()
        if ans is not None:
            st.session_state["last_answer"] = ans
    ans = st.session_state.get("last_answer")
    if ans is not None:
        render_answer(ans)
