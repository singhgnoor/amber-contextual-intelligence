import React, { useState } from "react";
import { api } from "../api.js";
import { Chip, Sources } from "./Bits.jsx";

const ROLES = ["ENGINEER_OF_RECORD", "PROJECT_MANAGER", "SITE_MANAGER", "CONSULTANT_ELEC", "PROCUREMENT_LEAD", "SITE_ENGINEER"];
const TYPE = { deviation_request: "Deviation request", hold_install: "Hold installation", drawing_revision: "Drawing revision",
  order_change: "Order change", resolve_contradiction: "Resolve contradiction", clarify: "Clarify", retake_photo: "Retake photo",
  vendor_notice: "Vendor notice", procurement_request: "Procurement request", issue_from_stock: "Issue from the site store" };

export default function ApprovalsPanel({ actions, onChanged, raisesBySource = {} }) {
  const [role, setRole] = useState(ROLES[0]);
  if (!actions.length) return <div className="empty"><p>Nothing is waiting for approval.</p></div>;
  return (
    <div>
      <p className="sub">Drafted by the agent, decided by people. Nothing is sent until someone approves it, and agents can't approve.</p>
      <label className="field">Deciding as (role, never a name)
        <select value={role} onChange={(e) => setRole(e.target.value)}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select>
      </label>
      {actions.map((a) => <ActionCard key={a.id} a={a} role={role} onChanged={onChanged} raises={raisesBySource[a.id] || []} />)}
    </div>
  );
}

function ActionCard({ a, role, onChanged, raises }) {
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
      {a.type === "order_change" && p.inventory?.summary && <p className="sub">Inventory: {p.inventory.summary}{p.inventory.short ? `; ${p.inventory.short} ${p.unit} short` : ""}.</p>}
      {a.type === "procurement_request" && (
        <dl className="kv">
          <dt>Source</dt><dd>{p.short} {p.unit} × {p.item}{p.short < p.qty ? ` (of ${p.qty} needed)` : ""}</dd>
          <dt>Where</dt><dd>{p.where}</dd>
          {p.needed_by && <><dt>Needed by</dt><dd>{p.needed_by.start} ({p.needed_by.task} {p.needed_by.name})</dd></>}
          <dt>Inventory</dt><dd>{p.inventory_status_text}</dd>
          {p.near?.length > 0 && <><dt>We have</dt><dd>{p.near.join("; ")}, not assumed to fit</dd></>}
          <dt>Must meet</dt><dd>{p.check_against?.length ? p.check_against.join("; ") : "No spec clause names this item; confirm with the engineer"}</dd>
        </dl>
      )}
      {a.type === "issue_from_stock" && <p className="sub">From the store: {(p.from_stock || []).map((s) => `${s.qty} ${s.unit} ${s.description}${s.where ? ` (${s.where})` : ""}`).join("; ")}</p>}
      {raises.map((r) => (
        <p key={r.id} className="callout info">
          {r.status === "held" ? "On approval, goes" : "Raised"} to {r.to_role.replaceAll("_", " ").toLowerCase()}
          {r.to_address ? <span className="mono"> ({r.to_address})</span> : null} via Amber: <b>{r.subject}</b>
        </p>
      ))}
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
