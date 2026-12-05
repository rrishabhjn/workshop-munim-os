import {
  computeOrderPricingSummary,
  PAYMENT_STAGE_PILL_CLASS,
} from "./orderUtils";

export { PAYMENT_STAGE_PILL_CLASS };

export const PRE_PROD_CODES = new Set([
  "lead",
  "design",
  "estimating",
  "quoted_awaiting_advance",
  "site_sizing_boq",
]);

export const PRE_PROD_RANK = {
  site_sizing_boq: 0,
  quoted_awaiting_advance: 1,
  estimating: 2,
  design: 3,
  lead: 4,
};

export const PAYMENT_STAGE_LABELS = {
  advance_pending: "Advance Pending",
  advance_in: "Advance In",
  partial_paid: "Partial Paid",
  payment_complete: "Complete",
};

export const ITEM_STAGE_LABELS = {
  in_shop: "In Shop",
  packed_ready: "Packed / Ready",
  at_site: "At Site",
  qc_done: "QC Done",
};

export const PHASE_GROUPS = [
  {
    id: "dispatch_site",
    title: "Dispatch & Site",
    subtitle: "Packed, at site, or QC ready",
    dotClass: "bg-amber-500",
    badgeClass: "bg-amber-100 text-amber-950 border-amber-200",
  },
  {
    id: "in_workshop",
    title: "In Workshop",
    subtitle: "Active shop production",
    dotClass: "bg-tfc-oxblood",
    badgeClass: "bg-tfc-blush text-tfc-oxblood border-tfc-blush-border",
  },
  {
    id: "pre_production",
    title: "Pre-Production",
    subtitle: "Sizing & BOQ first, then quotes & leads",
    dotClass: "bg-sky-600",
    badgeClass: "bg-sky-50 text-sky-900 border-sky-200",
  },
];

export function isOrderActive(order) {
  if (!order) return false;
  if (order.status) return order.status === "active";
  return !["completed", "on_hold", "lost"].includes(order.pipeline_stage);
}

export function orderNeedsMaterial(order) {
  const mats = order?.item_materials || [];
  if (mats.length > 0) {
    return mats.some((m) => m.status === "needed");
  }
  return order?.material_stage === "check_stock";
}

export function classifyOrderPhase(order) {
  if (!isOrderActive(order)) {
    if (order?.pipeline_stage === "completed" || order?.status === "completed") {
      return "completed";
    }
    if (order?.pipeline_stage === "on_hold" || order?.status === "on_hold") {
      return "on_hold";
    }
    if (order?.pipeline_stage === "lost" || order?.status === "lost") {
      return "lost";
    }
    return order?.pipeline_stage || order?.status || "completed";
  }

  if (order?.pipeline_stage === "execution") {
    const items = order.items || [];
    const hasPackedOrSite = items.some(
      (it) => it.stage === "packed_ready" || it.stage === "at_site"
    );
    const allQcDone =
      items.length > 0 && items.every((it) => it.stage === "qc_done");
    if (hasPackedOrSite || allQcDone) return "dispatch_site";
    return "in_workshop";
  }

  return "pre_production";
}

export function extractOrderMistris(order, peopleById = {}) {
  const map = new Map();

  function addEntry(key, name, role) {
    if (!key || !name) return;
    const existing = map.get(key);
    if (existing) {
      if (role && !existing.roles.includes(role)) {
        existing.roles.push(role);
      }
      return;
    }
    map.set(key, { key, name, roles: role ? [role] : [] });
  }

  for (const it of order?.items || []) {
    if (it.production_mistri_id && peopleById[it.production_mistri_id]) {
      addEntry(
        String(it.production_mistri_id),
        peopleById[it.production_mistri_id].full_name,
        "Shop"
      );
    } else if (it.assigned_karigar && String(it.assigned_karigar).trim()) {
      const kName = String(it.assigned_karigar).trim();
      addEntry(`text:${kName.toLowerCase()}`, kName, "Shop");
    }

    if (it.assembly_mistri_id && peopleById[it.assembly_mistri_id]) {
      addEntry(
        String(it.assembly_mistri_id),
        peopleById[it.assembly_mistri_id].full_name,
        "Site"
      );
    }
  }

  if (order?.sizing_mistri_id && peopleById[order.sizing_mistri_id]) {
    addEntry(
      String(order.sizing_mistri_id),
      peopleById[order.sizing_mistri_id].full_name,
      "Sizing"
    );
  }

  const estimators = (order?.estimator_ids || [])
    .map((id) => peopleById[id])
    .filter(Boolean)
    .map((p) => ({ key: String(p.id), name: p.full_name }));

  const list = Array.from(map.values());
  const keySet = new Set(list.map((m) => m.key));

  return {
    list,
    keySet,
    hasMistri: list.length > 0,
    estimators,
  };
}

export function computeOrderBoardMeta(order, peopleById = {}, lookups = {}) {
  const items = order?.items || [];
  const mats = order?.item_materials || [];
  const pipelineStages = lookups?.pipeline_stages || [];
  const materialStages = lookups?.material_stages || [];

  const phase = classifyOrderPhase(order);
  const stageLabel =
    pipelineStages.find((s) => s.code === order.pipeline_stage)?.label ||
    order.pipeline_stage;
  const matTrackLabel =
    materialStages.find((m) => m.code === order.material_stage)?.label ||
    order.material_stage;

  const pricing = computeOrderPricingSummary(order);
  const paidInr = Number(order.paid_cache_inr || 0);
  const balanceInr =
    order.payment_stage === "payment_complete" || pricing.effectiveTotal <= 0
      ? 0
      : Math.max(0, Number((pricing.effectiveTotal - paidInr).toFixed(2)));

  let inShopCount = 0;
  let packedCount = 0;
  let atSiteCount = 0;
  let qcDoneCount = 0;
  for (const it of items) {
    if (it.stage === "packed_ready") packedCount += 1;
    else if (it.stage === "at_site") atSiteCount += 1;
    else if (it.stage === "qc_done") qcDoneCount += 1;
    else inShopCount += 1;
  }

  const totalItems = items.length;
  const itemCounts = {
    total: totalItems,
    in_shop: inShopCount,
    packed_ready: packedCount,
    at_site: atSiteCount,
    qc_done: qcDoneCount,
  };

  const progressSegments =
    totalItems > 0
      ? {
          qc_done: (qcDoneCount / totalItems) * 100,
          at_site: (atSiteCount / totalItems) * 100,
          packed_ready: (packedCount / totalItems) * 100,
          in_shop: (inShopCount / totalItems) * 100,
        }
      : { qc_done: 0, at_site: 0, packed_ready: 0, in_shop: 0 };

  let needMatCount = 0;
  let ordMatCount = 0;
  let shopMatCount = 0;
  for (const m of mats) {
    if (m.status === "needed") needMatCount += 1;
    else if (m.status === "ordered") ordMatCount += 1;
    else if (m.status === "in_shop") shopMatCount += 1;
  }

  const matCounts = {
    total: mats.length,
    needed: needMatCount,
    ordered: ordMatCount,
    in_shop: shopMatCount,
  };

  const needsMaterial = orderNeedsMaterial(order);
  const showPaymentGate =
    packedCount > 0 && order.payment_stage !== "payment_complete";
  const mistris = extractOrderMistris(order, peopleById);
  const updatedTs =
    Date.parse(order.updated_at || order.created_at || "") || 0;

  return {
    phase,
    isActive: isOrderActive(order),
    stageLabel,
    matTrackLabel,
    pricing,
    paidInr,
    balanceInr,
    itemCounts,
    progressSegments,
    matCounts,
    needsMaterial,
    showPaymentGate,
    mistris,
    updatedTs,
  };
}

export function computeOrdersKpis(enrichedOrders) {
  let activeCount = 0;
  let dispatchCount = 0;
  let workshopCount = 0;
  let preProdCount = 0;
  let executionCount = 0;
  let executionItemsCount = 0;
  let needsMaterialCount = 0;
  let neededMaterialLines = 0;
  let packedGateCount = 0;
  let packedGateUnpaidCount = 0;
  let pendingPaymentTotalInr = 0;
  let pendingPaymentOrdersCount = 0;

  for (const { order, meta } of enrichedOrders) {
    if (!meta.isActive) continue;
    activeCount += 1;
    if (meta.phase === "dispatch_site") dispatchCount += 1;
    else if (meta.phase === "in_workshop") workshopCount += 1;
    else if (meta.phase === "pre_production") preProdCount += 1;

    if (order.pipeline_stage === "execution") {
      executionCount += 1;
      executionItemsCount += meta.itemCounts.total;
    }

    if (meta.needsMaterial) {
      needsMaterialCount += 1;
      neededMaterialLines += meta.matCounts.needed;
    }

    if (meta.itemCounts.packed_ready > 0) {
      packedGateCount += 1;
      if (meta.showPaymentGate) packedGateUnpaidCount += 1;
    }

    if (meta.balanceInr > 0) {
      pendingPaymentOrdersCount += 1;
      pendingPaymentTotalInr = Number(
        (pendingPaymentTotalInr + meta.balanceInr).toFixed(2)
      );
    }
  }

  return {
    activeCount,
    dispatchCount,
    workshopCount,
    preProdCount,
    executionCount,
    executionItemsCount,
    needsMaterialCount,
    neededMaterialLines,
    packedGateCount,
    packedGateUnpaidCount,
    pendingPaymentTotalInr,
    pendingPaymentOrdersCount,
  };
}

export function buildMistriFilterOptions(enrichedOrders, people = []) {
  const counts = new Map();
  const names = new Map();
  let unassignedCount = 0;

  for (const p of people) {
    if (p.person_type !== "operator") {
      const k = String(p.id);
      counts.set(k, 0);
      names.set(k, p.full_name);
    }
  }

  for (const { meta } of enrichedOrders) {
    if (!meta.isActive) continue;
    if (!meta.mistris.hasMistri) {
      unassignedCount += 1;
      continue;
    }
    for (const m of meta.mistris.list) {
      counts.set(m.key, (counts.get(m.key) || 0) + 1);
      if (!names.has(m.key)) names.set(m.key, m.name);
    }
  }

  const options = Array.from(names.entries()).map(([key, name]) => ({
    key,
    name,
    count: counts.get(key) || 0,
  }));

  options.sort(
    (a, b) => b.count - a.count || a.name.localeCompare(b.name)
  );

  return { options, unassignedCount };
}

export function sortEnrichedOrders(list, sortBy = "default") {
  const copy = [...list];
  copy.sort((a, b) => {
    if (sortBy === "balance_desc") {
      return (
        b.meta.balanceInr - a.meta.balanceInr ||
        b.meta.pricing.effectiveTotal - a.meta.pricing.effectiveTotal ||
        b.meta.updatedTs - a.meta.updatedTs
      );
    }
    if (sortBy === "value_desc") {
      return (
        b.meta.pricing.effectiveTotal - a.meta.pricing.effectiveTotal ||
        b.meta.balanceInr - a.meta.balanceInr ||
        b.meta.updatedTs - a.meta.updatedTs
      );
    }
    if (sortBy === "name_asc") {
      return (a.order.customer_name || "").localeCompare(
        b.order.customer_name || ""
      );
    }
    if (sortBy === "recent") {
      return (
        b.meta.updatedTs - a.meta.updatedTs ||
        (a.order.customer_name || "").localeCompare(
          b.order.customer_name || ""
        )
      );
    }

    // "default": inside Pre-Production prioritize Site Sizing / BOQ -> Quoted -> Estimating -> Design -> Lead
    if (
      a.meta.phase === "pre_production" &&
      b.meta.phase === "pre_production"
    ) {
      const ra = PRE_PROD_RANK[a.order.pipeline_stage] ?? 99;
      const rb = PRE_PROD_RANK[b.order.pipeline_stage] ?? 99;
      if (ra !== rb) return ra - rb;
    }
    return (
      b.meta.updatedTs - a.meta.updatedTs ||
      (a.order.customer_name || "").localeCompare(
        b.order.customer_name || ""
      )
    );
  });
  return copy;
}

const NON_ACTIVE_GROUP_META = {
  completed: {
    id: "completed",
    title: "Completed Orders",
    subtitle: "Delivered & closed",
    dotClass: "bg-emerald-600",
    badgeClass: "bg-emerald-50 text-emerald-800 border-emerald-200",
  },
  on_hold: {
    id: "on_hold",
    title: "On Hold",
    subtitle: "Paused orders",
    dotClass: "bg-stone-500",
    badgeClass: "bg-stone-100 text-stone-700 border-stone-200",
  },
  lost: {
    id: "lost",
    title: "Lost / Dropped",
    subtitle: "Closed without conversion",
    dotClass: "bg-rose-500",
    badgeClass: "bg-rose-50 text-rose-700 border-rose-200",
  },
};

export function groupEnrichedOrders(sortedList, filter = "active_all") {
  if (
    filter === "completed" ||
    filter === "on_hold" ||
    filter === "lost"
  ) {
    if (!sortedList.length) return [];
    const gm = NON_ACTIVE_GROUP_META[filter];
    const pendingInr = sortedList.reduce(
      (sum, entry) => sum + entry.meta.balanceInr,
      0
    );
    return [{ ...gm, entries: sortedList, pendingInr }];
  }

  const buckets = {
    dispatch_site: [],
    in_workshop: [],
    pre_production: [],
    completed_match: [],
  };

  for (const entry of sortedList) {
    if (entry.meta.phase === "completed") {
      buckets.completed_match.push(entry);
    } else if (buckets[entry.meta.phase]) {
      buckets[entry.meta.phase].push(entry);
    } else {
      buckets.pre_production.push(entry);
    }
  }

  const groups = [];
  for (const g of PHASE_GROUPS) {
    const entries = buckets[g.id];
    if (entries.length > 0) {
      const pendingInr = entries.reduce(
        (sum, entry) => sum + entry.meta.balanceInr,
        0
      );
      groups.push({ ...g, entries, pendingInr });
    }
  }

  if (buckets.completed_match.length > 0) {
    const pendingInr = buckets.completed_match.reduce(
      (sum, entry) => sum + entry.meta.balanceInr,
      0
    );
    groups.push({
      id: "completed_match",
      title: "Completed (Search Match)",
      subtitle: "Delivered orders matching search",
      dotClass: "bg-emerald-600",
      badgeClass: "bg-emerald-50 text-emerald-800 border-emerald-200",
      entries: buckets.completed_match,
      pendingInr,
    });
  }

  return groups;
}
