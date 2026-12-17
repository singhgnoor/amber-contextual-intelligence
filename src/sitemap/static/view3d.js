import * as THREE from "three";
import { OrbitControls } from "./vendor/OrbitControls.js"; // a local copy, not a CDN: see vendor/README.md

// Colours come from the CSS tokens in style.css (the same palette as the dashboard and the phone app),
// so the 3D scene follows light/dark mode like everything else.
function readPalette() {
  const css = getComputedStyle(document.documentElement);
  const v = (name) => css.getPropertyValue(name).trim();
  const zone = { room: v("--room"), corridor: v("--corridor"), laydown: v("--laydown"), exterior: v("--exterior"), other: v("--other") };
  return {
    dark: css.colorScheme.includes("dark") && !css.colorScheme.includes("light"),
    bg: v("--scene-bg"), ink: v("--ink"), muted: v("--muted"), surface: v("--surface"), labelBg: v("--label-bg"),
    grid: v("--grid5"), edge: v("--zone-stroke"), accent: v("--accent"), wall: v("--muted"),
    zone, item: { crit: v("--crit"), warn: v("--warn"), ok: v("--ok") },
  };
}
const ANGLE = new THREE.Vector3(-0.72, 0.99, 1.05).normalize();
const ease = (t) => t * t * (3 - 2 * t);
const normaliseTag = (tag) => tag.toUpperCase().replace(/[^A-Z0-9]/g, "");

function lines(points, color, opacity = 1) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
  return new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({ color, opacity, transparent: opacity < 1 }));
}

function polygonShape(polygon) {
  return new THREE.Shape(polygon.map(([x, z]) => new THREE.Vector2(x, -z)));
}

function wallFaces(polygon, height) {
  const points = [];
  for (let i = 0; i < polygon.length; i++) {
    const [x, z] = polygon[i], [nx, nz] = polygon[(i + 1) % polygon.length];
    points.push(x, 0, z, nx, 0, nz, nx, height, nz, x, 0, z, nx, height, nz, x, height, z);
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
  return geometry;
}

function insidePolygon([x, y], polygon) {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const [xi, yi] = polygon[i], [xj, yj] = polygon[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

// Unit normal of each wall (edge i -> i+1) pointing into the room, in plan coordinates.
function inwardNormals(polygon) {
  return polygon.map(([x, y], i) => {
    const [nx, ny] = polygon[(i + 1) % polygon.length];
    const length = Math.hypot(nx - x, ny - y) || 1;
    const normal = [-(ny - y) / length, (nx - x) / length];
    const probe = [(x + nx) / 2 + normal[0] * 0.05, (y + ny) / 2 + normal[1] * 0.05];
    return insidePolygon(probe, polygon) ? normal : [-normal[0], -normal[1]];
  });
}

const CARD_M = 1.2; // longest side of a photo card when the pin doesn't set a width
// Pipe colours by what they carry. Fixed (not themed) so a water pipe is blue in light and dark mode alike.
export const SERVICE_COLORS = {
  water_pipe: "#2f7fd8", sprinkler_pipe: "#d94141", gas_pipe: "#e2b100", electrical_conduit: "#ef8a12",
  data_conduit: "#8d62d9", drain_pipe: "#7f8c99", other: "#8a8580",
};

function wrapText(ctx, text, width) {
  const out = [];
  for (const para of String(text).split(/\n/)) {
    let line = "";
    for (const word of para.split(/\s+/)) {
      const next = line ? `${line} ${word}` : word;
      if (ctx.measureText(next).width > width && line) { out.push(line); line = word; } else line = next;
    }
    out.push(line);
  }
  return out;
}

// A note card: paper colour, the note in quotes, then "Amber:" and what came of it (findings, flags, raises).
function noteCanvas(note, c) {
  const W = 512, pad = 28, canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d");
  ctx.font = "500 30px system-ui, sans-serif";
  const body = wrapText(ctx, `“${note.text}”`, W - pad * 2).slice(0, 7);
  ctx.font = "26px system-ui, sans-serif";
  const did = [...note.findings, ...note.flags.map((f) => `${f.code}`), ...note.raises.map((r) => `raised to ${r.to_role.replace(/_/g, " ").toLowerCase()}`)];
  const amber = did.length ? wrapText(ctx, `Amber: ${did.join(" · ")}`, W - pad * 2).slice(0, 4) : [];
  canvas.width = W;
  canvas.height = pad * 2 + 30 + body.length * 38 + (amber.length ? 16 + amber.length * 33 : 0);
  ctx.fillStyle = c.dark ? "#3b3524" : "#fff4c2";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = c.muted;
  ctx.font = "600 22px system-ui, sans-serif";
  ctx.textBaseline = "top";
  ctx.fillText(`NOTE · ${(note.captured_at ?? "").slice(0, 10)}`, pad, pad);
  ctx.fillStyle = c.ink;
  ctx.font = "500 30px system-ui, sans-serif";
  body.forEach((line, i) => ctx.fillText(line, pad, pad + 34 + i * 38));
  ctx.fillStyle = c.accent;
  ctx.font = "26px system-ui, sans-serif";
  amber.forEach((line, i) => ctx.fillText(line, pad, pad + 50 + body.length * 38 + i * 33));
  return canvas;
}
const images = new Map(); // image URL -> Promise<HTMLImageElement>, kept across rebuilds
function loadImage(url) {
  if (!images.has(url)) {
    images.set(url, new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => { images.delete(url); reject(new Error(`Could not load ${url}`)); };
      img.src = new URL(url, document.baseURI).href;
    }));
  }
  return images.get(url);
}

// Three's raycaster also hits hidden objects, so picking checks the object and every parent is visible.
function shown(object) {
  for (let o = object; o; o = o.parent) if (!o.visible) return false;
  return true;
}

function disposeGroup(group) {
  group.traverse((object) => {
    object.geometry?.dispose();
    object.material?.map?.dispose();
    object.material?.dispose();
  });
  group.clear();
}

export class SiteView3D {
  constructor(container, hooks) {
    this.container = container;
    this.hooks = hooks;
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    const canvas = this.renderer.domElement;
    canvas.setAttribute("aria-label", "Interactive 3D site plan");
    container.append(canvas);

    this.scene = new THREE.Scene();
    this.c = readPalette();
    this.scene.background = new THREE.Color(this.c.bg);
    this.content = new THREE.Group();
    this.hemi = new THREE.HemisphereLight(0xfffaf3, 0x8a8174, 2);
    this.scene.add(this.content, this.hemi);
    const light = new THREE.DirectionalLight(0xffffff, 2);
    light.position.set(-10, 30, 15);
    this.scene.add(light);

    this.camera = new THREE.OrthographicCamera();
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = true;
    this.controls.maxPolarAngle = Math.PI * 0.49;
    this.controls.minZoom = 0.55;
    this.controls.maxZoom = 30;
    this.controls.autoRotateSpeed = 0.35;
    this.controls.addEventListener("start", () => { this.flight = null; });
    this.raycaster = new THREE.Raycaster();
    this.motion = matchMedia("(prefers-reduced-motion: reduce)");
    this.explode = 0;
    this.active = false;
    this.photoData = { photos: [], pins: {} };
    this.serviceData = { services: [] };
    this.installData = { elements: [], ghosts: [] };
    this.showServices = false;
    this.layerSpec = { hiddenTags: new Set(), photos: true, walls: false, hiddenKinds: new Set(), installs: true };
    this.drilling = false;
    this.pinning = null;
    this.photoBuild = 0;
    this.bindPicking(canvas);
    this.resizeObserver = new ResizeObserver(() => { if (this.active && this.map) this.resize(); });
    this.resizeObserver.observe(container);
    // Rebuild in the new palette when the OS (or a data-theme attribute) switches light/dark.
    this.retheme = () => this.applyTheme();
    this.scheme = matchMedia("(prefers-color-scheme: dark)");
    this.scheme.addEventListener("change", this.retheme);
    this.themeObserver = new MutationObserver(this.retheme);
    this.themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }

  dispose() {
    this.setActive(false);
    this.photoBuild++;
    this.resizeObserver.disconnect();
    this.themeObserver.disconnect();
    this.scheme.removeEventListener("change", this.retheme);
    this.controls.dispose();
    disposeGroup(this.content);
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }

  applyTheme() {
    this.c = readPalette();
    this.scene.background = new THREE.Color(this.c.bg);
    if (!this.map) return;
    const map = this.map, sel = this.selected;
    this.map = { project_id: map.project_id }; // same project: keeps the camera and explode setting
    this.setMap(map);
    this.select(sel, false);
  }

  get levelCount() { return this.levels.size; }

  // Each plan frame is built into its own elevation group. The current API supplies one frame.
  levelAt(elevation) {
    if (!this.levels.has(elevation)) {
      const group = new THREE.Group();
      group.position.y = elevation;
      this.content.add(group);
      this.levels.set(elevation, group);
    }
    return this.levels.get(elevation);
  }

  setExplode(value) {
    this.explode = value;
    [...this.levels].sort(([a], [b]) => a - b).forEach(([elevation, group], index) => {
      group.position.y = elevation + index * this.span * 0.12 * value;
    });
  }

  setMap(map, previous) {
    if (map === this.map) return;
    const newProject = this.map?.project_id !== map.project_id;
    this.map = map;
    const { width_m: width, height_m: depth, floor_height_m: wallHeight, elevation_m: elevation } = map.plan;
    this.span = Math.max(width, depth);
    this.u = this.span / 60;
    this.datum = elevation ?? 0;
    this.notes = [
      map.items.some((item) => item.geometry_assumed) && "* Assumed size",
      map.items.some((item) => !item.footprint_m || item.height_m == null) && "Diamond · dimensions unavailable",
      wallHeight == null && "Wall height unavailable",
      elevation == null && "Elevation unavailable · shown at datum",
    ].filter(Boolean);
    this.flight = null;
    this.changes = [];
    disposeGroup(this.content);
    this.levels = new Map();
    this.items = new Map();
    this.zones = new Map();
    this.labels = [];
    this.halos = [];
    this.itemHits = [];
    this.zoneHits = [];
    this.wallHits = [];
    this.serviceHits = [];
    this.ghostHits = [];
    const level = this.levelAt(this.datum);
    this.buildGrid(level, width, depth);
    for (const zone of map.zones) this.buildZone(level, zone, wallHeight);
    for (const item of map.items) this.buildItem(level, item);
    this.buildScale(level, width, depth);
    this.photoGroup = new THREE.Group();
    this.serviceGroup = new THREE.Group();
    this.drillGroup = new THREE.Group();
    this.installGroup = new THREE.Group();
    level.add(this.photoGroup, this.serviceGroup, this.drillGroup, this.installGroup);
    this.buildPhotos();
    this.buildInstalls();
    this.buildServices(); // also applies the layers to the rebuilt items, photos and pipes
    this.setExplode(newProject ? 0 : this.explode);
    if (newProject) this.reset();
    else this.resize();
    if (previous?.project_id === map.project_id && previous.version !== map.version) this.replay(previous);
  }

  buildGrid(level, width, depth) {
    const minor = [], major = [], y = this.u * 0.01;
    for (let x = 0; x <= width; x++) (x % 5 ? minor : major).push(x, y, 0, x, y, depth);
    for (let z = 0; z <= depth; z++) (z % 5 ? minor : major).push(0, y, z, width, y, z);
    level.add(lines(minor, this.c.grid, this.c.dark ? 0.35 : 0.45), lines(major, this.c.grid, this.c.dark ? 0.8 : 0.9));
  }

  buildZone(level, zone, wallHeight) {
    const color = this.c.zone[zone.kind] ?? this.c.zone.other;
    const polygon = zone.polygon;
    const thickness = this.u * 0.14; // A display edge for the slab.
    const slab = new THREE.ExtrudeGeometry(polygonShape(polygon), { depth: thickness, bevelEnabled: false });
    slab.rotateX(-Math.PI / 2);
    slab.translate(0, -thickness, 0);
    const floor = new THREE.Mesh(slab, new THREE.MeshBasicMaterial({ color }));
    floor.userData.selection = { zone: zone.id };
    this.zoneHits.push(floor);
    const edgePoints = [];
    for (let i = 0; i < polygon.length; i++) {
      const [x, z] = polygon[i], [nx, nz] = polygon[(i + 1) % polygon.length];
      edgePoints.push(x, this.u * 0.02, z, nx, this.u * 0.02, nz);
    }
    const outline = lines(edgePoints, this.c.edge, 0.9);
    level.add(floor, outline);
    this.zones.set(zone.id, outline);

    if (wallHeight != null) {
      const walls = new THREE.Mesh(wallFaces(polygon, wallHeight), new THREE.MeshBasicMaterial({
        color: new THREE.Color(color).lerp(new THREE.Color(this.c.wall), 0.55),
        side: THREE.DoubleSide, transparent: true, opacity: this.wallOpacity(), depthWrite: false,
      }));
      walls.userData.wall = { zone: zone.id, polygon, normals: inwardNormals(polygon) };
      this.wallHits.push(walls);
      const wallEdges = [];
      for (let i = 0; i < polygon.length; i++) {
        const [x, z] = polygon[i], [nx, nz] = polygon[(i + 1) % polygon.length];
        wallEdges.push(x, 0, z, x, wallHeight, z, x, wallHeight, z, nx, wallHeight, nz);
      }
      const edges = lines(wallEdges, this.c.edge, 0.6);
      level.add(walls, edges);
    }

    const [x, z] = this.hooks.centroid(polygon);
    const label = this.label(zone.name, this.c.muted, this.c.labelBg, 10);
    label.position.set(x, this.u * 0.05, z);
    label.userData.selection = floor.userData.selection;
    label.userData.isZoneLabel = true;
    level.add(label);
    this.zoneHits.push(label);
  }

  buildItem(level, item) {
    const severity = this.hooks.worst(item.tag);
    const color = this.c.item[severity];
    const group = new THREE.Group();
    group.position.set(item.position[0], 0, item.position[1]);
    level.add(group);
    const [width, depth] = item.footprint_m ?? [];
    const height = item.height_m;
    const hasBox = width != null && height != null;
    const geometry = hasBox ? new THREE.BoxGeometry(width, height, depth) : new THREE.OctahedronGeometry(this.u * 0.39);
    const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color, roughness: 0.86 }));
    mesh.position.y = hasBox ? height / 2 : this.u * 0.45;
    mesh.rotation.y = -THREE.MathUtils.degToRad(item.rotation_deg ?? 0);
    mesh.userData.selection = { tag: item.tag };
    group.add(mesh);

    const radius = hasBox ? Math.max(Math.hypot(width, depth) / 2, this.u * 0.62) : this.u * 0.62;
    const halo = this.ring(radius, severity === "crit" ? color : this.c.accent);
    halo.visible = severity === "crit";
    group.add(halo);
    const selection = this.ring(radius * 1.18, this.c.accent);
    selection.material.opacity = 0.95;
    selection.visible = false;
    group.add(selection);
    if (severity === "crit") this.halos.push(halo);

    const label = this.label(item.tag + (item.geometry_assumed ? " *" : ""), this.c.ink, this.c.labelBg, 12);
    label.position.y = (hasBox ? height : this.u * 0.84) + this.u * 0.23;
    label.userData.selection = mesh.userData.selection;
    group.add(label);
    this.itemHits.push(mesh, label);
    this.items.set(item.tag, { group, mesh, selection, halo, radius, height: label.position.y });
  }

  ring(radius, color) {
    const geometry = new THREE.RingGeometry(radius, radius + this.u * 0.13, 48);
    geometry.rotateX(-Math.PI / 2);
    const ring = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({
      color, transparent: true, opacity: 0.62, side: THREE.DoubleSide, depthWrite: false,
    }));
    ring.position.y = this.u * 0.055;
    return ring;
  }

  label(text, color, background, fontSize) {
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d");
    const font = "600 36px system-ui, sans-serif";
    ctx.font = font;
    canvas.width = Math.ceil(ctx.measureText(text).width + 30);
    canvas.height = 52;
    ctx.fillStyle = background;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = color;
    ctx.font = font;
    ctx.textBaseline = "middle";
    ctx.fillText(text, 15, 26);
    const map = new THREE.CanvasTexture(canvas);
    map.colorSpace = THREE.SRGBColorSpace;
    const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
      map, depthTest: false, depthWrite: false, transparent: true,
    }));
    sprite.renderOrder = fontSize;
    sprite.userData.labelSize = [canvas.width / canvas.height, fontSize * canvas.height / 36];
    this.labels.push(sprite);
    return sprite;
  }

  buildScale(level, width, depth) {
    const bar = width >= 30 ? 5 : 1, z = depth + this.u * 1.5, tick = this.u * 0.38;
    level.add(lines([0, 0, z, bar, 0, z, 0, 0, z - tick, 0, 0, z + tick, bar, 0, z - tick, bar, 0, z + tick], this.c.ink));
    const label = this.label(`${bar} m`, this.c.ink, this.c.labelBg, 11);
    label.position.set(bar / 2, this.u * 0.1, z + this.u * 0.9);
    level.add(label);
  }

  resize() {
    const width = this.container.clientWidth, height = this.container.clientHeight;
    if (!width || !height) return;
    this.renderer.setSize(width, height, false);
    const aspect = width / height;
    const { width_m: planWidth, height_m: planDepth, floor_height_m: walls } = this.map.plan;
    const diagonal = Math.hypot(planWidth + 2 * this.u, planDepth + 5 * this.u);
    const v = this.preset === "top"
      ? Math.max(planDepth + 5 * this.u, (planWidth + 4 * this.u) / aspect)
      : Math.max(diagonal / (aspect * 0.94), (diagonal * ANGLE.y + (walls ?? 0)) / 0.8);
    Object.assign(this.camera, { left: -v * aspect / 2, right: v * aspect / 2, top: v / 2, bottom: -v / 2 });
    this.camera.updateProjectionMatrix();
  }

  reset() { this.setCamera("orbit"); }
  topDown() { this.setCamera("top"); }

  setCamera(preset) {
    this.flight = null;
    this.preset = preset;
    const { width_m: width, height_m: depth, floor_height_m: walls } = this.map.plan;
    const top = preset === "top";
    this.controls.target.set(width / 2, this.datum + (top ? 0 : (walls ?? 0) / 2), depth / 2 + (top ? this.u / 2 : 0));
    const direction = top ? new THREE.Vector3(0, 1, 0.000001) : ANGLE;
    this.camera.position.copy(this.controls.target).addScaledVector(direction, this.span * 2);
    this.camera.near = this.span / 10000;
    this.camera.far = this.span * 100;
    this.camera.zoom = 1;
    this.resize();
    this.controls.update(0);
  }

  bindPicking(canvas) {
    let press;
    canvas.addEventListener("pointerdown", (event) => {
      press = event.isPrimary && event.button === 0 ? [event.clientX, event.clientY] : null;
    });
    canvas.addEventListener("pointermove", (event) => {
      if (press && Math.hypot(event.clientX - press[0], event.clientY - press[1]) > 5) press = null;
    });
    canvas.addEventListener("pointercancel", () => { press = null; });
    canvas.addEventListener("pointerup", (event) => {
      if (!press || !event.isPrimary) return;
      press = null;
      const rect = canvas.getBoundingClientRect();
      this.raycaster.setFromCamera(new THREE.Vector2(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        1 - ((event.clientY - rect.top) / rect.height) * 2,
      ), this.camera);
      if (this.pinning) {
        const spot = this.pickWall(this.pinning.zone_id);
        if (spot) this.hooks.pinPlaced(this.pinning.key, spot);
        return;
      }
      if (this.drilling) {
        const spot = this.pickWall(null);
        if (spot) this.hooks.drillPicked(spot);
        return;
      }
      const [hit] = this.raycaster.intersectObjects([...this.photoHits, ...this.ghostHits, ...this.itemHits, ...this.serviceHits], false)
        .filter((h) => shown(h.object));
      const zone = hit ? null : this.raycaster.intersectObjects(this.zoneHits, false)[0];
      this.hooks.select((hit ?? zone)?.object.userData.selection ?? null);
    });
  }

  select(sel, fly) {
    this.selected = sel;
    for (const [tag, item] of this.items) item.selection.visible = sel?.tag === tag;
    for (const [id, outline] of this.zones) outline.material.color.set(sel?.zone === id ? this.c.accent : this.c.edge);
    for (const [key, card] of this.photoCards ?? []) card.frame.material.color.set(sel?.photo === key ? this.c.accent : card.color);
    for (const [id, pipe] of this.pipes ?? []) for (const m of pipe.meshes) m.material.emissive?.set(sel?.service === id ? 0x553311 : 0x000000);
    if (!fly) return;
    this.flight = null;
    const card = this.photoCards?.get(sel?.photo);
    if (card) {
      // Swing round to look at the photo from inside its room, slightly from above.
      const target = card.group.getWorldPosition(new THREE.Vector3());
      const zoom = Math.max(1, Math.min(14, this.span / (CARD_M * 4)));
      const offset = this.camera.position.clone().sub(this.controls.target);
      this.flight = { start: performance.now(), target, zoom, from: this.controls.target.clone(), fromZoom: this.camera.zoom,
        fromDirection: offset.clone().normalize(), direction: card.facing, distance: offset.length() };
      return;
    }
    const ghost = this.ghosts?.get(sel?.ghost);
    if (ghost) {
      this.flight = { start: performance.now(), target: ghost.getWorldPosition(new THREE.Vector3()),
        zoom: Math.max(1, Math.min(5, this.span / (this.u * 10))), from: this.controls.target.clone(), fromZoom: this.camera.zoom };
      return;
    }
    const pipe = this.pipes?.get(sel?.service);
    if (pipe) {
      this.flight = { start: performance.now(), target: pipe.center.clone().add(new THREE.Vector3(0, this.datum, 0)),
        zoom: Math.max(1, Math.min(6, this.span / (pipe.length * 2.2))), from: this.controls.target.clone(), fromZoom: this.camera.zoom };
      return;
    }
    const item = this.items.get(sel?.tag);
    if (!item) return;
    const target = item.group.getWorldPosition(new THREE.Vector3());
    target.y += item.mesh.position.y;
    // At most 2.5x: close enough to pick the item out, far enough that its room and neighbours stay in view
    // (at 5x the site went off-screen and the view looked empty).
    const zoom = Math.max(1, Math.min(2.5, this.span / Math.max(item.height * 5, item.radius * 8)));
    this.flight = {
      start: performance.now(), target, zoom,
      from: this.controls.target.clone(), fromZoom: this.camera.zoom,
    };
  }

  // ------------------------------------------------------------------ site photos on walls
  // A photo shows as a cropped card on a wall. Pinned photos sit where a person put them; others go on the
  // nearest wall of the room they were taken in (marked "*", assumed). No room recorded: not shown.

  setPhotos(data) {
    this.photoData = data;
    if (!this.map) return;
    this.buildPhotos();
    this.select(this.selected, false);
  }

  placement(photo) {
    const wallHeight = this.map.plan.floor_height_m;
    if (wallHeight == null) return null;
    const pin = this.photoData.pins?.[photo.key];
    const pinned = pin && this.map.zones.find((z) => z.id === pin.zone_id);
    if (pinned && pin.wall < pinned.polygon.length) return { ...pin, polygon: pinned.polygon, assumed: false };
    const zone = this.map.zones.find((z) => z.id === photo.zone_id);
    if (!zone) return null;
    const from = photo.position ?? this.hooks.centroid(zone.polygon);
    const polygon = zone.polygon;
    let best = null;
    polygon.forEach(([ax, ay], i) => {
      const [bx, by] = polygon[(i + 1) % polygon.length];
      const length = Math.hypot(bx - ax, by - ay);
      if (!length) return;
      const t = Math.max(0, Math.min(length, ((from[0] - ax) * (bx - ax) + (from[1] - ay) * (by - ay)) / length));
      const d = Math.hypot(ax + (bx - ax) * t / length - from[0], ay + (by - ay) * t / length - from[1]);
      if (!best || d < best.d) best = { d, wall: i, along: t };
    });
    if (!best) return null;
    return { zone_id: zone.id, wall: best.wall, along_m: best.along, height_m: Math.min(1.5, wallHeight * 0.6),
      width_m: null, crop: [0, 0, 1, 1], polygon, assumed: true };
  }

  buildPhotos() {
    const build = ++this.photoBuild;
    disposeGroup(this.photoGroup);
    this.labels = this.labels.filter((label) => !label.userData.photo);
    this.photoHits = [];
    this.photoCards = new Map();
    for (const photo of this.photoData.photos ?? []) {
      const place = this.placement(photo);
      if (place) this.buildCard(photo, place, build);
    }
  }

  buildCard(photo, place, build) {
    const { polygon, wall } = place;
    const [ax, ay] = polygon[wall], [bx, by] = polygon[(wall + 1) % polygon.length];
    const length = Math.hypot(bx - ax, by - ay) || 1;
    const [dx, dy] = [(bx - ax) / length, (by - ay) / length];
    const [nx, ny] = inwardNormals(polygon)[wall];
    const wallHeight = this.map.plan.floor_height_m;
    const severity = { critical: "crit", warning: "warn" }[photo.severity] ?? (photo.findings.length ? "ok" : null);
    const color = severity ? this.c.item[severity] : this.c.muted;
    const selection = { photo: photo.key };

    const group = new THREE.Group();
    group.rotation.y = Math.atan2(nx, ny); // the card's front (+Z) faces into the room
    const frame = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide }));
    const picture = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ color: this.c.surface }));
    picture.position.z = 0.006;
    frame.userData.selection = picture.userData.selection = selection;
    const label = this.label(photo.title + (place.assumed ? " *" : ""), this.c.ink, this.c.labelBg, 11);
    label.userData.photo = true;
    label.userData.selection = selection;
    group.add(frame, picture, label);
    this.photoGroup.add(group);
    this.photoHits.push(frame, picture, label);

    // "Taken from here": a small camera at eye height where the person stood, looking at the card.
    let camera = null;
    if (photo.position) {
      const [px, py] = photo.position, eye = Math.min(1.5, wallHeight * 0.9);
      const lens = new THREE.ConeGeometry(this.u * 0.28, this.u * 0.55, 4, 1, true);
      lens.rotateX(-Math.PI / 2);
      lens.translate(0, 0, this.u * 0.275);
      camera = new THREE.Mesh(lens, new THREE.MeshBasicMaterial({ color: this.c.accent, side: THREE.DoubleSide, transparent: true, opacity: 0.85 }));
      camera.position.set(px, eye, py);
      camera.userData.selection = selection;
      this.photoGroup.add(camera, lines([px, 0, py, px, eye, py], this.c.accent, 0.5));
      this.photoHits.push(camera);
    }

    const card = { group, frame, color, sight: null, facing: new THREE.Vector3(nx, 0.6, ny).normalize() };
    this.photoCards.set(photo.key, card);
    const layout = (width, height) => {
      // Keep the card on its wall: inside the wall's length and between floor and ceiling.
      const along = length > width ? Math.max(width / 2, Math.min(length - width / 2, place.along_m)) : length / 2;
      const y = wallHeight > height + 0.1
        ? Math.max(height / 2 + 0.05, Math.min(wallHeight - height / 2 - 0.05, place.height_m)) : wallHeight / 2;
      group.position.set(ax + dx * along + nx * 0.03, y, ay + dy * along + ny * 0.03);
      frame.scale.set(width + 0.08, height + 0.08, 1);
      picture.scale.set(width, height, 1);
      label.position.y = height / 2 + 0.25;
      if (camera) {
        camera.lookAt(this.photoGroup.localToWorld(group.position.clone()));
        if (card.sight) { this.photoGroup.remove(card.sight); card.sight.geometry.dispose(); card.sight.material.dispose(); }
        card.sight = new THREE.Line(new THREE.BufferGeometry().setFromPoints([camera.position, group.position]),
          new THREE.LineDashedMaterial({ color: this.c.accent, dashSize: this.u * 0.25, gapSize: this.u * 0.18, transparent: true, opacity: 0.7 }));
        card.sight.computeLineDistances();
        this.photoGroup.add(card.sight);
      }
    };
    const fallback = place.width_m ?? CARD_M;
    if (photo.kind === "note") {
      // A note card: the words, then what Amber did with them. Context pinned to the spot it's about.
      const canvas = noteCanvas(photo, this.c);
      const map = new THREE.CanvasTexture(canvas);
      map.colorSpace = THREE.SRGBColorSpace;
      picture.material.dispose();
      picture.material = new THREE.MeshBasicMaterial({ map });
      const width = place.width_m ?? CARD_M * 0.85;
      layout(width, width * canvas.height / canvas.width);
      return;
    }
    layout(fallback, fallback * 0.75);

    loadImage(photo.image).then((img) => {
      if (build !== this.photoBuild) return; // the scene was rebuilt while the photo loaded
      const [cx, cy, cw, ch] = place.crop;
      const sw = Math.max(1, cw * img.naturalWidth), sh = Math.max(1, ch * img.naturalHeight);
      const scale = Math.min(1, 1024 / Math.max(sw, sh));
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(sw * scale));
      canvas.height = Math.max(1, Math.round(sh * scale));
      canvas.getContext("2d").drawImage(img, cx * img.naturalWidth, cy * img.naturalHeight, sw, sh, 0, 0, canvas.width, canvas.height);
      const map = new THREE.CanvasTexture(canvas);
      map.colorSpace = THREE.SRGBColorSpace;
      picture.material.dispose();
      picture.material = new THREE.MeshBasicMaterial({ map });
      const aspect = sw / sh;
      const width = place.width_m ?? (aspect >= 1 ? CARD_M : CARD_M * aspect);
      layout(width, width / aspect);
    }).catch((err) => console.warn(err.message));
  }

  // Pin mode: the next click on a wall places `photo` there (reported through hooks.pinPlaced).
  wallOpacity() { return this.pinning || this.drilling ? 0.4 : this.showServices ? 0.1 : 0.18; }
  refreshWalls() {
    for (const wall of this.wallHits ?? []) wall.material.opacity = this.wallOpacity();
    this.renderer.domElement.style.cursor = this.pinning || this.drilling ? "crosshair" : "";
  }

  startPin(photo) {
    this.drilling = false;
    this.pinning = photo;
    this.refreshWalls();
  }

  stopPin() {
    this.pinning = null;
    this.refreshWalls();
  }

  // ------------------------------------------------------------------ behind the walls
  // Pipes and conduits recorded before the walls were closed, drawn inside the walls at their recorded height.
  // Thickness is exaggerated so a 25 mm pipe is visible on a 70 m plan; the detail panel gives the real size.

  setServices(data) {
    this.serviceData = data ?? { services: [] };
    if (this.map) this.buildServices();
  }

  // Layers: which equipment, photo cards and kinds of hidden service are shown. Kept across scene rebuilds.
  setLayers(spec) {
    this.layerSpec = spec;
    this.showServices = spec.walls;
    this.applyLayers();
    this.refreshWalls();
  }

  applyLayers() {
    const spec = this.layerSpec;
    for (const [tag, item] of this.items ?? []) item.group.visible = !spec.hiddenTags.has(tag);
    if (this.installGroup) this.installGroup.visible = spec.installs !== false;
    for (const [tag, badge] of this.badges ?? []) badge.visible = !spec.hiddenTags.has(tag);
    if (this.photoGroup) this.photoGroup.visible = spec.photos;
    if (this.serviceGroup) this.serviceGroup.visible = spec.walls;
    for (const pipe of this.pipes?.values() ?? []) {
      const on = !spec.hiddenKinds.has(pipe.kind);
      for (const m of pipe.meshes) m.visible = on;
      pipe.label.visible = on;
    }
  }

  buildServices() {
    disposeGroup(this.serviceGroup);
    this.labels = this.labels.filter((label) => !label.userData.service);
    this.serviceHits = [];
    this.pipes = new Map();
    for (const svc of this.serviceData.services ?? []) this.buildPipe(svc);
    this.applyLayers();
  }

  buildPipe(svc) {
    const color = SERVICE_COLORS[svc.kind] ?? SERVICE_COLORS.other;
    const radius = Math.max((svc.diameter_mm ?? 25) / 2000, this.u * 0.07);
    const material = new THREE.MeshStandardMaterial({ color, roughness: 0.45, metalness: 0.1 });
    const selection = { service: svc.id };
    const points = svc.path.map(([x, y, z]) => new THREE.Vector3(x, z, y));
    const meshes = [];
    let length = 0;
    for (let i = 0; i < points.length - 1; i++) {
      const a = points[i], b = points[i + 1], span = a.distanceTo(b);
      if (!span) continue;
      length += span;
      const tube = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, span, 12), material.clone());
      tube.position.copy(a).add(b).multiplyScalar(0.5);
      tube.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.clone().sub(a).normalize());
      meshes.push(tube);
    }
    for (const point of points) {
      const joint = new THREE.Mesh(new THREE.SphereGeometry(radius * 1.15, 12, 8), material.clone());
      joint.position.copy(point);
      meshes.push(joint);
    }
    for (const mesh of meshes) { mesh.userData.selection = selection; this.serviceGroup.add(mesh); this.serviceHits.push(mesh); }
    const center = points.reduce((sum, p) => sum.add(p), new THREE.Vector3()).multiplyScalar(1 / points.length);
    const top = points.reduce((best, p) => (p.y > best.y ? p : best), points[0]);
    const label = this.label(`${svc.kind_label}${svc.diameter_mm ? ` Ø${svc.diameter_mm}` : ""}`, color, this.c.labelBg, 10);
    label.position.set(center.x, top.y + this.u * 0.35, center.z);
    label.userData.service = true;
    label.userData.selection = selection;
    this.serviceGroup.add(label);
    this.serviceHits.push(label);
    this.pipes.set(svc.id, { meshes, center, length: Math.max(length, 1), kind: svc.kind, label });
  }

  // ------------------------------------------------------------------ install checks (from Site Memory)
  // A badge over each planned item an install check photographed ("✓ Seen installed", or what was wrong), and a
  // dashed ghost where a unit was photographed instead of its planned spot, with a dashed line back to that spot.
  // Ghosts sit at the worker's tap, or the room's middle ("*", approximate). Offline: nothing is drawn.

  setInstalls(data) {
    this.installData = data ?? { elements: [], ghosts: [] };
    if (this.map) { this.buildInstalls(); this.applyLayers(); }
  }

  buildInstalls() {
    if (!this.installGroup) return;
    disposeGroup(this.installGroup);
    this.labels = this.labels.filter((label) => !label.userData.install);
    this.ghostHits = [];
    this.ghosts = new Map();
    this.badges = new Map();
    const look = {
      installed: ["✓ Seen installed", this.c.item.ok], installed_with_issue: ["! Installed · open issue", this.c.item.warn],
      wrong_item: ["✗ Wrong unit here", this.c.item.crit], wrong_room: ["→ Seen in another room", this.c.item.crit],
      against_decision: ["⚠ Installed against a move", this.c.item.warn],
      ambiguous: ["? Seen, which unit?", this.c.muted], unreadable: ["? Retake nameplate", this.c.muted],
    };
    for (const e of this.installData.elements ?? []) {
      const item = this.items.get(e.tag);
      const [text, color] = look[e.status] ?? [];
      if (!item || !text) continue;
      const badge = this.label(text, "#ffffff", color, 11);
      // at the tag label's point, drawn one line above it on screen, so it never covers the tag (top-down included)
      badge.position.copy(item.group.position).setY(item.height);
      badge.center.set(0.5, -0.75);
      badge.userData.install = true;
      badge.userData.selection = { tag: e.tag };
      this.installGroup.add(badge);
      this.badges.set(e.tag, badge);
    }
    for (const g of this.installData.ghosts ?? []) {
      const color = g.severity === "critical" ? this.c.item.crit : this.c.item.warn;
      const size = this.u * 0.85, selection = { ghost: g.id };
      const group = new THREE.Group();
      group.position.set(g.x, 0, g.y);
      const box = new THREE.BoxGeometry(size * 1.6, size * 2, size * 1.2);
      const body = new THREE.Mesh(box, new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.16, depthWrite: false }));
      body.position.y = size;
      body.userData.selection = selection;
      const edges = new THREE.LineSegments(new THREE.EdgesGeometry(box),
        new THREE.LineDashedMaterial({ color, dashSize: this.u * 0.18, gapSize: this.u * 0.12 }));
      edges.position.y = size;
      edges.computeLineDistances();
      const label = this.label(`Seen here: ${g.label}${g.approximate ? " *" : ""}`, color, this.c.labelBg, 11);
      label.position.y = size * 2 + this.u * 0.4;
      label.center.set(0.5, -0.75); // one line up on screen, clear of planned items' tags on the same row
      label.userData.install = true;
      label.userData.selection = selection;
      group.add(body, edges, label);
      this.installGroup.add(group);
      // installed against a move decision: the line goes to where the decision puts the unit
      const targets = g.decision?.x != null ? [{ x: g.decision.x, z: g.decision.y }]
        : (g.tags ?? []).map((tag) => this.items.get(tag)?.group.position).filter(Boolean);
      for (const p of targets) {
        const y = this.u * 0.06;
        const link = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(g.x, y, g.y), new THREE.Vector3(p.x, y, p.z)]),
          new THREE.LineDashedMaterial({ color, dashSize: this.u * 0.35, gapSize: this.u * 0.25, transparent: true, opacity: 0.8 }));
        link.computeLineDistances();
        this.installGroup.add(link);
      }
      this.ghostHits.push(body, label);
      this.ghosts.set(g.id, group);
    }
  }

  // Drill mode: the next click on a wall reports the spot (plan x, y and height) through hooks.drillPicked.
  startDrill() {
    this.pinning = null;
    this.drilling = true;
    this.refreshWalls();
  }

  stopDrill() {
    this.drilling = false;
    this.refreshWalls();
  }

  showDrill(spot, verdict) {
    if (!this.drillGroup) return;
    disposeGroup(this.drillGroup);
    this.labels = this.labels.filter((label) => !label.userData.drill);
    if (!spot) return;
    const color = { stop: this.c.item.crit, check: this.c.item.warn, clear: this.c.item.ok }[verdict] ?? this.c.muted;
    const marker = new THREE.Mesh(new THREE.SphereGeometry(this.u * 0.13, 16, 12), new THREE.MeshBasicMaterial({ color }));
    marker.position.set(spot.x, spot.height_m, spot.y);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(this.u * 0.26, this.u * 0.035, 8, 32), new THREE.MeshBasicMaterial({ color }));
    ring.position.copy(marker.position);
    ring.lookAt(marker.position.clone().add(new THREE.Vector3(spot.normal[0], 0, spot.normal[1])));
    const text = { stop: "STOP · don't drill", check: "Check first", clear: "Nothing recorded", unknown: "No wall record" }[verdict] ?? "Checking…";
    const label = this.label(text, color, this.c.labelBg, 12);
    label.position.set(spot.x, spot.height_m + this.u * 0.45, spot.y);
    label.userData.drill = true;
    this.drillGroup.add(marker, ring, label, lines([spot.x, 0, spot.y, spot.x, spot.height_m, spot.y], color, 0.6));
  }

  // The wall under the pointer whose room side faces the camera, so a click goes "through" the near wall
  // to the far wall you can see into (coincident walls of two rooms face opposite ways, so one wins).
  // Walls overlap in a zoomed-out view, so a wall of the room the photo was taken in wins over others.
  pickWall(preferZone) {
    const direction = this.raycaster.ray.direction;
    const facing = this.raycaster.intersectObjects(this.wallHits, false).filter((h) => {
      const [nx, ny] = h.object.userData.wall.normals[Math.floor(h.faceIndex / 2)];
      return nx * direction.x + ny * direction.z < 0;
    });
    const hit = facing.find((h) => h.object.userData.wall.zone === preferZone) ?? facing[0];
    if (!hit) return null;
    const { zone, polygon } = hit.object.userData.wall;
    const wall = Math.floor(hit.faceIndex / 2);
    const local = hit.object.worldToLocal(hit.point.clone());
    const [ax, ay] = polygon[wall], [bx, by] = polygon[(wall + 1) % polygon.length];
    const length = Math.hypot(bx - ax, by - ay);
    const along = Math.max(0, Math.min(length, ((local.x - ax) * (bx - ax) + (local.z - ay) * (by - ay)) / length));
    const height = Math.max(0, Math.min(this.map.plan.floor_height_m, local.y));
    const down = (v) => Math.floor(v * 100) / 100; // never round past the wall's end or top
    const round = (v) => Math.round(v * 100) / 100;
    return { zone_id: zone, wall, along_m: down(along), height_m: down(height),
      x: round(ax + (bx - ax) * along / length), y: round(ay + (by - ay) * along / length),
      normal: hit.object.userData.wall.normals[wall] };
  }

  replay(previous) {
    const oldItems = new Map(previous.items.map((item) => [item.tag, item]));
    const oldAmendments = new Set(previous.amendments.map((a) => a.id));
    const newAmendments = new Set(this.map.amendments.map((a) => a.id));
    const changed = new Set([
      ...previous.amendments.filter((a) => !newAmendments.has(a.id)),
      ...this.map.amendments.filter((a) => !oldAmendments.has(a.id)),
    ].map((a) => normaliseTag(a.tag)));
    this.replayStart = performance.now();
    this.changes = [];
    for (const [tag, item] of this.items) {
      const old = oldItems.get(tag);
      if (!old) continue;
      const to = item.group.position.clone();
      const from = new THREE.Vector3(old.position[0], 0, old.position[1]);
      if (from.equals(to) && !changed.has(normaliseTag(tag))) continue;
      item.group.position.copy(from);
      const originalColor = item.mesh.material.color.clone();
      this.changes.push({ item, from, to, originalColor });
    }
  }

  present(on) {
    this.presenting = on;
    if (on && this.preset === "top") this.reset();
  }

  setActive(on) {
    this.active = on;
    if (on) {
      this.lastFrame = null;
      this.renderer.setAnimationLoop((now) => this.render(now));
      if (this.map) this.resize();
    } else {
      this.renderer.setAnimationLoop(null);
      this.flight = null;
    }
  }

  render(now) {
    if (!this.map) return;
    const delta = this.lastFrame == null ? 0 : Math.min((now - this.lastFrame) / 1000, 0.05);
    this.lastFrame = now;
    for (const halo of this.halos) {
      const pulse = this.motion.matches ? 0.5 : 0.5 + 0.5 * Math.sin(now / 290);
      halo.scale.setScalar(1 + 0.22 * pulse);
      halo.material.opacity = 0.66 - 0.3 * pulse;
    }
    if (this.changes?.length) {
      const t = this.motion.matches ? 1 : Math.min((now - this.replayStart) / 1100, 1);
      for (const { item, from, to, originalColor } of this.changes) {
        item.group.position.lerpVectors(from, to, ease(t));
        item.mesh.material.color.copy(originalColor).lerp(new THREE.Color(this.c.accent), Math.sin(Math.PI * t) * 0.75);
      }
      if (t === 1) this.changes = [];
    }
    if (this.flight) {
      const f = this.flight;
      const t = this.motion.matches ? 1 : Math.min((now - f.start) / 650, 1);
      const next = new THREE.Vector3().lerpVectors(f.from, f.target, ease(Math.max(0, t)));
      if (f.direction) {
        const direction = f.fromDirection.clone().lerp(f.direction, ease(Math.max(0, t))).normalize();
        this.camera.position.copy(next).addScaledVector(direction, f.distance);
      } else this.camera.position.add(next.clone().sub(this.controls.target));
      this.controls.target.copy(next);
      this.camera.zoom = THREE.MathUtils.lerp(f.fromZoom, f.zoom, ease(Math.max(0, t)));
      this.camera.updateProjectionMatrix();
      if (t === 1) this.flight = null;
    }
    this.controls.autoRotate = Boolean(this.presenting && this.preset !== "top" && !this.motion.matches && !this.flight);
    this.controls.update(delta);
    this.draw();
  }

  draw() {
    const width = this.container.clientWidth, height = this.container.clientHeight;
    const worldPerPixel = (this.camera.top - this.camera.bottom) / (this.camera.zoom * Math.max(1, height));
    const projected = new THREE.Vector3();
    const zoneLabels = [], occupied = [];
    this.camera.updateMatrixWorld();
    for (const label of this.labels) {
      if (!shown(label)) continue; // a hidden layer's labels don't push the room names around
      const [aspect, pixels] = label.userData.labelSize;
      label.scale.set(pixels * aspect * worldPerPixel, pixels * worldPerPixel, 1);
      label.getWorldPosition(projected).project(this.camera);
      const x = (projected.x + 1) * width / 2, y = (1 - projected.y) * height / 2;
      const box = { x, y, halfWidth: pixels * aspect / 2, halfHeight: pixels / 2 };
      if (label.userData.isZoneLabel) zoneLabels.push({ label, box });
      else occupied.push(box);
    }
    for (const { label, box } of zoneLabels) {
      const spacing = box.halfHeight * 2 + 3;
      const offset = [0, spacing, -spacing, spacing * 2, -spacing * 2].find((dy) => {
        const y = box.y + dy;
        return y >= box.halfHeight && y <= height - box.halfHeight && !occupied.some((other) =>
          Math.abs(box.x - other.x) < box.halfWidth + other.halfWidth + 2
          && Math.abs(y - other.y) < box.halfHeight + other.halfHeight + 2);
      }) ?? 0;
      label.center.y = 0.5 + offset / (box.halfHeight * 2);
      occupied.push({ ...box, y: box.y + offset });
    }
    this.renderer.render(this.scene, this.camera);
  }

  download() {
    this.draw();
    const source = this.renderer.domElement;
    const pixelRatio = this.renderer.getPixelRatio();
    const footer = Math.round((this.notes.length ? 54 : 36) * pixelRatio);
    const image = document.createElement("canvas");
    image.width = source.width;
    image.height = source.height + footer;
    const ctx = image.getContext("2d");
    ctx.drawImage(source, 0, 0);
    ctx.fillStyle = this.c.surface;
    ctx.fillRect(0, source.height, image.width, footer);
    ctx.scale(pixelRatio, pixelRatio);
    ctx.fillStyle = this.c.ink;
    ctx.font = "600 13px system-ui";
    const y = source.height / pixelRatio + 19;
    ctx.fillText(`${this.map.project_name} · ${this.map.plan.level} · v${this.map.version}${this.map.synthetic ? " · synthetic data" : ""}`, 14, y, image.width / pixelRatio - 28);
    if (this.notes.length) {
      ctx.fillStyle = this.c.muted;
      ctx.font = "12px system-ui";
      ctx.fillText(this.notes.join(" · "), 14, y + 19, image.width / pixelRatio - 28);
    }
    const link = document.createElement("a");
    link.download = `${this.map.project_id}-v${this.map.version}-3d.png`;
    link.href = image.toDataURL("image/png");
    link.click();
  }
}
