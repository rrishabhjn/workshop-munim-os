import { useEffect, useMemo, useState } from "react";
import { ArrowRightLeft, ExternalLink, IndianRupee, Package, Search } from "lucide-react";
import { formatDate, formatINR } from "../../lib/format";
import { matchesSearchQuery } from "../../lib/search";
import { fmtQty } from "./inventoryUtils";

const STATUS_BADGE = {
  needed: { label: "To Order", cls: "bg-amber-100 text-amber-950" },
  ordered: { label: "Ordered", cls: "bg-sky-100 text-sky-900" },
  in_shop: { label: "In Shop", cls: "bg-emerald-100 text-emerald-900" },
};

export default function OrderInventoryTab({
  orderInventory = [],
  accounts = [],
  onOpenOrder,
  openAttributeModal,
  setModalErr,
  setRateModal,
}) {
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("active");
  const [selectedPid, setSelectedPid] = useState("");

  const filteredOrders = useMemo(() => {
    return (orderInventory || []).filter((o) => {
      if (statusFilter === "active" && o.status !== "active") return false;
      if (statusFilter === "completed" && o.status !== "completed") return false;
      const matFields = (o.materials || []).flatMap((m) => [
        m.material_name,
        m.item_name,
      ]);
      return matchesSearchQuery(search, [
        o.customer_name,
        o.project_code,
        o.site_area_landmark,
        ...matFields,
      ]);
    });
  }, [orderInventory, search, statusFilter]);

  useEffect(() => {
    if (!filteredOrders.length) {
      if (selectedPid) setSelectedPid("");
      return;
    }
    if (!filteredOrders.some((o) => o.project_id === selectedPid)) {
      setSelectedPid(filteredOrders[0].project_id);
    }
  }, [filteredOrders, selectedPid]);

  const selected = useMemo(
    () => filteredOrders.find((o) => o.project_id === selectedPid) || filteredOrders[0] || null,
    [filteredOrders, selectedPid]
  );

  function openRateForMovement(mv) {
    if (!mv) return;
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
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 text-stone-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search customer, #PRJ code, material..."
            className="w-full min-h-[44px] pl-9 pr-3 rounded-lg border border-stone-200 bg-white text-xs"
          />
        </div>
        <div className="flex items-center gap-1 bg-white p-1 rounded-lg border border-stone-200">
          {[
            { id: "active", label: "Active" },
            { id: "completed", label: "Completed" },
            { id: "all", label: "All" },
          ].map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => setStatusFilter(f.id)}
              className={`min-h-[36px] px-3 rounded-md text-xs font-bold transition ${
                statusFilter === f.id
                  ? "bg-tfc-oxblood text-tfc-linen"
                  : "text-stone-600 hover:bg-stone-100"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      {filteredOrders.length === 0 ? (
        <div className="bg-white rounded-lg border border-stone-200 p-8 text-center space-y-2">
          <Package className="w-8 h-8 text-stone-400 mx-auto" />
          <div className="text-sm font-bold text-stone-800">No Matching Customer Orders</div>
          <p className="text-xs text-stone-500">
            Pull stock or Gate-In materials to a customer order to track assigned inventory costs.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 items-start">
          {/* Customer Order List */}
          <div className="lg:col-span-4 bg-white rounded-lg border border-stone-200 divide-y divide-stone-100 max-h-[520px] overflow-y-auto">
            {filteredOrders.map((o) => {
              const isSel = selected?.project_id === o.project_id;
              return (
                <button
                  key={o.project_id}
                  type="button"
                  onClick={() => setSelectedPid(o.project_id)}
                  className={`w-full text-left px-3.5 py-3 flex items-center justify-between gap-2 transition ${
                    isSel
                      ? "bg-tfc-blush/80 border-l-4 border-tfc-oxblood"
                      : "hover:bg-stone-50"
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="text-[11px] font-mono font-bold text-tfc-oxblood">
                        #{o.project_code}
                      </span>
                      {o.status !== "active" && (
                        <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-stone-100 text-stone-600 capitalize">
                          {o.status}
                        </span>
                      )}
                    </div>
                    <div className="font-bold text-xs text-stone-900 truncate mt-0.5">
                      {o.customer_name}
                    </div>
                    <div className="text-[11px] text-stone-500 mt-0.5 tabular-nums">
                      {(o.materials || []).length} material line(s)
                    </div>
                  </div>
                  <div className="text-right shrink-0 space-y-0.5">
                    <div className="font-bold text-xs text-stone-900 tabular-nums">
                      {formatINR(o.actual_total_inr)}
                    </div>
                    {o.rate_pending_count > 0 && (
                      <div className="text-[10px] font-bold text-rose-700 bg-rose-100 px-1.5 py-0.5 rounded tabular-nums">
                        {o.rate_pending_count} Rate Pending
                      </div>
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          {/* Selected Order Inventory Detail */}
          {selected && (
            <div className="lg:col-span-8 bg-white rounded-lg border border-stone-200 overflow-hidden">
              <div className="p-4 border-b border-stone-200 flex flex-wrap items-center justify-between gap-2 bg-stone-50/70">
                <div className="space-y-0.5">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-xs font-mono font-bold text-tfc-oxblood bg-tfc-blush px-2 py-0.5 rounded">
                      #{selected.project_code}
                    </span>
                    <h3 className="font-bold text-base text-stone-900">
                      {selected.customer_name}
                    </h3>
                    <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-stone-200 text-stone-700 capitalize">
                      {selected.status}
                    </span>
                  </div>
                  {selected.site_area_landmark && (
                    <div className="text-xs text-stone-500">
                      {selected.site_area_landmark}
                    </div>
                  )}
                </div>

                <div className="flex items-center gap-2 flex-wrap">
                  <button
                    type="button"
                    onClick={() => openAttributeModal({ project_id: selected.project_id })}
                    className="min-h-[40px] px-3 rounded-lg border border-emerald-300 bg-emerald-50 text-emerald-900 text-xs font-bold flex items-center gap-1"
                  >
                    <ArrowRightLeft className="w-3.5 h-3.5" />
                    <span>Pull Stock</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onOpenOrder?.(selected.project_id)}
                    className="min-h-[40px] px-3 rounded-lg border border-stone-300 bg-white text-stone-700 text-xs font-bold flex items-center gap-1"
                  >
                    <ExternalLink className="w-3.5 h-3.5" />
                    <span>Open Order</span>
                  </button>
                </div>
              </div>

              {(selected.materials || []).length === 0 &&
              (selected.unlinked_movements || []).length === 0 ? (
                <div className="p-8 text-center text-xs text-stone-500">
                  No raw materials or stock pulls recorded for this order yet.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="border-b border-stone-200 bg-stone-50 text-stone-600">
                        <th className="px-3 py-2.5 font-bold">Material</th>
                        <th className="px-3 py-2.5 font-bold">Furniture Item</th>
                        <th className="px-3 py-2.5 font-bold">Status</th>
                        <th className="px-3 py-2.5 font-bold">Qty</th>
                        <th className="px-3 py-2.5 font-bold">Unit Rate ₹</th>
                        <th className="px-3 py-2.5 font-bold text-right">Total ₹</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-stone-100">
                      {(selected.materials || []).map((m) => {
                        const badge = STATUS_BADGE[m.status] || {
                          label: m.status || "needed",
                          cls: "bg-stone-100 text-stone-700",
                        };
                        const rpMov = (m.movements || []).find((mv) => mv.is_rate_pending);
                        const pricedMovCount = (m.movements || []).filter(
                          (mv) => !mv.is_rate_pending
                        ).length;
                        return (
                          <tr key={m.id} className="hover:bg-stone-50/70">
                            <td className="px-3 py-2.5">
                              <div className="font-bold text-stone-900">
                                {m.material_name}
                              </div>
                              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-stone-100 text-stone-600">
                                {m.category_label || m.category}
                              </span>
                            </td>
                            <td className="px-3 py-2.5 text-stone-600">
                              {m.item_name || "Order-Wide"}
                            </td>
                            <td className="px-3 py-2.5 whitespace-nowrap">
                              <span
                                className={`px-2 py-0.5 rounded-full text-[11px] font-bold ${badge.cls}`}
                              >
                                {badge.label}
                              </span>
                            </td>
                            <td className="px-3 py-2.5 whitespace-nowrap font-semibold text-stone-800 tabular-nums">
                              {fmtQty(m.actual_cost_inr != null ? m.actual_qty : m.quantity)}{" "}
                              {m.unit}
                            </td>
                            <td className="px-3 py-2.5 whitespace-nowrap text-stone-700 tabular-nums">
                              {m.effective_unit_rate_inr != null ? (
                                <span>
                                  {formatINR(m.effective_unit_rate_inr)}
                                  {pricedMovCount > 1 ? " (avg)" : ""}
                                </span>
                              ) : m.estimated_unit_rate_inr != null ? (
                                <span className="text-stone-400">
                                  ~{formatINR(m.estimated_unit_rate_inr)} est.
                                </span>
                              ) : (
                                <span className="text-stone-400">—</span>
                              )}
                            </td>
                            <td className="px-3 py-2.5 whitespace-nowrap text-right tabular-nums">
                              <div className="inline-flex items-center gap-1.5 justify-end">
                                {m.actual_cost_inr != null ? (
                                  <span className="font-bold text-stone-900">
                                    {formatINR(m.actual_cost_inr)}
                                  </span>
                                ) : m.estimated_cost_inr != null ? (
                                  <span className="text-stone-500 font-semibold">
                                    ~{formatINR(m.estimated_cost_inr)} est.
                                  </span>
                                ) : !rpMov ? (
                                  <span className="text-stone-400">Unpriced</span>
                                ) : null}
                                {rpMov && (
                                  <button
                                    type="button"
                                    onClick={() => openRateForMovement(rpMov)}
                                    className="min-h-[34px] px-2 rounded-lg bg-rose-700 text-white text-[11px] font-bold inline-flex items-center gap-1"
                                  >
                                    <IndianRupee className="w-3 h-3" />
                                    <span>Enter Rate</span>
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

              {(selected.unlinked_movements || []).length > 0 && (
                <div className="border-t border-stone-200 bg-stone-50/50 px-4 py-3 space-y-1.5">
                  <div className="text-[11px] font-bold uppercase tracking-wide text-stone-500">
                    Additional Stock Pulled to Order
                  </div>
                  <div className="divide-y divide-stone-100 bg-white rounded-lg border border-stone-200">
                    {selected.unlinked_movements.map((mv) => (
                      <div
                        key={mv.id}
                        className="px-3 py-2 flex items-center justify-between gap-2 text-xs"
                      >
                        <div>
                          <div className="font-bold text-stone-900">
                            {mv.material_label}
                          </div>
                          <div className="text-stone-500 tabular-nums">
                            {formatDate(mv.created_at)} · {fmtQty(mv.qty_abs)} {mv.unit}
                            {mv.unit_rate_inr != null
                              ? ` @ ${formatINR(mv.unit_rate_inr)}`
                              : ""}
                          </div>
                        </div>
                        <div className="flex items-center gap-2 tabular-nums">
                          {mv.is_rate_pending ? (
                            <button
                              type="button"
                              onClick={() => openRateForMovement(mv)}
                              className="min-h-[34px] px-2.5 rounded-lg bg-rose-700 text-white text-[11px] font-bold inline-flex items-center gap-1"
                            >
                              <IndianRupee className="w-3 h-3" />
                              <span>Enter Rate</span>
                            </button>
                          ) : (
                            <span className="font-bold text-stone-900">
                              {formatINR(mv.total_inr)}
                            </span>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Bottom Order Inventory Total Bar */}
              <div className="border-t border-tfc-blush-border bg-tfc-blush/50 px-4 py-3.5 flex flex-wrap items-center justify-between gap-2">
                <div className="space-y-0.5">
                  <div className="text-xs font-bold uppercase tracking-wide text-stone-700">
                    Total Inventory Assigned (Actual)
                  </div>
                  {(selected.rate_pending_count > 0 ||
                    selected.estimated_lines_count > 0) && (
                    <div className="text-[11px] text-stone-600 flex items-center gap-2 flex-wrap tabular-nums">
                      {selected.rate_pending_count > 0 && (
                        <span className="font-bold text-rose-700">
                          {selected.rate_pending_count} Rate Pending
                        </span>
                      )}
                      {selected.estimated_lines_count > 0 && (
                        <span>
                          + ~{formatINR(selected.estimated_total_inr)} est. (
                          {selected.estimated_lines_count} unpulled/planned)
                        </span>
                      )}
                    </div>
                  )}
                </div>
                <div className="text-xl font-bold text-tfc-oxblood tabular-nums">
                  {formatINR(selected.actual_total_inr)}
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
