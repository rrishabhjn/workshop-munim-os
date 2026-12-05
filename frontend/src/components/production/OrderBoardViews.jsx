import { ChevronDown, ChevronRight } from "lucide-react";
import { formatINR } from "../../lib/format";
import {
  ItemProgressBlock,
  MaterialStatusBadge,
  MistriChips,
  PaymentGateBanner,
  PaymentSummaryBlock,
  PipelineStageBadge,
  ScopeChangedBadge,
} from "./OrderSummaryParts";

function OrderGridCard({ entry, isSelected, onSelectOrder, compact = false }) {
  const { order, meta } = entry;
  const showLocality =
    Boolean(order.site_area_landmark) &&
    !(order.customer_name || "")
      .toLowerCase()
      .includes(order.site_area_landmark.toLowerCase());

  return (
    <div
      id={`order-card-${order.id}`}
      onClick={() => onSelectOrder(order.id)}
      className={`bg-white rounded-lg border ${
        compact ? "p-3" : "p-4"
      } cursor-pointer transition flex flex-col justify-between gap-2.5 hover:shadow-md ${
        isSelected
          ? "border-tfc-oxblood ring-2 ring-tfc-blush-border shadow-md"
          : "border-stone-200"
      }`}
    >
      <div className="space-y-2">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-1.5 flex-wrap min-w-0">
            <span className="text-[11px] font-mono font-bold text-tfc-oxblood bg-tfc-blush px-2 py-0.5 rounded">
              #{order.project_code}
            </span>
            <ScopeChangedBadge show={Boolean(order.boq_scope_changed)} />
          </div>
          <ChevronRight className="w-4 h-4 text-stone-400 shrink-0 mt-0.5" />
        </div>

        <div className="space-y-0.5">
          <h3 className="font-bold text-base text-stone-900 leading-snug">
            {order.customer_name}
          </h3>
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

        <div className="flex items-center gap-1.5 flex-wrap">
          <PipelineStageBadge order={order} stageLabel={meta.stageLabel} />
          <MaterialStatusBadge order={order} meta={meta} />
        </div>
      </div>

      <div className="space-y-2 pt-2 border-t border-stone-100">
        <ItemProgressBlock meta={meta} compact={compact} />
        <MistriChips order={order} meta={meta} maxVisible={compact ? 2 : 3} />
        <div className="pt-1 border-t border-stone-100">
          <PaymentSummaryBlock order={order} meta={meta} />
        </div>
        <PaymentGateBanner show={meta.showPaymentGate} />
      </div>
    </div>
  );
}

export default function OrderBoardViews({
  viewMode,
  groups,
  selectedOrderId,
  collapsedGroups,
  onToggleGroup,
  onSelectOrder,
}) {
  if (viewMode === "board") {
    const activeColumns = groups.filter((g) => g.id !== "completed_match");
    const completedGroup = groups.find((g) => g.id === "completed_match");
    const gridColsClass =
      activeColumns.length === 1
        ? "grid-cols-1"
        : activeColumns.length === 2
        ? "grid-cols-1 lg:grid-cols-2"
        : "grid-cols-1 lg:grid-cols-3";

    return (
      <div className="space-y-4">
        {activeColumns.length > 0 && (
          <div className={`grid ${gridColsClass} gap-4 items-start`}>
            {activeColumns.map((group) => (
              <section
                key={group.id}
                className="bg-stone-100/80 rounded-xl border border-stone-200 p-3 space-y-3"
              >
                <div className="flex items-center justify-between gap-2 pb-1 border-b border-stone-200/80">
                  <div className="flex items-center gap-2 min-w-0">
                    <span
                      className={`w-2.5 h-2.5 rounded-full shrink-0 ${group.dotClass}`}
                    />
                    <div className="min-w-0">
                      <h2 className="text-sm font-bold text-stone-900 truncate">
                        {group.title}
                      </h2>
                      <p className="text-[11px] text-stone-500 truncate">
                        {group.subtitle}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {group.pendingInr > 0 && (
                      <span className="text-[11px] font-bold text-tfc-oxblood tabular-nums">
                        {formatINR(group.pendingInr)} due
                      </span>
                    )}
                    <span
                      className={`text-[11px] font-bold px-2 py-0.5 rounded-full border tabular-nums ${group.badgeClass}`}
                    >
                      {group.entries.length}
                    </span>
                  </div>
                </div>

                <div className="space-y-2.5">
                  {group.entries.map((entry) => (
                    <OrderGridCard
                      key={entry.order.id}
                      entry={entry}
                      isSelected={selectedOrderId === entry.order.id}
                      onSelectOrder={onSelectOrder}
                      compact
                    />
                  ))}
                </div>
              </section>
            ))}
          </div>
        )}

        {completedGroup && (
          <section className="space-y-2.5">
            <div className="flex items-center gap-2 px-1">
              <span
                className={`w-2.5 h-2.5 rounded-full shrink-0 ${completedGroup.dotClass}`}
              />
              <h2 className="text-sm font-bold text-stone-900">
                {completedGroup.title} ({completedGroup.entries.length})
              </h2>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
              {completedGroup.entries.map((entry) => (
                <OrderGridCard
                  key={entry.order.id}
                  entry={entry}
                  isSelected={selectedOrderId === entry.order.id}
                  onSelectOrder={onSelectOrder}
                />
              ))}
            </div>
          </section>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {groups.map((group) => {
        const isCollapsed = Boolean(collapsedGroups[group.id]);
        return (
          <section key={group.id} className="space-y-3">
            <button
              type="button"
              onClick={() => onToggleGroup(group.id)}
              aria-expanded={!isCollapsed}
              className="w-full min-h-[44px] px-3 py-2 rounded-lg bg-white border border-stone-200 flex items-center justify-between gap-2 text-left hover:bg-stone-50 transition"
            >
              <div className="flex items-center gap-2 min-w-0">
                {isCollapsed ? (
                  <ChevronRight className="w-4 h-4 text-stone-500 shrink-0" />
                ) : (
                  <ChevronDown className="w-4 h-4 text-stone-500 shrink-0" />
                )}
                <span
                  className={`w-2.5 h-2.5 rounded-full shrink-0 ${group.dotClass}`}
                />
                <span className="font-bold text-sm text-stone-900">
                  {group.title}
                </span>
                <span
                  className={`text-[11px] font-bold px-2 py-0.5 rounded-full border tabular-nums ${group.badgeClass}`}
                >
                  {group.entries.length}
                </span>
                <span className="hidden sm:inline text-xs text-stone-500 truncate">
                  · {group.subtitle}
                </span>
              </div>
              {group.pendingInr > 0 && (
                <span className="text-xs font-bold text-tfc-oxblood tabular-nums shrink-0">
                  {formatINR(group.pendingInr)} due
                </span>
              )}
            </button>

            {!isCollapsed && (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
                {group.entries.map((entry) => (
                  <OrderGridCard
                    key={entry.order.id}
                    entry={entry}
                    isSelected={selectedOrderId === entry.order.id}
                    onSelectOrder={onSelectOrder}
                  />
                ))}
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}
