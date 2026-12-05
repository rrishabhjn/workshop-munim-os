import { CheckCircle2, ClipboardCheck, Loader2 } from "lucide-react";
import { formatINR } from "../../lib/format";
import Field from "../ui/Field";
import ModalShell from "../ui/ModalShell";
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
        <ModalShell
          open
          onClose={() => setSkuModal(null)}
          title={skuModal.sku_id ? "Edit Stock SKU" : "Add Standing Stock SKU"}
          maxWidth="max-w-md"
          bodyClassName="space-y-2.5"
          onSubmit={onSubmitSku}
          footer={
            <>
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
            </>
          }
        >
          {modalErr && (
            <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 font-semibold">
              {modalErr}
            </div>
          )}
              <Field label="SKU Name" required>
                <input
                  value={skuModal.name}
                  onChange={(e) =>
                    setSkuModal((prev) => ({ ...prev, name: e.target.value }))
                  }
                  placeholder="e.g. 18mm HDHMR Ply, Ebco Soft Close Hinges"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 font-semibold"
                  required
                />
              </Field>
              <div className="grid grid-cols-2 gap-2">
                <Field label="Category">
                  <select
                    value={skuModal.category}
                    onChange={(e) =>
                      setSkuModal((prev) => ({ ...prev, category: e.target.value }))
                    }
                    className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                  >
                    {categories.map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Unit">
                  <select
                    value={skuModal.unit}
                    onChange={(e) =>
                      setSkuModal((prev) => ({ ...prev, unit: e.target.value }))
                    }
                    className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                  >
                    {UNIT_OPTIONS.map((u) => (
                      <option key={u} value={u}>
                        {u}
                      </option>
                    ))}
                  </select>
                </Field>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <Field label="Min Alert Qty">
                  <input
                    type="number"
                    min="0"
                    step="any"
                    value={skuModal.min_stock_qty}
                    onChange={(e) =>
                      setSkuModal((prev) => ({ ...prev, min_stock_qty: e.target.value }))
                    }
                    placeholder="Min Alert Qty"
                    className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 tabular-nums"
                  />
                </Field>
                {!skuModal.sku_id && (
                  <Field label="Default Cost (₹)" hint="Optional">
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
                      placeholder="Optional"
                      className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 tabular-nums"
                    />
                  </Field>
                )}
              </div>
              <Field label="Hinglish Nicknames" hint="Comma-separated">
                <input
                  value={skuModal.aliasesText}
                  onChange={(e) =>
                    setSkuModal((prev) => ({ ...prev, aliasesText: e.target.value }))
                  }
                  placeholder="e.g. kabje, soft close"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300"
                />
              </Field>
        </ModalShell>
      )}

      {rateModal && (
        <ModalShell
          open
          onClose={() => setRateModal(null)}
          title="Enter Rate (Sync to Zoho)"
          icon={ClipboardCheck}
          maxWidth="max-w-md"
          onSubmit={onSubmitRate}
          footer={
            <>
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
                className="min-h-[44px] px-5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold flex items-center gap-1 disabled:opacity-60 transition"
              >
                {busyKey === "submit-rate" ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <CheckCircle2 className="w-4 h-4" />
                )}
                <span>{busyKey === "submit-rate" ? "Syncing..." : "Save & Sync Zoho"}</span>
              </button>
            </>
          }
        >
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

              <Field label="Unit Rate (₹)" required>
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
              </Field>

              {rateModal.settlement_mode === "paid_now" && (
                <Field label="Payment Account" required>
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
                </Field>
              )}

              {(rateModal.settlement_mode === "vendor_udhaar" ||
                rateModal.settlement_mode === "paid_now") && (
                <div className="space-y-2">
                  <div className="grid grid-cols-2 gap-2">
                    <Field
                      label="Supplier"
                      required={rateModal.settlement_mode === "vendor_udhaar"}
                    >
                      <select
                        value={rateModal.vendor_id}
                        onChange={(e) =>
                          setRateModal((prev) => ({ ...prev, vendor_id: e.target.value }))
                        }
                        className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                      >
                        <option value="">Select Supplier...</option>
                        {vendors.map((v) => (
                          <option key={v.id} value={v.id}>
                            {v.canonical_name}
                          </option>
                        ))}
                      </select>
                    </Field>
                    <Field label="Bill / Invoice No.">
                      <input
                        value={rateModal.invoice_no}
                        onChange={(e) =>
                          setRateModal((prev) => ({ ...prev, invoice_no: e.target.value }))
                        }
                        placeholder="Bill / Invoice No."
                        className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300"
                      />
                    </Field>
                  </div>
                  {!rateModal.vendor_id && (
                    <Field label="Or Type Supplier Name">
                      <input
                        value={rateModal.vendor_name}
                        onChange={(e) =>
                          setRateModal((prev) => ({ ...prev, vendor_name: e.target.value }))
                        }
                        placeholder="Supplier name"
                        className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300"
                      />
                    </Field>
                  )}
                </div>
              )}
        </ModalShell>
      )}

      {postOpeningModal && (
        <ModalShell
          open
          onClose={() => setPostOpeningModal(null)}
          title="Post Opening Stock to Zoho Books"
          maxWidth="max-w-lg"
          onSubmit={onSubmitPostOpening}
          footer={
            <>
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
                className="min-h-[44px] px-5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold flex items-center gap-1.5 disabled:opacity-60 transition"
              >
                {busyKey === "submit-post-opening" && (
                  <Loader2 className="w-4 h-4 animate-spin" />
                )}
                <span>
                  {busyKey === "submit-post-opening" ? "Posting..." : "Confirm & Post to Zoho"}
                </span>
              </button>
            </>
          }
        >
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
        </ModalShell>
      )}
    </>
  );
}
