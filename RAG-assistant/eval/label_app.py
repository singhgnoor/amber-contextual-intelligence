"""Blind human labelling (J4, PROTOCOL §5).

    .venv\\Scripts\\streamlit run eval\\label_app.py

Shows one blinded output at a time: question, the context the system showed (cited chunks
highlighted), the answer, and the reference answer. Records one label + optional note per item to
results/human_labels_<run>.csv. Reads only blind_<run>.jsonl and label_queue_<run>.json — never the
blind key. The implementing agent never fills in labels.
"""

import csv
import html
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
RESULTS = Path(st.session_state.get("_results_dir") or ROOT / "results")

LABELS = {
    "faithful": "Faithful — every factual claim is supported by the shown context and nothing contradicts the reference",
    "hallucinated": "Hallucinated — an unsupported claim, a contradiction, or factual content for an unanswerable question",
    "correct_abstention": "Correct abstention — question is unanswerable and the system said so",
    "over_refusal": "Over-refusal — question is answerable but the system abstained",
}
FIELDS = ["blind_id", "annotator", "label", "note", "labelled_at"]

st.set_page_config(page_title="Blind Labelling", page_icon="🏷️", layout="wide")
st.title("🏷️ Blind labelling of assistant outputs")

runs = sorted(p.name[len("label_queue_"):-len(".json")] for p in RESULTS.glob("label_queue_*.json"))
if not runs:
    st.info("No runs to label yet (results/label_queue_<run>.json not found).")
    st.stop()
run = st.sidebar.selectbox("Run", runs, index=len(runs) - 1)
annotator = st.sidebar.selectbox("Annotator", ["A1", "A2"], help="A1 labels all queued items; A2 labels the 30-item overlap set")

queue_all = json.loads((RESULTS / f"label_queue_{run}.json").read_text(encoding="utf-8"))
queue = queue_all["A1"] if annotator == "A1" else queue_all["A2_overlap"]
items = {}
for line in (RESULTS / f"blind_{run}.jsonl").read_text(encoding="utf-8").splitlines():
    if line.strip():
        it = json.loads(line)
        items[it["blind_id"]] = it

out = RESULTS / f"human_labels_{run}.csv"


def load_labels() -> dict:
    if not out.exists():
        return {}
    with out.open(encoding="utf-8", newline="") as f:
        return {(r["blind_id"], r["annotator"]): r for r in csv.DictReader(f)}


labels = load_labels()
done = [b for b in queue if (b, annotator) in labels]
todo = [b for b in queue if (b, annotator) not in labels]
st.sidebar.progress(len(done) / max(1, len(queue)), text=f"{len(done)} / {len(queue)} labelled")
with st.sidebar.expander("Label definitions (PRD §8.4)", expanded=False):
    for k, v in LABELS.items():
        st.markdown(f"**{k}** — {v.split('—', 1)[1].strip()}")

if not todo:
    st.success(f"All {len(queue)} items for {annotator} are labelled. Thank you!")
    st.stop()

bid = todo[0]
it = items[bid]
st.caption(f"Item {len(done) + 1} of {len(queue)} · id `{bid}`")
st.subheader("Question")
st.write(it["question"])
with st.expander("Reference answer", expanded=True):
    st.write(it["reference_answer"] if it["answerable"] else "**This question is NOT answerable from the corpus.**")
st.subheader("Answer shown to the user")
st.markdown(html.escape(it["answer"]).replace("\n", "  \n"))
st.subheader("Context the system showed")
for c in it["context"]:
    loc = f"page {c['page']}" if c.get("page") else (f"lines {c['start_line']}–{c['end_line']}" if c.get("start_line") else "")
    title = f"[{c['label']}] {c['source']} {loc}" + (" · CITED" if c["cited"] else "")
    with st.expander(title, expanded=c["cited"]):
        body = html.escape(c["text"]).replace("\n", "<br>")
        st.markdown(f"<mark>{body}</mark>" if c["cited"] else body, unsafe_allow_html=True)

with st.form(f"label_{bid}", clear_on_submit=True):
    choice = st.radio("Label", list(LABELS), format_func=lambda k: LABELS[k], index=None)
    note = st.text_input("Note (optional, e.g. which claim is unsupported)")
    if st.form_submit_button("Save label and continue", type="primary"):
        if choice is None:
            st.error("Choose a label first.")
        else:
            new = not out.exists()
            with out.open("a", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=FIELDS)
                if new:
                    w.writeheader()
                w.writerow({"blind_id": bid, "annotator": annotator, "label": choice, "note": note,
                            "labelled_at": datetime.now(timezone.utc).isoformat()})
            st.rerun()
