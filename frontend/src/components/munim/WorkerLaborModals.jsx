import { Loader2 } from "lucide-react";
import { formatINR } from "../../lib/format";
import LocationSplitPicker from "../attendance/LocationSplitPicker";
import {
  formatHhmm,
  formatReadableDate,
  previewCellMath,
} from "../attendance/attendanceUtils";
import ModalShell from "../ui/ModalShell";

/**
 * Confirmation modal for posting worker pending COGS and quick Day/Split Editor modal.
 */
export default function WorkerLaborModals({
  workerName,
  workerPending = [],
  pendingTotalInr = 0,
  confirmPostModal,
  onCloseConfirmPost,
  onConfirmPost,
  approvingPending = false,
  postingGroupKey = "",
  editingDay,
  setEditingDay,
  onSubmitDayEdit,
  savingDay = false,
  isLocked = false,
  siteOptions = [],
}) {
  return (
    <>
      {/* 1-Tap COGS Post Confirmation Modal */}
      {confirmPostModal && (
        <ModalShell
          open
          onClose={onCloseConfirmPost}
          title={
            confirmPostModal.mode === "all"
              ? `Approve & Post Pending COGS — ${workerName}`
              : `Post Site COGS — ${confirmPostModal.group?.customer_name}`
          }
          maxWidth="max-w-md"
          zIndex="z-[60]"
          align="center"
          footer={
            <>
              <button
                type="button"
                onClick={onCloseConfirmPost}
                className="min-h-[42px] px-4 rounded-lg border border-stone-300 bg-white text-xs font-bold"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={approvingPending || Boolean(postingGroupKey)}
                onClick={onConfirmPost}
                className="min-h-[42px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold inline-flex items-center gap-1.5 disabled:opacity-50"
              >
                {(approvingPending || Boolean(postingGroupKey)) && (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                )}
                <span>Confirm &amp; Post to Zoho</span>
              </button>
            </>
          }
        >
          <p className="text-xs text-stone-600">
            This will post non-cash Zoho Manual Journal(s) (<b>Dr. Labor [Order] / Cr. Salaries Allocated</b>) and lock the attributed site days/legs:
          </p>
          <div className="space-y-1.5 tabular-nums">
            {(confirmPostModal.mode === "all" ? workerPending : [confirmPostModal.group]).map(
              (grp) =>
                grp && (
                  <div
                    key={grp.group_key}
                    className="p-2.5 rounded-lg bg-stone-50 border border-stone-200 flex items-center justify-between gap-2 text-xs"
                  >
                    <div>
                      <div className="font-bold text-stone-900">
                        #{grp.project_code} — {grp.customer_name}
                      </div>
                      <div className="text-stone-600">
                        {grp.days}d · {(grp.worked_minutes / 60).toFixed(1)}h
                      </div>
                    </div>
                    <div className="font-bold text-tfc-oxblood">
                      {formatINR(grp.estimated_cogs_inr)}
                    </div>
                  </div>
                )
            )}
          </div>
          {confirmPostModal.mode === "all" && (
            <div className="flex items-center justify-between pt-2 border-t border-stone-200 text-sm font-bold tabular-nums">
              <span>Total COGS to Post</span>
              <span className="text-tfc-oxblood">{formatINR(pendingTotalInr)}</span>
            </div>
          )}
        </ModalShell>
      )}

      {/* Quick Attendance / Split-Hours Editor Modal */}
      {editingDay && (
        <ModalShell
          open
          onClose={() => setEditingDay(null)}
          title={`${editingDay.worker_name} · ${formatReadableDate(editingDay.work_date, true)}`}
          maxWidth="max-w-md"
          zIndex="z-[60]"
          align="sheet"
          onSubmit={onSubmitDayEdit}
          footer={
            <>
              <button
                type="button"
                onClick={() => setEditingDay(null)}
                className="min-h-[44px] px-4 rounded-lg border border-stone-300 bg-white text-xs font-bold"
              >
                Close
              </button>
              {!isLocked && !editingDay.is_attributed && (
                <button
                  type="submit"
                  disabled={savingDay}
                  className="min-h-[44px] px-5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold inline-flex items-center gap-1.5 disabled:opacity-60"
                >
                  {savingDay && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  <span>{savingDay ? "Saving..." : "Save Day"}</span>
                </button>
              )}
            </>
          }
        >
          <select
            disabled={isLocked || editingDay.is_attributed}
            value={editingDay.status}
            onChange={(e) => setEditingDay({ ...editingDay, status: e.target.value })}
            className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm bg-white"
          >
            <option value="present">Present</option>
            <option value="incomplete">Incomplete (Missing Out-Time)</option>
            <option value="absent">Absent (A)</option>
            <option value="paid_holiday">Paid Holiday (8h)</option>
          </select>
          {(editingDay.status === "present" || editingDay.status === "incomplete") && (
            <div className="grid grid-cols-3 gap-2">
              <label className="block">
                <span className="block text-[10px] font-bold uppercase text-stone-500 mb-0.5">
                  In (HH:MM)
                </span>
                <input
                  type="time"
                  step="60"
                  disabled={isLocked || editingDay.is_attributed}
                  value={formatHhmm(editingDay.start_time_local)}
                  onChange={(e) =>
                    setEditingDay({
                      ...editingDay,
                      start_time_local: formatHhmm(e.target.value),
                    })
                  }
                  className="w-full min-h-[44px] px-2 rounded-lg border border-stone-300 text-sm tabular-nums"
                />
              </label>
              <label className="block">
                <span className="block text-[10px] font-bold uppercase text-stone-500 mb-0.5">
                  Out (HH:MM)
                </span>
                <input
                  type="time"
                  step="60"
                  disabled={
                    isLocked || editingDay.is_attributed || editingDay.status !== "present"
                  }
                  value={formatHhmm(editingDay.end_time_local)}
                  onChange={(e) =>
                    setEditingDay({
                      ...editingDay,
                      end_time_local: formatHhmm(e.target.value),
                    })
                  }
                  className="w-full min-h-[44px] px-2 rounded-lg border border-stone-300 text-sm tabular-nums"
                />
              </label>
              <label className="block">
                <span className="block text-[10px] font-bold uppercase text-stone-500 mb-0.5">
                  Lunch (min)
                </span>
                <input
                  type="number"
                  min="0"
                  disabled={
                    isLocked || editingDay.is_attributed || editingDay.status !== "present"
                  }
                  value={editingDay.lunch_minutes}
                  onChange={(e) =>
                    setEditingDay({ ...editingDay, lunch_minutes: e.target.value })
                  }
                  className="w-full min-h-[44px] px-2 rounded-lg border border-stone-300 text-sm tabular-nums"
                />
              </label>
            </div>
          )}
          {editingDay.status === "present" && (
            <LocationSplitPicker
              value={editingDay}
              disabled={isLocked || editingDay.is_attributed}
              siteOptions={siteOptions}
              netMinutes={
                previewCellMath(
                  editingDay.status,
                  editingDay.start_time_local,
                  editingDay.end_time_local,
                  editingDay.lunch_minutes
                ).worked
              }
              onChange={(nextLoc) => setEditingDay({ ...editingDay, ...nextLoc })}
            />
          )}
          <input
            type="text"
            disabled={isLocked || editingDay.is_attributed}
            value={editingDay.notes}
            onChange={(e) => setEditingDay({ ...editingDay, notes: e.target.value })}
            placeholder="Optional note"
            className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
          />
        </ModalShell>
      )}
    </>
  );
}
