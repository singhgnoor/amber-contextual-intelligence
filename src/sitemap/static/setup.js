// Project setup: trace the site's own drawing. Everything is edited in drawing pixels and converted to
// metres once, on save, with the scale the person set in step 2. No build step.
const NS = "http://www.w3.org/2000/svg";
const $ = (id) => document.getElementById(id);
// local copies, not a CDN (a site network may block CDNs): see vendor/README.md
const PDFJS = new URL("./vendor/pdf.min.mjs", import.meta.url).href;
const PDFJS_WORKER = new URL("./vendor/pdf.worker.min.mjs", import.meta.url).href;
const MAX_RENDER_PX = 4096;
const KIND_LABEL = { drawing: "drawing", po: "PO register", schedule: "programme", equipment: "equipment list" };

const S = {
  id: null, st: null, step: 1, pending: {}, kinds: ["room", "corridor", "laydown", "exterior", "other"],
  img: null, page: 1, pageCount: 0,
  cal: [], mpp: null,
  zones: [], draft: [], closing: null, selZone: -1,
  tags: [], pins: new Map(), pick: null,
  view: null, hover: null, dirty: false,
};

// ------------------------------------------------------------------ small helpers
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
  if (!r.ok) {
    let msg = `${r.status}`;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* not JSON */ }
    throw new Error(msg);
  }
  return r.status === 204 ? null : r.json();
}
const json = (method, body) => ({ method, headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
const norm = (tag) => tag.toUpperCase().replace(/[^A-Z0-9]/g, "");  // same as sources.normalise_tag
const fmt = (m) => (Math.round(m * 10) / 10).toLocaleString(undefined, { maximumFractionDigits: 1 });
function showErr(n, err) { const el = $(`err${n}`); el.textContent = err ? String(err.message || err) : ""; el.hidden = !err; }
function hint(text) { $("hint").textContent = text || ""; $("hint").hidden = !text; }
function inPoly([x, y], poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}
const zoneAt = (pt) => S.zones.find((z) => inPoly(pt, z.poly));
const markDirty = () => { S.dirty = true; };
window.addEventListener("beforeunload", (e) => { if (S.dirty) { e.preventDefault(); e.returnValue = ""; } });

// ------------------------------------------------------------------ steps
const HINTS = {
  1: "",
  2: "Click both ends of a length you know.",
  3: "Click the corners of a room. Shift + drag draws a rectangle.",
  4: "Pick a tag on the right, then click where it is on the drawing.",
  5: "",
};
function canGo(step) {
  if (step >= 2 && !S.img) return "Add the plan drawing first.";
  if (step >= 2 && !S.id) return "Create the project first.";
  if (step >= 3 && !S.mpp) return "Set the scale first.";
  return null;
}
function goto(step) {
  const why = canGo(step);
  if (why) { showErr(Math.min(S.step, 5), why); return; }
  if (S.closing) cancelRoom();
  S.step = step;
  document.querySelectorAll(".step").forEach((el) => { el.hidden = Number(el.dataset.step) !== step; });
  document.querySelectorAll("#steps li").forEach((li) => {
    const n = Number(li.dataset.step);
    li.classList.toggle("on", n === step);
    li.classList.toggle("done", n < step || (n === 2 && S.mpp) || (n === 3 && S.zones.length > 0) || (n === 4 && S.pins.size > 0));
  });
  hint(HINTS[step]);
  if (step === 2) renderCal();
  if (step === 4) { renderTags(); if (!S.pick) pickNext(); }
  if (step === 5) renderSummary();
  render();
}

// ------------------------------------------------------------------ step 1: files
function fileRow(kind) { return document.querySelector(`.file[data-kind="${kind}"]`); }

function renderFiles() {
  for (const kind of Object.keys(KIND_LABEL)) {
    const row = fileRow(kind), rep = row.querySelector(".report");
    rep.replaceChildren();
    const stored = S.st?.source_names?.[kind], pend = S.pending[kind];
    row.classList.toggle("has", Boolean(stored || pend));
    if (pend && !stored) rep.append(h("span", { class: "muted" }, `Ready to add: ${pend.name}`));
    if (!stored) continue;
    const chk = S.st.checks?.[kind] || {};
    rep.append(h("span", { class: "good" }, `✓ ${stored}${chk.rows != null ? ` · ${chk.rows} row${chk.rows === 1 ? "" : "s"}` : ""}`));
    if (chk.error) rep.append(h("span", { class: "warnl" }, chk.error));
    const cols = Object.entries(chk.columns || {});
    if (cols.length) rep.append(h("span", { class: "muted", title: cols.map(([f, c]) => `“${f}” read as ${c}`).join("\n") },
      `Columns matched: ${cols.map(([f, c]) => `${f} → ${c}`).join(", ")}`));
    if (chk.missing?.length) rep.append(h("span", { class: "warnl" }, `No column found for ${chk.missing.join(", ")}. Rename that header in the export and add it again; rows without it are flagged on the map.`));
    if (chk.date_problem_count) rep.append(h("span", { class: "warnl" }, `${chk.date_problem_count} date(s) don't match the date format above, e.g. ${chk.date_problems[0]}. Pick the matching format.`));
    if (kind !== "drawing") rep.append(h("button", { type: "button", onclick: () => detach(kind) }, "Remove"));
  }
  $("pdfpage").hidden = !(isPdf() && S.pageCount > 1);
  $("pagecount").textContent = S.pageCount ? `of ${S.pageCount}` : "";
  $("go1").textContent = S.id ? "Continue" : "Create project";
}
const isPdf = () => /\.pdf$/i.test(S.pending.drawing?.name || S.st?.uploads?.drawing || "");

async function attach(kind, file) {
  await api(`api/setup/projects/${S.id}/files/${kind}?filename=${encodeURIComponent(file.name)}`, { method: "PUT", body: file });
}
async function detach(kind) {
  try { await api(`api/setup/projects/${S.id}/files/${kind}`, { method: "DELETE" }); await refresh(); } catch (err) { showErr(1, err); }
}
async function refresh() {
  S.st = await api(`api/setup/projects/${S.id}`);
  mergeCandidates(S.st.candidates);
  renderFiles();
}

async function onFile(kind, input) {
  const file = input.files[0];
  input.value = "";
  if (!file) return;
  showErr(1, null);
  if (!S.id) {  // held until the project exists
    S.pending[kind] = file;
    if (kind === "drawing") await showDrawing(file);
    renderFiles();
    return;
  }
  try {
    await attach(kind, file);
    if (kind === "drawing") {
      await showDrawing(file);
      await uploadUnderlay();
      resetTrace("A new drawing was added, so set the scale again.");
    }
    await refresh();
  } catch (err) { showErr(1, err); }
}

async function create() {
  showErr(1, null);
  const name = $("f-name").value.trim(), ref = $("f-ref").value.trim();
  if (!name) return showErr(1, "Give the project a name.");
  if (!ref) return showErr(1, "Give the drawing number and revision, as on the title block.");
  if (!S.pending.drawing) return showErr(1, "Add the plan drawing (PDF, PNG or JPG).");
  $("go1").disabled = true;
  try {
    const st = await api("api/setup/projects", json("POST", { name, drawing_ref: ref, level: $("f-level").value, date_format: $("f-dates").value }));
    S.id = st.id;
    history.replaceState(null, "", `setup?project=${encodeURIComponent(S.id)}`);
    for (const kind of Object.keys(KIND_LABEL)) if (S.pending[kind]) await attach(kind, S.pending[kind]);
    S.pending = {};
    await uploadUnderlay();
    await refresh();
    lockProjectFields();
    $("subtitle").textContent = `${S.st.name} · ${S.st.drawing_ref}`;
    if (!hasWarnings()) goto(2);
  } catch (err) { showErr(1, err); } finally { $("go1").disabled = false; }
}

function lockProjectFields() {
  for (const id of ["f-name", "f-ref", "f-level"]) $(id).disabled = true;
  $("open-existing").hidden = true;
}

// ------------------------------------------------------------------ drawing → image
async function loadPdf(bytes) {
  const pdfjs = await import(PDFJS);
  pdfjs.GlobalWorkerOptions.workerSrc = PDFJS_WORKER;
  return pdfjs.getDocument({ data: bytes }).promise;
}
async function pdfToBlob(bytes, pageNo) {
  let doc;
  try { doc = await loadPdf(bytes); } catch (err) {
    console.error(err);
    throw new Error("Couldn't open this PDF (it may be damaged or protected). Export the plan page as PNG or JPG and add that instead.");
  }
  S.pageCount = doc.numPages;
  const page = await doc.getPage(Math.min(Math.max(1, pageNo), doc.numPages));
  const base = page.getViewport({ scale: 1 });
  const scale = Math.min(4, MAX_RENDER_PX / Math.max(base.width, base.height));
  const vp = page.getViewport({ scale });
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(vp.width); canvas.height = Math.round(vp.height);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, canvas.width, canvas.height);
  await page.render({ canvasContext: ctx, viewport: vp }).promise;
  return new Promise((ok) => canvas.toBlob(ok, "image/png"));
}
async function showDrawing(fileOrBlob, name = fileOrBlob.name) {
  const pdf = /\.pdf$/i.test(name);
  if (pdf) hint("Opening the drawing…");
  let blob;
  try { blob = pdf ? await pdfToBlob(await fileOrBlob.arrayBuffer(), S.page) : fileOrBlob; } finally { if (pdf) hint(HINTS[S.step]); }
  S.underlayBlob = blob;
  await setImage(URL.createObjectURL(blob));
}
async function uploadUnderlay() {
  if (!S.underlayBlob) return;
  const ext = S.underlayBlob.type === "image/jpeg" ? "jpg" : "png";
  await api(`api/setup/projects/${S.id}/files/underlay?filename=underlay.${ext}`, { method: "PUT", body: S.underlayBlob });
  S.underlayBlob = null;
}
function setImage(url) {
  return new Promise((ok, fail) => {
    const im = new Image();
    im.onload = () => {
      S.img = { url, w: im.naturalWidth, h: im.naturalHeight };
      $("empty").hidden = true;
      fit(); render(); ok();
    };
    im.onerror = () => fail(new Error("The drawing image couldn't be read."));
    im.src = url;
  });
}
async function changePage() {
  const n = Number($("f-page").value) || 1;
  if (n === S.page) return;
  S.page = n;
  try {
    if (S.pending.drawing) await showDrawing(S.pending.drawing);
    else if (S.id) {
      const r = await fetch(`api/projects/${S.id}/files/drawing`);
      await showDrawing(await r.blob(), S.st.uploads.drawing);
      await uploadUnderlay();
      resetTrace("Another page was chosen, so set the scale again.");
    }
  } catch (err) { showErr(1, err); }
}
function resetTrace(why) {
  if (!S.mpp && !S.zones.length && !S.pins.size) return;
  S.cal = []; S.mpp = null; S.zones = []; S.pins.clear(); S.draft = [];
  markDirty(); hint(why);
}

// ------------------------------------------------------------------ canvas: view, pan, zoom
const svg = $("canvas");
function fit() {
  const { w, h: hh } = S.img, pad = Math.max(w, hh) * 0.03;
  S.view = { x: -pad, y: -pad, w: w + 2 * pad, h: hh + 2 * pad };
  setView();
}
function screenScale() {
  const r = svg.getBoundingClientRect();
  return Math.max(S.view.w / r.width, S.view.h / r.height) || 1;
}
function setView() {
  const v = S.view;
  svg.setAttribute("viewBox", `${v.x} ${v.y} ${v.w} ${v.h}`);
  svg.style.setProperty("--k", screenScale());
}
function toImg(e) {
  const p = svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY;
  const q = p.matrixTransform(svg.getScreenCTM().inverse());
  return [q.x, q.y];
}
svg.addEventListener("wheel", (e) => {
  if (!S.view) return;
  e.preventDefault();
  const [px, py] = toImg(e), f = Math.exp(e.deltaY * 0.0015), v = S.view;
  const maxW = (S.img?.w || 1000) * 4, minW = (S.img?.w || 1000) / 60;
  const nw = Math.min(maxW, Math.max(minW, v.w * f)), k = nw / v.w;
  S.view = { x: px - (px - v.x) * k, y: py - (py - v.y) * k, w: v.w * k, h: v.h * k };
  setView();
}, { passive: false });
window.addEventListener("resize", () => S.view && setView());

let drag = null;
svg.addEventListener("pointerdown", (e) => {
  if (!S.img || e.button > 0) return;
  svg.setPointerCapture(e.pointerId);
  drag = { x: e.clientX, y: e.clientY, view: { ...S.view }, moved: false, rect: e.shiftKey && S.step === 3 && !S.closing ? toImg(e) : null };
});
svg.addEventListener("pointermove", (e) => {
  if (!S.img) return;
  S.hover = toImg(e);
  if (drag) {
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) > 5) { drag.moved = true; if (!drag.rect) svg.classList.add("panning"); }
    if (drag.moved && !drag.rect) {
      const k = screenScale();
      S.view = { ...drag.view, x: drag.view.x - dx * k, y: drag.view.y - dy * k };
      setView();
    }
  }
  renderLive();
});
svg.addEventListener("pointerup", (e) => {
  if (!drag) return;
  const d = drag; drag = null;
  svg.classList.remove("panning");
  if (d.rect) {
    const [x1, y1] = d.rect, [x2, y2] = toImg(e);
    if (d.moved && Math.abs(x2 - x1) > 3 && Math.abs(y2 - y1) > 3) {
      S.draft = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]];
      closeRoom();
    }
    renderLive();
    return;
  }
  if (!d.moved) click(toImg(e));
});
svg.addEventListener("pointerleave", () => { S.hover = null; renderLive(); });

function click(pt) {
  const k = screenScale();
  if (S.step === 2) {
    S.cal = S.cal.length >= 2 ? [pt] : [...S.cal, pt];
    renderCal(); render();
  } else if (S.step === 3 && !S.closing) {
    if (S.draft.length >= 3 && Math.hypot(pt[0] - S.draft[0][0], pt[1] - S.draft[0][1]) < 12 * k) closeRoom();
    else { S.draft.push(pt); render(); }
  } else if (S.step === 4) {
    const near = [...S.pins.entries()].find(([, p]) => Math.hypot(pt[0] - p.x, pt[1] - p.y) < 10 * k);
    if (near) { S.pick = near[0]; renderTags(); render(); return; }
    if (!S.pick) { hint("Pick a tag on the right first, or add one that isn't on any list."); return; }
    const t = S.tags.find((x) => norm(x.tag) === S.pick);
    S.pins.set(S.pick, { tag: t.tag, description: t.description, category: t.category, x: pt[0], y: pt[1] });
    markDirty();
    const z = zoneAt(pt);
    hint(z ? `${t.tag} placed in ${z.name}.` : `${t.tag} is outside every room. It will be flagged UNKNOWN_ZONE until a room is drawn around it.`);
    pickNext();
    renderTags(); render();
  }
}

document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, select, textarea")) return;
  if (S.step === 3) {
    if (e.key === "Enter" && S.draft.length >= 3 && !S.closing) { e.preventDefault(); closeRoom(); }
    else if (e.key === "Backspace" && S.draft.length) { e.preventDefault(); S.draft.pop(); render(); }
    else if (e.key === "Escape") { if (S.closing) cancelRoom(); else { S.draft = []; render(); } }
  } else if (S.step === 4 && (e.key === "Delete" || e.key === "Backspace") && S.pick && S.pins.has(S.pick)) {
    e.preventDefault(); removePin();
  }
});

// ------------------------------------------------------------------ drawing the overlay
function render() {
  if (!S.img) return;
  svg.replaceChildren();
  svg.append(s("image", { href: S.img.url, x: 0, y: 0, width: S.img.w, height: S.img.h }));
  const zg = s("g", { class: S.step === 4 ? "dim" : "" });
  S.zones.forEach((z, i) => {
    const poly = s("polygon", { points: z.poly.map((p) => p.join(",")).join(" "), class: `t-zone ${z.kind}${i === S.selZone ? " on" : ""}` });
    const xs = z.poly.map((p) => p[0]), ys = z.poly.map((p) => p[1]);
    const label = s("text", { x: Math.min(...xs) + 6 * screenScale(), y: Math.min(...ys) + 16 * screenScale(), class: "t-zlabel" });
    label.textContent = z.id ? `${z.id} ${z.name}` : z.name;
    zg.append(poly, label);
  });
  svg.append(zg);
  const k = screenScale();
  if (S.closing || S.draft.length) {
    const pts = S.closing || S.draft;
    svg.append(s(S.closing ? "polygon" : "polyline", { points: pts.map((p) => p.join(",")).join(" "), class: "t-draft" }));
    pts.forEach((p, i) => svg.append(s("circle", { cx: p[0], cy: p[1], r: (i === 0 ? 6 : 4) * k, class: `t-vertex${i === 0 ? " first" : ""}` })));
  }
  if (S.step === 2 && S.cal.length) {
    if (S.cal.length === 2) svg.append(s("line", { x1: S.cal[0][0], y1: S.cal[0][1], x2: S.cal[1][0], y2: S.cal[1][1], class: "t-cal" }));
    S.cal.forEach((p) => svg.append(s("circle", { cx: p[0], cy: p[1], r: 5 * k, class: "t-calpt" })));
  }
  if (S.step >= 4) {
    for (const [key, p] of S.pins) {
      const out = !zoneAt([p.x, p.y]);
      svg.append(s("circle", { cx: p.x, cy: p.y, r: 7 * k, class: `t-pin${out ? " outside" : ""}${key === S.pick ? " on" : ""}` }));
      const t = s("text", { x: p.x, y: p.y - 11 * k, class: "t-plabel" }); t.textContent = p.tag;
      svg.append(t);
    }
  }
  svg.append(s("g", { id: "live" }));
  renderLive();
}
function renderLive() {
  const g = svg.querySelector("#live");
  if (!g) return;
  g.replaceChildren();
  if (!S.hover) return;
  if (S.step === 3 && S.draft.length && !S.closing) {
    const last = S.draft[S.draft.length - 1];
    g.append(s("line", { x1: last[0], y1: last[1], x2: S.hover[0], y2: S.hover[1], class: "t-draft" }));
  }
  if (S.step === 3 && drag?.rect && drag.moved) {
    const [x1, y1] = drag.rect, [x2, y2] = S.hover;
    g.append(s("polygon", { points: `${x1},${y1} ${x2},${y1} ${x2},${y2} ${x1},${y2}`, class: "t-draft" }));
  }
  if (S.step === 2 && S.cal.length === 1) {
    g.append(s("line", { x1: S.cal[0][0], y1: S.cal[0][1], x2: S.hover[0], y2: S.hover[1], class: "t-cal" }));
  }
}

// ------------------------------------------------------------------ step 2: scale
function calPx() { return S.cal.length === 2 ? Math.hypot(S.cal[1][0] - S.cal[0][0], S.cal[1][1] - S.cal[0][1]) : 0; }
function renderCal() {
  const px = calPx(), d = Number($("f-dist").value);
  $("calpts").textContent = S.cal.length < 2 ? `${S.cal.length} of 2 clicked` : `${Math.round(px)} px apart`;
  const ok = px > 4 && d > 0;
  $("go2").disabled = !ok;
  const mpp = ok ? d / px : S.mpp;
  $("plansize").hidden = !mpp;
  if (mpp) $("plansize").textContent = `${ok ? "This gives" : "Current scale:"} a ${fmt(S.img.w * mpp)} × ${fmt(S.img.h * mpp)} m plan.`;
}
function applyScale() {
  const px = calPx(), d = Number($("f-dist").value);
  if (!(px > 4 && d > 0)) return showErr(2, "Click two points and type the distance between them.");
  const mpp = d / px, W = S.img.w * mpp, H = S.img.h * mpp;
  if (W > 5000 || H > 5000 || W < 1 || H < 1) return showErr(2, `That makes the plan ${fmt(W)} × ${fmt(H)} m. Check the distance and its unit (metres).`);
  showErr(2, null);
  S.mpp = mpp; S.calDist = d; markDirty();
  goto(3);
}

// ------------------------------------------------------------------ step 3: rooms
function closeRoom() {
  S.closing = S.draft; S.draft = [];
  $("roomform").hidden = false;
  $("r-name").value = ""; $("r-id").value = ""; $("r-kind").value = "room";
  $("r-name").focus();
  render();
}
function cancelRoom() { S.closing = null; $("roomform").hidden = true; render(); }
function addRoom(e) {
  e.preventDefault();
  const name = $("r-name").value.trim(), id = $("r-id").value.trim();
  if (!name) return;
  if (id && S.zones.some((z) => z.id === id)) { $("r-id").setCustomValidity("Another room already has this number."); $("r-id").reportValidity(); return; }
  S.zones.push({ id, name, kind: $("r-kind").value, poly: S.closing });
  S.closing = null; $("roomform").hidden = true; markDirty();
  renderRooms(); render();
}
function renderRooms() {
  $("rooms").replaceChildren(...S.zones.map((z, i) => h("li", {
    class: i === S.selZone ? "on" : "",
    onclick: () => { S.selZone = S.selZone === i ? -1 : i; renderRooms(); render(); },
  }, h("span", { class: "grow" }, z.id ? `${z.id} · ${z.name}` : z.name), h("span", { class: "badge" }, z.kind),
  h("button", { class: "x", type: "button", title: `Delete ${z.name}`, "aria-label": `Delete ${z.name}`,
    onclick: (e) => { e.stopPropagation(); S.zones.splice(i, 1); S.selZone = -1; markDirty(); renderRooms(); render(); } }, "×"))));
  if (!S.zones.length) $("rooms").append(h("li", { class: "muted" }, "No rooms yet."));
}

// ------------------------------------------------------------------ step 4: tags
function mergeCandidates(list) {
  for (const c of list || []) {
    if (!S.tags.some((t) => norm(t.tag) === norm(c.tag))) S.tags.push({ ...c });
  }
}
function pickNext() {
  const next = S.tags.find((t) => !S.pins.has(norm(t.tag)));
  S.pick = next ? norm(next.tag) : null;
}
function renderTags() {
  const placed = S.tags.filter((t) => S.pins.has(norm(t.tag))).length;
  const outside = [...S.pins.values()].filter((p) => !zoneAt([p.x, p.y])).length;
  $("tagsummary").textContent = S.tags.length
    ? `${placed} of ${S.tags.length} placed${outside ? ` · ${outside} outside every room` : ""}`
    : "No tags found in your files yet. Add them one by one below, or add the PO register in step 1.";
  $("tags").replaceChildren(...S.tags.map((t) => {
    const key = norm(t.tag), pin = S.pins.get(key), out = pin && !zoneAt([pin.x, pin.y]);
    return h("li", {
      class: `${key === S.pick ? "on" : ""}${pin ? " placed" : ""}${out ? " outside" : ""}`,
      title: t.sources ? `From: ${t.sources}` : "",
      onclick: () => { S.pick = key; renderTags(); render(); },
    }, h("span", { class: "tick" }, pin ? (out ? "!" : "✓") : "○"), h("b", {}, t.tag),
    h("span", { class: "grow muted" }, t.description || t.sources || ""));
  }));
  $("t-remove").disabled = !(S.pick && S.pins.has(S.pick));
  document.querySelector("#tags li.on")?.scrollIntoView({ block: "nearest" });
}
function addTag() {
  const tag = $("t-new").value.trim();
  if (!tag) return;
  const key = norm(tag);
  if (!key) return;
  if (!S.tags.some((t) => norm(t.tag) === key)) S.tags.push({ tag, description: "", category: "", sources: "added here" });
  S.pick = key; $("t-new").value = "";
  renderTags(); render();
}
function removePin() {
  if (!S.pick) return;
  S.pins.delete(S.pick); markDirty();
  renderTags(); render();
}

// ------------------------------------------------------------------ step 5: save
function renderSummary() {
  const outside = [...S.pins.values()].filter((p) => !zoneAt([p.x, p.y])).map((p) => p.tag);
  const notPlaced = S.tags.filter((t) => !S.pins.has(norm(t.tag))).map((t) => t.tag);
  const files = Object.entries(S.st?.source_names || {}).filter(([k]) => KIND_LABEL[k]).map(([k, n]) => `${KIND_LABEL[k]}: ${n}`);
  const rows = [
    ["Plan", `${fmt(S.img.w * S.mpp)} × ${fmt(S.img.h * S.mpp)} m · ${S.st?.drawing_ref || ""}`],
    ["Rooms", String(S.zones.length)],
    ["Pins", String(S.pins.size)],
    ["Outside rooms", outside.length ? outside.join(", ") : "none"],
    ["Not placed", notPlaced.length ? `${notPlaced.length}: ${notPlaced.slice(0, 8).join(", ")}${notPlaced.length > 8 ? " …" : ""}` : "none"],
    ["Files", files.join(" · ") || "drawing only"],
  ];
  $("summary").replaceChildren(...rows.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
}
async function save() {
  showErr(5, null);
  if (!S.zones.length) return showErr(5, "Outline at least one room first.");
  const m = S.mpp, r3 = (v) => Math.round(v * 1000) / 1000;
  const body = {
    width_m: S.img.w * m, height_m: S.img.h * m,
    calibration: { points_px: S.cal.map((p) => p.map(Math.round)), distance_m: S.calDist ?? null, m_per_px: m, image_px: [S.img.w, S.img.h], page: S.page },
    zones: S.zones.map((z) => ({ id: z.id, name: z.name, kind: z.kind, polygon: z.poly.map(([x, y]) => [r3(x * m), r3(y * m)]) })),
    items: [...S.pins.values()].map((p) => ({ tag: p.tag, description: p.description || "", category: p.category || "", x_m: r3(p.x * m), y_m: r3(p.y * m) })),
  };
  $("save").disabled = true;
  try {
    await api(`api/setup/projects/${S.id}/trace`, json("POST", body));
    S.dirty = false;
    location.href = `./?project=${encodeURIComponent(S.id)}`;
  } catch (err) { showErr(5, err); $("save").disabled = false; }
}

// ------------------------------------------------------------------ open an existing setup project
async function open(id) {
  S.id = id;
  try { S.st = await api(`api/setup/projects/${id}`); } catch (err) { S.id = null; showErr(1, err); return; }
  if (!S.st.editable) {
    S.id = null;
    showErr(1, `${S.st.name} is a sample or imported project, so it isn't edited here. Start a new project instead.`);
    return;
  }
  $("f-name").value = S.st.name; $("f-ref").value = S.st.drawing_ref; $("f-level").value = S.st.level;
  if (S.st.date_format !== "custom") $("f-dates").value = S.st.date_format;
  lockProjectFields();
  $("subtitle").textContent = `${S.st.name} · ${S.st.drawing_ref}`;
  S.page = S.st.trace?.calibration?.page || 1;
  $("f-page").value = S.page;
  try {
    if (S.st.uploads.underlay) await setImage(`api/projects/${id}/files/underlay?v=${Date.now()}`);
    else if (S.st.uploads.drawing) {  // created from the CLI: render the drawing once, here
      const r = await fetch(`api/projects/${id}/files/drawing`);
      await showDrawing(await r.blob(), S.st.uploads.drawing);
      await uploadUnderlay();
    }
    if (isPdf() && !S.pageCount) {  // know the page count for the page picker
      try { const r = await fetch(`api/projects/${id}/files/drawing`); S.pageCount = (await loadPdf(await r.arrayBuffer())).numPages; } catch { /* picker stays hidden */ }
    }
  } catch (err) { showErr(1, err); }

  const cal = S.st.trace?.calibration;
  if (cal?.m_per_px && S.img) {
    S.mpp = cal.m_per_px; S.cal = cal.points_px || []; S.calDist = cal.distance_m;
    if (cal.distance_m) $("f-dist").value = cal.distance_m;
    const px = (v) => v / S.mpp;
    S.zones = S.st.zones.map((z) => ({ id: z.id, name: z.name, kind: z.kind, poly: z.polygon.map(([x, y]) => [px(x), px(y)]) }));
    for (const it of S.st.items) {
      if (!it.tag) continue;
      S.pins.set(norm(it.tag), { tag: it.tag, description: it.description, category: it.category, x: px(Number(it.x_m)), y: px(Number(it.y_m)) });
      if (!S.tags.some((t) => norm(t.tag) === norm(it.tag))) S.tags.push({ tag: it.tag, description: it.description, category: it.category, sources: "placed earlier" });
    }
  }
  mergeCandidates(S.st.candidates);
  renderFiles(); renderRooms();
  goto(S.mpp ? 3 : S.img && !hasWarnings() ? 2 : 1);
}
const hasWarnings = () => Object.values(S.st?.checks || {}).some((c) => c.missing?.length || c.date_problem_count || c.error);

// ------------------------------------------------------------------ wire up
async function boot() {
  try {
    const opts = await api("api/setup/options");
    S.kinds = opts.zone_kinds;
  } catch { /* defaults above */ }
  $("r-kind").replaceChildren(...S.kinds.map((k) => h("option", { value: k }, k)));
  document.querySelectorAll(".file").forEach((row) => {
    row.querySelector("input[type=file]").addEventListener("change", (e) => onFile(row.dataset.kind, e.target));
  });
  $("go1").onclick = () => (S.id ? goto(2) : create());
  $("f-dates").onchange = async (e) => {
    if (!S.id) return;
    try { S.st = await api(`api/setup/projects/${S.id}/date-format`, json("PUT", { date_format: e.target.value })); renderFiles(); } catch (err) { showErr(1, err); }
  };
  $("f-page").onchange = changePage;
  $("f-dist").oninput = renderCal;
  $("recal").onclick = () => { S.cal = []; renderCal(); render(); };
  $("go2").onclick = applyScale;
  $("roomform").onsubmit = addRoom;
  $("r-id").oninput = () => $("r-id").setCustomValidity("");
  $("r-cancel").onclick = cancelRoom;
  $("t-add").onclick = addTag;
  $("t-new").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); addTag(); } };
  $("t-remove").onclick = removePin;
  $("save").onclick = save;
  document.querySelectorAll("[data-goto]").forEach((b) => { b.onclick = () => goto(Number(b.dataset.goto)); });
  document.querySelectorAll("#steps li").forEach((li) => { li.onclick = () => goto(Number(li.dataset.step)); });

  try {
    const projects = (await api("api/projects")).filter((p) => p.editable);
    if (projects.length) {
      $("existing").replaceChildren(h("option", { value: "" }, "New project"), ...projects.map((p) => h("option", { value: p.id }, `${p.name} · ${p.id}${p.traced ? "" : " (not traced yet)"}`)));
      $("existing").onchange = (e) => { if (e.target.value) location.href = `setup?project=${encodeURIComponent(e.target.value)}`; };
      $("open-existing").hidden = false;
    }
  } catch { /* list is a convenience */ }

  renderFiles(); renderRooms();
  const q = new URLSearchParams(location.search).get("project");
  if (q) await open(q);
  else goto(1);
}
boot();
