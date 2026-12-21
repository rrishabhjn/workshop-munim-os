import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Archive,
  Armchair,
  Check,
  ChevronDown,
  ChevronUp,
  FileText,
  History,
  Layers,
  Loader2,
  Pencil,
  PieChart,
  Plus,
  X,
} from "lucide-react";
import { formatDate, formatINR } from "../../lib/format";
import { formatStageCode, formatTrackLabel } from "../../lib/labels";
import Field from "../ui/Field";
import { DEFAULT_PAYMENT_STAGES, PAYMENT_STAGE_PILL_CLASS } from "./orderUtils";

export default function OrderPipelineHeader({
  order,
  orderPricing,
  lookups,
  pipelineStages,
  materialStages,
  operators,
  allAssignees,
  attachmentPaths,
  showOrderControls,
  setShowOrderControls,
  editingOrder,
  setEditingOrder,
  startEditOrderDetails,
  handleSaveOrderDetails,
  handleSyncDealValueToItemsSum,
  timeline,
  toggleTimeline,
  busyKey,
  uploadErr,
  orderAttachRef,
  handleOrderAttachmentFile,
  handleOpenAttachment,
  handlePipelineChange,
  handleMaterialTrackChange,
  handleToggleScopeChanged,
  activeTab,
  setActiveTab,
  itemsCount,
  allMaterialsCount,
  toOrderTotal,
  canMunim = false,
  onClose,
}) {
  const [confirmLost, setConfirmLost] = useState(false);

  useEffect(() => {
    setConfirmLost(false);
  }, [order?.id, order?.pipeline_stage]);

  const effTotal = orderPricing?.effectiveTotal ?? Number(order.quoted_total || 0);
  const totalSource =
    orderPricing?.totalSource ?? (Number(order.quoted_total || 0) > 0 ? "quoted" : "unset");
  return (
    <div className="bg-white border-b border-stone-200 p-4 space-y-3 shrink-0">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 space-y-1">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-xs font-mono font-bold text-tfc-oxblood bg-tfc-blush px-2 py-0.5 rounded">
              #{order.project_code}
            </span>
            <h2 className="font-bold text-lg text-stone-900 truncate">
              {order.customer_name}
            </h2>
            {effTotal > 0 ? (
              <span className="text-xs font-bold text-stone-700 bg-stone-100 px-2.5 py-0.5 rounded-lg inline-flex items-center gap-1.5 tabular-nums">
                <span>
                  {formatINR(order.paid_cache_inr)} / {formatINR(effTotal)}
                </span>
                {totalSource === "items_sum" && (
                  <span className="text-[10px] font-semibold text-amber-900 bg-amber-100 px-1.5 py-0.5 rounded">
                    {orderPricing?.isPartial
                      ? `From items (${orderPricing.pricedCount}/${orderPricing.totalCount})`
                      : "From items"}
                  </span>
                )}
              </span>
            ) : Number(order.paid_cache_inr) > 0 ? (
              <span className="text-xs font-bold text-sky-900 bg-sky-50 border border-sky-200 px-2.5 py-0.5 rounded-lg tabular-nums">
                {formatINR(order.paid_cache_inr)} received
              </span>
            ) : null}
            <span
              className={`text-[11px] font-semibold px-2 py-0.5 rounded-full border ${
                PAYMENT_STAGE_PILL_CLASS[order.payment_stage] ||
                "bg-stone-100 text-stone-700 border-stone-200"
              }`}
            >
              Pay:{" "}
              {DEFAULT_PAYMENT_STAGES.find((s) => s.code === order.payment_stage)?.label ||
                (order.payment_stage || "advance_pending").replace(/_/g, " ")}
            </span>
          </div>
          <p className="text-xs text-stone-600 line-clamp-2">
            {order.rough_scope || order.site_area_landmark || "Customer Order"}
          </p>
          {orderPricing?.hasMismatch && (
            <div className="mt-1.5 flex items-center justify-between gap-2 flex-wrap rounded-lg border border-amber-200 bg-amber-50/90 px-2.5 py-1.5 text-[11px] text-amber-950 tabular-nums">
              <span>
                Items sum <b>{formatINR(orderPricing.itemsTotal)}</b> vs Deal Value{" "}
                <b>{formatINR(orderPricing.quotedTotal)}</b> (
                {orderPricing.diffInr > 0 ? "+" : "−"}
                {formatINR(Math.abs(orderPricing.diffInr))})
              </span>
              {handleSyncDealValueToItemsSum && (
                <button
                  type="button"
                  disabled={busyKey === "sync-deal"}
                  onClick={() => handleSyncDealValueToItemsSum(orderPricing.itemsTotal)}
                  className="min-h-[30px] px-2.5 rounded-md bg-amber-900 text-white font-bold text-[11px] flex items-center gap-1 tabular-nums disabled:opacity-60"
                >
                  {busyKey === "sync-deal" && (
                    <Loader2 className="w-3 h-3 animate-spin" />
                  )}
                  <span>Sync Deal Value to {formatINR(orderPricing.itemsTotal)}</span>
                </button>
              )}
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={onClose}
          aria-label="Close order drawer"
          className="min-h-[44px] min-w-[44px] rounded-lg border border-stone-200 bg-white flex items-center justify-center text-stone-600 hover:bg-stone-100 shrink-0"
        >
          <X className="w-5 h-5" />
        </button>
      </div>

      {/* Quick Action Strip & Collapsible Pipeline Controls */}
      <div className="flex items-center justify-between gap-2 flex-wrap text-xs">
        <div className="flex items-center gap-1.5 flex-wrap">
          <button
            type="button"
            onClick={() => setShowOrderControls((v) => !v)}
            className="min-h-[36px] px-2.5 rounded-lg border border-stone-200 bg-stone-50 font-semibold text-stone-700 flex items-center gap-1"
          >
            <span>
              Stage:{" "}
              {pipelineStages.find((s) => s.code === order.pipeline_stage)?.label ||
                order.pipeline_stage}
            </span>
            {showOrderControls ? (
              <ChevronUp className="w-3.5 h-3.5" />
            ) : (
              <ChevronDown className="w-3.5 h-3.5" />
            )}
          </button>

          <button
            type="button"
            onClick={startEditOrderDetails}
            className="min-h-[36px] px-2.5 rounded-lg border border-stone-200 bg-white font-semibold text-stone-700 flex items-center gap-1"
          >
            <Pencil className="w-3.5 h-3.5" />
            <span>{editingOrder ? "Close Edit" : "Edit Order"}</span>
          </button>

          <button
            type="button"
            disabled={busyKey === "timeline"}
            onClick={toggleTimeline}
            className="min-h-[36px] px-2.5 rounded-lg border border-stone-200 bg-white font-semibold text-stone-700 flex items-center gap-1 disabled:opacity-60"
          >
            {busyKey === "timeline" ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <History className="w-3.5 h-3.5" />
            )}
            <span>History</span>
          </button>

          {attachmentPaths.map((p, idx) => {
            const isPdf = String(p).toLowerCase().endsWith(".pdf");
            const label =
              attachmentPaths.length > 1
                ? `${isPdf ? "Spec PDF" : "File"} ${idx + 1}`
                : isPdf
                ? "Spec PDF"
                : "Attachment";
            return (
              <button
                key={p}
                type="button"
                disabled={busyKey === `att:${p}`}
                onClick={() => handleOpenAttachment(p)}
                className="min-h-[36px] px-2.5 rounded-lg border border-tfc-blush-border bg-tfc-blush font-semibold text-tfc-oxblood flex items-center gap-1"
              >
                <FileText className="w-3.5 h-3.5" />
                <span>{label}</span>
              </button>
            );
          })}

          <input
            ref={orderAttachRef}
            type="file"
            accept="image/*,application/pdf"
            onChange={handleOrderAttachmentFile}
            className="hidden"
          />
          <button
            type="button"
            disabled={busyKey === "att_upload"}
            onClick={() => orderAttachRef.current?.click()}
            className="min-h-[36px] px-2.5 rounded-lg border border-stone-200 bg-white font-semibold text-stone-700 flex items-center gap-1 disabled:opacity-60"
          >
            {busyKey === "att_upload" ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Plus className="w-3.5 h-3.5" />
            )}
            <span>{busyKey === "att_upload" ? "Uploading..." : "Attach Spec / Sizing"}</span>
          </button>
        </div>

        {order.pipeline_stage !== "lost" &&
          (confirmLost ? (
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="text-[11px] font-semibold text-rose-800">
                Mark order lost?
              </span>
              <button
                type="button"
                disabled={busyKey === "order"}
                onClick={() => {
                  setConfirmLost(false);
                  handlePipelineChange("lost");
                }}
                className="min-h-[36px] px-2.5 rounded-lg bg-rose-700 hover:bg-rose-800 text-white font-bold text-xs disabled:opacity-60 transition"
              >
                Confirm Lost
              </button>
              <button
                type="button"
                onClick={() => setConfirmLost(false)}
                className="min-h-[36px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold text-stone-700 text-xs"
              >
                Cancel
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setConfirmLost(true)}
              className="min-h-[36px] px-2.5 rounded-lg border border-rose-200 bg-rose-50 font-semibold text-rose-700 flex items-center gap-1"
            >
              <Archive className="w-3.5 h-3.5" />
              <span>Mark Lost</span>
            </button>
          ))}
      </div>

      {uploadErr && (
        <p className="text-xs font-medium text-rose-700 bg-rose-50 border border-rose-200 rounded-lg px-2.5 py-1.5">
          {uploadErr}
        </p>
      )}

      {showOrderControls && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-1 bg-stone-50 p-3 rounded-lg border border-stone-200">
          <div className="space-y-1">
            <label className="text-[11px] font-bold uppercase text-stone-500">
              Pipeline Stage
            </label>
            <select
              value={order.pipeline_stage}
              disabled={busyKey === "order"}
              onChange={(e) => handlePipelineChange(e.target.value)}
              className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white font-semibold"
            >
              {pipelineStages.map((s) => (
                <option key={s.code} value={s.code}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label className="text-[11px] font-bold uppercase text-stone-500">
              Material Track
            </label>
            <select
              value={order.material_stage}
              disabled={busyKey === "order"}
              onChange={(e) => handleMaterialTrackChange(e.target.value)}
              className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white font-semibold"
            >
              {materialStages.map((m) => (
                <option key={m.code} value={m.code}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label className="text-[11px] font-bold uppercase text-stone-500">
              {order.pipeline_stage === "estimating"
                ? "Estimator"
                : "Sizing & Scope"}
            </label>
            {order.pipeline_stage === "estimating" ? (
              <select
                value={(order.estimator_ids || [])[0] || ""}
                onChange={(e) =>
                  handlePipelineChange("estimating", {
                    estimator_ids: e.target.value ? [e.target.value] : [],
                  })
                }
                className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white"
              >
                <option value="">Assign Estimator...</option>
                {operators.map((op) => (
                  <option key={op.id} value={op.id}>
                    {op.full_name}
                  </option>
                ))}
              </select>
            ) : (
              <div className="flex items-center gap-1.5">
                <select
                  value={order.sizing_mistri_id || ""}
                  onChange={(e) =>
                    handlePipelineChange(order.pipeline_stage, {
                      sizing_mistri_id: e.target.value || null,
                    })
                  }
                  className="flex-1 min-h-[40px] px-2 rounded-lg border border-stone-300 text-xs bg-white"
                >
                  <option value="">Sizing Mistri...</option>
                  {allAssignees.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.full_name}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={busyKey === "scope"}
                  onClick={handleToggleScopeChanged}
                  className={`min-h-[40px] px-2.5 rounded-lg border text-[11px] font-semibold shrink-0 inline-flex items-center gap-1 disabled:opacity-60 ${
                    order.boq_scope_changed
                      ? "bg-amber-100 border-amber-400 text-amber-950"
                      : "bg-white border-stone-300 text-stone-600"
                  }`}
                >
                  {order.boq_scope_changed ? (
                    <>
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                      <span>Scope Changed</span>
                    </>
                  ) : (
                    <>
                      <Check className="w-3.5 h-3.5 shrink-0" />
                      <span>Scope OK</span>
                    </>
                  )}
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {editingOrder && (
        <form
          onSubmit={handleSaveOrderDetails}
          className="bg-tfc-linen/70 rounded-lg border border-tfc-blush-border p-3 space-y-2"
        >
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
            <Field label="Deal Value (₹)">
              <input
                type="number"
                value={editingOrder.quoted_total}
                onChange={(e) =>
                  setEditingOrder({ ...editingOrder, quoted_total: e.target.value })
                }
                placeholder="Deal Value ₹"
                className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white"
              />
            </Field>
            <Field label="Paid / Advance (₹)">
              <input
                type="number"
                min="0"
                value={editingOrder.paid_cache_inr}
                onChange={(e) => {
                  const val = e.target.value;
                  const numPaid = Number(val || 0);
                  const numQuoted = Number(editingOrder.quoted_total || 0);
                  const effTarget =
                    numQuoted > 0
                      ? numQuoted
                      : orderPricing?.totalSource === "items_sum"
                      ? orderPricing.itemsTotal
                      : 0;
                  const canComplete =
                    numQuoted > 0 ||
                    ((orderPricing?.totalCount || 0) > 0 &&
                      orderPricing?.pricedCount === orderPricing?.totalCount);
                  let nextStage = editingOrder.payment_stage;
                  if (numPaid <= 0) {
                    nextStage = "advance_pending";
                  } else if (effTarget > 0 && numPaid >= effTarget && canComplete) {
                    nextStage = "payment_complete";
                  } else if (nextStage === "advance_pending") {
                    nextStage = "advance_in";
                  } else if (
                    nextStage === "payment_complete" &&
                    (effTarget <= 0 || numPaid < effTarget || !canComplete)
                  ) {
                    nextStage = "partial_paid";
                  }
                  setEditingOrder({
                    ...editingOrder,
                    paid_cache_inr: val,
                    payment_stage: nextStage,
                  });
                }}
                placeholder="Paid / Advance ₹"
                className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white"
              />
            </Field>
            <Field label="Payment Status">
              <select
                value={editingOrder.payment_stage}
                onChange={(e) =>
                  setEditingOrder({ ...editingOrder, payment_stage: e.target.value })
                }
                className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white font-semibold"
              >
                {(lookups?.payment_stages?.length
                  ? lookups.payment_stages
                  : DEFAULT_PAYMENT_STAGES
                ).map((s) => (
                  <option key={s.code} value={s.code}>
                    {s.label}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <Field label="Promised Delivery Date">
              <input
                type="date"
                value={editingOrder.promised_delivery_date}
                onChange={(e) =>
                  setEditingOrder({
                    ...editingOrder,
                    promised_delivery_date: e.target.value,
                  })
                }
                className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white"
              />
            </Field>
            <Field label="Phone">
              <input
                value={editingOrder.phone}
                onChange={(e) =>
                  setEditingOrder({ ...editingOrder, phone: e.target.value })
                }
                placeholder="Phone"
                className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white"
              />
            </Field>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <Field label="Site Area / City">
              <input
                value={editingOrder.site_area_landmark}
                onChange={(e) =>
                  setEditingOrder({
                    ...editingOrder,
                    site_area_landmark: e.target.value,
                  })
                }
                placeholder="Site Area / City"
                className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white"
              />
            </Field>
            <Field label="Rough Scope">
              <input
                value={editingOrder.rough_scope}
                onChange={(e) =>
                  setEditingOrder({ ...editingOrder, rough_scope: e.target.value })
                }
                placeholder="Rough Scope"
                className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white"
              />
            </Field>
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditingOrder(null)}
              className="min-h-[36px] px-3 rounded-lg border border-stone-300 bg-white text-xs font-semibold"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busyKey === "order-edit"}
              className="min-h-[36px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center gap-1.5 disabled:opacity-60 transition"
            >
              {busyKey === "order-edit" && (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              )}
              <span>{busyKey === "order-edit" ? "Saving..." : "Save Order"}</span>
            </button>
          </div>
        </form>
      )}

      {timeline && (
        <div className="bg-stone-50 rounded-lg border border-stone-200 p-2.5 space-y-1.5 max-h-40 overflow-y-auto">
          {timeline.length === 0 ? (
            <div className="text-xs text-stone-400">No stage history yet.</div>
          ) : (
            timeline.map((ev) => (
              <div
                key={ev.id}
                className={`text-xs flex items-start justify-between gap-2 ${
                  ev.is_undone ? "line-through text-stone-400" : "text-stone-700"
                }`}
              >
                <div>
                  <b>{formatTrackLabel(ev.track)}</b>
                  {ev.item_name ? ` (${ev.item_name})` : ""}:{" "}
                  {ev.from_stage
                    ? formatStageCode(ev.track, ev.from_stage, lookups)
                    : "Start"}{" "}
                  to <b>{formatStageCode(ev.track, ev.to_stage, lookups)}</b>
                  <span className="text-stone-400"> • {ev.actor_name}</span>
                </div>
                <span className="text-stone-400 shrink-0 tabular-nums">
                  {formatDate(ev.created_at)}
                </span>
              </div>
            ))
          )}
        </div>
      )}

      {/* Segmented Tab Switcher: Furniture Items vs Customer Material Rollup (+ Munim-only P&L) */}
      <div className={`grid ${canMunim ? "grid-cols-3" : "grid-cols-2"} gap-1.5 bg-stone-100 p-1 rounded-lg`}>
        <button
          type="button"
          onClick={() => setActiveTab("items")}
          className={`min-h-[40px] px-3 rounded-md text-xs font-bold flex items-center justify-center gap-1.5 tabular-nums transition ${
            activeTab === "items"
              ? "bg-white text-tfc-oxblood shadow-sm"
              : "text-stone-600 hover:text-stone-900"
          }`}
        >
          <Armchair className="w-3.5 h-3.5 shrink-0" />
          <span>Furniture Items ({itemsCount})</span>
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("materials")}
          className={`min-h-[40px] px-3 rounded-md text-xs font-bold flex items-center justify-center gap-1.5 tabular-nums transition ${
            activeTab === "materials"
              ? "bg-white text-tfc-oxblood shadow-sm"
              : "text-stone-600 hover:text-stone-900"
          }`}
        >
          <Layers className="w-3.5 h-3.5 shrink-0" />
          <span>All Materials ({allMaterialsCount})</span>
          {toOrderTotal > 0 && (
            <span className="px-1.5 py-0.5 rounded-full bg-amber-200 text-amber-950 text-[10px]">
              {toOrderTotal} To Order
            </span>
          )}
        </button>
        {canMunim && (
          <button
            type="button"
            onClick={() => setActiveTab("pnl")}
            className={`min-h-[40px] px-3 rounded-md text-xs font-bold flex items-center justify-center gap-1.5 transition ${
              activeTab === "pnl"
                ? "bg-white text-tfc-oxblood shadow-sm"
                : "text-stone-600 hover:text-stone-900"
            }`}
          >
            <PieChart className="w-3.5 h-3.5 shrink-0" />
            <span>P&amp;L</span>
          </button>
        )}
      </div>
    </div>
  );
}
