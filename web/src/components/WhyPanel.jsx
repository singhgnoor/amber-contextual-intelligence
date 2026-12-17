import React, { useEffect, useState } from "react";
import { api, idealMapUrl } from "../api.js";
import { Chip, Confidence, Sources } from "./Bits.jsx";
import { flagLabel, plainRule, reasonLabel } from "../labels.js";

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
          <h2>{r.element.tag}</h2>
          <p className="sub">{r.element.type.replaceAll("_", " ")} · model {r.element.model_no} · drawing {r.element.drawing_ref}</p>
        </div>
        <Confidence value={res.confidence} needsHuman={res.needs_human} />
      </div>
      <p className="row" style={{ margin: "6px 0 0" }}>
        <a className="btn" href={idealMapUrl(project, r.element.tag)} target="ideal-map" rel="noopener">See it in 3D</a>
        <button className="btn" onClick={() => api.blenderOpen(project).then(() => api.blenderFocus(project, r.element.tag)).catch(() => {})}
                title="Opens Blender if it isn't open, and selects this unit there">Show in Blender</button>
      </p>
      {pos.moved_by ? (
        <div className="callout">Now in <b>{pos.current.zone}</b>. The drawing still shows <b>{pos.drawn.zone}</b>. Moved by a site decision.</div>
      ) : (
        <p className="sub">In <b>{pos.current.zone}</b>, as drawn.</p>
      )}
      {res.needs_human && (
        <div className={`callout ${res.needs_human_reason === "open_conflict" ? "crit" : ""}`}>
          Check with a person first: {reasonLabel(res.needs_human_reason)}.
        </div>
      )}
      <h3>Why it is like this</h3>
      {r.answer ? <p className="answer">{r.answer}</p> : (
        (r.explanation_lines || [r.explanation])
          .filter((l) => !l.startsWith("Open issues:") && !l.startsWith("Waiting for approval:"))
          .map((l, i) => <p key={i} className="answer">{l}</p>)
      )}
      {r.actions?.some((a) => a.status === "draft") && (
        <p className="sub">{r.actions.filter((a) => a.status === "draft").length} item(s) waiting for someone's OK (see Needs your OK).</p>
      )}
      {r.answer && <details className="breakdown"><summary>Facts from the records</summary><p>{r.explanation}</p></details>}

      {r.timeline.length > 0 && (<>
        <details className="queue"><summary>Decisions <b>{r.timeline.length}</b></summary>
        <ul className="timeline">
          {r.timeline.map((d) => (
            <li key={d.id}>
              <div className="row"><Chip status={d.status} /><Confidence value={d.confidence} /></div>
              <div className="when">{d.at.slice(0, 16).replace("T", " ")}</div>
              <div>{d.summary}</div>
            </li>
          ))}
        </ul></details>
      </>)}

      {r.open_flags.length > 0 && (<>
        <h3>Open problems</h3>
        {r.open_flags.map((f) => (
          <div key={f.id} className="card"><div className="card-head"><b>{flagLabel(f.code)}</b><Chip status={f.severity} /></div>
            <p>{plainRule(f.message)}</p>{f.suggested_action && <p className="next">Next step: {f.suggested_action}</p>}</div>
        ))}
      </>)}

      <details className="queue"><summary>What the records say</summary>
      <dl className="kv">
        {r.requirements.map((q) => <React.Fragment key={q.clause + q.rule}><dt>Spec {q.clause}</dt><dd>{plainRule(q.rule)}</dd></React.Fragment>)}
        {r.orders.map((o) => <React.Fragment key={o.po + o.line}><dt>Order</dt><dd>{o.po} line {o.line} · arrives {o.promised || "date not given"}</dd></React.Fragment>)}
        {r.schedule.map((t) => <React.Fragment key={t.task}><dt>Programme</dt><dd>{t.name} · starts {t.start}</dd></React.Fragment>)}
      </dl></details>

      <details className="breakdown sources-box"><summary>Sources ({res.sources.length})</summary><Sources sources={res.sources} /></details>
    </div>
  );
}

function SpotCheck({ res }) {
  const r = res.result;
  if (!r.zone) return <p className="sub">{r.note || "Nothing here."}</p>;
  const verdict = { ok: ["Clear to work", "ok"], check: ["Check first", "warn"], stop: ["Stop: unresolved conflict", "crit"] }[r.verdict];
  return (
    <div>
      <h2>{r.zone.name} <span className="sub">room {r.zone.code}</span></h2>
      <p className="row"><Chip status={verdict[1] === "ok" ? "approved" : verdict[1] === "crit" ? "critical" : "warning"}>{verdict[0]}</Chip></p>
      {r.mismatches.length > 0 && <h3>Problems here</h3>}
      {r.mismatches.map((f) => (
        <div key={f.id} className="card"><div className="card-head"><b>{flagLabel(f.code)}</b><Chip status={f.severity} /></div><p>{f.message}</p></div>
      ))}
      {r.drawn_here_but_moved.length > 0 && (<>
        <h3>Drawn here, but moved</h3>
        {r.drawn_here_but_moved.map((m) => <p key={m.tag}><b>{m.tag}</b> is now in {m.now_in}.</p>)}
      </>)}
      <h3>Equipment here</h3>
      <p>{r.elements_here.map((e) => e.tag).join(", ") || "None"}</p>
      {r.other_open_flags.length > 0 && (<>
        <h3>Other open problems</h3>
        {r.other_open_flags.map((f) => <div key={f.id} className="card"><div className="card-head"><b>{flagLabel(f.code)}</b><Chip status={f.severity} /></div><p>{f.message}</p></div>)}
      </>)}
      <details className="breakdown sources-box"><summary>Sources ({res.sources.length})</summary><Sources sources={res.sources} /></details>
    </div>
  );
}
