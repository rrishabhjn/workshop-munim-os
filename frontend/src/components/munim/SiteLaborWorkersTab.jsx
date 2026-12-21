import { useMemo, useState } from "react";
import { ChevronRight, ClipboardCopy, Search } from "lucide-react";
import { formatINR } from "../../lib/format";
import { matchesSearchQuery } from "../../lib/search";
import StatusBadge from "../ui/StatusBadge";
import UnlinkedCustomSitesBanner from "./UnlinkedCustomSitesBanner";

function formatSignedINR(val) {
  const num = Number(val || 0);
  if (Math.abs(num) < 0.005) return formatINR(0);
  return `${num < 0 ? "-" : ""}${formatINR(Math.abs(num))}`;
}

/**
 * Unified team summary tab inside Munim -> Site Labor. Tap any worker to open WorkerLaborDrawer.
 */
export default function SiteLaborWorkersTab({
  month,
  isLocked = false,
  payrollRows = [],
  payrollTotals = null,
  advancesMeta = null,
  orders = [],
  unlinkedCustomSites = [],
  relinkingLabel = "",
  handleRelinkCustomSite,
  onSelectWorker,
  copySlip,
}) {
  const [search, setSearch] = useState("");
  const [filterChip, setFilterChip] = useState("all"); // 'all' | 'pending' | 'office'

  const totals = payrollTotals || {
    total_gross_payable_inr: payrollRows.reduce(
      (sum, r) => sum + Number(r.gross_payable_inr ?? r.estimated_earned_wage_inr ?? 0),
      0
    ),
    total_advances_paid_inr: payrollRows.reduce(
      (sum, r) => sum + Number(r.advances_paid_inr || 0),
      0
    ),
    total_net_payable_inr: payrollRows.reduce(
      (sum, r) => sum + Number(r.net_payable_inr ?? r.estimated_earned_wage_inr ?? 0),
      0
    ),
    total_site_cogs_inr: payrollRows.reduce(
      (sum, r) => sum + Number(r.attributed_site_cogs_inr || 0),
      0
    ),
    total_pending_cogs_inr: payrollRows.reduce(
      (sum, r) => sum + Number(r.pending_cogs_inr || 0),
      0
    ),
  };

  const pendingWorkersCount = useMemo(
    () =>
      payrollRows.filter(
        (r) => Number(r.pending_site_count || 0) > 0 || Number(r.unlinked_site_count || 0) > 0
      ).length,
    [payrollRows]
  );
  const officeWorkersCount = useMemo(
    () => payrollRows.filter((r) => r.is_attendance_tracked === false).length,
    [payrollRows]
  );

  const visibleRows = useMemo(() => {
    return payrollRows.filter((r) => {
      if (
        filterChip === "pending" &&
        Number(r.pending_site_count || 0) === 0 &&
        Number(r.unlinked_site_count || 0) === 0
      ) {
        return false;
      }
      if (filterChip === "office" && r.is_attendance_tracked !== false) {
        return false;
      }
      return matchesSearchQuery(search, [r.full_name, r.hindi_name]);
    });
  }, [payrollRows, filterChip, search]);

  return (
    <div className="space-y-4">
      {/* KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5 tabular-nums">
        <div className="bg-white rounded-lg border border-stone-200 p-3 shadow-sm">
          <div className="text-[11px] font-bold uppercase text-stone-500">
            Gross Payable ({month})
          </div>
          <div className="text-lg font-bold text-stone-900 mt-0.5">
            {formatINR(totals.total_gross_payable_inr)}
          </div>
          <div className="text-[11px] text-stone-500">
            Salary − Absents + Extra Time
          </div>
        </div>

        <div className="bg-white rounded-lg border border-tfc-blush-border p-3 shadow-sm">
          <div className="text-[11px] font-bold uppercase text-tfc-terracotta">
            Paid This Month (Zoho)
          </div>
          <div className="text-lg font-bold text-tfc-oxblood mt-0.5">
            {formatINR(totals.total_advances_paid_inr)}
          </div>
          <div className="text-[11px] text-stone-500">
            Month-tagged &amp; dated payouts
          </div>
        </div>

        <div className="bg-white rounded-lg border border-stone-200 p-3 shadow-sm">
          <div className="text-[11px] font-bold uppercase text-stone-500">
            Net Balance Due
          </div>
          <div
            className={`text-lg font-bold mt-0.5 ${
              Number(totals.total_net_payable_inr || 0) > 0
                ? "text-tfc-oxblood"
                : Number(totals.total_net_payable_inr || 0) < 0
                ? "text-amber-900"
                : "text-emerald-700"
            }`}
          >
            {formatSignedINR(totals.total_net_payable_inr)}
          </div>
          <div className="text-[11px] text-stone-500">Remaining payable till now</div>
        </div>

        <div className="bg-white rounded-lg border border-stone-200 p-3 shadow-sm">
          <div className="text-[11px] font-bold uppercase text-stone-500">
            Site COGS Allocated
          </div>
          <div className="text-lg font-bold text-stone-900 mt-0.5">
            {formatINR(totals.total_site_cogs_inr)}
          </div>
          <div className="text-[11px] text-stone-500">
            {Number(totals.total_pending_cogs_inr || 0) > 0 ? (
              <span className="text-tfc-oxblood font-semibold">
                +{formatINR(totals.total_pending_cogs_inr)} pending approval
              </span>
            ) : (
              "Posted to Customer Orders"
            )}
          </div>
        </div>
      </div>

      {advancesMeta?.error && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950 font-medium">
          Could not refresh Zoho salary advances for {month}: {advancesMeta.error}
        </div>
      )}

      {!advancesMeta?.error && advancesMeta && advancesMeta.zoho_enabled === false && (
        <div className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs text-stone-600">
          Zoho Books is offline — advances default to ₹0 until connected.
        </div>
      )}

      {/* Unlinked Custom Sites Bulk Relink */}
      <UnlinkedCustomSitesBanner
        unlinkedCustomSites={unlinkedCustomSites}
        orders={orders}
        isLocked={isLocked}
        relinkingLabel={relinkingLabel}
        handleRelinkCustomSite={handleRelinkCustomSite}
      />

      {/* Team Summary Table */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-3 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="text-sm font-bold text-stone-900">
              Workers &amp; Monthly Site Labor ({month})
            </div>
            <div className="text-[11px] text-stone-500">
              Tap any worker to view sites &amp; dates, customize hours, and approve pending COGS.
            </div>
          </div>
          <div className="relative w-full sm:w-56">
            <Search className="w-3.5 h-3.5 text-stone-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search worker..."
              className="w-full min-h-[40px] pl-8 pr-3 rounded-lg border border-stone-300 text-xs bg-white"
            />
          </div>
        </div>

        {/* Filter Chips */}
        <div className="flex flex-wrap items-center gap-1.5">
          {[
            { id: "all", label: `All (${payrollRows.length})` },
            { id: "pending", label: `Pending COGS (${pendingWorkersCount})` },
            { id: "office", label: `Office (${officeWorkersCount})` },
          ].map((chip) => (
            <button
              key={chip.id}
              type="button"
              onClick={() => setFilterChip(chip.id)}
              className={`min-h-[34px] px-3 rounded-full text-xs font-bold border tabular-nums transition ${
                filterChip === chip.id
                  ? "bg-tfc-oxblood text-tfc-linen border-tfc-oxblood"
                  : "bg-stone-50 text-stone-700 border-stone-200 hover:bg-stone-100"
              }`}
            >
              {chip.label}
            </button>
          ))}
        </div>

        {visibleRows.length === 0 ? (
          <div className="p-6 text-center text-xs text-stone-500">
            No workers match this filter for {month}.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="text-[11px] uppercase text-stone-500 border-b border-stone-200">
                <tr>
                  <th className="py-2 pr-2">Staff / Karigar</th>
                  <th className="py-2 px-2">Salary</th>
                  <th className="py-2 px-2">Attendance &amp; Extra</th>
                  <th className="py-2 px-2">Paid (Zoho)</th>
                  <th className="py-2 px-2">Net Due</th>
                  <th className="py-2 px-2">Site COGS</th>
                  <th className="py-2 pl-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100 tabular-nums">
                {visibleRows.map((s) => {
                  const salary = Number(s.monthly_salary_inr || 0);
                  const absentDays = Number(s.absent_days || 0);
                  const absentDed = Number(s.absent_deduction_inr || 0);
                  const extraMins = Number(s.total_extra_minutes || 0);
                  const advPaid = Number(s.advances_paid_inr || 0);
                  const advCount = Array.isArray(s.advance_entries) ? s.advance_entries.length : 0;
                  const netDue = Number(s.net_payable_inr ?? s.estimated_earned_wage_inr ?? 0);
                  const pendingSites = Number(s.pending_site_count || 0);
                  const unlinkedSites = Number(s.unlinked_site_count || 0);
                  const incompleteDays = Number(s.incomplete_days || 0);

                  return (
                    <tr
                      key={s.person_id}
                      onClick={() => onSelectWorker(s.person_id)}
                      className="align-top hover:bg-tfc-blush/30 cursor-pointer transition"
                    >
                      <td className="py-2.5 pr-2 font-bold text-stone-900">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span>
                            {s.hindi_name ? `${s.full_name} (${s.hindi_name})` : s.full_name}
                          </span>
                          {s.is_attendance_tracked === false && (
                            <StatusBadge tone="neutral" size="xs">
                              Office
                            </StatusBadge>
                          )}
                          {pendingSites > 0 && (
                            <StatusBadge tone="attention" size="xs">
                              {pendingSites} site{pendingSites === 1 ? "" : "s"} pending
                            </StatusBadge>
                          )}
                          {unlinkedSites > 0 && (
                            <StatusBadge tone="alert" size="xs">
                              Unlinked site
                            </StatusBadge>
                          )}
                          {incompleteDays > 0 && (
                            <StatusBadge tone="attention" size="xs">
                              {incompleteDays} incomplete
                            </StatusBadge>
                          )}
                        </div>
                      </td>

                      <td className="py-2.5 px-2 whitespace-nowrap">
                        {salary > 0 ? (
                          <div>
                            <div className="font-semibold text-stone-900">{formatINR(salary)}</div>
                            <div className="text-[11px] text-stone-500">
                              {formatINR(s.hourly_rate_inr)}/h
                            </div>
                          </div>
                        ) : (
                          <StatusBadge tone="attention" size="xs">
                            Set salary
                          </StatusBadge>
                        )}
                      </td>

                      <td className="py-2.5 px-2 whitespace-nowrap">
                        {s.is_attendance_tracked === false ? (
                          <span className="text-stone-400">—</span>
                        ) : (
                          <div className="space-y-0.5">
                            <div>
                              <span className="font-semibold text-stone-800">
                                {Number(s.days_present || 0) + Number(s.paid_holidays || 0)}d
                              </span>
                              {absentDays > 0 && (
                                <span className="text-rose-700 ml-1.5 font-semibold">
                                  · {absentDays}A{salary > 0 ? ` (-${formatINR(absentDed)})` : ""}
                                </span>
                              )}
                            </div>
                            <div
                              className={`text-[11px] font-semibold ${
                                extraMins > 0
                                  ? "text-emerald-700"
                                  : extraMins < 0
                                  ? "text-rose-700"
                                  : "text-stone-500"
                              }`}
                            >
                              Extra: {s.extra_hours_label || "0m"}
                            </div>
                          </div>
                        )}
                      </td>

                      <td className="py-2.5 px-2 whitespace-nowrap">
                        <span className="font-semibold text-tfc-oxblood">
                          {formatINR(advPaid)}
                        </span>
                        {advCount > 0 && (
                          <span className="text-stone-500 ml-1">({advCount})</span>
                        )}
                      </td>

                      <td className="py-2.5 px-2 whitespace-nowrap">
                        <div className="flex items-center gap-1.5">
                          <span
                            className={`font-bold ${
                              netDue > 0
                                ? "text-tfc-oxblood"
                                : netDue < 0
                                ? "text-amber-900"
                                : "text-emerald-700"
                            }`}
                          >
                            {formatSignedINR(netDue)}
                          </span>
                          {netDue < 0 && (
                            <StatusBadge tone="attention" size="xs">
                              Overpaid
                            </StatusBadge>
                          )}
                        </div>
                      </td>

                      <td className="py-2.5 px-2 whitespace-nowrap text-stone-700">
                        <div className="font-semibold">
                          {formatINR(s.attributed_site_cogs_inr)}
                        </div>
                        {Number(s.pending_cogs_inr || 0) > 0 ? (
                          <div className="text-[11px] font-semibold text-tfc-oxblood">
                            +{formatINR(s.pending_cogs_inr)} pending
                          </div>
                        ) : (
                          <div className="text-[11px] text-stone-500">
                            {Number(s.attributed_site_days || 0)}d
                          </div>
                        )}
                      </td>

                      <td className="py-2.5 pl-2 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              copySlip(s.whatsapp_fnf_text);
                            }}
                            className="min-h-[36px] px-2.5 rounded-lg border border-stone-200 bg-stone-50 hover:bg-stone-100 text-stone-700 font-semibold inline-flex items-center gap-1"
                          >
                            <ClipboardCopy className="w-3.5 h-3.5" />
                            <span>FnF</span>
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onSelectWorker(s.person_id);
                            }}
                            className="min-h-[36px] px-2.5 rounded-lg border border-tfc-blush-border bg-tfc-blush/60 hover:bg-tfc-blush text-tfc-oxblood font-bold inline-flex items-center gap-1"
                          >
                            <span>Open</span>
                            <ChevronRight className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
