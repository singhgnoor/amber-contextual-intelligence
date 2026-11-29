import * as THREE from "three";
import { OrbitControls } from "https://cdn.jsdelivr.net/npm/three@0.180.0/examples/jsm/controls/OrbitControls.js";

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
    this.bindPicking(canvas);
    new ResizeObserver(() => { if (this.active && this.map) this.resize(); }).observe(container);
    // Rebuild in the new palette when the OS (or a data-theme attribute) switches light/dark.
    const retheme = () => this.applyTheme();
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", retheme);
    new MutationObserver(retheme).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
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
    const level = this.levelAt(this.datum);
    this.buildGrid(level, width, depth);
    for (const zone of map.zones) this.buildZone(level, zone, wallHeight);
    for (const item of map.items) this.buildItem(level, item);
    this.buildScale(level, width, depth);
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
        side: THREE.DoubleSide, transparent: true, opacity: 0.18, depthWrite: false,
      }));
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
      const [hit] = this.raycaster.intersectObjects(this.itemHits, false);
      const zone = hit ? null : this.raycaster.intersectObjects(this.zoneHits, false)[0];
      this.hooks.select((hit ?? zone)?.object.userData.selection ?? null);
    });
  }

  select(sel, fly) {
    this.selected = sel;
    for (const [tag, item] of this.items) item.selection.visible = sel?.tag === tag;
    for (const [id, outline] of this.zones) outline.material.color.set(sel?.zone === id ? this.c.accent : this.c.edge);
    if (!fly) return;
    this.flight = null;
    const item = this.items.get(sel?.tag);
    if (!item) return;
    const target = item.group.getWorldPosition(new THREE.Vector3());
    target.y += item.mesh.position.y;
    const zoom = Math.max(1, Math.min(5, this.span / Math.max(item.height * 5, item.radius * 8)));
    this.flight = {
      start: performance.now(), target, zoom,
      from: this.controls.target.clone(), fromZoom: this.camera.zoom,
    };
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
      this.camera.position.add(next.clone().sub(this.controls.target));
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
