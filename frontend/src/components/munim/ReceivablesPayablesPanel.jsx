import { useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Search, X } from "lucide-react";
import { formatDate, formatINR } from "../../lib/format";
import { matchesSearchQuery } from "../../lib/search";
import AttachmentButton from "../AttachmentButton";
import MediaPreviewModal from "../MediaPreviewModal";

const PIPELINE_LABELS = {
  site_sizing_boq: "Site Sizing / BOQ",
  execution: "Execution",
  completed: "Completed",
  on_hold: "On Hold",
};

const PAYMENT_LABELS = {
  advance_pending: "Advance Pending",
  advance_in: "Advance In",
  partial_paid: "Partial / Pre-Dispatch",
  payment_complete: "Payment Complete",
};

const BILL_STATUS_BADGES = {
  overdue: {
    cls: "bg-rose-100 text-rose-800 border border-rose-200",
    label: (b) =>
      b.days_overdue > 0 ? `Overdue · ${b.days_overdue}d` : "Overdue",
  },
  partially_paid: {
    cls: "bg-amber-100 text-amber-900 border border-amber-200",
    label: () => "Partially Paid",
  },
  open: {
    cls: "bg-stone-100 text-stone-700 border border-stone-200",
    label: () => "Open",
  },
};

export default function ReceivablesPayablesPanel({
  activeTab = "receivables",
  search = "",
  onChangeSearch,
  accountsReceivable = null,
  accountsPayable = null,
}) {
  const [arSort, setArSort] = useState("amount_desc");
  const [apSort, setApSort] = useState("amount_desc");
  const [apViewMode, setApViewMode] = useState("vendors");
  const [expandedVendors, setExpandedVendors] = useState({});
  const [previewMedia, setPreviewMedia] = useState(null);

  const arItems = useMemo(
    () =>
      Array.isArray(accountsReceivable?.items) ? accountsReceivable.items : [],
    [accountsReceivable]
  );
  const apVendors = useMemo(
    () =>
      Array.isArray(accountsPayable?.vendors) ? accountsPayable.vendors : [],
    [accountsPayable]
  );
  const apBills = useMemo(
    () => (Array.isArray(accountsPayable?.bills) ? accountsPayable.bills : []),
    [accountsPayable]
  );

  const filteredArItems = useMemo(() => {
    const q = search.trim();
    const list = arItems.filter((it) =>
      matchesSearchQuery(q, [
        it.customer_name,
        it.project_code,
        it.area_landmark,
        it.aliases,
        it.pipeline_stage,
        PIPELINE_LABELS[it.pipeline_stage] || "",
        it.payment_stage,
        PAYMENT_LABELS[it.payment_stage] || "",
        it.balance_pending,
      ])
    );
    const copy = [...list];
    copy.sort((a, b) => {
      if (arSort === "amount_asc") {
        return (
          Number(a.balance_pending || 0) - Number(b.balance_pending || 0) ||
          (a.customer_name || "").localeCompare(b.customer_name || "")
        );
      }
      if (arSort === "customer_asc") {
        return (
          (a.customer_name || "").localeCompare(b.customer_name || "") ||
          Number(b.balance_pending || 0) - Number(a.balance_pending || 0)
        );
      }
      if (arSort === "delivery_asc") {
        const da = a.promised_delivery_date || "9999-99-99";
        const db = b.promised_delivery_date || "9999-99-99";
        return (
          da.localeCompare(db) ||
          Number(b.balance_pending || 0) - Number(a.balance_pending || 0)
        );
      }
      return (
        Number(b.balance_pending || 0) - Number(a.balance_pending || 0) ||
        (a.customer_name || "").localeCompare(b.customer_name || "")
      );
    });
    return copy;
  }, [arItems, search, arSort]);

  const filteredApVendors = useMemo(() => {
    const q = search.trim();
    const mapped = [];
    for (const v of apVendors) {
      const bills = Array.isArray(v.bills) ? v.bills : [];
      if (!q) {
        mapped.push({
          ...v,
          displayBills: bills,
          displayPayable: Number(v.total_payable_inr || 0),
          displayBillCount: Number(v.open_bill_count ?? bills.length),
          displayOverdueCount: Number(v.overdue_bill_count || 0),
          autoExpand: false,
        });
        continue;
      }
      const vendorMatched = matchesSearchQuery(q, [
        v.vendor_name,
        v.specialty,
        v.vendor_kind,
        v.aliases,
        v.total_payable_inr,
      ]);
      const matchedBills = bills.filter((b) =>
        matchesSearchQuery(q, [
          b.bill_number,
          b.vendor_name,
          b.notes,
          b.reference_number,
          b.date,
          b.due_date,
          b.balance_inr,
        ])
      );
      if (vendorMatched) {
        mapped.push({
          ...v,
          displayBills: bills,
          displayPayable: Number(v.total_payable_inr || 0),
          displayBillCount: Number(v.open_bill_count ?? bills.length),
          displayOverdueCount: Number(v.overdue_bill_count || 0),
          autoExpand: false,
        });
      } else if (matchedBills.length > 0) {
        const subPayable = matchedBills.reduce(
          (sum, b) => sum + Number(b.balance_inr || 0),
          0
        );
        const subOverdue = matchedBills.filter((b) => b.is_overdue).length;
        mapped.push({
          ...v,
          displayBills: matchedBills,
          displayPayable: Math.round(subPayable * 100) / 100,
          displayBillCount: matchedBills.length,
          displayOverdueCount: subOverdue,
          autoExpand: true,
        });
      }
    }
    mapped.sort((a, b) => {
      if (apSort === "amount_asc") {
        return (
          a.displayPayable - b.displayPayable ||
          (a.vendor_name || "").localeCompare(b.vendor_name || "")
        );
      }
      if (apSort === "vendor_asc") {
        return (
          (a.vendor_name || "").localeCompare(b.vendor_name || "") ||
          b.displayPayable - a.displayPayable
        );
      }
      if (apSort === "bills_desc") {
        return (
          b.displayBillCount - a.displayBillCount ||
          b.displayPayable - a.displayPayable
        );
      }
      return (
        b.displayPayable - a.displayPayable ||
        (a.vendor_name || "").localeCompare(b.vendor_name || "")
      );
    });
    return mapped;
  }, [apVendors, search, apSort]);

  const filteredApBills = useMemo(() => {
    const q = search.trim();
    const list = apBills.filter((b) =>
      matchesSearchQuery(q, [
        b.vendor_name,
        b.bill_number,
        b.notes,
        b.reference_number,
        b.specialty,
        b.date,
        b.due_date,
        b.balance_inr,
      ])
    );
    const copy = [...list];
    copy.sort((a, b) => {
      if (apSort === "amount_asc") {
        return (
          Number(a.balance_inr || 0) - Number(b.balance_inr || 0) ||
          (a.date || "9999-99-99").localeCompare(b.date || "9999-99-99")
        );
      }
      if (apSort === "vendor_asc") {
        return (
          (a.vendor_name || "").localeCompare(b.vendor_name || "") ||
          Number(b.balance_inr || 0) - Number(a.balance_inr || 0)
        );
      }
      if (apSort === "oldest_overdue") {
        if (Boolean(a.is_overdue) !== Boolean(b.is_overdue)) {
          return a.is_overdue ? -1 : 1;
        }
        const da = a.due_date || "9999-99-99";
        const db = b.due_date || "9999-99-99";
        if (da !== db) return da.localeCompare(db);
        const ba = a.date || "9999-99-99";
        const bb = b.date || "9999-99-99";
        if (ba !== bb) return ba.localeCompare(bb);
        return Number(b.balance_inr || 0) - Number(a.balance_inr || 0);
      }
      return (
        Number(b.balance_inr || 0) - Number(a.balance_inr || 0) ||
        (a.date || "9999-99-99").localeCompare(b.date || "9999-99-99")
      );
    });
    return copy;
  }, [apBills, search, apSort]);

  const isReceivables = activeTab === "receivables";
  const apHasError = Boolean(accountsPayable?.error);

  const filteredArTotal = filteredArItems.reduce(
    (sum, it) => sum + Number(it.balance_pending || 0),
    0
  );
  const filteredArOverdue = filteredArItems.filter(
    (it) => it.is_delivery_overdue
  ).length;

  const filteredApTotal =
    apViewMode === "vendors"
      ? filteredApVendors.reduce((sum, v) => sum + v.displayPayable, 0)
      : filteredApBills.reduce(
          (sum, b) => sum + Number(b.balance_inr || 0),
          0
        );
  const filteredApOverdueCount =
    apViewMode === "vendors"
      ? filteredApVendors.reduce((sum, v) => sum + v.displayOverdueCount, 0)
      : filteredApBills.filter((b) => b.is_overdue).length;

  function handleSelectApViewMode(mode) {
    setApViewMode(mode);
    if (mode === "vendors" && apSort === "oldest_overdue") {
      setApSort("amount_desc");
    } else if (mode === "bills" && apSort === "bills_desc") {
      setApSort("amount_desc");
    }
  }

  function toggleVendor(vendorKey, currentExpanded) {
    setExpandedVendors((prev) => ({
      ...prev,
      [vendorKey]: !currentExpanded,
    }));
  }

  function renderBillDetails(bill, { showVendor = false } = {}) {
    const badge = BILL_STATUS_BADGES[bill.status] || BILL_STATUS_BADGES.open;
    const showTotal =
      Number(bill.total_inr || 0) > Number(bill.balance_inr || 0) + 0.005;
    return (
      <div
        key={bill.bill_id || `${bill.vendor_name}-${bill.bill_number}`}
        className="p-3 rounded-lg bg-stone-50 border border-stone-200 flex items-start justify-between gap-3 text-xs"
      >
        <div className="min-w-0 space-y-1">
          <div className="flex items-center gap-1.5 flex-wrap">
            {showVendor && (
              <span className="text-sm font-bold text-stone-900">
                {bill.vendor_name}
              </span>
            )}
            <span className="font-mono font-bold text-tfc-oxblood">
              {bill.bill_number ? `#${bill.bill_number}` : "Open Bill"}
            </span>
            <span
              className={`px-2 py-0.5 rounded-full text-[11px] font-bold ${badge.cls}`}
            >
              {badge.label(bill)}
            </span>
          </div>
          <div className="text-stone-500 flex items-center gap-2 flex-wrap tabular-nums">
            {bill.date && <span>Bill Date: {formatDate(bill.date)}</span>}
            {bill.due_date ? (
              <span>• Due: {formatDate(bill.due_date)}</span>
            ) : bill.age_days > 0 ? (
              <span>• {bill.age_days}d old</span>
            ) : null}
          </div>
          {bill.notes && (
            <div className="text-stone-600 break-words">{bill.notes}</div>
          )}
        </div>
        <div className="text-right shrink-0 tabular-nums flex flex-col items-end gap-1.5">
          <div>
            <div className="text-sm font-bold text-tfc-terracotta">
              {formatINR(bill.balance_inr)}
            </div>
            {showTotal && (
              <div className="text-[11px] text-stone-500">
                of {formatINR(bill.total_inr)}
              </div>
            )}
          </div>
          <AttachmentButton
            paths={bill.attachment_paths}
            title={`${bill.vendor_name} · ${
              bill.bill_number ? `#${bill.bill_number}` : "Open Bill"
            }`}
            subtitle={bill.date || ""}
            onPreview={setPreviewMedia}
            compact
          />
        </div>
      </div>
    );
  }

  return (
    <section
      aria-label={
        isReceivables ? "Accounts Receivable List" : "Accounts Payable List"
      }
      className="bg-white rounded-lg border border-stone-200 p-4 space-y-3 shadow-sm"
    >
      {/* Header Row */}
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div>
          <h3
            className={`text-xs font-bold uppercase tracking-wider ${
              isReceivables ? "text-emerald-800" : "text-tfc-terracotta"
            }`}
          >
            {isReceivables ? "Accounts Receivable" : "Accounts Payable"}
          </h3>
          <p className="text-xs text-stone-500 mt-0.5">
            {isReceivables
              ? "Confirmed customer orders with pending balance"
              : "Open & overdue vendor bills from Zoho Books"}
          </p>
        </div>

        {!isReceivables && (
          <div className="flex items-center gap-1.5 flex-wrap">
            <button
              type="button"
              onClick={() => handleSelectApViewMode("vendors")}
              className={`min-h-[44px] px-3.5 rounded-lg text-xs font-bold tabular-nums transition ${
                apViewMode === "vendors"
                  ? "bg-tfc-espresso text-tfc-linen"
                  : "bg-stone-100 text-stone-700 hover:bg-stone-200"
              }`}
            >
              By Vendor ({filteredApVendors.length})
            </button>
            <button
              type="button"
              onClick={() => handleSelectApViewMode("bills")}
              className={`min-h-[44px] px-3.5 rounded-lg text-xs font-bold tabular-nums transition ${
                apViewMode === "bills"
                  ? "bg-tfc-espresso text-tfc-linen"
                  : "bg-stone-100 text-stone-700 hover:bg-stone-200"
              }`}
            >
              All Open Bills ({filteredApBills.length})
            </button>
          </div>
        )}
      </div>

      {/* Search + Sort Controls */}
      <div className="flex flex-col sm:flex-row gap-2">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-stone-400 absolute left-3 top-3.5 pointer-events-none" />
          <input
            value={search}
            onChange={(e) => onChangeSearch?.(e.target.value)}
            placeholder={
              isReceivables
                ? "Search customer, #order code, area..."
                : "Search vendor, bill #, notes..."
            }
            className="w-full min-h-[44px] pl-9 pr-10 rounded-lg border border-stone-300 text-sm"
          />
          {search && (
            <button
              type="button"
              aria-label="Clear search"
              onClick={() => onChangeSearch?.("")}
              className="absolute right-0.5 top-0 min-h-[44px] min-w-[44px] flex items-center justify-center text-stone-400 hover:text-stone-700"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>
        <select
          aria-label="Sort list"
          value={isReceivables ? arSort : apSort}
          onChange={(e) =>
            isReceivables
              ? setArSort(e.target.value)
              : setApSort(e.target.value)
          }
          className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-xs font-semibold bg-white text-stone-800"
        >
          <option value="amount_desc">Amount: High to Low</option>
          <option value="amount_asc">Amount: Low to High</option>
          {isReceivables ? (
            <>
              <option value="customer_asc">Customer: A to Z</option>
              <option value="delivery_asc">Delivery Date (Earliest)</option>
            </>
          ) : (
            <>
              <option value="vendor_asc">Vendor: A to Z</option>
              {apViewMode === "vendors" ? (
                <option value="bills_desc">Most Open Bills</option>
              ) : (
                <option value="oldest_overdue">Overdue / Oldest First</option>
              )}
            </>
          )}
        </select>
      </div>

      {/* Summary Strip */}
      <div className="flex items-center justify-between gap-2 flex-wrap px-3 py-2 rounded-lg bg-tfc-blush/70 border border-tfc-blush-border text-xs tabular-nums">
        <span className="font-semibold text-stone-700">
          {isReceivables ? (
            <>
              Showing <b>{filteredArItems.length}</b> order
              {filteredArItems.length === 1 ? "" : "s"}
              {filteredArOverdue > 0 && (
                <span className="ml-2 text-rose-700 font-bold">
                  • {filteredArOverdue} past delivery
                </span>
              )}
            </>
          ) : apViewMode === "vendors" ? (
            <>
              Showing <b>{filteredApVendors.length}</b> vendor
              {filteredApVendors.length === 1 ? "" : "s"}
              {filteredApOverdueCount > 0 && (
                <span className="ml-2 text-rose-700 font-bold">
                  • {filteredApOverdueCount} overdue bill
                  {filteredApOverdueCount === 1 ? "" : "s"}
                </span>
              )}
            </>
          ) : (
            <>
              Showing <b>{filteredApBills.length}</b> open bill
              {filteredApBills.length === 1 ? "" : "s"}
              {filteredApOverdueCount > 0 && (
                <span className="ml-2 text-rose-700 font-bold">
                  • {filteredApOverdueCount} overdue
                </span>
              )}
            </>
          )}
        </span>
        <span className="font-bold text-stone-900 tabular-nums">
          Total:{" "}
          {!isReceivables && apHasError
            ? "—"
            : formatINR(isReceivables ? filteredArTotal : filteredApTotal)}
        </span>
      </div>

      {/* Natural-Flow Read-Only List */}
      <div className="space-y-2.5">
        {isReceivables ? (
          filteredArItems.length === 0 ? (
            <p className="text-xs text-stone-500 text-center py-6">
              {search.trim()
                ? "No confirmed customer receivables match your search."
                : "No pending receivables on confirmed customer orders."}
            </p>
          ) : (
            filteredArItems.map((it) => {
              const isItemsFallback = it.order_total_source === "items_sum";
              const pipelineLabel =
                PIPELINE_LABELS[it.pipeline_stage] || it.pipeline_stage || "";
              const paymentLabel =
                PAYMENT_LABELS[it.payment_stage] || it.payment_stage || "";
              return (
                <div
                  key={it.project_id || it.project_code}
                  className="p-3.5 rounded-lg bg-stone-50 border border-stone-200 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 text-xs"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="font-mono font-bold text-tfc-oxblood">
                        #{it.project_code}
                      </span>
                      <span className="text-sm font-bold text-stone-900">
                        {it.customer_name}
                      </span>
                      {it.area_landmark && (
                        <span className="text-stone-500">
                          • {it.area_landmark}
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-1.5 flex-wrap">
                      {pipelineLabel && (
                        <span className="px-2 py-0.5 rounded-full bg-white border border-stone-200 text-stone-700 font-semibold text-[11px]">
                          {pipelineLabel}
                        </span>
                      )}
                      {paymentLabel && (
                        <span className="px-2 py-0.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 font-semibold text-[11px]">
                          {paymentLabel}
                        </span>
                      )}
                      {isItemsFallback && (
                        <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-900 font-bold text-[11px] tabular-nums">
                          {it.is_items_pricing_partial
                            ? `Items ${it.priced_items_count}/${it.total_items_count}`
                            : "Items Est."}
                        </span>
                      )}
                      {it.is_delivery_overdue && (
                        <span className="px-2 py-0.5 rounded-full bg-rose-100 border border-rose-200 text-rose-800 font-bold text-[11px] tabular-nums">
                          Overdue · {it.days_past_delivery}d past
                        </span>
                      )}
                    </div>
                    <div className="text-stone-500 flex items-center gap-2 flex-wrap tabular-nums">
                      <span>
                        {isItemsFallback ? "From Items" : "Quoted"}:{" "}
                        {formatINR(it.effective_order_total)}
                      </span>
                      <span>• Received: {formatINR(it.received_total)}</span>
                      {it.promised_delivery_date && (
                        <span>
                          • Delivery: {formatDate(it.promised_delivery_date)}
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="text-right shrink-0 tabular-nums">
                    <div className="text-[11px] font-semibold text-stone-500">
                      Pending
                    </div>
                    <div className="text-base font-bold text-emerald-800">
                      {formatINR(it.balance_pending)}
                    </div>
                  </div>
                </div>
              );
            })
          )
        ) : (
          <>
            {accountsPayable?.zoho_enabled === false && (
              <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-900">
                Zoho Books is not connected yet. Connect Zoho Books to view open
                vendor bills.
              </div>
            )}
            {apHasError && (
              <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">
                Could not load Zoho open bills: {accountsPayable.error}
              </div>
            )}
            {accountsPayable?.has_more_zoho && (
              <div className="p-2.5 rounded-lg bg-amber-50 border border-amber-200 text-[11px] text-amber-900 font-medium">
                More Zoho bill pages exist beyond the preview cap — totals
                reflect fetched pages.
              </div>
            )}

            {apViewMode === "vendors" ? (
              filteredApVendors.length === 0 ? (
                <p className="text-xs text-stone-500 text-center py-6">
                  {search.trim()
                    ? "No vendors or open bills match your search."
                    : "No open vendor bills in Zoho Books."}
                </p>
              ) : (
                filteredApVendors.map((v) => {
                  const isExpanded =
                    v.autoExpand || Boolean(expandedVendors[v.vendor_key]);
                  return (
                    <div
                      key={v.vendor_key}
                      className="rounded-lg border border-stone-200 bg-white overflow-hidden"
                    >
                      <button
                        type="button"
                        aria-expanded={isExpanded}
                        onClick={() => toggleVendor(v.vendor_key, isExpanded)}
                        className="w-full min-h-[56px] p-3.5 text-left flex items-center justify-between gap-3 hover:bg-stone-50 transition"
                      >
                        <div className="flex items-start gap-2 min-w-0">
                          {isExpanded ? (
                            <ChevronDown className="w-4 h-4 text-stone-500 shrink-0 mt-0.5" />
                          ) : (
                            <ChevronRight className="w-4 h-4 text-stone-500 shrink-0 mt-0.5" />
                          )}
                          <div className="min-w-0 space-y-1">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span className="text-sm font-bold text-stone-900">
                                {v.vendor_name}
                              </span>
                              {v.vendor_kind === "contractor" && (
                                <span className="px-2 py-0.5 rounded-full bg-stone-100 border border-stone-200 text-[10px] font-bold text-stone-700">
                                  Contractor
                                </span>
                              )}
                              {v.specialty && (
                                <span className="text-[11px] text-stone-500">
                                  • {v.specialty}
                                </span>
                              )}
                            </div>
                            <div className="flex items-center gap-2 text-xs text-stone-500 flex-wrap tabular-nums">
                              <span>
                                {v.displayBillCount} open bill
                                {v.displayBillCount === 1 ? "" : "s"}
                              </span>
                              {v.displayOverdueCount > 0 && (
                                <span className="px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 text-[10px] font-bold">
                                  {v.displayOverdueCount} overdue
                                </span>
                              )}
                            </div>
                          </div>
                        </div>
                        <div className="text-right shrink-0">
                          <div className="text-base font-bold text-tfc-terracotta tabular-nums">
                            {formatINR(v.displayPayable)}
                          </div>
                        </div>
                      </button>
                      {isExpanded && (
                        <div className="px-3.5 pb-3.5 pt-1 space-y-2 border-t border-stone-100 bg-white">
                          {v.displayBills.map((b) =>
                            renderBillDetails(b, { showVendor: false })
                          )}
                        </div>
                      )}
                    </div>
                  );
                })
              )
            ) : filteredApBills.length === 0 ? (
              <p className="text-xs text-stone-500 text-center py-6">
                {search.trim()
                  ? "No open vendor bills match your search."
                  : "No open vendor bills in Zoho Books."}
              </p>
            ) : (
              filteredApBills.map((b) =>
                renderBillDetails(b, { showVendor: true })
              )
            )}
          </>
        )}
      </div>

      <MediaPreviewModal
        preview={previewMedia}
        onClose={() => setPreviewMedia(null)}
      />
    </section>
  );
}
