import { ArrowDownUp, Loader2, Search, ShoppingCart } from "lucide-react";
import { fmtQty } from "./inventoryUtils";

export default function ToBuyGateInTab({
  filteredToBuy,
  categories,
  buySearch,
  setBuySearch,
  buyStatusFilter,
  setBuyStatusFilter,
  buyCatFilter,
  setBuyCatFilter,
  setBuySort,
  toggleSort,
  busyKey,
  onOpenOrder,
  openAttributeModal,
  handleMarkRowOrdered,
  openLoadStockModal,
}) {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 text-stone-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            value={buySearch}
            onChange={(e) => setBuySearch(e.target.value)}
            placeholder="Search material, customer or #PRJ code..."
            className="w-full min-h-[44px] pl-9 pr-3 rounded-lg border border-stone-200 bg-white text-xs"
          />
        </div>
        <select
          value={buyStatusFilter}
          onChange={(e) => setBuyStatusFilter(e.target.value)}
          className="min-h-[44px] px-3 rounded-lg border border-stone-200 bg-white text-xs font-semibold"
        >
          <option value="all">All Statuses</option>
          <option value="needed">To Order</option>
          <option value="ordered">Ordered</option>
          <option value="low_stock">Low Stock Restock</option>
        </select>
        <select
          value={buyCatFilter}
          onChange={(e) => setBuyCatFilter(e.target.value)}
          className="min-h-[44px] px-3 rounded-lg border border-stone-200 bg-white text-xs font-semibold"
        >
          <option value="all">All Categories</option>
          {categories.map((c) => (
            <option key={c.code} value={c.code}>
              {c.label}
            </option>
          ))}
        </select>
      </div>

      {filteredToBuy.length === 0 ? (
        <div className="bg-white rounded-lg border border-stone-200 p-8 text-center space-y-2">
          <ShoppingCart className="w-8 h-8 text-stone-400 mx-auto" />
          <div className="text-sm font-bold text-stone-800">Purchase Queue Clear</div>
          <p className="text-xs text-stone-500">
            All active order materials are In Shop and no standing SKUs are below minimum alert.
          </p>
        </div>
      ) : (
        <div className="bg-white rounded-lg border border-stone-200 overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-stone-200 bg-stone-50 text-stone-600">
                {[
                  { key: "material_name", label: "Material" },
                  { key: "category", label: "Category" },
                  { key: "total_demand_qty", label: "Demand" },
                  { key: "in_stock_qty", label: "In Stock" },
                ].map((col) => (
                  <th key={col.key} className="px-3 py-2.5 font-bold whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => toggleSort(setBuySort, col.key)}
                      className="min-h-0 py-1 inline-flex items-center gap-1 hover:text-stone-950"
                    >
                      <span>{col.label}</span>
                      <ArrowDownUp className="w-3 h-3 opacity-60" />
                    </button>
                  </th>
                ))}
                <th className="px-3 py-2.5 font-bold">Orders</th>
                <th className="px-3 py-2.5 font-bold">Status</th>
                <th className="px-3 py-2.5 font-bold text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-100">
              {filteredToBuy.map((row) => {
                const neededLines = (row.order_lines || []).filter(
                  (ol) => ol.status === "needed"
                );
                const firstLine = neededLines[0] || row.order_lines?.[0] || null;
                return (
                  <tr key={row.key || row.material_name} className="hover:bg-stone-50/70">
                    <td className="px-3 py-2.5 font-bold text-stone-900">
                      {row.material_name}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap">
                      <span className="px-2 py-0.5 rounded-full bg-stone-100 text-stone-700 font-semibold">
                        {row.category_label}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap font-bold text-tfc-oxblood tabular-nums">
                      {fmtQty(row.total_demand_qty)} {row.unit}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap tabular-nums">
                      {row.in_stock_qty > 0 ? (
                        <span className="inline-flex items-center gap-1.5 font-bold text-emerald-700">
                          <span className="w-2 h-2 rounded-full bg-emerald-600 shrink-0" />
                          <span>{fmtQty(row.in_stock_qty)} {row.unit}</span>
                        </span>
                      ) : (
                        <span className="text-stone-400">0</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 min-w-[200px]">
                      {(row.order_lines || []).length === 0 ? (
                        <span className="text-stone-500 italic">Workshop Restock Alert</span>
                      ) : (
                        <div className="flex flex-wrap gap-1">
                          {row.order_lines.map((ol, idx) => (
                            <button
                              key={ol.material_id || ol.item_material_id || idx}
                              type="button"
                              onClick={() => onOpenOrder?.(ol.project_id)}
                              className="min-h-0 px-2 py-1 rounded-lg bg-stone-100 hover:bg-tfc-blush hover:text-tfc-oxblood text-stone-800 text-[11px] font-semibold text-left tabular-nums transition"
                            >
                              #{ol.project_code} · {ol.customer_name} ({ol.item_name}:{" "}
                              {fmtQty(ol.quantity)})
                            </button>
                          ))}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap">
                      <span
                        className={`px-2 py-0.5 rounded-full font-bold text-[11px] ${
                          row.status === "needed"
                            ? "bg-amber-100 text-amber-950"
                            : row.status === "ordered"
                            ? "bg-sky-100 text-sky-900"
                            : "bg-rose-100 text-rose-900"
                        }`}
                      >
                        {row.status === "needed"
                          ? "To Order"
                          : row.status === "ordered"
                          ? "Ordered"
                          : "Low Stock"}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap text-right">
                      <div className="inline-flex items-center gap-1.5">
                        {row.in_stock_qty > 0 &&
                          row.matched_inventory_item_id &&
                          neededLines.length > 0 && (
                            <button
                              type="button"
                              onClick={() =>
                                openAttributeModal({
                                  inventory_item_id: row.matched_inventory_item_id,
                                  project_id: neededLines[0].project_id,
                                  item_id: neededLines[0].item_id || "",
                                  item_material_id: neededLines[0].material_id,
                                  quantity: Math.min(neededLines[0].quantity, row.in_stock_qty),
                                })
                              }
                              className="min-h-[40px] px-2.5 rounded-lg bg-emerald-600 text-white font-bold"
                            >
                              Pull from Stock
                            </button>
                          )}
                        {row.status === "needed" && neededLines.length > 0 && (
                          <button
                            type="button"
                            disabled={busyKey === `ord-${row.key}`}
                            onClick={() => handleMarkRowOrdered(row)}
                            className="min-h-[40px] px-2.5 rounded-lg border border-sky-200 bg-sky-50 text-sky-900 font-bold flex items-center gap-1 disabled:opacity-60"
                          >
                            {busyKey === `ord-${row.key}` && (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            )}
                            <span>
                              {busyKey === `ord-${row.key}` ? "Updating..." : "Mark Ordered"}
                            </span>
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() =>
                            openLoadStockModal(
                              row.source === "workshop_restock" || !firstLine
                                ? {
                                    destination: "stock",
                                    inventory_item_id: row.matched_inventory_item_id || "",
                                    is_new_sku: !row.matched_inventory_item_id,
                                    material_name: row.material_name,
                                    category: row.category,
                                    unit: row.unit,
                                    quantity: String(row.total_demand_qty || 1),
                                  }
                                : {
                                    destination: "order",
                                    project_id: firstLine.project_id,
                                    item_id: firstLine.item_id || "",
                                    matched_item_material_id: firstLine.material_id,
                                    fulfill_manual: true,
                                    material_name: row.material_name,
                                    category: row.category,
                                    unit: row.unit,
                                    quantity: String(firstLine.quantity || row.total_demand_qty || 1),
                                  }
                            )
                          }
                          className="min-h-[40px] px-2.5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold transition"
                        >
                          Gate-In
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
