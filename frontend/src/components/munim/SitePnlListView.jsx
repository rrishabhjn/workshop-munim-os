import { useMemo, useState } from "react";
import { ArrowRight, ChevronDown, ChevronRight, Search, X } from "lucide-react";
import { formatDate, formatINR } from "../../lib/format";
import FurnitureLoader from "../FurnitureLoader";

const STATUS_PILLS = [
  ["active", "Active"],
  ["completed", "Completed"],
  ["all", "All"],
];

function ItemGroup({ title, items }) {
  if (!items || !items.length) return null;
  return (
    <div className="space-y-1">
      <div className="text-[11px] font-bold uppercase text-stone-500">{title}</div>
      <div className="divide-y divide-stone-100 rounded-lg border border-stone-200 bg-white">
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
            <div className="font-bold text-stone-900 tabular-nums shrink-0">
              {formatINR(it.amount_inr)}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function SitePnlListView({
  summary,
  sites = [],
  loading,
  statusFilter,
  onChangeStatus,
  onJumpToAssign,
}) {
  const [search, setSearch] = useState("");
  const [expandedId, setExpandedId] = useState(null);

  const filteredSites = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return sites;
    return sites.filter((s) =>
      `${s.project_code} ${s.customer_name} ${s.site_area_landmark || ""}`
        .toLowerCase()
        .includes(q)
    );
  }, [sites, search]);

  const unassignedTotal = Number(summary?.unassigned_total_inr || 0);

  return (
    <div className="space-y-4">
      {/* Top 3 KPIs */}
      <div className="space-y-2">
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div className="bg-white rounded-lg border border-stone-200 p-4 shadow-sm">
            <div className="text-xs font-bold uppercase text-stone-500">
              Total Deal Value
            </div>
            <div className="text-2xl font-bold text-stone-900 mt-1 tabular-nums">
              {formatINR(summary?.total_deal_value_inr || 0)}
            </div>
          </div>

          <div className="bg-white rounded-lg border border-stone-200 p-4 shadow-sm">
            <div className="text-xs font-bold uppercase text-stone-500">
              Total Site Costs
            </div>
            <div className="text-2xl font-bold text-stone-900 mt-1 tabular-nums">
              {formatINR(summary?.total_site_costs_inr || 0)}
            </div>
          </div>

          <button
            type="button"
            onClick={onJumpToAssign}
            className="text-left bg-amber-50/70 hover:bg-amber-50 rounded-lg border border-amber-300 p-4 shadow-sm transition cursor-pointer min-h-[88px]"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-bold uppercase text-amber-900">
                Unassigned Expenses
              </span>
              <span className="inline-flex items-center gap-1 text-xs font-bold text-amber-950">
                <span>Assign</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </span>
            </div>
            <div className="text-2xl font-bold text-amber-950 mt-1 tabular-nums">
              {formatINR(unassignedTotal)}
            </div>
          </button>
        </div>

        <div className="text-xs text-stone-600 px-1 tabular-nums">
          Shop Overheads (FY): <b>{formatINR(summary?.unallocated_overhead_fy_inr || 0)}</b>
          {" · "}
          Collected: <b>{formatINR(summary?.total_collected_inr || 0)}</b>
        </div>
      </div>

      {/* Filter & Search Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          {STATUS_PILLS.map(([val, label]) => (
            <button
              key={val}
              type="button"
              onClick={() => onChangeStatus(val)}
              className={`min-h-[40px] px-3.5 rounded-full text-xs font-semibold transition ${
                statusFilter === val
                  ? "bg-tfc-oxblood text-tfc-linen"
                  : "bg-white border border-stone-200 text-stone-700 hover:bg-stone-50"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="relative flex-1 sm:max-w-xs min-w-[200px]">
          <Search className="w-4 h-4 text-stone-400 absolute left-3 top-3 pointer-events-none" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search customer / site..."
            className="w-full min-h-[40px] pl-9 pr-9 rounded-lg border border-stone-300 bg-white text-xs"
          />
          {search && (
            <button
              type="button"
              aria-label="Clear site search"
              onClick={() => setSearch("")}
              className="absolute right-0.5 top-0 min-h-[40px] min-w-[36px] flex items-center justify-center text-stone-400 hover:text-stone-700"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Site Cards */}
      {loading && !sites.length ? (
        <div className="bg-white rounded-lg border border-stone-200 p-6">
          <FurnitureLoader variant="inline" label="Loading site P&L" />
        </div>
      ) : filteredSites.length === 0 ? (
        <div className="bg-white rounded-lg border border-stone-200 p-6 text-center text-xs text-stone-500">
          No customer sites match the current filter.
        </div>
      ) : (
        <div className="space-y-3">
          {filteredSites.map((s) => {
            const isOpen = expandedId === s.project_id;
            const marginPos = Number(s.deal_margin_inr || 0) >= 0;
            const siteMiscTotal =
              Number(s.transport_inr || 0) + Number(s.site_other_inr || 0);
            const cashPos = Number(s.cash_position_inr || 0);

            return (
              <div
                key={s.project_id}
                className="bg-white rounded-lg border border-stone-200 shadow-sm overflow-hidden"
              >
                <button
                  type="button"
                  aria-expanded={isOpen}
                  onClick={() => setExpandedId(isOpen ? null : s.project_id)}
                  className="w-full text-left p-4 space-y-3 hover:bg-stone-50/70 transition cursor-pointer"
                >
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-mono text-xs font-bold text-tfc-oxblood shrink-0">
                        #{s.project_code}
                      </span>
                      <span className="text-sm font-bold text-stone-900 truncate">
                        {s.customer_name}
                        {s.site_area_landmark ? ` (${s.site_area_landmark})` : ""}
                      </span>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <span className="px-2 py-0.5 rounded-full bg-stone-100 text-stone-700 text-[11px] font-semibold capitalize">
                        {String(s.pipeline_stage || s.status || "").replaceAll("_", " ")}
                      </span>
                      {isOpen ? (
                        <ChevronDown className="w-4 h-4 text-stone-500" />
                      ) : (
                        <ChevronRight className="w-4 h-4 text-stone-500" />
                      )}
                    </div>
                  </div>

                  {/* Clean 3-number summary */}
                  <div className="grid grid-cols-3 gap-2 tabular-nums">
                    <div>
                      <div className="text-[11px] text-stone-500">Deal Value</div>
                      <div className="text-sm sm:text-base font-bold text-stone-900">
                        {formatINR(s.effective_order_total)}
                      </div>
                    </div>
                    <div>
                      <div className="text-[11px] text-stone-500">Direct Cost</div>
                      <div className="text-sm sm:text-base font-bold text-stone-900">
                        {formatINR(s.total_cost_inr)}
                      </div>
                    </div>
                    <div>
                      <div className="text-[11px] text-stone-500">Gross Margin</div>
                      <div
                        className={`text-sm sm:text-base font-bold inline-flex items-center gap-1.5 flex-wrap ${
                          s.effective_order_total > 0
                            ? marginPos
                              ? "text-emerald-700"
                              : "text-rose-700"
                            : "text-stone-500"
                        }`}
                      >
                        {s.effective_order_total > 0 ? (
                          <>
                            <span>
                              {marginPos ? "+" : ""}
                              {formatINR(s.deal_margin_inr)}
                            </span>
                            <span className="text-xs font-semibold">
                              ({s.deal_margin_pct}%)
                            </span>
                            <span
                              className={`w-2 h-2 rounded-full ${
                                marginPos ? "bg-emerald-600" : "bg-rose-600"
                              }`}
                            />
                          </>
                        ) : (
                          <span>Set Deal Value</span>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* 1-line bucket rollup */}
                  <div className="text-[11px] text-stone-600 tabular-nums flex flex-wrap gap-x-2 gap-y-0.5">
                    <span>Materials {formatINR(s.materials_inr)}</span>
                    <span>·</span>
                    <span>Labor {formatINR(s.labor_inr)}</span>
                    <span>·</span>
                    <span>Contractors {formatINR(s.subcontractor_inr)}</span>
                    <span>·</span>
                    <span>Site {formatINR(siteMiscTotal)}</span>
                  </div>
                </button>

                {isOpen && (
                  <div className="border-t border-stone-200 bg-tfc-linen/40 p-4 space-y-3">
                    <div className="text-xs text-stone-700 bg-white border border-stone-200 rounded-lg px-3 py-2 flex flex-wrap gap-x-3 gap-y-1 tabular-nums">
                      <span>
                        Collected: <b className="text-emerald-800">{formatINR(s.collected_inr)}</b>
                      </span>
                      <span>
                        Pending: <b className="text-stone-900">{formatINR(s.balance_pending_inr)}</b>
                      </span>
                      <span>
                        Cash position:{" "}
                        <b className={cashPos >= 0 ? "text-emerald-700" : "text-rose-700"}>
                          {formatINR(cashPos)}
                        </b>
                      </span>
                    </div>

                    <div className="space-y-2.5">
                      <ItemGroup title="Materials" items={s.itemized?.materials} />
                      <ItemGroup title="Salaried Site Labor" items={s.itemized?.labor} />
                      <ItemGroup title="Contractors / Subcontractors" items={s.itemized?.contractors} />
                      <ItemGroup
                        title="Transport & Other Site Expenses"
                        items={s.itemized?.transport_and_other}
                      />
                      {!s.itemized?.materials?.length &&
                        !s.itemized?.labor?.length &&
                        !s.itemized?.contractors?.length &&
                        !s.itemized?.transport_and_other?.length && (
                          <div className="text-xs text-stone-500">
                            No direct costs assigned to this site yet.
                          </div>
                        )}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
