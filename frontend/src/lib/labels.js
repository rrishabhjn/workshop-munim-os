const GOAL_STATUS_LABELS = {
  awaiting_confirmation: "Ready to Confirm",
  gathering_info: "Needs Detail",
  needs_error_fix: "Needs Fix",
  parked_for_clerk: "For Clerk",
  completed: "Done",
  discarded: "Discarded",
};

const PERSON_TYPE_LABELS = {
  salaried_karigar: "Salaried Karigar",
  contractor_mistri: "Contractor Mistri",
  operator: "Office Staff",
};

const VENDOR_KIND_LABELS = {
  supplier: "Supplier",
  contractor: "Contractor",
};

const ZOHO_SYNC_LABELS = {
  synced: "Synced",
  rate_pending: "Rate Pending",
  opening_pending: "Opening Pending",
  not_applicable: "Local Only",
  failed: "Sync Failed",
  voided: "Voided",
};

const RATE_SOURCE_LABELS = {
  salary_prorata: "Monthly salary",
  override_daily: "Custom daily rate",
  manual: "Manual rate",
};

const ATTENDANCE_STATUS_LABELS = {
  present: "Present",
  absent: "Absent",
  paid_holiday: "Paid Holiday",
  incomplete: "Incomplete",
};

const UPLOAD_STATUS_LABELS = {
  draft: "Draft",
  committed: "Saved",
};

const TRACK_LABELS = {
  pipeline: "Order",
  material: "Materials",
  item: "Item",
};

const STAGE_CODE_FALLBACKS = {
  lead: "Lead",
  design: "Design",
  estimating: "Estimating",
  quoted_awaiting_advance: "Quoted (Awaiting Advance)",
  site_sizing_boq: "Site Sizing / BOQ",
  execution: "Execution",
  completed: "Completed",
  lost: "Lost",
  on_hold: "On Hold",
  not_started: "Not Started",
  check_stock: "Check Stock",
  ordered_pending: "Ordered (Pending)",
  all_in_shop: "All In Shop",
  in_shop: "In Shop",
  packed_ready: "Packed / Ready",
  at_site: "At Site",
  qc_done: "QC Done",
};

function humanizeCode(raw) {
  if (!raw) return "";
  return String(raw)
    .replace(/_/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function formatGoalStatus(status) {
  if (!status) return "";
  return GOAL_STATUS_LABELS[status] || humanizeCode(status);
}

export function formatPersonType(type) {
  if (!type) return "";
  return PERSON_TYPE_LABELS[type] || humanizeCode(type);
}

export function formatVendorKind(kind) {
  if (!kind) return "";
  return VENDOR_KIND_LABELS[kind] || humanizeCode(kind);
}

export function formatZohoSyncStatus(status) {
  if (!status) return "";
  return ZOHO_SYNC_LABELS[status] || humanizeCode(status);
}

export function formatRateSource(source) {
  if (!source) return "";
  return RATE_SOURCE_LABELS[source] || humanizeCode(source);
}

export function formatAttendanceStatus(status) {
  if (!status) return "";
  return ATTENDANCE_STATUS_LABELS[status] || humanizeCode(status);
}

export function formatUploadStatus(status) {
  if (!status) return "";
  return UPLOAD_STATUS_LABELS[status] || humanizeCode(status);
}

export function formatTrackLabel(track) {
  if (!track) return "";
  return TRACK_LABELS[track] || humanizeCode(track);
}

export function formatStageCode(track, code, lookups = null) {
  if (!code) return "";
  const list =
    track === "pipeline"
      ? lookups?.pipeline_stages
      : track === "material"
      ? lookups?.material_stages
      : track === "item"
      ? lookups?.item_stages
      : null;
  if (Array.isArray(list)) {
    const hit = list.find((s) => s.code === code);
    if (hit?.label) return hit.label;
  }
  return STAGE_CODE_FALLBACKS[code] || humanizeCode(code);
}
