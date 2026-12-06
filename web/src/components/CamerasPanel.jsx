import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { Sources } from "./Bits.jsx";

// Site watch: what each fixed CCTV camera sees now, read against the records (backend scene.py).
const SEV = { critical: "crit", warning: "warn", info: "info" };
const KIND = { object: "Object", tag: "Tag", activity: "Activity", condition: "Condition" };
const time = (iso) => (iso ? iso.slice(11, 16) : "–");

export default function CamerasPanel({ project, version }) {
  const [cams, setCams] = useState(null);
  const [err, setErr] = useState(null);

  useEffect(() => {
    const load = () => api.siteActivity(project, { limit: 6 }).then((r) => { setCams(r.result.cameras); setErr(null); })
      .catch((e) => setErr(e.message));
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [project, version]);

  if (err) return <p className="err">{err}</p>;
  if (!cams) return <p className="sub">Loading cameras…</p>;
  if (!cams.length) return <p className="sub">No cameras listed for this project (projects/&lt;id&gt;/cameras.yaml).</p>;

  return (
    <div>
      <p className="sub">Fixed site cameras. The edge worker sends a keyframe only when a view changes and settles (or on a slow
        heartbeat); each is read once and checked by code against the drawings, move decisions, schedule, wall records and
        orders. A warning needs a second keyframe, except smoke, fire and water. People are only counted.</p>
      {cams.map((c) => <Camera key={c.camera_id} c={c} />)}
    </div>
  );
}

function Camera({ c }) {
  const last = c.keyframes[0];
  return (
    <div className="card">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <b>{c.camera_id} · {c.zone.name} {c.zone.code}</b>
        {c.keep_clear && <span className="chip warn" title="An egress route: objects left in its walkway are flagged">keep clear</span>}
      </div>
      {last ? (
        <a href={`/api/captures/${last.capture_id}/media`} target="_blank" rel="noopener">
          <img src={`/api/captures/${last.capture_id}/media`} alt={`Latest keyframe from ${c.camera_id}`}
            style={{ width: "100%", borderRadius: 6, marginTop: 6 }} />
        </a>
      ) : (
        <p className="sub">{c.not_read.length ? `${c.not_read.length} keyframe(s) stored but not read (no model answer). Nothing is assumed.`
          : "No keyframes yet."}</p>
      )}
      {c.open_flags.map((f) => (
        <div key={f.id} className={`cam-flag ${SEV[f.severity] || ""}`}>
          <span className={`chip ${SEV[f.severity] || ""}`}>{f.code.replaceAll("_", " ").toLowerCase()}</span> {f.message}
        </div>
      ))}
      {c.in_view.length > 0 && (
        <div style={{ marginTop: 6 }}>
          <b className="sub">In view now</b>
          <ul className="tight">
            {c.in_view.map((it) => (
              <li key={it.item_key}>
                <span className="chip muted">{KIND[it.kind] || it.kind}</span> {it.label}
                {it.detail?.placement ? ` (${it.detail.placement.replaceAll("_", " ")})` : ""} ·{" "}
                <span className={it.confirmed ? "" : "sub"}>{it.confirmed ? `confirmed in ${it.sightings} keyframes` : "seen once"}</span>
                <span className="sub"> since {time(it.first_seen)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {c.keyframes.length > 0 && (
        <details style={{ marginTop: 6 }}>
          <summary className="sub">Keyframe log ({c.keyframes.length})</summary>
          {c.keyframes.map((k) => (
            <div key={k.id} style={{ marginTop: 6 }}>
              <div><b>{time(k.captured_at)}</b> {k.summary}</div>
              {k.notes.map((n, i) => <div key={i} className="sub">· {n}</div>)}
              <Sources sources={k.citations} />
            </div>
          ))}
        </details>
      )}
    </div>
  );
}
