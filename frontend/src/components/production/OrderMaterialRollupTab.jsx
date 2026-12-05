import { Check, Copy, Loader2, Plus } from "lucide-react";
import { matchStockSkuForMaterial } from "../../lib/inventoryMatch";
import {
  fmtQty,
  MATERIAL_STATUS_OPTIONS,
  MATERIAL_STATUS_PILL_CLASS,
  MATERIAL_UNITS,
} from "./orderUtils";

export default function OrderMaterialRollupTab({
  order,
  allMaterials,
  matFilter,
  setMatFilter,
  copiedMsg,
  groupedByCategory,
  inventoryItems,
  busyKey,
  orderWideMat,
  setOrderWideMat,
  handleCopyToOrderWhatsApp,
  handlePullStockForMaterial,
  handleBulkStatus,
  handleAddOrderWideMaterial,
}) {
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-1.5">
          {[
            { id: "all", label: `All (${allMaterials.length})` },
            { id: "needed", label: "To Order" },
            { id: "ordered", label: "Ordered" },
            { id: "in_shop", label: "In Shop" },
          ].map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => setMatFilter(f.id)}
              className={`min-h-[36px] px-3 rounded-full text-xs font-semibold transition ${
                matFilter === f.id
                  ? "bg-tfc-oxblood text-tfc-linen"
                  : "bg-white border border-stone-200 text-stone-700"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>

        {allMaterials.length > 0 && (
          <button
            type="button"
            onClick={handleCopyToOrderWhatsApp}
            className="min-h-[38px] px-3 rounded-xl border border-tfc-blush-border bg-tfc-blush text-tfc-oxblood text-xs font-bold flex items-center gap-1.5"
          >
            {copiedMsg ? (
              <>
                <Check className="w-3.5 h-3.5 text-emerald-700" />
                <span>Copied!</span>
              </>
            ) : (
              <>
                <Copy className="w-3.5 h-3.5" />
                <span>Copy &ldquo;To Order&rdquo; List</span>
              </>
            )}
          </button>
        )}
      </div>

      {groupedByCategory.length === 0 ? (
        <div className="bg-white rounded-xl border border-stone-200 p-6 text-center text-xs text-stone-500">
          {allMaterials.length === 0
            ? 'No raw materials added yet. Open any Furniture Item (or tell the AI bar e.g. "Kitchen mein 12 sheet 18mm ply add karo") and they will automatically roll up here.'
            : "No materials match this status filter."}
        </div>
      ) : (
        groupedByCategory.map(({ category, rows }) => (
          <div
            key={category.code}
            className="bg-white rounded-xl border border-stone-200 overflow-hidden"
          >
            <div className="bg-stone-100/80 px-3.5 py-2 border-b border-stone-200 flex items-center justify-between">
              <span className="text-xs font-extrabold uppercase tracking-wide text-stone-700">
                {category.label}
              </span>
              <span className="text-[11px] font-semibold text-stone-500">
                {rows.length} item{rows.length === 1 ? "" : "s"}
              </span>
            </div>
            <div className="divide-y divide-stone-100">
              {rows.map((g) => {
                const statusVal =
                  g.statuses.size === 1
                    ? Array.from(g.statuses)[0]
                    : "mixed";
                const rollupStockSku =
                  g.firstNeededRow
                    ? matchStockSkuForMaterial(inventoryItems, g.firstNeededRow)
                    : null;
                return (
                  <div
                    key={g.key}
                    className="px-3.5 py-2.5 flex flex-wrap sm:flex-nowrap items-center justify-between gap-2"
                  >
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-bold text-sm text-stone-900">
                          {g.materialName}
                        </span>
                        <span className="text-xs font-extrabold text-tfc-oxblood bg-tfc-blush px-2 py-0.5 rounded-md">
                          {fmtQty(g.totalQty)} {g.unit}
                        </span>
                      </div>
                      <div className="text-xs text-stone-500">
                        {g.breakdown
                          .map((b) => `${b.itemName}: ${fmtQty(b.qty)}`)
                          .join(" · ")}
                      </div>
                    </div>

                    <div className="flex items-center gap-1.5 flex-wrap shrink-0">
                      {rollupStockSku && g.firstNeededRow && (
                        <button
                          type="button"
                          disabled={busyKey === `pull-${g.firstNeededRow.id}`}
                          onClick={() =>
                            handlePullStockForMaterial(rollupStockSku, {
                              projectId: order.id,
                              itemId: g.firstNeededRow.item_id || null,
                              itemMaterialId: g.firstNeededRow.id,
                              pullQty: Math.min(
                                Number(g.firstNeededRow.quantity || 1),
                                Number(rollupStockSku.on_hand_qty || 0)
                              ),
                            })
                          }
                          className="min-h-[38px] px-2.5 rounded-lg bg-emerald-50 border border-emerald-300 text-emerald-900 text-[11px] font-bold"
                        >
                          🟢 {fmtQty(rollupStockSku.on_hand_qty)} in Stock · Pull
                        </button>
                      )}

                      <select
                        value={statusVal}
                        disabled={busyKey === `bulk-${g.materialIds[0]}`}
                        onChange={(e) => {
                          if (e.target.value !== "mixed") {
                            handleBulkStatus(g.materialIds, e.target.value);
                          }
                        }}
                        className={`min-h-[38px] px-2.5 rounded-lg border text-xs font-bold shrink-0 ${
                          MATERIAL_STATUS_PILL_CLASS[statusVal] ||
                          MATERIAL_STATUS_PILL_CLASS.mixed
                        }`}
                      >
                        {statusVal === "mixed" && (
                          <option value="mixed" disabled>
                            Mixed
                          </option>
                        )}
                        {MATERIAL_STATUS_OPTIONS.map((opt) => (
                          <option key={opt.code} value={opt.code}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        ))
      )}

      {/* Quick Add Order-Wide Material Bar */}
      <form
        onSubmit={handleAddOrderWideMaterial}
        className="bg-white rounded-xl border border-dashed border-stone-300 p-3 flex flex-wrap sm:flex-nowrap items-center gap-1.5"
      >
        <input
          value={orderWideMat.material_name}
          onChange={(e) =>
            setOrderWideMat((prev) => ({ ...prev, material_name: e.target.value }))
          }
          placeholder="+ Add Order-Wide material (e.g. Fevicol SH 5kg, Satin Charcoal Louver)"
          className="flex-1 min-w-[180px] min-h-[42px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white"
        />
        <input
          type="number"
          min="0.01"
          step="any"
          value={orderWideMat.quantity}
          onChange={(e) =>
            setOrderWideMat((prev) => ({ ...prev, quantity: e.target.value }))
          }
          className="w-16 min-h-[42px] px-2 rounded-lg border border-stone-300 text-xs bg-white text-center font-semibold"
        />
        <select
          value={orderWideMat.unit}
          onChange={(e) =>
            setOrderWideMat((prev) => ({ ...prev, unit: e.target.value }))
          }
          className="min-h-[42px] px-2 rounded-lg border border-stone-300 text-xs bg-white font-semibold"
        >
          {MATERIAL_UNITS.map((u) => (
            <option key={u} value={u}>
              {u}
            </option>
          ))}
        </select>
        <button
          type="submit"
          disabled={busyKey === "mat-order-wide"}
          className="min-h-[42px] px-3 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center gap-1 shrink-0 disabled:opacity-60 transition"
        >
          {busyKey === "mat-order-wide" ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Plus className="w-3.5 h-3.5" />
          )}
          <span>
            {busyKey === "mat-order-wide" ? "Adding..." : "Add Order-Wide"}
          </span>
        </button>
      </form>
    </div>
  );
}
