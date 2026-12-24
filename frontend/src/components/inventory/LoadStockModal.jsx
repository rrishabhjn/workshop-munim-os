import { BookOpen, Clock, FileText, Loader2, Package, User, Wallet, Warehouse } from "lucide-react";
import Field from "../ui/Field";
import ModalShell from "../ui/ModalShell";
import { UNIT_OPTIONS, emptyLoadLine, fmtQty } from "./inventoryUtils";
import { formatINR } from "../../lib/format";
import { GST_OPTIONS, computeLoadPricingPreview } from "./inventoryPricing";
import LoadSplitFreightSection from "./LoadSplitFreightSection";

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

  const pricingPreview = computeLoadPricingPreview(loadModal.lines, {
    billSplitPct: loadModal.split_mode === "cash_inr" ? 100 : loadModal.bill_split_pct,
    cashAddonInr: loadModal.split_mode === "cash_inr" ? loadModal.cash_addon_inr : null,
    externalFreightInr: loadModal.external_freight_inr,
  });
  const splitActive = Boolean(pricingPreview.totals.has_split);

  function handleVendorSelect(vid) {
    const v = vendors.find((row) => row.id === vid);
    const vPct = Number(v?.default_bill_split_pct || 100);
    setLoadModal((prev) => {
      const hasPreset = [100, 60, 50, 40].includes(vPct);
      const nextSplitMode = vPct < 100 ? (hasPreset ? String(vPct) : "custom") : "100";
      const nextLines =
        vPct < 100
          ? prev.lines.map((ln) =>
              !ln.gst_touched && Number(ln.gst_pct || 0) === 0 ? { ...ln, gst_pct: "18" } : ln
            )
          : prev.lines;
      return {
        ...prev,
        vendor_id: vid,
        ...(vid
          ? {
              bill_split_pct: vPct,
              split_mode: nextSplitMode,
              cash_addon_inr: "",
              split_from_vendor_default: vPct < 100,
              settlement_mode:
                vPct < 100 && prev.settlement_mode === "paid_now"
                  ? "vendor_udhaar"
                  : prev.settlement_mode,
              lines: nextLines,
            }
          : { split_from_vendor_default: false }),
      };
    });
  }

  return (
    <ModalShell
      open={Boolean(loadModal)}
      onClose={() => setLoadModal(null)}
      title="Load Stock / Gate-In Delivery"
      maxWidth="max-w-2xl"
      onSubmit={onSubmit}
      footer={
        <>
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
        </>
      }
    >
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
                <Field label="Bill / Invoice No." hint="Optional, duplicate checked">
                  <input
                    value={loadModal.invoice_no}
                    onChange={(e) =>
                      setLoadModal((prev) => ({ ...prev, invoice_no: e.target.value }))
                    }
                    placeholder="Bill / Invoice No."
                    className="w-full min-h-[40px] px-2.5 rounded-lg border border-tfc-blush-border bg-white font-normal"
                  />
                </Field>
                <Field label="Opening Date">
                  <input
                    type="date"
                    value={loadModal.txn_date || ""}
                    onChange={(e) =>
                      setLoadModal((prev) => ({ ...prev, txn_date: e.target.value }))
                    }
                    className="w-full min-h-[40px] px-2.5 rounded-lg border border-tfc-blush-border bg-white font-normal"
                  />
                </Field>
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
              <Field label="Payment Account" required>
                <select
                  value={loadModal.payment_account_id}
                  onChange={(e) =>
                    setLoadModal((prev) => ({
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

            {(loadModal.settlement_mode === "paid_now" ||
              loadModal.settlement_mode === "vendor_udhaar" ||
              loadModal.settlement_mode === "rate_pending") && (
              <>
                <Field
                  label="Supplier"
                  required={loadModal.settlement_mode === "vendor_udhaar"}
                >
                  <select
                    value={loadModal.vendor_id}
                    onChange={(e) => handleVendorSelect(e.target.value)}
                    className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold"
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
                </Field>
                {!loadModal.vendor_id && (
                  <Field label="Or Type Supplier Name">
                    <input
                      value={loadModal.vendor_name}
                      onChange={(e) =>
                        setLoadModal((prev) => ({
                          ...prev,
                          vendor_name: e.target.value,
                        }))
                      }
                      placeholder="Supplier name"
                      className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300"
                    />
                  </Field>
                )}
                <Field label="Bill / Challan No.">
                  <input
                    value={loadModal.invoice_no}
                    onChange={(e) =>
                      setLoadModal((prev) => ({ ...prev, invoice_no: e.target.value }))
                    }
                    placeholder="Bill / Challan No."
                    className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300"
                  />
                </Field>
              </>
            )}
          </div>

          <LoadSplitFreightSection
            loadModal={loadModal}
            setLoadModal={setLoadModal}
            accounts={accounts}
            pricingPreview={pricingPreview}
          />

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
                      <Field label="Stock SKU" required>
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
                          className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold"
                        >
                          <option value="">Select Stock SKU or create new...</option>
                          {items.map((it) => (
                            <option key={it.id} value={it.id}>
                              {it.name} ({fmtQty(it.on_hand_qty)} {it.unit})
                            </option>
                          ))}
                          <option value="__new__">Create new stock SKU</option>
                        </select>
                      </Field>

                      {(ln.is_new_sku || !ln.inventory_item_id) && (
                        <Field label="New SKU Name" required>
                          <input
                            value={ln.material_name}
                            onChange={(e) =>
                              updateLoadLine(idx, {
                                is_new_sku: true,
                                material_name: e.target.value,
                              })
                            }
                            placeholder="e.g. 18mm Century Ply"
                            className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                          />
                        </Field>
                      )}
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <Field label="Customer Order" required>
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
                          className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold"
                        >
                          <option value="">Select Customer Order...</option>
                          {activeOrders.map((o) => (
                            <option key={o.id} value={o.id}>
                              #{o.project_code} · {o.customer_name}
                            </option>
                          ))}
                        </select>
                      </Field>

                      <Field label="Received Material" required>
                        <input
                          value={ln.material_name}
                          onChange={(e) =>
                            updateLoadLine(idx, {
                              material_name: e.target.value,
                              fulfill_manual: false,
                            })
                          }
                          placeholder="e.g. Walnut Charcoal Louver"
                          className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                        />
                      </Field>

                      <Field label="Matching Order Requirement">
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
                          className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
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
                      </Field>

                      {!ln.matched_item_material_id && (
                        <Field label="Order Item">
                          <select
                            value={ln.item_id}
                            onChange={(e) => updateLoadLine(idx, { item_id: e.target.value })}
                            className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                          >
                            <option value="">Order-Wide (no specific item)</option>
                            {(selectedOrder?.items || []).map((oi) => (
                              <option key={oi.id} value={oi.id}>
                                Item: {oi.item_name}
                              </option>
                            ))}
                          </select>
                        </Field>
                      )}
                    </div>
                  )}

                  <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                    <Field label="Qty" required>
                      <input
                        type="number"
                        min="0.01"
                        step="any"
                        value={ln.quantity}
                        onChange={(e) => updateLoadLine(idx, { quantity: e.target.value })}
                        placeholder="Qty"
                        className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-bold tabular-nums"
                      />
                    </Field>
                    <Field label="Unit">
                      <select
                        value={ln.unit}
                        onChange={(e) => updateLoadLine(idx, { unit: e.target.value })}
                        className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                      >
                        {UNIT_OPTIONS.map((u) => (
                          <option key={u} value={u}>
                            {u}
                          </option>
                        ))}
                      </select>
                    </Field>
                    <Field label="Category">
                      <select
                        value={ln.category}
                        onChange={(e) => updateLoadLine(idx, { category: e.target.value })}
                        className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white"
                      >
                        {categories.map((c) => (
                          <option key={c.code} value={c.code}>
                            {c.label}
                          </option>
                        ))}
                      </select>
                    </Field>
                    {loadModal.settlement_mode !== "rate_pending" ? (
                      <>
                        <Field label="GST %">
                          <select
                            value={String(ln.gst_pct ?? 0)}
                            onChange={(e) =>
                              updateLoadLine(idx, { gst_pct: e.target.value, gst_touched: true })
                            }
                            className="w-full min-h-[44px] px-2 rounded-lg border border-stone-300 bg-white tabular-nums"
                          >
                            {GST_OPTIONS.map((g) => (
                              <option key={g} value={String(g)}>
                                {g === 0 ? "0% (Final)" : `${g}%`}
                              </option>
                            ))}
                          </select>
                        </Field>
                        <Field label={splitActive || Number(ln.gst_pct || 0) > 0 ? "Pre-GST Rate (₹)" : "Rate (₹ / unit)"} required>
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
                            className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white font-bold tabular-nums"
                          />
                        </Field>
                      </>
                    ) : (
                      <Field label="Rate Status">
                        <div className="w-full min-h-[44px] px-2.5 rounded-lg bg-amber-50 border border-amber-200 flex items-center text-[11px] font-semibold text-amber-900">
                          Rate Pending
                        </div>
                      </Field>
                    )}
                  </div>
                  {loadModal.settlement_mode !== "rate_pending" &&
                    Number(ln.unit_rate_inr || 0) > 0 &&
                    (pricingPreview.totals.has_split ||
                      pricingPreview.totals.has_freight ||
                      Number(ln.gst_pct || 0) > 0) && (() => {
                      const pl = pricingPreview.perLine[idx];
                      return (
                        <div className="rounded bg-white/90 border border-stone-200 px-2.5 py-1.5 text-[11px] text-stone-600 tabular-nums flex flex-wrap items-center justify-between gap-1.5">
                          <span>
                            Bill {formatINR(pl.billed_inr)}
                            {pl.cash_addon_inr > 0 ? ` + Cash ${formatINR(pl.cash_addon_inr)}` : ""}
                            {pl.external_freight_share_inr > 0 ? ` + Frt ${formatINR(pl.external_freight_share_inr)}` : ""}
                          </span>
                          <span className="font-bold text-stone-900">
                            Final {formatINR(pl.final_unit_rate_inr)}/{ln.unit}
                          </span>
                        </div>
                      );
                    })()}
                </div>
              );
            })}
            <button
              type="button"
              onClick={() =>
                setLoadModal((prev) => ({
                  ...prev,
                  lines: [
                    ...prev.lines,
                    {
                      ...emptyLoadLine("stock"),
                      gst_pct: prev.split_mode && prev.split_mode !== "100" ? "18" : "0",
                    },
                  ],
                }))
              }
              className="min-h-[40px] px-3 rounded-lg border border-dashed border-stone-300 text-stone-700 font-bold w-full"
            >
              Add Another Line (Mix Stock &amp; Customer Items)
            </button>
          </div>

          <Field label="Notes (optional)">
            <input
              value={loadModal.notes}
              onChange={(e) =>
                setLoadModal((prev) => ({ ...prev, notes: e.target.value }))
              }
              placeholder="Any delivery or bill notes"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300"
            />
          </Field>
    </ModalShell>
  );
}
