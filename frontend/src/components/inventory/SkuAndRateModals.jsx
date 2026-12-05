import { CheckCircle2, ClipboardCheck, Loader2, X } from "lucide-react";
import { formatINR } from "../../lib/format";
import { UNIT_OPTIONS, fmtQty } from "./inventoryUtils";

export default function SkuAndRateModals({
  skuModal,
  setSkuModal,
  rateModal,
  setRateModal,
  postOpeningModal,
  setPostOpeningModal,
  modalErr,
  busyKey,
  categories,
  accounts,
  vendors,
  openingBalance,
  onSubmitSku,
  onSubmitRate,
  onSubmitPostOpening,
}) {
  return (
    <>
      {skuModal && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/40 p-2 sm:p-4">
          <form
            onSubmit={onSubmitSku}
            className="bg-white w-full max-w-md rounded-xl border border-stone-200 shadow-2xl overflow-hidden text-xs"
          >
            <div className="px-4 py-3 border-b border-stone-200 flex items-center justify-between">
              <h3 className="font-bold text-sm text-stone-900">
                {skuModal.sku_id ? "Edit Stock SKU" : "Add Standing Stock SKU"}
              </h3>
              <button
                type="button"
                onClick={() => setSkuModal(null)}
                className="min-h-[40px] min-w-[40px] flex items-center justify-center rounded-lg hover:bg-stone-100"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 space-y-2.5">
              {modalErr && (
                <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 font-semibold">
                  {modalErr}
                </div>
              )}
              <input
                value={skuModal.name}
                onChange={(e) =>
                  setSkuModal((prev) => ({ ...prev, name: e.target.value }))
                }
                placeholder="SKU Name (e.g. 18mm HDHMR Ply, Ebco Soft Close Hinges)"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 font-semibold"
                required
              />
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={skuModal.category}
                  onChange={(e) =>
                    setSkuModal((prev) => ({ ...prev, category: e.target.value }))
                  }
                  className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                >
                  {categories.map((c) => (
                    <option key={c.code} value={c.code}>
                      {c.label}
                    </option>
                  ))}
                </select>
                <select
                  value={skuModal.unit}
                  onChange={(e) =>
                    setSkuModal((prev) => ({ ...prev, unit: e.target.value }))
                  }
                  className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                >
                  {UNIT_OPTIONS.map((u) => (
                    <option key={u} value={u}>
                      {u}
                    </option>
                  ))}
                </select>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="number"
                  min="0"
                  step="any"
                  value={skuModal.min_stock_qty}
                  onChange={(e) =>
                    setSkuModal((prev) => ({ ...prev, min_stock_qty: e.target.value }))
                  }
                  placeholder="Min Alert Qty"
                  className="min-h-[44px] px-3 rounded-lg border border-stone-300 tabular-nums"
                />
                {!skuModal.sku_id && (
                  <input
                    type="number"
                    min="0"
                    step="any"
                    value={skuModal.avg_unit_cost_inr}
                    onChange={(e) =>
                      setSkuModal((prev) => ({
                        ...prev,
                        avg_unit_cost_inr: e.target.value,
                      }))
                    }
                    placeholder="Default Cost ₹ (optional)"
                    className="min-h-[44px] px-3 rounded-lg border border-stone-300 tabular-nums"
                  />
                )}
              </div>
              <input
                value={skuModal.aliasesText}
                onChange={(e) =>
                  setSkuModal((prev) => ({ ...prev, aliasesText: e.target.value }))
                }
                placeholder="Hinglish nicknames, comma-separated (e.g. kabje, soft close)"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300"
              />
            </div>
            <div className="p-3 border-t border-stone-200 flex justify-end gap-2 bg-stone-50">
              <button
                type="button"
                onClick={() => setSkuModal(null)}
                className="min-h-[44px] px-4 rounded-lg border border-stone-300 bg-white font-semibold"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={busyKey === "submit-sku"}
                className="min-h-[44px] px-5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold flex items-center gap-1.5 disabled:opacity-60 transition"
              >
                {busyKey === "submit-sku" && (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                )}
                <span>{busyKey === "submit-sku" ? "Saving..." : "Save SKU"}</span>
              </button>
            </div>
          </form>
        </div>
      )}

      {rateModal && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/40 p-2 sm:p-4">
          <form
            onSubmit={onSubmitRate}
            className="bg-white w-full max-w-md rounded-xl border border-stone-200 shadow-2xl overflow-hidden text-xs"
          >
            <div className="px-4 py-3 border-b border-stone-200 flex items-center justify-between">
              <h3 className="font-bold text-sm text-stone-900 flex items-center gap-1.5">
                <ClipboardCheck className="w-4 h-4 text-rose-700" />
                <span>Enter Rate (Sync to Zoho)</span>
              </h3>
              <button
                type="button"
                onClick={() => setRateModal(null)}
                className="min-h-[40px] min-w-[40px] flex items-center justify-center rounded-lg hover:bg-stone-100"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 space-y-3">
              {modalErr && (
                <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 font-semibold">
                  {modalErr}
                </div>
              )}
              <div className="p-2.5 rounded-lg bg-stone-50 border border-stone-200">
                <div className="font-bold text-stone-900">{rateModal.mv.material_label}</div>
                <div className="text-stone-600 tabular-nums">
                  Qty already gated in: <b>{fmtQty(Math.abs(rateModal.mv.qty_delta))} {rateModal.mv.unit}</b>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-1.5">
                {[
                  { id: "paid_now", label: "Paid Now" },
                  { id: "vendor_udhaar", label: "Vendor Udhaar" },
                  { id: "manual", label: "Opening / Manual" },
                ].map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() =>
                      setRateModal((prev) => ({ ...prev, settlement_mode: m.id }))
                    }
                    className={`min-h-[40px] rounded-lg border font-bold ${
                      rateModal.settlement_mode === m.id
                        ? "bg-tfc-oxblood text-tfc-linen border-tfc-oxblood"
                        : "bg-white text-stone-700 border-stone-200"
                    }`}
                  >
                    {m.label}
                  </button>
                ))}
              </div>

              <input
                type="number"
                min="0.01"
                step="any"
                required
                value={rateModal.unit_rate_inr}
                onChange={(e) =>
                  setRateModal((prev) => ({ ...prev, unit_rate_inr: e.target.value }))
                }
                placeholder="Unit Rate ₹"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 font-bold tabular-nums"
              />

              {rateModal.settlement_mode === "paid_now" && (
                <select
                  value={rateModal.payment_account_id}
                  onChange={(e) =>
                    setRateModal((prev) => ({
                      ...prev,
                      payment_account_id: e.target.value,
                    }))
                  }
                  className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold"
                >
                  <option value="">Select Payment Account...</option>
                  {accounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.display_name}
                    </option>
                  ))}
                </select>
              )}

              {(rateModal.settlement_mode === "vendor_udhaar" ||
                rateModal.settlement_mode === "paid_now") && (
                <div className="space-y-2">
                  <div className="grid grid-cols-2 gap-2">
                    <select
                      value={rateModal.vendor_id}
                      onChange={(e) =>
                        setRateModal((prev) => ({ ...prev, vendor_id: e.target.value }))
                      }
                      className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                    >
                      <option value="">Select Supplier...</option>
                      {vendors.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.canonical_name}
                        </option>
                      ))}
                    </select>
                    <input
                      value={rateModal.invoice_no}
                      onChange={(e) =>
                        setRateModal((prev) => ({ ...prev, invoice_no: e.target.value }))
                      }
                      placeholder="Bill / Invoice No."
                      className="min-h-[44px] px-2.5 rounded-lg border border-stone-300"
                    />
                  </div>
                  {!rateModal.vendor_id && (
                    <input
                      value={rateModal.vendor_name}
                      onChange={(e) =>
                        setRateModal((prev) => ({ ...prev, vendor_name: e.target.value }))
                      }
                      placeholder="Or type supplier name"
                      className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300"
                    />
                  )}
                </div>
              )}
            </div>
            <div className="p-3 border-t border-stone-200 flex justify-end gap-2 bg-stone-50">
              <button
                type="button"
                onClick={() => setRateModal(null)}
                className="min-h-[44px] px-4 rounded-lg border border-stone-300 bg-white font-semibold"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={busyKey === "submit-rate"}
                className="min-h-[44px] px-5 rounded-lg bg-rose-700 text-white font-bold flex items-center gap-1 disabled:opacity-60"
              >
                {busyKey === "submit-rate" ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <CheckCircle2 className="w-4 h-4" />
                )}
                <span>{busyKey === "submit-rate" ? "Syncing..." : "Save & Sync Zoho"}</span>
              </button>
            </div>
          </form>
        </div>
      )}

      {postOpeningModal && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/40 p-2 sm:p-4">
          <form
            onSubmit={onSubmitPostOpening}
            className="bg-white w-full max-w-lg rounded-xl border border-stone-200 shadow-2xl max-h-[90vh] flex flex-col overflow-hidden text-xs"
          >
            <div className="px-4 py-3 border-b border-stone-200 flex items-center justify-between">
              <h3 className="font-bold text-sm text-tfc-espresso">
                Post Opening Stock to Zoho Books
              </h3>
              <button
                type="button"
                onClick={() => setPostOpeningModal(null)}
                className="min-h-[40px] min-w-[40px] flex items-center justify-center rounded-lg hover:bg-stone-100"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 overflow-y-auto space-y-3">
              {modalErr && (
                <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 font-semibold">
                  {modalErr}
                </div>
              )}
              <div className="p-3 rounded-lg bg-tfc-blush border border-tfc-blush-border space-y-1 tabular-nums">
                <div className="flex justify-between">
                  <span className="text-tfc-terracotta">Gross Loaded Invoices:</span>
                  <b>{formatINR(openingBalance.gross_loaded_inr)}</b>
                </div>
                <div className="flex justify-between">
                  <span className="text-tfc-terracotta">Pre-Post Adjustments:</span>
                  <b>{formatINR(openingBalance.adjustments_inr)}</b>
                </div>
                <div className="flex justify-between text-sm pt-1 border-t border-tfc-blush-border text-tfc-espresso">
                  <span className="font-bold">Net Zoho Opening Value:</span>
                  <span className="font-bold">{formatINR(openingBalance.net_opening_value_inr)}</span>
                </div>
                <div className="text-[11px] text-stone-700 pt-1">
                  Posts {openingBalance.batch_count} opening batch(es) as godown stock value with no vendor bills or bank entries.
                </div>
                <div className="text-[10px] text-stone-500 border-t border-tfc-blush-border/60 pt-1.5">
                  Accounting entry: 1 manual journal (Dr. Workshop Inventory Asset / Cr. Opening Balance Offset).
                </div>
              </div>

              {openingBalance.sku_breakdown?.length > 0 && (
                <div className="max-h-44 overflow-y-auto border border-stone-200 rounded-lg divide-y divide-stone-100">
                  {openingBalance.sku_breakdown.map((row, idx) => (
                    <div key={row.inventory_item_id || idx} className="px-3 py-2 flex items-center justify-between gap-2">
                      <span className="font-semibold text-stone-800">{row.name}</span>
                      <span className="text-stone-600 whitespace-nowrap tabular-nums">
                        {fmtQty(row.net_qty)} {row.unit} · <b>{formatINR(row.net_value_inr)}</b>
                      </span>
                    </div>
                  ))}
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <div>
                  <label className="block text-[11px] font-bold text-stone-600 mb-1">
                    Zoho Journal Date (IST)
                  </label>
                  <input
                    type="date"
                    required
                    value={postOpeningModal.journal_date}
                    onChange={(e) =>
                      setPostOpeningModal((prev) => ({ ...prev, journal_date: e.target.value }))
                    }
                    className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 font-semibold tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-stone-600 mb-1">
                    Journal Notes (optional)
                  </label>
                  <input
                    value={postOpeningModal.notes}
                    onChange={(e) =>
                      setPostOpeningModal((prev) => ({ ...prev, notes: e.target.value }))
                    }
                    placeholder="e.g. Sept-Nov Opening Stock"
                    className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300"
                  />
                </div>
              </div>
            </div>
            <div className="p-3 border-t border-stone-200 flex justify-end gap-2 bg-stone-50">
              <button
                type="button"
                onClick={() => setPostOpeningModal(null)}
                className="min-h-[44px] px-4 rounded-lg border border-stone-300 bg-white font-semibold"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={busyKey === "submit-post-opening"}
                className="min-h-[44px] px-5 rounded-lg bg-tfc-terracotta hover:bg-tfc-oxblood text-tfc-linen font-bold flex items-center gap-1.5 disabled:opacity-60 transition"
              >
                {busyKey === "submit-post-opening" && (
                  <Loader2 className="w-4 h-4 animate-spin" />
                )}
                <span>
                  {busyKey === "submit-post-opening" ? "Posting..." : "Confirm & Post to Zoho"}
                </span>
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  );
}
