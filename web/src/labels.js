// Plain-English labels for the codes the backend returns. The API keeps its codes (agents and tests rely on them);
// the dashboard is for site and project managers, so every code shown on screen goes through here first.

const FLAG = {
  DECISION_CONFLICTS_SPEC: "Decision breaks the spec",
  OBSERVED_SPEC_CONFLICT: "Installed unit breaks the spec",
  WRONG_ITEM_AT_LOCATION: "Wrong unit on site",
  INSTALLED_IN_WRONG_ROOM: "Installed in the wrong room",
  INSTALLED_AGAINST_DECISION: "Installed against a site decision",
  LOCATION_MISMATCH: "Not where it should be",
  MOVE_TARGET_CONFLICT: "Move clashes with other work",
  MOVE_POSITION_APPROX: "New position is approximate",
  SCHEDULE_ZONE_STALE: "Programme needs updating",
  CONTRADICTORY_DECISIONS: "Two decisions disagree",
  VAGUE_DECISION: "Unclear instruction",
  DECISION_NEEDS_INFO: "Decision is missing details",
  AMBIGUOUS_REFERENCE: "Not sure which item was meant",
  UNLINKED: "Couldn't match to the plan",
  UNPLACED: "Couldn't place on the plan",
  ILLEGIBLE: "Couldn't read the photo",
  CRITICAL_PHOTO_ATTRS: "Key details unreadable in photo",
  SHORT_DELIVERY: "Delivery short",
  OVER_DELIVERY: "Delivered too many",
  UNMATCHED_DELIVERY_LINE: "Delivery item not on the order",
  INSUFFICIENT_STOCK: "Not enough in stock",
  NOT_IN_INVENTORY: "Not ordered",
  STOCK_AVAILABLE: "Available in the site store",
  LATE_DELIVERY: "Late delivery",
  DELIVERY_LOCATION_MISMATCH: "Delivered to the wrong place",
  SCHEDULE_ZONE_MISMATCH: "Programme puts it in another room",
  RFI_OPEN: "Question waiting for an answer",
};

const humanize = (s) => {
  const t = String(s || "").replaceAll("_", " ").toLowerCase();
  return t.charAt(0).toUpperCase() + t.slice(1);
};

export const flagLabel = (code) => FLAG[code] || humanize(code);

const ROLE = {
  SITE_MANAGER: "Site manager", PROJECT_MANAGER: "Project manager", PROCUREMENT_LEAD: "Procurement lead",
  ENGINEER_OF_RECORD: "Design engineer", MEP_COORDINATOR: "MEP coordinator", PLANNER: "Planner",
  SITE_ENGINEER: "Site engineer", CONSULTANT_ELEC: "Electrical consultant", FOREMAN_ELEC: "Electrical foreman",
  FOREMAN_MECH: "Mechanical foreman", AMBER: "Amber",
};
export const roleLabel = (r) => ROLE[r] || humanize(r);

const REASON = {
  open_conflict: "there's an unresolved conflict here",
  open_issue: "there are open problems here",
  pending_decision: "a site decision about it is waiting for review",
  low_confidence: "the evidence is weak",
  needs_approval: "a person has to sign this off",
  not_found: "nothing in the records matches",
  ambiguous: "it could mean more than one item",
  unavailable: "the reading service is offline",
  request_error: "the request couldn't be read",
};
export const reasonLabel = (r) => REASON[r] || humanize(r).toLowerCase();

// Spec rule fields, as written by the rule extractor: "sccr_kA ≥ 50 kA" → "fault rating at least 50 kA".
const FIELD = {
  sccr_kA: "fault rating", front_clearance_m: "clear space in front", cooling_capacity_kW: "cooling capacity",
  cooling_capacity_kw: "cooling capacity", cooling_kW: "cooling capacity", rated_current_A: "rated current", rated_current_a: "rated current",
  voltage_V: "voltage", ip_rating: "IP rating", capacity_kVA: "capacity", capacity_kva: "capacity",
};
export function plainRule(text) {
  if (!text) return text;
  let out = String(text);
  Object.entries(FIELD).forEach(([k, v]) => { out = out.replaceAll(k, v); });
  return out.replaceAll(" ≥ ", " at least ").replaceAll(" ≤ ", " at most ").replaceAll(" → ", " to ");
}

// Confidence as a word a manager can act on. The number stays in the tooltip.
export function sureness(value) {
  if (value == null) return null;
  if (value >= 0.85) return ["Sure", "ok"];
  if (value >= 0.6) return ["Likely", "warn"];
  return ["Check this", "crit"];
}

// Element ids look like "alpha-l3:SB-2"; show the tag only.
export const tagOf = (elementId) => (elementId ? String(elementId).split(":").pop() : null);

// Who normally signs off each kind of drafted action, so each role sees its own list.
export const ACTION_OWNER = {
  deviation_request: "ENGINEER_OF_RECORD", drawing_revision: "ENGINEER_OF_RECORD", resolve_contradiction: "ENGINEER_OF_RECORD",
  hold_install: "SITE_MANAGER", clarify: "SITE_MANAGER", retake_photo: "SITE_MANAGER", issue_from_stock: "SITE_MANAGER",
  order_change: "PROCUREMENT_LEAD", procurement_request: "PROCUREMENT_LEAD", vendor_notice: "PROCUREMENT_LEAD",
};

// "the site manager", but "the MEP coordinator".
export function roleLower(r) {
  const l = roleLabel(r);
  return /^[A-Z]{2}/.test(l) ? l : l.charAt(0).toLowerCase() + l.slice(1);
}

// Strip record IDs (ICK-0001, CAP-0003…) from titles written for people.
export const noIds = (t) => String(t || "").replace(/\b(ICK|CAP|OBS|DEC|FLG|ACT|RSE|RFI|RUN)-\d{3,}\s*/g, "").trim();
