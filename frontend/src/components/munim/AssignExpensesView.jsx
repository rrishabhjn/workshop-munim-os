import { useState } from "react";
import { ArrowRight, ChevronDown, ChevronRight, Loader2, RotateCcw } from "lucide-react";
import { apiFetch, parseErrorMessage } from "../../lib/api";
import { formatDate, formatINR } from "../../lib/format";
import { generateIdempotencyKey } from "../../lib/idempotency";
import { toast } from "../../lib/toast";
import FurnitureLoader from "../FurnitureLoader";

export default function AssignExpensesView({
  assignData,
  loading,
  onOpenAssignModal,
  onMutated,
}) {
  const [expandedVendorKey, setExpandedVendorKey] = useState(null);
  const [showSettledVendors, setShowSettledVendors] = useState(false);
  const [showExcludedVendors, setShowExcludedVendors] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [dismissingId, setDismissingId] = useState("");
  const [togglingVendorId, setTogglingVendorId] = useState("");
  const [confirmVoidBatchId, setConfirmVoidBatchId] = useState("");
  const [voidingBatchId, setVoidingBatchId] = useState("");

  const allVendors = assignData?.running_vendors || [];
  const openVendors = allVendors.filter((v) => Number(v.unallocated_inr || 0) > 0.01);
  const settledVendors = allVendors.filter((v) => Number(v.unallocated_inr || 0) <= 0.01);
  const visibleVendors = showSettledVendors ? allVendors : openVendors;
  const excludedInventoryVendors = assignData?.excluded_inventory_vendors || [];
  const otherUnassigned = assignData?.other_unassigned || [];
  const recentAssignments = assignData?.recent_assignments || [];

  async function handleToggleTracksInventory(vendorId, vendorName, tracksInventory) {
    if (!vendorId) return;
    setTogglingVendorId(vendorId);
    try {
      await apiFetch(`/api/munim/vendors/${encodeURIComponent(vendorId)}`, {
        method: "PATCH",
        body: JSON.stringify({ tracks_inventory: Boolean(tracksInventory) }),
      });
      toast.success(
        tracksInventory
          ? `Moved ${vendorName} to Inventory Suppliers`
          : `Included ${vendorName} in Assign Expenses`
      );
      await onMutated?.();
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed updating vendor flag."));
    } finally {
      setTogglingVendorId("");
    }
  }

  async function handleMarkOverhead(doc) {
    setDismissingId(doc.id);
    try {
      await apiFetch("/api/munim/site-expenses/dismiss-overhead", {
        method: "POST",
        body: JSON.stringify({
          mode: "single_expense",
          zoho_source_type: doc.entry_type === "bill" ? "bill" : "expense",
          zoho_source_id: doc.id,
          party_name: doc.party_name || "",
          amount_inr: Number(doc.remaining_inr || doc.amount_inr || 0),
          notes: "Marked Shop Overhead",
          idempotency_key: generateIdempotencyKey(),
        }),
      });
      toast.success("Marked as Shop Overhead");
      await onMutated?.();
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed marking overhead."));
    } finally {
      setDismissingId("");
    }
  }

  async function handleVoidBatch(batchId) {
    setVoidingBatchId(batchId);
    try {
      const res = await apiFetch(
        `/api/munim/site-expenses/${encodeURIComponent(batchId)}/void`,
        { method: "POST" }
      );
      toast.success(res?.receipt || "Voided assignment");
      setConfirmVoidBatchId("");
      await onMutated?.();
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed voiding assignment."));
    } finally {
      setVoidingBatchId("");
    }
  }

  if (loading && !assignData) {
    return (
      <div className="bg-white rounded-lg border border-stone-200 p-6">
        <FurnitureLoader variant="inline" label="Loading unassigned expenses" />
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {/* Section 1: Running Vendors */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <h3 className="text-xs font-bold uppercase tracking-wide text-stone-600 tabular-nums">
            Running Vendors ({openVendors.length})
          </h3>
          <div className="flex items-center gap-2 flex-wrap">
            {excludedInventoryVendors.length > 0 && (
              <button
                type="button"
                aria-expanded={showExcludedVendors}
                onClick={() => setShowExcludedVendors((v) => !v)}
                className="min-h-[36px] px-2.5 rounded-full bg-stone-100 hover:bg-stone-200 border border-stone-200 text-[11px] font-semibold text-stone-700 cursor-pointer"
              >
                {showExcludedVendors
                  ? "Hide inventory suppliers"
                  : `📦 Excluded inventory suppliers (${excludedInventoryVendors.length})`}
              </button>
            )}
            {settledVendors.length > 0 && (
              <button
                type="button"
                onClick={() => setShowSettledVendors((v) => !v)}
                className="text-xs font-semibold text-tfc-oxblood hover:underline min-h-[36px] px-2 cursor-pointer"
              >
                {showSettledVendors
                  ? "Hide settled vendors"
                  : `Show settled (${settledVendors.length})`}
              </button>
            )}
          </div>
        </div>

        {showExcludedVendors && excludedInventoryVendors.length > 0 && (
          <div className="bg-stone-50 rounded-lg border border-stone-200 divide-y divide-stone-200/80 overflow-hidden">
            {excludedInventoryVendors.map((ev) => {
              const isBusy = togglingVendorId === ev.vendor_id;
              return (
                <div
                  key={ev.vendor_id || ev.vendor_name}
                  className="px-3.5 py-2.5 flex items-center justify-between gap-2 text-xs"
                >
                  <div className="min-w-0">
                    <div className="font-bold text-stone-800 truncate">
                      {ev.vendor_name}
                    </div>
                    <div className="text-[11px] text-stone-500 tabular-nums">
                      {ev.doc_count} doc{ev.doc_count === 1 ? "" : "s"} · {formatINR(ev.total_fy_inr)} FY
                    </div>
                  </div>
                  {ev.vendor_id && (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() =>
                        handleToggleTracksInventory(ev.vendor_id, ev.vendor_name, false)
                      }
                      className="min-h-[40px] px-3 rounded-lg border border-stone-300 bg-white hover:bg-stone-100 text-stone-700 font-semibold inline-flex items-center gap-1 shrink-0 disabled:opacity-50"
                    >
                      {isBusy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                      <span>Include</span>
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {visibleVendors.length === 0 ? (
          <div className="bg-white rounded-lg border border-stone-200 p-4 text-xs text-stone-500">
            All named vendor &amp; contractor pools are assigned.
          </div>
        ) : (
          <div className="bg-white rounded-lg border border-stone-200 divide-y divide-stone-200 shadow-sm overflow-hidden">
            {visibleVendors.map((v) => {
              const isOpen = expandedVendorKey === v.vendor_key;
              const unalloc = Number(v.unallocated_inr || 0);
              return (
                <div key={v.vendor_key} className="p-3.5 space-y-2.5">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
                    <button
                      type="button"
                      aria-expanded={isOpen}
                      onClick={() =>
                        setExpandedVendorKey(isOpen ? null : v.vendor_key)
                      }
                      className="text-left min-w-0 flex-1 space-y-0.5 cursor-pointer"
                    >
                      <div className="flex items-center gap-2 flex-wrap">
                        {isOpen ? (
                          <ChevronDown className="w-4 h-4 text-stone-500 shrink-0" />
                        ) : (
                          <ChevronRight className="w-4 h-4 text-stone-500 shrink-0" />
                        )}
                        <span className="text-sm font-bold text-stone-900">
                          {v.vendor_name}
                        </span>
                        <span className="px-2 py-0.5 rounded-full bg-stone-100 text-stone-600 text-[10px] font-semibold capitalize">
                          {String(v.default_bucket || "subcontractor").replace("_", " ")}
                        </span>
                      </div>
                      <div className="text-xs text-stone-600 pl-6 tabular-nums">
                        Paid {formatINR(v.paid_fy_inr)} · Assigned{" "}
                        {formatINR(v.assigned_inr)} ·{" "}
                        <b className={unalloc > 0.01 ? "text-tfc-oxblood" : "text-emerald-700"}>
                          Unassigned: {formatINR(unalloc)}
                        </b>
                        <span className="text-stone-400 ml-1.5">
                          ({v.payout_count} payout{v.payout_count === 1 ? "" : "s"})
                        </span>
                      </div>
                    </button>

                    {unalloc > 0.01 && (
                      <div className="flex items-center gap-2 flex-wrap shrink-0">
                        <button
                          type="button"
                          onClick={() =>
                            onOpenAssignModal?.({
                              mode: "vendor_pool",
                              vendor_key: v.vendor_key,
                              vendor_id: v.vendor_id,
                              vendor_name: v.vendor_name,
                              available_inr: unalloc,
                              default_bucket: v.default_bucket || "subcontractor",
                              source_account_name: v.source_account_name || "",
                              payouts: v.payouts || [],
                            })
                          }
                          className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold inline-flex items-center justify-center gap-1.5 shrink-0"
                        >
                          <ArrowRight className="w-3.5 h-3.5" />
                          <span>Assign to Site</span>
                        </button>
                        {v.vendor_id && v.vendor_kind !== "contractor" && (
                          <button
                            type="button"
                            disabled={togglingVendorId === v.vendor_id}
                            onClick={() =>
                              handleToggleTracksInventory(v.vendor_id, v.vendor_name, true)
                            }
                            className="min-h-[44px] px-3 rounded-lg border border-stone-300 bg-white hover:bg-stone-50 text-stone-700 text-xs font-semibold inline-flex items-center gap-1 shrink-0 disabled:opacity-50"
                          >
                            {togglingVendorId === v.vendor_id && (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            )}
                            <span>📦 Inventory</span>
                          </button>
                        )}
                      </div>
                    )}
                  </div>

                  {isOpen && (
                    <div className="ml-6 p-3 rounded-lg bg-stone-50 border border-stone-200 space-y-2.5 text-xs">
                      <div>
                        <div className="text-[11px] font-bold uppercase text-stone-500 mb-1">
                          FY Payouts
                        </div>
                        <div className="divide-y divide-stone-200/70">
                          {(v.payouts || []).map((p, idx) => (
                            <div
                              key={`${p.id}-${idx}`}
                              className="py-1 flex items-center justify-between gap-2 tabular-nums"
                            >
                              <span className="text-stone-700 truncate">
                                {formatDate(p.date)} · {p.account_name || p.entry_type}
                                {p.description ? ` · ${p.description}` : ""}
                              </span>
                              <span className="font-semibold text-stone-900 shrink-0">
                                {formatINR(p.amount_inr)}
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>
                      {(v.recent_site_assignments || []).length > 0 && (
                        <div>
                          <div className="text-[11px] font-bold uppercase text-stone-500 mb-1">
                            Assigned So Far
                          </div>
                          <div className="divide-y divide-stone-200/70">
                            {v.recent_site_assignments.map((a) => (
                              <div
                                key={a.id}
                                className="py-1 flex items-center justify-between gap-2 tabular-nums"
                              >
                                <span className="text-stone-700 truncate">
                                  {formatDate(a.date)} → #{a.project_code} {a.customer_name}
                                </span>
                                <span className="font-semibold text-emerald-800 shrink-0">
                                  {formatINR(a.amount_inr)}
                                </span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Section 2: Other Unassigned One-Off Expenses */}
      <section className="space-y-2.5">
        <h3 className="text-xs font-bold uppercase tracking-wide text-stone-600 tabular-nums">
          Other Unassigned Expenses ({otherUnassigned.length})
        </h3>
        {otherUnassigned.length === 0 ? (
          <div className="bg-white rounded-lg border border-stone-200 p-4 text-xs text-stone-500">
            No transport, courier, travel, or unnamed expenses waiting for review.
          </div>
        ) : (
          <div className="bg-white rounded-lg border border-stone-200 divide-y divide-stone-200 shadow-sm overflow-hidden">
            {otherUnassigned.map((doc) => {
              const isBusy = dismissingId === doc.id;
              return (
                <div
                  key={doc.id}
                  className="p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 text-xs"
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="font-bold text-stone-900 truncate">
                      {formatDate(doc.date)} · {doc.party_name}
                      {doc.account_name ? ` (${doc.account_name})` : ""}
                    </div>
                    {doc.description && (
                      <div className="text-stone-500 truncate">{doc.description}</div>
                    )}
                  </div>
                  <div className="flex items-center gap-2 flex-wrap shrink-0 tabular-nums">
                    <span className="text-sm font-bold text-stone-900 mr-1">
                      {formatINR(doc.remaining_inr)}
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        onOpenAssignModal?.({
                          mode: "single_expense",
                          zoho_source_type: doc.entry_type === "bill" ? "bill" : "expense",
                          zoho_source_id: doc.id,
                          party_name: doc.party_name,
                          available_inr: doc.remaining_inr,
                          default_bucket: doc.default_bucket || "transport",
                          source_account_name: doc.source_account_name || "",
                        })
                      }
                      className="min-h-[44px] px-3.5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold inline-flex items-center gap-1"
                    >
                      <ArrowRight className="w-3.5 h-3.5" />
                      <span>Assign to Site</span>
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => handleMarkOverhead(doc)}
                      className="min-h-[44px] px-3.5 rounded-lg border border-stone-300 bg-white hover:bg-stone-50 text-stone-700 font-semibold inline-flex items-center gap-1 disabled:opacity-50"
                    >
                      {isBusy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                      <span>Overhead</span>
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Section 3: Collapsed Recent Assignments Accordion */}
      <section className="bg-white rounded-lg border border-stone-200 shadow-sm overflow-hidden">
        <button
          type="button"
          aria-expanded={showHistory}
          onClick={() => setShowHistory((v) => !v)}
          className="w-full min-h-[48px] px-4 flex items-center justify-between text-xs font-bold text-stone-700 hover:bg-stone-50 cursor-pointer tabular-nums"
        >
          <span className="inline-flex items-center gap-1.5">
            {showHistory ? (
              <ChevronDown className="w-4 h-4 shrink-0" />
            ) : (
              <ChevronRight className="w-4 h-4 shrink-0" />
            )}
            <span>Recent Assignments ({recentAssignments.length})</span>
          </span>
        </button>

        {showHistory && (
          <div className="border-t border-stone-200 divide-y divide-stone-100">
            {recentAssignments.length === 0 ? (
              <div className="p-4 text-xs text-stone-500">No assignments yet.</div>
            ) : (
              recentAssignments.map((b) => {
                const isConfirming = confirmVoidBatchId === b.batch_id;
                const isVoiding = voidingBatchId === b.batch_id;
                return (
                  <div
                    key={b.batch_id}
                    className="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
                  >
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-stone-500 tabular-nums">
                          {formatDate(b.allocation_date)}
                        </span>
                        <span className="font-bold text-stone-900">{b.party_name}</span>
                        <span className="px-2 py-0.5 rounded-full bg-stone-100 text-stone-600 text-[10px] font-semibold">
                          {b.zoho_sync_status === "not_applicable"
                            ? "Overhead"
                            : b.zoho_sync_status === "stubbed"
                            ? "Zoho Stub"
                            : "Zoho Journal"}
                        </span>
                      </div>
                      <div className="text-stone-600 tabular-nums">
                        {(b.lines || [])
                          .map((ln) =>
                            ln.project_code
                              ? `#${ln.project_code} (${formatINR(ln.amount_inr)})`
                              : `Overhead (${formatINR(ln.amount_inr)})`
                          )
                          .join(" · ")}
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0 tabular-nums">
                      <span className="font-bold text-stone-900">
                        {formatINR(b.total_inr)}
                      </span>
                      {b.can_void && !isConfirming && (
                        <button
                          type="button"
                          onClick={() => setConfirmVoidBatchId(b.batch_id)}
                          className="min-h-[40px] px-3 rounded-lg border border-stone-300 bg-white hover:bg-rose-50 text-rose-700 font-semibold inline-flex items-center gap-1"
                        >
                          <RotateCcw className="w-3.5 h-3.5" />
                          <span>Void</span>
                        </button>
                      )}
                      {b.can_void && isConfirming && (
                        <>
                          <button
                            type="button"
                            disabled={isVoiding}
                            onClick={() => handleVoidBatch(b.batch_id)}
                            className="min-h-[40px] px-3 rounded-lg bg-rose-700 hover:bg-rose-800 text-white font-bold inline-flex items-center gap-1 disabled:opacity-60"
                          >
                            {isVoiding && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                            <span>Confirm Void</span>
                          </button>
                          <button
                            type="button"
                            disabled={isVoiding}
                            onClick={() => setConfirmVoidBatchId("")}
                            className="min-h-[40px] px-2.5 rounded-lg border border-stone-300 bg-white text-stone-700 font-semibold"
                          >
                            Cancel
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        )}
      </section>
    </div>
  );
}
