// Ideal Site Map viewer. The SVG viewBox is the plan frame in metres, so there is
// exactly one plan-to-screen transform (the browser's). No build step.
const NS = "http://www.w3.org/2000/svg";
const $ = (id) => document.getElementById(id);
const OP = { eq: "=", gte: "≥", lte: "≤", in: "in" };
const RANK = { critical: 0, warning: 1, info: 2 };

const state = { projectId: null, map: null, view: null, sel: null };
let view3d, viewRequest = 0, mapRequest = 0;

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}
function s(tag, attrs = {}) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}
async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

// ------------------------------------------------------------------ helpers
const flagsFor = (subject) => state.map.flags.filter((f) => f.subject === subject);
function worst(tag) {
  const fs = flagsFor(tag).filter((f) => f.severity !== "info");
  if (fs.some((f) => f.severity === "critical")) return "crit";
  if (fs.length) return "warn";
  return "ok";
}
function centroid(poly) {
  let a = 0, cx = 0, cy = 0;
  for (let i = 0; i < poly.length; i++) {
    const [x1, y1] = poly[i], [x2, y2] = poly[(i + 1) % poly.length];
    const c = x1 * y2 - x2 * y1;
    a += c; cx += (x1 + x2) * c; cy += (y1 + y2) * c;
  }
  a /= 2;
  return Math.abs(a) < 1e-9 ? poly[0] : [cx / (6 * a), cy / (6 * a)];
}
const zoneName = (id) => state.map.zones.find((z) => z.id === id)?.name ?? id;

function citeChips(citations) {
  const projectId = state.map.project_id;
  return h("div", { class: "cites" }, citations.map((c) => {
    const holder = h("span");
    const chip = h("button", {
      class: "cite", title: `${c.source_type}: ${c.excerpt}`,
      onclick: async (e) => {
        e.stopPropagation();
        if (holder.firstChild) { holder.replaceChildren(); return; }
        try {
          const r = await api(`api/projects/${projectId}/citations/resolve`, {
            method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(c),
          });
          holder.replaceChildren(r.resolved
            ? h("code", { class: "source" }, `${c.doc} · ${c.locator}\n${r.source_text}`)
            : h("code", { class: "source bad" }, `Did not resolve in project files (${c.source_type}). Excerpt: ${c.excerpt}`));
        } catch (err) { holder.replaceChildren(h("code", { class: "source bad" }, String(err))); }
      },
    }, `${c.doc} · ${c.locator}`);
    return h("span", c.source_type === "geometry_defaults" ? { class: "only-3d" } : {}, chip, holder);
  }));
}

// ------------------------------------------------------------------ map
function drawMap() {
  const svg = $("map"), m = state.map, { width_m: W, height_m: H } = m.plan;
  svg.replaceChildren();
  const u = Math.max(W, H) / 60; // symbol scale: pins and text stay readable on any plan size
  svg.style.setProperty("--u", u);
  if (!state.view) state.view = { x: -2 * u, y: -2 * u, w: W + 4 * u, h: H + 5 * u };
  setView();

  // Projects made with /setup keep the traced drawing; show it faintly under the plan (absent for samples).
  if (state.projects?.find((p) => p.id === m.project_id)?.editable) {
    const img = s("image", { href: `api/projects/${m.project_id}/files/underlay`, x: 0, y: 0, width: W, height: H,
      preserveAspectRatio: "none", class: "underlay" });
    img.addEventListener("error", () => img.remove());
    svg.append(img);
  }

  const grid = s("g");
  for (let x = 0; x <= W; x++) grid.append(s("line", { x1: x, y1: 0, x2: x, y2: H, class: x % 5 ? "gridl" : "gridl5" }));
  for (let y = 0; y <= H; y++) grid.append(s("line", { x1: 0, y1: y, x2: W, y2: y, class: y % 5 ? "gridl" : "gridl5" }));
  svg.append(grid);

  for (const z of m.zones) {
    const poly = s("polygon", { points: z.polygon.map((p) => p.join(",")).join(" "), class: `zone ${z.kind}${state.sel?.zone === z.id ? " sel" : ""}` });
    poly.addEventListener("click", () => select({ zone: z.id }));
    const t = s("title"); t.textContent = `${z.name} (${z.id})`; poly.append(t);
    svg.append(poly);
    // label in the zone's top-left corner so it never sits under a pin
    const minX = Math.min(...z.polygon.map((p) => p[0])), minY = Math.min(...z.polygon.map((p) => p[1]));
    const inside = z.polygon.some(([x, y]) => x === minX && y === minY);
    const [lx, ly] = inside ? [minX + 0.4 * u, minY + 1.2 * u] : centroid(z.polygon);
    const maxX = Math.max(...z.polygon.map((p) => p[0]));
    const fits = z.name.length * 0.55 * u < maxX - minX - 0.6 * u; // ~0.55u per character
    const label = s("text", { x: lx, y: ly, class: "zlabel" }); label.textContent = fits ? z.name : "";
    if (fits) svg.append(label);
  }

  for (const it of m.items) {
    const [x, y] = it.position, sev = worst(it.tag);
    const g = s("g");
    if (sev === "crit") g.append(s("circle", { cx: x, cy: y, r: 1.25 * u, class: "halo" }));
    const c = s("circle", { cx: x, cy: y, r: 0.75 * u, class: `pin ${sev}${state.sel?.tag === it.tag ? " sel" : ""}` });
    c.addEventListener("click", (e) => { e.stopPropagation(); select({ tag: it.tag }); });
    const t = s("title"); t.textContent = `${it.tag}: ${it.description}`; c.append(t);
    const lbl = s("text", { x, y: y - 1.1 * u, class: "plabel" }); lbl.textContent = it.tag;
    g.append(c, lbl); svg.append(g);
  }

  const sc = s("g", { class: "scale" });
  const bar = W >= 30 ? 5 : 1, by = H + 1.5 * u;
  sc.append(s("line", { x1: 0, y1: by, x2: bar, y2: by }), s("line", { x1: 0, y1: by - 0.4 * u, x2: 0, y2: by + 0.4 * u }), s("line", { x1: bar, y1: by - 0.4 * u, x2: bar, y2: by + 0.4 * u }));
  const st = s("text", { x: bar + 0.6 * u, y: by + 0.3 * u }); st.textContent = `${bar} m · ${m.plan.level} · ${m.plan.drawing_ref}`;
  sc.append(st); svg.append(sc);
}
function setView() { const v = state.view; $("map").setAttribute("viewBox", `${v.x} ${v.y} ${v.w} ${v.h}`); }

function enablePanZoom() {
  const svg = $("map");
  svg.addEventListener("wheel", (e) => {
    e.preventDefault();
    const v = state.view, r = svg.getBoundingClientRect();
    const scale = Math.max(v.w / r.width, v.h / r.height); // preserveAspectRatio "meet"
    const ox = (r.width * scale - v.w) / 2, oy = (r.height * scale - v.h) / 2;
    const px = v.x - ox + (e.clientX - r.left) * scale, py = v.y - oy + (e.clientY - r.top) * scale;
    const k = e.deltaY > 0 ? 1.15 : 1 / 1.15;
    state.view = { x: px - (px - v.x) * k, y: py - (py - v.y) * k, w: v.w * k, h: v.h * k };
    setView();
  }, { passive: false });
  let drag = null;
  svg.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, y: e.clientY, v: { ...state.view }, moved: false }; });
  window.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const r = svg.getBoundingClientRect(), scale = Math.max(drag.v.w / r.width, drag.v.h / r.height);
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) { drag.moved = true; svg.classList.add("dragging"); }
    state.view = { ...drag.v, x: drag.v.x - dx * scale, y: drag.v.y - dy * scale };
    setView();
  });
  window.addEventListener("pointerup", () => { drag = null; svg.classList.remove("dragging"); });
  svg.addEventListener("click", (e) => { if (e.target === svg) select(null); }, true);
}

// ------------------------------------------------------------------ panel
function flagItem(f) {
  return h("li", { class: f.severity, onclick: () => {
    const item = state.map.items.find((i) => i.tag === f.subject);
    const zone = state.map.zones.find((z) => z.id === f.subject);
    if (item) select({ tag: item.tag }); else if (zone) select({ zone: zone.id }); else select({ flag: f });
  } }, h("div", { class: "code" }, `${f.severity.toUpperCase()} · ${f.code} · ${f.subject}`), h("div", {}, f.message));
}

function itemDetail(it) {
  const reqs = it.requirements.map((r) => h("div", { class: "req" },
    h("div", {}, h("b", {}, `${r.attribute} ${OP[r.op]} ${r.value}${r.unit ? " " + r.unit : ""}`), " ", h("span", { class: "badge" }, r.scope)),
    h("div", { class: "muted small" }, `${r.clause}: ${r.text}`),
    citeChips(r.citations),
    r.supersedes.length ? h("div", { class: "super" }, "supersedes ", r.supersedes.map((c) => c.locator).join(", ")) : null));
  const po = it.po;
  const fl = flagsFor(it.tag).sort((a, b) => RANK[a.severity] - RANK[b.severity]);
  return [
    h("h2", {}, it.tag, " ", h("span", { class: "badge" }, it.expected_status),
      it.geometry_assumed ? [" ", h("span", { class: "badge only-3d" }, "assumed size")] : null),
    h("p", { class: "muted small" }, it.description),
    h("dl", { class: "kv" },
      h("dt", {}, "Zone"), h("dd", {}, `${zoneName(it.zone_id)} (${it.zone_id})`),
      h("dt", {}, "Position"), h("dd", {}, `x ${it.position[0]} m, y ${it.position[1]} m`),
      h("dt", {}, "Category"), h("dd", {}, it.category),
      h("dt", {}, "Need by"), h("dd", {}, it.need_by ?? "no schedule activity"),
      h("dt", {}, "Confidence"), h("dd", { class: "conf" }, it.confidence.toFixed(2))),
    h("p", { class: "muted small only-3d" }, it.footprint_m && it.height_m != null
      ? `${it.footprint_m.join(" × ")} m footprint · ${it.height_m} m high · ${it.rotation_deg == null ? "rotation unstated" : `${it.rotation_deg}° rotation`}`
      : "Incomplete dimensions · location marker shown"),
    citeChips(it.citations),
    fl.length ? [h("h4", {}, "Flags"), h("ul", { class: "flaglist" }, fl.map(flagItem))] : null,
    h("h4", {}, "Requirements"), reqs.length ? reqs : h("p", { class: "muted small" }, "No spec clause applies."),
    h("h4", {}, "Purchase order"),
    po ? [h("dl", { class: "kv" },
      h("dt", {}, "PO line"), h("dd", {}, `${po.po_id} line ${po.line}`),
      h("dt", {}, "Vendor"), h("dd", {}, po.vendor),
      h("dt", {}, "Model"), h("dd", {}, `${po.manufacturer} ${po.model}`),
      h("dt", {}, "Attributes"), h("dd", {}, Object.entries(po.attributes).map(([k, v]) => `${k}=${v}`).join(", ") || "none stated"),
      h("dt", {}, "Promised"), h("dd", {}, po.promised_date ?? "not stated"),
      h("dt", {}, "Match"), h("dd", { class: "conf" }, po.match_confidence.toFixed(2))), citeChips(po.citations)]
      : h("p", { class: "muted small" }, "No PO line matches this item."),
    h("h4", {}, "Schedule"),
    it.activities.length ? it.activities.map((a) => h("div", { class: "req" }, h("div", {}, `${a.activity_id} · ${a.name}`),
      h("div", { class: "muted small" }, `${a.start} → ${a.finish}`), citeChips(a.citations)))
      : h("p", { class: "muted small" }, "Not in any schedule activity."),
  ];
}

function zoneDetail(z) {
  const items = state.map.items.filter((i) => i.zone_id === z.id);
  const fl = state.map.flags.filter((f) => f.subject === z.id || items.some((i) => i.tag === f.subject));
  return [
    h("h2", {}, z.name), h("p", { class: "muted small" }, `${z.id} · ${z.kind}${z.marker_id ? " · marker " + z.marker_id : " · no photo marker"}`),
    citeChips(z.citations),
    state.map.plan.geometry_citation
      ? h("div", { class: "only-3d" }, h("h4", {}, "Level geometry"), citeChips([state.map.plan.geometry_citation]))
      : null,
    h("h4", {}, `Planned items (${items.length})`),
    items.length ? h("ul", { class: "flaglist" }, items.map((i) => h("li", { onclick: () => select({ tag: i.tag }) },
      h("div", { class: "code" }, i.tag), h("div", {}, i.description)))) : h("p", { class: "muted small" }, "Nothing planned here."),
    h("h4", {}, `Open flags (${fl.length})`),
    fl.length ? h("ul", { class: "flaglist" }, fl.map(flagItem)) : h("p", { class: "muted small" }, "None."),
  ];
}

function select(sel, { fly = true } = {}) {
  state.sel = sel;
  const d = $("detail");
  const nodes = (parts) => parts.flat().filter((n) => n != null && n !== false); // skip empty optional sections
  if (sel?.tag) d.replaceChildren(...nodes(itemDetail(state.map.items.find((i) => i.tag === sel.tag))));
  else if (sel?.zone) d.replaceChildren(...nodes(zoneDetail(state.map.zones.find((z) => z.id === sel.zone))));
  else if (sel?.flag) d.replaceChildren(h("h2", {}, sel.flag.subject), h("p", {}, sel.flag.message), citeChips(sel.flag.citations));
  else d.replaceChildren(h("h2", {}, "Select a pin or zone"), h("p", { class: "muted" }, "Every fact on this map is compiled from a source record. Click a citation to see the exact row or clause it came from."));
  if (view3d?.active) view3d.select(sel, fly);
  else drawMap();
}

function drawLists() {
  const m = state.map;
  $("flags").replaceChildren(...m.flags.map(flagItem));
  $("flagcount").textContent = `(${m.flags.filter((f) => f.severity === "critical").length} critical, ${m.flags.length} total)`;
  $("unplaced").replaceChildren(...m.unplaced.map((u) => h("li", { class: "warning", onclick: () => select({ flag: { subject: u.ref, message: u.reason, citations: u.citations } }) },
    h("div", { class: "code" }, u.ref), h("div", {}, u.reason))));
  $("unplacedcount").textContent = `(${m.unplaced.length})`;
  $("subtitle").textContent = `${m.project_name}${m.synthetic ? " · synthetic data" : ""} · v${m.version} · ${m.items.length} items · as of ${new Date(m.as_of).toLocaleString()}`;
}

// ------------------------------------------------------------------ loading
function showMap(map) {
  const previous = state.map;
  state.map = map;
  drawLists();
  if (view3d?.active) updateScene(previous);
  const { sel } = state;
  const keep = sel && (!sel.tag || map.items.some((i) => i.tag === sel.tag))
    && (!sel.zone || map.zones.some((z) => z.id === sel.zone));
  select(keep ? sel : null, { fly: false });
}
async function loadMap(version) {
  const request = ++mapRequest;
  const map = await api(`api/projects/${state.projectId}/ideal?version=${version}`);
  if (request === mapRequest) showMap(map);
}
// ------------------------------------------------------------------ Site Memory link
// The server mirrors approvals from the Site Memory dashboard into new Ideal-map versions. Poll for them,
// and follow along (with the 3D replay animation) when the viewer is on the latest version.
function versionOptions(versions) {
  $("version").replaceChildren(...versions.map((v) => h("option", { value: v.version }, `v${v.version} · ${v.summary}`)));
}
function showLink(st) {
  const el = $("link-status");
  el.hidden = !st?.linked;
  if (!st?.linked) return;
  el.className = `link ${st.connected ? "ok" : st.connected === false ? "off" : ""}`;
  el.textContent = st.connected ? "Site Memory · live" : st.connected === false ? "Site Memory · offline" : "Site Memory · connecting";
  el.title = st.connected
    ? `Approvals in the Site Memory dashboard (${st.backend}) become new versions here. Applied: ${st.applied.join(", ") || "none yet"}.`
      + (Object.keys(st.skipped).length ? `
Not map changes: ${Object.entries(st.skipped).map(([k, v]) => `${k} (${v})`).join("; ")}` : "")
    : st.error || "";
}
async function poll() {
  const id = state.projectId;
  if (!id || document.hidden) return;
  try {
    const st = await api(`api/projects/${id}/site-memory`);
    if (id !== state.projectId) return;
    showLink(st);
    if (!st.linked) return;
    const versions = await api(`api/projects/${id}/ideal/versions`);
    const shown = $("version").options.length;
    if (id !== state.projectId || versions.length <= shown) return;
    const onLatest = Number($("version").value) === shown;
    versionOptions(versions);
    if (onLatest) {
      $("version").value = versions.length;
      await loadMap(versions.length);
    } else $("version").value = state.map.version;
  } catch (err) { console.warn("Site Memory poll failed", err); }
}

async function loadProject(id) {
  const request = ++mapRequest;
  state.projectId = id; state.view = null; state.sel = null;
  const editable = state.projects?.find((p) => p.id === id)?.editable;
  $("edit-trace").hidden = !editable;
  $("edit-trace").href = `setup?project=${encodeURIComponent(id)}`;
  $("version").disabled = true;
  const versions = await api(`api/projects/${id}/ideal/versions`);
  if (request !== mapRequest) return;
  const map = await api(`api/projects/${id}/ideal`);
  if (request !== mapRequest) return;
  versionOptions(versions);
  $("version").value = map.version;
  $("version").disabled = false;
  showMap(map);
}

// ------------------------------------------------------------------ renderer switch
function setPresentation(on) {
  document.querySelector(".layout").classList.toggle("presenting", on);
  $("present3d").setAttribute("aria-pressed", on);
  $("present3d").textContent = on ? "Exit presentation" : "Present";
  view3d?.present(on);
}

function updateScene(previous) {
  view3d.setMap(state.map, previous);
  $("explode3d").disabled = view3d.levelCount < 2;
  $("explode3d").value = view3d.explode;
  const notes = view3d.notes;
  $("scene-note").textContent = notes.join(" · ");
  $("scene-note").hidden = !notes.length;
}

async function switchView(to3d) {
  const request = ++viewRequest;
  $("view-status").hidden = true;
  if (to3d && !view3d) {
    $("view-status").textContent = "Loading 3D view…";
    $("view-status").hidden = false;
    try {
      const { SiteView3D } = await import(new URL("static/view3d.js", document.baseURI).href);
      if (request !== viewRequest) return;
      view3d = new SiteView3D($("scene3d"), { select, worst, centroid });
    } catch (err) {
      if (request !== viewRequest) return;
      $("view-status").textContent = "3D is unavailable. Check WebGL and the connection to the script CDNs.";
      console.error(err);
      return;
    }
    $("view-status").hidden = true;
  }
  $("show-2d").setAttribute("aria-pressed", !to3d);
  $("show-3d").setAttribute("aria-pressed", to3d);
  $("map").toggleAttribute("hidden", to3d);
  $("scene3d").hidden = $("tools3d").hidden = !to3d;
  $("map-hint").textContent = to3d ? "Drag to orbit · right-drag to pan · scroll to zoom · click to select"
    : "Scroll to zoom · drag to pan · click a pin or zone";
  document.querySelector(".layout").classList.toggle("has-3d", to3d);
  view3d?.setActive(to3d);
  if (to3d) {
    updateScene();
    view3d.select(state.sel, false);
  } else {
    $("scene-note").hidden = true;
    setPresentation(false);
    if (state.map) drawMap();
  }
}

function enableViewSwitcher() {
  $("show-2d").onclick = () => switchView(false);
  $("show-3d").onclick = () => { if (state.map && !view3d?.active) switchView(true); };
  $("reset3d").onclick = () => view3d.reset();
  $("top3d").onclick = () => view3d.topDown();
  $("present3d").onclick = () => setPresentation($("present3d").getAttribute("aria-pressed") !== "true");
  $("png3d").onclick = () => view3d.download();
  $("explode3d").oninput = (e) => view3d.setExplode(Number(e.target.value));
}

(async function init() {
  const all = await api("api/projects");
  // A project started in /setup has no plan until its drawing is traced; it opens in setup instead.
  const ps = all.filter((p) => p.traced !== false);
  state.projects = all;
  if (!ps.length) { location.href = "setup"; return; }
  $("project").replaceChildren(...ps.map((p) => h("option", { value: p.id }, `${p.name} · ${p.id}`)));
  $("project").addEventListener("change", (e) => loadProject(e.target.value));
  $("version").addEventListener("change", (e) => loadMap(e.target.value));
  enablePanZoom();
  enableViewSwitcher();
  // Deep links from the Site Memory dashboard: ?project=alpha-l3&tag=DB-3C&view=3d
  const q = new URLSearchParams(location.search);
  if (all.some((p) => p.id === q.get("project") && p.traced === false)) { location.href = `setup?project=${encodeURIComponent(q.get("project"))}`; return; }
  const start = ps.some((p) => p.id === q.get("project")) ? q.get("project") : ps[0].id;
  $("project").value = start;
  await loadProject(start);
  if (q.get("view") === "3d") await switchView(true);
  const tag = state.map.items.find((i) => i.tag.toUpperCase() === (q.get("tag") || "").toUpperCase())?.tag;
  if (tag) select({ tag });
  poll();
  setInterval(poll, 5000);
})();
