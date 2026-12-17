import React, { useEffect, useState } from "react";
import ChatPanel from "./ChatPanel.jsx";
import { api } from "../api.js";

export default function CentreReview({ tag }) {
  const [data, setData] = useState();
  const [role, setRole] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = () => api.centre().then(setData).catch(e => setError(e.message));
  useEffect(() => { load(); }, []);
  async function decide(rev, decision) {
    if (!role || busy || !window.confirm(decision + " " + rev.id + " for " + tag + " as " + role + "?")) return;
    setBusy(true);
    setError("");
    try { await api.centreDecision(rev.id, decision, role); }
    catch (e) { setError(e.message); }
    finally { await load(); setBusy(false); }
  }
  const item = data?.equipment.find(e => e.tag === tag);
  return <main style={{maxWidth: 760, padding: 24, margin: "auto", height: "100%", overflowY: "auto"}}>
    <a href="/">← Site Memory</a> · Test Data Centre
    {error && <p role="alert">{error}</p>}
    {!item ? <p>{data ? "Equipment not found." : "Loading equipment…"}</p> : <>
      <h1>{tag}</h1>
      <p>{item.description} · {item.room} · {item.current_status.replaceAll("_", " ")}</p>
      {data.issues.filter(f => (f.tags || [f.tag]).includes(tag)).map(f =>
        <section className="card" key={f.kind}>
          <b style={{color: f.severity === "critical" ? "var(--crit)" : "var(--warn)"}}>{f.severity.toUpperCase()}</b>
          <p>{f.message}</p>
        </section>)}
      <h3>Recorded evidence</h3>
      {!item.history.length && <p>No check recorded. Installation is unconfirmed.</p>}
      {[...item.history].reverse().map(e => <p key={e.id}><b>{e.id} · {e.ref}</b> · {e.date} · {e.status.replaceAll("_", " ")} {e.note}</p>)}
      {data.revisions.filter(r => r.tag === tag).map(r => <section key={r.id} className="card">
        <b>{r.id} · {r.drawing} · {r.status}</b><p>{r.summary}</p>
        {r.status === "pending" ? <>
          <label className="field">Your role<select value={role} onChange={e => setRole(e.target.value)}>
            <option value="">Select to decide</option>
            {["PROJECT_MANAGER","SITE_MANAGER","ENGINEER_OF_RECORD"].map(v => <option key={v} value={v}>{v.replaceAll("_"," ")}</option>)}
          </select></label>
          {["approve","reject"].map(d => <button key={d} className="btn" disabled={busy || !role} onClick={() => decide(r,d)}>{d} revision</button>)}
        </> : <p>Recorded by {r.decided_by_role}. Reopen Blender to refresh the field review.</p>}
      </section>)}
      <p className="sub">Drawing decisions change the plan. A field issue still needs a verified site check.</p>
      <h2>Ask Amber</h2>
      <ChatPanel project="test-dc" subject={tag}/>
    </>}
  </main>;
}
