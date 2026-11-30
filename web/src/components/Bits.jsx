import React, { useRef } from "react";
import { api } from "../api.js";

const STATUS = {
  recorded: ["Recorded", "info"], approved: ["Approved", "ok"], conflicts: ["Needs decision", "crit"],
  needs_review: ["Needs review", "warn"], rejected: ["Rejected", "muted"], superseded: ["Superseded", "muted"],
  critical: ["Critical", "crit"], warning: ["Warning", "warn"], info: ["Info", "info"], draft: ["Waiting", "warn"],
  as_drawn: ["As drawn", "muted"], decided: ["Decided", "info"], conflict: ["Conflict", "crit"],
  raise_held: ["Held for approval", "warn"], raise_queued: ["Queued for Amber", "info"], raise_picked_up: ["Picked up", "ok"],
  raise_closed: ["Closed", "muted"],
};

export function Chip({ status, children }) {
  const [label, tone] = STATUS[status] || [status, "muted"];
  return <span className={`chip ${tone}`}>{children || label}</span>;
}

export function Confidence({ value, breakdown }) {
  if (value == null) return null;
  const pct = Math.round(value * 100);
  const tone = value >= 0.85 ? "var(--ok)" : value >= 0.6 ? "var(--warn)" : "var(--crit)";
  const comps = breakdown?.components;
  return (
    <span>
      <span className="conf" title="Built from evidence: ID match, grounding, completeness, agreement between passes, location">
        <span className="conf-bar"><span style={{ width: `${pct}%`, background: tone }} /></span>{pct}%
      </span>
      {comps && (
        <details className="breakdown">
          <summary>Why this confidence</summary>
          <table><tbody>
            {Object.entries(comps).map(([k, v]) => <tr key={k}><td>{k.replace("_", " ")}</td><td>{v == null ? "n/a" : `${Math.round(v * 100)}%`}</td></tr>)}
            {(breakdown.gates || []).map((g) => <tr key={g.gate}><td>cap: {g.gate.replaceAll("_", " ")}</td><td>≤ {Math.round(g.cap * 100)}%</td></tr>)}
          </tbody></table>
          {(breakdown.cleared_fields || []).length > 0 && (
            <p>Dropped (not in the evidence): {breakdown.cleared_fields.map((c) => `${c.field} "${c.value}"`).join(", ")}</p>
          )}
        </details>
      )}
    </span>
  );
}

const fmt = (ms) => { const s = Math.floor((ms || 0) / 1000); return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; };

export function Sources({ sources }) {
  const audio = useRef(null);
  if (!sources?.length) return <p className="sub">No sources.</p>;
  const play = async (s) => {
    try {
      if (!audio.current) audio.current = new Audio();
      const url = api.mediaUrl(s.capture_id);
      const head = await fetch(url, { method: "HEAD" });
      if (!head.ok) { alert("This capture is a script/text transcript, there is no audio file to play."); return; }
      audio.current.src = url;
      audio.current.currentTime = (s.t_start_ms || 0) / 1000;
      await audio.current.play();
      setTimeout(() => audio.current && audio.current.pause(), Math.max(2000, (s.t_end_ms || 0) - (s.t_start_ms || 0) + 500));
    } catch { alert("Couldn't play this recording."); }
  };
  const label = { span: "recording", element: "drawing", spec: "spec", order_line: "order", schedule_task: "schedule", zone: "plan",
                  delivery_line: "delivery", capture: "capture" };
  return (
    <ol className="sources">
      {sources.map((s, i) => (
        <li key={i} className="source">
          <span className="n">[{i + 1}]</span>
          <span>
            <span className="loc">
              <b>{label[s.source_type] || s.source_type}</b> {s.locator}
              {s.doc && <span className="doc" title="source file">{s.doc}{s.lines ? `:${s.lines}` : s.row ? ` row ${s.row}` : ""}</span>}
              {s.speaker_role && <span>· {s.speaker_role}</span>}
              {s.source_type === "span" && s.t_start_ms != null && s.capture_id && (
                <button className="play" onClick={() => play(s)} title="Play this moment">▶ {fmt(s.t_start_ms)}</button>
              )}
            </span>
            <q>{s.quote}</q>
          </span>
        </li>
      ))}
    </ol>
  );
}
