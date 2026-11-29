import React, { useEffect, useState } from "react";
import { api, idealMapUrl } from "../api.js";
import { Chip, Confidence, Sources } from "./Bits.jsx";

export default function WhyPanel({ project, target, version }) {
  const [res, setRes] = useState(null);
  const [err, setErr] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!target) return;
    setLoading(true); setErr(null);
    const req = target.element ? api.why(project, { element: target.element }) : api.spot(project, { x: target.x, y: target.y });
    req.then(setRes).catch((e) => setErr(e.message)).finally(() => setLoading(false));
  }, [project, target, version]);

  if (!target) {
    return (
      <div className="empty">
        <p><b>Tap a piece of equipment</b> to see why it is where it is.</p>
        <p>Tap anywhere else to check that spot for problems.</p>
      </div>
    );
  }
  if (loading && !res) return <p className="sub">Looking it up…</p>;
  if (err) return <p className="err">{err}</p>;
  if (!res) return null;
  return target.element ? <ElementWhy res={res} project={project} /> : <SpotCheck res={res} />;
}

function ElementWhy({ res, project }) {
  const r = res.result;
  const pos = r.position;
  return (
    <div>
      <div className="card-head">
        <div>
          <h2 className="mono">{r.element.tag}</h2>
          <p className="sub">{r.element.type.replaceAll("_", " ")} · {r.element.model_no} · {r.element.drawing_ref}</p>
        </div>
        <Confidence value={res.confidence} />
      </div>
      <p className="row" style={{ margin: "6px 0 0" }}>
        <a className="btn" href={idealMapUrl(project, r.element.tag)} target="ideal-map" rel="noopener">View on Ideal map (3D)</a>
      </p>
      {pos.moved_by ? (
        <div className="callout">Now in <b>{pos.current.zone}</b>. The drawing still shows <b>{pos.drawn.zone}</b>. Moved by <span className="mono">{pos.moved_by}</span>.</div>
      ) : (
        <p className="sub">In <b>{pos.current.zone}</b>, as drawn.</p>
      )}
      {res.needs_human && (
        <div className={`callout ${res.needs_human_reason === "open_conflict" ? "crit" : ""}`}>
          Needs a person: {res.needs_human_reason?.replaceAll("_", " ")}. Don't act on this spot until it's resolved.
        </div>
      )}
      <h3>Why it is like this</h3>
      {r.answer ? <p className="answer">{r.answer}</p> : (
        (r.explanation_lines || [r.explanation])
          .filter((l) => !l.startsWith("Open issues:") && !l.startsWith("Waiting for approval:"))
          .map((l, i) => <p key={i} className="answer">{l}</p>)
      )}
      {r.actions?.some((a) => a.status === "draft") && (
        <p className="sub">Waiting for approval: {r.actions.filter((a) => a.status === "draft").map((a) => a.id).join(", ")} (see Approvals).</p>
      )}
      {r.answer && <details className="breakdown"><summary>Compiled facts</summary><p>{r.explanation}</p></details>}

      {r.timeline.length > 0 && (<>
        <h3>Decisions</h3>
        <ul className="timeline">
          {r.timeline.map((d) => (
            <li key={d.id}>
              <div className="row"><span className="mono">{d.id}</span><Chip status={d.status} /><Confidence value={d.confidence} /></div>
              <div className="when">{d.at.slice(0, 16).replace("T", " ")}</div>
              <div>{d.summary}</div>
            </li>
          ))}
        </ul>
      </>)}

      {r.open_flags.length > 0 && (<>
        <h3>Open issues</h3>
        {r.open_flags.map((f) => (
          <div key={f.id} className="card"><div className="card-head"><span className="mono">{f.code}</span><Chip status={f.severity} /></div>
            <p>{f.message}</p>{f.suggested_action && <p className="sub">→ {f.suggested_action}</p>}</div>
        ))}
      </>)}

      <h3>Records</h3>
      <dl className="kv">
        {r.requirements.map((q) => <React.Fragment key={q.clause + q.rule}><dt>Spec {q.clause}</dt><dd className="mono">{q.rule}</dd></React.Fragment>)}
        {r.orders.map((o) => <React.Fragment key={o.po + o.line}><dt>Order</dt><dd>{o.po} line {o.line} · {o.model_no} · promised {o.promised || "n/a"}</dd></React.Fragment>)}
        {r.schedule.map((t) => <React.Fragment key={t.task}><dt>Schedule</dt><dd>{t.task} {t.name} · starts {t.start}</dd></React.Fragment>)}
      </dl>

      <h3>Sources ({res.sources.length})</h3>
      <Sources sources={res.sources} />
      <p className="sub" style={{ marginTop: 12 }}>
        {res.latency_ms} ms{res.cost_usd ? ` · $${res.cost_usd.toFixed(5)}` : ""}{res.models?.length ? ` · ${res.models.join(", ")}` : ""}
      </p>
    </div>
  );
}

function SpotCheck({ res }) {
  const r = res.result;
  if (!r.zone) return <p className="sub">{r.note || "Nothing here."}</p>;
  const verdict = { ok: ["Clear to work", "ok"], check: ["Check first", "warn"], stop: ["Stop: unresolved conflict", "crit"] }[r.verdict];
  return (
    <div>
      <h2>{r.zone.name} <span className="mono">{r.zone.code}</span></h2>
      <p className="row"><Chip status={verdict[1] === "ok" ? "approved" : verdict[1] === "crit" ? "critical" : "warning"}>{verdict[0]}</Chip></p>
      {r.mismatches.length > 0 && <h3>Mismatches</h3>}
      {r.mismatches.map((f) => (
        <div key={f.id} className="card"><div className="card-head"><span className="mono">{f.code}</span><Chip status={f.severity} /></div><p>{f.message}</p></div>
      ))}
      {r.drawn_here_but_moved.length > 0 && (<>
        <h3>Drawn here, but moved</h3>
        {r.drawn_here_but_moved.map((m) => <p key={m.tag}><b className="mono">{m.tag}</b> is now in {m.now_in} ({m.moved_by}).</p>)}
      </>)}
      <h3>Equipment here</h3>
      <p>{r.elements_here.map((e) => e.tag).join(", ") || "None"}</p>
      {r.other_open_flags.length > 0 && (<>
        <h3>Other open flags</h3>
        {r.other_open_flags.map((f) => <div key={f.id} className="card"><div className="card-head"><span className="mono">{f.code}</span><Chip status={f.severity} /></div><p>{f.message}</p></div>)}
      </>)}
      <h3>Sources</h3>
      <Sources sources={res.sources} />
    </div>
  );
}
