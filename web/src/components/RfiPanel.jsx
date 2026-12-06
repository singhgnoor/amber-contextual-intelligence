import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { Confidence, Sources } from "./Bits.jsx";
import { roleLabel, roleLower } from "../labels.js";

// Requests for information. Amber answers from the records only when it can show the source; otherwise the RFI goes
// to the site manager (an RFI_OPEN flag, raised through the outbox for Amber to deliver) and a person answers here.
const ASKERS = ["SITE_ENGINEER", "FOREMAN_ELEC", "FOREMAN_MECH", "MEP_COORDINATOR", "SITE_MANAGER"];
const ANSWERERS = ["SITE_MANAGER", "ENGINEER_OF_RECORD", "MEP_COORDINATOR", "PROJECT_MANAGER", "CONSULTANT_ELEC"];
const WHY = { not_found: "nothing in the records matches", insufficient: "the records found don't answer it",
  unverified: "its draft didn't pass the source check", low_confidence: "the records matched only loosely",
  unavailable: "no model available", asked_for_person: "a person was asked directly" };

export default function RfiPanel({ project, zones, elements, version, onChanged }) {
  const [question, setQuestion] = useState("");
  const [element, setElement] = useState("");
  const [zone, setZone] = useState("");
  const [neededBy, setNeededBy] = useState("");
  const [role, setRole] = useState(ASKERS[0]);
  const [askPerson, setAskPerson] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const [list, setList] = useState(null);
  const [tick, setTick] = useState(0);

  useEffect(() => { api.rfis(project).then((r) => setList(r.result)).catch((e) => setErr(e.message)); }, [project, version, tick]);
  const changed = () => { setTick((t) => t + 1); onChanged(); };

  const submit = async (e) => {
    e.preventDefault();
    if (question.trim().length < 5) { setErr("Write the question."); return; }
    setBusy(true); setErr(null);
    try {
      await api.raiseRfi(project, { question, raised_by_role: role, element: element || null, zone: zone || null,
        needed_by: neededBy || null, ask_person: askPerson, client_rfi_id: `web-${crypto.randomUUID()}` });
      setQuestion(""); changed();
    } catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  };

  return (
    <div>
      <div>
        {list && <p className="sub">{list.counts.open || 0} waiting for a person · {list.counts.answered || 0} answered</p>}
        {list?.rfis.map((r) => <RfiCard key={r.id} r={r} onChanged={changed} />)}
        {list && !list.rfis.length && <p className="sub">No questions yet.</p>}
      </div>
      <details className="card ask-box" open={list && !list.rfis.length}>
        <summary><b>+ Ask a question</b></summary>
        <form onSubmit={submit}>
        <p className="sub">Ask for a fact or a decision. Amber answers from the drawings, spec, orders and site decisions only when it
          can cite them. If it can't, the RFI goes to the site manager, and the answer comes back here.</p>
        <label className="field">Question
          <textarea rows={3} value={question} onChange={(e) => setQuestion(e.target.value)}
                    placeholder="e.g. Can we use a 35 kA switchboard for SB-2? / Can the riser door open outwards?" />
        </label>
        <div className="row">
          <label className="field" style={{ flex: 1 }}>About (optional)
            <select value={element} onChange={(e) => setElement(e.target.value)}>
              <option value="">(no item)</option>
              {elements.map((el) => <option key={el.id} value={el.tag}>{el.tag}</option>)}
            </select>
          </label>
          <label className="field" style={{ flex: 1 }}>Room (optional)
            <select value={zone} onChange={(e) => setZone(e.target.value)}>
              <option value="">(no room)</option>
              {[...zones].sort((a, b) => a.code.localeCompare(b.code)).map((z) => <option key={z.id} value={z.code}>{z.code} {z.name}</option>)}
            </select>
          </label>
        </div>
        <div className="row">
          <label className="field" style={{ flex: 1 }}>Asked by (role)
            <select value={role} onChange={(e) => setRole(e.target.value)}>{ASKERS.map((r) => <option key={r} value={r}>{roleLabel(r)}</option>)}</select>
          </label>
          <label className="field" style={{ flex: 1 }}>Needed by (optional)
            <input type="date" value={neededBy} onChange={(e) => setNeededBy(e.target.value)} />
          </label>
        </div>
        <label className="row sub" style={{ marginBottom: 10 }}>
          <input type="checkbox" checked={askPerson} onChange={(e) => setAskPerson(e.target.checked)} style={{ width: "auto" }} />
          Ask a person directly (skip Amber's answer)
        </label>
        <button className="btn primary" disabled={busy}>{busy ? "Checking the records…" : "Ask"}</button>
        {err && <p className="err">{err}</p>}
      </form>
      </details>
    </div>
  );
}

function RfiCard({ r, onChanged }) {
  const [answer, setAnswer] = useState("");
  const [role, setRole] = useState(ANSWERERS[0]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const act = async (fn) => {
    setBusy(true); setErr(null);
    try { await fn(); onChanged(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const byAmber = r.answered_by === "AMBER";
  const head = r.status === "open" ? ["Waiting for a person", "warn"]
    : byAmber ? ["Answered from the records", "ok"]
      : [`Answered by the ${roleLower(r.answered_by)}`, "info"];
  const raise = r.raises?.[0];
  return (
    <div className={`card ${r.status === "open" ? "raise critical" : ""}`}>
      <div className="card-head"><span className={`chip ${head[1]}`}>{head[0]}</span>
        <span className="sub">{[r.element, r.zone && `room ${r.zone}`].filter(Boolean).join(" · ")}</span></div>
      <p className="card-title">{r.question}</p>
      <p className="sub">Asked by the {roleLower(r.raised_by_role)} · {r.created_at.slice(0, 10)}
        {r.needed_by ? ` · needed by ${r.needed_by}` : ""}</p>
      {r.final_answer && <p className="callout info">{r.final_answer}</p>}
      {r.answered_by && !byAmber && r.amber_answer && <p className="sub">Amber had answered: {r.amber_answer}</p>}
      {r.status === "open" && <p className="sub">Amber didn't answer because {r.amber_reason || WHY[r.amber_status] || r.amber_status}.
        {raise ? ` Sent to the ${roleLower(raise.to_role)}.` : ""}</p>}
      {byAmber && <Confidence value={r.amber_confidence} />}
      {r.amber_sources?.length > 0 && (
        <details className="breakdown"><summary>{r.status === "open" ? "Closest records Amber found (not an answer)" : "Sources"} ({r.amber_sources.length})</summary>
          <Sources sources={r.amber_sources} /></details>
      )}
      {(r.status === "open" || byAmber) && (
        <div style={{ marginTop: 8 }}>
          <textarea rows={2} placeholder={byAmber ? "Answer differently (optional)" : "Your answer"} value={answer} onChange={(e) => setAnswer(e.target.value)} />
          <div className="row" style={{ marginTop: 6 }}>
            <select value={role} onChange={(e) => setRole(e.target.value)} style={{ width: "auto" }}>{ANSWERERS.map((x) => <option key={x} value={x}>{roleLabel(x)}</option>)}</select>
            <button className="btn primary" disabled={busy || !answer.trim()} onClick={() => act(() => api.answerRfi(r.id, answer, role))}>Answer</button>
            {byAmber && <button className="btn" disabled={busy} onClick={() => act(() => api.escalateRfi(r.id, r.raised_by_role))}>Ask a person anyway</button>}
            {err && <span className="err">{err}</span>}
          </div>
        </div>
      )}
    </div>
  );
}
