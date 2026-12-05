import { Fragment, useState } from "react";
import { ChevronDown, ChevronUp, ClipboardCopy } from "lucide-react";
import { formatDate, formatINR } from "../../lib/format";
import AttachmentButton from "../AttachmentButton";
import MediaPreviewModal from "../MediaPreviewModal";
import StatusBadge from "../ui/StatusBadge";

function formatSignedINR(val) {
  const num = Number(val || 0);
  if (Math.abs(num) < 0.005) return formatINR(0);
  return `${num < 0 ? "-" : ""}${formatINR(Math.abs(num))}`;
}

/**
 * Month-wise worker payroll sheet showing fixed salary, absent deductions, overtime, Zoho advances, and net balance due.
 */
export default function SiteLaborPayrollTab({
  month,
  payrollRows = [],
  payrollTotals = null,
  advancesMeta = null,
  copySlip,
}) {
  const [expandedAdvancePid, setExpandedAdvancePid] = useState(null);
  const [previewMedia, setPreviewMedia] = useState(null);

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
  };

  return (
    <div className="space-y-4">
      {/* Payroll KPI Strip */}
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
            Advances Paid (Zoho)
          </div>
          <div className="text-lg font-bold text-tfc-oxblood mt-0.5">
            {formatINR(totals.total_advances_paid_inr)}
          </div>
          <div className="text-[11px] text-stone-500">
            Matched salaries &amp; advances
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
          <div className="text-[11px] text-stone-500">Posted to Customer Orders</div>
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

      {/* Monthly Salary & Advances Breakdown */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-2.5 shadow-sm">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div className="text-sm font-bold text-stone-900">
            Monthly Salary, Extra Time &amp; Advances ({month})
          </div>
          <div className="text-[11px] text-stone-500">
            Monthly Salary − Absents + Extra Time − Advances = Net Due
          </div>
        </div>

        {payrollRows.length === 0 ? (
          <div className="p-6 text-center text-xs text-stone-500">
            No active salaried staff or tracked karigars for {month}.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="text-[11px] uppercase text-stone-500 border-b border-stone-200">
                <tr>
                  <th className="py-2 pr-2">Staff / Karigar</th>
                  <th className="py-2 px-2">Salary</th>
                  <th className="py-2 px-2">Attendance &amp; Extra</th>
                  <th className="py-2 px-2">Advances Paid</th>
                  <th className="py-2 px-2">Net Due</th>
                  <th className="py-2 px-2">Site COGS</th>
                  <th className="py-2 pl-2 text-right">FnF Slip</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100 tabular-nums">
                {payrollRows.map((s) => {
                  const advEntries = Array.isArray(s.advance_entries)
                    ? s.advance_entries
                    : [];
                  const isExpanded = expandedAdvancePid === s.person_id;
                  const salary = Number(s.monthly_salary_inr || 0);
                  const absentDays = Number(s.absent_days || 0);
                  const absentDed = Number(s.absent_deduction_inr || 0);
                  const extraMins = Number(s.total_extra_minutes || 0);
                  const extraPay = Number(s.extra_time_pay_inr || 0);
                  const advPaid = Number(s.advances_paid_inr || 0);
                  const netDue = Number(s.net_payable_inr ?? s.estimated_earned_wage_inr ?? 0);

                  return (
                    <Fragment key={s.person_id}>
                      <tr className="align-top">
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
                          </div>
                        </td>

                        <td className="py-2.5 px-2 whitespace-nowrap">
                          {salary > 0 ? (
                            <div>
                              <div className="font-semibold text-stone-900">
                                {formatINR(salary)}
                              </div>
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
                                {extraMins !== 0 && salary > 0
                                  ? ` (${extraPay >= 0 ? "+" : "-"}${formatINR(Math.abs(extraPay))})`
                                  : ""}
                              </div>
                            </div>
                          )}
                        </td>

                        <td className="py-2.5 px-2 whitespace-nowrap">
                          {advEntries.length > 0 ? (
                            <button
                              type="button"
                              aria-expanded={isExpanded}
                              onClick={() =>
                                setExpandedAdvancePid((cur) =>
                                  cur === s.person_id ? null : s.person_id
                                )
                              }
                              className="min-h-0 py-1 px-2 rounded-md border border-tfc-blush-border bg-tfc-blush/70 hover:bg-tfc-blush text-tfc-oxblood font-bold inline-flex items-center gap-1 tabular-nums transition"
                            >
                              <span>
                                {formatINR(advPaid)} ({advEntries.length})
                              </span>
                              {isExpanded ? (
                                <ChevronUp className="w-3.5 h-3.5 shrink-0" />
                              ) : (
                                <ChevronDown className="w-3.5 h-3.5 shrink-0" />
                              )}
                            </button>
                          ) : (
                            <span className="text-stone-500">{formatINR(0)}</span>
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
                          <div className="text-[11px] text-stone-500">
                            {Number(s.attributed_site_days || 0)}d
                          </div>
                        </td>

                        <td className="py-2.5 pl-2 text-right">
                          <button
                            type="button"
                            onClick={() => copySlip(s.whatsapp_fnf_text)}
                            className="min-h-[36px] px-2.5 rounded-lg border border-stone-200 bg-stone-50 hover:bg-stone-100 text-stone-700 font-semibold inline-flex items-center gap-1"
                          >
                            <ClipboardCopy className="w-3.5 h-3.5" />
                            <span>FnF</span>
                          </button>
                        </td>
                      </tr>

                      {isExpanded && advEntries.length > 0 && (
                        <tr className="bg-stone-50/90">
                          <td colSpan={7} className="px-3 py-2.5">
                            <div className="text-[11px] font-bold uppercase tracking-wide text-stone-500 mb-1.5">
                              Advances Paid to {s.full_name} ({month})
                            </div>
                            <div className="divide-y divide-stone-200 bg-white rounded-lg border border-stone-200">
                              {advEntries.map((adv, idx) => (
                                <div
                                  key={`${adv.id || "adv"}-${idx}`}
                                  className="px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs"
                                >
                                  <div className="min-w-0 space-y-0.5">
                                    <div className="flex items-center gap-2 flex-wrap">
                                      <span className="font-semibold text-stone-700 tabular-nums">
                                        {formatDate(adv.date)}
                                      </span>
                                      {adv.account_name && (
                                        <span className="text-stone-600 font-medium">
                                          {adv.account_name}
                                        </span>
                                      )}
                                      {adv.party_name && (
                                        <span className="text-stone-500">
                                          • Payee: {adv.party_name}
                                        </span>
                                      )}
                                    </div>
                                    {(adv.description || adv.category_or_offset) && (
                                      <div className="text-stone-600 break-words">
                                        {adv.description || adv.category_or_offset}
                                      </div>
                                    )}
                                  </div>
                                  <div className="flex items-center gap-2 shrink-0 tabular-nums">
                                    <span className="font-bold text-tfc-oxblood">
                                      {formatINR(adv.amount_inr)}
                                    </span>
                                    <AttachmentButton
                                      paths={adv.attachment_paths}
                                      title={`${s.full_name} Advance`}
                                      subtitle={adv.date}
                                      onPreview={setPreviewMedia}
                                      compact
                                    />
                                  </div>
                                </div>
                              ))}
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <MediaPreviewModal
        preview={previewMedia}
        onClose={() => setPreviewMedia(null)}
      />
    </div>
  );
}
