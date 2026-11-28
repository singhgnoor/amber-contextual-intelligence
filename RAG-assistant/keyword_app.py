"""Streamlit entry point for the keyword-search assistant (baseline): `streamlit run keyword_app.py`.

Minimal page: upload, index, question, raw answer, source expanders. No grounding checks.
Tests inject a pipeline factory via st.session_state["kw_factory"].
"""

import logging

from rag_assistant.privacy import harden_env

harden_env()

import html  # noqa: E402

import streamlit as st  # noqa: E402

from keyword_assistant.bm25_index import get_or_build, is_stale, keyword_index_dir  # noqa: E402
from rag_assistant.config import load_config  # noqa: E402
from rag_assistant.ui import save_uploads, source_title  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

st.set_page_config(page_title="Keyword Docs Assistant", page_icon="🔎", layout="wide")
cfg = st.session_state.get("_base_cfg") or load_config()


def _default_factory(cfg, force=False):
    from keyword_assistant.pipeline import BM25Retriever, KeywordPipeline
    from rag_assistant.llm import make_llm

    idx, report, built = get_or_build(cfg, force=force)
    return KeywordPipeline(cfg, BM25Retriever(idx), make_llm(cfg)), report


factory = st.session_state.get("kw_factory") or _default_factory

st.title("🔎 Keyword-search Documentation Assistant")
st.caption("Baseline: BM25 keyword retrieval, same prompt and local model as the main assistant, "
           "no grounding checks.")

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
        with st.spinner("Building the keyword index…"):
            pipe, report = factory(cfg, force=True)
        st.session_state["kw_pipe"] = pipe
        if report is not None:
            st.success(f"Indexed {len(report.files_ok)} files.")
            for src, why in report.skipped:
                st.write(f"⏭️ {src}: {why}")

if "kw_factory" not in st.session_state:
    stale, reason = is_stale(cfg)
    if stale and not (keyword_index_dir(cfg) / "bm25_index.json").exists():
        st.info("No documents indexed yet. Upload files and click Index.")
    elif stale:
        st.warning(f"The keyword index is out of date ({reason}). Click **Index / Reindex**.")

with st.form("kw_ask"):
    q = st.text_input("Question", placeholder="Ask something about your documents…")
    submitted = st.form_submit_button("Ask")
if submitted and q.strip():
    pipe = st.session_state.get("kw_pipe")
    if pipe is None:
        pipe, _ = factory(cfg)
        st.session_state["kw_pipe"] = pipe
    draft = st.empty()
    toks: list[str] = []

    def on_token(t):
        toks.append(t)
        draft.markdown(html.escape("".join(toks)))

    st.session_state["kw_answer"] = pipe.ask(q.strip(), on_token=on_token)
    draft.empty()

ans = st.session_state.get("kw_answer")
if ans is not None:
    if ans.status == "error":
        st.error(ans.text)
    else:
        st.markdown(html.escape(ans.text).replace("\n", "  \n"))
        if ans.sources:
            st.subheader("Sources")
        for s in ans.sources:
            with st.expander(source_title(s).replace(" · score ", " · BM25 "), expanded=s.cited):
                st.markdown(f"<mark>{html.escape(s.excerpt)}</mark>", unsafe_allow_html=True)
        t = ans.timings_ms
        st.caption("Timings: " + " · ".join(f"{k} {v:.0f} ms" for k, v in t.items() if v is not None))
