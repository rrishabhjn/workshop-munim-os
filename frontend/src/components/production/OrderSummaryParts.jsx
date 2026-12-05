import { AlertTriangle, Check, Hammer, Layers } from "lucide-react";
import { formatINR } from "../../lib/format";
import {
  PAYMENT_STAGE_LABELS,
  PAYMENT_STAGE_PILL_CLASS,
} from "./ordersBoardUtils";

export function PipelineStageBadge({ order, stageLabel }) {
  const isCompleted = order.pipeline_stage === "completed";
  return (
    <span
      className={`text-[11px] font-semibold px-2 py-0.5 rounded-full border inline-flex items-center gap-1 ${
        isCompleted
          ? "bg-emerald-50 text-emerald-800 border-emerald-200"
          : order.pipeline_stage === "on_hold"
          ? "bg-stone-100 text-stone-700 border-stone-300"
          : order.pipeline_stage === "lost"
          ? "bg-rose-50 text-rose-700 border-rose-200"
          : "bg-tfc-blush text-tfc-oxblood border-tfc-blush-border"
      }`}
    >
      {isCompleted && <Check className="w-3 h-3 shrink-0" />}
      <span>{stageLabel}</span>
    </span>
  );
}

export function ScopeChangedBadge({ show }) {
  if (!show) return null;
  return (
    <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-100 text-amber-950 border border-amber-300 inline-flex items-center gap-1">
      <AlertTriangle className="w-3 h-3 shrink-0 text-amber-700" />
      <span>Scope Changed</span>
    </span>
  );
}

export function MaterialStatusBadge({ order, meta }) {
  const { matCounts, matTrackLabel } = meta;
  if (matCounts.total > 0) {
    if (matCounts.needed > 0) {
      return (
        <span className="text-[11px] font-bold px-2 py-0.5 rounded-md bg-amber-100 text-amber-950 border border-amber-200 inline-flex items-center gap-1 tabular-nums">
          <Layers className="w-3 h-3 shrink-0" />
          <span>{matCounts.needed} To Order</span>
        </span>
      );
    }
    if (matCounts.ordered > 0) {
      return (
        <span className="text-[11px] font-bold px-2 py-0.5 rounded-md bg-sky-50 text-sky-900 border border-sky-200 inline-flex items-center gap-1 tabular-nums">
          <Layers className="w-3 h-3 shrink-0" />
          <span>{matCounts.ordered} Ordered</span>
        </span>
      );
    }
    return (
      <span className="text-[11px] font-bold px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-800 border border-emerald-200 inline-flex items-center gap-1 tabular-nums">
        <Layers className="w-3 h-3 shrink-0" />
        <span>{matCounts.in_shop} In Shop</span>
      </span>
    );
  }

  if (order.material_stage && order.material_stage !== "not_started") {
    return (
      <span
        className={`text-[11px] font-semibold px-2 py-0.5 rounded-md border inline-flex items-center gap-1 ${
          order.material_stage === "all_in_shop"
            ? "bg-emerald-50 text-emerald-800 border-emerald-200"
            : "bg-sky-50 text-sky-900 border-sky-200"
        }`}
      >
        <Layers className="w-3 h-3 shrink-0" />
        <span>{matTrackLabel}</span>
      </span>
    );
  }

  return null;
}

export function ItemProgressBlock({ meta, compact = false }) {
  const { itemCounts, progressSegments } = meta;
  if (itemCounts.total === 0) {
    return (
      <span className="inline-block text-[11px] px-2 py-0.5 rounded-md bg-stone-50 text-stone-400 border border-stone-200">
        No items yet
      </span>
    );
  }

  return (
    <div className="space-y-1.5">
      <div
        className="w-full h-2 rounded-full bg-stone-200 overflow-hidden flex"
        aria-label={`Item progress: ${itemCounts.qc_done} of ${itemCounts.total} QC Done`}
      >
        {progressSegments.qc_done > 0 && (
          <div
            className="h-full bg-emerald-500"
            style={{ width: `${progressSegments.qc_done}%` }}
          />
        )}
        {progressSegments.at_site > 0 && (
          <div
            className="h-full bg-sky-500"
            style={{ width: `${progressSegments.at_site}%` }}
          />
        )}
        {progressSegments.packed_ready > 0 && (
          <div
            className="h-full bg-amber-400"
            style={{ width: `${progressSegments.packed_ready}%` }}
          />
        )}
        {progressSegments.in_shop > 0 && (
          <div
            className="h-full bg-stone-400"
            style={{ width: `${progressSegments.in_shop}%` }}
          />
        )}
      </div>
      <div className="flex items-center gap-1 flex-wrap text-[11px] tabular-nums">
        {itemCounts.in_shop > 0 && (
          <span className="font-semibold px-1.5 py-0.5 rounded bg-stone-100 text-stone-800">
            {compact ? `Shop ${itemCounts.in_shop}` : `In Shop: ${itemCounts.in_shop}`}
          </span>
        )}
        {itemCounts.packed_ready > 0 && (
          <span className="font-semibold px-1.5 py-0.5 rounded bg-amber-100 text-amber-950">
            Packed: {itemCounts.packed_ready}
          </span>
        )}
        {itemCounts.at_site > 0 && (
          <span className="font-semibold px-1.5 py-0.5 rounded bg-sky-100 text-sky-900">
            {compact ? `Site ${itemCounts.at_site}` : `At Site: ${itemCounts.at_site}`}
          </span>
        )}
        {itemCounts.qc_done > 0 && (
          <span className="font-semibold px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-900">
            QC: {itemCounts.qc_done}/{itemCounts.total}
          </span>
        )}
      </div>
    </div>
  );
}

export function MistriChips({ order, meta, maxVisible = 2 }) {
  const { list, hasMistri, estimators } = meta.mistris;
  if (hasMistri) {
    const visible = list.slice(0, maxVisible);
    const overflow = list.length - visible.length;
    return (
      <div className="flex items-center gap-1 flex-wrap">
        {visible.map((m) => (
          <span
            key={m.key}
            title={m.roles.length ? `${m.name} (${m.roles.join(" / ")})` : m.name}
            className="text-[11px] font-medium px-2 py-0.5 rounded-md bg-stone-100 text-stone-800 border border-stone-200/80 inline-flex items-center gap-1 max-w-[140px]"
          >
            <Hammer className="w-3 h-3 shrink-0 text-stone-500" />
            <span className="truncate">{m.name}</span>
          </span>
        ))}
        {overflow > 0 && (
          <span className="text-[11px] font-bold px-1.5 py-0.5 rounded-md bg-stone-100 text-stone-600 tabular-nums">
            +{overflow}
          </span>
        )}
      </div>
    );
  }

  if (estimators.length > 0 && meta.phase === "pre_production") {
    return (
      <div className="flex items-center gap-1 flex-wrap">
        <span className="text-[11px] font-medium px-2 py-0.5 rounded-md bg-sky-50 text-sky-900 border border-sky-200 truncate max-w-[160px]">
          Est: {estimators.map((e) => e.name).join(", ")}
        </span>
      </div>
    );
  }

  if (
    order.pipeline_stage === "execution" ||
    order.pipeline_stage === "site_sizing_boq"
  ) {
    return (
      <span className="text-[11px] font-medium text-stone-400 italic">
        Unassigned
      </span>
    );
  }

  return <span className="text-[11px] text-stone-400">—</span>;
}

export function PaymentSummaryBlock({ order, meta, alignRight = false }) {
  const { pricing, paidInr, balanceInr } = meta;
  const payLabel =
    PAYMENT_STAGE_LABELS[order.payment_stage] ||
    (order.payment_stage || "advance_pending").replace(/_/g, " ");

  return (
    <div
      className={`flex flex-col gap-1 ${
        alignRight ? "md:items-end md:text-right" : "items-start"
      }`}
    >
      {pricing.effectiveTotal > 0 ? (
        <div className="flex items-center gap-1.5 flex-wrap tabular-nums">
          <span className="text-xs font-bold text-stone-800">
            {formatINR(paidInr)} / {formatINR(pricing.effectiveTotal)}
          </span>
          {pricing.totalSource === "items_sum" && (
            <span className="text-[10px] font-semibold text-amber-900 bg-amber-100 px-1.5 py-0.5 rounded">
              {pricing.isPartial
                ? `Items ${pricing.pricedCount}/${pricing.totalCount}`
                : "From items"}
            </span>
          )}
        </div>
      ) : paidInr > 0 ? (
        <span className="text-xs font-bold text-sky-900 bg-sky-50 border border-sky-200 px-2 py-0.5 rounded-md tabular-nums">
          {formatINR(paidInr)} received
        </span>
      ) : (
        <span className="text-[11px] text-stone-400">Deal ₹ unset</span>
      )}

      <div className="flex items-center gap-1.5 flex-wrap">
        <span
          className={`text-[11px] font-semibold px-2 py-0.5 rounded-full border ${
            PAYMENT_STAGE_PILL_CLASS[order.payment_stage] ||
            "bg-stone-100 text-stone-700 border-stone-200"
          }`}
        >
          Pay: {payLabel}
        </span>
        {pricing.effectiveTotal > 0 &&
          (balanceInr > 0 ? (
            <span className="text-[11px] font-bold text-tfc-oxblood tabular-nums">
              {formatINR(balanceInr)} due
            </span>
          ) : (
            <span className="text-[11px] font-semibold text-emerald-700">
              Settled
            </span>
          ))}
      </div>
    </div>
  );
}

export function PaymentGateBanner({ show }) {
  if (!show) return null;
  return (
    <div className="flex items-center gap-1.5 text-[11px] font-semibold text-amber-950 bg-amber-50 border border-amber-300 rounded-lg px-2.5 py-1.5">
      <AlertTriangle className="w-3.5 h-3.5 text-amber-700 shrink-0" />
      <span>Pre-Dispatch Gate: Packed while payment pending</span>
    </div>
  );
}

export default function OrderSummaryParts() {
  return null;
}
