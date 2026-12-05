import { Building2, Wallet } from "lucide-react";
import { formatINR } from "../../lib/format";

export default function OwnerPulseTab({
  cashGalla,
  floats,
  banks,
  pnlRows,
  openLedgerForAccount,
}) {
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
            {pnlRows.map((r) => (
              <div
                key={r.project_id}
                className="p-3 rounded-xl bg-stone-50 border border-stone-200 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
              >
                <div>
                  <span className="font-mono font-bold text-tfc-oxblood">
                    #{r.project_code}
                  </span>{" "}
                  <b className="text-sm text-stone-900">{r.customer_name}</b>
                  <div className="text-stone-500">
                    Quoted: {formatINR(r.quoted_total)} • Received:{" "}
                    {formatINR(r.total_revenue)} • Cost:{" "}
                    {formatINR(r.total_cost)}
                  </div>
                </div>
                <div className="text-right">
                  <div className="font-bold text-tfc-oxblood">
                    Balance Due: {formatINR(r.balance_pending)}
                  </div>
                  <div className="text-stone-500">
                    Net: {formatINR(r.net_profit)}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
