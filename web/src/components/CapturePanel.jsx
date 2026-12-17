import React, { useState } from "react";
import { api } from "../api.js";
import { Chip, Confidence } from "./Bits.jsx";

export default function CapturePanel({ project, zones, picked, pickMode, setPickMode, onDone }) {
  const [text, setText] = useState("");
  const [photo, setPhoto] = useState(null);
  const [audio, setAudio] = useState(null);
  const [zone, setZone] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const [err, setErr] = useState(null);

  const submit = async (e) => {
    e.preventDefault();
    const fd = new FormData();
    if (photo) { fd.append("kind", "photo"); fd.append("file", photo); }
    else if (audio) { fd.append("kind", "audio"); fd.append("file", audio); }
    else if (text.trim()) { fd.append("kind", "text"); fd.append("text", text); }
    else { setErr("Add a photo, a voice memo or some text."); return; }
    fd.append("client_capture_id", `web-${crypto.randomUUID()}`);
    fd.append("device_id", "WEB-DASHBOARD");
    if (zone) fd.append("zone_code", zone);
    if (picked) { fd.append("x", picked[0].toFixed(2)); fd.append("y", picked[1].toFixed(2)); }
    setBusy(true); setErr(null); setRes(null);
    try { const r = await api.capture(project, fd); setRes(r); onDone(); } catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  };

  return (
    <form onSubmit={submit}>
      <p className="sub">Add a photo (nameplate, label, delivery note), a voice memo or a typed note. Works the same as sending it from a phone.</p>
      <label className="field">Photo<input type="file" accept="image/*" capture="environment" onChange={(e) => setPhoto(e.target.files[0] || null)} /></label>
      <label className="field">Voice memo<input type="file" accept="audio/*" onChange={(e) => setAudio(e.target.files[0] || null)} /></label>
      <label className="field">Or type what was decided
        <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. Site manager agreed: CH-2 takes the 1600 kW unit instead." />
      </label>
      <label className="field">Where you are
        <select value={zone} onChange={(e) => setZone(e.target.value)}>
          <option value="">(room)</option>
          {[...zones].sort((a, b) => a.code.localeCompare(b.code)).map((z) => <option key={z.id} value={z.code}>{z.code} {z.name}</option>)}
        </select>
      </label>
      <div className="row" style={{ marginBottom: 12 }}>
        {setPickMode && <button type="button" className="btn" onClick={() => setPickMode(!pickMode)}>{pickMode ? "Tap the plan…" : "Pick spot on plan"}</button>}
        {picked && <span className="sub mono">x {picked[0].toFixed(1)} m, y {picked[1].toFixed(1)} m</span>}
      </div>
      <button className="btn primary" disabled={busy}>{busy ? "Processing…" : "Send capture"}</button>
      {err && <p className="err">{err}</p>}
      {res && <CaptureResult res={res} />}
    </form>
  );
}

function CaptureResult({ res }) {
  const r = res.result;
  return (
    <div style={{ marginTop: 16 }}>
      <h3>Result</h3>
      {res.needs_human && <div className="callout">Needs a person: {res.needs_human_reason?.replaceAll("_", " ")}</div>}
      {r.decisions.map((d) => (
        <div key={d.id} className="card"><div className="card-head"><span className="mono">{d.id}</span><Chip status={d.status} /></div>
          <p>{d.summary}</p><Confidence value={d.confidence} breakdown={d.confidence_breakdown} /></div>
      ))}
      {r.observations.map((o) => (
        <div key={o.id} className="card"><div className="card-head"><span className="mono">{o.id}</span><Confidence value={o.confidence} breakdown={o.confidence_breakdown} /></div><p>{o.summary}</p></div>
      ))}
      {r.flags.map((f) => <p key={f.id}><Chip status={f.severity}>{f.code}</Chip> {f.message}</p>)}
      {r.actions.map((a) => <p key={a.id} className="sub">Drafted: {a.title}</p>)}
      {!r.decisions.length && !r.observations.length && <p className="sub">No decision found in this capture.</p>}
      <p className="sub">{res.latency_ms} ms · ${(res.cost_usd || 0).toFixed(5)} {res.models?.length ? `· ${res.models.join(", ")}` : ""}</p>
    </div>
  );
}
