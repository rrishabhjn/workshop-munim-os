import { useEffect, useState } from "react";
import { apiFetch, parseErrorMessage } from "../../lib/api";
import { formatDate, formatINR } from "../../lib/format";
import FurnitureLoader from "../FurnitureLoader";

function PnlItemSection({ title, items }) {
  if (!items || !items.length) return null;
  return (
    <div className="space-y-1.5">
      <div className="text-[11px] font-bold uppercase text-stone-500">{title}</div>
      <div className="bg-white rounded-lg border border-stone-200 divide-y divide-stone-100">
        {items.map((it, idx) => (
          <div
            key={`${it.id || idx}-${it.label}`}
            className="px-3 py-2 flex items-center justify-between gap-2 text-xs"
          >
            <div className="min-w-0">
              <div className="font-semibold text-stone-800 truncate">{it.label}</div>
              <div className="text-[11px] text-stone-500 truncate">
                {[it.date ? formatDate(it.date) : "", it.detail || it.notes || ""]
                  .filter(Boolean)
                  .join(" · ")}
              </div>
            </div>
            <span className="font-bold text-stone-900 tabular-nums shrink-0">
              {formatINR(it.amount_inr)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function OrderPnlTab({ projectId }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!projectId) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    apiFetch(`/api/munim/site-pnl/orders/${encodeURIComponent(projectId)}`)
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((err) => {
        if (!cancelled) setError(parseErrorMessage(err, "Failed loading order P&L."));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  if (loading && !data) {
    return (
      <div className="bg-white rounded-lg border border-stone-200 p-6">
        <FurnitureLoader variant="inline" label="Loading order P&L" />
      </div>
    );
  }
  if (error) {
    return (
      <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">
        {error}
      </div>
    );
  }
  if (!data) return null;

  const dealVal = Number(data.effective_order_total || 0);
  const marginInr = Number(data.deal_margin_inr || 0);
  const marginPos = marginInr >= 0;
  const cashPos = Number(data.cash_position_inr || 0);
  const siteMisc = Number(data.transport_inr || 0) + Number(data.site_other_inr || 0);

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-3 gap-2 tabular-nums">
        <div className="bg-white rounded-lg border border-stone-200 p-3">
          <div className="text-[11px] font-semibold text-stone-500">Deal Value</div>
          <div className="text-sm font-bold text-stone-900 mt-0.5">
            {formatINR(dealVal)}
          </div>
        </div>
        <div className="bg-white rounded-lg border border-stone-200 p-3">
          <div className="text-[11px] font-semibold text-stone-500">Direct Cost</div>
          <div className="text-sm font-bold text-stone-900 mt-0.5">
            {formatINR(data.total_cost_inr || 0)}
          </div>
        </div>
        <div className="bg-white rounded-lg border border-stone-200 p-3">
          <div className="text-[11px] font-semibold text-stone-500">Gross Margin</div>
          <div
            className={`text-sm font-bold mt-0.5 ${
              dealVal > 0
                ? marginPos
                  ? "text-emerald-700"
                  : "text-rose-700"
                : "text-stone-500"
            }`}
          >
            {dealVal > 0
              ? `${marginPos ? "+" : ""}${formatINR(marginInr)} (${data.deal_margin_pct}%)`
              : "Unset"}
          </div>
        </div>
      </div>

      <div className="bg-white rounded-lg border border-stone-200 px-3 py-2 text-xs text-stone-700 flex flex-wrap gap-x-3 gap-y-1 tabular-nums">
        <span>
          Collected: <b className="text-emerald-800">{formatINR(data.collected_inr || 0)}</b>
        </span>
        <span>
          Pending: <b>{formatINR(data.balance_pending_inr || 0)}</b>
        </span>
        <span>
          Cash position:{" "}
          <b className={cashPos >= 0 ? "text-emerald-700" : "text-rose-700"}>
            {formatINR(cashPos)}
          </b>
        </span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs tabular-nums">
        <div className="rounded-lg border border-stone-200 bg-white px-2.5 py-2">
          <div className="text-[10px] uppercase font-bold text-stone-500">Materials</div>
          <div className="font-bold text-stone-900">{formatINR(data.materials_inr || 0)}</div>
        </div>
        <div className="rounded-lg border border-stone-200 bg-white px-2.5 py-2">
          <div className="text-[10px] uppercase font-bold text-stone-500">Labor</div>
          <div className="font-bold text-stone-900">{formatINR(data.labor_inr || 0)}</div>
        </div>
        <div className="rounded-lg border border-stone-200 bg-white px-2.5 py-2">
          <div className="text-[10px] uppercase font-bold text-stone-500">Contractors</div>
          <div className="font-bold text-stone-900">{formatINR(data.subcontractor_inr || 0)}</div>
        </div>
        <div className="rounded-lg border border-stone-200 bg-white px-2.5 py-2">
          <div className="text-[10px] uppercase font-bold text-stone-500">Site / Freight</div>
          <div className="font-bold text-stone-900">{formatINR(siteMisc)}</div>
        </div>
      </div>

      <PnlItemSection title="Materials" items={data.itemized?.materials} />
      <PnlItemSection title="Salaried Site Labor" items={data.itemized?.labor} />
      <PnlItemSection title="Contractors" items={data.itemized?.contractors} />
      <PnlItemSection
        title="Transport & Other Site Expenses"
        items={data.itemized?.transport_and_other}
      />

      {!data.itemized?.materials?.length &&
        !data.itemized?.labor?.length &&
        !data.itemized?.contractors?.length &&
        !data.itemized?.transport_and_other?.length && (
          <div className="bg-white rounded-lg border border-stone-200 p-4 text-xs text-stone-500 text-center">
            No direct costs attributed to this order yet.
          </div>
        )}
    </div>
  );
}
