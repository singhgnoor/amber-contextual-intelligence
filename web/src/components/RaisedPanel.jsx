import React, { useMemo, useState } from "react";
import { Chip, Confidence, Sources } from "./Bits.jsx";

const KIND = { heads_up: "Heads-up", request: "Request", notice: "Notice" };
const FILTERS = [["open", "Open"], ["held", "Held"], ["queued", "Queued"], ["picked_up", "Picked up"], ["closed", "Closed"], ["all", "All"]];
const CLOSED = { source_resolved: "settled in the portal", source_rejected: "rejected in the portal", superseded: "superseded",
  done_by_amber: "delivered by Amber" };
const role = (r) => r.replaceAll("_", " ").toLowerCase();

export default function RaisedPanel({ raises, onFocus }) {
  const [filter, setFilter] = useState("open");
  const shown = useMemo(() => raises.filter((r) =>
    filter === "all" ? true : filter === "open" ? r.status !== "closed" : r.status === filter), [raises, filter]);
  const groups = useMemo(() => {
    const g = {};
    shown.forEach((r) => { (g[r.to_role] ||= []).push(r); });
    return Object.entries(g).sort((a, b) => a[0].localeCompare(b[0]));
  }, [shown]);
  const n = (s) => raises.filter((r) => (s === "open" ? r.status !== "closed" : s === "all" ? true : r.status === s)).length;

  return (
    <div>
      <p className="sub">What site memory brings to a person's notice. Amber picks up queued items over MCP and delivers them
        (mail, bid leveler, Client Connect). Anything that commits stays held until it's approved here.</p>
      <div className="row filters" role="group" aria-label="Filter raises">
        {FILTERS.map(([id, label]) => (
          <button key={id} className={`btn small ${filter === id ? "on" : ""}`} aria-pressed={filter === id} onClick={() => setFilter(id)}>
            {label} <span className="sub-n">{n(id)}</span>
          </button>
        ))}
      </div>
      {!shown.length && <div className="empty"><p>Nothing here.</p></div>}
      {groups.map(([to, items]) => (
        <section key={to}>
          <h3>To {role(to)}{items[0].to_address ? <span className="mono addr"> · {items[0].to_address}</span> : null}</h3>
          {items.map((r) => <RaiseCard key={r.id} r={r} onFocus={onFocus} />)}
        </section>
      ))}
    </div>
  );
}

function RaiseCard({ r, onFocus }) {
  const status = r.status === "picked_up"
    ? `Picked up by ${r.picked_up_by}${r.external_ref ? ` · ${r.external_ref}` : ""}`
    : r.status === "closed" ? `Closed: ${CLOSED[r.closed_reason] || r.closed_reason}` : null;
  return (
    <div className={`card raise ${r.urgency}`}>
      <div className="card-head">
        <span className="row" style={{ gap: 6 }}>
          <span className={`chip ${r.kind === "heads_up" ? "warn" : r.kind === "request" ? "info" : "muted"}`}>{KIND[r.kind] || r.kind}</span>
          <Chip status={`raise_${r.status}`}>{status}</Chip>
        </span>
        <span className="mono sub">{r.id}</span>
      </div>
      <p className="card-title">{r.subject}</p>
      {r.cc_roles?.length > 0 && <p className="sub">cc {r.cc_roles.map(role).join(", ")}</p>}
      {r.status === "held" && <p className="callout">Waiting for a person to approve <span className="mono">{r.source_id}</span> in Approvals. Amber can't send it before that.</p>}
      <details className="breakdown">
        <summary>Message Amber will deliver</summary>
        <pre className="body">{r.body}</pre>
      </details>
      <details className="breakdown"><summary>Sources ({r.citations.length})</summary><Sources sources={r.citations} /></details>
      <details className="breakdown">
        <summary>History ({r.events.length})</summary>
        <ul className="events">
          {r.events.map((e, i) => (
            <li key={i}><span className="mono">{e.at.slice(5, 16).replace("T", " ")}</span> {e.event.replaceAll("_", " ")} · {e.actor}{e.note ? `: ${e.note}` : ""}</li>
          ))}
        </ul>
      </details>
      <div className="row" style={{ justifyContent: "space-between", marginTop: 6 }}>
        <button className="linkish" onClick={() => onFocus(r)}>{r.source_type === "flag" ? "Flag" : "Action"} {r.source_id}{r.payload?.element ? ` · ${r.payload.element}` : ""}</button>
        <Confidence value={r.confidence} />
      </div>
    </div>
  );
}
