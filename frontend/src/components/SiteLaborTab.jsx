import { useEffect, useMemo, useState } from "react";
import { ClipboardList, Loader2, Lock, MapPin, Unlock, Wallet } from "lucide-react";
import { apiFetch, parseErrorMessage } from "../lib/api";
import { formatINR } from "../lib/format";
import { toast } from "../lib/toast";
import SiteLaborAssignTab from "./munim/SiteLaborAssignTab";
import SiteLaborManualHistoryTab from "./munim/SiteLaborManualHistoryTab";
import SiteLaborPayrollTab from "./munim/SiteLaborPayrollTab";
import SubNavTabs from "./ui/SubNavTabs";

function currentMonthYearIST() {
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

export default function SiteLaborTab({ people, onMutated }) {
  const [subView, setSubView] = useState("assign");
  const [month, setMonth] = useState(currentMonthYearIST);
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
  const [relinkingLabel, setRelinkingLabel] = useState("");

  // Quick Manual Crew Log State
  const [manualProjectId, setManualProjectId] = useState("");
  const [manualDate, setManualDate] = useState(currentDateIST);
  const [manualNotes, setManualNotes] = useState("");
  const [crewLines, setCrewLines] = useState([
    { person_id: "", days: "1", extra_hours: "0", override_daily_rate_inr: "" },
  ]);
  const [postingManual, setPostingManual] = useState(false);
  const [voidingId, setVoidingId] = useState("");
  const [confirmVoidId, setConfirmVoidId] = useState("");

  async function loadSiteLabor(ym = month) {
    setLoading(true);
    setError("");
    try {
      const res = await apiFetch(
        `/api/munim/site-labor?month=${encodeURIComponent(ym)}`
      );
      setData(res);
      setSelectedAttIds([]);
      setConfirmVoidId("");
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
  const summaryRows = useMemo(() => data?.workers_summary || [], [data]);
  const payrollRows = useMemo(
    () => data?.payroll_rows || summaryRows,
    [data, summaryRows]
  );
  const attendanceRows = useMemo(() => data?.attendance_rows || [], [data]);
  const unpostedGroups = data?.unposted_site_groups || [];
  const unlinkedCustomSites = data?.unlinked_custom_sites || [];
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

  async function handleRelinkCustomSite({ raw_label, target_project_id, new_site_name }) {
    if (!raw_label) return;
    setRelinkingLabel(raw_label);
    setError("");
    try {
      const res = await apiFetch("/api/munim/site-labor/relink-custom-site", {
        method: "POST",
        body: JSON.stringify({
          raw_label,
          target_project_id: target_project_id || null,
          new_site_name: new_site_name || null,
          month,
        }),
      });
      toast.success(
        `Relinked ${res.updated_count} row(s) from "${raw_label}" to ${
          res.customer_name || res.project_code || "Customer Order"
        }`
      );
      await loadSiteLabor(month);
      if (onMutated) onMutated();
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed relinking custom site");
      setError(msg);
      toast.error(msg);
    } finally {
      setRelinkingLabel("");
    }
  }

  async function handlePostGroup(grp) {
    if (!grp.monthly_salary_inr || grp.monthly_salary_inr <= 0) {
      const msg = `${grp.person_name} has ₹0 monthly salary. Set it in Directory or use Manual & History.`;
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
    <div className="space-y-4">
      {/* Month & Lock Header */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 flex flex-wrap items-center justify-between gap-3 shadow-sm">
        <div>
          <div className="text-sm font-bold text-tfc-oxblood">
            Site Labor &amp; Monthly Payroll
          </div>
          <div className="text-xs text-stone-500">
            Assign labor to orders, post Zoho COGS, and track month-wise advances &amp; net payable.
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="month"
            aria-label="Payroll and site labor month"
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

      <SubNavTabs
        layout="grid-3"
        ariaLabel="Site Labor views"
        activeId={subView}
        onChange={setSubView}
        tabs={[
          {
            id: "assign",
            label:
              unpostedGroups.length > 0
                ? `Assign & Post (${unpostedGroups.length})`
                : "Assign & Post",
            icon: MapPin,
          },
          {
            id: "payroll",
            label: `Salary & Advances (${payrollRows.length})`,
            icon: Wallet,
          },
          {
            id: "manual",
            label: `Manual & History (${allocations.length})`,
            icon: ClipboardList,
          },
        ]}
      />

      {subView !== "assign" && unpostedGroups.length > 0 && (
        <div className="rounded-lg border border-tfc-blush-border bg-tfc-blush/70 px-3.5 py-2.5 flex items-center justify-between gap-2 flex-wrap text-xs">
          <span className="font-semibold text-tfc-oxblood tabular-nums">
            {unpostedGroups.length} tagged site group(s) ready to post to Zoho COGS
          </span>
          <button
            type="button"
            onClick={() => setSubView("assign")}
            className="min-h-[36px] px-3 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold transition"
          >
            Review &amp; Post
          </button>
        </div>
      )}

      {subView === "assign" && (
        <SiteLaborAssignTab
          month={month}
          isLocked={isLocked}
          unpostedGroups={unpostedGroups}
          unlinkedCustomSites={unlinkedCustomSites}
          relinkingLabel={relinkingLabel}
          handleRelinkCustomSite={handleRelinkCustomSite}
          postingGroupKey={postingGroupKey}
          handlePostGroup={handlePostGroup}
          orders={orders}
          salariedPeople={salariedPeople}
          summaryByPid={summaryByPid}
          tagWorkerId={tagWorkerId}
          setTagWorkerId={setTagWorkerId}
          taggableAttendance={taggableAttendance}
          selectedAttIds={selectedAttIds}
          setSelectedAttIds={setSelectedAttIds}
          tagProjectId={tagProjectId}
          setTagProjectId={setTagProjectId}
          tagging={tagging}
          handleTagDays={handleTagDays}
        />
      )}

      {subView === "payroll" && (
        <SiteLaborPayrollTab
          month={month}
          payrollRows={payrollRows}
          payrollTotals={data?.payroll_totals || null}
          advancesMeta={data?.advances_meta || null}
          copySlip={copySlip}
        />
      )}

      {subView === "manual" && (
        <SiteLaborManualHistoryTab
          orders={orders}
          salariedPeople={salariedPeople}
          summaryByPid={summaryByPid}
          manualProjectId={manualProjectId}
          setManualProjectId={setManualProjectId}
          manualDate={manualDate}
          setManualDate={setManualDate}
          manualNotes={manualNotes}
          setManualNotes={setManualNotes}
          crewLines={crewLines}
          setCrewLines={setCrewLines}
          postingManual={postingManual}
          handlePostManualCrew={handlePostManualCrew}
          allocations={allocations}
          isLocked={isLocked}
          nowYm={nowYm}
          voidingId={voidingId}
          confirmVoidId={confirmVoidId}
          setConfirmVoidId={setConfirmVoidId}
          handleVoidAllocation={handleVoidAllocation}
        />
      )}
    </div>
  );
}
