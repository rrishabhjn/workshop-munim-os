import { Loader2 } from "lucide-react";
import LocationSplitPicker from "./LocationSplitPicker";
import { formatHhmm, formatReadableDate, previewCellMath } from "./attendanceUtils";

export default function AttendanceModals({
  newWorkerCol,
  setNewWorkerCol,
  newWorkerName,
  setNewWorkerName,
  newWorkerHindiName,
  setNewWorkerHindiName,
  addingWorker,
  handleCreateInlineWorker,
  editingCell,
  setEditingCell,
  isLocked,
  siteOptions,
  savingCell,
  handleSaveCellModal,
}) {
  return (
    <>
      {/* Inline Add New Worker Modal */}
      {newWorkerCol !== null && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <form
            onSubmit={handleCreateInlineWorker}
            className="bg-white rounded-xl max-w-sm w-full p-4 space-y-3 shadow-xl"
          >
            <div className="text-sm font-bold text-stone-900">
              Add New Workshop Worker
            </div>
            <input
              value={newWorkerName}
              onChange={(e) => setNewWorkerName(e.target.value)}
              placeholder="Full Name (e.g. Suresh Ji) *"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              required
            />
            <input
              value={newWorkerHindiName}
              onChange={(e) => setNewWorkerHindiName(e.target.value)}
              placeholder="Hindi Name (हिन्दी नाम, e.g. सुरेश जी)"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setNewWorkerCol(null)}
                className="min-h-[44px] px-4 rounded-lg border border-stone-300 text-xs font-bold"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={addingWorker}
                className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center gap-1.5 disabled:opacity-60 transition"
              >
                {addingWorker && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                <span>{addingWorker ? "Adding..." : "Save Worker"}</span>
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Single Cell Bottom-Sheet / Modal Editor */}
      {editingCell && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-end sm:items-center justify-center p-3">
          <form
            onSubmit={handleSaveCellModal}
            className="bg-white rounded-xl max-w-md w-full p-4 space-y-3 shadow-xl"
          >
            <div className="text-sm font-bold text-stone-900">
              {editingCell.worker_name} · {formatReadableDate(editingCell.work_date, true)}
            </div>
            {(isLocked || editingCell.is_attributed) && (
              <div className="p-2.5 rounded-lg bg-amber-50 border border-amber-300 text-xs font-semibold text-amber-950">
                {isLocked
                  ? "This month is locked by Owner/Munim."
                  : "This day is already attributed to a customer site by Munim and cannot be edited here."}
              </div>
            )}
            <select
              disabled={isLocked || editingCell.is_attributed}
              value={editingCell.status}
              onChange={(e) =>
                setEditingCell({ ...editingCell, status: e.target.value })
              }
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm bg-white"
            >
              <option value="present">Present</option>
              <option value="incomplete">Incomplete (Missing Out-Time)</option>
              <option value="absent">Absent (A)</option>
              <option value="paid_holiday">Paid Holiday (8h)</option>
            </select>
            {(editingCell.status === "present" ||
              editingCell.status === "incomplete") && (
              <div className="grid grid-cols-3 gap-2">
                <label className="block">
                  <span className="block text-[10px] font-bold uppercase tracking-wide text-stone-500 mb-0.5">
                    In (HH:MM)
                  </span>
                  <input
                    type="time"
                    step="60"
                    disabled={isLocked || editingCell.is_attributed}
                    value={formatHhmm(editingCell.start_time_local)}
                    onChange={(e) =>
                      setEditingCell({
                        ...editingCell,
                        start_time_local: formatHhmm(e.target.value),
                      })
                    }
                    className="w-full min-h-[44px] px-2 rounded-lg border border-stone-300 text-sm tabular-nums"
                  />
                </label>
                <label className="block">
                  <span className="block text-[10px] font-bold uppercase tracking-wide text-stone-500 mb-0.5">
                    Out (HH:MM)
                  </span>
                  <input
                    type="time"
                    step="60"
                    disabled={
                      isLocked ||
                      editingCell.is_attributed ||
                      editingCell.status !== "present"
                    }
                    value={formatHhmm(editingCell.end_time_local)}
                    onChange={(e) =>
                      setEditingCell({
                        ...editingCell,
                        end_time_local: formatHhmm(e.target.value),
                      })
                    }
                    className="w-full min-h-[44px] px-2 rounded-lg border border-stone-300 text-sm tabular-nums"
                  />
                </label>
                <label className="block">
                  <span className="block text-[10px] font-bold uppercase tracking-wide text-stone-500 mb-0.5">
                    Lunch (min)
                  </span>
                  <input
                    type="number"
                    min="0"
                    disabled={
                      isLocked ||
                      editingCell.is_attributed ||
                      editingCell.status !== "present"
                    }
                    value={editingCell.lunch_minutes}
                    onChange={(e) =>
                      setEditingCell({
                        ...editingCell,
                        lunch_minutes: e.target.value,
                      })
                    }
                    placeholder="Lunch min"
                    className="w-full min-h-[44px] px-2 rounded-lg border border-stone-300 text-sm tabular-nums"
                  />
                </label>
              </div>
            )}
            {editingCell.status === "present" && (
              <LocationSplitPicker
                value={editingCell}
                disabled={isLocked || editingCell.is_attributed}
                siteOptions={siteOptions}
                netMinutes={
                  previewCellMath(
                    editingCell.status,
                    editingCell.start_time_local,
                    editingCell.end_time_local,
                    editingCell.lunch_minutes
                  ).worked
                }
                onChange={(nextLoc) => setEditingCell({ ...editingCell, ...nextLoc })}
              />
            )}
            <input
              type="text"
              disabled={isLocked || editingCell.is_attributed}
              value={editingCell.notes}
              onChange={(e) =>
                setEditingCell({ ...editingCell, notes: e.target.value })
              }
              placeholder="Optional note"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
            />
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setEditingCell(null)}
                className="min-h-[44px] px-4 rounded-lg border border-stone-300 text-xs font-bold"
              >
                Close
              </button>
              {!isLocked && !editingCell.is_attributed && (
                <button
                  type="submit"
                  disabled={savingCell}
                  className="min-h-[44px] px-5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center gap-1.5 disabled:opacity-60 transition"
                >
                  {savingCell && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  <span>{savingCell ? "Saving..." : "Save"}</span>
                </button>
              )}
            </div>
          </form>
        </div>
      )}
    </>
  );
}
