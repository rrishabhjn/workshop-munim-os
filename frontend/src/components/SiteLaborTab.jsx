import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ClipboardCopy,
  Loader2,
  Lock,
  MapPin,
  Plus,
  RotateCcw,
  Split,
  Trash2,
  Unlock,
} from "lucide-react";
import { apiFetch, parseErrorMessage } from "../lib/api";
import { formatDate, formatINR } from "../lib/format";
import { formatRateSource, formatZohoSyncStatus } from "../lib/labels";
import { toast } from "../lib/toast";

function currentMonthIST() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
  })
    .format(new Date())
    .slice(0, 7);
}

function currentDateIST() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

function currentMonthYearIST() {
  return currentMonthIST();
}

export default function SiteLaborTab({ people = [], onMutated }) {
  const [month, setMonth] = useState(currentMonthIST);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [togglingLock, setTogglingLock] = useState(false);

  // Attendance -> Site Tagging State
  const [tagWorkerId, setTagWorkerId] = useState("");
  const [selectedAttIds, setSelectedAttIds] = useState([]);
  const [tagProjectId, setTagProjectId] = useState("");
  const [tagging, setTagging] = useState(false);
  const [postingGroupKey, setPostingGroupKey] = useState("");

  // Quick Manual Crew Log State
  const [manualProjectId, setManualProjectId] = useState("");
  const [manualDate, setManualDate] = useState(currentDateIST);
  const [manualNotes, setManualNotes] = useState("");
  const [crewLines, setCrewLines] = useState([
    { person_id: "", days: "1", extra_hours: "0", override_daily_rate_inr: "" },
  ]);
  const [postingManual, setPostingManual] = useState(false);
  const [voidingId, setVoidingId] = useState("");

  async function loadSiteLabor(ym = month) {
    setLoading(true);
    setError("");
    try {
      const res = await apiFetch(
        `/api/munim/site-labor?month=${encodeURIComponent(ym)}`
      );
      setData(res);
      setSelectedAttIds([]);
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed loading Site Labor sheet");
      setError(msg);
      toast.error(msg);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadSiteLabor(month);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [month]);

  const orders = data?.orders || [];
  const summaryRows = data?.workers_summary || [];
  const attendanceRows = data?.attendance_rows || [];
  const unpostedGroups = data?.unposted_site_groups || [];
  const allocations = data?.allocations || [];
  const isLocked = Boolean(data?.is_locked);

  const salariedPeople = useMemo(
    () =>
      (people || []).filter(
        (p) =>
          p.is_active !== false &&
          p.person_type !== "contractor_mistri" &&
          (p.track_attendance ?? p.person_type === "salaried_karigar")
      ),
    [people]
  );

  const summaryByPid = useMemo(() => {
    const m = {};
    for (const r of summaryRows) {
      m[r.person_id] = r;
    }
    return m;
  }, [summaryRows]);

  const taggableAttendance = useMemo(() => {
    return attendanceRows.filter(
      (r) =>
        r.attendance_status in { present: 1, paid_holiday: 1 } &&
        (!tagWorkerId || r.person_id === tagWorkerId)
    );
  }, [attendanceRows, tagWorkerId]);

  async function handleToggleLock() {
    setTogglingLock(true);
    setError("");
    try {
      await apiFetch("/api/munim/attendance-lock", {
        method: "POST",
        body: JSON.stringify({ month, locked: !isLocked }),
      });
      await loadSiteLabor(month);
      toast.success(!isLocked ? `Locked ${month} attendance` : `Unlocked ${month} attendance`);
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed toggling lock");
      setError(msg);
      toast.error(msg);
    } finally {
      setTogglingLock(false);
    }
  }

  async function handleTagDays() {
    if (!selectedAttIds.length) return;
    setTagging(true);
    setError("");
    try {
      await apiFetch("/api/munim/site-labor/tag-days", {
        method: "POST",
        body: JSON.stringify({
          attendance_ids: selectedAttIds,
          site_project_id: tagProjectId || null,
        }),
      });
      toast.success(
        tagProjectId
          ? `Tagged ${selectedAttIds.length} day(s) to Customer Site`
          : `Reset ${selectedAttIds.length} day(s) to Factory`
      );
      await loadSiteLabor(month);
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed tagging attendance days");
      setError(msg);
      toast.error(msg);
    } finally {
      setTagging(false);
    }
  }

  async function handlePostGroup(grp) {
    if (!grp.monthly_salary_inr || grp.monthly_salary_inr <= 0) {
      const msg = `${grp.person_name} has ₹0 monthly salary. Set it in Directory or use Manual Crew Log below.`;
      setError(msg);
      toast.error(msg);
      return;
    }
    setPostingGroupKey(grp.group_key);
    setError("");
    try {
      await apiFetch("/api/munim/site-labor/post", {
        method: "POST",
        body: JSON.stringify({
          project_id: grp.project_id,
          allocation_date: grp.dates[grp.dates.length - 1] || currentDateIST(),
          notes: `Attendance ${grp.dates.length}d (${grp.dates[0]}..${grp.dates[grp.dates.length - 1]})`,
          lines: [
            {
              person_id: grp.person_id,
              person_name: grp.person_name,
              attendance_row_ids: grp.attendance_row_ids,
            },
          ],
        }),
      });
      toast.success(`Posted ${formatINR(grp.estimated_cogs_inr)} COGS for ${grp.person_name}`);
      await loadSiteLabor(month);
      if (onMutated) await onMutated();
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed posting group COGS");
      setError(msg);
      toast.error(msg);
    } finally {
      setPostingGroupKey("");
    }
  }

  async function handlePostManualCrew(e) {
    e.preventDefault();
    if (!manualProjectId) {
      const msg = "Select a Customer Order.";
      setError(msg);
      toast.error(msg);
      return;
    }
    const validLines = crewLines
      .filter((ln) => ln.person_id && (Number(ln.days || 0) > 0 || Number(ln.extra_hours || 0) !== 0))
      .map((ln) => ({
        person_id: ln.person_id,
        days: Number(ln.days || 0),
        extra_hours: Number(ln.extra_hours || 0),
        override_daily_rate_inr: ln.override_daily_rate_inr
          ? Number(ln.override_daily_rate_inr)
          : null,
      }));
    if (!validLines.length) {
      const msg = "Add at least one salaried worker with days/hours.";
      setError(msg);
      toast.error(msg);
      return;
    }
    setPostingManual(true);
    setError("");
    try {
      const res = await apiFetch("/api/munim/site-labor/post", {
        method: "POST",
        body: JSON.stringify({
          project_id: manualProjectId,
          allocation_date: manualDate,
          notes: manualNotes.trim(),
          lines: validLines,
        }),
      });
      setManualNotes("");
      setCrewLines([{ person_id: "", days: "1", extra_hours: "0", override_daily_rate_inr: "" }]);
      toast.success(`Posted ${formatINR(res.total_inr)} Site Labor Journal to Zoho`);
      await loadSiteLabor(month);
      if (onMutated) await onMutated();
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed posting site labor");
      setError(msg);
      toast.error(msg);
    } finally {
      setPostingManual(false);
    }
  }

  async function handleVoidAllocation(allocationId) {
    setVoidingId(allocationId);
    setError("");
    try {
      await apiFetch(`/api/munim/site-labor/${encodeURIComponent(allocationId)}/void`, {
        method: "POST",
      });
      toast.success("Voided Zoho journal and unlocked attendance rows.");
      await loadSiteLabor(month);
      if (onMutated) await onMutated();
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed voiding allocation");
      setError(msg);
      toast.error(msg);
    } finally {
      setVoidingId("");
    }
  }

  async function copySlip(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast.success("Monthly FnF slip copied for WhatsApp!");
    } catch {
      toast.error("Clipboard unavailable");
    }
  }

  const nowYm = currentMonthYearIST();

  return (
    <div className="space-y-5">
      {/* Month & Lock Header */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 flex flex-wrap items-center justify-between gap-3 shadow-sm">
        <div>
          <div className="text-sm font-bold text-tfc-oxblood">
            Site Labor &amp; Monthly Salary Sheet
          </div>
          <div className="text-xs text-stone-500">
            Allocate salaried worker days at customer sites to order cost.
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="month"
            value={month}
            onChange={(e) => setMonth(e.target.value)}
            className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm font-semibold bg-white tabular-nums"
          />
          <button
            type="button"
            disabled={togglingLock || loading}
            onClick={handleToggleLock}
            className={`min-h-[44px] px-4 rounded-lg text-xs font-bold flex items-center gap-1.5 disabled:opacity-60 ${
              isLocked
                ? "bg-tfc-oxblood text-tfc-linen"
                : "bg-stone-100 border border-stone-300 text-stone-800"
            }`}
          >
            {togglingLock ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : isLocked ? (
              <Unlock className="w-4 h-4" />
            ) : (
              <Lock className="w-4 h-4" />
            )}
            <span>
              {togglingLock
                ? "Updating..."
                : isLocked
                ? "Unlock Month"
                : "Lock Month"}
            </span>
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-800">
          {error}
        </div>
      )}

      {/* Unposted Tagged Site Groups -> 1-Click COGS Post */}
      {unpostedGroups.length > 0 && (
        <div className="bg-white rounded-lg border border-tfc-blush-border p-4 space-y-2.5 shadow-sm">
          <div>
            <div className="text-sm font-bold text-tfc-oxblood tabular-nums">
              Ready to Post from Attendance Register ({unpostedGroups.length})
            </div>
            <p className="text-[11px] text-stone-500">
              Zoho journal: Dr. Labor [Order] / Cr. Salaries Allocated (non-cash).
            </p>
          </div>
          <div className="space-y-2">
            {unpostedGroups.map((grp) => (
              <div
                key={grp.group_key}
                className="p-3 rounded-lg bg-tfc-blush/70 border border-tfc-blush-border flex flex-wrap items-center justify-between gap-2 text-xs"
              >
                <div>
                  <div className="font-bold text-stone-900">
                    {grp.person_name} → #{grp.project_code} — {grp.customer_name}
                  </div>
                  <div className="text-stone-600 tabular-nums">
                    {grp.days}d ({grp.extra_hours >= 0 ? `+${grp.extra_hours}` : grp.extra_hours}h extra) ·{" "}
                    {(grp.worked_minutes / 60).toFixed(2)} hrs @ {formatINR(grp.hourly_rate_inr)}/hr ={" "}
                    <b className="text-tfc-oxblood">{formatINR(grp.estimated_cogs_inr)}</b>
                  </div>
                </div>
                <button
                  type="button"
                  disabled={isLocked || postingGroupKey === grp.group_key}
                  onClick={() => handlePostGroup(grp)}
                  className="min-h-[42px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold disabled:opacity-50 flex items-center gap-1.5 transition"
                >
                  {postingGroupKey === grp.group_key && (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  )}
                  <span>
                    {postingGroupKey === grp.group_key ? "Posting..." : "Post Zoho COGS"}
                  </span>
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Attendance -> Site Tagging Section */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-3 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-sm font-bold text-stone-900 tabular-nums">
            Tag Register Days to Customer Site ({taggableAttendance.length})
          </div>
          <select
            value={tagWorkerId}
            onChange={(e) => setTagWorkerId(e.target.value)}
            className="min-h-[42px] px-3 rounded-lg border border-stone-300 text-xs bg-white"
          >
            <option value="">All Workers</option>
            {salariedPeople.map((w) => (
              <option key={w.id} value={w.id}>
                {w.hindi_name ? `${w.full_name} (${w.hindi_name})` : w.full_name}
              </option>
            ))}
          </select>
        </div>

        <div className="max-h-56 overflow-y-auto divide-y divide-stone-100 border border-stone-200 rounded-lg">
          {taggableAttendance.length === 0 ? (
            <div className="p-3 text-xs text-stone-500">
              No present attendance days recorded for {month} yet.
            </div>
          ) : (
            taggableAttendance.map((r) => {
              const sObj = summaryByPid[r.person_id];
              const wName = sObj?.hindi_name
                ? `${sObj.full_name} (${sObj.hindi_name})`
                : sObj?.full_name || "Worker";
              const splits = Array.isArray(r.location_splits) ? r.location_splits : [];
              const hasSplit = splits.length > 0;
              const checked = selectedAttIds.includes(r.id);
              return (
                <label
                  key={r.id}
                  className="px-3 py-2 flex items-center justify-between gap-2 text-xs hover:bg-stone-50 cursor-pointer"
                >
                  <span className="flex items-center gap-2 tabular-nums">
                    <input
                      type="checkbox"
                      disabled={isLocked || Boolean(r.attributed_allocation_id) || hasSplit}
                      checked={checked}
                      onChange={(e) =>
                        setSelectedAttIds((prev) =>
                          e.target.checked
                            ? [...prev, r.id]
                            : prev.filter((id) => id !== r.id)
                        )
                      }
                      className="w-4 h-4 accent-tfc-oxblood"
                    />
                    <b>{r.work_date}</b>
                    <span>{wName}</span>
                    <span className="text-stone-500">
                      ({((r.worked_minutes || 0) / 60).toFixed(1)}h)
                    </span>
                  </span>
                  {hasSplit ? (
                    <span
                      className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-100 text-amber-950 inline-flex items-center gap-1 tabular-nums"
                      title="Log each customer-site leg using Manual Site Labor Entry below"
                    >
                      <Split className="w-3 h-3 shrink-0" />
                      <span>
                        Split:{" "}
                        {splits.map((s) => `${s.site_location} ${s.hours}h`).join(" · ")} (Manual Entry)
                      </span>
                    </span>
                  ) : (
                    <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-stone-100 text-stone-700 inline-flex items-center gap-1">
                      {r.attributed_allocation_id ? (
                        <>
                          <Lock className="w-3 h-3 shrink-0" />
                          <span>{r.site_location}</span>
                        </>
                      ) : r.site_project_id ||
                        (r.site_location && r.site_location.toLowerCase() !== "factory") ? (
                        <>
                          <MapPin className="w-3 h-3 shrink-0" />
                          <span>{r.site_location}</span>
                        </>
                      ) : (
                        <span>Factory</span>
                      )}
                    </span>
                  )}
                </label>
              );
            })
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={tagProjectId}
            onChange={(e) => setTagProjectId(e.target.value)}
            className="flex-1 min-w-[200px] min-h-[44px] px-3 rounded-lg border border-stone-300 text-xs bg-white"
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
            disabled={isLocked || tagging || !selectedAttIds.length}
            onClick={handleTagDays}
            className="min-h-[44px] px-4 rounded-lg bg-stone-900 text-white text-xs font-bold disabled:opacity-50 flex items-center gap-1.5 tabular-nums"
          >
            {tagging && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            <span>
              {tagging ? "Tagging..." : `Apply to ${selectedAttIds.length} Checked Day(s)`}
            </span>
          </button>
        </div>
      </div>

      {/* Quick Manual Crew Site Log */}
      <form
        onSubmit={handlePostManualCrew}
        className="bg-white rounded-lg border border-stone-200 p-4 space-y-3 shadow-sm"
      >
        <div>
          <div className="text-sm font-bold text-stone-900">
            Manual Site Labor Entry (Multi-Day or Custom)
          </div>
          <p className="text-[11px] text-stone-500">
            Zoho journal: Dr. Labor [Order] / Cr. Salaries Allocated (non-cash).
          </p>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
          <select
            value={manualProjectId}
            onChange={(e) => setManualProjectId(e.target.value)}
            className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-xs bg-white"
            required
          >
            <option value="">Select Customer Order *</option>
            {orders.map((o) => (
              <option key={o.id} value={o.id}>
                #{o.project_code} — {o.customer_name}
              </option>
            ))}
          </select>
          <input
            type="date"
            value={manualDate}
            onChange={(e) => setManualDate(e.target.value)}
            className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-xs tabular-nums"
          />
          <input
            type="text"
            value={manualNotes}
            onChange={(e) => setManualNotes(e.target.value)}
            placeholder="Site note (e.g. Jaipur wardrobe fitout)"
            className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-xs"
          />
        </div>

        <div className="space-y-2">
          {crewLines.map((ln, idx) => {
            const pRow = salariedPeople.find((p) => p.id === ln.person_id);
            const sumRow = summaryByPid[ln.person_id];
            const sal = Number(pRow?.monthly_salary_inr || 0);
            const ratePerHr = ln.override_daily_rate_inr
              ? Number(ln.override_daily_rate_inr) / 8
              : sal / 240;
            const hrs = Math.max(Number(ln.days || 0) * 8 + Number(ln.extra_hours || 0), 0);
            const previewAmt = Math.round(hrs * ratePerHr * 100) / 100;
            const projDays = Number(sumRow?.attributed_site_days || 0) + Number(ln.days || 0);

            return (
              <div
                key={idx}
                className="p-2.5 rounded-lg bg-stone-50 border border-stone-200 grid grid-cols-2 sm:grid-cols-6 gap-2 items-center text-xs"
              >
                <select
                  value={ln.person_id}
                  onChange={(e) =>
                    setCrewLines((prev) =>
                      prev.map((row, j) => (j === idx ? { ...row, person_id: e.target.value } : row))
                    )
                  }
                  className="min-h-[42px] px-2 rounded-lg border border-stone-300 bg-white col-span-2"
                >
                  <option value="">Select Salaried Worker</option>
                  {salariedPeople.map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.full_name} ({w.monthly_salary_inr ? `${formatINR(w.monthly_salary_inr)}/mo` : "₹0 set"})
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  step="0.5"
                  min="0"
                  value={ln.days}
                  onChange={(e) =>
                    setCrewLines((prev) =>
                      prev.map((row, j) => (j === idx ? { ...row, days: e.target.value } : row))
                    )
                  }
                  placeholder="Days"
                  className="min-h-[42px] px-2 rounded-lg border border-stone-300 bg-white tabular-nums"
                />
                <input
                  type="number"
                  step="0.5"
                  value={ln.extra_hours}
                  onChange={(e) =>
                    setCrewLines((prev) =>
                      prev.map((row, j) => (j === idx ? { ...row, extra_hours: e.target.value } : row))
                    )
                  }
                  placeholder="Extra Hrs (+/-)"
                  className="min-h-[42px] px-2 rounded-lg border border-stone-300 bg-white tabular-nums"
                />
                <input
                  type="number"
                  min="1"
                  value={ln.override_daily_rate_inr}
                  onChange={(e) =>
                    setCrewLines((prev) =>
                      prev.map((row, j) =>
                        j === idx ? { ...row, override_daily_rate_inr: e.target.value } : row
                      )
                    )
                  }
                  placeholder="Opt. ₹/day"
                  className="min-h-[42px] px-2 rounded-lg border border-stone-300 bg-white tabular-nums"
                />
                <div className="flex items-center justify-between gap-1 font-bold text-stone-900 tabular-nums">
                  <span>
                    {formatINR(previewAmt)}
                    {ln.person_id && projDays > 30 && (
                      <span className="inline-flex items-center gap-1 text-[10px] text-amber-800">
                        <AlertTriangle className="w-3 h-3 shrink-0" />
                        <span>{projDays}d &gt; 30d</span>
                      </span>
                    )}
                  </span>
                  {crewLines.length > 1 && (
                    <button
                      type="button"
                      onClick={() => setCrewLines((prev) => prev.filter((_, j) => j !== idx))}
                      className="p-2 text-rose-600"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            onClick={() =>
              setCrewLines((prev) => [
                ...prev,
                { person_id: "", days: "1", extra_hours: "0", override_daily_rate_inr: "" },
              ])
            }
            className="min-h-[42px] px-3 rounded-lg border border-stone-300 text-xs font-bold flex items-center gap-1"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Add Crew Member</span>
          </button>
          <button
            type="submit"
            disabled={postingManual}
            className="min-h-[44px] px-5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold disabled:opacity-50 flex items-center gap-1.5 transition"
          >
            {postingManual && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            <span>{postingManual ? "Posting..." : "Post Manual Crew COGS to Zoho"}</span>
          </button>
        </div>
      </form>

      {/* Monthly Wage Estimate vs Site COGS vs Factory Overhead (Read-Only Sheet) */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-2.5 shadow-sm">
        <div className="text-sm font-bold text-stone-900">
          Monthly Wage Estimate &amp; Site vs Factory Split ({month})
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="text-[11px] uppercase text-stone-500 border-b border-stone-200">
              <tr>
                <th className="py-2 pr-2">Worker</th>
                <th className="py-2 px-2">Salary (Rate/hr)</th>
                <th className="py-2 px-2">Days / Extra</th>
                <th className="py-2 px-2">Est. Wage</th>
                <th className="py-2 px-2">Site COGS</th>
                <th className="py-2 px-2">Factory Overhead</th>
                <th className="py-2 pl-2 text-right">FnF Slip</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-100 tabular-nums">
              {summaryRows.map((s) => (
                <tr key={s.person_id}>
                  <td className="py-2 pr-2 font-bold text-stone-900">
                    {s.hindi_name ? `${s.full_name} (${s.hindi_name})` : s.full_name}
                  </td>
                  <td className="py-2 px-2">
                    {formatINR(s.monthly_salary_inr)} ({formatINR(s.hourly_rate_inr)}/h)
                  </td>
                  <td className="py-2 px-2">
                    {s.days_present + s.paid_holidays}d ({s.extra_hours_label})
                  </td>
                  <td className="py-2 px-2 font-bold">{formatINR(s.estimated_earned_wage_inr)}</td>
                  <td className="py-2 px-2 text-tfc-oxblood font-bold">
                    {formatINR(s.attributed_site_cogs_inr)} ({s.attributed_site_days}d)
                  </td>
                  <td className="py-2 px-2 text-stone-700 font-semibold">
                    {formatINR(s.remaining_factory_overhead_inr)}
                  </td>
                  <td className="py-2 pl-2 text-right">
                    <button
                      type="button"
                      onClick={() => copySlip(s.whatsapp_fnf_text)}
                      className="min-h-[36px] px-2.5 rounded-lg border border-stone-200 bg-stone-50 text-stone-700 font-semibold inline-flex items-center gap-1"
                    >
                      <ClipboardCopy className="w-3.5 h-3.5" />
                      <span>FnF</span>
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Posted Site Labor Journals History */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-2.5 shadow-sm">
        <div className="text-sm font-bold text-stone-900 tabular-nums">
          Posted Site Labor Journals ({allocations.length})
        </div>
        <div className="space-y-2">
          {allocations.map((a) => {
            const canVoid =
              !a.is_undone &&
              !isLocked &&
              String(a.allocation_date || "").slice(0, 7) === nowYm;
            return (
              <div
                key={a.id}
                className={`p-3 rounded-lg border flex flex-wrap items-center justify-between gap-2 text-xs ${
                  a.is_undone
                    ? "border-stone-200 bg-stone-50 opacity-60"
                    : "border-stone-200 bg-white"
                }`}
              >
                <div>
                  <div className="font-bold text-stone-900">
                    {a.person_name} → #{a.project_code} — {a.customer_name}{" "}
                    {a.is_undone && (
                      <span className="px-2 py-0.5 rounded bg-rose-100 text-rose-800 text-[10px]">
                        VOIDED
                      </span>
                    )}
                  </div>
                  <div className="text-stone-500 tabular-nums">
                    {formatDate(a.allocation_date)} · {a.days}d ({a.extra_hours >= 0 ? `+${a.extra_hours}` : a.extra_hours}h) ·{" "}
                    {formatRateSource(a.rate_source)} · Zoho: {formatZohoSyncStatus(a.zoho_sync_status)}
                  </div>
                </div>
                <div className="flex items-center gap-3 tabular-nums">
                  <span className="font-bold text-stone-900">
                    {formatINR(a.total_inr)}
                  </span>
                  {canVoid && (
                      <button
                        type="button"
                        disabled={voidingId === a.id}
                        onClick={() => handleVoidAllocation(a.id)}
                        className="min-h-[38px] px-3 rounded-lg border border-rose-200 bg-rose-50 text-rose-700 font-bold flex items-center gap-1 disabled:opacity-60"
                      >
                        {voidingId === a.id ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <RotateCcw className="w-3.5 h-3.5" />
                        )}
                        <span>{voidingId === a.id ? "Voiding..." : "Void"}</span>
                      </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
