import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, idealMapUrl } from "./api.js";
import PlanMap from "./components/PlanMap.jsx";
import WhyPanel from "./components/WhyPanel.jsx";
import FlagsPanel from "./components/FlagsPanel.jsx";
import ApprovalsPanel from "./components/ApprovalsPanel.jsx";
import CapturePanel from "./components/CapturePanel.jsx";
import CostPanel from "./components/CostPanel.jsx";
import FeedPanel from "./components/FeedPanel.jsx";
import ConnectPhones from "./components/ConnectPhones.jsx";
import RaisedPanel from "./components/RaisedPanel.jsx";
import InventoryPanel from "./components/InventoryPanel.jsx";
import CamerasPanel from "./components/CamerasPanel.jsx";
import InstallPanel from "./components/InstallPanel.jsx";
import RfiPanel from "./components/RfiPanel.jsx";

const FEED_POLL_MS = 5000;

function inside([x, y], poly) {
  let ok = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) ok = !ok;
  }
  return ok;
}

const PROJECT = new URLSearchParams(location.search).get("project") || "alpha-l3";

export default function App() {
  const [health, setHealth] = useState(null);
  const [map, setMap] = useState(null);
  const [flags, setFlags] = useState([]);
  const [actions, setActions] = useState([]);
  const [raises, setRaises] = useState([]);
  const [openRfis, setOpenRfis] = useState(0);
  const [tab, setTab] = useState("why");
  const [target, setTarget] = useState(null);
  const [pickMode, setPickMode] = useState(false);
  const [picked, setPicked] = useState(null);
  const [version, setVersion] = useState(0);
  const [err, setErr] = useState(null);
  const [feed, setFeed] = useState(null);
  const [connectOpen, setConnectOpen] = useState(false);
  const feedSig = useRef(null);

  const refresh = useCallback(async () => {
    try {
      const [m, f, a, r] = await Promise.all([api.map(PROJECT), api.flags(PROJECT), api.actions(PROJECT),
                                              api.raises(PROJECT, { limit: 300 })]);
      setMap(m.result); setFlags(f.result.flags); setActions(a.result.actions); setRaises(r.result.raises);
      setVersion((v) => v + 1); setErr(null);
      api.rfis(PROJECT, { status: "open" }).then((x) => setOpenRfis(x.result.count)).catch(() => {});
    } catch (e) { setErr(e.message); }
  }, []);

  useEffect(() => { api.health().then(setHealth).catch(() => {}); refresh(); }, [refresh]);

  // Phones upload from the site; poll the (read-only, model-free) capture list and refresh the map only when
  // something new arrives or finishes processing, so the Why/Cost panels don't refetch on every tick.
  useEffect(() => {
    let alive = true;
    const tick = async () => {
      try {
        const r = await api.captures(PROJECT);
        if (!alive) return;
        const caps = r.result.captures;
        const sig = `${r.result.total}|${caps.map((c) => `${c.id}:${c.status}`).join(",")}`;
        if (feedSig.current !== null && sig !== feedSig.current) refresh();
        feedSig.current = sig;
        setFeed(r.result);
      } catch { /* server briefly away: keep the last list */ }
    };
    tick();
    const id = setInterval(() => { if (!document.hidden) tick(); }, FEED_POLL_MS);
    return () => { alive = false; clearInterval(id); };
  }, [refresh]);

  const elementsById = useMemo(() => Object.fromEntries((map?.elements || []).map((e) => [e.id, e])), [map]);
  const raisesBySource = useMemo(() => {
    const out = {};
    raises.forEach((r) => { (out[r.source_id] ||= []).push(r); });
    return out;
  }, [raises]);
  const openRaises = raises.filter((r) => r.status !== "closed").length;
  const [selectedZone, setSelectedZone] = useState(null);

  const onElement = (e) => { if (pickMode) return; setSelectedZone(null); setTarget({ element: e.tag }); setTab("why"); };
  const onPoint = (pt) => {
    if (pickMode) { setPicked(pt); setPickMode(false); return; }
    setTarget({ x: +pt[0].toFixed(2), y: +pt[1].toFixed(2) }); setTab("why");
    const z = map.zones.find((zz) => inside(pt, zz.polygon));
    setSelectedZone(z ? z.id : null);
  };
  const onRaise = (r) => {
    if (r.element_id && elementsById[r.element_id]) setTarget({ element: elementsById[r.element_id].tag });
    setTab(r.source_type === "flag" ? "flags" : "approvals");
  };
  const onFlag = (f) => {
    if (f.element_id && elementsById[f.element_id]) setTarget({ element: elementsById[f.element_id].tag });
    else if (f.subject_x != null) setTarget({ x: f.subject_x, y: f.subject_y });
    setTab("why");
  };

  if (err && !map) return <div className="empty"><p className="err">Can't reach the API: {err}</p><p>Start it with <code>uv run amber-site serve</code>.</p></div>;
  if (!map) return <div className="empty"><p>Loading the site…</p></div>;

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden>
            <svg width="16" height="16" viewBox="0 0 32 32"><path d="M16 4c-5 0-9 3.9-9 8.7C7 19.5 16 28 16 28s9-8.5 9-15.3C25 7.9 21 4 16 4zm0 12a3.3 3.3 0 110-6.6 3.3 3.3 0 010 6.6z" fill="#fff" /></svg>
          </span>
          <span>Site Memory<small>{map.project.name}{map.project.synthetic ? " · synthetic data" : ""}</small></span>
        </div>
        <span className="spacer" />
        <span className={`stat ${map.counts.critical ? "crit" : ""}`}><b>{map.counts.critical}</b> critical</span>
        <span className="stat warn hide-sm"><b>{map.counts.open_flags}</b> open flags</span>
        <span className="stat"><b>{map.counts.pending_actions}</b> awaiting approval</span>
        <span className="stat hide-sm" title="Raised to a person: queued for Amber to deliver / held until approved"><b>{map.counts.raises_queued}</b> queued for Amber{map.counts.raises_held ? ` · ${map.counts.raises_held} held` : ""}</span>
        <a className="btn" href={idealMapUrl(map.project.id)} target="ideal-map" rel="noopener" title="Planned state of the site in 2D/3D. Approvals here update it.">Ideal map</a>
        <a className="btn" href={`/rooms/qr?project=${encodeURIComponent(map.project.id)}`} target="door-qr" rel="noopener" title="Printable QR sign for each room's door: scanning it opens the Amber room brief (what's here, open flags, what changed, what's behind the walls).">Door QR codes</a>
        <button className="btn" onClick={() => setConnectOpen(true)}>Connect phones</button>
        {health && <span className="mode" title={JSON.stringify(health.models)}>models: {health.llm_mode}{health.llm_available ? "" : " (offline)"}</span>}
      </header>
      <div className="main">
        <div className="mapwrap">
          <PlanMap data={map} selectedTag={target?.element} selectedZone={selectedZone} picked={picked} pickMode={pickMode}
                   onElement={onElement} onPoint={onPoint} />
          {pickMode && <div className="hint">Tap where the capture was taken</div>}
          <div className="legend">
            <span><i className="dot" style={{ background: "var(--drawn)" }} /> as drawn</span>
            <span><i className="dot" style={{ background: "var(--info)" }} /> decision recorded</span>
            <span><i className="dot" style={{ background: "var(--warn)" }} /> needs review</span>
            <span><i className="dot" style={{ background: "var(--crit)" }} /> conflict</span>
            <span><i className="dot hollow" /> drawn position (moved)</span>
            <span><i className="dot ring" /> raised to a person</span>
            <span>✓ seen installed</span>
            <span><i className="dot seen" /> seen here, not planned here</span>
          </div>
          {map.unplaced.length > 0 && (
            <div className="tray"><b>Unplaced ({map.unplaced.length})</b>
              {map.unplaced.slice(0, 4).map((p) => <div key={p.id} className="sub">{p.id}: {p.summary}</div>)}
            </div>
          )}
        </div>
        <aside className="panel">
          <nav className="tabs" role="tablist">
            {[["why", "Why?"], ["feed", "Feed"], ["flags", "Flags", flags.length], ["approvals", "Approvals", actions.length],
              ["raised", "Raised", openRaises], ["rfis", "RFIs", openRfis], ["installs", "Installed?"], ["cameras", "Cameras"], ["inventory", "Inventory"],
              ["capture", "Capture"], ["cost", "Cost"]].map(([id, label, n]) => (
              <button key={id} className="tab" role="tab" aria-selected={tab === id} onClick={() => setTab(id)}>
                {label}{n ? <span className="count">{n}</span> : null}
              </button>
            ))}
          </nav>
          <div className="panel-body">
            {tab === "why" && <WhyPanel project={PROJECT} target={target} version={version} />}
            {tab === "feed" && <FeedPanel project={PROJECT} captures={feed?.captures} total={feed?.total} onConnect={() => setConnectOpen(true)} />}
            {tab === "flags" && <FlagsPanel flags={flags} elementsById={elementsById} onFocus={onFlag} raisesBySource={raisesBySource} onChanged={refresh} />}
            {tab === "approvals" && <ApprovalsPanel actions={actions} onChanged={refresh} raisesBySource={raisesBySource} />}
            {tab === "raised" && <RaisedPanel raises={raises} onFocus={onRaise} />}
            {tab === "rfis" && <RfiPanel project={PROJECT} zones={map.zones} elements={map.elements} version={version} onChanged={refresh} />}
            {tab === "installs" && <InstallPanel project={PROJECT} zones={map.zones} elements={map.elements} picked={picked}
                                                 pickMode={pickMode} setPickMode={setPickMode} version={version} onDone={refresh} />}
            {tab === "cameras" && <CamerasPanel project={PROJECT} version={version} />}
            {tab === "inventory" && <InventoryPanel project={PROJECT} version={version} />}
            {tab === "capture" && <CapturePanel project={PROJECT} zones={map.zones} picked={picked} pickMode={pickMode}
                                                setPickMode={setPickMode} onDone={refresh} />}
            {tab === "cost" && <CostPanel project={PROJECT} version={version} />}
          </div>
        </aside>
      </div>
      {connectOpen && <ConnectPhones health={health} project={PROJECT} onClose={() => setConnectOpen(false)} />}
    </div>
  );
}
