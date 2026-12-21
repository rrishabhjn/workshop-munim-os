import { useState } from "react";
import { ChevronDown, ChevronRight, Clock, Loader2, RefreshCw, Search, SlidersHorizontal, X } from "lucide-react";
import { formatDate, formatINR } from "../../lib/format";
import AttachmentButton from "../AttachmentButton";
import FurnitureLoader from "../FurnitureLoader";
import MediaPreviewModal from "../MediaPreviewModal";
import { getLedgerDatePresets } from "./ledgerDatePresets";

const ENTRY_TYPE_PILLS = [
  ["", "All"],
  ["customer_receipt", "Money In"],
  ["expense", "Expenses & Salary"],
  ["vendor_payment", "Vendor Payments"],
  ["float_transfer", "Transfers"],
  ["bill", "Bills"],
  ["invoice", "Invoices"],
  ["journal", "Journals (COGS / Stock)"],
];

const BADGE_MAP = {
  transfer: "🔄 Transfer",
  bill: "🧾 Bill",
  invoice: "📄 Invoice",
  journal: "📘 Journal",
  opening: "🏦 Opening",
};

function renderEntryBadge(tx) {
  if (tx.direction === "in") {
    return (
      <span className="inline-flex items-center gap-1.5">
        <span className="w-2 h-2 rounded-full bg-emerald-600 shrink-0" />
        <span>IN</span>
      </span>
    );
  }
  if (tx.direction === "out") {
    return (
      <span className="inline-flex items-center gap-1.5">
        <span className="w-2 h-2 rounded-full bg-rose-600 shrink-0" />
        <span>OUT</span>
      </span>
    );
  }
  return BADGE_MAP[tx.direction] || tx.entry_type;
}

const AMT_COLOR_MAP = {
  in: "text-emerald-700",
  out: "text-rose-700",
  transfer: "text-sky-700",
  bill: "text-tfc-terracotta",
  invoice: "text-indigo-700",
  journal: "text-stone-700",
  opening: "text-stone-600",
};

export default function MunimLedgerTab({
  ledgerSearch,
  setLedgerSearch,
  activeSearch = "",
  onSubmitSearch,
  onClearSearch,
  ledgerAccount,
  onSelectAccount,
  accounts,
  ledgerLoading,
  ledgerLoadingMore = false,
  onRefresh,
  onLoadMore,
  ledgerType,
  onSelectType,
  ledgerPreset = "current_fy",
  onSelectPreset,
  ledgerDateFrom = "",
  ledgerDateTo = "",
  onChangeDate,
  ledgerRows,
  ledgerMeta = null,
  ledgerPending = [],
  ledgerError,
  onOpenNeedsInfo,
  onAssignExpense,
}) {
  const [pendingExpanded, setPendingExpanded] = useState(true);
  const [previewMedia, setPreviewMedia] = useState(null);
  const [showFilters, setShowFilters] = useState(false);
  const datePresets = getLedgerDatePresets();
  const activeFilterCount =
    (ledgerAccount ? 1 : 0) +
    (ledgerType ? 1 : 0) +
    (ledgerPreset === "custom" ? 1 : 0);

  const totalIn =
    typeof ledgerMeta?.total_in_inr === "number"
      ? ledgerMeta.total_in_inr
      : ledgerRows
          .filter((r) => r.direction === "in")
          .reduce((sum, r) => sum + Number(r.amount_inr || 0), 0);
  const totalOut =
    typeof ledgerMeta?.total_out_inr === "number"
      ? ledgerMeta.total_out_inr
      : ledgerRows
          .filter((r) => r.direction === "out")
          .reduce((sum, r) => sum + Number(r.amount_inr || 0), 0);
  const totalMatched =
    typeof ledgerMeta?.total_matched === "number" && ledgerMeta.total_matched >= ledgerRows.length
      ? ledgerMeta.total_matched
      : ledgerRows.length;

  return (
    <div className="space-y-4">
      {/* Ledger Filter Bar */}
      <div className="bg-white rounded-lg border border-stone-200 p-3.5 space-y-2.5 shadow-sm">
        <form onSubmit={onSubmitSearch} className="flex items-center gap-2 flex-wrap sm:flex-nowrap">
          <div className="relative flex-1 min-w-[200px]">
            <Search className="w-4 h-4 text-stone-400 absolute left-3.5 top-3.5 pointer-events-none" />
            <input
              value={ledgerSearch}
              onChange={(e) => setLedgerSearch(e.target.value)}
              placeholder="Search Party / Worker / Note / Amount / Ref #..."
              className="w-full min-h-[44px] pl-10 pr-11 rounded-lg border border-stone-300 text-sm"
            />
            {ledgerSearch && (
              <button
                type="button"
                aria-label="Clear search"
                onClick={onClearSearch}
                className="absolute right-0.5 top-0 min-h-[44px] min-w-[44px] flex items-center justify-center text-stone-400 hover:text-stone-700"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>
          <button
            type="button"
            aria-expanded={showFilters}
            onClick={() => setShowFilters((v) => !v)}
            className={`sm:hidden min-h-[44px] px-3 rounded-lg border text-xs font-bold inline-flex items-center gap-1.5 tabular-nums transition ${
              showFilters || activeFilterCount > 0
                ? "bg-tfc-blush border-tfc-blush-border text-tfc-oxblood"
                : "bg-white border-stone-300 text-stone-700"
            }`}
          >
            <SlidersHorizontal className="w-3.5 h-3.5 shrink-0" />
            <span>
              Filters{activeFilterCount > 0 ? ` (${activeFilterCount})` : ""}
            </span>
          </button>
          <button
            type="button"
            disabled={ledgerLoading}
            onClick={onRefresh}
            className="min-h-[44px] px-3.5 rounded-lg border border-stone-300 bg-white text-xs font-semibold text-stone-700 flex items-center justify-center gap-1.5 disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${ledgerLoading ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
        </form>

        {/* Date Preset Pills (Single Horizontal Rail on Mobile) */}
        <div className="flex items-center gap-1.5 flex-nowrap sm:flex-wrap overflow-x-auto no-scrollbar pb-0.5">
          {datePresets.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => onSelectPreset?.(p.id)}
              className={`min-h-[40px] px-3 rounded-full text-xs font-semibold whitespace-nowrap shrink-0 transition ${
                ledgerPreset === p.id
                  ? "bg-tfc-espresso text-tfc-linen shadow-sm"
                  : "bg-stone-100 text-stone-700 hover:bg-stone-200"
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>

        {/* Collapsible Secondary Filters on Mobile, Always Open on Desktop */}
        <div
          className={`${
            showFilters || ledgerPreset === "custom" ? "block" : "hidden sm:block"
          } space-y-2.5 pt-2 border-t border-stone-100`}
        >
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Filter by account"
              value={ledgerAccount}
              onChange={(e) => onSelectAccount(e.target.value)}
              className="min-h-[42px] px-3 rounded-lg border border-stone-300 text-xs sm:text-sm bg-white"
            >
              <option value="">All Accounts</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.display_name}>
                  {a.display_name}
                </option>
              ))}
            </select>

            {ledgerPreset === "custom" && (
              <>
                <label className="flex items-center gap-1.5 text-xs font-semibold text-stone-600">
                  <span>From</span>
                  <input
                    type="date"
                    aria-label="Date from"
                    value={ledgerDateFrom}
                    onChange={(e) => onChangeDate?.("from", e.target.value)}
                    className="min-h-[42px] px-3 rounded-lg border border-stone-300 text-xs bg-white text-stone-900 tabular-nums"
                  />
                </label>
                <label className="flex items-center gap-1.5 text-xs font-semibold text-stone-600">
                  <span>To</span>
                  <input
                    type="date"
                    aria-label="Date to"
                    value={ledgerDateTo}
                    onChange={(e) => onChangeDate?.("to", e.target.value)}
                    className="min-h-[42px] px-3 rounded-lg border border-stone-300 text-xs bg-white text-stone-900 tabular-nums"
                  />
                </label>
              </>
            )}
          </div>

          {/* Entry Type Filter Pills */}
          <div className="flex items-center gap-1.5 flex-wrap">
            {ENTRY_TYPE_PILLS.map(([val, label]) => (
              <button
                key={label}
                type="button"
                onClick={() => onSelectType(val)}
                className={`min-h-[40px] px-3 rounded-full text-xs font-semibold transition ${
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
      </div>

      {/* Summary Strip */}
      <div className="flex items-center justify-between gap-2 flex-wrap px-4 py-3 rounded-lg bg-tfc-blush/70 border border-tfc-blush-border text-xs tabular-nums">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="font-semibold text-stone-700">
            Showing <b>{ledgerRows.length}</b>
            {totalMatched > ledgerRows.length ? (
              <>
                {" "}
                of <b>{totalMatched}</b>
              </>
            ) : null}{" "}
            entries
            {ledgerAccount ? ` • ${ledgerAccount}` : ""}
          </span>
          {activeSearch && (
            <span className="px-2 py-0.5 rounded-full bg-white border border-tfc-blush-border text-tfc-oxblood font-semibold">
              Search: &ldquo;{activeSearch}&rdquo;
            </span>
          )}
          {ledgerLoading && ledgerRows.length > 0 && (
            <span className="text-stone-500 font-medium inline-flex items-center gap-1">
              <Loader2 className="w-3 h-3 animate-spin" />
              Updating...
            </span>
          )}
          {ledgerMeta?.has_more_zoho && (
            <span className="text-[11px] text-amber-900 font-medium">
              (Older Zoho pages exist — narrow date range for complete totals)
            </span>
          )}
        </div>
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
        <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">
          {ledgerError}
        </div>
      )}

      {/* Pending Confirmation (Needs Info — Excluded from Zoho Totals) */}
      {ledgerPending.length > 0 && (
        <div className="rounded-lg border border-amber-300 bg-amber-50/80 p-3.5 space-y-2.5">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <button
              type="button"
              onClick={() => setPendingExpanded((v) => !v)}
              className="min-h-[44px] flex items-center gap-1.5 text-xs font-bold text-amber-950 text-left tabular-nums"
            >
              {pendingExpanded ? (
                <ChevronDown className="w-4 h-4 shrink-0" />
              ) : (
                <ChevronRight className="w-4 h-4 shrink-0" />
              )}
              <Clock className="w-4 h-4 shrink-0 text-amber-700" />
              <span>
                Pending Confirmation · Not yet in Zoho ({ledgerPending.length})
              </span>
            </button>
            {onOpenNeedsInfo && (
              <button
                type="button"
                onClick={onOpenNeedsInfo}
                className="min-h-[44px] px-3.5 rounded-lg bg-amber-900 hover:bg-amber-950 text-white text-xs font-bold transition"
              >
                Open Needs Info
              </button>
            )}
          </div>
          {pendingExpanded && (
            <div className="space-y-1.5">
              {ledgerPending.map((p) => (
                <div
                  key={p.goal_id || p.id}
                  className="p-2.5 rounded-lg bg-white border border-amber-200 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-2 flex-wrap">
                      {p.date && (
                        <span className="text-stone-500 font-semibold tabular-nums">
                          {formatDate(p.date)}
                        </span>
                      )}
                      <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-950 font-bold text-[11px]">
                        {p.status === "awaiting_confirmation"
                          ? "Awaiting Confirmation"
                          : "Needs Info"}
                      </span>
                      {p.category_or_offset && (
                        <span className="text-stone-600 font-medium">
                          {p.category_or_offset}
                        </span>
                      )}
                    </div>
                    <div className="font-bold text-stone-900 truncate">
                      {p.party_name || p.summary_title || "Pending Entry"}
                    </div>
                    {(p.description || p.account_name) && (
                      <div className="text-stone-600 break-words">
                        {[p.account_name ? `Account: ${p.account_name}` : "", p.description]
                          .filter(Boolean)
                          .join(" • ")}
                      </div>
                    )}
                  </div>
                  <div className="flex sm:flex-col items-center sm:items-end justify-between gap-2 shrink-0 tabular-nums">
                    <div className="text-sm font-bold text-amber-950">
                      {Number(p.amount_inr || 0) > 0 ? formatINR(p.amount_inr) : "Amount TBD"}
                    </div>
                    <AttachmentButton
                      paths={p.attachment_paths}
                      title={p.party_name || p.summary_title || "Pending Entry"}
                      subtitle={p.date || ""}
                      onPreview={setPreviewMedia}
                      compact
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Transaction Passbook Rows */}
      <div className="bg-white rounded-lg border border-stone-200 shadow-sm overflow-hidden">
        {ledgerLoading && ledgerRows.length === 0 ? (
          <div className="p-6">
            <FurnitureLoader variant="inline" label="Loading Zoho passbook entries" />
          </div>
        ) : ledgerRows.length === 0 ? (
          <p className="text-xs text-stone-500 py-6 text-center">
            No ledger entries match the current filters.
          </p>
        ) : (
          <div
            className={`divide-y divide-stone-100 ${
              ledgerLoading && ledgerRows.length > 0
                ? "opacity-60 transition-opacity"
                : ""
            }`}
          >
            {ledgerRows.map((tx, idx) => {
              const showSign = tx.direction === "in" ? "+" : tx.direction === "out" ? "-" : "";
              return (
                <div
                  key={`${tx.entry_type}-${tx.id}-${tx.account_name || ""}-${tx.reference_number || ""}-${idx}`}
                  className="px-3.5 py-2.5 hover:bg-stone-50/70 flex flex-col sm:flex-row sm:items-center justify-between gap-1.5 text-xs transition"
                >
                  <div className="space-y-0.5 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-semibold text-stone-500 tabular-nums">
                        {formatDate(tx.date)}
                      </span>
                      <span className="px-2 py-0.5 rounded-full bg-stone-50 border border-stone-200 font-bold text-[11px] inline-flex items-center">
                        {renderEntryBadge(tx)}
                      </span>
                      <span className="text-stone-600 font-medium">
                        {tx.category_or_offset}
                      </span>
                      {tx.entry_type === "expense" && tx.customer_name && (
                        <span className="px-2 py-0.5 rounded-full bg-tfc-blush text-tfc-oxblood font-semibold text-[11px]">
                          Customer: {tx.customer_name}
                        </span>
                      )}
                      {tx.site_badge?.label && (
                        <span
                          className={`px-2 py-0.5 rounded-full font-semibold text-[11px] ${
                            tx.site_badge.status === "direct_tagged" || tx.site_badge.status === "assigned"
                              ? "bg-emerald-100 text-emerald-900"
                              : tx.site_badge.status === "pool"
                              ? "bg-sky-100 text-sky-900"
                              : tx.site_badge.status === "unassigned"
                              ? "bg-amber-100 text-amber-950"
                              : tx.site_badge.status === "inventory_managed" || tx.site_badge.status === "inventory_vendor"
                              ? "bg-stone-100 text-stone-700"
                              : "bg-stone-100 text-stone-500"
                          }`}
                        >
                          {tx.site_badge.label}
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
                    {(tx.account_name || tx.reference_number) && (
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
                    )}
                  </div>
                  <div className="flex sm:flex-col items-center sm:items-end justify-between gap-1.5 shrink-0 tabular-nums">
                    <div
                      className={`text-sm sm:text-base font-bold ${
                        AMT_COLOR_MAP[tx.direction] || "text-stone-900"
                      }`}
                    >
                      {showSign}
                      {formatINR(tx.amount_inr)}
                    </div>
                    <AttachmentButton
                      paths={tx.attachment_paths}
                      title={tx.party_name || tx.category_or_offset || "Ledger Document"}
                      subtitle={[tx.date, tx.doc_number ? `#${tx.doc_number}` : ""]
                        .filter(Boolean)
                        .join(" · ")}
                      onPreview={setPreviewMedia}
                      compact
                    />
                    {tx.site_badge?.can_assign && onAssignExpense && (
                      <button
                        type="button"
                        onClick={() => onAssignExpense(tx)}
                        className="min-h-[36px] px-2.5 rounded-lg border border-tfc-blush-border bg-tfc-blush/60 hover:bg-tfc-blush text-tfc-oxblood font-bold text-[11px] transition"
                      >
                        Assign
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {ledgerMeta?.truncated && onLoadMore && (
          <div className="p-3 border-t border-stone-100 flex justify-center bg-stone-50/50">
            <button
              type="button"
              disabled={ledgerLoadingMore || ledgerLoading}
              onClick={onLoadMore}
              className="min-h-[44px] px-5 rounded-lg border border-stone-300 bg-white hover:bg-stone-100 text-xs font-bold text-stone-800 flex items-center gap-2 tabular-nums disabled:opacity-60"
            >
              {ledgerLoadingMore && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>
                {ledgerLoadingMore
                  ? "Loading more..."
                  : `Load more entries (${ledgerRows.length} of ${totalMatched})`}
              </span>
            </button>
          </div>
        )}
      </div>

      <MediaPreviewModal
        preview={previewMedia}
        onClose={() => setPreviewMedia(null)}
      />
    </div>
  );
}
