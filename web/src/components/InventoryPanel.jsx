import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { Sources } from "./Bits.jsx";

const STATUS = { late_for_need: ["Late for the programme", "crit"], overdue: ["Overdue, no new date", "crit"], awaiting_delivery: ["Awaiting delivery", "warn"],
  received: ["Received", "ok"], site_stock: ["Site store", "info"] };
const NEED = { in_stock: ["Covered by the site store", "ok"], insufficient: ["Not enough", "warn"],
  not_in_inventory: ["Not in inventory", "crit"], needs_size: ["Say the size or rating", "muted"],
  needs_quantity: ["Say how many", "muted"], unclear_item: ["Unknown item", "muted"] };
const n = (v) => (v == null ? "–" : Number.isInteger(v) ? v : +v.toFixed(2));

export default function InventoryPanel({ project, version }) {
  const [items, setItems] = useState(null);
  const [err, setErr] = useState(null);
  const [onlyIssues, setOnlyIssues] = useState(false);
  const [ask, setAsk] = useState({ item: "", qty: "", unit: "" });
  const [need, setNeed] = useState(null);

  useEffect(() => {
    api.inventory(project).then((r) => { setItems(r.result.items); setErr(null); }).catch((e) => setErr(e.message));
  }, [project, version]);

  const check = async (e) => {
    e.preventDefault();
    if (!ask.item.trim() || !ask.qty) return;
    try { setNeed((await api.inventory(project, { item: ask.item, qty: ask.qty, unit: ask.unit })).result.need); }
    catch (e2) { setNeed({ status: "error", message: e2.message }); }
  };

  if (err) return <p className="err">{err}</p>;
  if (!items) return <p className="sub">Loading inventory…</p>;
  const issue = (r) => r.status === "late_for_need" || r.status === "overdue" || r.reserved > 0 || r.pending_to != null || (r.lines.length && r.outstanding > 0);
  const late = (r) => r.status === "late_for_need" || r.status === "overdue";
  const rank = (r) => (late(r) ? 0 : issue(r) ? 1 : 2);
  const shown = (onlyIssues ? items.filter(issue) : items).slice().sort((a, b) => rank(a) - rank(b));

  return (
    <div>
      <p className="sub">What's ordered, delivered and free in the site store. Late items first. Worked out from the orders and delivery notes, never typed in.</p>
      <form className="card ask" onSubmit={check}>
        <b>Can we cover a need?</b>
        <div className="row" style={{ marginTop: 6 }}>
          <input placeholder="Item, e.g. 32 amp isolator" value={ask.item} onChange={(e) => setAsk({ ...ask, item: e.target.value })} style={{ flex: "1 1 160px" }} />
          <input placeholder="Qty" inputMode="decimal" value={ask.qty} onChange={(e) => setAsk({ ...ask, qty: e.target.value })} style={{ width: 64 }} />
          <input placeholder="Unit" value={ask.unit} onChange={(e) => setAsk({ ...ask, unit: e.target.value })} style={{ width: 64 }} />
          <button className="btn">Check</button>
        </div>
        {need && (
          <div style={{ marginTop: 8 }}>
            {NEED[need.status] && <span className={`chip ${NEED[need.status][1]}`}>{NEED[need.status][0]}</span>}
            <p>{need.message || (need.status === "in_stock" ? `${n(need.qty)} ${need.unit} free: ${need.matches.map((m) => m.summary).join("; ")}`
              : need.status === "insufficient" ? `${n(need.short)} ${need.unit} short. ${need.matches.map((m) => m.summary).join("; ")}`
              : `Nothing like it on order or in the store.${need.near?.length ? ` Similar: ${need.near.map((m) => m.description).join("; ")} (not assumed to fit).` : ""}`)}</p>
          </div>
        )}
      </form>
      {items.filter(late).length > 0 && <p className="callout crit"><b>{items.filter(late).length} item(s) late: overdue, or arriving after the work that needs them.</b></p>}
      <label className="row check"><input type="checkbox" checked={onlyIssues} onChange={(e) => setOnlyIssues(e.target.checked)} /> Only items that need attention</label>
      {shown.map((r) => <Item key={r.key} r={r} />)}
    </div>
  );
}

function Item({ r }) {
  const [label, tone] = STATUS[r.status] || [r.status, "muted"];
  const u = r.unit || "";
  return (
    <div className="card inv">
      <div className="card-head">
        <span className="card-title">{r.description}{r.model_no ? <span className="mono sub"> {r.model_no}</span> : null}</span>
        <span className={`chip ${tone}`}>{label}</span>
      </div>
      <div className="nums">
        {r.lines.length > 0 && <span><small>ordered</small>{n(r.ordered)} {u}{r.ordered !== r.ordered_original ? <small> (was {n(r.ordered_original)})</small> : null}</span>}
        {r.lines.length > 0 && <span><small>received</small>{n(r.received)} {u}</span>}
        <span><small>store free</small>{n(r.free_stock)} {u}</span>
        {r.reserved > 0 && <span><small>reserved</small>{n(r.reserved)} {u}</span>}
      </div>
      {r.pending_to != null && <p className="sub">An order change of {r.pending_to > 0 ? "+" : ""}{n(r.pending_to)} {u} is waiting for approval.</p>}
      {r.tags.length > 0 && <p className="sub">For {r.tags.join(", ")}{r.needed_by ? ` · needed by ${r.needed_by.start}` : ""}</p>}
      {r.lines.filter((l) => l.late).map((l) => (
        <p key={l.order_line_id} className="callout crit">{l.po_number} line {l.line_no}{l.tag ? ` (${l.tag})` : ""} {l.late.days_overdue
          ? `was due ${l.promised_date} and is ${l.late.days_overdue} day(s) overdue, with no new date.`
          : `arrives ${l.promised_date}, ${l.late.days_late_for_need} day(s) after the work needs it (${r.needed_by?.start}).`} Procurement has been told.</p>
      ))}
      <details className="breakdown"><summary>Sources ({r.citations.length})</summary><Sources sources={r.citations} /></details>
    </div>
  );
}
