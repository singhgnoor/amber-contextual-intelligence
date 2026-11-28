import React from "react";
import { Chip, Confidence, Sources } from "./Bits.jsx";

export default function FlagsPanel({ flags, elementsById, onFocus }) {
  if (!flags.length) return <div className="empty"><p>No open flags.</p></div>;
  return (
    <div>
      <p className="sub">Most severe first. Every flag cites its evidence.</p>
      {flags.map((f) => (
        <div key={f.id} className="card clickable" onClick={() => onFocus(f)}>
          <div className="card-head">
            <span><span className="mono">{f.id}</span> · <b className="mono">{f.code}</b></span>
            <Chip status={f.severity} />
          </div>
          <p>{f.message}</p>
          {f.suggested_action && <p className="sub">→ {f.suggested_action}</p>}
          <div className="row" style={{ justifyContent: "space-between", marginTop: 6 }}>
            <span className="sub">{f.element_id ? elementsById[f.element_id]?.tag : "no element"}</span>
            <Confidence value={f.confidence} />
          </div>
          <details className="breakdown" onClick={(e) => e.stopPropagation()}><summary>Sources ({f.citations.length})</summary><Sources sources={f.citations} /></details>
        </div>
      ))}
    </div>
  );
}
