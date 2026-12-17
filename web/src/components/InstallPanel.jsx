import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { Confidence, Sources } from "./Bits.jsx";
import { flagLabel, plainRule, reasonLabel, roleLabel, roleLower } from "../labels.js";

// Worker finishes a job → 1-3 photos (or a short pan) + the room → Amber reads the nameplate/tag → the plan shows
// "Seen installed ✓" on the planned item, or a ghost where it really is. Identity comes only from printed text.
const ROLES = ["FOREMAN_ELEC", "FOREMAN_MECH", "SITE_ENGINEER", "MEP_COORDINATOR", "SITE_MANAGER"];
export const INSTALL = {
  installed: ["✓ Seen installed", "ok"], installed_with_issue: ["Installed · open issue", "warn"], wrong_item: ["Wrong unit", "crit"],
  wrong_room: ["Seen in another room", "crit"], against_decision: ["Installed against a move decision", "warn"], unknown_unit: ["Not on the plan", "warn"], ambiguous: ["Which unit?", "warn"],
  unreadable: ["Couldn't read it", "muted"], not_processed: ["Not processed", "muted"],
};

export default function InstallPanel({ project, zones, elements, picked, pickMode, setPickMode, version, onDone }) {
  const [zone, setZone] = useState("");
  const [element, setElement] = useState("");
  const [files, setFiles] = useState([]);
  const [role, setRole] = useState(ROLES[0]);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const [err, setErr] = useState(null);
  const [status, setStatus] = useState(null);

  useEffect(() => { api.installs(project).then((r) => setStatus(r.result)).catch(() => {}); }, [project, version, res]);
  const zoneId = zones.find((z) => z.code === zone)?.id;
  const here = elements.filter((e) => e.zone_id === zoneId);

  const submit = async (e) => {
    e.preventDefault();
    if (!zone) { setErr("Pick the room the equipment is in."); return; }
    if (!files.length) { setErr("Add 1-3 photos of the nameplate or tag (or one short pan)."); return; }
    if (files.length > 3) { setErr("At most 3 photos: one unit, close enough to read."); return; }
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    fd.append("zone_code", zone);
    if (element) fd.append("element", element);
    if (picked) { fd.append("x", picked[0].toFixed(2)); fd.append("y", picked[1].toFixed(2)); }
    fd.append("reported_by_role", role);
    fd.append("device_id", "WEB-DASHBOARD");
    fd.append("client_check_id", `web-${crypto.randomUUID()}`);
    setBusy(true); setErr(null); setRes(null);
    try { const r = await api.installCheck(project, fd); setRes(r); onDone(); } catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  };

  return (
    <div>
      {status && <InstallStatus status={status} total={elements.length} />}
      <details className="card ask-box" open={!!res}>
        <summary><b>+ Check an installed unit (photo of its nameplate)</b></summary>
      <form onSubmit={submit}>
        <p className="sub">Finished a job? Photograph the unit's nameplate or tag sticker (1-3 photos, or one short pan) and pick the room.
          Amber marks it <b>seen installed</b> only when the printed model or tag matches the plan. Rooms with identical units need the
          item or a tap on the plan.</p>
        <label className="field">Room
          <select value={zone} onChange={(e) => { setZone(e.target.value); setElement(""); }}>
            <option value="">(pick the room)</option>
            {[...zones].sort((a, b) => a.code.localeCompare(b.code)).map((z) => <option key={z.id} value={z.code}>{z.code} {z.name}</option>)}
          </select>
        </label>
        <label className="field">Item you installed (optional)
          <select value={element} onChange={(e) => setElement(e.target.value)} disabled={!zone}>
            <option value="">(not sure / let Amber read it)</option>
            {here.map((el) => <option key={el.id} value={el.tag}>{el.tag} · {el.model_no}</option>)}
          </select>
        </label>
        <label className="field">Photos or a short pan
          <input type="file" accept="image/*,video/*" capture="environment" multiple onChange={(e) => setFiles([...e.target.files])} />
        </label>
        <label className="field">Your role
          <select value={role} onChange={(e) => setRole(e.target.value)}>{ROLES.map((r) => <option key={r} value={r}>{roleLabel(r)}</option>)}</select>
        </label>
        <div className="row" style={{ marginBottom: 12 }}>
          {setPickMode && <button type="button" className="btn" onClick={() => setPickMode(!pickMode)}>{pickMode ? "Tap the plan…" : "Tap where the unit is (optional)"}</button>}
          {picked && <span className="sub">Spot marked on the plan</span>}
        </div>
        <button className="btn primary" disabled={busy}>{busy ? "Reading the photos…" : "Send install check"}</button>
        {err && <p className="err">{err}</p>}
      </form>
      {res && <CheckResult res={res} />}
      </details>
    </div>
  );
}

function StatusChip({ status }) {
  const [label, tone] = INSTALL[status] || [status, "muted"];
  return <span className={`chip ${tone}`}>{label}</span>;
}

function CheckResult({ res }) {
  const r = res.result;
  return (
    <div style={{ marginTop: 16 }}>
      <h3>{r.zone.label}</h3>
      {res.needs_human && <div className="callout">Check with a person: {reasonLabel(res.needs_human_reason)}</div>}
      {r.findings.map((f) => (
        <div key={f.capture_id} className="card">
          <div className="card-head"><span><StatusChip status={f.status} /> {f.tag && <b>{f.tag}</b>}</span>
            <Confidence value={f.confidence} /></div>
          <p>{f.message}</p>
          <details className="breakdown"><summary>Evidence ({f.citations.length})</summary><Sources sources={f.citations} /></details>
        </div>
      ))}
      {r.not_photographed.length > 0 && <p className="sub">Not in these photos (unchecked, not missing): {r.not_photographed.join(", ")}</p>}
      {r.flags.map((f) => <p key={f.id} className="callout crit"><b>{flagLabel(f.code)}:</b> {plainRule(f.message)}</p>)}
      {r.raises.map((x) => <p key={x.id} className="callout info">Amber told the {roleLower(x.to_role)}: <b>{plainRule(x.subject)}</b></p>)}
    </div>
  );
}

function InstallStatus({ status, total }) {
  const ok = status.elements.filter((e) => e.status === "installed").length;
  const bad = status.elements.length - ok + status.ghosts.length;
  return (
    <div>
      <div className="big-stat">
        <span><b>{ok}</b> of {total} confirmed installed</span>
        {bad > 0 && <span className="crit"><b>{bad}</b> with a problem</span>}
      </div>
      <p className="sub">Only counts units photographed on site. Not photographed yet means unchecked, not missing.</p>
      {(status.elements.length > 0 || status.ghosts.length > 0) && <h3>Checked on site</h3>}
      {status.elements.map((e) => (
        <div key={e.element_id} className="card">
          <div className="card-head"><span><StatusChip status={e.status} /> <b>{e.tag}</b></span>
            <span className="sub">{(e.captured_at || "").slice(0, 10)}</span></div>
          <p className="sub">{e.message}</p>
        </div>
      ))}
      {status.ghosts.map((g) => (
        <div key={g.id} className="card">
          <div className="card-head"><span><StatusChip status={g.status} /> <b>seen: {g.label}</b></span></div>
          <p className="sub">{g.message}</p>
        </div>
      ))}
    </div>
  );
}
