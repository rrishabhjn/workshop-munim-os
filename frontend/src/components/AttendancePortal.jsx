import { useEffect, useMemo, useRef, useState } from "react";
import { CalendarDays, Camera, Lock, RefreshCw, Zap } from "lucide-react";
import { apiFetch, parseErrorMessage } from "../lib/api";
import { toast } from "../lib/toast";
import SubNavTabs from "./ui/SubNavTabs";
import AttendanceModals from "./attendance/AttendanceModals";
import MarkTodayTab from "./attendance/MarkTodayTab";
import MonthlyGridTab from "./attendance/MonthlyGridTab";
import UploadRegisterTab from "./attendance/UploadRegisterTab";
import {
  buildLocationPayload,
  currentDateIST,
  currentMonthIST,
  findDuplicateSplitLabels,
  formatHhmm,
  formatReadableDate,
  inferLocationState,
  normalizeEditableCell,
  shiftYmd,
} from "./attendance/attendanceUtils";

export default function AttendancePortal({ me }) {
  const [subTab, setSubTab] = useState("today");
  const [month, setMonth] = useState(currentMonthIST);
  const [monthData, setMonthData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  // Upload & OCR Diff State
  const [selectedFiles, setSelectedFiles] = useState([]);
  const [scanMode, setScanMode] = useState("recent_3d");
  const [uploading, setUploading] = useState(false);
  const [loadingUploadId, setLoadingUploadId] = useState(null);
  const [draft, setDraft] = useState(null);
  const [colMappings, setColMappings] = useState({});
  const [editableCells, setEditableCells] = useState([]);
  const [committing, setCommitting] = useState(false);
  const [newWorkerCol, setNewWorkerCol] = useState(null);
  const [newWorkerName, setNewWorkerName] = useState("");
  const [newWorkerHindiName, setNewWorkerHindiName] = useState("");
  const [addingWorker, setAddingWorker] = useState(false);

  // Mark Today State
  const [todayDate, setTodayDate] = useState(currentDateIST);
  const prevTodayDateRef = useRef(todayDate);
  const [todayEntries, setTodayEntries] = useState({});
  const [savingToday, setSavingToday] = useState(false);

  // Monthly Grid Cell Editor Modal
  const [editingCell, setEditingCell] = useState(null);
  const [savingCell, setSavingCell] = useState(false);

  async function loadMonthData(targetMonth = month) {
    setLoading(true);
    setError("");
    try {
      const res = await apiFetch(
        `/api/attendance/month?month=${encodeURIComponent(targetMonth)}`
      );
      setMonthData(res);
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed loading attendance");
      setError(msg);
      toast.error(msg);
    } finally {
      setLoading(false);
    }
  }

  function hydrateDraft(draftRes) {
    setDraft(draftRes);
    const cols = draftRes?.diff?.columns || [];
    const mapInit = {};
    for (const c of cols) {
      mapInit[c.col_index] = {
        person_id: c.person_id || "",
        save_alias: c.header_raw || c.header_latin || "",
      };
    }
    setColMappings(mapInit);

    const diff = draftRes?.diff || {};
    const combined = [
      ...(diff.flagged_cells || []).map((c) => ({ ...c, _bucket: "flagged" })),
      ...(diff.changed_cells || []).map((c) => ({ ...c, _bucket: "changed" })),
      ...(diff.new_cells || []).map((c) => ({ ...c, _bucket: "new" })),
    ].map(normalizeEditableCell);
    setEditableCells(combined);
  }

  async function loadUploadDraft(uploadId) {
    setUploading(true);
    setLoadingUploadId(uploadId);
    setError("");
    try {
      const res = await apiFetch(
        `/api/attendance/uploads/${encodeURIComponent(uploadId)}`
      );
      hydrateDraft(res);
      if (res?.month) setMonth(res.month);
      setSubTab("upload");
    } catch (err) {
      const msg = parseErrorMessage(err, "Could not load register draft");
      setError(msg);
      toast.error(msg);
    } finally {
      setUploading(false);
      setLoadingUploadId(null);
    }
  }

  useEffect(() => {
    loadMonthData(month);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [month]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const upId = params.get("upload");
    if (upId) {
      loadUploadDraft(upId);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const workers = useMemo(
    () => monthData?.workers || draft?.workers || [],
    [monthData?.workers, draft?.workers]
  );
  const siteOptions = useMemo(
    () => monthData?.site_options || draft?.site_options || [],
    [monthData?.site_options, draft?.site_options]
  );
  const isLocked = Boolean(monthData?.is_locked || draft?.is_locked);
  const rows = useMemo(() => monthData?.rows || [], [monthData?.rows]);
  const summary = monthData?.summary || [];

  const cellByWorkerDay = useMemo(() => {
    const map = {};
    for (const r of rows) {
      map[`${r.person_id}:${r.work_date}`] = r;
    }
    return map;
  }, [rows]);

  // Seed Mark Today entries from saved rows for todayDate without clobbering unsaved edits
  useEffect(() => {
    const dateChanged = prevTodayDateRef.current !== todayDate;
    prevTodayDateRef.current = todayDate;
    setTodayEntries((prev) => {
      const next = {};
      for (const w of workers) {
        if (!dateChanged && prev?.[w.id]?.touched) {
          next[w.id] = prev[w.id];
          continue;
        }
        const existing = cellByWorkerDay[`${w.id}:${todayDate}`];
        const locState = inferLocationState(existing, siteOptions);
        if (existing) {
          next[w.id] = {
            status: existing.attendance_status || "present",
            start_time_local: formatHhmm(existing.start_time_local),
            end_time_local: formatHhmm(existing.end_time_local),
            notes: existing.notes || "",
            touched: false,
            is_attributed: Boolean(existing.is_attributed),
            ...locState,
          };
        } else {
          next[w.id] = {
            status: "",
            start_time_local: "09:00",
            end_time_local: "18:00",
            notes: "",
            touched: false,
            is_attributed: false,
            ...locState,
          };
        }
      }
      return next;
    });
  }, [workers, todayDate, cellByWorkerDay, siteOptions]);

  const daysInMonth = useMemo(() => {
    const [y, m] = month.split("-").map(Number);
    if (!y || !m) return [];
    const total = new Date(y, m, 0).getDate();
    return Array.from({ length: total }, (_, idx) => idx + 1);
  }, [month]);

  async function handleUploadScan(e) {
    e.preventDefault();
    if (!selectedFiles.length) return;
    setUploading(true);
    setError("");
    try {
      const fd = new FormData();
      fd.append("month", month);
      fd.append("scan_mode", scanMode);
      for (const f of selectedFiles) {
        fd.append("files", f);
      }
      const res = await apiFetch("/api/attendance/upload", {
        method: "POST",
        body: fd,
      });
      hydrateDraft(res);
      toast.success("Register scanned! Review highlighted changes below.");
    } catch (err) {
      const msg = parseErrorMessage(err, "Register photo scan failed");
      setError(msg);
      toast.error(msg);
    } finally {
      setUploading(false);
    }
  }

  async function handleCreateInlineWorker(e) {
    e.preventDefault();
    if (!newWorkerName.trim()) return;
    setAddingWorker(true);
    try {
      const col = (draft?.diff?.columns || []).find(
        (c) => c.col_index === newWorkerCol
      );
      const rawAlias = col?.header_raw || "";
      const res = await apiFetch("/api/attendance/workers", {
        method: "POST",
        body: JSON.stringify({
          full_name: newWorkerName.trim(),
          hindi_name: newWorkerHindiName.trim() || null,
          aliases: rawAlias ? [rawAlias] : [],
          role_tags: ["karigar"],
        }),
      });
      const created = res?.worker;
      if (created?.id) {
        setColMappings((prev) => ({
          ...prev,
          [newWorkerCol]: {
            person_id: created.id,
            save_alias: rawAlias,
          },
        }));
        await loadMonthData(month);
        if (draft?.upload_id) {
          setDraft((d) =>
            d
              ? {
                  ...d,
                  workers: [...(d.workers || []), created],
                }
              : d
          );
        }
        toast.success(`Added worker: ${created.full_name}`);
      }
      setNewWorkerCol(null);
      setNewWorkerName("");
      setNewWorkerHindiName("");
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed adding worker");
      setError(msg);
      toast.error(msg);
    } finally {
      setAddingWorker(false);
    }
  }

  async function handleCommitDraft() {
    if (!draft?.upload_id || isLocked) return;
    setCommitting(true);
    setError("");
    try {
      const colList = Object.entries(colMappings)
        .filter(([, v]) => v?.person_id)
        .map(([colIdx, v]) => ({
          col_index: Number(colIdx),
          person_id: v.person_id,
          save_alias: v.save_alias || "",
        }));

      const payloadCells = editableCells
        .filter((c) => c.approved)
        .map((c) => ({
          ...c,
          person_id:
            colMappings[c.col_index]?.person_id || c.person_id || "",
          lunch_minutes:
            c.lunch_minutes === "" || c.lunch_minutes === null
              ? null
              : Number(c.lunch_minutes),
        }))
        .filter((c) => c.person_id);

      const res = await apiFetch(
        `/api/attendance/uploads/${encodeURIComponent(draft.upload_id)}/commit`,
        {
          method: "POST",
          body: JSON.stringify({
            column_mappings: colList,
            cells: payloadCells,
          }),
        }
      );
      toast.success(`Saved ${res.saved_count} attendance entries!`);
      await loadMonthData(month);
      setDraft((d) => (d ? { ...d, status: "committed" } : d));
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed committing attendance draft");
      setError(msg);
      toast.error(msg);
    } finally {
      setCommitting(false);
    }
  }

  function selectTodayDate(nextYmd) {
    if (!nextYmd) return;
    setTodayDate(nextYmd);
    const nextYm = nextYmd.slice(0, 7);
    if (nextYm && nextYm !== month) {
      setMonth(nextYm);
    }
  }

  async function handleSaveMarkToday() {
    if (isLocked) return;
    const touchedEntries = Object.entries(todayEntries).filter(
      ([, v]) => v.status && !v.is_attributed && v.touched
    );
    for (const [, v] of touchedEntries) {
      if (v.splitEnabled && v.status !== "absent" && v.status !== "paid_holiday") {
        const dups = findDuplicateSplitLabels(v.location_splits || []);
        if (dups.length > 0) {
          const msg = `Duplicate location in split (${dups.join(", ")}). Combine hours into one leg or pick different sites.`;
          setError(msg);
          toast.error(msg);
          return;
        }
      }
    }
    const entries = touchedEntries.map(([person_id, v]) => ({
        person_id,
        status: v.status,
        start_time_local:
          v.status === "present" || v.status === "incomplete"
            ? formatHhmm(v.start_time_local) || null
            : null,
        end_time_local:
          v.status === "present" ? formatHhmm(v.end_time_local) || null : null,
        explicit_lunch_minutes: null,
        notes: v.notes || null,
        ...buildLocationPayload(v, v.status),
      }));
    if (!entries.length) {
      toast.info("Tap at least one worker status to save.");
      return;
    }
    const sentSnapshot = todayEntries;
    setSavingToday(true);
    setError("");
    try {
      const res = await apiFetch("/api/attendance/mark-today", {
        method: "POST",
        body: JSON.stringify({ work_date: todayDate, entries }),
      });
      if (Array.isArray(res?.rows) && res.rows.length > 0) {
        const savedPidsForDate = new Set(
          res.rows
            .filter((r) => r.work_date === todayDate)
            .map((r) => String(r.person_id))
        );
        if (savedPidsForDate.size > 0) {
          setTodayEntries((prev) => {
            const next = { ...prev };
            for (const pid of savedPidsForDate) {
              if (next[pid] && next[pid] === sentSnapshot[pid]) {
                next[pid] = { ...next[pid], touched: false };
              }
            }
            return next;
          });
        }
        const byKey = new Map(
          res.rows.map((r) => [`${r.person_id}:${r.work_date}`, r])
        );
        setMonthData((prev) => {
          if (!prev) return prev;
          const prevRows = prev.rows || [];
          const existingKeys = new Set(
            prevRows.map((r) => `${r.person_id}:${r.work_date}`)
          );
          const merged = prevRows.map(
            (r) => byKey.get(`${r.person_id}:${r.work_date}`) || r
          );
          for (const r of res.rows) {
            const k = `${r.person_id}:${r.work_date}`;
            if (!existingKeys.has(k)) merged.push(r);
          }
          return {
            ...prev,
            rows: merged,
            ...(Array.isArray(res?.site_options) ? { site_options: res.site_options } : {}),
          };
        });
      } else if (Array.isArray(res?.site_options)) {
        setMonthData((prev) => (prev ? { ...prev, site_options: res.site_options } : prev));
      }
      toast.success(
        `Saved ${res.saved_count} workers for ${formatReadableDate(res.work_date, false)}`
      );
      loadMonthData(todayDate.slice(0, 7)).catch(() => {});
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed saving today's attendance");
      setError(msg);
      toast.error(msg);
    } finally {
      setSavingToday(false);
    }
  }

  async function handleSaveCellModal(e) {
    e.preventDefault();
    if (!editingCell || isLocked || editingCell.is_attributed) return;
    if (
      editingCell.splitEnabled &&
      editingCell.status !== "absent" &&
      editingCell.status !== "paid_holiday"
    ) {
      const dups = findDuplicateSplitLabels(editingCell.location_splits || []);
      if (dups.length > 0) {
        const msg = `Duplicate location in split (${dups.join(", ")}). Combine hours into one leg or pick different sites.`;
        setError(msg);
        toast.error(msg);
        return;
      }
    }
    setSavingCell(true);
    setError("");
    try {
      const res = await apiFetch("/api/attendance/cell", {
        method: "PUT",
        body: JSON.stringify({
          person_id: editingCell.person_id,
          work_date: editingCell.work_date,
          status: editingCell.status,
          start_time_local:
            editingCell.status === "present" || editingCell.status === "incomplete"
              ? formatHhmm(editingCell.start_time_local) || null
              : null,
          end_time_local:
            editingCell.status === "present"
              ? formatHhmm(editingCell.end_time_local) || null
              : null,
          explicit_lunch_minutes:
            editingCell.status === "present" && editingCell.lunch_minutes !== ""
              ? Number(editingCell.lunch_minutes)
              : null,
          notes: editingCell.notes || null,
          ...buildLocationPayload(editingCell, editingCell.status),
        }),
      });
      if (Array.isArray(res?.site_options)) {
        setMonthData((prev) => (prev ? { ...prev, site_options: res.site_options } : prev));
      }
      const label = `${editingCell.worker_name} · ${formatReadableDate(editingCell.work_date, false)}`;
      setEditingCell(null);
      toast.success(`Saved ${label}`);
      await loadMonthData(month);
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed updating cell");
      setError(msg);
      toast.error(msg);
    } finally {
      setSavingCell(false);
    }
  }

  async function copySlip(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast.success("Attendance slip copied for WhatsApp!");
    } catch {
      toast.error("Copy failed — select text manually.");
    }
  }

  const diffCounts = draft?.diff?.counts || {};
  const approvedCount = editableCells.filter(
    (c) => c.approved && (colMappings[c.col_index]?.person_id || c.person_id)
  ).length;
  const istToday = currentDateIST();
  const istYesterday = shiftYmd(istToday, -1);
  const dateBadge =
    todayDate === istToday
      ? { text: "TODAY", cls: "bg-emerald-100 text-emerald-900 border-emerald-300" }
      : todayDate === istYesterday
      ? { text: "YESTERDAY", cls: "bg-amber-100 text-amber-950 border-amber-300" }
      : todayDate < istToday
      ? { text: "PAST DATE", cls: "bg-amber-100 text-amber-950 border-amber-300" }
      : { text: "UPCOMING", cls: "bg-sky-100 text-sky-900 border-sky-300" };
  const markedCount = Object.values(todayEntries).filter((v) => Boolean(v?.status)).length;

  return (
    <div className="space-y-4 pb-24">
      {/* Header Controls & Month Lock Banner */}
      <div className="bg-white rounded-lg border border-stone-200 p-3 flex flex-wrap items-center justify-between gap-2 shadow-sm">
        <div>
          <div className="text-xs font-bold uppercase tracking-wide text-stone-500">
            Workshop Attendance Register
          </div>
          <div className="text-sm font-bold text-stone-900">
            Standard Shift: 8h Work + 1h Lunch (9 AM – 6 PM)
            {me?.display_name ? ` · ${me.display_name}` : ""}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <input
            type="month"
            value={month}
            onChange={(e) => setMonth(e.target.value)}
            className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm font-semibold bg-white tabular-nums"
          />
          <button
            type="button"
            onClick={() => loadMonthData(month)}
            disabled={loading}
            className="min-h-[44px] min-w-[44px] px-3 rounded-lg border border-stone-200 bg-stone-50 text-stone-700 flex items-center justify-center"
            title="Refresh"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {isLocked && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 flex items-center gap-2 text-xs font-bold text-amber-950">
          <Lock className="w-4 h-4 shrink-0" />
          <span>
            {month} is locked by Owner/Munim after payroll close — edits disabled.
          </span>
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-800">
          {error}
        </div>
      )}

      {/* 3 Sub-Tabs */}
      <SubNavTabs
        layout="grid-3"
        ariaLabel="Attendance sections"
        activeId={subTab}
        onChange={setSubTab}
        tabs={[
          { id: "today", label: "Mark Today", icon: Zap },
          { id: "grid", label: "Grid & Summary", icon: CalendarDays },
          { id: "upload", label: "Upload Register", icon: Camera },
        ]}
      />

      {subTab === "upload" && (
        <UploadRegisterTab
          selectedFiles={selectedFiles}
          setSelectedFiles={setSelectedFiles}
          scanMode={scanMode}
          setScanMode={setScanMode}
          uploading={uploading}
          loadingUploadId={loadingUploadId}
          monthData={monthData}
          loadUploadDraft={loadUploadDraft}
          handleUploadScan={handleUploadScan}
          draft={draft}
          colMappings={colMappings}
          setColMappings={setColMappings}
          workers={workers}
          setNewWorkerCol={setNewWorkerCol}
          setNewWorkerName={setNewWorkerName}
          editableCells={editableCells}
          setEditableCells={setEditableCells}
          diffCounts={diffCounts}
          isLocked={isLocked}
          committing={committing}
          approvedCount={approvedCount}
          handleCommitDraft={handleCommitDraft}
        />
      )}

      {subTab === "today" && (
        <MarkTodayTab
          todayDate={todayDate}
          istToday={istToday}
          dateBadge={dateBadge}
          markedCount={markedCount}
          workers={workers}
          todayEntries={todayEntries}
          setTodayEntries={setTodayEntries}
          isLocked={isLocked}
          siteOptions={siteOptions}
          savingToday={savingToday}
          selectTodayDate={selectTodayDate}
          handleSaveMarkToday={handleSaveMarkToday}
        />
      )}

      {subTab === "grid" && (
        <MonthlyGridTab
          month={month}
          summary={summary}
          workers={workers}
          daysInMonth={daysInMonth}
          istToday={istToday}
          cellByWorkerDay={cellByWorkerDay}
          siteOptions={siteOptions}
          copySlip={copySlip}
          setEditingCell={setEditingCell}
        />
      )}

      <AttendanceModals
        newWorkerCol={newWorkerCol}
        setNewWorkerCol={setNewWorkerCol}
        newWorkerName={newWorkerName}
        setNewWorkerName={setNewWorkerName}
        newWorkerHindiName={newWorkerHindiName}
        setNewWorkerHindiName={setNewWorkerHindiName}
        addingWorker={addingWorker}
        handleCreateInlineWorker={handleCreateInlineWorker}
        editingCell={editingCell}
        setEditingCell={setEditingCell}
        isLocked={isLocked}
        siteOptions={siteOptions}
        savingCell={savingCell}
        handleSaveCellModal={handleSaveCellModal}
      />
    </div>
  );
}
