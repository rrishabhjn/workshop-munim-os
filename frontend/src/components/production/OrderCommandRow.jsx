import { ChevronDown, ChevronRight, Layers } from "lucide-react";
import { fmtQty, ITEM_STAGE_PILL_CLASS } from "./orderUtils";
import { ITEM_STAGE_LABELS } from "./ordersBoardUtils";
import {
  ItemProgressBlock,
  MaterialStatusBadge,
  MistriChips,
  PaymentGateBanner,
  PaymentSummaryBlock,
  PipelineStageBadge,
  ScopeChangedBadge,
} from "./OrderSummaryParts";

export default function OrderCommandRow({
  entry,
  peopleById,
  isSelected,
  isExpanded,
  onToggleExpand,
  onSelectOrder,
}) {
  const { order, meta } = entry;
  const items = order.items || [];
  const hasItems = items.length > 0;
  const showLocality =
    Boolean(order.site_area_landmark) &&
    !(order.customer_name || "")
      .toLowerCase()
      .includes(order.site_area_landmark.toLowerCase());

  return (
    <div
      id={`order-card-${order.id}`}
      className={`bg-white rounded-lg border transition ${
        isSelected
          ? "border-tfc-oxblood ring-2 ring-tfc-blush-border shadow-md"
          : "border-stone-200 hover:border-stone-300 hover:shadow-sm"
      }`}
    >
      <div
        onClick={() => onSelectOrder(order.id)}
        className="p-3.5 cursor-pointer space-y-2.5"
      >
        <div className="grid grid-cols-1 md:grid-cols-12 gap-2.5 md:gap-3 items-start md:items-center">
          {/* Col 1-4: Chevron + Code + Customer + Locality + Scope */}
          <div className="md:col-span-4 flex items-start gap-2 min-w-0">
            {hasItems ? (
              <button
                type="button"
                aria-expanded={isExpanded}
                aria-label={`Peek items for ${order.customer_name}`}
                onClick={(e) => {
                  e.stopPropagation();
                  onToggleExpand(order.id);
                }}
                className="min-h-[44px] min-w-[44px] -ml-1.5 -my-1 flex items-center justify-center rounded-lg text-stone-500 hover:text-tfc-oxblood hover:bg-tfc-blush/60 shrink-0 transition"
              >
                {isExpanded ? (
                  <ChevronDown className="w-4 h-4" />
                ) : (
                  <ChevronRight className="w-4 h-4" />
                )}
              </button>
            ) : (
              <div className="hidden md:block w-[38px] shrink-0" />
            )}

            <div className="min-w-0 flex-1 space-y-0.5">
              <div className="flex items-center gap-1.5 flex-wrap">
                <span className="text-[11px] font-mono font-bold text-tfc-oxblood bg-tfc-blush px-2 py-0.5 rounded shrink-0">
                  #{order.project_code}
                </span>
                <h3 className="font-bold text-sm text-stone-900 leading-snug truncate">
                  {order.customer_name}
                </h3>
              </div>
              {showLocality && (
                <div className="text-[11px] font-medium text-stone-500">
                  {order.site_area_landmark}
                </div>
              )}
              {order.rough_scope && (
                <p className="text-xs text-stone-600 line-clamp-2 pt-0.5">
                  {order.rough_scope}
                </p>
              )}
            </div>
          </div>

          {/* Col 5-6: Stage + Scope Alert + Material Readiness */}
          <div className="md:col-span-2 flex items-center md:items-start md:flex-col gap-1.5 flex-wrap">
            <PipelineStageBadge order={order} stageLabel={meta.stageLabel} />
            <ScopeChangedBadge show={Boolean(order.boq_scope_changed)} />
            <MaterialStatusBadge order={order} meta={meta} />
          </div>

          {/* Col 7-8: Item Progress */}
          <div className="md:col-span-2 min-w-0">
            <ItemProgressBlock meta={meta} />
          </div>

          {/* Col 9-10: Assigned Mistris */}
          <div className="md:col-span-2 min-w-0">
            <MistriChips order={order} meta={meta} />
          </div>

          {/* Col 11-12: Payment & Balance */}
          <div className="md:col-span-2 flex items-center justify-between md:justify-end gap-2">
            <PaymentSummaryBlock order={order} meta={meta} alignRight />
            <ChevronRight className="w-4 h-4 text-stone-400 shrink-0 hidden md:block" />
          </div>
        </div>

        <PaymentGateBanner show={meta.showPaymentGate} />
      </div>

      {/* Read-only Inline Item Peek Panel */}
      {isExpanded && hasItems && (
        <div
          onClick={(e) => e.stopPropagation()}
          className="bg-stone-50/90 border-t border-stone-200/80 px-4 py-3 space-y-2 rounded-b-lg"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-stone-500 tabular-nums">
              Items Breakdown ({items.length})
            </span>
            <button
              type="button"
              onClick={() => onSelectOrder(order.id)}
              className="min-h-[36px] px-2.5 rounded-md text-xs font-bold text-tfc-oxblood hover:bg-tfc-blush transition"
            >
              Open full order →
            </button>
          </div>
          <div className="divide-y divide-stone-200/70 bg-white rounded-lg border border-stone-200">
            {items.map((it) => {
              const qtyVal = Number(it.quantity ?? 1);
              const shopName =
                peopleById[it.production_mistri_id]?.full_name ||
                it.assigned_karigar ||
                "";
              const siteName =
                peopleById[it.assembly_mistri_id]?.full_name || "";
              const itemMats = it.materials || [];
              const needMat = itemMats.filter((m) => m.status === "needed").length;
              const ordMat = itemMats.filter((m) => m.status === "ordered").length;
              const stageCls =
                ITEM_STAGE_PILL_CLASS[it.stage] ||
                "bg-stone-100 text-stone-800 border-stone-300";
              const itemStageLabel =
                ITEM_STAGE_LABELS[it.stage] ||
                (it.stage || "in_shop").replace(/_/g, " ");

              return (
                <div
                  key={it.id}
                  className="px-3 py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-1.5 text-xs"
                >
                  <div className="flex items-center gap-2 flex-wrap min-w-0">
                    <span className="font-semibold text-stone-900">
                      {it.item_name}
                    </span>
                    {qtyVal !== 1 && (
                      <span className="text-[11px] font-bold px-1.5 py-0.5 rounded bg-stone-100 text-stone-700 tabular-nums">
                        ×{fmtQty(qtyVal)}
                      </span>
                    )}
                    <span
                      className={`text-[11px] font-semibold px-2 py-0.5 rounded-full border ${stageCls}`}
                    >
                      {itemStageLabel}
                    </span>
                    {itemMats.length > 0 && (
                      <span
                        className={`text-[11px] font-semibold px-2 py-0.5 rounded-md inline-flex items-center gap-1 tabular-nums ${
                          needMat > 0
                            ? "bg-amber-100 text-amber-950"
                            : ordMat > 0
                            ? "bg-sky-50 text-sky-900"
                            : "bg-emerald-50 text-emerald-800"
                        }`}
                      >
                        <Layers className="w-3 h-3 shrink-0" />
                        <span>
                          {needMat > 0
                            ? `${needMat} To Order`
                            : ordMat > 0
                            ? `${ordMat} Ordered`
                            : `${itemMats.length} In Shop`}
                        </span>
                      </span>
                    )}
                  </div>

                  <div className="text-[11px] text-stone-600 flex items-center gap-2 flex-wrap">
                    {shopName && <span>Shop: {shopName}</span>}
                    {siteName && <span>Site: {siteName}</span>}
                    {!shopName && !siteName && (
                      <span className="text-stone-400 italic">Unassigned</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
