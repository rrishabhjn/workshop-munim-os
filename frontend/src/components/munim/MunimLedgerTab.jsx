import { RefreshCw, Search } from "lucide-react";
import { formatDate, formatINR } from "../../lib/format";

export default function MunimLedgerTab({
  ledgerSearch,
  setLedgerSearch,
  setLedgerAppliedSearch,
  ledgerAccount,
  setLedgerAccount,
  accounts,
  ledgerLoading,
  loadLedger,
  ledgerType,
  setLedgerType,
  ledgerRows,
  ledgerError,
}) {
  const totalIn = ledgerRows
    .filter((r) => r.direction === "in")
    .reduce((sum, r) => sum + Number(r.amount_inr || 0), 0);
  const totalOut = ledgerRows
    .filter((r) => r.direction === "out")
    .reduce((sum, r) => sum + Number(r.amount_inr || 0), 0);

  return (
    <div className="space-y-4">
      {/* Ledger Filter Bar */}
      <div className="bg-white rounded-2xl border border-stone-200 p-4 space-y-3 shadow-sm">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            setLedgerAppliedSearch(ledgerSearch.trim());
          }}
          className="flex flex-col sm:flex-row gap-2"
        >
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-stone-400 absolute left-3.5 top-3.5" />
            <input
              value={ledgerSearch}
              onChange={(e) => {
                const v = e.target.value;
                setLedgerSearch(v);
                if (!v.trim()) setLedgerAppliedSearch("");
              }}
              placeholder="Search Party / Worker / Note / Ref #..."
              className="w-full min-h-[44px] pl-10 pr-3 rounded-xl border border-stone-300 text-sm"
            />
          </div>
          <select
            value={ledgerAccount}
            onChange={(e) => setLedgerAccount(e.target.value)}
            className="min-h-[44px] px-3 rounded-xl border border-stone-300 text-sm bg-white"
          >
            <option value="">All Accounts</option>
            {accounts.map((a) => (
              <option key={a.id} value={a.display_name}>
                {a.display_name}
              </option>
            ))}
          </select>
          <button
            type="submit"
            className="min-h-[44px] px-4 rounded-xl bg-stone-900 text-white text-xs font-bold"
          >
            Filter
          </button>
          <button
            type="button"
            disabled={ledgerLoading}
            onClick={() => loadLedger({ force: true })}
            className="min-h-[44px] px-3.5 rounded-xl border border-stone-300 bg-white text-xs font-semibold text-stone-700 flex items-center justify-center gap-1.5"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${ledgerLoading ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
        </form>

        {/* Entry Type Filter Pills */}
        <div className="flex items-center gap-1.5 flex-wrap">
          {[
            ["", "All"],
            ["customer_receipt", "Money In"],
            ["expense", "Expenses & Salary"],
            ["vendor_payment", "Vendor Payments"],
            ["float_transfer", "Transfers"],
            ["bill", "Bills"],
          ].map(([val, label]) => (
            <button
              key={label}
              type="button"
              onClick={() => setLedgerType(val)}
              className={`min-h-[44px] px-3.5 rounded-full text-xs font-semibold ${
                ledgerType === val
                  ? "bg-tfc-oxblood text-tfc-linen"
                  : "bg-stone-100 text-stone-700 hover:bg-stone-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Summary Strip */}
      <div className="flex items-center justify-between gap-2 flex-wrap px-4 py-3 rounded-2xl bg-tfc-blush/70 border border-tfc-blush-border text-xs">
        <span className="font-semibold text-stone-700">
          Showing <b>{ledgerRows.length}</b> entries
          {ledgerAccount ? ` • ${ledgerAccount}` : ""}
        </span>
        <div className="flex items-center gap-4">
          <span className="font-bold text-emerald-800">
            Total In: {formatINR(totalIn)}
          </span>
          <span className="font-bold text-rose-800">
            Total Out: {formatINR(totalOut)}
          </span>
        </div>
      </div>

      {ledgerError && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800">
          {ledgerError}
        </div>
      )}

      {/* Transaction List */}
      <div className="bg-white rounded-2xl border border-stone-200 p-4 space-y-2 shadow-sm">
        {ledgerLoading && ledgerRows.length === 0 ? (
          <p className="text-xs text-stone-500 py-4 text-center">
            Loading Zoho passbook entries...
          </p>
        ) : ledgerRows.length === 0 ? (
          <p className="text-xs text-stone-500 py-4 text-center">
            No ledger entries match the current filters.
          </p>
        ) : (
          ledgerRows.map((tx) => {
            const badgeMap = {
              in: "🟢 IN",
              out: "🔴 OUT",
              transfer: "🔄 Transfer",
              bill: "🧾 Bill",
            };
            const amtColorMap = {
              in: "text-emerald-700",
              out: "text-rose-700",
              transfer: "text-sky-700",
              bill: "text-tfc-terracotta",
            };
            return (
              <div
                key={`${tx.entry_type}-${tx.id}-${tx.reference_number}`}
                className="p-3 rounded-xl bg-stone-50 border border-stone-200 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
              >
                <div className="space-y-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-semibold text-stone-500">
                      {formatDate(tx.date)}
                    </span>
                    <span className="px-2 py-0.5 rounded-full bg-white border border-stone-200 font-bold text-[11px]">
                      {badgeMap[tx.direction] || tx.entry_type}
                    </span>
                    <span className="text-stone-600 font-medium">
                      {tx.category_or_offset}
                    </span>
                    {tx.entry_type === "expense" && tx.customer_name && (
                      <span className="px-2 py-0.5 rounded-full bg-tfc-blush text-tfc-oxblood font-semibold text-[11px]">
                        Customer: {tx.customer_name}
                      </span>
                    )}
                  </div>
                  <div className="text-sm font-bold text-stone-900 truncate">
                    {tx.party_name || tx.category_or_offset || "Workshop Entry"}
                  </div>
                  {tx.description && (
                    <div className="text-stone-600 break-words">
                      {tx.description}
                    </div>
                  )}
                  <div className="flex items-center gap-3 text-[11px] text-stone-500 flex-wrap">
                    {tx.account_name && (
                      <span>
                        Account: <b>{tx.account_name}</b>
                      </span>
                    )}
                    {tx.reference_number && (
                      <span className="font-mono">{tx.reference_number}</span>
                    )}
                  </div>
                </div>
                <div
                  className={`text-base font-extrabold shrink-0 sm:text-right ${
                    amtColorMap[tx.direction] || "text-stone-900"
                  }`}
                >
                  {tx.direction === "in" ? "+" : tx.direction === "out" ? "-" : ""}
                  {formatINR(tx.amount_inr)}
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
