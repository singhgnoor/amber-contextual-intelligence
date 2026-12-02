import React, { useMemo } from "react";
import L from "leaflet";
import { CircleMarker, MapContainer, Polygon, Polyline, Tooltip, useMapEvents } from "react-leaflet";
import { fromLatLng, toLatLng } from "../api.js";

// Install checks: a mark after the tag of each planned item a worker's photos confirmed (or found wrong).
const INSTALL_MARK = { installed: "✓", installed_with_issue: "!", wrong_item: "✗", wrong_room: "→", against_decision: "⚠" };

function ClickCatcher({ onClick }) {
  useMapEvents({ click: (e) => onClick(fromLatLng(e.latlng)) });
  return null;
}

export default function PlanMap({ data, selectedTag, selectedZone, picked, pickMode, onElement, onPoint }) {
  const { plan, zones, elements, pins } = data;
  const raised = useMemo(() => new Set(data.raised_elements || []), [data]);
  const bounds = useMemo(() => L.latLngBounds([[-plan.height_m - 2, -2], [2, plan.width_m + 2]]), [plan]);

  return (
    <MapContainer crs={L.CRS.Simple} bounds={bounds} maxBounds={bounds.pad(0.3)} minZoom={1} maxZoom={7} zoomSnap={0.25}
                  attributionControl={false} style={{ cursor: pickMode ? "crosshair" : undefined }}>
      <ClickCatcher onClick={onPoint} />
      {zones.map((z) => {
        // react-leaflet reads className only when the layer is created, so the key carries the state
        const cls = `zone ${z.kind} ${selectedZone === z.id ? "selected" : ""}`;
        const minX = Math.min(...z.polygon.map((p) => p[0]));
        const minY = Math.min(...z.polygon.map((p) => p[1]));
        const width = Math.max(...z.polygon.map((p) => p[0])) - minX;
        const label = width < 8 ? z.code : `${z.code} ${z.name}`;
        return (
          <React.Fragment key={`${z.id}-${cls}`}>
            <Polygon positions={z.polygon.map(toLatLng)} className={cls} interactive={false} />
            <CircleMarker center={toLatLng([minX + 0.4, minY + 0.9])} radius={0} className="zone-anchor" interactive={false}>
              <Tooltip permanent direction="right" offset={[0, 0]} className="zone-label">{label}</Tooltip>
            </CircleMarker>
          </React.Fragment>
        );
      })}
      {elements.filter((e) => e.drawn && e.drawn.x != null).map((e) => (
        <React.Fragment key={`ghost-${e.id}`}>
          <Polyline positions={[toLatLng([e.drawn.x, e.drawn.y]), toLatLng([e.x, e.y])]} className="ghost-line" interactive={false} />
          <CircleMarker center={toLatLng([e.drawn.x, e.drawn.y])} radius={6} className="ghost">
            <Tooltip direction="bottom" opacity={0.9}>{e.tag} as drawn</Tooltip>
          </CircleMarker>
        </React.Fragment>
      ))}
      {pins.filter((p) => !p.element_id && p.x != null).map((p) => (
        <CircleMarker key={`${p.id}-${p.status}`} center={toLatLng([p.x, p.y])} radius={6} className={`pin pin-${p.status}`}
                      eventHandlers={{ click: (ev) => { L.DomEvent.stopPropagation(ev); onPoint([p.x, p.y]); } }}>
          <Tooltip>{p.id}: {p.summary}</Tooltip>
        </CircleMarker>
      ))}
      {elements.filter((e) => e.x != null).map((e) => (
        <CircleMarker key={`${e.id}-${e.status}-${selectedTag === e.tag}-${raised.has(e.id)}-${e.install?.status}`} center={toLatLng([e.x, e.y])} radius={selectedTag === e.tag ? 9 : 7}
                      className={`el el-${e.status} ${selectedTag === e.tag ? "selected" : ""} ${raised.has(e.id) ? "raised" : ""}`}
                      eventHandlers={{ click: (ev) => { L.DomEvent.stopPropagation(ev); onElement(e); } }}>
          <Tooltip permanent interactive direction="right" offset={[8, 0]} className={`el-label${e.install ? ` inst-${e.install.status}` : ""}`}>
            {e.tag}{INSTALL_MARK[e.install?.status] ? ` ${INSTALL_MARK[e.install.status]}` : ""}
          </Tooltip>
        </CircleMarker>
      ))}
      {(data.ghosts || []).filter((g) => g.decision?.x != null).map((g) => (
        <Polyline key={`seen-line-${g.id}`} positions={[toLatLng([g.x, g.y]), toLatLng([g.decision.x, g.decision.y])]}
                  className="ghost-line" interactive={false} />
      ))}
      {(data.ghosts || []).map((g) => (
        <CircleMarker key={`seen-${g.id}`} center={toLatLng([g.x, g.y])} radius={9} className={`seen-ghost seen-${g.status} sev-${g.severity || "critical"}`}
                      eventHandlers={{ click: (ev) => { L.DomEvent.stopPropagation(ev); onPoint([g.x, g.y]); } }}>
          <Tooltip permanent direction="bottom" offset={[0, 8]} className="el-label seen-label">seen: {g.label}{g.approximate ? " *" : ""}</Tooltip>
        </CircleMarker>
      ))}
      {picked && <CircleMarker key={picked.join(",")} center={toLatLng(picked)} radius={6} className="picked" interactive={false} />}
    </MapContainer>
  );
}
