import { BookOpen, Clock, FileText, Loader2, Package, User, Wallet, Warehouse, X } from "lucide-react";
import { UNIT_OPTIONS, emptyLoadLine, fmtQty } from "./inventoryUtils";

export default function LoadStockModal({
  loadModal,
  setLoadModal,
  modalErr,
  busyKey,
  items,
  categories,
  accounts,
  vendors,
  activeOrders,
  openOrderMaterialsByProject,
  updateLoadLine,
  onSubmit,
}) {
  if (!loadModal) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/40 p-2 sm:p-4">
      <form
        onSubmit={onSubmit}
        className="bg-white w-full max-w-2xl rounded-xl border border-stone-200 shadow-2xl max-h-[90vh] flex flex-col overflow-hidden"
      >
        <div className="px-4 py-3 border-b border-stone-200 flex items-center justify-between">
          <h3 className="font-bold text-sm text-stone-900">
            Load Stock / Gate-In Delivery
          </h3>
          <button
            type="button"
            onClick={() => setLoadModal(null)}
            className="min-h-[40px] min-w-[40px] flex items-center justify-center rounded-lg hover:bg-stone-100"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-4 overflow-y-auto space-y-3 text-xs">
          {modalErr && (
            <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 font-semibold">
              {modalErr}
            </div>
          )}

          {/* Settlement Mode Tabs */}
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-1.5">
            {[
              { id: "paid_now", label: "Paid Now", icon: Wallet },
              { id: "vendor_udhaar", label: "Vendor Udhaar", icon: FileText },
              { id: "opening_balance", label: "Opening Stock", icon: Warehouse },
              { id: "manual", label: "Manual (Zoho)", icon: BookOpen },
              { id: "rate_pending", label: "Rate Pending", icon: Clock },
            ].map((m) => {
              const Icon = m.icon;
              return (
                <button
                  key={m.id}
                  type="button"
                  onClick={() =>
                    setLoadModal((prev) => ({
                      ...prev,
                      settlement_mode: m.id,
                      lines:
                        m.id === "opening_balance"
                          ? prev.lines.map((ln) => ({
                              ...ln,
                              destination: "stock",
                              project_id: "",
                              item_id: "",
                              matched_item_material_id: "",
                            }))
                          : prev.lines,
                    }))
                  }
                  className={`min-h-[42px] px-2 rounded-lg border font-bold flex items-center justify-center gap-1.5 ${
                    loadModal.settlement_mode === m.id
                      ? m.id === "opening_balance"
                        ? "bg-tfc-terracotta text-tfc-linen border-tfc-terracotta"
                        : "bg-tfc-oxblood text-tfc-linen border-tfc-oxblood"
                      : "bg-stone-50 text-stone-700 border-stone-200"
                  }`}
                >
                  <Icon className="w-3.5 h-3.5 shrink-0" />
                  <span>{m.label}</span>
                </button>
              );
            })}
          </div>

          {loadModal.settlement_mode === "opening_balance" && (
            <div className="p-2.5 rounded-lg bg-tfc-blush border border-tfc-blush-border text-tfc-espresso font-semibold space-y-2">
              <div>
                Saves as draft opening stock only — does not create any Zoho bill or payment entry yet.
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <input
                  value={loadModal.invoice_no}
                  onChange={(e) =>
                    setLoadModal((prev) => ({ ...prev, invoice_no: e.target.value }))
                  }
                  placeholder="Bill / Invoice No. (optional, duplicate checked)"
                  className="min-h-[40px] px-2.5 rounded-lg border border-tfc-blush-border bg-white font-normal"
                />
                <input
                  type="date"
                  value={loadModal.txn_date || ""}
                  onChange={(e) =>
                    setLoadModal((prev) => ({ ...prev, txn_date: e.target.value }))
                  }
                  className="min-h-[40px] px-2.5 rounded-lg border border-tfc-blush-border bg-white font-normal"
                />
              </div>
              <label className="inline-flex items-center gap-2 text-[11px] font-semibold cursor-pointer">
                <input
                  type="checkbox"
                  checked={Boolean(loadModal.allow_duplicate_invoice)}
                  onChange={(e) =>
                    setLoadModal((prev) => ({
                      ...prev,
                      allow_duplicate_invoice: e.target.checked,
                    }))
                  }
                />
                <span>Allow duplicate invoice number if intentionally re-loading</span>
              </label>
            </div>
          )}

          {/* Settlement Header Fields */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
            {loadModal.settlement_mode === "paid_now" && (
              <select
                value={loadModal.payment_account_id}
                onChange={(e) =>
                  setLoadModal((prev) => ({
                    ...prev,
                    payment_account_id: e.target.value,
                  }))
                }
                className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold"
              >
                <option value="">Select Payment Account...</option>
                {accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.display_name}
                  </option>
                ))}
              </select>
            )}

            {(loadModal.settlement_mode === "paid_now" ||
              loadModal.settlement_mode === "vendor_udhaar" ||
              loadModal.settlement_mode === "rate_pending") && (
              <>
                <select
                  value={loadModal.vendor_id}
                  onChange={(e) =>
                    setLoadModal((prev) => ({ ...prev, vendor_id: e.target.value }))
                  }
                  className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold"
                >
                  <option value="">
                    {loadModal.settlement_mode === "vendor_udhaar"
                      ? "Select Supplier (required)..."
                      : "Supplier (optional / type next)..."}
                  </option>
                  {vendors.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.canonical_name}
                    </option>
                  ))}
                </select>
                {!loadModal.vendor_id && (
                  <input
                    value={loadModal.vendor_name}
                    onChange={(e) =>
                      setLoadModal((prev) => ({
                        ...prev,
                        vendor_name: e.target.value,
                      }))
                    }
                    placeholder="Or type supplier name"
                    className="min-h-[44px] px-2.5 rounded-lg border border-stone-300"
                  />
                )}
                <input
                  value={loadModal.invoice_no}
                  onChange={(e) =>
                    setLoadModal((prev) => ({ ...prev, invoice_no: e.target.value }))
                  }
                  placeholder="Bill / Challan No."
                  className="min-h-[44px] px-2.5 rounded-lg border border-stone-300"
                />
              </>
            )}
          </div>

          {/* Lines */}
          <div className="space-y-2.5">
            {loadModal.lines.map((ln, idx) => {
              const selectedOrder = activeOrders.find((o) => o.id === ln.project_id);
              const orderOpenMats = openOrderMaterialsByProject[ln.project_id] || [];
              return (
                <div
                  key={ln.key}
                  className="rounded-lg border border-stone-200 bg-stone-50/70 p-3 space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => updateLoadLine(idx, { destination: "stock" })}
                        className={`min-h-[38px] px-3 rounded-lg font-bold inline-flex items-center gap-1.5 ${
                          ln.destination === "stock"
                            ? "bg-stone-900 text-white"
                            : "bg-white border border-stone-200 text-stone-700"
                        }`}
                      >
                        <Package className="w-3.5 h-3.5 shrink-0" />
                        <span>Workshop Stock</span>
                      </button>
                      {loadModal.settlement_mode !== "opening_balance" && (
                        <button
                          type="button"
                          onClick={() =>
                            updateLoadLine(idx, {
                              destination: "order",
                              project_id: ln.project_id || activeOrders[0]?.id || "",
                            })
                          }
                          className={`min-h-[38px] px-3 rounded-lg font-bold inline-flex items-center gap-1.5 ${
                            ln.destination === "order"
                              ? "bg-tfc-oxblood text-tfc-linen"
                              : "bg-white border border-stone-200 text-stone-700"
                          }`}
                        >
                          <User className="w-3.5 h-3.5 shrink-0" />
                          <span>Customer Order</span>
                        </button>
                      )}
                    </div>
                    {loadModal.lines.length > 1 && (
                      <button
                        type="button"
                        onClick={() =>
                          setLoadModal((prev) => ({
                            ...prev,
                            lines: prev.lines.filter((_, i) => i !== idx),
                          }))
                        }
                        className="text-rose-600 font-bold px-2 py-1"
                      >
                        Remove
                      </button>
                    )}
                  </div>

                  {ln.destination === "stock" ? (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <select
                        value={ln.is_new_sku ? "__new__" : ln.inventory_item_id}
                        onChange={(e) => {
                          const val = e.target.value;
                          if (val === "__new__" || !val) {
                            updateLoadLine(idx, {
                              is_new_sku: val === "__new__",
                              inventory_item_id: "",
                            });
                          } else {
                            const hit = items.find((i) => i.id === val);
                            updateLoadLine(idx, {
                              is_new_sku: false,
                              inventory_item_id: val,
                              material_name: hit?.name || "",
                              category: hit?.category || "ply_wood",
                              unit: hit?.unit || "pcs",
                            });
                          }
                        }}
                        className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold"
                      >
                        <option value="">Select Stock SKU or create new...</option>
                        {items.map((it) => (
                          <option key={it.id} value={it.id}>
                            {it.name} ({fmtQty(it.on_hand_qty)} {it.unit})
                          </option>
                        ))}
                        <option value="__new__">Create new stock SKU</option>
                      </select>

                      {(ln.is_new_sku || !ln.inventory_item_id) && (
                        <input
                          value={ln.material_name}
                          onChange={(e) =>
                            updateLoadLine(idx, {
                              is_new_sku: true,
                              material_name: e.target.value,
                            })
                          }
                          placeholder="New SKU Name (e.g. 18mm Century Ply)"
                          className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                        />
                      )}
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <select
                        value={ln.project_id}
                        onChange={(e) =>
                          updateLoadLine(idx, {
                            project_id: e.target.value,
                            item_id: "",
                            matched_item_material_id: "",
                            fulfill_manual: false,
                          })
                        }
                        className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold"
                      >
                        <option value="">Select Customer Order...</option>
                        {activeOrders.map((o) => (
                          <option key={o.id} value={o.id}>
                            #{o.project_code} · {o.customer_name}
                          </option>
                        ))}
                      </select>

                      <input
                        value={ln.material_name}
                        onChange={(e) =>
                          updateLoadLine(idx, {
                            material_name: e.target.value,
                            fulfill_manual: false,
                          })
                        }
                        placeholder="Received Material (e.g. Walnut Charcoal Louver)"
                        className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                      />

                      <select
                        value={ln.matched_item_material_id}
                        onChange={(e) => {
                          const mid = e.target.value;
                          const matchOl = orderOpenMats.find((ol) => ol.material_id === mid);
                          updateLoadLine(idx, {
                            matched_item_material_id: mid,
                            fulfill_manual: true,
                            ...(matchOl ? { item_id: matchOl.item_id || "" } : {}),
                          });
                        }}
                        className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                      >
                        <option value="">
                          New / unlisted material (mark In Shop)
                        </option>
                        {orderOpenMats.map((ol) => (
                          <option key={ol.material_id} value={ol.material_id}>
                            Fulfills: {ol.material_name} ({fmtQty(ol.quantity)} {ol.unit} ·{" "}
                            {ol.item_name})
                          </option>
                        ))}
                      </select>

                      {!ln.matched_item_material_id && (
                        <select
                          value={ln.item_id}
                          onChange={(e) => updateLoadLine(idx, { item_id: e.target.value })}
                          className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                        >
                          <option value="">Order-Wide (no specific item)</option>
                          {(selectedOrder?.items || []).map((oi) => (
                            <option key={oi.id} value={oi.id}>
                              Item: {oi.item_name}
                            </option>
                          ))}
                        </select>
                      )}
                    </div>
                  )}

                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    <input
                      type="number"
                      min="0.01"
                      step="any"
                      value={ln.quantity}
                      onChange={(e) => updateLoadLine(idx, { quantity: e.target.value })}
                      placeholder="Qty"
                      className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-bold tabular-nums"
                    />
                    <select
                      value={ln.unit}
                      onChange={(e) => updateLoadLine(idx, { unit: e.target.value })}
                      className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                    >
                      {UNIT_OPTIONS.map((u) => (
                        <option key={u} value={u}>
                          {u}
                        </option>
                      ))}
                    </select>
                    <select
                      value={ln.category}
                      onChange={(e) => updateLoadLine(idx, { category: e.target.value })}
                      className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                    >
                      {categories.map((c) => (
                        <option key={c.code} value={c.code}>
                          {c.label}
                        </option>
                      ))}
                    </select>
                    {loadModal.settlement_mode !== "rate_pending" ? (
                      <input
                        type="number"
                        min="0"
                        step="any"
                        required
                        value={ln.unit_rate_inr}
                        onChange={(e) =>
                          updateLoadLine(idx, { unit_rate_inr: e.target.value })
                        }
                        placeholder="Rate ₹ / unit"
                        className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-bold tabular-nums"
                      />
                    ) : (
                      <div className="min-h-[44px] px-2.5 rounded-lg bg-amber-50 border border-amber-200 flex items-center text-[11px] font-semibold text-amber-900">
                        Rate Pending
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
            <button
              type="button"
              onClick={() =>
                setLoadModal((prev) => ({
                  ...prev,
                  lines: [...prev.lines, emptyLoadLine("stock")],
                }))
              }
              className="min-h-[40px] px-3 rounded-lg border border-dashed border-stone-300 text-stone-700 font-bold w-full"
            >
              Add Another Line (Mix Stock &amp; Customer Items)
            </button>
          </div>

          <input
            value={loadModal.notes}
            onChange={(e) =>
              setLoadModal((prev) => ({ ...prev, notes: e.target.value }))
            }
            placeholder="Notes (optional)"
            className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300"
          />
        </div>

        <div className="p-3 border-t border-stone-200 flex justify-end gap-2 bg-stone-50">
          <button
            type="button"
            onClick={() => setLoadModal(null)}
            className="min-h-[44px] px-4 rounded-lg border border-stone-300 bg-white text-xs font-semibold"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={busyKey === "submit-load"}
            className="min-h-[44px] px-5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center gap-1.5 disabled:opacity-60 transition"
          >
            {busyKey === "submit-load" && (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            )}
            <span>{busyKey === "submit-load" ? "Saving..." : "Confirm & Post"}</span>
          </button>
        </div>
      </form>
    </div>
  );
}
