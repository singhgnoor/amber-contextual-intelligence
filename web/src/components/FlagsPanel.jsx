import React, { useState } from "react";
import { api } from "../api.js";
import { Chip, Confidence, Sources } from "./Bits.jsx";

const ROLES = ["SITE_MANAGER", "PROCUREMENT_LEAD", "ENGINEER_OF_RECORD", "MEP_COORDINATOR", "PLANNER", "SITE_ENGINEER"];

export default function FlagsPanel({ flags, elementsById, onFocus, raisesBySource = {}, onChanged }) {
  if (!flags.length) return <div className="empty"><p>No open flags.</p></div>;
  return (
    <div>
      <p className="sub">Most severe first. Every flag cites its evidence.</p>
      {flags.map((f) => (
        <div key={f.id} className="card clickable" onClick={() => onFocus(f)}>
          <div className="card-head">
            <span><span className="mono">{f.id}</span> · <b className="mono">{f.code}</b></span>
            <Chip status={f.severity} />
          </div>
          <p>{f.message}</p>
          {f.suggested_action && <p className="sub">→ {f.suggested_action}</p>}
          <div className="row" style={{ justifyContent: "space-between", marginTop: 6 }}>
            <span className="sub">{f.element_id ? elementsById[f.element_id]?.tag : "no element"}</span>
            <Confidence value={f.confidence} />
          </div>
          <details className="breakdown" onClick={(e) => e.stopPropagation()}><summary>Sources ({f.citations.length})</summary><Sources sources={f.citations} /></details>
          {(raisesBySource[f.id] || []).map((r) => (
            <p key={r.id} className="sub raised-note">Raised to {r.to_role.replaceAll("_", " ").toLowerCase()} · <Chip status={`raise_${r.status}`} /></p>
          ))}
          <RaiseForm flag={f} onChanged={onChanged} />
        </div>
      ))}
    </div>
  );
}

function RaiseForm({ flag, onChanged }) {
  const [to, setTo] = useState(ROLES[0]);
  const [by, setBy] = useState("SITE_ENGINEER");
  const [note, setNote] = useState("");
  const [state, setState] = useState(null);
  const send = async () => {
    setState("busy");
    try { await api.raiseFlag(flag.id, to, by, note || undefined); setState("done"); onChanged?.(); }
    catch (e) { setState(e.message); }
  };
  return (
    <details className="breakdown" onClick={(e) => e.stopPropagation()}>
      <summary>Raise to a person</summary>
      <div className="raise-form">
        <label className="field">To (role)<select value={to} onChange={(e) => setTo(e.target.value)}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></label>
        <label className="field">Raised by (role, never a name)<select value={by} onChange={(e) => setBy(e.target.value)}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></label>
        <input placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
        <div className="row" style={{ marginTop: 6 }}>
          <button className="btn" disabled={state === "busy"} onClick={send}>Raise as a heads-up</button>
          {state === "done" && <span className="sub">Queued for Amber.</span>}
          {state && !["busy", "done"].includes(state) && <span className="err">{state}</span>}
        </div>
      </div>
    </details>
  );
}
