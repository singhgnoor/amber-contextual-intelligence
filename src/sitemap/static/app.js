// Ideal Site Map viewer. The SVG viewBox is the plan frame in metres, so there is
// exactly one plan-to-screen transform (the browser's). No build step.
const NS = "http://www.w3.org/2000/svg";
const $ = (id) => document.getElementById(id);
const OP = { eq: "=", gte: "≥", lte: "≤", in: "in" };
const RANK = { critical: 0, warning: 1, info: 2 };

const state = { projectId: null, map: null, view: null, sel: null, photos: { photos: [], pins: {} }, cropDraft: null, pinning: null,
  services: { services: [], records: [], undocumented_zones: [] }, showServices: true, drilling: false, drill: null,
  installs: { elements: [], ghosts: [] }, hidden: new Set() };
let view3d, viewRequest = 0, mapRequest = 0, photoSig = "", serviceSig = "", installSig = "";
// Install checks (from Site Memory): a mark on each planned item a worker's photos confirmed, a ghost where a unit was seen instead.
const INSTALL_MARK = { installed: ["✓", "ok"], installed_with_issue: ["!", "warn"], wrong_item: ["✗", "crit"], wrong_room: ["→", "crit"],
  against_decision: ["⚠", "warn"], ambiguous: ["?", "q"], unreadable: ["?", "q"] };
const installOf = (tag) => state.installs.elements.find((e) => e.tag === tag);
const installsShown = () => !state.hidden.has("installs");
// Layers: groups a site manager can show or hide in 2D and 3D. Equipment is grouped by the category the compiler
// gives each item (any category not listed falls under "Other equipment", so no project needs code changes).
const LAYER_GROUPS = [
  { id: "electrical", label: "Electrical distribution",
    cats: ["switchboard", "switchgear", "panelboard", "distribution_board", "transfer_switch", "generator", "transformer", "mcc", "busway"] },
  { id: "power", label: "UPS, batteries & PDUs", cats: ["ups", "battery", "pdu", "rpp", "static_switch"] },
  { id: "mechanical", label: "Cooling & mechanical",
    cats: ["chiller", "crah", "crac", "ahu", "fcu", "pump", "fan", "cooling_tower", "water_heater", "tank", "boiler"] },
  { id: "other", label: "Other equipment", cats: [] },
];
const layerOf = (category) => LAYER_GROUPS.find((g) => g.cats.includes(category))?.id ?? "other";
const itemShown = (it) => !state.hidden.has(layerOf(it.category));
const serviceShown = (svc) => state.showServices && !state.hidden.has(`svc:${svc.kind}`);
const SERVICE_COLORS = {
  water_pipe: "#2f7fd8", sprinkler_pipe: "#d94141", gas_pipe: "#e2b100", electrical_conduit: "#ef8a12",
  data_conduit: "#8d62d9", drain_pipe: "#7f8c99", other: "#8a8580",
};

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

  for (const it of m.items.filter(itemShown)) {
    const [x, y] = it.position, sev = worst(it.tag);
    const g = s("g");
    if (sev === "crit") g.append(s("circle", { cx: x, cy: y, r: 1.25 * u, class: "halo" }));
    const c = s("circle", { cx: x, cy: y, r: 0.75 * u, class: `pin ${sev}${state.sel?.tag === it.tag ? " sel" : ""}` });
    c.addEventListener("click", (e) => { e.stopPropagation(); select({ tag: it.tag }); });
    const t = s("title"); t.textContent = `${it.tag}: ${it.description}`; c.append(t);
    const lbl = s("text", { x, y: y - 1.1 * u, class: "plabel" }); lbl.textContent = it.tag;
    g.append(c, lbl);
    const inst = installsShown() && installOf(it.tag);
    const mark = inst && INSTALL_MARK[inst.status];
    if (mark) {
      const b = s("g", { class: `ibadge ${mark[1]}` });
      b.append(s("circle", { cx: x + 0.8 * u, cy: y + 0.7 * u, r: 0.5 * u }));
      const bt = s("text", { x: x + 0.8 * u, y: y + 0.88 * u }); bt.textContent = mark[0];
      const tt = s("title"); tt.textContent = `${inst.label}: ${inst.message}`;
      b.append(bt, tt);
      b.addEventListener("click", (e) => { e.stopPropagation(); select({ tag: it.tag }); });
      g.append(b);
    }
    svg.append(g);
  }

  if (installsShown()) {
    for (const gh of state.installs.ghosts) {
      const g = s("g", { class: `ghost ${gh.severity === "critical" ? "crit" : "warn"}${state.sel?.ghost === gh.id ? " sel" : ""}` });
      // installed against a move decision: the line goes to where the decision puts the unit
      if (gh.decision?.x != null) g.append(s("line", { x1: gh.x, y1: gh.y, x2: gh.decision.x, y2: gh.decision.y, class: "glink" }));
      else for (const tag of gh.tags) {
        const planned = m.items.find((i) => i.tag === tag);
        if (planned && itemShown(planned)) g.append(s("line", { x1: gh.x, y1: gh.y, x2: planned.position[0], y2: planned.position[1], class: "glink" }));
      }
      const c = s("circle", { cx: gh.x, cy: gh.y, r: 0.85 * u });
      const lbl = s("text", { x: gh.x, y: gh.y + 1.9 * u, class: "plabel" }); lbl.textContent = `seen: ${gh.label}${gh.approximate ? " *" : ""}`;
      const t = s("title"); t.textContent = gh.message;
      c.append(t);
      g.append(c, lbl);
      g.addEventListener("click", (e) => { e.stopPropagation(); select({ ghost: gh.id }); });
      svg.append(g);
    }
  }

  if (state.showServices) {
    for (const svc of state.services.services.filter(serviceShown)) {
      const line = s("polyline", { points: svc.path.map(([x, y]) => `${x},${y}`).join(" "),
        class: `svc${state.sel?.service === svc.id ? " sel" : ""}`, stroke: SERVICE_COLORS[svc.kind] ?? SERVICE_COLORS.other });
      line.addEventListener("click", (e) => { e.stopPropagation(); select({ service: svc.id }); });
      const t = s("title"); t.textContent = `${svc.label} (behind the wall)`; line.append(t);
      svg.append(line);
    }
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
  return h("li", { class: f.severity, role: "button", tabindex: "0",
    onkeydown(e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); this.click(); } },
    onclick: () => {
    const item = state.map.items.find((i) => i.tag === f.subject);
    const zone = state.map.zones.find((z) => z.id === f.subject);
    if (item) select({ tag: item.tag, focusFlag: f });
    else if (zone) select({ zone: zone.id });
    else select({ flag: f });
  } }, h("div", { class: "code" }, `${f.subject} · ${f.severity}`), h("div", {}, f.message), h("small", {class:"muted"}, f.code.replaceAll("_", " ").toLowerCase()));
}

function selectedFlag(f) {
  const title = f.code.replaceAll("_", " ").toLowerCase();
  return h("li", { class: f.severity }, h("details", f.severity === "critical" || f === state.sel?.focusFlag ? {open:""} : {},
    h("summary", {}, f.severity + " · " + title),
    h("div", { title: f.code }, f.message),
    f.citations?.length ? citeChips(f.citations) : null));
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
    installSection(it),
    fl.length ? [h("h4", {}, "Flags (" + fl.length + ")"), h("ul", { class: "flaglist" }, fl.map(selectedFlag))] : null,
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
    behindWalls(z),
    roomBrief(z),
  ];
}

// ------------------------------------------------------------------ install checks (from Site Memory)
function installSection(it) {
  if (!state.installs.linked) return null;
  const inst = installOf(it.tag);
  const ghosts = state.installs.ghosts.filter((g) => g.tags.includes(it.tag));
  if (!inst && !ghosts.length) {
    return [h("h4", {}, "Install check"), h("p", { class: "muted small" },
      state.installs.connected === false ? "Site Memory is offline, so install checks can't be shown."
        : "No install check has photographed this item yet. That means unchecked, not missing.")];
  }
  const mark = inst && INSTALL_MARK[inst.status];
  // one flat list: the detail panel flattens a section only one level deep
  return [
    h("h4", {}, "Install check"),
    ...(inst ? [h("div", { class: `verdict v-${{ ok: "ok", warn: "check", crit: "stop", q: "check" }[mark?.[1]] ?? "check"}` },
      `${mark?.[0] ?? ""} ${inst.label}`),
    h("p", { class: "small" }, inst.message),
    h("p", { class: "muted small" }, `${inst.check_id} · ${(inst.captured_at ?? "").slice(0, 10)} · confidence ${inst.confidence.toFixed(2)}`),
    plainCites(inst.citations)] : []),
    ...ghosts.map((g) => h("p", { class: "small bad", onclick: () => select({ ghost: g.id }) }, `Seen in ${zoneName(g.zone_id)}: ${g.message}`)),
  ];
}

function ghostDetail(g) {
  return [
    h("h2", {}, `Seen here: ${g.label}`, " ", h("span", { class: "badge" }, { wrong_room: "not its planned room", against_decision: `against ${g.decision?.id ?? "a move decision"}` }[g.status] ?? "not on the plan")),
    h("p", { class: "muted small" }, `${zoneName(g.zone_id)} · ${g.approximate ? "somewhere in this room (no tap given; drawn near the middle, clear of planned units) *" : `x ${g.x} m, y ${g.y} m (where the worker tapped)`}`),
    h("p", {}, g.message),
    h("dl", { class: "kv" },
      h("dt", {}, "Model read"), h("dd", {}, g.model_read ?? "not read (identified by its tag)"),
      h("dt", {}, g.decision ? "Decision puts it in" : "Planned in"), h("dd", {}, g.planned_in.join(", ") || "nothing drawn or ordered matches it"),
      ...(g.decision ? [h("dt", {}, "Decision"), h("dd", {}, `${g.decision.id} (${g.decision.approved ? "approved" : g.decision.status.replace("_", " ")}): ${g.decision.summary}`)] : []),
      h("dt", {}, "Install check"), h("dd", {}, `${g.check_id} · ${(g.seen_at ?? "").slice(0, 10)}`),
      h("dt", {}, "Confidence"), h("dd", { class: "conf" }, g.confidence.toFixed(2))),
    plainCites(g.citations),
    g.tags.length ? h("div", { class: "actions" }, g.tags.filter((t) => state.map.items.some((i) => i.tag === t)).map((t) =>
      h("button", { type: "button", onclick: () => select({ tag: t }) }, `Show planned ${t}`))) : null,
  ];
}

async function loadInstalls(force = false) {
  const id = state.projectId;
  try {
    const data = await api(`api/projects/${id}/installs`);
    const sig = JSON.stringify(data);
    if (id !== state.projectId || (sig === installSig && !force)) return;
    installSig = sig;
    state.installs = data;
    view3d?.setInstalls(data);
    drawLayers();
    if (!view3d?.active) drawMap();
    if (state.sel?.tag || state.sel?.ghost) select(state.sel, { fly: false });
  } catch (err) { console.warn("Install checks unavailable", err); }
}

// ------------------------------------------------------------------ behind the walls + room brief (from Site Memory)
const KIND_BADGE = { critical: "critical", warning: "warning" };
const servicesIn = (zoneId) => state.services.services.filter((svc) => svc.in_walls_of.some((w) => w.code === zoneId));
const svcHeight = (svc) => svc.height_m[0] === svc.height_m[1] ? `${svc.height_m[0]} m` : `${svc.height_m[0]}–${svc.height_m[1]} m`;

function serviceItem(svc) {
  return h("li", { class: KIND_BADGE[svc.criticality] ?? "", onclick: () => { setServices(true); select({ service: svc.id }); } },
    h("div", { class: "code" }, h("i", { class: "svc-sw", style: `background:${SERVICE_COLORS[svc.kind] ?? SERVICE_COLORS.other}` }),
      `${svc.kind_label} · ${svcHeight(svc)} above floor`),
    h("div", {}, svc.label));
}

function behindWalls(z) {
  const { linked, connected } = state.services;
  if (!linked) return null;
  if (connected === false) return [h("h4", {}, "Behind the walls"), h("p", { class: "muted small" }, "Site Memory is offline, so wall records can't be shown.")];
  const list = servicesIn(z.id);
  const documented = !state.services.undocumented_zones.some((u) => u.code === z.id)
    && state.services.records.some((r) => r.zone_id?.endsWith(`:Z${z.id}`));
  return [
    h("h4", {}, `Behind the walls (${list.length})`),
    list.length ? h("ul", { class: "flaglist" }, list.map(serviceItem))
      : h("p", { class: "muted small" }, documented ? "Recorded before close-up: nothing in these walls."
        : "No record of what went into these walls before they were closed. That doesn't mean they're empty."),
    view3d?.active ? h("div", { class: "actions" }, h("button", { type: "button", onclick: startDrill }, "Check before drilling")) : null,
  ];
}

function roomBrief(z) {
  if (!state.services.linked) return null;
  const box = h("div", { class: "brief" }, h("p", { class: "muted small" }, "Loading the room brief…"));
  api(`api/projects/${state.projectId}/rooms/${encodeURIComponent(z.id)}/brief`).then((b) => {
    if (!b.result) { box.replaceChildren(h("p", { class: "muted small" }, b.error ?? "No room brief.")); return; }
    const r = b.result;
    box.replaceChildren(
      h("div", { class: `verdict v-${r.verdict}` }, { ok: "Nothing open", check: "Check before work", stop: "Critical issue open" }[r.verdict]),
      h("ul", { class: "brief-lines" }, r.summary.map((line) => h("li", {}, line))),
      h("p", { class: "muted small" }, `Written by code from the site records · ${b.sources.length} sources`,
        z.marker_id ? [" · door QR ", h("code", {}, z.marker_id)] : null));
  }).catch(() => box.replaceChildren(h("p", { class: "muted small" }, "Site Memory is offline, so the room brief isn't available.")));
  return [h("h4", {}, "Room brief (what the door QR shows)"), box];
}

function serviceDetail(svc) {
  const rec = svc.record;
  return [
    h("h2", {}, svc.label, " ", h("span", { class: "badge" }, "behind the wall")),
    h("p", { class: "muted small" }, h("i", { class: "svc-sw", style: `background:${SERVICE_COLORS[svc.kind] ?? SERVICE_COLORS.other}` }),
      `${svc.kind_label} · ${svc.criticality === "critical" ? "live or pressurised" : "lower risk"}`),
    h("dl", { class: "kv" },
      h("dt", {}, "Size"), h("dd", {}, svc.diameter_mm ? `Ø${svc.diameter_mm} mm${svc.material ? " " + svc.material : ""}` : "not recorded"),
      h("dt", {}, "Carries"), h("dd", {}, svc.carries ?? "not recorded"),
      h("dt", {}, "Height"), h("dd", {}, `${svcHeight(svc)} above the floor`),
      h("dt", {}, "In the walls of"), h("dd", {}, svc.in_walls_of.map((w) => `${w.name} ${w.code}`).join(", ") || "no traced wall"),
      h("dt", {}, "Recorded"), h("dd", {}, rec ? `${rec.closed_on} by ${(rec.recorded_by_role ?? "").replace(/_/g, " ").toLowerCase()} (${rec.method ?? "method not given"})` : "no close-up record")),
    svc.note ? h("p", { class: "small" }, svc.note) : null,
    rec?.note ? h("p", { class: "muted small" }, `Close-up ${rec.id.split(":").pop()}: ${rec.note}`) : null,
    h("p", { class: "muted small only-3d" }, "Drawn thicker than it is so it shows on the plan."),
    plainCites(svc.citations),
    view3d?.active ? h("div", { class: "actions" }, h("button", { type: "button", class: "primary", onclick: startDrill }, "Check before drilling")) : null,
  ];
}

// Citations from Site Memory point at its own files, so they're listed as text rather than resolved here.
function plainCites(citations) {
  return h("div", { class: "cites" }, (citations ?? []).map((c) => h("span", { class: "cite plain", title: c.quote ?? "" },
    c.doc ? `${c.doc} · ${c.locator}` : c.locator ?? c.ref_id)));
}

async function loadServices(force = false) {
  const id = state.projectId;
  try {
    const data = await api(`api/projects/${id}/hidden-services`);
    const sig = JSON.stringify(data);
    if (id !== state.projectId || (sig === serviceSig && !force)) return;
    serviceSig = sig;
    state.services = data;
    view3d?.setServices(data);
    drawLayers();
    if (state.showServices && !view3d?.active) drawMap();
    if (state.sel?.zone || state.sel?.service) select(state.sel, { fly: false });
  } catch (err) { console.warn("Wall records unavailable", err); }
}

function setServices(on) {
  state.showServices = on;
  applyLayers();
}

// ------------------------------------------------------------------ layers panel (2D and 3D)
const layerKey = () => `sitemap-layers:${state.projectId}`;
function saveLayers() {
  try { localStorage.setItem(layerKey(), JSON.stringify({ hidden: [...state.hidden], walls: state.showServices })); } catch { /* private mode */ }
}
function restoreLayers() {
  state.hidden = new Set();
  state.showServices = true;
  try {
    const saved = JSON.parse(localStorage.getItem(layerKey()) || "null");
    if (saved) { state.hidden = new Set(saved.hidden ?? []); state.showServices = saved.walls ?? true; }
  } catch { /* nothing saved */ }
}

function layerSpec() {
  return { hiddenTags: new Set((state.map?.items ?? []).filter((i) => !itemShown(i)).map((i) => i.tag)),
    photos: !state.hidden.has("photos"), walls: state.showServices, installs: installsShown(),
    hiddenKinds: new Set([...state.hidden].filter((k) => k.startsWith("svc:")).map((k) => k.slice(4))) };
}

function applyLayers() {
  saveLayers();
  drawLayers();
  view3d?.setLayers(layerSpec());
  if (!view3d?.active && state.map) drawMap();
}

function drawLayers() {
  if (!state.map) return;
  const toggle = (label, on, count, onchange, { swatch, disabled = false, title = "" } = {}) => {
    const input = h("input", { type: "checkbox" });
    input.checked = on; input.disabled = disabled;
    input.addEventListener("change", (e) => onchange(e.target.checked));
    return h("label", { class: disabled ? "off" : "", title }, input,
      swatch ? h("i", { class: "sw2", style: `background:${swatch}` }) : null, label, h("span", { class: "n" }, count));
  };
  const flip = (key) => (on) => { if (on) state.hidden.delete(key); else state.hidden.add(key); applyLayers(); };
  const groups = LAYER_GROUPS.map((g) => ({ ...g, n: state.map.items.filter((i) => layerOf(i.category) === g.id).length })).filter((g) => g.n);
  const parts = [h("div", { class: "lg" }, "Equipment (planned)"),
    ...groups.map((g) => toggle(g.label, !state.hidden.has(g.id), g.n, flip(g.id),
      { title: `Categories: ${[...new Set(state.map.items.filter((i) => layerOf(i.category) === g.id).map((i) => i.category))].join(", ")}` }))];
  if (state.photos.linked) {
    parts.push(h("div", { class: "lg" }, "From site"),
      toggle("Photos & notes", !state.hidden.has("photos"), state.photos.photos.length, flip("photos"),
        { title: "Cards on the walls (3D view)", disabled: false }));
  }
  const ins = state.installs;
  if (ins.linked) {
    if (!state.photos.linked) parts.push(h("div", { class: "lg" }, "From site"));
    if (ins.connected === false) parts.push(h("div", { class: "why" }, "Site Memory offline: install checks not shown."));
    else parts.push(toggle("Install checks (✓ and ghosts)", installsShown(), ins.elements.length + ins.ghosts.length, flip("installs"),
      { title: "Seen installed on planned items; dashed ghosts where a unit was photographed instead" }));
  }
  const sv = state.services;
  if (sv.linked) {
    parts.push(h("div", { class: "lg" }, "Behind the walls"));
    if (sv.connected === false) parts.push(h("div", { class: "why" }, "Site Memory offline: start the dashboard to see them."));
    else {
      parts.push(toggle("All recorded services", state.showServices, sv.services.length, (on) => setServices(on)));
      const kinds = [...new Set(sv.services.map((x) => x.kind))];
      for (const k of kinds) {
        const list = sv.services.filter((x) => x.kind === k);
        parts.push(toggle(list[0].kind_label, state.showServices && !state.hidden.has(`svc:${k}`), list.length, flip(`svc:${k}`),
          { swatch: SERVICE_COLORS[k] ?? SERVICE_COLORS.other, disabled: !state.showServices }));
      }
    }
  }
  parts.push(h("div", { class: "all" },
    h("button", { type: "button", onclick: () => { state.hidden.clear(); state.showServices = true; applyLayers(); } }, "Show all"),
    h("button", { type: "button", onclick: () => {
      state.hidden = new Set([...LAYER_GROUPS.map((g) => g.id), "photos", "installs"]); state.showServices = false; applyLayers(); } }, "Hide all")));
  $("layer-list").replaceChildren(...parts);
}

// ------------------------------------------------------------------ check before drilling (3D)
function startDrill() {
  if (!view3d?.active) return;
  cancelPin(false);
  state.drilling = true;
  setServices(true);
  view3d.startDrill();
  showStatus("Click the wall where you want to drill · Esc to cancel");
}

function cancelDrill() {
  if (!state.drilling) return;
  state.drilling = false;
  view3d?.stopDrill();
  showStatus("");
}

async function drillPicked(spot) {
  state.drilling = false;
  view3d.stopDrill();
  showStatus("");
  view3d.showDrill(spot, null);
  state.drill = { spot, res: null };
  select({ drill: true }, { fly: false });
  const q = new URLSearchParams({ x: spot.x, y: spot.y, z: spot.height_m });
  try {
    state.drill.res = await api(`api/projects/${state.projectId}/drill-check?${q}`);
  } catch (err) { state.drill.res = { result: null, error: String(err) }; }
  view3d.showDrill(spot, state.drill.res.result?.verdict ?? "unknown");
  if (state.sel?.drill) select({ drill: true }, { fly: false });
}

async function flagDrill() {
  const { spot } = state.drill;
  try {
    state.drill.res = await api(`api/projects/${state.projectId}/drill-checks`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ x: spot.x, y: spot.y, z: spot.height_m }) });
  } catch (err) { showStatus(`Couldn't flag it: ${err.message}`); return; }
  select({ drill: true }, { fly: false });
}

function drillDetail() {
  const { spot, res } = state.drill;
  const head = [h("h2", {}, "Check before drilling"),
    h("p", { class: "muted small" }, `${zoneName(spot.zone_id)} · wall ${spot.wall + 1} · x ${spot.x} m, y ${spot.y} m · ${spot.height_m} m above the floor`)];
  if (!res) return [...head, h("p", {}, "Asking Site Memory…")];
  const r = res.result;
  if (!r) return [...head, h("p", { class: "bad" }, res.error ?? "No answer."), h("p", { class: "muted small" }, "Not saying it's clear: scan before drilling.")];
  const words = { stop: "Stop · don't drill here", check: "Check first", clear: "Nothing recorded nearby", unknown: "No record of this wall" }[r.verdict];
  return [
    ...head,
    h("div", { class: `verdict v-${r.verdict}` }, words),
    h("p", {}, r.message),
    r.nearby.length ? [h("h4", {}, "Recorded nearby"), h("ul", { class: "flaglist" }, r.nearby.map((n) => h("li", {
      class: n.level === "stop" ? "critical" : "warning", onclick: () => select({ service: n.id }) },
      h("div", { class: "code" }, `${n.level.toUpperCase()} · ${n.clearance_mm} mm clearance`), h("div", {}, n.label))))] : null,
    h("dl", { class: "kv" },
      h("dt", {}, "Wall recorded"), h("dd", {}, r.documented ? r.records.map((x) => `${x.zone} on ${x.closed_on}`).join("; ") : "no"),
      h("dt", {}, "Rule"), h("dd", {}, `stop within ${r.thresholds_mm.stop} mm, check within ${r.thresholds_mm.check} mm`),
      h("dt", {}, "Confidence"), h("dd", { class: "conf" }, res.confidence?.toFixed(2) ?? "–")),
    plainCites(res.sources),
    h("div", { class: "actions" },
      h("button", { type: "button", class: "primary", onclick: startDrill }, "Check another spot"),
      ["stop", "check"].includes(r.verdict) && !r.flag_id ? h("button", { type: "button", onclick: flagDrill }, "Flag it to the site team") : null),
    r.flag_id ? h("p", { class: "small" }, `Flagged as ${r.flag_id}${r.raise_id ? ` and raised (${r.raise_id}) to the site manager` : ""}.`) : null,
  ];
}

// ------------------------------------------------------------------ site photos
// Photos captured in Site Memory. In 3D each one is a cropped card on a wall: pinned by a person, or on the
// nearest wall of the room it was taken in (assumed, marked "*"). A photo with no room is listed, not guessed.
const photoByKey = (key) => state.photos.photos.find((p) => p.key === key);
const photoUrl = (key) => `api/projects/${state.projectId}/photos/${encodeURIComponent(key)}/pin`;

function photoPlacement(p) {
  const pin = state.photos.pins[p.key];
  const zone = (id) => state.map.zones.find((z) => z.id === id);
  if (state.map.plan.floor_height_m == null) return { kind: "none", why: "this plan has no wall height" };
  if (pin && zone(pin.zone_id) && pin.wall < zone(pin.zone_id).polygon.length) return { kind: "pinned", pin };
  if (p.zone_id && zone(p.zone_id)) return { kind: "assumed" };
  return { kind: "none", why: "no room was recorded with it" };
}
const PLACE_BADGE = { pinned: "pinned", assumed: "assumed wall", none: "not on the 3D map" };

async function loadPhotos(force = false) {
  const id = state.projectId;
  try {
    const data = await api(`api/projects/${id}/photos`);
    const sig = JSON.stringify(data);
    if (id !== state.projectId || state.map?.project_id !== id || (sig === photoSig && !force)) return;
    photoSig = sig;
    state.photos = data;
    drawPhotoList();
    view3d?.setPhotos(data);
    if (state.sel?.photo && !state.cropDraft && !state.pinning) select(state.sel, { fly: false });
  } catch (err) { console.warn("Photos unavailable", err); }
}

function drawPhotoList() {
  const { photos, connected, linked } = state.photos;
  $("photocount").textContent = `(${photos.length})`;
  drawLayers();
  $("photo-note").textContent = !linked ? "This project isn't linked to Site Memory, so it has no site photos."
    : connected === false ? "Site Memory is offline. Photos will appear when it's back."
    : photos.length ? "Click one to see it, or pin it to the wall it's about." : "No photos or notes captured yet.";
  $("photos").replaceChildren(...photos.map((p) => {
    const place = photoPlacement(p);
    return h("li", { class: { critical: "critical", warning: "warning" }[p.severity] ?? "", onclick: () => select({ photo: p.key }) },
      h("div", { class: "code" }, `${p.kind === "note" ? "NOTE · " : ""}${p.zone_id ? zoneName(p.zone_id) : "No room"} · ${PLACE_BADGE[place.kind]}`),
      h("div", {}, p.kind === "note" ? `“${p.text.length > 90 ? p.text.slice(0, 88) + "…" : p.text}”` : p.title));
  }));
}

async function savePin(key, pin) {
  try {
    await api(photoUrl(key), { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(pin) });
  } catch (err) {
    showStatus(`Couldn't save the pin: ${err.message}`);
    return;
  }
  state.cropDraft = null;
  await loadPhotos(true);
  select({ photo: key }, { fly: false });
}

function showStatus(text) {
  $("view-status").textContent = text;
  $("view-status").hidden = !text;
}

function startPin(p) {
  state.pinning = p.key;
  view3d.startPin({ key: p.key, zone_id: p.zone_id });
  showStatus(`Click the wall where “${p.title}” was taken · Esc to cancel`);
  select({ photo: p.key }, { fly: false });
}

function cancelPin(rerender = true) {
  if (!state.pinning) return;
  state.pinning = null;
  view3d?.stopPin();
  showStatus("");
  if (rerender && state.sel?.photo) select(state.sel, { fly: false });
}

function pinPlaced(key, spot) {
  const old = state.photos.pins[key];
  state.pinning = null;
  view3d.stopPin();
  showStatus("");
  savePin(key, { ...spot, width_m: old?.width_m ?? null, crop: state.cropDraft?.key === key ? state.cropDraft.crop : old?.crop ?? [0, 0, 1, 1] });
}

function saveCrop(p) {
  const pin = state.photos.pins[p.key];
  const crop = state.cropDraft.crop;
  if (photoPlacement(p).kind === "pinned") return savePin(p.key, { ...pin, crop });
  // Not pinned yet: keep it where it is shown (the assumed wall) and save the crop with it.
  const at = view3d?.placement(p);
  if (!at) { startPin(p); return; } // nowhere to show it yet: the crop is kept until it is placed
  const down = (v) => Math.floor(v * 100) / 100;
  savePin(p.key, { zone_id: at.zone_id, wall: at.wall, along_m: down(at.along_m), height_m: down(at.height_m), width_m: null, crop });
}

function cropper(p, crop, editing) {
  const img = h("img", { src: p.image, alt: p.title, draggable: "false" });
  const box = h("div", { class: "crop-box" });
  const show = (c) => Object.assign(box.style, { left: `${c[0] * 100}%`, top: `${c[1] * 100}%`, width: `${c[2] * 100}%`, height: `${c[3] * 100}%` });
  show(crop);
  box.hidden = !editing && crop.join() === "0,0,1,1";
  if (!editing) return h("a", { class: "cropper", href: p.image, target: "_blank", rel: "noreferrer", title: "Open the full photo" }, img, box);
  const wrap = h("div", { class: "cropper editing", title: "Drag a box over the part to show on the wall" }, img, box);
  const clamp = (v) => Math.max(0, Math.min(1, v));
  const at = (e) => { const r = img.getBoundingClientRect(); return [clamp((e.clientX - r.left) / r.width), clamp((e.clientY - r.top) / r.height)]; };
  let start = null;
  wrap.addEventListener("pointerdown", (e) => { e.preventDefault(); start = at(e); wrap.setPointerCapture(e.pointerId); });
  wrap.addEventListener("pointermove", (e) => {
    if (!start) return;
    const [x, y] = at(e);
    const c = [Math.min(start[0], x), Math.min(start[1], y), Math.abs(x - start[0]), Math.abs(y - start[1])];
    show(c);
    if (c[2] < 0.03 || c[3] < 0.03) return; // too small to be meant
    const r = (v) => Math.round(v * 1000) / 1000, cx = r(c[0]), cy = r(c[1]);
    state.cropDraft.crop = [cx, cy, Math.min(r(c[2]), 1 - cx), Math.min(r(c[3]), 1 - cy)];
  });
  const end = () => { start = null; show(state.cropDraft.crop); };
  wrap.addEventListener("pointerup", end);
  wrap.addEventListener("pointercancel", end);
  return wrap;
}

function photoDetail(p) {
  const place = photoPlacement(p), pin = place.pin;
  if (p.kind === "note") return noteDetail(p, place, pin);
  const editing = state.cropDraft?.key === p.key;
  const crop = editing ? state.cropDraft.crop : pin?.crop ?? [0, 0, 1, 1];
  const in3d = Boolean(view3d?.active), walls = state.map.plan.floor_height_m != null;
  const btn = (label, onclick, primary = false) => h("button", { type: "button", class: primary ? "primary" : "", onclick }, label);
  let actions;
  if (!walls) actions = null;
  else if (!in3d) actions = [btn("Show on its wall in 3D", async () => { await switchView(true); select({ photo: p.key }); }, true)];
  else if (state.pinning === p.key) actions = [btn("Cancel placing", cancelPin)];
  else if (editing) actions = [btn("Save crop", () => saveCrop(p), true), btn("Cancel", () => { state.cropDraft = null; select({ photo: p.key }, { fly: false }); })];
  else actions = [
    btn(place.kind === "pinned" ? "Move to another wall" : "Pin to a wall", () => startPin(p), true),
    btn("Crop", () => { state.cropDraft = { key: p.key, crop: [...crop] }; select({ photo: p.key }, { fly: false }); }),
    place.kind === "pinned" ? btn("Remove pin", async () => {
      try { await api(photoUrl(p.key), { method: "DELETE" }); } catch (err) { showStatus(`Couldn't remove the pin: ${err.message}`); return; }
      await loadPhotos(true);
    }) : null,
  ];
  const wall = place.kind === "pinned" ? `Pinned on wall ${pin.wall + 1} of ${zoneName(pin.zone_id)}`
    : place.kind === "assumed" ? `Assumed: ${p.position ? "the nearest wall to where it was taken" : "a wall of the room it was taken in"}. Pin it to correct this.`
    : `Not shown: ${place.why}.`;
  return [
    h("h2", {}, p.title, " ", h("span", { class: "badge" }, PLACE_BADGE[place.kind])),
    h("p", { class: "muted small" }, [p.capture_id, p.captured_at ? new Date(p.captured_at).toLocaleString() : null, p.device_id].filter(Boolean).join(" · ")),
    cropper(p, crop, editing),
    editing ? h("p", { class: "muted small" }, "Drag a box over the part to show on the wall.") : null,
    actions ? h("div", { class: "actions" }, actions) : null,
    h("dl", { class: "kv" },
      h("dt", {}, "Room"), h("dd", {}, p.zone_id ? `${zoneName(p.zone_id)} (${p.zone_id})` : "not recorded"),
      h("dt", {}, "Taken from"), h("dd", {}, p.position ? `x ${p.position[0]} m, y ${p.position[1]} m` : p.marker ? `${p.marker} (QR marker, room only)` : "room only"),
      h("dt", {}, "On the wall"), h("dd", {}, wall)),
    p.findings.length ? [h("h4", {}, "What Amber read"), ...p.findings.map((f) => h("p", { class: "small" }, f))] : null,
    p.flags.length ? [h("h4", {}, "Flags"), h("ul", { class: "flaglist" }, p.flags.map((f) =>
      h("li", { class: f.severity }, h("div", { class: "code" }, `${f.severity.toUpperCase()} · ${f.code}`), h("div", {}, f.message))))] : null,
  ];
}

function noteDetail(p, place, pin) {
  const in3d = Boolean(view3d?.active), walls = state.map.plan.floor_height_m != null;
  const btn = (label, onclick, primary = false) => h("button", { type: "button", class: primary ? "primary" : "", onclick }, label);
  let actions = null;
  if (walls && !in3d) actions = [btn("Show on its wall in 3D", async () => { await switchView(true); select({ photo: p.key }); }, true)];
  else if (walls && state.pinning === p.key) actions = [btn("Cancel placing", cancelPin)];
  else if (walls) actions = [btn(place.kind === "pinned" ? "Move to another wall" : "Pin to a wall", () => startPin(p), true),
    place.kind === "pinned" ? btn("Remove pin", async () => {
      try { await api(photoUrl(p.key), { method: "DELETE" }); } catch (err) { showStatus(`Couldn't remove the pin: ${err.message}`); return; }
      await loadPhotos(true);
    }) : null];
  const wall = place.kind === "pinned" ? `Pinned on wall ${pin.wall + 1} of ${zoneName(pin.zone_id)}`
    : place.kind === "assumed" ? "Assumed: a wall of the room it was left in. Pin it to the spot it's about." : `Not shown: ${place.why}.`;
  return [
    h("h2", {}, "Note ", h("span", { class: "badge" }, PLACE_BADGE[place.kind])),
    h("p", { class: "muted small" }, [p.capture_id, p.captured_at ? new Date(p.captured_at).toLocaleString() : null, p.device_id].filter(Boolean).join(" · ")),
    h("blockquote", { class: "note" }, p.text),
    actions ? h("div", { class: "actions" }, actions) : null,
    h("dl", { class: "kv" }, h("dt", {}, "Room"), h("dd", {}, p.zone_id ? `${zoneName(p.zone_id)} (${p.zone_id})` : "not recorded"),
      h("dt", {}, "On the wall"), h("dd", {}, wall)),
    h("h4", {}, "What Amber did with it"),
    p.findings.length || p.flags.length || p.raises.length ? [
      ...p.findings.map((f) => h("p", { class: "small" }, f)),
      p.flags.length ? h("ul", { class: "flaglist" }, p.flags.map((f) =>
        h("li", { class: f.severity }, h("div", { class: "code" }, `${f.severity.toUpperCase()} · ${f.code}`), h("div", {}, f.message)))) : null,
      ...p.raises.map((r) => h("p", { class: "small" }, `Raised to ${r.to_role.replace(/_/g, " ").toLowerCase()} (${r.status}): ${r.subject}`)),
    ] : h("p", { class: "muted small" }, "Nothing yet: it's kept as context for whoever stands here next."),
  ];
}

function openPane(id, reset = false) {
  for (const button of $("record-nav").children) {
    const active = button.dataset.pane === id;
    button.setAttribute("aria-pressed", String(active));
    const pane = $(button.dataset.pane);
    pane.hidden = !active;
    if (active && reset) pane.scrollTop = 0;
  }
}
$("record-nav").onclick = (event) => {
  const button = event.target.closest("button");
  if (button) openPane(button.dataset.pane);
};
function filterFlags() {
  const severity = $("severity").value;
  const rows = [...$("flags").children];
  for (const row of rows) row.hidden = !!severity && !row.classList.contains(severity);
  $("no-flags").hidden = rows.some(row => !row.hidden);
}
$("severity").onchange = filterFlags;

function overviewNodes() {
  const { items, zones, flags } = state.map;
  const urgent = flags.filter(f => f.severity === "critical");
  const groups = new Map();
  for (const f of urgent.length ? urgent : flags) {
    if (!groups.has(f.subject)) groups.set(f.subject, []);
    groups.get(f.subject).push(f);
  }
  const picker = h("select", { "aria-label": "Find equipment or room", onchange() {
    const i = this.selectedIndex - 1;
    if (i >= 0) select(i < items.length ? { tag: items[i].tag } : { zone: zones[i-items.length].id });
  } }, h("option", {}, "Find equipment or room…"),
    h("optgroup", { label: "Equipment" }, items.map(it => h("option", {}, it.tag + " · " + it.description))),
    h("optgroup", { label: "Rooms and zones" }, zones.map(z => h("option", {}, z.id + " · " + z.name))));
  return [h("h2", {}, "Plan overview"),
    h("p", { class: "muted" }, items.length + " items · " + zones.length + " zones"),
    picker, h("p", { class: "muted small" }, "Or select a pin or zone on the plan. Open a citation to see the source row or clause."),
    h("h3", {}, urgent.length ? "Critical flags" : "Flags"),
    h("ul", { class: "flaglist" }, [...groups.values()].slice(0, 4).map(group => {
      const row = flagItem(group[0]);
      row.firstChild.textContent = group[0].subject + " · " + group.length + (group.length === 1 ? " flag" : " flags");
      row.children[1].textContent = [...new Set(group.map(f => f.code.toLowerCase().replaceAll("_", " ")))].join(" · ");
      row.lastChild.remove();
      return row;
    })),
    flags.length ? h("button", { class: "all-flags", onclick: () => {
      $("severity").value = ""; filterFlags(); openPane("flag-pane", true);
    } }, "View all flags (" + flags.length + ") →") : h("p", {class:"muted"}, "No flags recorded.")];
}

// Keep the original nodes and event handlers, including asynchronous room briefs.
function foldSections(detail, opened) {
  let group;
  for (const node of [...detail.children]) {
    if (node.tagName === "H4") {
      const title = node.textContent;
      group = h("details", { class: "record-section" }, h("summary", {}, title));
      group.open = opened ? opened.has(title) : /^(Flags|Open flags|Room brief)/.test(title) || (title === "Install check" && !!detail.querySelector(".verdict"));
      node.replaceWith(group);
    } else if (group) group.append(node);
  }
}

function select(sel, { fly = true } = {}) {
  if (state.cropDraft && sel?.photo !== state.cropDraft.key) state.cropDraft = null;
  if (state.pinning && sel?.photo !== state.pinning) cancelPin(false);
  if (!sel?.drill) view3d?.showDrill(null);
  const d = $("detail");
  const refresh = !fly && state.sel === sel;
  const scroll = d.scrollTop;
  const opened = refresh ? new Set([...d.querySelectorAll(".record-section[open] summary")].map(el => el.textContent)) : null;
  if (!refresh) openPane("detail", true);
  state.sel = sel;
  const nodes = (parts) => parts.flat().filter((n) => n != null && n !== false); // skip empty optional sections
  if (sel?.photo) {
    const p = photoByKey(sel.photo);
    d.replaceChildren(...nodes(p ? photoDetail(p) : [h("h2", {}, "Photo not found"), h("p", { class: "muted" }, "It may not have synced from Site Memory yet.")]));
  } else if (sel?.tag) d.replaceChildren(...nodes(itemDetail(state.map.items.find((i) => i.tag === sel.tag))));
  else if (sel?.zone) d.replaceChildren(...nodes(zoneDetail(state.map.zones.find((z) => z.id === sel.zone))));
  else if (sel?.service) {
    const svc = state.services.services.find((x) => x.id === sel.service);
    d.replaceChildren(...nodes(svc ? serviceDetail(svc) : [h("h2", {}, "Not found"), h("p", { class: "muted" }, "It may not have synced from Site Memory yet.")]));
  } else if (sel?.ghost) {
    const g = state.installs.ghosts.find((x) => x.id === sel.ghost);
    d.replaceChildren(...nodes(g ? ghostDetail(g) : [h("h2", {}, "Not found"), h("p", { class: "muted" }, "It may not have synced from Site Memory yet.")]));
  } else if (sel?.drill && state.drill) d.replaceChildren(...nodes(drillDetail()));
  else if (sel?.flag) d.replaceChildren(h("h2", {}, sel.flag.subject), h("p", {}, sel.flag.message), citeChips(sel.flag.citations));
  else d.replaceChildren(...overviewNodes());
  if (sel) {
    if (sel.tag || sel.zone) foldSections(d, opened);
    d.prepend(h("button", { class: "back-plan", onclick: () => select(null) }, "← Plan overview"));
  }
  if (refresh) d.scrollTop = scroll;
  else if (sel?.focusFlag) {
    const match = [...d.querySelectorAll(".flaglist [title]")].find(el => el.title === sel.focusFlag.code);
    if (match && match.offsetTop > d.clientHeight) match.scrollIntoView({block:"nearest"});
  }
  if (view3d?.active) view3d.select(sel, fly);
  else drawMap();
}

function drawLists() {
  const m = state.map;
  $("flags").replaceChildren(...[...m.flags].sort((a,b) => RANK[a.severity] - RANK[b.severity]).map(flagItem));
  $("flag-total").textContent = m.flags.length;
  filterFlags();
  $("flagcount").textContent = `(${m.flags.filter((f) => f.severity === "critical").length} critical, ${m.flags.length} total)`;
  $("unplaced").replaceChildren(...m.unplaced.map((u) => h("li", { class: "warning", onclick: () => select({ flag: { subject: u.ref, message: u.reason, citations: u.citations } }) },
    h("div", { class: "code" }, u.ref), h("div", {}, u.reason))));
  $("unplacedcount").textContent = `(${m.unplaced.length})`;
  drawPhotoList();
  $("subtitle").textContent = `${m.project_name}${m.synthetic ? " · synthetic data" : ""} · v${m.version} · ${m.items.length} items · as of ${new Date(m.as_of).toLocaleString()}`;
}

// ------------------------------------------------------------------ loading
function showMap(map) {
  const previous = state.map;
  state.map = map;
  drawLists();
  view3d?.setLayers(layerSpec());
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
  loadPhotos();
  loadServices();
  loadInstalls();
  try {
    const st = await api(`api/projects/${id}/site-memory`);
    if (id !== state.projectId) return;
    showLink(st);
    if (!st.linked) return;
    const versions = await api(`api/projects/${id}/ideal/versions`);
    const shown = $("version").options.length;
    // new problems found on site (a photo, a memo, a delivery) change the latest map without a new version
    const flagsChanged = state.siteFlags !== undefined && st.site_flags !== state.siteFlags;
    state.siteFlags = st.site_flags;
    if (flagsChanged && versions.length === shown && Number($("version").value) === shown) { await loadMap(shown); return; }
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
  cancelPin(false);
  openPane("detail", true);
  $("severity").value = "";
  state.projectId = id; state.view = null; state.sel = null; state.cropDraft = null;
  restoreLayers();
  state.photos = { photos: [], pins: {} }; photoSig = "";
  state.services = { services: [], records: [], undocumented_zones: [] }; serviceSig = ""; state.drill = null;
  state.installs = { elements: [], ghosts: [] }; installSig = "";
  cancelDrill();
  view3d?.setPhotos(state.photos);
  view3d?.setServices(state.services);
  view3d?.setInstalls(state.installs);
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
  await Promise.all([loadPhotos(), loadServices(), loadInstalls()]);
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
      view3d = new SiteView3D($("scene3d"), { select, worst, centroid, pinPlaced, drillPicked });
      view3d.setPhotos(state.photos);
      view3d.setServices(state.services);
      view3d.setInstalls(state.installs);
      view3d.setLayers(layerSpec());
    } catch (err) {
      if (request !== viewRequest) return;
      $("view-status").textContent = "3D is unavailable. Check that this browser has WebGL turned on.";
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
    cancelPin(false);
    cancelDrill();
    $("scene-note").hidden = true;
    setPresentation(false);
    if (state.map) drawMap();
  }
  if (state.sel?.photo || state.sel?.zone || state.sel?.service || state.sel?.ghost) select(state.sel, { fly: false }); // buttons differ between 2D and 3D
}

function enableViewSwitcher() {
  $("show-2d").onclick = () => switchView(false);
  $("show-3d").onclick = () => { if (state.map && !view3d?.active) switchView(true); };
  $("reset3d").onclick = () => view3d.reset();
  $("top3d").onclick = () => view3d.topDown();
  $("present3d").onclick = () => setPresentation($("present3d").getAttribute("aria-pressed") !== "true");
  $("png3d").onclick = () => view3d.download();
  $("blender3d").onclick = openInBlender;
  $("explode3d").oninput = (e) => view3d.setExplode(Number(e.target.value));
  $("drill3d").onclick = startDrill;
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { cancelPin(); cancelDrill(); } });
}

// Blender is started by the Site Memory server (this map is served through it at /map/), with the map shown here.
async function openInBlender() {
  const theme = getComputedStyle(document.documentElement).colorScheme.includes("dark") ? "dark" : "light";
  try {
    const r = await fetch("/api/centre/blender/open", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project: state.projectId, theme, map: state.map }) });
    const body = await r.json().catch(() => ({}));
    if (r.status === 404 && body.detail === "Not Found") throw new Error("Open the map through the dashboard (http://127.0.0.1:8000/map/) to use Blender.");
    if (!r.ok) throw new Error(body.detail || body.error || r.statusText);
    if (body.already_open) alert("Blender is already open for this project.");
  } catch (e) {
    alert(e instanceof TypeError ? "Can't reach the Site Memory server. Start it (Start-Amber.cmd) and reload." : e.message);
  }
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
  // Deep links from the Site Memory dashboard: ?project=alpha-l3&tag=DB-3C&view=3d (or &photo=<capture>)
  const q = new URLSearchParams(location.search);
  if (all.some((p) => p.id === q.get("project") && p.traced === false)) { location.href = `setup?project=${encodeURIComponent(q.get("project"))}`; return; }
  const start = ps.some((p) => p.id === q.get("project")) ? q.get("project") : ps[0].id;
  $("project").value = start;
  await loadProject(start);
  if (q.get("view") === "3d") await switchView(true);
  const tag = state.map.items.find((i) => i.tag.toUpperCase() === (q.get("tag") || "").toUpperCase())?.tag;
  if (tag) select({ tag });
  const photo = state.photos.photos.find((p) => p.key === q.get("photo") || p.capture_id === q.get("photo"));
  if (photo) select({ photo: photo.key });
  if (q.get("layer") === "walls") setServices(true);
  const zone = state.map.zones.find((z) => z.id === q.get("zone"));
  if (zone && !tag && !photo) select({ zone: zone.id });
  poll();
  setInterval(poll, 5000);
})();
