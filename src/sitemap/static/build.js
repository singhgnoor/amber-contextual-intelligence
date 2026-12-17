// The automatic build, as a story: files in, the drawing is read, the map grows room by room, the checks light up.
// Talks to /api/autobuild/* (autobuild.py). The 3D view is the same SiteView3D the map uses.
import { SiteView3D } from "./view3d.js";

const $ = (id) => document.getElementById(id);
const S = { id: null, hasDrawing: false, running: false, view: null, map: null, args: {} };
const KIND = { drawing: "Drawing", spec_pdf: "Spec PDF", spec: "Spec clauses", po: "PO register", schedule: "Programme", equipment: "Equipment list" };

async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  const body = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(body?.detail ?? body ?? r.statusText);
  return body;
}

// ------------------------------------------------------------------ documents
async function ensureProject() {
  if (S.id) return S.id;
  const p = await api("api/autobuild/projects", { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ name: $("name").value.trim() }) });
  S.id = p.id;
  $("name").disabled = true;
  return S.id;
}

// One upload at a time, in the order files arrive: the drawing can rename the project, and every later file
// must go to the new id.
let queue = Promise.resolve();
function addFiles(list) {
  const files = [...list];
  queue = queue.then(() => uploadAll(files));
  return queue;
}

async function uploadAll(list) {
  $("docs-error").hidden = true;
  const errors = [];
  // the drawing first: its title block can name the project before anything else is stored
  const files = [...list].sort((a, b) => Number(/\.(png|jpe?g)$/i.test(b.name) || /plan|drawing|^[a-z]-\d/i.test(b.name)) - Number(/\.(png|jpe?g)$/i.test(a.name) || /plan|drawing|^[a-z]-\d/i.test(a.name)));
  for (const f of files) {
    try {
      await ensureProject();
      const r = await api(`api/autobuild/projects/${S.id}/files?filename=${encodeURIComponent(f.name)}`, { method: "PUT", body: f });
      if (r.project_id && r.project_id !== S.id) S.id = r.project_id;
      if (r.name) { $("name").value = r.name; $("subtitle").textContent = r.name; }
      if (r.kind === "drawing") S.hasDrawing = true;
      const li = document.createElement("li");
      li.innerHTML = `<span class="chip ${r.kind}"></span><span class="fname"></span><span class="why"></span>`;
      li.querySelector(".chip").textContent = KIND[r.kind] ?? r.kind;
      li.querySelector(".fname").textContent = f.name;
      li.querySelector(".why").textContent = r.why;
      $("files").append(li);
    } catch (err) {
      errors.push(err.message);
    }
  }
  if (errors.length) { $("docs-error").textContent = errors.join(" "); $("docs-error").hidden = false; }
  $("build").disabled = !S.hasDrawing || S.running;
}

const drop = $("drop");
drop.addEventListener("click", () => $("file").click());
drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("file").click(); } });
$("file").addEventListener("change", (e) => { addFiles(e.target.files); e.target.value = ""; });
for (const ev of ["dragenter", "dragover"]) drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); });
for (const ev of ["dragleave", "drop"]) drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); });
drop.addEventListener("drop", (e) => addFiles(e.dataTransfer.files));

// ------------------------------------------------------------------ the story log and the stage
function log(text, cls = "step") {
  const story = $("story");
  if (story.firstElementChild?.classList.contains("muted")) story.replaceChildren();
  const li = document.createElement("li");
  li.className = cls;
  li.textContent = text;
  story.append(li);
  // keep the newest line in view inside the side panel only; never scroll the page away from the 3D view
  const panel = story.closest(".panel");
  if (panel && panel.scrollHeight > panel.clientHeight && getComputedStyle(panel).overflowY !== "visible") {
    panel.scrollTop = panel.scrollHeight;
  }
}
function caption(text) {
  if (!text) return;
  $("caption").textContent = text;
  $("caption").hidden = false;
}

const worst = (tag) => {
  const fs = (S.map?.flags ?? []).filter((f) => f.subject === tag && f.severity !== "info");
  return fs.some((f) => f.severity === "critical") ? "crit" : fs.length ? "warn" : "ok";
};
function centroid(poly) {
  let a = 0, cx = 0, cy = 0;
  for (let i = 0; i < poly.length; i++) {
    const [x1, y1] = poly[i], [x2, y2] = poly[(i + 1) % poly.length];
    const c = x1 * y2 - x2 * y1;
    a += c; cx += (x1 + x2) * c; cy += (y1 + y2) * c;
  }
  if (!a) return poly[0];
  return [cx / (3 * a), cy / (3 * a)];
}
const noop = () => {};

function ensureView() {
  if (S.view) return S.view;
  $("scene3d").hidden = false;
  try {
    S.view = new SiteView3D($("scene3d"), { select: noop, worst, centroid, pinPlaced: noop, drillPicked: noop });
  } catch (err) {
    log("3D is unavailable in this browser (WebGL is off). The build still runs; open the map for the 2D view.", "error");
    console.error(err);
    return null;
  }
  return S.view;
}
function draw() {
  const view = ensureView();
  if (!view || !S.map) return;
  view.setMap({ ...S.map, zones: [...S.map.zones], items: [...S.map.items], flags: [...S.map.flags] });
  view.setActive(true);
  $("scene3d").classList.add("on");
}
function counters() {
  $("counters").hidden = false;
  $("n-rooms").textContent = S.map?.zones.length ?? 0;
  $("n-items").textContent = S.map?.items.length ?? 0;
  $("n-crit").textContent = (S.map?.flags ?? []).filter((f) => f.severity === "critical").length;
  $("n-warn").textContent = (S.map?.flags ?? []).filter((f) => f.severity === "warning").length;
}

// A trace-shaped item becomes a map item for the viewer while the build runs.
const asItem = (it) => ({
  tag: it.tag, description: it.description, category: it.category, zone_id: "", position: [it.x_m, it.y_m],
  footprint_m: it.width_m && it.depth_m ? [it.width_m, it.depth_m] : null, height_m: it.height_m || null,
  rotation_deg: it.rotation_deg ?? 0, requirements: [], activities: [], confidence: 1, citations: [], geometry_assumed: false,
});

function handle(ev) {
  switch (ev.type) {
    case "files": case "dates": case "title": case "scale": case "spec": case "saved":
      log(ev.say); caption(ev.say); break;
    case "drawing":
      log(ev.say); caption(ev.say);
      $("stage-empty").hidden = true;
      $("sheet").hidden = false;
      $("sheet-img").src = ev.underlay;
      break;
    case "plan":
      S.map = { project_id: ev.project_id, project_name: $("name").value || ev.project_id, version: 1, synthetic: true,
        plan: { level: ev.level || "L1", width_m: ev.width_m, height_m: ev.height_m, drawing_ref: "", floor_height_m: ev.floor_height_m ?? null, elevation_m: null },
        zones: [], items: [], unplaced: [], flags: [], amendments: [] };
      $("sheet-img").src = `api/projects/${ev.project_id}/files/underlay?v=${Date.now()}`;
      setTimeout(() => { $("sweep").hidden = true; $("sheet").classList.add("fade"); }, 500);
      draw(); counters();
      S.view?.present(true);
      break;
    case "zone":
      S.map.zones.push({ ...ev.zone, marker_id: null, citations: [] });
      log(ev.say, "zone"); caption(ev.say); draw(); counters(); break;
    case "item":
      S.map.items.push(asItem(ev.item));
      log(ev.say, "item"); caption(ev.say); draw(); counters(); break;
    case "flag":
      S.map.flags.push(ev.flag);
      log(ev.say, `flag ${ev.flag.severity}`); caption(ev.say); draw(); counters(); break;
    case "scan_check":
      S.map.flags.push(...ev.flags);
      log(ev.say, "flag warning"); caption(ev.say); draw(); counters(); break;
    case "map":
      S.map = ev.map; draw(); counters(); break;
    case "question": showQuestion(ev); break;
    case "done": {
      log(ev.say, "done"); caption(ev.say);
      $("done").hidden = false;
      $("done-text").textContent = ev.say;
      $("open-map").href = `./?project=${encodeURIComponent(ev.project_id)}`;
      $("open-trace").href = `setup?project=${encodeURIComponent(ev.project_id)}`;
      break;
    }
    case "error": log(ev.say, "error"); caption(ev.say); break;
  }
}

function showQuestion(ev) {
  log(ev.say, "question"); caption(ev.say);
  $("question").hidden = false;
  $("question-text").textContent = ev.say;
  const box = $("question-options");
  box.replaceChildren();
  const label = { title: `Trust the title block${ev.scale?.title_ratio ? ` (${ev.scale.title_ratio})` : ""}`,
    dimension: "Trust the dimension line", trace: "Trace it by hand" };
  for (const opt of ev.options) {
    if (opt === "trace") {
      const a = document.createElement("a");
      a.className = "btn ghost"; a.textContent = label.trace; a.href = `setup?project=${encodeURIComponent(S.id)}`;
      box.append(a);
      continue;
    }
    const b = document.createElement("button");
    b.type = "button"; b.className = "btn";
    b.textContent = label[opt] ?? `Dates are ${opt}`;
    b.addEventListener("click", () => {
      if (ev.code.startsWith("SCALE")) S.args.scale = opt; else S.args.date_format = opt;
      $("question").hidden = true;
      build();
    });
    box.append(b);
  }
}

// ------------------------------------------------------------------ run (fetch-streamed server-sent events: no auto-reconnect)
async function build() {
  if (!S.id || S.running) return;
  S.running = true;
  $("build").disabled = true;
  $("done").hidden = true;
  $("question").hidden = true;
  $("story").replaceChildren();
  const q = new URLSearchParams({ pace: $("pace").value, ...S.args });
  try {
    const r = await fetch(`api/autobuild/projects/${S.id}/build?${q}`);
    if (!r.ok || !r.body) throw new Error(`The build didn't start (${r.status}).`);
    const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += value;
      let cut;
      while ((cut = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, cut);
        buf = buf.slice(cut + 2);
        const data = chunk.split("\n").filter((l) => l.startsWith("data: ")).map((l) => l.slice(6)).join("\n");
        if (data) handle(JSON.parse(data));
      }
    }
  } catch (err) {
    log(err.message, "error");
  } finally {
    S.running = false;
    $("build").disabled = !S.hasDrawing;
  }
}
$("build").addEventListener("click", build);
