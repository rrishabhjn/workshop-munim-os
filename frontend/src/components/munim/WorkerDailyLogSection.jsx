import { useMemo, useState } from "react";
import { Loader2, Lock, Pencil, Plus, Split } from "lucide-react";
import {
  formatExtraMinutes,
  formatHhmm,
  formatNetHours,
  formatReadableDate,
} from "../attendance/attendanceUtils";

function monthDaysList(month) {
  const [y, m] = String(month || "").split("-").map(Number);
  if (!y || !m) return [];
  const total = new Date(y, m, 0).getDate();
  return Array.from({ length: total }, (_, idx) => `${month}-${String(idx + 1).padStart(2, "0")}`);
}

/**
 * Day-by-day attendance and site assignment log inside WorkerLaborDrawer.
 */
export default function WorkerDailyLogSection({
  month,
  workerName,
  attendanceRows = [],
  orders = [],
  isLocked = false,
  selectedAttIds = [],
  setSelectedAttIds,
  tagProjectId = "",
  setTagProjectId,
  tagging = false,
  onBulkTag,
  onQuickTagDay,
  quickTagBusyId = "",
  onOpenEditDay,
}) {
  const [showAllDays, setShowAllDays] = useState(false);

  const rowByDate = useMemo(() => {
    const map = {};
    for (const r of attendanceRows) {
      if (r.work_date) map[r.work_date] = r;
    }
    return map;
  }, [attendanceRows]);

  const allDates = useMemo(() => monthDaysList(month), [month]);
  const markedRows = useMemo(
    () =>
      [...attendanceRows].sort((a, b) =>
        String(a.work_date || "").localeCompare(String(b.work_date || ""))
      ),
    [attendanceRows]
  );

  const displayDates = showAllDays ? allDates : markedRows.map((r) => r.work_date);

  return (
    <section className="bg-white rounded-lg border border-stone-200 p-4 space-y-3 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-bold text-stone-900">
            Day-by-Day Attendance &amp; Site Log
          </h3>
          <p className="text-[11px] text-stone-500">
            Change a day&apos;s site inline, bulk-tag multiple days, or click Edit to split hours or fix times.
          </p>
        </div>
        <div className="inline-flex rounded-lg border border-stone-200 bg-stone-50 p-0.5 text-xs font-semibold">
          <button
            type="button"
            onClick={() => setShowAllDays(false)}
            className={`min-h-[34px] px-2.5 rounded-md tabular-nums transition ${
              !showAllDays ? "bg-white text-tfc-oxblood shadow-sm" : "text-stone-600"
            }`}
          >
            Marked Days ({markedRows.length})
          </button>
          <button
            type="button"
            onClick={() => setShowAllDays(true)}
            className={`min-h-[34px] px-2.5 rounded-md tabular-nums transition ${
              showAllDays ? "bg-white text-tfc-oxblood shadow-sm" : "text-stone-600"
            }`}
          >
            All Days ({allDates.length})
          </button>
        </div>
      </div>

      {selectedAttIds.length > 0 && (
        <div className="rounded-lg border border-tfc-blush-border bg-tfc-blush/70 p-2.5 flex flex-wrap items-center gap-2 text-xs">
          <select
            aria-label="Bulk assign site order"
            value={tagProjectId}
            onChange={(e) => setTagProjectId(e.target.value)}
            className="flex-1 min-w-[180px] min-h-[40px] px-2.5 rounded-lg border border-stone-300 bg-white text-xs"
          >
            <option value="">Reset to Factory (Remove Site Tag)</option>
            {orders.map((o) => (
              <option key={o.id} value={o.id}>
                #{o.project_code} — {o.customer_name}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={isLocked || tagging}
            onClick={onBulkTag}
            className="min-h-[40px] px-3.5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold disabled:opacity-50 inline-flex items-center gap-1.5 tabular-nums transition"
          >
            {tagging && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            <span>
              {tagging ? "Applying..." : `Apply to ${selectedAttIds.length} day(s)`}
            </span>
          </button>
          <button
            type="button"
            onClick={() => setSelectedAttIds([])}
            className="min-h-[40px] px-2.5 rounded-lg border border-stone-300 bg-white text-stone-700 font-semibold"
          >
            Clear
          </button>
        </div>
      )}

      {displayDates.length === 0 ? (
        <div className="p-4 text-center text-xs text-stone-500 border border-dashed border-stone-200 rounded-lg">
          No attendance marked for {workerName} in {month} yet. Switch to &ldquo;All Days&rdquo; to add an entry.
        </div>
      ) : (
        <div className="divide-y divide-stone-100 border border-stone-200 rounded-lg overflow-hidden">
          {displayDates.map((wDate) => {
            const r = rowByDate[wDate] || null;
            const splits = Array.isArray(r?.location_splits) ? r.location_splits : [];
            const hasSplit = splits.length > 0;
            const isAttributed = Boolean(r?.is_attributed || r?.attributed_allocation_id);
            const status = r?.attendance_status || "unmarked";
            const canCheck =
              Boolean(r) &&
              !isLocked &&
              !isAttributed &&
              !hasSplit &&
              (status === "present" || status === "paid_holiday");
            const canInlineTag = canCheck;
            const isChecked = r ? selectedAttIds.includes(r.id) : false;
            const rowBusy = r && quickTagBusyId === r.id;

            let timeLabel = "Unmarked";
            let timeCls = "text-stone-400";
            if (r) {
              if (status === "absent") {
                timeLabel = "Absent";
                timeCls = "text-rose-700 font-bold";
              } else if (status === "paid_holiday") {
                timeLabel = "Paid Holiday (8h)";
                timeCls = "text-sky-800 font-semibold";
              } else if (status === "incomplete") {
                timeLabel = `${formatHhmm(r.start_time_local) || "?"}–? · Needs out-time`;
                timeCls = "text-amber-900 font-bold";
              } else {
                const st = formatHhmm(r.start_time_local);
                const en = formatHhmm(r.end_time_local);
                const net = formatNetHours(r.worked_minutes);
                const ex = formatExtraMinutes(r.extra_minutes);
                timeLabel = `${st}–${en} · ${net} (${ex})`;
                timeCls =
                  Number(r.extra_minutes || 0) > 0
                    ? "text-emerald-800 font-semibold"
                    : Number(r.extra_minutes || 0) < 0
                    ? "text-orange-800 font-semibold"
                    : "text-stone-800 font-medium";
              }
            }

            return (
              <div
                key={wDate}
                className="px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs bg-white hover:bg-stone-50/70"
              >
                <div className="flex items-center gap-2.5 min-w-0 flex-1">
                  <input
                    type="checkbox"
                    aria-label={`Select ${wDate} for bulk tagging`}
                    disabled={!canCheck}
                    checked={isChecked}
                    onChange={(e) => {
                      if (!r) return;
                      setSelectedAttIds((prev) =>
                        e.target.checked
                          ? [...prev, r.id]
                          : prev.filter((id) => id !== r.id)
                      );
                    }}
                    className="w-4 h-4 accent-tfc-oxblood shrink-0"
                  />
                  <div className="min-w-0">
                    <div className="font-bold text-stone-900 tabular-nums">
                      {formatReadableDate(wDate, false)}
                    </div>
                    <div className={`text-[11px] tabular-nums ${timeCls}`}>{timeLabel}</div>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 justify-end">
                  {hasSplit ? (
                    <div className="flex flex-wrap items-center gap-1">
                      {splits.map((leg, i) => (
                        <span
                          key={`${wDate}-leg-${i}`}
                          className={`px-2 py-0.5 rounded-full text-[11px] font-semibold inline-flex items-center gap-1 tabular-nums ${
                            leg.allocation_id
                              ? "bg-emerald-50 text-emerald-900 border border-emerald-200"
                              : "bg-amber-50 text-amber-950 border border-amber-200"
                          }`}
                        >
                          <Split className="w-3 h-3 shrink-0" />
                          <span>
                            {leg.site_location} {leg.hours}h
                          </span>
                          {leg.allocation_id && <Lock className="w-2.5 h-2.5 shrink-0" />}
                        </span>
                      ))}
                    </div>
                  ) : isAttributed ? (
                    <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-900 border border-emerald-200 inline-flex items-center gap-1">
                      <Lock className="w-3 h-3 shrink-0" />
                      <span>{r?.site_location || "Posted"}</span>
                    </span>
                  ) : canInlineTag ? (
                    <div className="inline-flex items-center gap-1">
                      {rowBusy && <Loader2 className="w-3.5 h-3.5 animate-spin text-tfc-oxblood" />}
                      <select
                        aria-label={`Site for ${wDate}`}
                        disabled={isLocked || Boolean(rowBusy)}
                        value={r.site_project_id || ""}
                        onChange={(e) => onQuickTagDay(r.id, e.target.value || null)}
                        className="min-h-[36px] px-2 rounded-lg border border-stone-300 bg-white text-[11px] font-semibold text-stone-800 max-w-[200px]"
                      >
                        <option value="">Factory</option>
                        {!r.site_project_id &&
                          r.site_location &&
                          r.site_location.toLowerCase() !== "factory" && (
                            <option value="__custom__" disabled>
                              {r.site_location} (Unlinked)
                            </option>
                          )}
                        {orders.map((o) => (
                          <option key={o.id} value={o.id}>
                            #{o.project_code} — {o.customer_name}
                          </option>
                        ))}
                      </select>
                    </div>
                  ) : null}

                  <button
                    type="button"
                    disabled={isLocked || isAttributed}
                    onClick={() => onOpenEditDay(wDate, r)}
                    className="min-h-[36px] px-2.5 rounded-lg border border-stone-200 bg-stone-50 hover:bg-stone-100 text-stone-700 font-semibold inline-flex items-center gap-1 disabled:opacity-40"
                  >
                    {r ? (
                      <>
                        <Pencil className="w-3 h-3 shrink-0" />
                        <span>Edit</span>
                      </>
                    ) : (
                      <>
                        <Plus className="w-3 h-3 shrink-0" />
                        <span>Add</span>
                      </>
                    )}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
