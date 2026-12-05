import { useState } from "react";
import { ArrowDownLeft, ArrowUpRight, Building2, ChevronRight, Wallet } from "lucide-react";
import { formatINR } from "../../lib/format";
import ReceivablesPayablesPanel from "./ReceivablesPayablesPanel";

const CONFIRMED_AR_STAGES = new Set([
  "site_sizing_boq",
  "execution",
  "completed",
  "on_hold",
]);

function deriveFallbackReceivables(pnlRows) {
  const rows = Array.isArray(pnlRows) ? pnlRows : [];
  const confirmed = rows.filter((r) => {
    const ptype = String(r.project_type || "customer").toLowerCase();
    const status = String(r.status || "active").toLowerCase();
    const stage = String(r.pipeline_stage || "").toLowerCase();
    return (
      ptype === "customer" &&
      status !== "lost" &&
      CONFIRMED_AR_STAGES.has(stage) &&
      Number(r.balance_pending || 0) > 0
    );
  });
  const items = confirmed
    .map((r) => {
      const quoted = Number(r.quoted_total || 0);
      const itemsTotal = Number(r.items_total_inr || 0);
      const effTotal = Number(
        r.effective_order_total ?? (quoted > 0 ? quoted : itemsTotal)
      );
      const source =
        r.order_total_source ||
        (quoted > 0 ? "quoted" : itemsTotal > 0 ? "items_sum" : "unset");
      const receivedTotal = Number(
        r.total_revenue ?? r.received_total ?? r.paid_cache_inr ?? 0
      );
      return {
        project_id: r.project_id || r.id || "",
        project_code: r.project_code || "",
        customer_name: r.customer_name || "",
        area_landmark: r.area_landmark || r.site_area_landmark || null,
        aliases: Array.isArray(r.aliases) ? r.aliases : [],
        status: r.status || "active",
        pipeline_stage: r.pipeline_stage || "",
        payment_stage: r.payment_stage || "",
        promised_delivery_date: r.promised_delivery_date || null,
        is_delivery_overdue: Boolean(r.is_delivery_overdue),
        days_past_delivery: Number(r.days_past_delivery || 0),
        quoted_total: quoted,
        items_total_inr: itemsTotal,
        effective_order_total: effTotal,
        order_total_source: source,
        priced_items_count: Number(r.priced_items_count || 0),
        total_items_count: Number(r.total_items_count || 0),
        is_items_pricing_partial: Boolean(r.is_items_pricing_partial),
        received_total: receivedTotal,
        balance_pending: Number(r.balance_pending || 0),
      };
    })
    .sort((a, b) => b.balance_pending - a.balance_pending);
  const customers = new Set(
    items.map((r) => String(r.customer_name || "").trim().toLowerCase()).filter(Boolean)
  );
  return {
    total_receivable_inr: items.reduce(
      (sum, r) => sum + Number(r.balance_pending || 0),
      0
    ),
    order_count: items.length,
    customer_count: customers.size,
    overdue_count: items.filter((it) => it.is_delivery_overdue).length,
    items,
  };
}

export default function OwnerPulseTab({
  cashGalla,
  floats,
  banks,
  pnlRows,
  openLedgerForAccount,
  accountsReceivable = null,
  accountsPayable = null,
}) {
  const [activeArApTab, setActiveArApTab] = useState("receivables");
  const [arApSearch, setArApSearch] = useState("");

  function handleSelectArApTab(nextTab) {
    if (nextTab !== activeArApTab) {
      setActiveArApTab(nextTab);
      setArApSearch("");
    }
  }

  const arSummary = accountsReceivable || deriveFallbackReceivables(pnlRows);
  const arTotal = Number(arSummary.total_receivable_inr || 0);
  const arOrders = Number(arSummary.order_count || 0);
  const arCustomers = Number(arSummary.customer_count || 0);
  const arOverdue = Number(arSummary.overdue_count || 0);
  const isArActive = activeArApTab === "receivables";

  const apHasError = Boolean(accountsPayable?.error);
  const apZohoOff = accountsPayable && accountsPayable.zoho_enabled === false;
  const apTotal = Number(accountsPayable?.total_payable_inr || 0);
  const apBills = Number(accountsPayable?.open_bill_count || 0);
  const apVendors = Number(accountsPayable?.vendor_count || 0);
  const apOverdue = Number(accountsPayable?.overdue_bill_count || 0);
  const isApActive = activeArApTab === "payables";

  return (
    <div className="space-y-5">
      {/* Cash Galla + Supervisor Floats */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div className="bg-white rounded-lg border border-tfc-blush-border p-4 space-y-2 shadow-sm">
          <div className="flex items-center gap-2 text-xs font-bold uppercase text-tfc-oxblood">
            <Wallet className="w-4 h-4" />
            <span>Shop Cash Galla</span>
          </div>
          {cashGalla.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => openLedgerForAccount(c.display_name)}
              className="w-full min-h-[44px] text-left flex items-baseline justify-between rounded-lg px-2 py-1 hover:bg-tfc-blush/70 transition cursor-pointer"
              title={`View ${c.display_name} passbook`}
            >
              <span className="text-sm font-semibold text-stone-700 underline decoration-tfc-blush-border underline-offset-4">
                {c.display_name}
              </span>
              <span className="text-2xl font-bold text-stone-900 tabular-nums">
                {formatINR(c.cached_balance_inr)}
              </span>
            </button>
          ))}
        </div>

        <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-2 shadow-sm">
          <div className="text-xs font-bold uppercase text-stone-600">
            Supervisor Floats &amp; Wallets
          </div>
          <div className="grid grid-cols-2 gap-2">
            {floats.map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => openLedgerForAccount(f.display_name)}
                className="w-full min-h-[48px] text-left p-2.5 rounded-lg bg-stone-50 border border-stone-200 hover:border-tfc-oxblood/40 hover:bg-tfc-blush/50 transition cursor-pointer"
              >
                <div className="text-xs text-stone-600 truncate">
                  {f.display_name}
                </div>
                <div className="text-sm font-bold text-stone-900 tabular-nums">
                  {formatINR(f.cached_balance_inr)}
                </div>
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* 8 Banks & OD */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-3 shadow-sm">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-2 text-xs font-bold uppercase text-stone-600">
            <Building2 className="w-4 h-4" />
            <span>Bank, OD &amp; UPI Accounts</span>
          </div>
          <span className="text-[11px] font-medium text-stone-400">
            Tap account for passbook
          </span>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2.5">
          {banks.map((b) => (
            <button
              key={b.id}
              type="button"
              onClick={() => openLedgerForAccount(b.display_name)}
              className="w-full min-h-[52px] text-left p-3 rounded-lg bg-stone-50 border border-stone-200 hover:border-tfc-oxblood/40 hover:bg-tfc-blush/50 transition cursor-pointer"
            >
              <div className="text-xs font-medium text-stone-600 truncate">
                {b.display_name}
              </div>
              <div className="text-sm font-bold text-stone-900 mt-0.5 tabular-nums">
                {formatINR(b.cached_balance_inr)}
              </div>
            </button>
          ))}
        </div>
      </div>

      {/* Accounts Receivable & Accounts Payable Switcher Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <button
          type="button"
          aria-pressed={isArActive}
          onClick={() => handleSelectArApTab("receivables")}
          className={`w-full min-h-[96px] text-left rounded-lg border p-4 space-y-1.5 shadow-sm transition cursor-pointer ${
            isArActive
              ? "border-emerald-500 ring-2 ring-emerald-500/20 bg-emerald-50/40"
              : "bg-white border-emerald-200 hover:border-emerald-400 hover:bg-emerald-50/40"
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-bold uppercase text-emerald-800">
              <ArrowDownLeft className="w-4 h-4" />
              <span>Accounts Receivable</span>
            </div>
            {isArActive ? (
              <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-900 text-[10px] font-bold">
                Viewing
              </span>
            ) : (
              <span className="text-[11px] font-semibold text-emerald-700 inline-flex items-center gap-0.5">
                <span>Tap to view</span>
                <ChevronRight className="w-3.5 h-3.5 shrink-0" />
              </span>
            )}
          </div>
          <div className="text-xs text-stone-500">Customer Money Pending</div>
          <div className="text-2xl font-bold text-stone-900 tabular-nums">
            {formatINR(arTotal)}
          </div>
          <div className="flex items-center gap-2 flex-wrap text-xs text-stone-600 tabular-nums">
            <span>
              {arOrders > 0
                ? `${arOrders} confirmed order${arOrders === 1 ? "" : "s"} • ${arCustomers} customer${arCustomers === 1 ? "" : "s"}`
                : "All caught up"}
            </span>
            {arOverdue > 0 && (
              <span className="px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 text-[10px] font-bold">
                {arOverdue} past delivery
              </span>
            )}
          </div>
        </button>

        <button
          type="button"
          aria-pressed={isApActive}
          onClick={() => handleSelectArApTab("payables")}
          className={`w-full min-h-[96px] text-left rounded-lg border p-4 space-y-1.5 shadow-sm transition cursor-pointer ${
            isApActive
              ? "border-tfc-oxblood ring-2 ring-tfc-oxblood/15 bg-tfc-blush/60"
              : "bg-white border-tfc-blush-border hover:border-tfc-oxblood/50 hover:bg-tfc-blush/50"
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-bold uppercase text-tfc-terracotta">
              <ArrowUpRight className="w-4 h-4" />
              <span>Accounts Payable</span>
            </div>
            {isApActive ? (
              <span className="px-2 py-0.5 rounded-full bg-tfc-oxblood text-tfc-linen text-[10px] font-bold">
                Viewing
              </span>
            ) : (
              <span className="text-[11px] font-semibold text-tfc-oxblood inline-flex items-center gap-0.5">
                <span>Tap to view</span>
                <ChevronRight className="w-3.5 h-3.5 shrink-0" />
              </span>
            )}
          </div>
          <div className="text-xs text-stone-500">
            Vendors — Open Invoices
          </div>
          <div className="text-2xl font-bold text-stone-900 tabular-nums">
            {apHasError ? "—" : formatINR(apTotal)}
          </div>
          <div className="flex items-center gap-2 flex-wrap text-xs text-stone-600 tabular-nums">
            {apHasError ? (
              <span className="text-rose-700 font-medium">
                Unable to fetch open bills from Zoho
              </span>
            ) : apZohoOff ? (
              <span className="text-amber-800">
                Connect Zoho Books to view open bills
              </span>
            ) : apBills > 0 ? (
              <>
                <span>
                  {apBills} open bill{apBills === 1 ? "" : "s"} • {apVendors}{" "}
                  vendor{apVendors === 1 ? "" : "s"}
                </span>
                {apOverdue > 0 && (
                  <span className="px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 text-[10px] font-bold">
                    {apOverdue} overdue
                  </span>
                )}
              </>
            ) : (
              <span>No open vendor bills</span>
            )}
          </div>
        </button>
      </div>

      {/* Inline Receivables / Payables List */}
      <ReceivablesPayablesPanel
        activeTab={activeArApTab}
        search={arApSearch}
        onChangeSearch={setArApSearch}
        accountsReceivable={arSummary}
        accountsPayable={accountsPayable}
      />
    </div>
  );
}
