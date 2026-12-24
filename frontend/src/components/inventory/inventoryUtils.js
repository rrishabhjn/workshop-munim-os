export const UNIT_OPTIONS = [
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

export const MOVEMENT_TYPE_LABELS = {
  stock_load: "Stock Load",
  direct_order_receipt: "Direct Order Receipt",
  customer_attribution: "Issued to Order",
  count_adjust: "Count Adjust",
  undo: "Reversal",
};

export function fmtQty(val) {
  const n = Number(val || 0);
  return Number.isInteger(n) ? String(n) : String(Number(n.toFixed(2)));
}

export function parseApiError(err, fallback = "Operation failed.") {
  const raw = String(err?.message || "").trim();
  if (!raw) return fallback;
  if (raw.startsWith("{")) {
    try {
      const parsed = JSON.parse(raw);
      return (
        parsed?.detail ||
        parsed?.error?.message ||
        (typeof parsed?.error === "string" ? parsed.error : null) ||
        parsed?.message ||
        fallback
      );
    } catch {
      return raw;
    }
  }
  return raw;
}

export function todayIstIso() {
  const now = new Date();
  const ist = new Date(now.getTime() + (330 + now.getTimezoneOffset()) * 60000);
  const y = ist.getFullYear();
  const m = String(ist.getMonth() + 1).padStart(2, "0");
  const d = String(ist.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function emptyLoadLine(defaultDestination = "stock") {
  return {
    key: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    destination: defaultDestination,
    inventory_item_id: "",
    is_new_sku: false,
    material_name: "",
    category: "ply_wood",
    unit: "pcs",
    min_stock_qty: "0",
    quantity: "1",
    unit_rate_inr: "",
    gst_pct: "0",
    gst_touched: false,
    project_id: "",
    item_id: "",
    matched_item_material_id: "",
    fulfill_manual: false,
  };
}
