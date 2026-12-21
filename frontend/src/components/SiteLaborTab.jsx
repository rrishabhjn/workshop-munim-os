import { useEffect, useMemo, useState } from "react";
import { ClipboardList, Loader2, Lock, Unlock, Users } from "lucide-react";
import { apiFetch, parseErrorMessage } from "../lib/api";
import { formatINR } from "../lib/format";
import { toast } from "../lib/toast";
import SiteLaborManualHistoryTab from "./munim/SiteLaborManualHistoryTab";
import SiteLaborWorkersTab from "./munim/SiteLaborWorkersTab";
import WorkerLaborDrawer from "./munim/WorkerLaborDrawer";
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
  const [subView, setSubView] = useState("workers");
  const [month, setMonth] = useState(currentMonthYearIST);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [togglingLock, setTogglingLock] = useState(false);

  // Worker Detail Drawer & Site Tagging State
  const [selectedWorkerId, setSelectedWorkerId] = useState(null);
  const [selectedAttIds, setSelectedAttIds] = useState([]);
  const [tagProjectId, setTagProjectId] = useState("");
  const [tagging, setTagging] = useState(false);
  const [quickTagBusyId, setQuickTagBusyId] = useState("");
  const [postingGroupKey, setPostingGroupKey] = useState("");
  const [approvingPending, setApprovingPending] = useState(false);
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

  const orders = useMemo(() => data?.orders || [], [data]);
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

  const siteOptions = useMemo(
    () =>
      orders.map((o) => ({
        id: o.id,
        label: `${o.customer_name} (${o.project_code})`,
      })),
    [orders]
  );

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

  const selectedWorkerIndex = useMemo(
    () => payrollRows.findIndex((r) => r.person_id === selectedWorkerId),
    [payrollRows, selectedWorkerId]
  );
  const selectedWorker =
    selectedWorkerIndex >= 0 ? payrollRows[selectedWorkerIndex] : null;

  function openWorkerDrawer(pid) {
    setSelectedAttIds([]);
    setSelectedWorkerId(pid);
  }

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

  async function handleQuickTagDay(attId, nextProjectId) {
    if (!attId) return;
    setQuickTagBusyId(attId);
    setError("");
    try {
      await apiFetch("/api/munim/site-labor/tag-days", {
        method: "POST",
        body: JSON.stringify({
          attendance_ids: [attId],
          site_project_id: nextProjectId || null,
        }),
      });
      toast.success(nextProjectId ? "Updated day site" : "Reset day to Factory");
      await loadSiteLabor(month);
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed updating day site");
      setError(msg);
      toast.error(msg);
    } finally {
      setQuickTagBusyId("");
    }
  }

  async function handleSaveAttendanceCell(payload) {
    setError("");
    try {
      await apiFetch("/api/attendance/cell", {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      toast.success(`Saved ${payload.work_date}`);
      await loadSiteLabor(month);
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed saving attendance day");
      setError(msg);
      toast.error(msg);
      throw err;
    }
  }

  async function handleSetWorkerSalary(personId, monthlySalaryInr) {
    setError("");
    try {
      await apiFetch(`/api/munim/people/${encodeURIComponent(personId)}`, {
        method: "PATCH",
        body: JSON.stringify({ monthly_salary_inr: monthlySalaryInr }),
      });
      toast.success(`Saved monthly salary ${formatINR(monthlySalaryInr)}`);
      await loadSiteLabor(month);
      if (onMutated) await onMutated();
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed saving salary");
      setError(msg);
      toast.error(msg);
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
      const msg = `${grp.person_name} has ₹0 monthly salary. Set it first.`;
      setError(msg);
      toast.error(msg);
      return;
    }
    setPostingGroupKey(grp.group_key);
    setError("");
    try {
      const dates = grp.dates || [];
      await apiFetch("/api/munim/site-labor/post", {
        method: "POST",
        body: JSON.stringify({
          project_id: grp.project_id,
          allocation_date: dates[dates.length - 1] || currentDateIST(),
          notes: dates.length
            ? `Attendance ${grp.days}d (${dates[0]}..${dates[dates.length - 1]})`
            : `Attendance ${grp.days}d`,
          lines: [
            {
              person_id: grp.person_id,
              person_name: grp.person_name,
              attendance_row_ids: grp.attendance_row_ids?.length ? grp.attendance_row_ids : null,
              split_attendance_row_ids: grp.split_attendance_row_ids?.length
                ? grp.split_attendance_row_ids
                : null,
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

  async function handleApproveWorkerPending(personId) {
    setApprovingPending(true);
    setError("");
    try {
      const res = await apiFetch("/api/munim/site-labor/post-worker-pending", {
        method: "POST",
        body: JSON.stringify({ person_id: personId, month }),
      });
      toast.success(
        `Approved & posted ${res.posted_count} site journal(s) (${formatINR(res.total_inr)})`
      );
      await loadSiteLabor(month);
      if (onMutated) await onMutated();
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed posting pending worker COGS");
      setError(msg);
      toast.error(msg);
    } finally {
      setApprovingPending(false);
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
            Review each worker&apos;s sites, salary, paid &amp; net due, and approve Zoho COGS in one place.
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
        layout="grid-2"
        ariaLabel="Site Labor views"
        activeId={subView}
        onChange={setSubView}
        tabs={[
          {
            id: "workers",
            label:
              unpostedGroups.length > 0
                ? `Workers & Site Labor (${payrollRows.length} · ${unpostedGroups.length} pending)`
                : `Workers & Site Labor (${payrollRows.length})`,
            icon: Users,
          },
          {
            id: "manual",
            label: `Manual & History (${allocations.length})`,
            icon: ClipboardList,
          },
        ]}
      />

      {subView === "workers" && (
        <SiteLaborWorkersTab
          month={month}
          isLocked={isLocked}
          payrollRows={payrollRows}
          payrollTotals={data?.payroll_totals || null}
          advancesMeta={data?.advances_meta || null}
          orders={orders}
          unlinkedCustomSites={unlinkedCustomSites}
          relinkingLabel={relinkingLabel}
          handleRelinkCustomSite={handleRelinkCustomSite}
          onSelectWorker={openWorkerDrawer}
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

      <WorkerLaborDrawer
        open={Boolean(selectedWorker)}
        onClose={() => setSelectedWorkerId(null)}
        worker={selectedWorker}
        month={month}
        nowYm={nowYm}
        isLocked={isLocked}
        orders={orders}
        siteOptions={siteOptions}
        attendanceRows={attendanceRows}
        pendingGroups={unpostedGroups}
        unlinkedCustomSites={unlinkedCustomSites}
        allocations={allocations}
        hasPrevWorker={selectedWorkerIndex > 0}
        hasNextWorker={selectedWorkerIndex >= 0 && selectedWorkerIndex < payrollRows.length - 1}
        onPrevWorker={() => {
          if (selectedWorkerIndex > 0) {
            openWorkerDrawer(payrollRows[selectedWorkerIndex - 1].person_id);
          }
        }}
        onNextWorker={() => {
          if (selectedWorkerIndex >= 0 && selectedWorkerIndex < payrollRows.length - 1) {
            openWorkerDrawer(payrollRows[selectedWorkerIndex + 1].person_id);
          }
        }}
        copySlip={copySlip}
        onApproveWorkerPending={handleApproveWorkerPending}
        approvingPending={approvingPending}
        onPostSingleGroup={handlePostGroup}
        postingGroupKey={postingGroupKey}
        onRelinkCustomSite={handleRelinkCustomSite}
        relinkingLabel={relinkingLabel}
        onVoidAllocation={handleVoidAllocation}
        voidingId={voidingId}
        onQuickTagDay={handleQuickTagDay}
        quickTagBusyId={quickTagBusyId}
        selectedAttIds={selectedAttIds}
        setSelectedAttIds={setSelectedAttIds}
        tagProjectId={tagProjectId}
        setTagProjectId={setTagProjectId}
        tagging={tagging}
        onBulkTag={handleTagDays}
        onSaveAttendanceCell={handleSaveAttendanceCell}
        onSetWorkerSalary={handleSetWorkerSalary}
      />
    </div>
  );
}
