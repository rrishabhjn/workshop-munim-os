import { ArrowDownLeft, ArrowUpRight, Building2, Wallet } from "lucide-react";
import { formatINR } from "../../lib/format";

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
  const customers = new Set(
    confirmed.map((r) => String(r.customer_name || "").trim().toLowerCase()).filter(Boolean)
  );
  return {
    total_receivable_inr: confirmed.reduce(
      (sum, r) => sum + Number(r.balance_pending || 0),
      0
    ),
    order_count: confirmed.length,
    customer_count: customers.size,
    overdue_count: 0,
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
  onOpenArApDrawer = null,
}) {
  const arSummary = accountsReceivable || deriveFallbackReceivables(pnlRows);
  const arTotal = Number(arSummary.total_receivable_inr || 0);
  const arOrders = Number(arSummary.order_count || 0);
  const arCustomers = Number(arSummary.customer_count || 0);
  const arOverdue = Number(arSummary.overdue_count || 0);

  const apHasError = Boolean(accountsPayable?.error);
  const apZohoOff = accountsPayable && accountsPayable.zoho_enabled === false;
  const apTotal = Number(accountsPayable?.total_payable_inr || 0);
  const apBills = Number(accountsPayable?.open_bill_count || 0);
  const apVendors = Number(accountsPayable?.vendor_count || 0);
  const apOverdue = Number(accountsPayable?.overdue_bill_count || 0);

  return (
    <div className="space-y-5">
      {/* Cash Galla + Supervisor Floats */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div className="bg-white rounded-2xl border border-tfc-blush-border p-4 space-y-2 shadow-sm">
          <div className="flex items-center gap-2 text-xs font-bold uppercase text-tfc-oxblood">
            <Wallet className="w-4 h-4" />
            <span>Shop Cash Galla</span>
          </div>
          {cashGalla.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => openLedgerForAccount(c.display_name)}
              className="w-full min-h-[44px] text-left flex items-baseline justify-between rounded-xl px-2 py-1 hover:bg-tfc-blush/70 transition cursor-pointer"
              title={`View ${c.display_name} passbook`}
            >
              <span className="text-sm font-semibold text-stone-700 underline decoration-tfc-blush-border underline-offset-4">
                {c.display_name}
              </span>
              <span className="text-2xl font-extrabold text-stone-900">
                {formatINR(c.cached_balance_inr)}
              </span>
            </button>
          ))}
        </div>

        <div className="bg-white rounded-2xl border border-stone-200 p-4 space-y-2 shadow-sm">
          <div className="text-xs font-bold uppercase text-stone-600">
            Supervisor Floats &amp; Wallets
          </div>
          <div className="grid grid-cols-2 gap-2">
            {floats.map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => openLedgerForAccount(f.display_name)}
                className="w-full min-h-[48px] text-left p-2.5 rounded-xl bg-stone-50 border border-stone-200 hover:border-tfc-oxblood/40 hover:bg-tfc-blush/50 transition cursor-pointer"
              >
                <div className="text-xs text-stone-600 truncate">
                  {f.display_name}
                </div>
                <div className="text-sm font-bold text-stone-900">
                  {formatINR(f.cached_balance_inr)}
                </div>
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* 8 Banks & OD */}
      <div className="bg-white rounded-2xl border border-stone-200 p-4 space-y-3 shadow-sm">
        <div className="flex items-center gap-2 text-xs font-bold uppercase text-stone-600">
          <Building2 className="w-4 h-4" />
          <span>Bank, OD &amp; UPI Accounts (Tap any account for Passbook)</span>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2.5">
          {banks.map((b) => (
            <button
              key={b.id}
              type="button"
              onClick={() => openLedgerForAccount(b.display_name)}
              className="w-full min-h-[52px] text-left p-3 rounded-xl bg-stone-50 border border-stone-200 hover:border-tfc-oxblood/40 hover:bg-tfc-blush/50 transition cursor-pointer"
            >
              <div className="text-xs font-medium text-stone-600 truncate">
                {b.display_name}
              </div>
              <div className="text-sm font-bold text-stone-900 mt-0.5">
                {formatINR(b.cached_balance_inr)}
              </div>
            </button>
          ))}
        </div>
      </div>

      {/* Accounts Receivable & Accounts Payable */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <button
          type="button"
          onClick={() => onOpenArApDrawer?.("receivables")}
          className="w-full min-h-[96px] text-left bg-white rounded-2xl border border-emerald-200 hover:border-emerald-400 hover:bg-emerald-50/40 p-4 space-y-1.5 shadow-sm transition cursor-pointer"
        >
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-bold uppercase text-emerald-800">
              <ArrowDownLeft className="w-4 h-4" />
              <span>Accounts Receivable</span>
            </div>
            <span className="text-[11px] font-semibold text-emerald-700">
              Tap to view list →
            </span>
          </div>
          <div className="text-xs text-stone-500">Customer Money Pending</div>
          <div className="text-2xl font-extrabold text-stone-900">
            {formatINR(arTotal)}
          </div>
          <div className="flex items-center gap-2 flex-wrap text-xs text-stone-600">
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
          onClick={() => onOpenArApDrawer?.("payables")}
          className="w-full min-h-[96px] text-left bg-white rounded-2xl border border-tfc-blush-border hover:border-tfc-oxblood/50 hover:bg-tfc-blush/50 p-4 space-y-1.5 shadow-sm transition cursor-pointer"
        >
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-bold uppercase text-tfc-terracotta">
              <ArrowUpRight className="w-4 h-4" />
              <span>Accounts Payable</span>
            </div>
            <span className="text-[11px] font-semibold text-tfc-oxblood">
              Tap to view list →
            </span>
          </div>
          <div className="text-xs text-stone-500">
            Vendors — Open Invoices
          </div>
          <div className="text-2xl font-extrabold text-stone-900">
            {apHasError ? "—" : formatINR(apTotal)}
          </div>
          <div className="flex items-center gap-2 flex-wrap text-xs text-stone-600">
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

      {/* Order Receivables & P&L */}
      <div className="bg-white rounded-2xl border border-stone-200 p-4 space-y-3 shadow-sm">
        <h3 className="text-xs font-bold uppercase tracking-wider text-stone-600">
          Customer Debtors &amp; Order P&amp;L ({pnlRows.length})
        </h3>
        {pnlRows.length === 0 ? (
          <p className="text-xs text-stone-500">
            No active customer orders yet.
          </p>
        ) : (
          <div className="space-y-2">
            {pnlRows.map((r) => {
              const effTotal = Number(
                r.effective_order_total ??
                  (Number(r.quoted_total || 0) > 0
                    ? r.quoted_total
                    : r.items_total_inr || 0)
              );
              const totalSource =
                r.order_total_source ||
                (Number(r.quoted_total || 0) > 0
                  ? "quoted"
                  : Number(r.items_total_inr || 0) > 0
                  ? "items_sum"
                  : "unset");
              const receivedAmt = r.total_revenue ?? r.received_total ?? 0;
              const costAmt = r.total_cost ?? r.cost_total ?? 0;
              return (
                <div
                  key={r.project_id || r.id}
                  className="p-3 rounded-xl bg-stone-50 border border-stone-200 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
                >
                  <div>
                    <span className="font-mono font-bold text-tfc-oxblood">
                      #{r.project_code}
                    </span>{" "}
                    <b className="text-sm text-stone-900">{r.customer_name}</b>
                    {totalSource === "items_sum" && (
                      <span className="ml-2 text-[10px] font-bold px-1.5 py-0.5 rounded bg-amber-100 text-amber-900">
                        {r.is_items_pricing_partial
                          ? `Items ${r.priced_items_count}/${r.total_items_count}`
                          : "Items Est."}
                      </span>
                    )}
                    <div className="text-stone-500">
                      {totalSource === "items_sum" ? "From Items" : "Quoted"}:{" "}
                      {formatINR(effTotal)} • Received:{" "}
                      {formatINR(receivedAmt)} • Cost: {formatINR(costAmt)}
                    </div>
                  </div>
                  <div className="text-right">
                    <div className="font-bold text-tfc-oxblood">
                      Balance Due: {formatINR(r.balance_pending)}
                    </div>
                    <div className="text-stone-500">
                      Net: {formatINR(r.net_profit ?? 0)}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
