import React, { useState } from "react";
import { api } from "../api.js";
import { Sources } from "./Bits.jsx";
import { ACTION_OWNER, plainRule, roleLabel, roleLower, tagOf } from "../labels.js";

const ROLES = ["PROJECT_MANAGER", "SITE_MANAGER", "PROCUREMENT_LEAD", "ENGINEER_OF_RECORD"];
const TYPE = { deviation_request: "Spec deviation", hold_install: "Hold installation", drawing_revision: "Drawing update",
  order_change: "Order change", resolve_contradiction: "Pick one decision", clarify: "Question to answer", retake_photo: "Retake photo",
  vendor_notice: "Supplier notice", procurement_request: "Buy something", issue_from_stock: "Use site stock" };

export default function ApprovalsPanel({ actions, onChanged, raisesBySource = {} }) {
  const [role, setRole] = useState(ROLES[0]);
  if (!actions.length) return <div className="empty"><p>Nothing is waiting for your OK.</p></div>;
  const everyone = role === "PROJECT_MANAGER";
  const mine = everyone ? actions : actions.filter((a) => (ACTION_OWNER[a.type] || "PROJECT_MANAGER") === role);
  return (
    <div>
      <p className="sub">Amber drafts these; only a person can approve them. Nothing goes out until someone does.</p>
      <label className="field">I am the
        <select value={role} onChange={(e) => setRole(e.target.value)}>
          {ROLES.map((r) => <option key={r} value={r}>{roleLabel(r)}{r === "PROJECT_MANAGER" ? " (sees everything)" : ""}</option>)}
        </select>
      </label>
      <p className="sub">{mine.length} of {actions.length} waiting for {everyone ? "anyone" : `the ${roleLower(role)}`}.</p>
      {!mine.length && <div className="empty"><p>Nothing for this role right now.</p></div>}
      {mine.map((a) => <ActionCard key={a.id} a={a} role={role} onChanged={onChanged} raises={raisesBySource[a.id] || []} />)}
    </div>
  );
}

function ActionCard({ a, role, onChanged, raises }) {
  const [note, setNote] = useState("");
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const decide = async (d, extra) => {
    setBusy(true); setErr(null);
    try { await api.decide(a.id, d, role, [extra, note].filter(Boolean).join(" · ") || undefined); onChanged(); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const p = a.payload || {};
  const tag = tagOf(a.element_id);
  const isQuestion = a.type === "clarify";
  return (
    <details className="card decision">
      <summary><span className="card-head">
        <span className="chip info">{TYPE[a.type] || a.type}</span>
        {tag && <b>{tag}</b>}
      </span>
      <span className="card-title">{plainRule(a.title)}</span></summary>
      {p.body && <p>{plainRule(p.body)}</p>}
      {p.approve_means && <p className="sub">If you approve: {p.approve_means}. If you reject: {p.reject_means}.</p>}
      {p.question && <p>{p.question}</p>}
      {p.verify_at_new_location?.length > 0 && <p className="sub">Check at the new spot: {plainRule(p.verify_at_new_location.join("; "))}</p>}
      {a.type === "order_change" && <p><b>{p.po_number} line {p.line_no}:</b> {p.from_qty} → {p.to_qty} {p.unit}</p>}
      {a.type === "order_change" && p.inventory?.summary && <p className="sub">Stock: {p.inventory.summary}{p.inventory.short ? `; ${p.inventory.short} ${p.unit} short` : ""}.</p>}
      {a.type === "procurement_request" && (
        <dl className="kv">
          <dt>Buy</dt><dd>{p.short} {p.unit} × {p.item}{p.short < p.qty ? ` (of ${p.qty} needed)` : ""}</dd>
          <dt>For</dt><dd>{p.where}</dd>
          {p.needed_by && <><dt>Needed by</dt><dd>{p.needed_by.start} ({p.needed_by.name})</dd></>}
          <dt>Stock</dt><dd>{p.inventory_status_text}</dd>
          {p.near?.length > 0 && <><dt>Similar in store</dt><dd>{p.near.join("; ")} (not assumed to fit)</dd></>}
          <dt>Must meet</dt><dd>{p.check_against?.length ? p.check_against.join("; ") : "No spec clause names this item; check with the design engineer"}</dd>
        </dl>
      )}
      {a.type === "issue_from_stock" && <p className="sub">From the store: {(p.from_stock || []).map((s) => `${s.qty} ${s.unit} ${s.description}${s.where ? ` (${s.where})` : ""}`).join("; ")}</p>}
      {raises.map((r) => (
        <p key={r.id} className="callout info">
          {r.status === "held" ? "When approved, Amber tells" : "Amber told"} the {roleLower(r.to_role)}: <b>{plainRule(r.subject)}</b>
        </p>
      ))}
      <details className="breakdown"><summary>Evidence ({a.citations.length})</summary><Sources sources={a.citations} /></details>
      {isQuestion ? (
        <>
          {p.options?.length > 0 ? (
            <div className="row" style={{ margin: "8px 0" }}>
              {p.options.map((o) => <button key={o} className="btn" disabled={busy} onClick={() => decide("approve", `Answer: ${o}`)}>{o}</button>)}
            </div>
          ) : (
            <input placeholder="Your answer" value={answer} onChange={(e) => setAnswer(e.target.value)} style={{ margin: "8px 0" }} />
          )}
          <div className="row">
            {!p.options?.length && <button className="btn primary" disabled={busy || !answer.trim()} onClick={() => decide("approve", `Answer: ${answer}`)}>Send answer</button>}
            <button className="btn" disabled={busy} onClick={() => decide("reject", "Not needed")}>Not needed</button>
            {err && <span className="err">{err}</span>}
          </div>
        </>
      ) : (
        <>
          <input placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} style={{ margin: "8px 0" }} />
          <div className="row">
            <button className="btn primary" disabled={busy} onClick={() => decide("approve")}>Approve</button>
            <button className="btn danger" disabled={busy} onClick={() => decide("reject")}>Reject</button>
            {err && <span className="err">{err}</span>}
          </div>
        </>
      )}
    </details>
  );
}
