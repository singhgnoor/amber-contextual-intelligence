import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { Chip } from "./Bits.jsx";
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

  const parts = [
    stop.length && `${stop.length} item${stop.length > 1 ? "s" : ""} to stop work on`,
    actions.length && `${actions.length} waiting for an OK`,
    late?.length && `${late.length} late deliver${late.length > 1 ? "ies" : "y"}`,
    questions?.length && `${questions.length} open question${questions.length > 1 ? "s" : ""}`,
  ].filter(Boolean);

  return (
    <div className="today">
      <p className="headline">{parts.length ? `Today: ${parts.join(", ")}.` : "Nothing needs you today."}</p>

      {stop.length > 0 && (
        <section>
          <h3>Stop work until fixed</h3>
          {stop.map((g) => (
            <div key={g.tag} className="card group sev-critical clickable" onClick={() => onFlag(g.items[0])}>
              <div className="card-head"><b>{g.tag}</b><Chip status="critical" /></div>
              <p className="one-line" title={plainRule(g.items[0].message)}><b>{flagLabel(g.items[0].code)}:</b> {plainRule(g.items[0].message)}</p>
              {g.items[0].suggested_action && <p className="next">Next step: {g.items[0].suggested_action}</p>}
              {g.items.length > 1 && <p className="sub">+ {g.items.length - 1} more: {[...new Set(g.items.slice(1).map((f) => flagLabel(f.code)))].join(", ")}</p>}
            </div>
          ))}
        </section>
      )}

      {actions.length > 0 && (
        <section>
          <h3>Waiting for your OK</h3>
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
        </section>
      )}

      {late?.length > 0 && (
        <section>
          <h3>Late deliveries</h3>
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
        </section>
      )}

      {questions?.length > 0 && (
        <section>
          <h3>Questions waiting for a person</h3>
          {questions.map((q) => (
            <div key={q.id} className="card clickable" onClick={() => onGo("rfis")}>
              <p className="card-title">{q.question}</p>
              <p className="sub">Asked by the {roleLower(q.raised_by_role)}{q.needed_by ? ` · needed by ${q.needed_by}` : ""}</p>
            </div>
          ))}
        </section>
      )}

      {soon.length > 0 && (
        <section>
          <h3>Check this week</h3>
          <div className="card clickable" onClick={() => onGo("flags")}>
            <ul className="plain">
              {soon.map((g) => <li key={g.tag}><b>{g.tag}</b>: {[...new Set(g.items.map((f) => flagLabel(f.code)))].join(", ")}</li>)}
            </ul>
            <span className="linkish">See all problems →</span>
          </div>
        </section>
      )}

      <p className="sub" style={{ marginTop: 16 }}>Tap any equipment on the plan to see why it's there and who decided.</p>
    </div>
  );
}
