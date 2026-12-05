import { ArrowDownUp, ArrowRightLeft, Package, Pencil, Plus, Search, SlidersHorizontal } from "lucide-react";
import { formatINR } from "../../lib/format";
import { fmtQty } from "./inventoryUtils";

export default function WorkshopStockTab({
  items,
  filteredStock,
  categories,
  stockSearch,
  setStockSearch,
  stockCatFilter,
  setStockCatFilter,
  lowStockOnly,
  setLowStockOnly,
  setStockSort,
  toggleSort,
  openingBalance,
  openLoadStockModal,
  openAttributeModal,
  setModalErr,
  setCountModal,
  setSkuModal,
}) {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 text-stone-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            value={stockSearch}
            onChange={(e) => setStockSearch(e.target.value)}
            placeholder="Search SKU or alias (e.g. 18mm HDHMR, mica, kabje)..."
            className="w-full min-h-[44px] pl-9 pr-3 rounded-lg border border-stone-200 bg-white text-xs"
          />
        </div>
        <select
          value={stockCatFilter}
          onChange={(e) => setStockCatFilter(e.target.value)}
          className="min-h-[44px] px-3 rounded-lg border border-stone-200 bg-white text-xs font-semibold"
        >
          <option value="all">All Categories</option>
          {categories.map((c) => (
            <option key={c.code} value={c.code}>
              {c.label}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={() => setLowStockOnly((v) => !v)}
          className={`min-h-[44px] px-3.5 rounded-lg border text-xs font-bold ${
            lowStockOnly
              ? "bg-tfc-oxblood text-tfc-linen border-tfc-oxblood"
              : "bg-white text-stone-700 border-stone-200"
          }`}
        >
          Low Stock Only
        </button>
      </div>

      {filteredStock.length === 0 ? (
        <div className="bg-white rounded-lg border border-stone-200 p-8 text-center space-y-3">
          <Package className="w-8 h-8 text-stone-400 mx-auto" />
          <div className="text-sm font-bold text-stone-800">
            {items.length === 0
              ? "No stock items yet"
              : "No matching stock items"}
          </div>
          <p className="text-xs text-stone-500 max-w-md mx-auto">
            {items.length === 0
              ? "Add godown stock as deliveries arrive via Load Stock / Gate-In or Add SKU."
              : "Try clearing search, category, or Low Stock filter."}
          </p>
          {items.length === 0 && (
            <div className="flex justify-center gap-2 pt-1">
              <button
                type="button"
                onClick={() => openLoadStockModal(null)}
                className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold inline-flex items-center gap-1.5 transition"
              >
                <Plus className="w-4 h-4" />
                <span>Load First Delivery</span>
              </button>
            </div>
          )}
        </div>
      ) : (
        <div className="bg-white rounded-lg border border-stone-200 overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-stone-200 bg-stone-50 text-stone-600">
                {[
                  { key: "name", label: "SKU / Item" },
                  { key: "category", label: "Category" },
                  { key: "on_hand_qty", label: "On Hand" },
                  { key: "min_stock_qty", label: "Min Alert" },
                  { key: "avg_unit_cost_inr", label: "Avg Cost" },
                  { key: "stock_value_inr", label: "Stock Value" },
                ].map((col) => (
                  <th key={col.key} className="px-3 py-2.5 font-bold whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => toggleSort(setStockSort, col.key)}
                      className="min-h-0 py-1 inline-flex items-center gap-1 hover:text-stone-950"
                    >
                      <span>{col.label}</span>
                      <ArrowDownUp className="w-3 h-3 opacity-60" />
                    </button>
                  </th>
                ))}
                <th className="px-3 py-2.5 font-bold text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-100">
              {filteredStock.map((it) => (
                <tr key={it.id} className="hover:bg-stone-50/70">
                  <td className="px-3 py-2.5">
                    <div className="font-bold text-stone-900">{it.name}</div>
                    {(it.aliases || []).length > 0 && (
                      <div className="text-[11px] text-stone-400">
                        Aliases: {it.aliases.join(", ")}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2.5 whitespace-nowrap">
                    <span className="px-2 py-0.5 rounded-full bg-stone-100 text-stone-700 font-semibold">
                      {it.category_label}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 whitespace-nowrap tabular-nums">
                    <span
                      className={`font-bold ${
                        it.is_low_stock ? "text-amber-700" : "text-stone-900"
                      }`}
                    >
                      {fmtQty(it.on_hand_qty)} {it.unit}
                    </span>
                    {it.is_low_stock && (
                      <span className="ml-1.5 text-[10px] font-bold px-1.5 py-0.5 rounded bg-amber-100 text-amber-900">
                        Low
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 whitespace-nowrap text-stone-600 tabular-nums">
                    {it.min_stock_qty > 0 ? `${fmtQty(it.min_stock_qty)} ${it.unit}` : "—"}
                  </td>
                  <td className="px-3 py-2.5 whitespace-nowrap font-semibold text-stone-700 tabular-nums">
                    {formatINR(it.avg_unit_cost_inr)}
                  </td>
                  <td className="px-3 py-2.5 whitespace-nowrap font-bold text-stone-900 tabular-nums">
                    {formatINR(it.stock_value_inr)}
                  </td>
                  <td className="px-3 py-2.5 whitespace-nowrap text-right">
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={Number(it.on_hand_qty || 0) <= 0}
                        onClick={() => openAttributeModal({ inventory_item_id: it.id })}
                        className="min-h-[40px] px-2.5 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-900 font-bold inline-flex items-center gap-1 disabled:opacity-40"
                      >
                        <ArrowRightLeft className="w-3.5 h-3.5 shrink-0" />
                        <span>Attribute</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setModalErr("");
                          setCountModal({
                            sku: it,
                            actual_qty: String(it.on_hand_qty),
                            adjust_mode:
                              openingBalance.movement_count > 0 ? "opening_balance" : "live_cogs",
                            notes: "",
                          });
                        }}
                        className="min-h-[40px] px-2.5 rounded-lg border border-stone-200 bg-white text-stone-700 font-semibold inline-flex items-center gap-1"
                      >
                        <SlidersHorizontal className="w-3.5 h-3.5 shrink-0" />
                        <span>Count</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setModalErr("");
                          setSkuModal({
                            sku_id: it.id,
                            name: it.name,
                            category: it.category,
                            unit: it.unit,
                            min_stock_qty: String(it.min_stock_qty || 0),
                            avg_unit_cost_inr: "",
                            aliasesText: (it.aliases || []).join(", "),
                            notes: it.notes || "",
                          });
                        }}
                        className="min-h-[40px] px-2 rounded-lg border border-stone-200 bg-white text-stone-600"
                        title="Edit SKU"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
