import React, { useState } from "react";
import { api } from "../api.js";
import { Chip, Confidence, Sources } from "./Bits.jsx";
import { flagLabel, plainRule, roleLabel, roleLower, tagOf } from "../labels.js";

const ROLES = ["SITE_MANAGER", "PROCUREMENT_LEAD", "ENGINEER_OF_RECORD", "MEP_COORDINATOR", "PLANNER", "SITE_ENGINEER"];
const RANK = { critical: 0, warning: 1, info: 2 };
// Within one severity, what is wrong with the thing itself leads; a late delivery of it comes after.
const LATER = new Set(["LATE_DELIVERY"]);
const byWorst = (a, b) => RANK[a.severity] - RANK[b.severity] || LATER.has(a.code) - LATER.has(b.code);

// One card per piece of equipment (or "General" for problems not tied to one), worst problem first.
export function groupFlags(flags) {
  const groups = {};
  flags.forEach((f) => { const k = tagOf(f.element_id) || "General"; (groups[k] ||= []).push(f); });
  return Object.entries(groups)
    .map(([tag, items]) => ({ tag, items: items.sort(byWorst) }))
    .sort((a, b) => RANK[a.items[0].severity] - RANK[b.items[0].severity] || (a.tag === "General") - (b.tag === "General") || b.items.length - a.items.length);
}

export default function FlagsPanel({ flags, onFocus, raisesBySource = {}, onChanged }) {
  if (!flags.length) return <div className="empty"><p>No open problems.</p></div>;
  const groups = groupFlags(flags);
  return (
    <div>
      <p className="sub">{flags.length} open problems across {groups.length} items, worst first. Tap an item for every problem,
        its evidence and who to tell.</p>
      <details className="breakdown" style={{marginBottom: 16}}><summary>How confidence is calculated</summary><p>Sure / Likely / Check this: how strong Amber's evidence is for each problem (85% or more, 60 to 85%,
        under 60%). Hover it for the number.</p></details>
      {groups.map((g) => {
        const top = g.items[0];
        return (
          <div key={g.tag} className={`card group sev-${top.severity}`}>
            <div className="card-head clickable" onClick={() => onFocus(top)}>
              <b>{g.tag}</b>
              <Chip status={top.severity} />
            </div>
            {/* One line per item: the worst problem and what to do. The rest opens on tap. */}
            <p className="one-line" title={plainRule(top.message)}><b>{flagLabel(top.code)}:</b> {plainRule(top.message)}</p>
            <details className="breakdown">
              <summary>{g.items.length} {g.items.length === 1 ? "problem" : "problems"} · Evidence &amp; actions</summary>
              {top.suggested_action && <p className="next">Next step: {top.suggested_action}</p>}
              {g.items.map((f) => <FlagRow key={f.id} f={f} onFocus={onFocus} raises={raisesBySource[f.id] || []} onChanged={onChanged} />)}
            </details>
          </div>
        );
      })}
    </div>
  );
}

function FlagRow({ f, onFocus, raises, onChanged }) {
  return (
    <div className="flag-row clickable" onClick={() => onFocus(f)}>
      <div className="card-head">
        <span className="card-title">{flagLabel(f.code)}</span>
        <Confidence value={f.confidence} />
      </div>
      <p>{plainRule(f.message)}</p>
      {f.suggested_action && <p className="next">Next step: {f.suggested_action}</p>}
      {raises.map((r) => (
        <p key={r.id} className="sub raised-note">Sent to {roleLower(r.to_role)} · <Chip status={`raise_${r.status}`} /></p>
      ))}
      <div className="row details-row" onClick={(e) => e.stopPropagation()}>
        <details className="breakdown"><summary>Evidence ({f.citations.length})</summary><Sources sources={f.citations} /></details>
        <RaiseForm flag={f} onChanged={onChanged} />
      </div>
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
    <details className="breakdown">
      <summary>Tell someone</summary>
      <div className="raise-form">
        <label className="field">Send to<select value={to} onChange={(e) => setTo(e.target.value)}>{ROLES.map((r) => <option key={r} value={r}>{roleLabel(r)}</option>)}</select></label>
        <label className="field">From (your role)<select value={by} onChange={(e) => setBy(e.target.value)}>{ROLES.map((r) => <option key={r} value={r}>{roleLabel(r)}</option>)}</select></label>
        <input placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
        <div className="row" style={{ marginTop: 6 }}>
          <button className="btn" disabled={state === "busy"} onClick={send}>Send heads-up</button>
          {state === "done" && <span className="sub">Will be sent.</span>}
          {state && !["busy", "done"].includes(state) && <span className="err">{state}</span>}
        </div>
      </div>
    </details>
  );
}
