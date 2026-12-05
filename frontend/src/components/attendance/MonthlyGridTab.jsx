import { ClipboardCopy, Lock, MapPin, Split } from "lucide-react";
import {
  formatDayShort,
  formatExtraMinutes,
  formatHhmm,
  formatWorkerLabel,
  inferLocationState,
} from "./attendanceUtils";

export default function MonthlyGridTab({
  month,
  summary,
  workers,
  daysInMonth,
  istToday,
  cellByWorkerDay,
  siteOptions,
  copySlip,
  setEditingCell,
}) {
  return (
    <div className="space-y-4">
      {/* Monthly Hours Summary + Copyable WhatsApp Attendance Slip */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-3 shadow-sm">
        <div className="text-sm font-bold text-stone-900">
          Monthly Hours Summary ({month})
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left tabular-nums">
            <thead className="text-[11px] uppercase text-stone-500 border-b border-stone-200">
              <tr>
                <th className="py-2 pr-2">Worker</th>
                <th className="py-2 px-2">Present</th>
                <th className="py-2 px-2">Holiday</th>
                <th className="py-2 px-2">Absent</th>
                <th className="py-2 px-2">Incomplete</th>
                <th className="py-2 px-2">Extra Hrs</th>
                <th className="py-2 px-2">Net Days</th>
                <th className="py-2 pl-2 text-right">WhatsApp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-100">
              {summary.map((s) => (
                <tr key={s.person_id}>
                  <td className="py-2.5 pr-2 font-bold text-stone-900">
                    {formatWorkerLabel(s)}
                  </td>
                  <td className="py-2.5 px-2">{s.days_present}</td>
                  <td className="py-2.5 px-2">{s.paid_holidays}</td>
                  <td className="py-2.5 px-2">{s.absent_days}</td>
                  <td className="py-2.5 px-2">
                    {s.incomplete_days > 0 ? (
                      <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-900 font-bold">
                        {s.incomplete_days}
                      </span>
                    ) : (
                      0
                    )}
                  </td>
                  <td
                    className={`py-2.5 px-2 font-bold ${
                      s.total_extra_minutes > 0
                        ? "text-emerald-700"
                        : s.total_extra_minutes < 0
                        ? "text-rose-700"
                        : "text-stone-600"
                    }`}
                  >
                    {s.extra_hours_label}
                  </td>
                  <td className="py-2.5 px-2 font-semibold">
                    {Number(s.net_effective_days || 0).toFixed(2)}d (
                    {Number(s.net_hours || 0).toFixed(1)}h)
                  </td>
                  <td className="py-2.5 pl-2 text-right">
                    <button
                      type="button"
                      onClick={() => copySlip(s.whatsapp_attendance_text)}
                      className="min-h-[36px] px-2.5 rounded-lg border border-stone-200 bg-stone-50 text-stone-700 font-semibold inline-flex items-center gap-1"
                    >
                      <ClipboardCopy className="w-3.5 h-3.5" />
                      <span>Slip</span>
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Paper-Mirror Sticky Grid (Days 1..31 x Workers) */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-2 shadow-sm">
        <div className="text-sm font-bold text-stone-900">
          Daily Register Grid — Tap any cell to edit
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-[11px] border-collapse tabular-nums">
            <thead>
              <tr className="bg-stone-100 text-stone-700">
                <th className="sticky left-0 z-10 bg-stone-100 p-2 border border-stone-200 text-left">
                  Day
                </th>
                {workers.map((w) => (
                  <th
                    key={w.id}
                    className="p-2 border border-stone-200 min-w-[110px] text-center font-bold"
                  >
                    {formatWorkerLabel(w)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {daysInMonth.map((dayNum) => {
                const wDate = `${month}-${String(dayNum).padStart(2, "0")}`;
                const isRowToday = wDate === istToday;
                return (
                  <tr key={dayNum}>
                    <td
                      className={`sticky left-0 z-10 p-2 border border-stone-200 font-bold text-center whitespace-nowrap ${
                        isRowToday
                          ? "bg-tfc-blush text-tfc-oxblood"
                          : "bg-stone-50 text-stone-700"
                      }`}
                    >
                      {dayNum} {formatDayShort(wDate)}
                    </td>
                    {workers.map((w) => {
                      const cell = cellByWorkerDay[`${w.id}:${wDate}`];
                      let label = "·";
                      let bg = "bg-white text-stone-400";
                      if (cell) {
                        if (cell.attendance_status === "absent") {
                          label = "A";
                          bg = "bg-rose-50 text-rose-700 font-bold";
                        } else if (cell.attendance_status === "paid_holiday") {
                          label = "Holiday";
                          bg = "bg-sky-50 text-sky-800 font-semibold";
                        } else if (cell.attendance_status === "incomplete") {
                          label = `${(cell.start_time_local || "?").slice(0, 5)}–?`;
                          bg = "bg-amber-50 text-amber-900 font-bold";
                        } else {
                          const st = (cell.start_time_local || "").slice(0, 5);
                          const en = (cell.end_time_local || "").slice(0, 5);
                          label = `${st}–${en}`;
                          bg =
                            cell.extra_minutes > 0
                              ? "bg-emerald-50 text-emerald-900"
                              : cell.extra_minutes < 0
                              ? "bg-orange-50 text-orange-900"
                              : "bg-stone-50 text-stone-800";
                        }
                      }
                      return (
                        <td
                          key={w.id}
                          className="p-0.5 border border-stone-200"
                        >
                          <button
                            type="button"
                            onClick={() =>
                              setEditingCell({
                                person_id: w.id,
                                worker_name: formatWorkerLabel(w),
                                work_date: wDate,
                                status: cell?.attendance_status || "present",
                                start_time_local:
                                  formatHhmm(cell?.start_time_local) || "09:00",
                                end_time_local:
                                  formatHhmm(cell?.end_time_local) || "18:00",
                                lunch_minutes: cell?.lunch_minutes ?? 60,
                                notes: cell?.notes || "",
                                is_attributed: Boolean(cell?.is_attributed),
                                ...inferLocationState(cell, siteOptions),
                              })
                            }
                            className={`w-full min-h-[44px] px-1.5 py-1 rounded flex flex-col items-center justify-center ${bg}`}
                          >
                            <span>{label}</span>
                            {cell && cell.attendance_status === "present" && (
                              <span className="text-[10px] font-bold inline-flex items-center gap-0.5">
                                <span>{formatExtraMinutes(cell.extra_minutes)}</span>
                                {(cell.location_splits || []).length > 0 ? (
                                  <Split className="w-2.5 h-2.5 inline shrink-0" aria-label="Split locations" />
                                ) : cell.site_project_id ||
                                  (cell.site_location &&
                                    cell.site_location.toLowerCase() !== "factory") ? (
                                  <MapPin className="w-2.5 h-2.5 inline shrink-0" aria-label="Site location" />
                                ) : null}
                                {cell.is_attributed && (
                                  <Lock className="w-2.5 h-2.5 inline shrink-0" aria-label="Site linked" />
                                )}
                              </span>
                            )}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
