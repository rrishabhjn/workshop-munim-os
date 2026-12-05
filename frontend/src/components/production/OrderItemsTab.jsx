import {
  AlertTriangle,
  Camera,
  ChevronDown,
  ChevronUp,
  Image,
  Loader2,
  Pencil,
  Plus,
  Share2,
  Trash2,
} from "lucide-react";
import { matchStockSkuForMaterial } from "../../lib/inventoryMatch";
import { shareKarigarJobCard } from "../../lib/jobCard";
import {
  fmtQty,
  ITEM_STAGE_PILL_CLASS,
  MATERIAL_STATUS_OPTIONS,
  MATERIAL_STATUS_PILL_CLASS,
  MATERIAL_UNITS,
} from "./orderUtils";

export default function OrderItemsTab({
  order,
  items,
  peopleById,
  allAssignees,
  itemStages,
  catLabelMap,
  inventoryItems,
  expandedItemId,
  setExpandedItemId,
  editingMistriItemId,
  setEditingMistriItemId,
  itemSpecDraft,
  setItemSpecDraft,
  newMatForm,
  setNewMatForm,
  newItemName,
  setNewItemName,
  newItemMistri,
  setNewItemMistri,
  busyKey,
  itemPhotoRef,
  photoUploadItemIdRef,
  handleItemPatch,
  handleAddMaterial,
  handlePullStockForMaterial,
  handleMaterialStatusPatch,
  handleDeleteMaterial,
  handleOpenAttachment,
  handleAddItem,
}) {
  return (
    <>
      {items.length === 0 ? (
        <div className="bg-white rounded-xl border border-stone-200 p-5 text-center text-xs text-stone-500">
          No furniture items yet. Add items like <b>Modular Kitchen</b> or{" "}
          <b>Master Bed</b> below to track shop stages &amp; raw materials.
        </div>
      ) : (
        <div className="space-y-2">
          {items.map((it) => {
            const isOpen = expandedItemId === it.id;
            const itemMats = it.materials || [];
            const matNeed = itemMats.filter((m) => m.status === "needed").length;
            const shopName =
              peopleById[it.production_mistri_id]?.full_name ||
              it.assigned_karigar ||
              "";
            const siteName =
              peopleById[it.assembly_mistri_id]?.full_name || "";
            const matDraft = newMatForm[it.id] || {
              material_name: "",
              quantity: "1",
              unit: "sheets",
            };
            const showMistriForm = editingMistriItemId === it.id;

            return (
              <div
                key={it.id}
                className="bg-white rounded-xl border border-stone-200 shadow-xs overflow-hidden"
              >
                {/* Compact 1-Line Item Header (No 4-Button Wall!) */}
                <div
                  onClick={() =>
                    setExpandedItemId(isOpen ? null : it.id)
                  }
                  className="px-3.5 py-3 flex items-center justify-between gap-2 cursor-pointer hover:bg-stone-50/70 transition"
                >
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-bold text-sm text-stone-900">
                        {it.item_name}
                      </span>
                      {itemMats.length > 0 && (
                        <span
                          className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${
                            matNeed > 0
                              ? "bg-amber-100 text-amber-950"
                              : "bg-emerald-50 text-emerald-800"
                          }`}
                        >
                          🪵 {itemMats.length}
                          {matNeed > 0 ? ` (${matNeed} To Order)` : " ✓"}
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] text-stone-500 flex items-center gap-2 flex-wrap">
                      {shopName && <span>🔨 {shopName}</span>}
                      {siteName && <span>🏠 {siteName}</span>}
                      {it.dimensions && <span>• {it.dimensions}</span>}
                      {!shopName && !siteName && !it.dimensions && (
                        <span>Tap to add raw materials or Mistri</span>
                      )}
                    </div>
                  </div>

                  {/* Single Current-Status Pill Dropdown */}
                  <div
                    onClick={(e) => e.stopPropagation()}
                    className="flex items-center gap-1.5 shrink-0"
                  >
                    <select
                      value={it.stage}
                      disabled={busyKey === it.id}
                      onChange={(e) =>
                        handleItemPatch(it.id, { to_stage: e.target.value })
                      }
                      className={`min-h-[38px] px-2.5 rounded-lg border text-xs font-bold cursor-pointer ${
                        ITEM_STAGE_PILL_CLASS[it.stage] ||
                        ITEM_STAGE_PILL_CLASS.in_shop
                      }`}
                    >
                      {itemStages.map((st) => (
                        <option key={st.code} value={st.code}>
                          {st.label}
                        </option>
                      ))}
                    </select>

                    <button
                      type="button"
                      onClick={() =>
                        setExpandedItemId(isOpen ? null : it.id)
                      }
                      className="p-1.5 rounded-lg text-stone-400 hover:bg-stone-100"
                    >
                      {isOpen ? (
                        <ChevronUp className="w-4 h-4" />
                      ) : (
                        <ChevronDown className="w-4 h-4" />
                      )}
                    </button>
                  </div>
                </div>

                {/* Expanded Accordion Body: Raw Materials + Mistri/Job Card */}
                {isOpen && (
                  <div className="border-t border-stone-200 bg-stone-50/60 p-3.5 space-y-3">
                    {it.stage === "packed_ready" &&
                      order.payment_stage !== "payment_complete" && (
                        <div className="flex items-center gap-2 text-xs font-semibold text-amber-950 bg-amber-50 border border-amber-300 rounded-lg px-2.5 py-1.5">
                          <AlertTriangle className="w-3.5 h-3.5 text-amber-700 shrink-0" />
                          <span>
                            Pre-Dispatch Gate: Packed while payment is{" "}
                            {order.payment_stage.replace(/_/g, " ")}.
                          </span>
                        </div>
                      )}

                    {it.specs_notes && (
                      <div className="bg-white rounded-lg border border-stone-200 px-2.5 py-2 text-xs text-stone-700 leading-relaxed">
                        <span className="font-bold text-stone-900">Specs: </span>
                        <span>{it.specs_notes}</span>
                      </div>
                    )}

                    {/* Item Raw Materials List */}
                    <div className="space-y-2">
                      <div className="text-[11px] font-bold uppercase tracking-wide text-stone-500">
                        Raw Material Requirements ({itemMats.length})
                      </div>

                      {itemMats.length > 0 && (
                        <div className="space-y-1.5">
                          {itemMats.map((m) => {
                            const stockSku =
                              (m.status || "needed") === "needed"
                                ? matchStockSkuForMaterial(inventoryItems, m)
                                : null;
                            return (
                              <div
                                key={m.id}
                                className="bg-white rounded-lg border border-stone-200 px-2.5 py-2 flex flex-wrap sm:flex-nowrap items-center justify-between gap-2"
                              >
                                <div className="min-w-0 flex-1">
                                  <div className="flex items-center gap-1.5 flex-wrap">
                                    <span className="font-semibold text-xs text-stone-900">
                                      {m.material_name}
                                    </span>
                                    <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-stone-100 text-stone-600">
                                      {catLabelMap[m.category] || m.category}
                                    </span>
                                  </div>
                                  <div className="text-xs text-stone-600 font-medium">
                                    {fmtQty(m.quantity)} {m.unit}
                                  </div>
                                </div>

                                <div className="flex items-center gap-1.5 flex-wrap shrink-0">
                                  {stockSku && (
                                    <button
                                      type="button"
                                      disabled={busyKey === `pull-${m.id}`}
                                      onClick={() =>
                                        handlePullStockForMaterial(stockSku, {
                                          projectId: order.id,
                                          itemId: m.item_id || it.id,
                                          itemMaterialId: m.id,
                                          pullQty: Math.min(
                                            Number(m.quantity || 1),
                                            Number(stockSku.on_hand_qty || 0)
                                          ),
                                        })
                                      }
                                      className="min-h-[36px] px-2.5 rounded-lg bg-emerald-50 border border-emerald-300 text-emerald-900 text-[11px] font-bold"
                                    >
                                      🟢 {fmtQty(stockSku.on_hand_qty)} in Stock · Pull
                                    </button>
                                  )}

                                  <select
                                    value={m.status || "needed"}
                                    disabled={busyKey === m.id}
                                    onChange={(e) =>
                                      handleMaterialStatusPatch(m.id, e.target.value)
                                    }
                                    className={`min-h-[36px] px-2 rounded-lg border text-xs font-bold ${
                                      MATERIAL_STATUS_PILL_CLASS[m.status || "needed"]
                                    }`}
                                  >
                                    {MATERIAL_STATUS_OPTIONS.map((opt) => (
                                      <option key={opt.code} value={opt.code}>
                                        {opt.label}
                                      </option>
                                    ))}
                                  </select>

                                  <button
                                    type="button"
                                    disabled={busyKey === m.id}
                                    onClick={() => handleDeleteMaterial(m.id)}
                                    title="Remove material line"
                                    className="min-h-[36px] min-w-[36px] rounded-lg border border-stone-200 text-stone-400 hover:text-rose-700 hover:bg-rose-50 flex items-center justify-center"
                                  >
                                    <Trash2 className="w-3.5 h-3.5" />
                                  </button>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      )}

                      {/* Fast 1-Line Quick Add Material */}
                      <form
                        onSubmit={(e) => handleAddMaterial(e, it.id)}
                        className="flex flex-wrap sm:flex-nowrap items-center gap-1.5 pt-1"
                      >
                        <input
                          value={matDraft.material_name}
                          onChange={(e) =>
                            setNewMatForm((prev) => ({
                              ...prev,
                              [it.id]: {
                                ...matDraft,
                                material_name: e.target.value,
                              },
                            }))
                          }
                          placeholder="Add material (e.g. 18mm HDHMR Ply, Ebco Hinges)"
                          className="flex-1 min-w-[160px] min-h-[42px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white"
                        />
                        <input
                          type="number"
                          min="0.01"
                          step="any"
                          value={matDraft.quantity}
                          onChange={(e) =>
                            setNewMatForm((prev) => ({
                              ...prev,
                              [it.id]: { ...matDraft, quantity: e.target.value },
                            }))
                          }
                          className="w-16 min-h-[42px] px-2 rounded-lg border border-stone-300 text-xs bg-white text-center font-semibold"
                        />
                        <select
                          value={matDraft.unit}
                          onChange={(e) =>
                            setNewMatForm((prev) => ({
                              ...prev,
                              [it.id]: { ...matDraft, unit: e.target.value },
                            }))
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
                          disabled={busyKey === `mat-${it.id}`}
                          className="min-h-[42px] px-3 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center gap-1 shrink-0 disabled:opacity-60 transition"
                        >
                          {busyKey === `mat-${it.id}` ? (
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          ) : (
                            <Plus className="w-3.5 h-3.5" />
                          )}
                          <span>{busyKey === `mat-${it.id}` ? "Adding..." : "Add"}</span>
                        </button>
                      </form>
                    </div>

                    {/* Secondary Mistri / Dimensions / Job Card Row */}
                    <div className="pt-2 border-t border-stone-200 flex items-center justify-between gap-2 flex-wrap">
                      <button
                        type="button"
                        onClick={() => {
                          if (showMistriForm) {
                            setEditingMistriItemId(null);
                          } else {
                            setEditingMistriItemId(it.id);
                            setItemSpecDraft({
                              dimensions: it.dimensions || "",
                              specs_notes: it.specs_notes || "",
                            });
                          }
                        }}
                        className="min-h-[38px] px-3 rounded-lg border border-stone-300 bg-white text-xs font-semibold text-stone-700 flex items-center gap-1.5"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                        <span>
                          {showMistriForm
                            ? "Hide Mistri & Specs"
                            : "Edit Mistri & Specs"}
                        </span>
                      </button>

                      <div className="flex items-center gap-2 flex-wrap">
                        {it.pre_pack_photo_path && (
                          <button
                            type="button"
                            disabled={busyKey === `att:${it.pre_pack_photo_path}`}
                            onClick={() => handleOpenAttachment(it.pre_pack_photo_path)}
                            className="min-h-[38px] px-3 rounded-lg border border-emerald-200 bg-emerald-50 text-emerald-900 text-xs font-semibold flex items-center gap-1.5"
                          >
                            <Image className="w-3.5 h-3.5" />
                            <span>View Photo</span>
                          </button>
                        )}

                        <button
                          type="button"
                          disabled={busyKey === `item_photo:${it.id}`}
                          onClick={() => {
                            photoUploadItemIdRef.current = it.id;
                            itemPhotoRef.current?.click();
                          }}
                          className="min-h-[38px] px-3 rounded-lg border border-stone-300 bg-white text-stone-700 text-xs font-semibold flex items-center gap-1.5"
                        >
                          <Camera className="w-3.5 h-3.5" />
                          <span>
                            {busyKey === `item_photo:${it.id}`
                              ? "Saving..."
                              : it.pre_pack_photo_path
                              ? "Retake Photo"
                              : "Photo"}
                          </span>
                        </button>

                        <button
                          type="button"
                          onClick={() =>
                            shareKarigarJobCard({
                              projectCode: order.project_code,
                              customerArea: order.site_area_landmark,
                              item: it,
                              shopMistriName: shopName,
                              siteMistriName: siteName,
                              materials: itemMats,
                            })
                          }
                          className="min-h-[38px] px-3 rounded-lg border border-tfc-blush-border bg-tfc-blush text-tfc-oxblood text-xs font-semibold flex items-center gap-1.5"
                        >
                          <Share2 className="w-3.5 h-3.5" />
                          <span>Job Card</span>
                        </button>
                      </div>
                    </div>

                    {showMistriForm && (
                      <div className="bg-white rounded-lg border border-stone-200 p-2.5 space-y-2">
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          <select
                            value={it.production_mistri_id || ""}
                            onChange={(e) =>
                              handleItemPatch(it.id, {
                                to_stage: it.stage,
                                production_mistri_id: e.target.value || null,
                              })
                            }
                            className="min-h-[40px] px-2.5 rounded-lg border border-stone-200 text-xs bg-stone-50"
                          >
                            <option value="">Shop Mistri (Production)...</option>
                            {allAssignees.map((p) => (
                              <option key={p.id} value={p.id}>
                                Shop: {p.full_name}
                              </option>
                            ))}
                          </select>

                          <select
                            value={it.assembly_mistri_id || ""}
                            onChange={(e) =>
                              handleItemPatch(it.id, {
                                to_stage: it.stage,
                                assembly_mistri_id: e.target.value || null,
                              })
                            }
                            className="min-h-[40px] px-2.5 rounded-lg border border-stone-200 text-xs bg-stone-50"
                          >
                            <option value="">Site Assembly Mistri...</option>
                            {allAssignees.map((p) => (
                              <option key={p.id} value={p.id}>
                                Site: {p.full_name}
                              </option>
                            ))}
                          </select>
                        </div>

                        <div className="flex flex-col sm:flex-row gap-2">
                          <input
                            value={itemSpecDraft.dimensions || ""}
                            onChange={(e) =>
                              setItemSpecDraft((prev) => ({
                                ...prev,
                                dimensions: e.target.value,
                              }))
                            }
                            placeholder="Dimensions (e.g. 8ft x 6ft)"
                            className="sm:w-1/3 min-h-[38px] px-2.5 rounded-lg border border-stone-200 text-xs"
                          />
                          <input
                            value={itemSpecDraft.specs_notes || ""}
                            onChange={(e) =>
                              setItemSpecDraft((prev) => ({
                                ...prev,
                                specs_notes: e.target.value,
                              }))
                            }
                            placeholder="Specs / Finish notes"
                            className="flex-1 min-h-[38px] px-2.5 rounded-lg border border-stone-200 text-xs"
                          />
                          <button
                            type="button"
                            disabled={busyKey === it.id}
                            onClick={() =>
                              handleItemPatch(it.id, {
                                to_stage: it.stage,
                                dimensions: itemSpecDraft.dimensions || null,
                                specs_notes: itemSpecDraft.specs_notes || null,
                              }).then(() => setEditingMistriItemId(null))
                            }
                            className="min-h-[38px] px-3 rounded-lg bg-stone-900 text-white text-xs font-bold flex items-center gap-1 disabled:opacity-60"
                          >
                            {busyKey === it.id && (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            )}
                            <span>{busyKey === it.id ? "Saving..." : "Save"}</span>
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Quick Add Furniture Item Bar */}
      <form
        onSubmit={handleAddItem}
        className="bg-white rounded-xl border border-dashed border-stone-300 p-3 flex flex-col sm:flex-row gap-2"
      >
        <input
          value={newItemName}
          onChange={(e) => setNewItemName(e.target.value)}
          placeholder="Add furniture item (e.g. Modular Kitchen, Master Bed)"
          className="flex-1 min-h-[42px] px-3 rounded-lg border border-stone-300 text-xs bg-white"
        />
        <select
          value={newItemMistri}
          onChange={(e) => setNewItemMistri(e.target.value)}
          className="min-h-[42px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white"
        >
          <option value="">Shop Mistri (optional)</option>
          {allAssignees.map((p) => (
            <option key={p.id} value={p.id}>
              {p.full_name}
            </option>
          ))}
        </select>
        <button
          type="submit"
          disabled={busyKey === "add-item"}
          className="min-h-[42px] px-4 rounded-lg bg-stone-900 text-white text-xs font-bold shrink-0 flex items-center gap-1.5 disabled:opacity-60"
        >
          {busyKey === "add-item" && (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          )}
          <span>{busyKey === "add-item" ? "Adding..." : "+ Add Item"}</span>
        </button>
      </form>
    </>
  );
}
