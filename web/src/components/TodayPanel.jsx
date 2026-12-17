import React, { useEffect, useState } from "react";
import { api } from "../api.js";

import { groupFlags } from "./FlagsPanel.jsx";
import { ACTION_OWNER, flagLabel, plainRule, roleLabel, roleLower } from "../labels.js";

// The home screen for a manager: what needs attention today, each with one way in. No codes, no IDs.
export default function TodayPanel({ project, version, flags, actions, onGo, onFlag }) {
  const [late, setLate] = useState(null);
  const [questions, setQuestions] = useState(null);

  useEffect(() => {
    api.inventory(project).then((r) => setLate(r.result.items.filter((i) => i.status === "late_for_need" || i.status === "overdue"))).catch(() => setLate([]));
    api.rfis(project, { status: "open" }).then((r) => setQuestions(r.result.rfis)).catch(() => setQuestions([]));
  }, [project, version]);

  const stop = groupFlags(flags.filter((f) => f.severity === "critical"));
  const soon = groupFlags(flags.filter((f) => f.severity === "warning"));
  const byOwner = {};
  actions.forEach((a) => { const o = ACTION_OWNER[a.type] || "PROJECT_MANAGER"; byOwner[o] = (byOwner[o] || 0) + 1; });

  return (
    <div className="today">
      <h2>Site overview</h2>
      <div className="totals">
        {[[stop.length, "Stop work", "flags"], [actions.length, "Approvals", "approvals"],
          [late?.length, "Late deliveries", "inventory"]].map(([n,label,id]) =>
          <button key={id} onClick={() => onGo(id)} className={id === "flags" && n ? "urgent" : ""}>
            <b>{n ?? "–"}</b>{label}
          </button>)}
      </div>
      {!stop.length && !actions.length && !late?.length && !questions?.length && <p>Nothing needs you today.</p>}
      {stop.length > 0 && (
        <section>
          <h3>Stop work until fixed</h3>
          {stop.map(({tag, items}) => (
            <article key={tag} className="stop-card">
              <button className="item-link" onClick={() => onFlag(items[0])}>
                <strong>{tag}</strong><span>{flagLabel(items[0].code)}</span><span aria-hidden="true">›</span>
              </button>
              <p>{plainRule(items[0].message)}</p>
              <details>
                <summary>Next step{items.length > 1 && " · " + (items.length - 1) + " related"}</summary>
                {items[0].suggested_action && <p>{items[0].suggested_action}</p>}
                {items.slice(1).map(f => <p key={f.id}><b>{flagLabel(f.code)}</b> · {plainRule(f.message)}</p>)}
                <button className="btn small" onClick={() => onFlag(items[0])}>View equipment →</button>
              </details>
            </article>
          ))}
        </section>
      )}
      {(actions.length || late?.length || questions?.length || soon.length) > 0 && <h3>Follow up</h3>}
      {actions.length > 0 && (
        <details className="queue">
          <summary>Waiting for your OK<b>{actions.length}</b></summary>
          <div className="card clickable" onClick={() => onGo("approvals")}>
            <div className="owner-row">
              {Object.entries(byOwner).sort((a, b) => b[1] - a[1]).map(([r, n]) => (
                <span key={r}><b>{n}</b> {roleLower(r)}</span>
              ))}
            </div>
            <ul className="plain">
              {actions.slice(0, 3).map((a) => <li key={a.id}>{plainRule(a.title)}</li>)}
              {actions.length > 3 && <li className="sub">and {actions.length - 3} more…</li>}
            </ul>
            <span className="linkish">Review and approve →</span>
          </div>
        </details>
      )}

      {late?.length > 0 && (
        <details className="queue">
          <summary>Late deliveries<b>{late.length}</b></summary>
          {late.map((r) => (
            <div key={r.key} className="card clickable" onClick={() => onGo("inventory")}>
              <div className="card-head"><b>{r.description}</b><span className="chip crit">{r.status === "overdue" ? "Overdue" : "Late for the programme"}</span></div>
              {r.lines.filter((l) => l.late).map((l, _, lateLines) => (
                <p key={l.order_line_id}>{lateLines.length > 1 && l.tag ? <b>{l.tag}: </b> : null}{l.late.days_overdue
                  ? `Was due ${l.promised_date}; ${l.late.days_overdue} day(s) overdue with no new date.`
                  : `Arrives ${l.promised_date}; needed from ${r.needed_by?.start}${r.needed_by?.name ? ` (${r.needed_by.name})` : ""}.`}</p>
              ))}
            </div>
          ))}
        </details>
      )}

      {questions?.length > 0 && (
        <details className="queue">
          <summary>Questions waiting for a person<b>{questions.length}</b></summary>
          {questions.map((q) => (
            <div key={q.id} className="card clickable" onClick={() => onGo("rfis")}>
              <p className="card-title">{q.question}</p>
              <p className="sub">Asked by the {roleLower(q.raised_by_role)}{q.needed_by ? ` · needed by ${q.needed_by}` : ""}</p>
            </div>
          ))}
        </details>
      )}

      {soon.length > 0 && (
        <details className="queue">
          <summary>Check this week<b>{soon.length}</b></summary>
          <div className="card clickable" onClick={() => onGo("flags")}>
            <ul className="plain">
              {soon.map((g) => <li key={g.tag}><b>{g.tag}</b>: {[...new Set(g.items.map((f) => flagLabel(f.code)))].join(", ")}</li>)}
            </ul>
            <span className="linkish">See all problems →</span>
          </div>
        </details>
      )}

      <p className="sub" style={{ marginTop: 16 }}>Tap any equipment on the plan to see why it's there and who decided.</p>
    </div>
  );
}
