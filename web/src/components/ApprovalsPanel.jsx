import React, { useState } from "react";
import { api } from "../api.js";
import { Chip, Sources } from "./Bits.jsx";

const ROLES = ["ENGINEER_OF_RECORD", "PROJECT_MANAGER", "SITE_MANAGER", "CONSULTANT_ELEC", "PROCUREMENT_LEAD", "SITE_ENGINEER"];
const TYPE = { deviation_request: "Deviation request", hold_install: "Hold installation", drawing_revision: "Drawing revision",
  order_change: "Order change", resolve_contradiction: "Resolve contradiction", clarify: "Clarify", retake_photo: "Retake photo",
  vendor_notice: "Vendor notice" };

export default function ApprovalsPanel({ actions, onChanged }) {
  const [role, setRole] = useState(ROLES[0]);
  if (!actions.length) return <div className="empty"><p>Nothing is waiting for approval.</p></div>;
  return (
    <div>
      <p className="sub">Drafted by the agent, decided by people. Nothing is sent until someone approves it, and agents can't approve.</p>
      <label className="field">Deciding as (role, never a name)
        <select value={role} onChange={(e) => setRole(e.target.value)}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select>
      </label>
      {actions.map((a) => <ActionCard key={a.id} a={a} role={role} onChanged={onChanged} />)}
    </div>
  );
}

function ActionCard({ a, role, onChanged }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const decide = async (d) => {
    setBusy(true); setErr(null);
    try { await api.decide(a.id, d, role, note || undefined); onChanged(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const p = a.payload || {};
  return (
    <div className="card">
      <div className="card-head"><span className="chip info">{TYPE[a.type] || a.type}</span><span className="mono sub">{a.id}</span></div>
      <p className="card-title">{a.title}</p>
      {p.body && <p>{p.body}</p>}
      {p.approve_means && <p className="sub">Approve: {p.approve_means}. Reject: {p.reject_means}.</p>}
      {p.question && <p>{p.question}{p.options ? ` (${p.options.join(" / ")})` : ""}</p>}
      {p.verify_at_new_location?.length > 0 && <p className="sub">Verify at the new location: {p.verify_at_new_location.join("; ")}</p>}
      {a.type === "order_change" && <p className="mono">{p.po_number} L{p.line_no}: {p.from_qty} → {p.to_qty} {p.unit}</p>}
      <details className="breakdown"><summary>Evidence ({a.citations.length})</summary><Sources sources={a.citations} /></details>
      <input placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} style={{ margin: "8px 0" }} />
      <div className="row">
        <button className="btn primary" disabled={busy} onClick={() => decide("approve")}>Approve</button>
        <button className="btn danger" disabled={busy} onClick={() => decide("reject")}>Reject</button>
        {err && <span className="err">{err}</span>}
      </div>
    </div>
  );
}
