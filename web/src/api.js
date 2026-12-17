// Thin client for the FastAPI backend. Every response is the shared envelope:
// { result, confidence, confidence_breakdown, needs_human, needs_human_reason, sources, run_id, cost_usd, latency_ms, models }

async function call(path, opts = {}) {
  const res = await fetch(path, opts);
  const body = await res.json().catch(() => ({ error: res.statusText }));
  if (!res.ok) throw new Error(body.error || body.detail || res.statusText);
  return body;
}

const q = (params) => {
  const s = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => v !== undefined && v !== null && v !== "" && s.set(k, v));
  return s.toString();
};

// The Ideal site map (`uv run sitemap` at the repo root) runs beside this dashboard on port 8001, and the
// dashboard serves it at /map/ so one address (and one cloudflared tunnel) covers both.
// It mirrors approvals made here as new map versions. Override with VITE_SITEMAP_URL at build time.
export function idealMapUrl(project, tag, photo) {
  const base = import.meta.env.VITE_SITEMAP_URL || `${location.origin}/map`;
  return `${base}/?${q({ project, tag, photo, view: "3d" })}`;
}

export const api = {
  centre: () => call("/api/centre"),
  centreDecision: (id, decision, role) => call(`/api/centre/revisions/${encodeURIComponent(id)}/${decision}`, {
    method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify({role})
  }),
  health: () => call("/api/health"),
  map: (p) => call(`/api/projects/${p}/map`),
  why: (p, params) => call(`/api/projects/${p}/why?${q(params)}`),
  spot: (p, params) => call(`/api/projects/${p}/spot?${q(params)}`),
  flags: (p) => call(`/api/projects/${p}/flags`),
  actions: (p, status = "draft") => call(`/api/projects/${p}/actions?${q({ status })}`),
  decide: (id, decision, role, note) =>
    call(`/api/actions/${id}/${decision}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ role, note }),
    }),
  captures: (p, limit = 30) => call(`/api/projects/${p}/captures?${q({ limit })}`),
  capture: (p, form) => call(`/api/projects/${p}/captures`, { method: "POST", body: form }),
  cost: (p) => call(`/api/projects/${p}/cost`),
  siteActivity: (p, params = {}) => call(`/api/projects/${p}/site-activity?${q(params)}`),
  run: (id) => call(`/api/runs/${id}`),
  mediaUrl: (captureId) => `/api/captures/${captureId}/media`,
  captureDetails: (id) => call(`/api/captures/${encodeURIComponent(id)}`),
  raises: (p, params = {}) => call(`/api/projects/${p}/raises?${q(params)}`),
  notices: (p) => call(`/api/projects/${p}/notices`),
  messagePhones: (p, body) => call(`/api/projects/${p}/notices`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  raiseFlag: (flagId, toRole, role, note) =>
    call(`/api/flags/${flagId}/raise`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ to_role: toRole, role, note }),
    }),
  inventory: (p, params = {}) => call(`/api/projects/${p}/inventory?${q(params)}`),
  installCheck: (p, form) => call(`/api/projects/${p}/install-checks`, { method: "POST", body: form }),
  installs: (p, params = {}) => call(`/api/projects/${p}/installs?${q(params)}`),
  rfis: (p, params = {}) => call(`/api/projects/${p}/rfis?${q(params)}`),
  raiseRfi: (p, body) => call(`/api/projects/${p}/rfis`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  answerRfi: (id, answer, role, note) => call(`/api/rfis/${id}/answer`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ answer, role, note }) }),
  escalateRfi: (id, role, note) => call(`/api/rfis/${id}/escalate`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ role, note }) }),
  blenderFocus: (project, tag) => call("/api/centre/blender/focus", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ project, tag }) }),
  // Opens this project's site map in Blender, in the page's light/dark colours (the 3D view's palette)
  blenderOpen: (project) => call("/api/centre/blender/open", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project, theme: getComputedStyle(document.documentElement).colorScheme.includes("dark") ? "dark" : "light" }) }),
  chat: (project, message, history = [], settings = {}) => call("/api/chat", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ project, message, history, ...settings }) }),
  chatOptions: () => call("/api/chat/options"),
};

// Plan frame is metres, origin top-left, y down. Leaflet CRS.Simple has y up. Convert here only.
export const toLatLng = ([x, y]) => [-y, x];
export const fromLatLng = (ll) => [ll.lng, -ll.lat];
