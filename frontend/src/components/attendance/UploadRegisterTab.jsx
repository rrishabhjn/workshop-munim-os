import { Check, Loader2, Plus, Search, Upload } from "lucide-react";
import { formatHhmm, formatWorkerLabel, previewCellMath } from "./attendanceUtils";
import { formatAttendanceStatus, formatUploadStatus } from "../../lib/labels";

export default function UploadRegisterTab({
  selectedFiles,
  setSelectedFiles,
  scanMode,
  setScanMode,
  uploading,
  loadingUploadId,
  monthData,
  loadUploadDraft,
  handleUploadScan,
  draft,
  colMappings,
  setColMappings,
  workers,
  setNewWorkerCol,
  setNewWorkerName,
  editableCells,
  setEditableCells,
  diffCounts,
  isLocked,
  committing,
  approvedCount,
  handleCommitDraft,
}) {
  return (
    <div className="space-y-4">
      <form
        onSubmit={handleUploadScan}
        className="bg-white rounded-lg border border-stone-200 p-4 space-y-3 shadow-sm"
      >
        <div className="text-sm font-bold text-stone-900">
          1. Snap or Upload Monthly Register Page(s)
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="min-h-[52px] px-4 py-2 rounded-lg border-2 border-dashed border-tfc-oxblood/40 bg-tfc-blush/50 hover:bg-tfc-blush flex items-center justify-center gap-2 text-xs font-bold text-tfc-oxblood cursor-pointer transition">
            <Upload className="w-4 h-4" />
            <span className="tabular-nums">
              {selectedFiles.length
                ? `${selectedFiles.length} photo(s) selected`
                : "Choose Register Photo(s)"}
            </span>
            <input
              type="file"
              accept="image/*"
              multiple
              className="hidden"
              onChange={(e) => setSelectedFiles(Array.from(e.target.files || []))}
            />
          </label>

          <div className="flex items-center gap-1.5 bg-stone-100 p-1 rounded-lg">
            <button
              type="button"
              onClick={() => setScanMode("recent_3d")}
              className={`flex-1 min-h-[42px] rounded-lg text-xs font-bold ${
                scanMode === "recent_3d"
                  ? "bg-white text-stone-900 shadow-sm"
                  : "text-stone-600"
              }`}
            >
              Recent 3 Days (Default)
            </button>
            <button
              type="button"
              onClick={() => setScanMode("full_month")}
              className={`flex-1 min-h-[42px] rounded-lg text-xs font-bold ${
                scanMode === "full_month"
                  ? "bg-white text-stone-900 shadow-sm"
                  : "text-stone-600"
              }`}
            >
              Full Month Sync
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="submit"
            disabled={uploading || !selectedFiles.length}
            className="min-h-[46px] px-5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso disabled:opacity-50 text-tfc-linen text-sm font-bold flex items-center gap-2 transition"
          >
            {uploading ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Search className="w-4 h-4" />
            )}
            <span>{uploading ? "Scanning Register..." : "Scan & Check Entries"}</span>
          </button>

          {(monthData?.recent_uploads || []).length > 0 && (
            <div className="flex items-center gap-1.5 flex-wrap text-xs">
              <span className="text-stone-500 font-medium">Recent scans:</span>
              {monthData.recent_uploads.map((u) => (
                <button
                  key={u.id}
                  type="button"
                  disabled={loadingUploadId === u.id}
                  onClick={() => loadUploadDraft(u.id)}
                  className="min-h-[36px] px-2.5 rounded-lg border border-stone-200 bg-stone-50 text-stone-700 font-semibold inline-flex items-center gap-1 disabled:opacity-60 tabular-nums"
                >
                  {loadingUploadId === u.id && (
                    <Loader2 className="w-3 h-3 animate-spin" />
                  )}
                  <span>
                    {u.source_channel === "telegram" ? "TG" : "Web"} ·{" "}
                    {formatUploadStatus(u.status)} ({(u.counts?.new || 0) + (u.counts?.changed || 0) + (u.counts?.flagged || 0)})
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      </form>

      {draft && (
        <div className="space-y-3">
          {/* Thumbnail reference photos */}
          {(draft.media || []).length > 0 && (
            <div className="bg-white rounded-lg border border-stone-200 p-3 space-y-2">
              <div className="text-xs font-bold uppercase text-stone-500">
                Uploaded Register Photo(s)
              </div>
              <div className="flex gap-2 overflow-x-auto pb-1">
                {draft.media.map((m, i) => (
                  <a
                    key={m.path || i}
                    href={m.url}
                    target="_blank"
                    rel="noreferrer"
                    className="shrink-0"
                  >
                    <img
                      src={m.url}
                      alt={`Register ${i + 1}`}
                      className="h-32 w-auto rounded-lg border border-stone-200 object-cover"
                    />
                  </a>
                ))}
              </div>
            </div>
          )}

          {/* Column Header Mapping */}
          <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="text-sm font-bold text-stone-900 tabular-nums">
                2. Worker Columns ({(draft.diff?.columns || []).length})
              </div>
              <div className="text-xs text-stone-500">
                Unmatched columns can be mapped or added as new workers
              </div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
              {(draft.diff?.columns || []).map((col) => {
                const mapped = colMappings[col.col_index]?.person_id || "";
                return (
                  <div
                    key={col.col_index}
                    className={`p-2.5 rounded-lg border space-y-1.5 ${
                      mapped
                        ? "border-stone-200 bg-stone-50"
                        : "border-amber-400 bg-amber-50"
                    }`}
                  >
                    <div className="text-xs font-bold text-stone-900 truncate">
                      {col.header_raw || `Col ${col.col_index + 1}`}
                      {col.header_latin ? ` (${col.header_latin})` : ""}
                    </div>
                    <select
                      value={mapped}
                      onChange={(e) =>
                        setColMappings((prev) => ({
                          ...prev,
                          [col.col_index]: {
                            person_id: e.target.value,
                            save_alias: col.header_raw || col.header_latin || "",
                          },
                        }))
                      }
                      className="w-full min-h-[40px] px-2 rounded-lg border border-stone-300 text-xs bg-white"
                    >
                      <option value="">-- Select Worker --</option>
                      {workers.map((w) => (
                        <option key={w.id} value={w.id}>
                          {formatWorkerLabel(w)}
                        </option>
                      ))}
                    </select>
                    {!mapped && (
                      <button
                        type="button"
                        onClick={() => {
                          setNewWorkerCol(col.col_index);
                          setNewWorkerName(col.header_latin || col.header_raw || "");
                        }}
                        className="w-full min-h-[36px] rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center justify-center gap-1 transition"
                      >
                        <Plus className="w-3.5 h-3.5" />
                        <span>Add New Worker</span>
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {/* Diff Summary & Editable Review Cells */}
          <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-sm font-bold text-stone-900 tabular-nums">
                3. Review Changes ({editableCells.length})
              </div>
              <div className="text-xs text-stone-600 flex flex-wrap gap-2 tabular-nums">
                <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-900 font-bold">
                  Needs Review: {diffCounts.flagged || 0}
                </span>
                <span className="px-2 py-0.5 rounded-full bg-blue-100 text-blue-900 font-bold">
                  Changed: {diffCounts.changed || 0}
                </span>
                <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-900 font-bold">
                  New: {diffCounts.new || 0}
                </span>
                <span className="px-2 py-0.5 rounded-full bg-stone-100 text-stone-600">
                  Skipped Unchanged/Old:{" "}
                  {(diffCounts.skipped_unchanged || 0) +
                    (diffCounts.skipped_outside_window || 0)}
                </span>
              </div>
            </div>

            {editableCells.length === 0 ? (
              <div className="p-4 rounded-lg bg-stone-50 text-xs text-stone-600 text-center">
                No new or changed cells in this scan window. Try{" "}
                <b>Full Month Sync</b> if editing older rows.
              </div>
            ) : (
              <div className="space-y-2">
                {editableCells.map((cell, idx) => {
                  const mappedPid =
                    colMappings[cell.col_index]?.person_id || cell.person_id;
                  const wObj = workers.find((w) => w.id === mappedPid);
                  const workerLabel = wObj
                    ? formatWorkerLabel(wObj)
                    : cell.matched_name || cell.header_raw || "Unmapped";
                  const calc = previewCellMath(
                    cell.attendance_status,
                    cell.start_time_local,
                    cell.end_time_local,
                    cell.lunch_minutes
                  );
                  const borderTone =
                    cell._bucket === "flagged"
                      ? "border-amber-300 bg-amber-50/40"
                      : cell._bucket === "changed"
                      ? "border-blue-200 bg-blue-50/30"
                      : "border-stone-200 bg-white";

                  return (
                    <div
                      key={`${cell.col_index}-${cell.work_date}-${idx}`}
                      className={`p-3 rounded-lg border ${borderTone} space-y-2`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <label className="flex items-center gap-2 text-xs font-bold text-stone-900 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={cell.approved}
                            onChange={(e) =>
                              setEditableCells((prev) =>
                                prev.map((row, j) =>
                                  j === idx
                                    ? { ...row, approved: e.target.checked }
                                    : row
                                )
                              )
                            }
                            className="w-5 h-5 accent-tfc-oxblood"
                          />
                          <span>
                            {cell.work_date} · {workerLabel}
                          </span>
                        </label>
                        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                          {cell.raw_cell_text && (
                            <span className="px-2 py-0.5 rounded bg-stone-100 text-stone-700">
                              OCR: &ldquo;{cell.raw_cell_text}&rdquo;
                            </span>
                          )}
                          {cell.old && (
                            <span className="px-2 py-0.5 rounded bg-blue-100 text-blue-900 font-semibold tabular-nums">
                              Was: {formatAttendanceStatus(cell.old.attendance_status)}{" "}
                              {formatHhmm(cell.old.start_time_local)}
                              {cell.old.end_time_local
                                ? `–${formatHhmm(cell.old.end_time_local)}`
                                : ""}
                            </span>
                          )}
                          <span className="px-2 py-0.5 rounded bg-stone-900 text-white font-bold tabular-nums">
                            {calc.label}
                          </span>
                        </div>
                      </div>

                      <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                        <select
                          value={cell.attendance_status}
                          onChange={(e) =>
                            setEditableCells((prev) =>
                              prev.map((row, j) =>
                                j === idx
                                  ? { ...row, attendance_status: e.target.value }
                                  : row
                              )
                            )
                          }
                          className="min-h-[42px] px-2 rounded-lg border border-stone-300 text-xs bg-white"
                        >
                          <option value="present">Present</option>
                          <option value="incomplete">Incomplete (No Out)</option>
                          <option value="absent">Absent (A)</option>
                          <option value="paid_holiday">Paid Holiday</option>
                        </select>

                        <input
                          type="time"
                          step="60"
                          value={formatHhmm(cell.start_time_local)}
                          disabled={
                            cell.attendance_status === "absent" ||
                            cell.attendance_status === "paid_holiday"
                          }
                          onChange={(e) =>
                            setEditableCells((prev) =>
                              prev.map((row, j) =>
                                j === idx
                                  ? { ...row, start_time_local: formatHhmm(e.target.value) }
                                  : row
                              )
                            )
                          }
                          className="min-h-[42px] px-2 rounded-lg border border-stone-300 text-xs bg-white disabled:opacity-40 tabular-nums"
                        />

                        <input
                          type="time"
                          step="60"
                          value={formatHhmm(cell.end_time_local)}
                          disabled={cell.attendance_status !== "present"}
                          onChange={(e) =>
                            setEditableCells((prev) =>
                              prev.map((row, j) =>
                                j === idx
                                  ? { ...row, end_time_local: formatHhmm(e.target.value) }
                                  : row
                              )
                            )
                          }
                          className="min-h-[42px] px-2 rounded-lg border border-stone-300 text-xs bg-white disabled:opacity-40 tabular-nums"
                        />

                        <input
                          type="number"
                          min="0"
                          value={cell.lunch_minutes}
                          disabled={cell.attendance_status !== "present"}
                          placeholder="Lunch (m)"
                          onChange={(e) =>
                            setEditableCells((prev) =>
                              prev.map((row, j) =>
                                j === idx
                                  ? { ...row, lunch_minutes: e.target.value }
                                  : row
                              )
                            )
                          }
                          className="min-h-[42px] px-2 rounded-lg border border-stone-300 text-xs bg-white disabled:opacity-40 tabular-nums"
                        />

                        <input
                          type="text"
                          value={cell.note}
                          placeholder="Remark"
                          onChange={(e) =>
                            setEditableCells((prev) =>
                              prev.map((row, j) =>
                                j === idx ? { ...row, note: e.target.value } : row
                              )
                            )
                          }
                          className="min-h-[42px] px-2 rounded-lg border border-stone-300 text-xs bg-white col-span-2 sm:col-span-1"
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="pt-2 flex justify-end">
              <button
                type="button"
                disabled={isLocked || committing || approvedCount === 0}
                onClick={handleCommitDraft}
                className="min-h-[48px] px-6 rounded-lg bg-emerald-700 hover:bg-emerald-800 disabled:opacity-50 text-white text-sm font-bold flex items-center gap-2 tabular-nums"
              >
                {committing ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <Check className="w-4 h-4" />
                )}
                <span>
                  {committing
                    ? "Saving..."
                    : `Save ${approvedCount} Checked Row(s)`}
                </span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
