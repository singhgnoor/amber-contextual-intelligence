import React from "react";
import { api, idealMapUrl } from "../api.js";
import { Chip } from "./Bits.jsx";

// Live list of what phones (Eyes of Amber app, /upload form) and the dashboard have sent, newest first.
// App.jsx polls the list; this only renders it.
export default function FeedPanel({ project, captures, total, onConnect }) {
  if (!captures) return <div className="empty"><p>Loading…</p></div>;
  if (!captures.length) {
    return (
      <div className="empty">
        <p>Nothing captured yet.</p>
        <p>Workers send photos, voice memos and notes from the Eyes of Amber app.</p>
        <button className="btn primary" onClick={onConnect}>Connect phones</button>
      </div>
    );
  }
  return (
    <div>
      <p className="sub">Newest first · updates by itself · {total} total</p>
      {captures.map((c) => <FeedItem key={c.id} c={c} project={project} />)}
    </div>
  );
}

const KIND = { photo: "Photo", audio: "Voice memo", text: "Note" };

function who(c) {
  if (c.title) return c.title;
  if (c.device_id?.startsWith("Eyes of Amber · ")) return c.device_id.slice("Eyes of Amber · ".length);
  return c.device_id || c.uploaded_via;
}

function when(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const sameDay = d.toDateString() === new Date().toDateString();
  return sameDay ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function FeedItem({ c, project }) {
  const items = [...c.decisions, ...c.observations];
  const review = items.some((i) => i.needs_human) || c.flags.length > 0;
  const status = c.status === "processed"
    ? (items.length ? (review ? <Chip status="needs_review" /> : <Chip status="recorded" />) : <Chip status="superseded">No decision found</Chip>)
    : c.status === "not_read" ? <Chip status="info">Not read</Chip>
    : c.status === "failed" ? <Chip status="critical">Failed</Chip> : <Chip status="warning">Processing…</Chip>;
  return (
    <div className="card feed">
      <div className="card-head">
        <span className="card-title">{KIND[c.kind] || c.kind} · {who(c)}</span>
        {status}
      </div>
      <p className="sub feed-meta">
        {when(c.received_at)}{c.zone_code ? ` · ${c.zone_code} ${c.zone_name || ""}` : ""} · <span className="mono">{c.id}</span>
      </p>
      {c.kind === "photo" && c.has_media && (
        <a href={api.mediaUrl(c.id)} target="_blank" rel="noreferrer">
          <img className="feed-photo" src={api.mediaUrl(c.id)} alt={`Photo ${c.id}`} loading="lazy" />
        </a>
      )}
      {c.kind === "photo" && c.has_media && (
        <p className="sub"><a href={idealMapUrl(project, null, c.client_capture_id || c.id)} target="ideal-map" rel="noopener"
          title="See this photo on its wall in the 3D site map, and pin or crop it there">View on 3D map</a></p>
      )}
      {c.kind === "audio" && c.has_media && <audio className="feed-audio" controls preload="none" src={api.mediaUrl(c.id)} />}
      {c.kind === "text" && c.text && <p className="feed-text">“{c.text}”</p>}
      {c.transcript && <p className="feed-text">“{c.transcript}”</p>}
      {items.map((i) => <p key={i.id} className="feed-item"><span className="mono">{i.id}</span> {i.summary}</p>)}
      {c.flags.map((f) => <p key={f.id} className="feed-item"><Chip status={f.severity}>{f.code}</Chip> {f.message}</p>)}
      {c.error && !c.flags.some((f) => f.message === c.error) &&
        <p className={c.status === "not_read" ? "sub" : "err"}>{c.error}</p>}
    </div>
  );
}
