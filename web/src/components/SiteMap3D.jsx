import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import PlanMap from "./PlanMap.jsx";
import { DashboardView, loadLayers } from "./siteView.js";
import "./siteView.css";

const switches = {
  labels:"Labels", pins:"Site pins", photos:"Photos & notes",
  installs:"Install checks", services:"Recorded services",
};

export default function SiteMap3D(props) {
  const host = useRef(null);
  const viewer = useRef(null);
  const latest = useRef(null);
  const [fallback, setFallback] = useState(false);
  const [sources,setSources] = useState({});
  const [layers,setLayers] = useState({labels:true,pins:true,photos:true,installs:true,services:true});
  const [present,setPresent] = useState(false);
  const {data,selectedTag,selectedZone,picked,pickMode} = props;
  useLayoutEffect(() => { latest.current = {...props,layers}; });
  useEffect(() => {
    if (fallback) return;
    const controller = new AbortController();
    loadLayers(data.project.id,controller.signal).then(result=>{
      if (!controller.signal.aborted) setSources(result);
    });
    return () => controller.abort();
  }, [data,fallback]);

  useLayoutEffect(() => {
    if (fallback) return;
    let view;
    try { view = new DashboardView(host.current,()=>latest.current); }
    catch (error) { console.warn("3D viewer unavailable",error); setFallback(true); return; }
    const lost = () => setFallback(true);
    view.renderer.domElement.addEventListener("webglcontextlost",lost);
    viewer.current = view;
    view.setActive(true);
    return () => {
      view.renderer.domElement.removeEventListener("webglcontextlost",lost);
      viewer.current = null;
      view.dispose();
    };
  }, [fallback]);
  useLayoutEffect(() => { viewer.current?.update(data,sources); }, [data,sources]);
  useLayoutEffect(() => { viewer.current?.setVisibility(); }, [layers]);
  const lastTag = useRef(null);
  useLayoutEffect(() => {
    viewer.current?.highlight(latest.current, Boolean(selectedTag && lastTag.current!==selectedTag));
    lastTag.current = selectedTag;
  }, [data,sources,selectedTag,selectedZone,picked]);
  useLayoutEffect(() => { viewer.current?.present(present); }, [present]);

  if (fallback) return <PlanMap {...props} />;
  return <>
    <div ref={host} className={"site-view"+(pickMode?" picking":"")} />
    {!pickMode && <>
      <div className="site-controls" role="group" aria-label="3D map controls">
        <button onClick={()=>{setPresent(false); viewer.current.reset();}}>Reset view</button>
        <button onClick={()=>{setPresent(false); viewer.current.topDown();}}>Top down</button>
        <button aria-pressed={present} onClick={()=>setPresent(!present)}>Present</button>
        <button aria-label="Zoom in" onClick={()=>viewer.current.zoom(1.3)}>+</button>
        <button aria-label="Zoom out" onClick={()=>viewer.current.zoom(1/1.3)}>−</button>
      </div>
      <details className="site-layers">
        <summary>Layers</summary>
        {Object.entries(switches).map(([key,title])=><label key={key}>
          <input type="checkbox" checked={layers[key]}
            disabled={(key==="photos" && !sources.photos) || (key==="services" && !sources.services)}
            onChange={()=>setLayers({...layers,[key]:!layers[key]})} />{title}
        </label>)}
      </details>
    </>}
    <div className="site-key">
      <span><i className="dot" style={{background:"var(--crit)"}}/> Critical</span>
      <span><i className="dot" style={{background:"var(--warn)"}}/> Warning</span>
      <span><i className="dot" style={{background:"var(--ok)"}}/> No issues</span>
      <span className="site-help">Drag to orbit · Right-drag to pan · Scroll to zoom · Click to select</span>
      <span>{sources.ideal ? "* Assumed size" : "◇ Size unavailable"}</span>
    </div>
  </>;
}
