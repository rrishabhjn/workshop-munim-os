import { useState } from "react";
import { IndianRupee, Loader2, Search, Undo2 } from "lucide-react";
import { formatDate, formatINR } from "../../lib/format";
import { formatZohoSyncStatus } from "../../lib/labels";
import AttachmentButton from "../AttachmentButton";
import MediaPreviewModal from "../MediaPreviewModal";
import StatusBadge from "../ui/StatusBadge";
import { MOVEMENT_TYPE_LABELS, fmtQty } from "./inventoryUtils";

export default function StockLedgerTab({
  canMunim = false,
  filteredMovements,
  ledgerSearch,
  setLedgerSearch,
  openingPendingOnly,
  setOpeningPendingOnly,
  ratePendingOnly,
  setRatePendingOnly,
  openingBalance,
  kpis,
  accounts,
  busyKey,
  onOpenOrder,
  setModalErr,
  setRateModal,
  handleUndoMovement,
}) {
  const [previewMedia, setPreviewMedia] = useState(null);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 text-stone-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            value={ledgerSearch}
            onChange={(e) => setLedgerSearch(e.target.value)}
            placeholder="Search movement, customer, vendor or bill no..."
            className="w-full min-h-[44px] pl-9 pr-3 rounded-lg border border-stone-200 bg-white text-xs"
          />
        </div>
        <button
          type="button"
          onClick={() => setOpeningPendingOnly((v) => !v)}
          className={`min-h-[44px] px-3.5 rounded-lg border text-xs font-bold tabular-nums ${
            openingPendingOnly
              ? "bg-tfc-terracotta text-tfc-linen border-tfc-terracotta"
              : "bg-white text-stone-700 border-stone-200"
          }`}
        >
          Opening Pending ({openingBalance.movement_count})
        </button>
        <button
          type="button"
          onClick={() => setRatePendingOnly((v) => !v)}
          className={`min-h-[44px] px-3.5 rounded-lg border text-xs font-bold tabular-nums ${
            ratePendingOnly
              ? "bg-rose-700 text-white border-rose-700"
              : "bg-white text-stone-700 border-stone-200"
          }`}
        >
          Rate Pending Only ({kpis.rate_pending_count})
        </button>
      </div>

      {filteredMovements.length === 0 ? (
        <div className="bg-white rounded-lg border border-stone-200 p-8 text-center text-xs text-stone-500">
          No stock movements recorded yet.
        </div>
      ) : (
        <div className="bg-white rounded-lg border border-stone-200 overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-stone-200 bg-stone-50 text-stone-600">
                <th className="px-3 py-2.5 font-bold">Date</th>
                <th className="px-3 py-2.5 font-bold">Type</th>
                <th className="px-3 py-2.5 font-bold">Material</th>
                <th className="px-3 py-2.5 font-bold">Category</th>
                <th className="px-3 py-2.5 font-bold">Qty Δ</th>
                <th className="px-3 py-2.5 font-bold">Amount ₹</th>
                <th className="px-3 py-2.5 font-bold">Order / Party</th>
                <th className="px-3 py-2.5 font-bold">Zoho</th>
                <th className="px-3 py-2.5 font-bold text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-100">
              {filteredMovements.map((mv) => {
                const isRp = mv.zoho_sync_status === "rate_pending" && !mv.is_undone;
                const isWholeBillUndo =
                  mv.undo_scope !== "line" &&
                  mv.zoho_sync_status !== "opening_pending" &&
                  Number(mv.batch_active_count || 1) > 1;
                return (
                  <tr
                    key={mv.id}
                    className={mv.is_undone ? "opacity-50 line-through bg-stone-50" : "hover:bg-stone-50/70"}
                  >
                    <td className="px-3 py-2.5 whitespace-nowrap text-stone-500 tabular-nums">
                      {formatDate(mv.created_at)}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap font-semibold">
                      {MOVEMENT_TYPE_LABELS[mv.movement_type] || mv.movement_type}
                    </td>
                    <td className="px-3 py-2.5 font-bold text-stone-900">
                      {mv.material_label}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap text-stone-600">
                      {mv.category_label}
                    </td>
                    <td
                      className={`px-3 py-2.5 whitespace-nowrap font-bold tabular-nums ${
                        Number(mv.qty_delta) >= 0 ? "text-emerald-700" : "text-tfc-terracotta"
                      }`}
                    >
                      {Number(mv.qty_delta) >= 0 ? "+" : ""}
                      {fmtQty(mv.qty_delta)} {mv.unit}
                      {mv.original_invoice_qty != null &&
                        Number(mv.original_invoice_qty) !== Math.abs(Number(mv.qty_delta)) && (
                          <span className="ml-1 text-[10px] font-normal text-stone-500">
                            (bill: {fmtQty(mv.original_invoice_qty)})
                          </span>
                        )}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap tabular-nums">
                      {mv.total_inr != null ? (
                        <div>
                          <span className="font-bold text-stone-900">
                            {formatINR(mv.total_inr)}
                          </span>
                          {canMunim &&
                            mv.pricing_breakdown &&
                            (Number(mv.pricing_breakdown.cash_addon_inr || 0) > 0 ||
                              Number(mv.pricing_breakdown.external_freight_inr || 0) > 0) && (
                              <div className="text-[10px] text-stone-500 font-normal mt-0.5">
                                {mv.pricing_breakdown.split_label && mv.pricing_breakdown.bill_split_pct < 100
                                  ? `${mv.pricing_breakdown.split_label} · `
                                  : ""}
                                Bill {formatINR(mv.pricing_breakdown.billed_landed_inr || 0)}
                                {Number(mv.pricing_breakdown.cash_addon_inr || 0) > 0
                                  ? ` + Cash ${formatINR(mv.pricing_breakdown.cash_addon_inr)}`
                                  : ""}
                                {Number(mv.pricing_breakdown.external_freight_inr || 0) > 0
                                  ? ` + Frt ${formatINR(mv.pricing_breakdown.external_freight_inr)}`
                                  : ""}
                              </div>
                            )}
                        </div>
                      ) : (
                        <span className="text-rose-700 font-bold">Rate Pending</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-stone-600">
                      {mv.customer_name && (
                        <button
                          type="button"
                          onClick={() => mv.project_id && onOpenOrder?.(mv.project_id)}
                          className="min-h-0 font-semibold text-tfc-oxblood hover:underline mr-1"
                        >
                          #{mv.project_code} {mv.customer_name}
                        </button>
                      )}
                      {mv.settlement_mode === "opening_balance" && (
                        <span className="text-tfc-terracotta font-semibold">
                          Opening (No Vendor)
                          {mv.opening_supplier_name ? ` · ${mv.opening_supplier_name}` : ""}
                          {mv.invoice_no ? ` · #${mv.invoice_no}` : ""}
                        </span>
                      )}
                      {mv.vendor_name && <span>{mv.vendor_name}</span>}
                      {mv.account_name && <span> • {mv.account_name}</span>}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap">
                      <StatusBadge
                        tone={
                          mv.zoho_sync_status === "synced"
                            ? "done"
                            : isRp || mv.zoho_sync_status === "failed"
                            ? "alert"
                            : mv.zoho_sync_status === "opening_pending"
                            ? "attention"
                            : "neutral"
                        }
                      >
                        {formatZohoSyncStatus(mv.zoho_sync_status)}
                      </StatusBadge>
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <AttachmentButton
                          paths={mv.attachment_paths}
                          title={
                            mv.vendor_name ||
                            mv.opening_supplier_name ||
                            mv.material_label
                          }
                          subtitle={[
                            mv.invoice_no ? `#${mv.invoice_no}` : "",
                            mv.material_label,
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                          onPreview={setPreviewMedia}
                          compact
                        />
                        {isRp && (
                          <button
                            type="button"
                            onClick={() => {
                              setModalErr("");
                              setRateModal({
                                mv,
                                settlement_mode: "paid_now",
                                unit_rate_inr: "",
                                payment_account_id: accounts[0]?.id || "",
                                vendor_id: mv.vendor_id || "",
                                vendor_name: "",
                                invoice_no: mv.invoice_no || "",
                                notes: mv.notes || "",
                              });
                            }}
                            className="min-h-[40px] px-2.5 rounded-lg bg-rose-700 text-white font-bold flex items-center gap-1"
                          >
                            <IndianRupee className="w-3.5 h-3.5" />
                            <span>Enter Rate</span>
                          </button>
                        )}
                        {mv.can_undo && (
                          <button
                            type="button"
                            disabled={busyKey === `undo-${mv.id}`}
                            onClick={() => handleUndoMovement(mv)}
                            title={
                              mv.zoho_sync_status === "opening_pending"
                                ? "Undo only this line"
                                : isWholeBillUndo
                                ? `Reverts all ${mv.batch_active_count} lines in this bill`
                                : "Undo this movement"
                            }
                            className="min-h-[40px] px-2.5 rounded-lg border border-stone-300 bg-white text-stone-700 font-semibold flex items-center gap-1 disabled:opacity-60"
                          >
                            {busyKey === `undo-${mv.id}` ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Undo2 className="w-3.5 h-3.5" />
                            )}
                            <span>
                              {busyKey === `undo-${mv.id}`
                                ? "Undoing..."
                                : isWholeBillUndo
                                ? `Undo Bill (${mv.batch_active_count})`
                                : "Undo"}
                            </span>
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <MediaPreviewModal
        preview={previewMedia}
        onClose={() => setPreviewMedia(null)}
      />
    </div>
  );
}
