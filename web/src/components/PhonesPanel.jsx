import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { roleLower } from "../labels.js";

// What the workers' phones (Eyes of Amber) have been told, and who has tapped "Got it".
// Notices are built by the portal from the records (a decision made, work to hold in a room, a photo to retake);
// a person can also write to the phones in one room, or to all of them.
const KIND = { stop: ["Hold work", "crit"], decision: ["Decision", "info"], retake: ["Retake photo", "warn"], message: ["Message", "muted"] };
const ROLES = ["SITE_MANAGER", "PROJECT_MANAGER", "SITE_ENGINEER"];

export default function PhonesPanel({ project, zones, version }) {
  const [notices, setNotices] = useState(null);
  const [error, setError] = useState(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    api.notices(project).then((r) => { if (live) { setNotices(r.result.notices); setError(null); } })
      .catch((e) => live && setError(e.message));
    return () => { live = false; };
  }, [project, version, tick]);
  useEffect(() => {  // phones tap "Got it" while this is open
    const t = setInterval(() => setTick((n) => n + 1), 10000);
    return () => clearInterval(t);
  }, []);

  return (
    <div>
      <p className="sub">
        What the workers' phones are told: decisions made, work to hold in their room, photos to retake. Phones are
        known by a random device ID and the room the worker picked, never a name. They check every 15 s while the app
        is open, and about every 15 minutes in the background.
      </p>
      <Compose project={project} zones={zones} onSent={() => setTick((n) => n + 1)} />
      {error && <p className="callout">{error}</p>}
      {notices && !notices.length && <div className="empty"><p>Nothing has been sent to phones yet.</p></div>}
      {(notices || []).map((n) => <NoticeCard key={n.id} n={n} />)}
    </div>
  );
}

function Compose({ project, zones, onSent }) {
  const [role, setRole] = useState(ROLES[0]);
  const [zone, setZone] = useState("");
  const [body, setBody] = useState("");
  const [urgent, setUrgent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);
  const send = async (e) => {
    e.preventDefault();
    setBusy(true); setMsg(null);
    try {
      await api.messagePhones(project, { role, body, zone: zone || null, urgent });
      setBody(""); setUrgent(false);
      setMsg(`Sent to ${zone ? `the phones in room ${zone}` : "every phone"}.`);
      onSent();
    } catch (err) {
      setMsg(err.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="card" onSubmit={send}>
      <p className="card-title">Message the phones</p>
      <div className="row" style={{ marginTop: 6 }}>
        <select value={zone} onChange={(e) => setZone(e.target.value)} aria-label="Room">
          <option value="">Every phone</option>
          {[...zones].sort((a, b) => a.code.localeCompare(b.code)).map((z) => (
            <option key={z.code} value={z.code}>Room {z.code} {z.name}</option>
          ))}
        </select>
        <select value={role} onChange={(e) => setRole(e.target.value)} aria-label="From">
          {ROLES.map((r) => <option key={r} value={r}>From the {roleLower(r)}</option>)}
        </select>
      </div>
      <textarea rows={2} value={body} maxLength={600} onChange={(e) => setBody(e.target.value)} style={{ width: "100%", marginTop: 8 }}
        placeholder="e.g. Crane lift at 14:00. Keep the corridor by 307 clear." />
      <div className="row" style={{ justifyContent: "space-between" }}>
        <label className="sub"><input type="checkbox" checked={urgent} onChange={(e) => setUrgent(e.target.checked)} /> Urgent (rings even on silent channels)</label>
        <button className="btn primary" disabled={busy || !body.trim()}>{busy ? "Sending…" : "Send"}</button>
      </div>
      {msg && <p className="sub">{msg}</p>}
    </form>
  );
}

function NoticeCard({ n }) {
  const [label, tone] = KIND[n.kind] || [n.kind, "muted"];
  const cleared = (n.kind === "stop" || n.kind === "retake") && !n.still_open;
  const to = n.all_phones ? "Every phone"
    : [n.rooms.length ? `Phones in room ${n.rooms.map((r) => r.code).join(", ")}` : null, n.device_id ? `the phone that sent it (${n.device_id})` : null]
      .filter(Boolean).join(" and ");
  return (
    <div className={`card raise ${n.urgency === "critical" ? "critical" : "normal"}`}>
      <div className="card-head">
        <span className="row" style={{ gap: 6 }}>
          <span className={`chip ${cleared ? "ok" : tone}`}>{cleared ? (n.kind === "stop" ? "Cleared" : "Done") : label}</span>
          <span className="sub">{n.created_at.slice(5, 16).replace("T", " ")}</span>
        </span>
        <span className={`chip ${n.seen_by ? "ok" : "muted"}`} title={n.seen_by_devices.join(", ")}>
          {n.seen_by ? `Seen on ${n.seen_by} phone${n.seen_by > 1 ? "s" : ""}` : "Not seen yet"}
        </span>
      </div>
      <p className="card-title">{n.title}</p>
      <p>{n.body}</p>
      <p className="sub">To: {to}{n.sent_by !== "SYSTEM" ? ` · from the ${roleLower(n.sent_by)}` : ""}</p>
    </div>
  );
}
