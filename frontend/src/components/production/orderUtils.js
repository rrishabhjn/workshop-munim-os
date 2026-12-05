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

export function computeItemLineTotal(item) {
  if (!item || item.unit_price_inr == null || item.unit_price_inr === "") {
    return null;
  }
  const qty = Number(item.quantity ?? 1);
  const effQty = Number.isFinite(qty) && qty > 0 ? qty : 1;
  const price = Number(item.unit_price_inr);
  if (!Number.isFinite(price) || price < 0) return null;
  return Number((effQty * price).toFixed(2));
}

export function computeOrderPricingSummary(order) {
  const items = order?.items || [];
  const quotedTotal = Number(order?.quoted_total || 0);
  let itemsTotal = 0;
  let pricedCount = 0;
  for (const it of items) {
    const lt = computeItemLineTotal(it);
    if (lt !== null) {
      pricedCount += 1;
      itemsTotal = Number((itemsTotal + lt).toFixed(2));
    }
  }
  const totalCount = items.length;
  const effectiveTotal =
    quotedTotal > 0 ? quotedTotal : pricedCount > 0 ? itemsTotal : 0;
  const totalSource =
    quotedTotal > 0 ? "quoted" : pricedCount > 0 ? "items_sum" : "unset";
  const isPartial = pricedCount > 0 && pricedCount < totalCount;
  const canAutoCompletePayment =
    quotedTotal > 0 || (totalCount > 0 && pricedCount === totalCount);
  const diffInr =
    quotedTotal > 0 && pricedCount > 0
      ? Number((itemsTotal - quotedTotal).toFixed(2))
      : 0;
  const hasMismatch = Math.abs(diffInr) >= 0.01;
  return {
    quotedTotal,
    itemsTotal,
    effectiveTotal,
    totalSource,
    pricedCount,
    totalCount,
    isPartial,
    canAutoCompletePayment,
    diffInr,
    hasMismatch,
  };
}

export function buildGroupedOrderMaterials(
  allMaterials,
  matFilter,
  materialCategories,
  itemNameById
) {
  const filtered = (allMaterials || []).filter((m) =>
    matFilter === "all" ? true : m.status === matFilter
  );
  const aggMap = new Map();
  for (const m of filtered) {
    const cat = m.category || "ply_wood";
    const unit = (m.unit || "pcs").trim();
    const key = `${cat}::${(m.material_name || "").trim().toLowerCase()}::${unit.toLowerCase()}`;
    if (!aggMap.has(key)) {
      aggMap.set(key, {
        key,
        category: cat,
        materialName: (m.material_name || "").trim(),
        unit,
        totalQty: 0,
        neededQty: 0,
        firstNeededRow: null,
        statuses: new Set(),
        materialIds: [],
        breakdown: [],
        actualCost: 0,
        actualQty: 0,
        hasActual: false,
        hasRatePending: false,
        estimatedCost: 0,
        hasEstimate: false,
        ratesSet: new Set(),
      });
    }
    const entry = aggMap.get(key);
    const q = Number(m.quantity || 0);
    entry.totalQty = Number((entry.totalQty + q).toFixed(2));
    if ((m.status || "needed") === "needed") {
      entry.neededQty = Number((entry.neededQty + q).toFixed(2));
      if (!entry.firstNeededRow) entry.firstNeededRow = m;
    }
    entry.statuses.add(m.status || "needed");
    entry.materialIds.push(m.id);

    if (m.actual_cost_inr != null) {
      entry.hasActual = true;
      entry.actualCost = Number((entry.actualCost + Number(m.actual_cost_inr)).toFixed(2));
      entry.actualQty = Number((entry.actualQty + Number(m.actual_qty || 0)).toFixed(2));
    }
    if (m.has_rate_pending || m.price_source === "rate_pending") {
      entry.hasRatePending = true;
    }
    for (const mv of m.movements || []) {
      if (!mv.is_rate_pending && mv.unit_rate_inr != null) {
        entry.ratesSet.add(Number(mv.unit_rate_inr));
      }
    }
    if (m.actual_cost_inr == null && !m.has_rate_pending && m.estimated_cost_inr != null) {
      entry.hasEstimate = true;
      entry.estimatedCost = Number((entry.estimatedCost + Number(m.estimated_cost_inr)).toFixed(2));
    }

    const iName = itemNameById[m.item_id] || "Order-Wide";
    const existingBr = entry.breakdown.find((b) => b.itemName === iName);
    if (existingBr) {
      existingBr.qty = Number((existingBr.qty + q).toFixed(2));
    } else {
      entry.breakdown.push({ itemName: iName, qty: q });
    }
  }

  for (const entry of aggMap.values()) {
    entry.effectiveRate =
      entry.hasActual && entry.actualQty > 0
        ? Number((entry.actualCost / entry.actualQty).toFixed(2))
        : null;
    entry.multiRate = entry.ratesSet.size > 1;
  }

  const groups = [];
  for (const cat of materialCategories || []) {
    const rows = Array.from(aggMap.values()).filter((g) => g.category === cat.code);
    if (rows.length > 0) {
      groups.push({ category: cat, rows });
    }
  }
  return groups;
}
