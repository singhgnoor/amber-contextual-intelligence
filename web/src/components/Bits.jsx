import React, { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { sureness } from "../labels.js";

const STATUS = {
  recorded: ["Recorded", "info"], approved: ["Approved", "ok"], conflicts: ["Needs decision", "crit"],
  needs_review: ["Needs review", "warn"], rejected: ["Rejected", "muted"], superseded: ["Superseded", "muted"],
  critical: ["Stop-work", "crit"], warning: ["Check soon", "warn"], info: ["FYI", "info"], draft: ["Waiting for your OK", "warn"],
  as_drawn: ["As drawn", "muted"], decided: ["Decided", "info"], conflict: ["Conflict", "crit"],
  raise_held: ["Sends after your OK", "warn"], raise_queued: ["Will be sent", "info"], raise_picked_up: ["Sent", "ok"],
  raise_closed: ["Closed", "muted"],
};

export function Chip({ status, children }) {
  const [label, tone] = STATUS[status] || [status, "muted"];
  return <span className={`chip ${tone}`}>{children || label}</span>;
}

// needsHuman: the answer is handed to a person. Then the chip says so, rather than "Sure" next to "check with a person";
// how sure Amber is of the facts stays in the tooltip.
export function Confidence({ value, breakdown, needsHuman }) {
  const word = sureness(value);
  if (!word) return null;
  const pct = Math.round(value * 100);
  const comps = breakdown?.components;
  const chip = needsHuman ? ["Needs a person", "warn"] : word;
  const title = needsHuman
    ? `Amber is ${pct}% sure of the facts, but a person has to decide this`
    : `How sure Amber is: ${pct}%, built from the evidence (ID match, source check, completeness, agreement, location)`;
  return (
    <span className="conf" title={title}>
      <span className={`chip ${chip[1]}`}>{chip[0]}</span>
      {comps && (
        <details className="breakdown">
          <summary>Why</summary>
          <table><tbody>
            <tr><td>overall</td><td>{pct}%</td></tr>
            {Object.entries(comps).map(([k, v]) => <tr key={k}><td>{k.replaceAll("_", " ")}</td><td>{v == null ? "n/a" : `${Math.round(v * 100)}%`}</td></tr>)}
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

// capture id -> Promise<boolean>: does it have a recording to play? Asked once per capture (a typed transcript has none).
const hasAudio = new Map();
function audioFor(captureId) {
  if (!hasAudio.has(captureId)) {
    hasAudio.set(captureId, fetch(api.mediaUrl(captureId), { method: "HEAD" })
      .then((r) => r.ok && /^(audio|video)\//.test(r.headers.get("content-type") || ""))
      .catch(() => false));
  }
  return hasAudio.get(captureId);
}

export function Sources({ sources }) {
  const audio = useRef(null);
  const [playable, setPlayable] = useState(() => new Set());
  const spanIds = [...new Set((sources || []).filter((s) => s.source_type === "span" && s.capture_id).map((s) => s.capture_id))];
  useEffect(() => {
    let live = true;
    Promise.all(spanIds.map(async (id) => [id, await audioFor(id)]))
      .then((res) => { if (live) setPlayable(new Set(res.filter(([, ok]) => ok).map(([id]) => id))); });
    return () => { live = false; };
  }, [spanIds.join("|")]);
  if (!sources?.length) return <p className="sub">No sources.</p>;
  const play = async (s) => {
    try {
      if (!audio.current) audio.current = new Audio();
      const url = api.mediaUrl(s.capture_id);
      audio.current.src = url;
      audio.current.currentTime = (s.t_start_ms || 0) / 1000;
      await audio.current.play();
      setTimeout(() => audio.current && audio.current.pause(), Math.max(2000, (s.t_end_ms || 0) - (s.t_start_ms || 0) + 500));
    } catch { alert("Couldn't play this recording."); }
  };
  const label = { span: "Site recording", element: "Drawing", spec: "Spec", order_line: "Purchase order", schedule_task: "Programme",
                  zone: "Site plan", delivery_line: "Delivery note", capture: "Site photo/note", wall_service: "Wall record",
                  inventory: "Site store", rfi: "Question" };
  const file = (s) => (s.doc ? `${s.doc}${s.lines ? `:${s.lines}` : s.row ? ` row ${s.row}` : ""}` : undefined);
  // Raw CSV rows are for auditors; managers get the document name and, when it reads as text, the quote.
  const CSV = new Set(["element", "order_line", "schedule_task", "delivery_line", "zone", "inventory", "wall_service"]);
  const readable = (s) => s.quote && !(CSV.has(s.source_type) && s.quote.split(",").length > 3);
  return (
    <ol className="sources">
      {sources.map((s, i) => (
        <li key={i} className="source">
          <span className="n">[{i + 1}]</span>
          <span>
            <span className="loc">
              <b title={file(s)}>{label[s.source_type] || s.source_type}</b> {s.locator}
              {s.speaker_role && <span>· {s.speaker_role.replaceAll("_", " ").toLowerCase()}</span>}
              {s.source_type === "span" && s.t_start_ms != null && playable.has(s.capture_id) && (
                <button className="play" onClick={() => play(s)} title="Play this moment">▶ {fmt(s.t_start_ms)}</button>
              )}
            </span>
            {readable(s) ? <q>{s.quote}</q> : <span className="sub" title={s.quote}>Record row (hover to see it)</span>}
          </span>
        </li>
      ))}
    </ol>
  );
}
