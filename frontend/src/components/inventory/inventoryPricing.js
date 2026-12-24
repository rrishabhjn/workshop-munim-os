export const GST_OPTIONS = [0, 5, 12, 18, 28];

export const SPLIT_PRESETS = [
  { id: "100", label: "100% Bill", pct: 100 },
  { id: "60", label: "60/40", pct: 60 },
  { id: "50", label: "50/50", pct: 50 },
  { id: "40", label: "40/60", pct: 40 },
  { id: "custom", label: "Custom %", pct: null },
  { id: "cash_inr", label: "Cash ₹", pct: null },
];

function q2(val) {
  const n = Number(val || 0);
  if (!Number.isFinite(n)) return 0;
  return Math.round((n + Number.EPSILON) * 100) / 100;
}

export function formatSplitBadge(billSplitPct, cashAddonInr = null) {
  if (cashAddonInr != null && Number(cashAddonInr) > 0) {
    return `+₹${Math.round(Number(cashAddonInr)).toLocaleString("en-IN")} Cash`;
  }
  const pct = Number(billSplitPct || 100);
  if (!Number.isFinite(pct) || pct >= 100) return "100% Bill";
  return `${pct}/${100 - pct}`;
}

export function allocatePaisaProportionally(totalInr, weights) {
  const n = weights.length;
  if (n === 0) return [];
  const targetPaisa = Math.round(q2(totalInr) * 100);
  if (targetPaisa === 0) return new Array(n).fill(0);

  let ws = weights.map((w) => Math.max(Number(w || 0), 0));
  let wSum = ws.reduce((acc, w) => acc + w, 0);
  if (wSum <= 0) {
    ws = new Array(n).fill(1);
    wSum = n;
  }

  const floors = [];
  const remainders = [];
  for (let i = 0; i < n; i += 1) {
    const exact = (targetPaisa * ws[i]) / wSum;
    const fl = Math.floor(exact);
    floors.push(fl);
    remainders.push({ rem: exact - fl, idx: i });
  }
  const leftover = targetPaisa - floors.reduce((acc, p) => acc + p, 0);
  if (leftover !== 0) {
    remainders.sort((a, b) => (b.rem !== a.rem ? b.rem - a.rem : a.idx - b.idx));
    for (let s = 0; s < Math.abs(leftover); s += 1) {
      floors[remainders[s % n].idx] += leftover > 0 ? 1 : -1;
    }
  }
  return floors.map((p) => p / 100);
}

export function computeLoadPricingPreview(
  lines,
  { billSplitPct = 100, cashAddonInr = null, externalFreightInr = 0 } = {}
) {
  const pctRaw = Number(billSplitPct || 100);
  const effPct = Number.isFinite(pctRaw) && pctRaw >= 1 && pctRaw <= 100 ? Math.round(pctRaw) : 100;
  const cashOverride = cashAddonInr != null && Number(cashAddonInr) > 0 ? q2(cashAddonInr) : null;
  const effFreight = Math.max(q2(externalFreightInr || 0), 0);

  const bases = lines.map((ln) => {
    const qty = Math.max(Number(ln.quantity || 0), 0);
    const rate = Math.max(Number(ln.unit_rate_inr || 0), 0);
    const gstPct = Math.max(Number(ln.gst_pct || 0), 0);
    const taxable = q2(qty * rate);
    const gst = q2((taxable * gstPct) / 100);
    const billed = q2(taxable + gst);
    return { qty, taxable, gst, billed };
  });

  const taxables = bases.map((b) => b.taxable);
  const billeds = bases.map((b) => b.billed);

  let cashAddons;
  if (cashOverride != null) {
    const wSum = taxables.reduce((a, b) => a + b, 0);
    cashAddons = allocatePaisaProportionally(cashOverride, wSum > 0 ? taxables : billeds);
  } else if (effPct < 100) {
    cashAddons = taxables.map((tx) => q2((tx * (100 - effPct)) / effPct));
  } else {
    cashAddons = bases.map(() => 0);
  }

  const supplierTotals = billeds.map((b, i) => q2(b + cashAddons[i]));
  const freightShares =
    effFreight > 0 ? allocatePaisaProportionally(effFreight, supplierTotals) : bases.map(() => 0);

  const perLine = bases.map((b, i) => {
    const cash_addon_inr = cashAddons[i];
    const supplier_line_total_inr = supplierTotals[i];
    const external_freight_share_inr = freightShares[i];
    const final_total_inr = q2(supplier_line_total_inr + external_freight_share_inr);
    const final_unit_rate_inr = b.qty > 0 ? q2(final_total_inr / b.qty) : 0;
    return {
      taxable_inr: b.taxable,
      gst_inr: b.gst,
      billed_inr: b.billed,
      cash_addon_inr,
      supplier_line_total_inr,
      external_freight_share_inr,
      final_total_inr,
      final_unit_rate_inr,
    };
  });

  const sum = (key) => q2(perLine.reduce((acc, row) => acc + Number(row[key] || 0), 0));
  const hasSplit = Boolean(cashOverride != null || effPct < 100 || sum("cash_addon_inr") > 0);
  const hasFreight = effFreight > 0;
  return {
    perLine,
    totals: {
      taxable_total_inr: sum("taxable_inr"),
      gst_total_inr: sum("gst_inr"),
      billed_total_inr: sum("billed_inr"),
      cash_addon_total_inr: sum("cash_addon_inr"),
      supplier_bill_total_inr: sum("supplier_line_total_inr"),
      external_freight_total_inr: sum("external_freight_share_inr"),
      final_landed_total_inr: sum("final_total_inr"),
      has_split: hasSplit,
      has_freight: hasFreight,
      split_label: formatSplitBadge(effPct, cashOverride),
    },
  };
}

export function buildLoadPayloadExtras(loadModal) {
  if (!loadModal || loadModal.settlement_mode === "rate_pending") return {};
  const isOpening = loadModal.settlement_mode === "opening_balance";
  const isCashOverride = loadModal.split_mode === "cash_inr";
  const cashVal = isCashOverride && loadModal.cash_addon_inr !== "" ? Number(loadModal.cash_addon_inr || 0) : null;
  const pctVal = !isCashOverride ? Number(loadModal.bill_split_pct || 100) : 100;
  const frtAmt = Number(loadModal.external_freight_inr || 0);
  return {
    bill_split_pct: pctVal >= 1 && pctVal <= 100 ? Math.round(pctVal) : 100,
    cash_addon_inr: cashVal && cashVal > 0 ? cashVal : null,
    external_freight_inr: frtAmt > 0 ? frtAmt : null,
    freight_mode: frtAmt > 0 ? (isOpening ? "opening_only" : loadModal.freight_mode || "paid_now") : null,
    freight_payment_account_id:
      frtAmt > 0 && !isOpening && (loadModal.freight_mode || "paid_now") === "paid_now"
        ? loadModal.freight_payment_account_id || null
        : null,
  };
}

export function getDefaultLoadSplitFreight(accounts = []) {
  return {
    split_mode: "100",
    bill_split_pct: 100,
    cash_addon_inr: "",
    split_from_vendor_default: false,
    external_freight_inr: "",
    freight_mode: "paid_now",
    freight_payment_account_id: accounts.find((a) => a.code === "cash_galla")?.id || accounts[0]?.id || "",
  };
}
