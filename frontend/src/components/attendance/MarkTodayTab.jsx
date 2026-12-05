import { Calendar, Check, ChevronLeft, ChevronRight, Loader2, Lock, RotateCcw } from "lucide-react";
import LocationSplitPicker from "./LocationSplitPicker";
import {
  formatHhmm,
  formatReadableDate,
  formatWorkerLabel,
  previewCellMath,
  shiftYmd,
} from "./attendanceUtils";

export default function MarkTodayTab({
  todayDate,
  istToday,
  dateBadge,
  markedCount,
  workers,
  todayEntries,
  setTodayEntries,
  isLocked,
  siteOptions,
  savingToday,
  selectTodayDate,
  handleSaveMarkToday,
}) {
  return (
    <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-3 shadow-sm">
      {/* Prominent Full-Width Date Banner */}
      <div className="rounded-lg border-2 border-tfc-blush-border bg-tfc-linen/70 p-3 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => selectTodayDate(shiftYmd(todayDate, -1))}
            className="min-h-[44px] px-3 rounded-lg border border-tfc-blush-border bg-white text-xs font-bold text-stone-800 hover:bg-tfc-blush shrink-0 inline-flex items-center gap-1"
          >
            <ChevronLeft className="w-3.5 h-3.5 shrink-0" />
            <span>Prev</span>
          </button>
          <div className="text-center min-w-0 flex-1">
            <div className="text-lg sm:text-xl font-bold text-stone-900 leading-tight">
              {formatReadableDate(todayDate, true)}
            </div>
            <span
              className={`inline-block mt-1 px-2.5 py-0.5 rounded-full border text-[11px] font-bold tracking-wide ${dateBadge.cls}`}
            >
              {dateBadge.text}
            </span>
          </div>
          <button
            type="button"
            onClick={() => selectTodayDate(shiftYmd(todayDate, 1))}
            className="min-h-[44px] px-3 rounded-lg border border-tfc-blush-border bg-white text-xs font-bold text-stone-800 hover:bg-tfc-blush shrink-0 inline-flex items-center gap-1"
          >
            <span>Next</span>
            <ChevronRight className="w-3.5 h-3.5 shrink-0" />
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-tfc-blush-border/80">
          <div className="flex flex-wrap items-center gap-2">
            <label className="relative min-h-[40px] px-3 rounded-lg border border-stone-300 bg-white text-xs font-bold text-stone-800 inline-flex items-center gap-1.5 cursor-pointer hover:bg-stone-50 overflow-hidden">
              <Calendar className="w-3.5 h-3.5 shrink-0" />
              <span>Pick Date</span>
              <input
                type="date"
                aria-label="Pick attendance date"
                value={todayDate}
                onChange={(e) => selectTodayDate(e.target.value)}
                className="absolute inset-0 w-full h-full opacity-0 cursor-pointer"
              />
            </label>
            {todayDate !== istToday && (
              <button
                type="button"
                onClick={() => selectTodayDate(istToday)}
                className="min-h-[40px] px-3 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold transition inline-flex items-center gap-1.5"
              >
                <RotateCcw className="w-3.5 h-3.5 shrink-0" />
                <span>Back to Today</span>
              </button>
            )}
            <span className="px-2.5 py-1 rounded-full bg-white border border-stone-200 text-xs font-bold text-stone-700 tabular-nums">
              {markedCount} / {workers.length} marked
            </span>
          </div>
          <button
            type="button"
            disabled={isLocked}
            onClick={() =>
              setTodayEntries((prev) => {
                const copy = { ...prev };
                for (const [pid, v] of Object.entries(copy)) {
                  if (!v.is_attributed && !v.status) {
                    copy[pid] = {
                      ...v,
                      status: "present",
                      start_time_local: "09:00",
                      end_time_local: "18:00",
                      touched: true,
                    };
                  }
                }
                return copy;
              })
            }
            className="min-h-[40px] px-3 rounded-lg border border-stone-300 bg-white text-xs font-bold text-stone-700 hover:bg-stone-50"
          >
            Mark Unmarked 9–6
          </button>
        </div>
      </div>

      <div className="space-y-2.5">
        {workers.map((w) => {
          const entry = todayEntries[w.id] || {};
          const lockedRow = isLocked || entry.is_attributed;
          const setPreset = (patch) =>
            setTodayEntries((prev) => ({
              ...prev,
              [w.id]: { ...prev[w.id], ...patch, touched: true },
            }));
          const startHhmm = formatHhmm(entry.start_time_local) || "09:00";
          const endHhmm = formatHhmm(entry.end_time_local) || "18:00";
          const todayMath = previewCellMath(entry.status, startHhmm, endHhmm, null);
          return (
            <div
              key={w.id}
              className="p-3 rounded-lg border border-stone-200 bg-stone-50/70 space-y-2"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-sm font-bold text-stone-900">
                  {formatWorkerLabel(w)}
                  {entry.is_attributed && (
                    <span className="ml-2 px-2 py-0.5 rounded-full bg-amber-100 text-amber-900 text-[10px] inline-flex items-center gap-1 align-middle">
                      <Lock className="w-2.5 h-2.5 shrink-0" />
                      <span>Site Linked</span>
                    </span>
                  )}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <button
                    type="button"
                    disabled={lockedRow}
                    onClick={() =>
                      setPreset({
                        status: "present",
                        start_time_local: "09:00",
                        end_time_local: "18:00",
                      })
                    }
                    className={`min-h-[40px] px-3 rounded-lg text-xs font-bold ${
                      entry.status === "present"
                        ? "bg-emerald-700 text-white"
                        : "bg-white border border-stone-300 text-stone-700"
                    }`}
                  >
                    9–6 (Std)
                  </button>
                  <button
                    type="button"
                    disabled={lockedRow}
                    onClick={() => setPreset({ status: "absent" })}
                    className={`min-h-[40px] px-3 rounded-lg text-xs font-bold ${
                      entry.status === "absent"
                        ? "bg-rose-700 text-white"
                        : "bg-white border border-stone-300 text-stone-700"
                    }`}
                  >
                    Absent
                  </button>
                  <button
                    type="button"
                    disabled={lockedRow}
                    onClick={() => setPreset({ status: "paid_holiday" })}
                    className={`min-h-[40px] px-3 rounded-lg text-xs font-bold ${
                      entry.status === "paid_holiday"
                        ? "bg-sky-700 text-white"
                        : "bg-white border border-stone-300 text-stone-700"
                    }`}
                  >
                    Holiday
                  </button>
                </div>
              </div>

              {entry.status === "present" && (
                <div className="space-y-1.5">
                  <div className="grid grid-cols-2 sm:grid-cols-[1fr_1fr_auto] gap-2 items-end">
                    <label className="block">
                      <span className="block text-[10px] font-bold uppercase tracking-wide text-stone-500 mb-0.5">
                        In (HH:MM)
                      </span>
                      <input
                        type="time"
                        step="60"
                        disabled={lockedRow}
                        value={startHhmm}
                        onChange={(e) =>
                          setPreset({ start_time_local: formatHhmm(e.target.value) })
                        }
                        className="w-full min-h-[42px] px-2.5 rounded-lg border border-stone-300 text-xs font-semibold bg-white tabular-nums"
                      />
                    </label>
                    <label className="block">
                      <span className="block text-[10px] font-bold uppercase tracking-wide text-stone-500 mb-0.5">
                        Out (HH:MM)
                      </span>
                      <input
                        type="time"
                        step="60"
                        disabled={lockedRow}
                        value={endHhmm}
                        onChange={(e) =>
                          setPreset({ end_time_local: formatHhmm(e.target.value) })
                        }
                        className="w-full min-h-[42px] px-2.5 rounded-lg border border-stone-300 text-xs font-semibold bg-white tabular-nums"
                      />
                    </label>
                    <div className="col-span-2 sm:col-span-1 flex items-center justify-between sm:justify-end">
                      <span className="text-[11px] font-bold px-2.5 py-2 rounded-lg bg-white border border-stone-200 text-stone-700 tabular-nums">
                        {todayMath.label}
                      </span>
                    </div>
                  </div>
                  <LocationSplitPicker
                    value={entry}
                    disabled={lockedRow}
                    siteOptions={siteOptions}
                    netMinutes={todayMath.worked}
                    onChange={(nextLoc) => setPreset(nextLoc)}
                  />
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="flex justify-end pt-2">
        <button
          type="button"
          disabled={isLocked || savingToday}
          onClick={handleSaveMarkToday}
          className="min-h-[48px] px-6 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-sm font-bold disabled:opacity-50 flex items-center gap-2 transition"
        >
          {savingToday ? (
            <Loader2 className="w-4 h-4 animate-spin" />
          ) : (
            <Check className="w-4 h-4" />
          )}
          <span>
            {savingToday
              ? "Saving..."
              : `Save Attendance — ${formatReadableDate(todayDate, false)}`}
          </span>
        </button>
      </div>
    </div>
  );
}
