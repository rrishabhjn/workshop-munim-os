export const MATERIAL_UNITS = [
  "sheets",
  "pcs",
  "mtr",
  "sqft",
  "rft",
  "kg",
  "ltr",
  "box",
  "set",
  "roll",
];

export const MATERIAL_STATUS_OPTIONS = [
  { code: "needed", label: "To Order" },
  { code: "ordered", label: "Ordered" },
  { code: "in_shop", label: "In Shop" },
];

export const ITEM_STAGE_PILL_CLASS = {
  in_shop: "bg-stone-100 text-stone-800 border-stone-300",
  packed_ready: "bg-amber-100 text-amber-950 border-amber-300",
  at_site: "bg-sky-100 text-sky-900 border-sky-300",
  qc_done: "bg-emerald-100 text-emerald-900 border-emerald-300",
};

export const MATERIAL_STATUS_PILL_CLASS = {
  needed: "bg-amber-100 text-amber-950 border-amber-300",
  ordered: "bg-sky-100 text-sky-900 border-sky-300",
  in_shop: "bg-emerald-100 text-emerald-900 border-emerald-300",
  mixed: "bg-stone-100 text-stone-700 border-stone-300",
};

export const PAYMENT_STAGE_PILL_CLASS = {
  advance_pending: "bg-stone-100 text-stone-700 border-stone-200",
  advance_in: "bg-sky-50 text-sky-800 border-sky-200",
  partial_paid: "bg-amber-50 text-amber-900 border-amber-200",
  payment_complete: "bg-emerald-50 text-emerald-800 border-emerald-200",
};

export const DEFAULT_PAYMENT_STAGES = [
  { code: "advance_pending", label: "Advance Pending" },
  { code: "advance_in", label: "Advance In" },
  { code: "partial_paid", label: "Partial Paid" },
  { code: "payment_complete", label: "Complete ✓" },
];

export function fmtQty(val) {
  const n = Number(val || 0);
  return Number.isInteger(n) ? String(n) : String(Number(n.toFixed(2)));
}
