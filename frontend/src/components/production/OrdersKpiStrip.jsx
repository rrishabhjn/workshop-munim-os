import {
  AlertTriangle,
  FolderKanban,
  Hammer,
  IndianRupee,
  Layers,
} from "lucide-react";
import { formatINR } from "../../lib/format";

export default function OrdersKpiStrip({
  kpis,
  activeFilter,
  onSelectFilter,
}) {
  function handleClick(target) {
    if (target === "active_all") {
      onSelectFilter("active_all");
      return;
    }
    onSelectFilter(activeFilter === target ? "active_all" : target);
  }

  const cards = [
    {
      id: "active_all",
      label: "Active Orders",
      value: kpis.activeCount,
      subtitle: `${kpis.dispatchCount} Dispatch · ${kpis.workshopCount} Shop · ${kpis.preProdCount} Early`,
      icon: FolderKanban,
      tone: "default",
    },
    {
      id: "execution",
      label: "In Execution",
      value: kpis.executionCount,
      subtitle: `${kpis.executionItemsCount} items tracked`,
      icon: Hammer,
      tone: "default",
    },
    {
      id: "needs_material",
      label: "Needs Material",
      value: kpis.needsMaterialCount,
      subtitle:
        kpis.neededMaterialLines > 0
          ? `${kpis.neededMaterialLines} lines to order`
          : "All tracked stocked",
      icon: Layers,
      tone: kpis.needsMaterialCount > 0 ? "amber" : "default",
    },
    {
      id: "packed_gate",
      label: "Packed Gate",
      value: kpis.packedGateCount,
      subtitle:
        kpis.packedGateUnpaidCount > 0
          ? `${kpis.packedGateUnpaidCount} payment due`
          : "Packed items ready",
      icon: AlertTriangle,
      tone:
        kpis.packedGateUnpaidCount > 0
          ? "rose"
          : kpis.packedGateCount > 0
          ? "amber"
          : "default",
    },
    {
      id: "payment_pending",
      label: "Payment Pending",
      value: formatINR(kpis.pendingPaymentTotalInr),
      subtitle: `${kpis.pendingPaymentOrdersCount} orders w/ balance`,
      icon: IndianRupee,
      tone: "oxblood",
    },
  ];

  return (
    <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2.5">
      {cards.map((card) => {
        const Icon = card.icon;
        const isActive = activeFilter === card.id;
        const baseClasses = isActive
          ? "border-tfc-oxblood ring-2 ring-tfc-blush-border bg-tfc-blush/50"
          : card.tone === "rose"
          ? "border-rose-200 bg-rose-50/60 hover:border-rose-300"
          : card.tone === "amber"
          ? "border-amber-200 bg-amber-50/50 hover:border-amber-300"
          : "border-stone-200 bg-white hover:border-stone-300";
        const iconTone =
          card.tone === "rose"
            ? "text-rose-700"
            : card.tone === "amber"
            ? "text-amber-700"
            : "text-tfc-oxblood";

        return (
          <button
            key={card.id}
            type="button"
            data-testid={`kpi-${card.id}`}
            onClick={() => handleClick(card.id)}
            aria-pressed={isActive}
            className={`min-h-[44px] rounded-lg border p-3 text-left transition shadow-sm flex flex-col justify-between gap-1 ${baseClasses}`}
          >
            <div className="flex items-center justify-between gap-1.5 w-full">
              <span className="text-[11px] font-bold uppercase tracking-wide text-stone-600">
                {card.label}
              </span>
              <Icon className={`w-3.5 h-3.5 shrink-0 ${iconTone}`} />
            </div>
            <div className="text-lg font-extrabold text-stone-900 tabular-nums leading-tight">
              {card.value}
            </div>
            <div className="text-[11px] text-stone-500 font-medium truncate w-full tabular-nums">
              {card.subtitle}
            </div>
          </button>
        );
      })}
    </div>
  );
}
