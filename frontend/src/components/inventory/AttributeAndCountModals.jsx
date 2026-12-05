import { BookOpen, Loader2, SlidersHorizontal, Warehouse, X } from "lucide-react";
import { formatINR } from "../../lib/format";
import { fmtQty } from "./inventoryUtils";

export default function AttributeAndCountModals({
  attrModal,
  setAttrModal,
  countModal,
  setCountModal,
  modalErr,
  busyKey,
  items,
  activeOrders,
  openOrderMaterialsByProject,
  onSubmitAttribute,
  onSubmitCountAdjust,
}) {
  return (
    <>
      {attrModal && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/40 p-2 sm:p-4">
          <form
            onSubmit={onSubmitAttribute}
            className="bg-white w-full max-w-md rounded-xl border border-stone-200 shadow-2xl overflow-hidden text-xs"
          >
            <div className="px-4 py-3 border-b border-stone-200 flex items-center justify-between">
              <h3 className="font-bold text-sm text-stone-900">
                Issue Stock to Customer Order
              </h3>
              <button
                type="button"
                onClick={() => setAttrModal(null)}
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

              <select
                value={attrModal.inventory_item_id}
                onChange={(e) =>
                  setAttrModal((prev) => ({
                    ...prev,
                    inventory_item_id: e.target.value,
                  }))
                }
                className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold"
              >
                <option value="">Select SKU...</option>
                {items
                  .filter((i) => Number(i.on_hand_qty || 0) > 0)
                  .map((i) => (
                    <option key={i.id} value={i.id}>
                      {i.name} ({fmtQty(i.on_hand_qty)} {i.unit} @ {formatINR(i.avg_unit_cost_inr)})
                    </option>
                  ))}
              </select>

              <select
                value={attrModal.project_id}
                onChange={(e) =>
                  setAttrModal((prev) => ({
                    ...prev,
                    project_id: e.target.value,
                    item_id: "",
                    item_material_id: "",
                  }))
                }
                className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold"
              >
                <option value="">Select Customer Order...</option>
                {activeOrders.map((o) => (
                  <option key={o.id} value={o.id}>
                    #{o.project_code} · {o.customer_name}
                  </option>
                ))}
              </select>

              <select
                value={attrModal.item_id}
                onChange={(e) =>
                  setAttrModal((prev) => ({ ...prev, item_id: e.target.value }))
                }
                className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
              >
                <option value="">Order-Wide (no specific furniture item)</option>
                {(
                  activeOrders.find((o) => o.id === attrModal.project_id)?.items || []
                ).map((oi) => (
                  <option key={oi.id} value={oi.id}>
                    Item: {oi.item_name}
                  </option>
                ))}
              </select>

              {(openOrderMaterialsByProject[attrModal.project_id] || []).length > 0 && (
                <select
                  value={attrModal.item_material_id}
                  onChange={(e) => {
                    const mid = e.target.value;
                    const ol = (
                      openOrderMaterialsByProject[attrModal.project_id] || []
                    ).find((r) => r.material_id === mid);
                    setAttrModal((prev) => ({
                      ...prev,
                      item_material_id: mid,
                      ...(ol ? { item_id: ol.item_id || "" } : {}),
                    }));
                  }}
                  className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                >
                  <option value="">
                    Fulfills Open Line: Auto-match or Add New
                  </option>
                  {(openOrderMaterialsByProject[attrModal.project_id] || []).map(
                    (ol) => (
                      <option key={ol.material_id} value={ol.material_id}>
                        Fulfills: {ol.material_name} ({fmtQty(ol.quantity)}{" "}
                        {ol.unit} · {ol.item_name})
                      </option>
                    )
                  )}
                </select>
              )}

              <input
                type="number"
                min="0.01"
                max={
                  items.find((i) => i.id === attrModal.inventory_item_id)?.on_hand_qty ||
                  undefined
                }
                step="any"
                required
                value={attrModal.quantity}
                onChange={(e) =>
                  setAttrModal((prev) => ({ ...prev, quantity: e.target.value }))
                }
                placeholder="Quantity to Pull"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 font-bold tabular-nums"
              />

              {(() => {
                const s = items.find((i) => i.id === attrModal.inventory_item_id);
                if (!s) return null;
                const estCogs = Number(attrModal.quantity || 0) * Number(s.avg_unit_cost_inr || 0);
                return (
                  <div className="text-[11px] text-stone-600 flex items-center justify-between px-1 tabular-nums">
                    <span>
                      Available: <b>{fmtQty(s.on_hand_qty)} {s.unit}</b>
                    </span>
                    <span>
                      Est. Order Cost: <b>{formatINR(estCogs)}</b>
                    </span>
                  </div>
                );
              })()}

              <input
                value={attrModal.notes}
                onChange={(e) =>
                  setAttrModal((prev) => ({ ...prev, notes: e.target.value }))
                }
                placeholder="Notes (optional)"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300"
              />
            </div>

            <div className="p-3 border-t border-stone-200 flex justify-end gap-2 bg-stone-50">
              <button
                type="button"
                onClick={() => setAttrModal(null)}
                className="min-h-[44px] px-4 rounded-lg border border-stone-300 bg-white font-semibold"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={busyKey === "submit-attr"}
                className="min-h-[44px] px-5 rounded-lg bg-emerald-700 text-white font-bold flex items-center gap-1.5 disabled:opacity-60"
              >
                {busyKey === "submit-attr" && (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                )}
                <span>{busyKey === "submit-attr" ? "Pulling..." : "Pull & Sync to Zoho"}</span>
              </button>
            </div>
          </form>
        </div>
      )}

      {countModal && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/40 p-2 sm:p-4">
          <form
            onSubmit={onSubmitCountAdjust}
            className="bg-white w-full max-w-sm rounded-xl border border-stone-200 shadow-2xl overflow-hidden text-xs"
          >
            <div className="px-4 py-3 border-b border-stone-200 flex items-center justify-between">
              <h3 className="font-bold text-sm text-stone-900 flex items-center gap-1.5">
                <SlidersHorizontal className="w-4 h-4 text-tfc-oxblood" />
                <span>Physical Count Adjust</span>
              </h3>
              <button
                type="button"
                onClick={() => setCountModal(null)}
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
              <div className="grid grid-cols-2 gap-1.5">
                {[
                  { id: "opening_balance", label: "Opening Stock Adjust (No Zoho entry)", icon: Warehouse },
                  { id: "live_cogs", label: "Live Count Adjust (Posts to Zoho)", icon: BookOpen },
                ].map((m) => {
                  const Icon = m.icon;
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() =>
                        setCountModal((prev) => ({ ...prev, adjust_mode: m.id }))
                      }
                      className={`min-h-[44px] px-2.5 py-1.5 rounded-lg border font-bold text-[11px] leading-tight flex items-center gap-1.5 text-left ${
                        countModal.adjust_mode === m.id
                          ? m.id === "opening_balance"
                            ? "bg-tfc-terracotta text-tfc-linen border-tfc-terracotta"
                            : "bg-tfc-espresso text-tfc-linen border-tfc-espresso"
                          : "bg-stone-50 text-stone-700 border-stone-200"
                      }`}
                    >
                      <Icon className="w-3.5 h-3.5 shrink-0" />
                      <span>{m.label}</span>
                    </button>
                  );
                })}
              </div>
              <div className="p-2.5 rounded-lg bg-stone-50 border border-stone-200">
                <div className="font-bold text-stone-900">{countModal.sku.name}</div>
                <div className="text-stone-600 mt-0.5 tabular-nums">
                  Current Book Qty: <b>{fmtQty(countModal.sku.on_hand_qty)} {countModal.sku.unit}</b>
                </div>
              </div>
              <input
                type="number"
                min="0"
                step="any"
                value={countModal.actual_qty}
                onChange={(e) =>
                  setCountModal((prev) => ({ ...prev, actual_qty: e.target.value }))
                }
                placeholder="Actual Physical Qty in Godown"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 font-bold tabular-nums"
              />
              {(() => {
                const deltaQty = Number(countModal.actual_qty || 0) - Number(countModal.sku.on_hand_qty || 0);
                const rate = Number(countModal.sku.avg_unit_cost_inr || countModal.sku.last_purchase_rate_inr || 0);
                const valDelta = Math.abs(deltaQty) * rate;
                return (
                  <div className="text-[11px] text-stone-600 flex items-center justify-between px-1 tabular-nums">
                    <span>
                      Qty Δ: <b>{deltaQty >= 0 ? "+" : ""}{fmtQty(deltaQty)} {countModal.sku.unit}</b>
                    </span>
                    <span>
                      Est. {countModal.adjust_mode === "opening_balance" ? "Opening Δ" : "Zoho Adjust"}:{" "}
                      <b>{deltaQty < 0 ? "-" : "+"}{formatINR(valDelta)}</b>
                    </span>
                  </div>
                );
              })()}
              <input
                value={countModal.notes}
                onChange={(e) =>
                  setCountModal((prev) => ({ ...prev, notes: e.target.value }))
                }
                placeholder={
                  countModal.adjust_mode === "opening_balance"
                    ? "Note (e.g. material used before opening count)"
                    : "Reason (e.g. shrinkage, floor consumable)"
                }
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300"
              />
            </div>
            <div className="p-3 border-t border-stone-200 flex justify-end gap-2 bg-stone-50">
              <button
                type="button"
                onClick={() => setCountModal(null)}
                className="min-h-[44px] px-4 rounded-lg border border-stone-300 bg-white font-semibold"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={busyKey === "submit-count"}
                className={`min-h-[44px] px-4 rounded-lg text-tfc-linen font-bold flex items-center gap-1.5 disabled:opacity-60 transition ${
                  countModal.adjust_mode === "opening_balance"
                    ? "bg-tfc-terracotta hover:bg-tfc-oxblood"
                    : "bg-tfc-espresso hover:bg-tfc-oxblood"
                }`}
              >
                {busyKey === "submit-count" && (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                )}
                <span>
                  {busyKey === "submit-count"
                    ? "Saving..."
                    : countModal.adjust_mode === "opening_balance"
                    ? "Save Opening Qty"
                    : "Update & Post to Zoho"}
                </span>
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  );
}
