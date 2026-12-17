import * as T from "three";
import { SiteView3D } from "../../../src/sitemap/static/view3d.js";
import { idealMapUrl } from "../api.js";

function centroid(polygon) {
  let area = 0, x = 0, y = 0;
  polygon.forEach(([ax,ay], i) => {
    const [bx,by] = polygon[(i+1)%polygon.length];
    const cross = ax*by - bx*ay;
    area += cross;
    x += (ax+bx)*cross;
    y += (ay+by)*cross;
  });
  return area ? [x/(3*area), y/(3*area)] : polygon[0];
}

// The Ideal service supplies dimensions and wall records only. Keep the dashboard's
// live positions, decisions and flags even when the planned version differs.
export async function loadLayers(id, signal) {
  const base = new URL(idealMapUrl(id));
  const get = async path => {
    try {
      const response = await fetch(new URL("api/projects/"+encodeURIComponent(id)+"/"+path,base), {signal});
      return response.ok ? await response.json() : null;
    } catch { return null; } // The dashboard can run without the Ideal service.
  };
  const [ideal, photos, services] = await Promise.all(["ideal","photos","hidden-services"].map(get));
  for (const photo of photos?.photos ?? []) {
    if (photo.image) photo.image = new URL(photo.image,base).href;
  }
  return {ideal,photos,services};
}

const severity = { conflict:"crit", needs_review:"warn", decided:"info", info:"info" };
const pinStatus = { critical:"crit", conflicts:"crit", recorded:"info", approved:"info", info:"info" };

export class DashboardView extends SiteView3D {
  constructor(host, props) {
    super(host, {
      centroid,
      worst: tag => severity[this.byTag.get(tag)?.status] ?? "ok",
      select: selection => this.pick(selection),
    });
    this.props = props;
    this.markers = [];
  }

  update(data, layers) {
    const {ideal,photos,services} = layers;
    const compatible = ideal?.project_id === data.project.id && ideal.plan.level === data.plan.level
      && ideal.plan.width_m === data.plan.width_m && ideal.plan.height_m === data.plan.height_m;
    const geometry = new Map(compatible ? ideal.items.map(i=>[i.tag,i]) : []);
    this.byTag = new Map(data.elements.filter(e=>e.x!=null && e.y!=null).map(e=>[e.tag,e]));
    this.zoneIds = new Map(data.zones.map(z=>[z.id,z.code || z.id]));
    this.photoData = compatible && photos || {photos:[]};
    this.serviceData = compatible && services || {services:[]};
    this.installData = {
      elements:data.elements.filter(e=>e.install).map(e=>({tag:e.tag,status:e.install.status})),
      ghosts:data.ghosts || [],
    };
    this.setMap({
      project_id:data.project.id, project_name:data.project.name, synthetic:data.project.synthetic,
      plan:{...(compatible ? ideal.plan : {}), ...data.plan},
      zones:data.zones.map(z=>({...z,id:this.zoneIds.get(z.id)})),
      items:[...this.byTag.values()].map(e=>({...geometry.get(e.tag),tag:e.tag,position:[e.x,e.y]})),
    });
    this.buildMarkers(data);
  }

  setMap(map) {
    this.c.item.info = getComputedStyle(this.container).getPropertyValue("--info").trim();
    // The live records can arrive before the Ideal floor height. Correct the
    // initial camera target without losing a user's pan, rotation or zoom.
    const oldHeight = this.map?.plan?.floor_height_m;
    super.setMap(map);
    if (oldHeight == null && map.plan.floor_height_m && this.preset !== "top" && this.awaitingGeometry) {
      const shift = map.plan.floor_height_m/2;
      this.controls.target.y += shift;
      this.camera.position.y += shift;
    }
    this.awaitingGeometry = map.plan.floor_height_m == null;
    const raised = new Set(this.props().data.raised_elements);
    const level = this.levelAt(this.datum);
    for (const e of this.byTag.values()) {
      const item = this.items.get(e.tag);
      if (raised.has(e.id)) item.group.add(this.ring(item.radius*1.4,this.c.ink));
      if (e.drawn?.x == null) continue;
      const link = new T.Line(new T.BufferGeometry().setFromPoints([
        new T.Vector3(e.drawn.x,0.08,e.drawn.y), new T.Vector3(e.x,0.08,e.y),
      ]),new T.LineDashedMaterial({color:this.c.muted,dashSize:0.45,gapSize:0.3}));
      level.add(link.computeLineDistances());
    }
    this.pickRing = this.ring(this.u*0.6,this.c.accent);
    level.add(this.pickRing);
    this.highlight(this.props(),false);
    this.setVisibility();
  }

  setVisibility() {
    const {photos,services,installs} = this.props().layers;
    this.setLayers({...this.layerSpec,photos,walls:services,installs});
  }

  highlight({selectedTag,selectedZone,picked},fly) {
    this.select(selectedTag ? {tag:selectedTag} : {zone:this.zoneIds.get(selectedZone)},fly);
    this.pickRing.visible = Boolean(picked);
    if (picked) this.pickRing.position.set(picked[0],0.12,picked[1]);
  }

  pick(selection) {
    const {onElement,onPoint,pickMode,data} = this.props();
    if (!pickMode) {
      if (selection?.tag) return onElement(this.byTag.get(selection.tag));
      if (selection?.ghost) {
        const ghost = data.ghosts.find(g=>g.id===selection.ghost);
        return onPoint([ghost.x,ghost.y]);
      }
      if (selection?.photo) {
        const photo = this.photoData.photos.find(p=>p.key===selection.photo);
        if (photo.position) return onPoint(photo.position);
        const zone = this.map.zones.find(z=>z.id===photo.zone_id);
        if (zone) return onPoint(centroid(zone.polygon));
      }
      if (selection?.service) {
        const pipe = this.pipes.get(selection.service);
        return onPoint([pipe.center.x,pipe.center.z]);
      }
    }
    const p = this.raycaster.ray.intersectPlane(new T.Plane(new T.Vector3(0,1,0),-this.datum),new T.Vector3());
    if (p && p.x>=0 && p.x<=data.plan.width_m && p.z>=0 && p.z<=data.plan.height_m) onPoint([p.x,p.z]);
  }

  buildMarkers(data) {
    this.markers.forEach(m=>m.node.remove());
    this.markers = [];
    const add = (point,title,token,element) => {
      const node = document.createElement("button");
      node.className = "map-marker "+token;
      node.title = title;
      node.setAttribute("aria-label",title);
      node.onclick = () => element ? this.props().onElement(element) : this.props().onPoint([point.x,point.y]);
      this.container.append(node);
      this.markers.push({node,position:new T.Vector3(point.x,this.datum+(element?this.items.get(element.tag).height:0.15),point.y),element});
    };
    for (const e of this.byTag.values()) {
      // Keyboard targets follow the sprite labels. Pointer hits use the renderer's raycaster.
      add(e,[e.tag,e.type,e.status,e.install?.status].filter(Boolean).join(" · ").replaceAll("_"," "),"equipment",e);
      if (e.drawn?.x!=null) add(e.drawn,e.tag+" as drawn","drawn");
    }
    const spots = new Map();
    for (const p of data.pins) if (!p.element_id && p.x!=null) {
      const key = [p.x,p.y].join(",");
      if (!spots.has(key)) spots.set(key,[]);
      spots.get(key).push(p);
    }
    for (const group of spots.values()) {
      const tokens = group.map(p=>pinStatus[p.status] || "warn");
      add(group[0],group.map(p=>p.id+" · "+p.summary).join("\n"),["crit","warn","info"].find(t=>tokens.includes(t)));
    }
  }

  draw() {
    const {clientWidth:w,clientHeight:h} = this.container;
    const {layers,pickMode,selectedTag} = this.props();
    const span = w*this.camera.zoom;
    for (const label of this.labels) {
      const {selection,isZoneLabel,photo,service} = label.userData;
      if (!selection) continue;
      const tag = selection.tag;
      const important = tag && (tag===selectedTag || this.byTag.get(tag)?.status==="conflict");
      const minWidth = photo || service ? 750 : isZoneLabel ? 620 : important ? 0 : 560;
      label.visible = layers.labels && span>=minWidth;
    }
    super.draw();
    const p = new T.Vector3();
    for (const {node,position,element} of this.markers) {
      p.copy(position).project(this.camera);
      const hidden = pickMode || (!element && !layers.pins) || Math.abs(p.x)>1 || Math.abs(p.y)>1;
      if (node.hidden!==hidden) node.hidden = hidden;
      const transform = `translate(${Math.round((1+p.x)*w/2)}px,${Math.round((1-p.y)*h/2)}px) translate(-50%,-50%)`;
      if (node.style.transform!==transform) node.style.transform=transform;
    }
  }

  zoom(factor) {
    this.flight = null;
    this.camera.zoom = T.MathUtils.clamp(this.camera.zoom*factor,this.controls.minZoom,this.controls.maxZoom);
    this.camera.updateProjectionMatrix();
  }

  dispose() {
    this.markers.forEach(m=>m.node.remove());
    super.dispose();
  }
}
