import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ClipboardCopy,
  Loader2,
  Lock,
  MapPin,
  RotateCcw,
} from "lucide-react";
import { formatDate, formatINR } from "../../lib/format";
import { formatRateSource, formatZohoSyncStatus } from "../../lib/labels";
import { toast } from "../../lib/toast";
import AttachmentButton from "../AttachmentButton";
import MediaPreviewModal from "../MediaPreviewModal";
import {
  buildLocationPayload,
  findDuplicateSplitLabels,
  formatHhmm,
  inferLocationState,
} from "../attendance/attendanceUtils";
import DrawerShell from "../ui/DrawerShell";
import StatusBadge from "../ui/StatusBadge";
import UnlinkedCustomSitesBanner from "./UnlinkedCustomSitesBanner";
import WorkerDailyLogSection from "./WorkerDailyLogSection";
import WorkerLaborModals from "./WorkerLaborModals";

function formatSignedINR(val) {
  const num = Number(val || 0);
  if (Math.abs(num) < 0.005) return formatINR(0);
  return `${num < 0 ? "-" : ""}${formatINR(Math.abs(num))}`;
}

function formatMonthShort(ym) {
  const [y, m] = String(ym || "").split("-").map(Number);
  if (!y || !m) return String(ym || "");
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC",
    month: "short",
    year: "numeric",
  }).format(new Date(Date.UTC(y, m - 1, 1)));
}

function shortDateChip(ymd) {
  const [y, m, d] = String(ymd || "").split("-").map(Number);
  if (!y || !m || !d) return String(ymd || "");
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC",
    day: "numeric",
    month: "short",
  }).format(new Date(Date.UTC(y, m - 1, d)));
}

/**
 * Slide-over monthly sheet for one worker: summary KPIs, sites & dates, COGS approval, day log, and advances.
 */
export default function WorkerLaborDrawer({
  open,
  onClose,
  worker,
  month,
  nowYm,
  isLocked,
  orders = [],
  siteOptions = [],
  attendanceRows = [],
  pendingGroups = [],
  unlinkedCustomSites = [],
  allocations = [],
  onPrevWorker,
  onNextWorker,
  hasPrevWorker = false,
  hasNextWorker = false,
  copySlip,
  onApproveWorkerPending,
  approvingPending = false,
  onPostSingleGroup,
  postingGroupKey = "",
  onRelinkCustomSite,
  relinkingLabel = "",
  onVoidAllocation,
  voidingId = "",
  onQuickTagDay,
  quickTagBusyId = "",
  selectedAttIds = [],
  setSelectedAttIds,
  tagProjectId = "",
  setTagProjectId,
  tagging = false,
  onBulkTag,
  onSaveAttendanceCell,
  onSetWorkerSalary,
}) {
  const [confirmVoidId, setConfirmVoidId] = useState("");
  const [confirmPostModal, setConfirmPostModal] = useState(null); // { mode: 'all'|'single', group? }
  const [editingDay, setEditingDay] = useState(null);
  const [savingDay, setSavingDay] = useState(false);
  const [previewMedia, setPreviewMedia] = useState(null);
  const [salaryDraft, setSalaryDraft] = useState("");
  const [savingSalary, setSavingSalary] = useState(false);

  useEffect(() => {
    setConfirmVoidId("");
    setConfirmPostModal(null);
    setEditingDay(null);
    setSalaryDraft(worker?.monthly_salary_inr ? String(worker.monthly_salary_inr) : "");
  }, [worker?.person_id, worker?.monthly_salary_inr]);

  const pid = worker?.person_id || "";
  const workerAttRows = useMemo(
    () => attendanceRows.filter((r) => r.person_id === pid),
    [attendanceRows, pid]
  );
  const workerPending = useMemo(
    () => pendingGroups.filter((g) => g.person_id === pid),
    [pendingGroups, pid]
  );
  const workerAllocations = useMemo(
    () => allocations.filter((a) => a.person_id === pid),
    [allocations, pid]
  );
  const workerUnlinked = useMemo(
    () =>
      unlinkedCustomSites.filter((u) =>
        Array.isArray(u.worker_ids) ? u.worker_ids.includes(pid) : false
      ),
    [unlinkedCustomSites, pid]
  );

  const factoryStats = useMemo(() => {
    let mins = 0;
    let count = 0;
    for (const r of workerAttRows) {
      if (r.attendance_status !== "present" && r.attendance_status !== "paid_holiday") continue;
      const splits = Array.isArray(r.location_splits) ? r.location_splits : [];
      if (splits.length > 0) {
        for (const leg of splits) {
          if (String(leg.site_location || "").toLowerCase() === "factory") {
            mins += Math.round(Number(leg.hours || 0) * 60);
            count += 0.5;
          }
        }
      } else if (!r.site_project_id && String(r.site_location || "factory").toLowerCase() === "factory") {
        mins += Number(r.worked_minutes || 0);
        count += 1;
      }
    }
    return { days: Math.round(count * 10) / 10, hours: Math.round((mins / 60) * 10) / 10 };
  }, [workerAttRows]);

  if (!open || !worker) return null;

  const salary = Number(worker.monthly_salary_inr || 0);
  const netDue = Number(worker.net_payable_inr ?? worker.estimated_earned_wage_inr ?? 0);
  const pendingTotalInr = workerPending.reduce(
    (sum, g) => sum + Number(g.estimated_cogs_inr || 0),
    0
  );
  const advEntries = Array.isArray(worker.advance_entries) ? worker.advance_entries : [];
  const workerLabel = worker.hindi_name
    ? `${worker.full_name} (${worker.hindi_name})`
    : worker.full_name;
  const showAttendanceSections =
    worker.is_attendance_tracked !== false || workerAttRows.length > 0;

  function openEditDayModal(wDate, row) {
    setEditingDay({
      person_id: pid,
      worker_name: workerLabel,
      work_date: wDate,
      status: row?.attendance_status || "present",
      start_time_local: formatHhmm(row?.start_time_local) || "09:00",
      end_time_local: formatHhmm(row?.end_time_local) || "18:00",
      lunch_minutes: row?.lunch_minutes ?? 60,
      notes: row?.notes || "",
      is_attributed: Boolean(row?.is_attributed || row?.attributed_allocation_id),
      ...inferLocationState(row, siteOptions),
    });
  }

  async function handleSubmitDayEdit(e) {
    e.preventDefault();
    if (!editingDay || isLocked || editingDay.is_attributed) return;
    if (
      editingDay.splitEnabled &&
      editingDay.status !== "absent" &&
      editingDay.status !== "paid_holiday"
    ) {
      const dups = findDuplicateSplitLabels(editingDay.location_splits || []);
      if (dups.length > 0) {
        toast.error(
          `Duplicate location in split (${dups.join(", ")}). Combine hours into one leg or pick different sites.`
        );
        return;
      }
    }
    setSavingDay(true);
    try {
      await onSaveAttendanceCell({
        person_id: editingDay.person_id,
        work_date: editingDay.work_date,
        status: editingDay.status,
        start_time_local:
          editingDay.status === "present" || editingDay.status === "incomplete"
            ? formatHhmm(editingDay.start_time_local) || null
            : null,
        end_time_local:
          editingDay.status === "present"
            ? formatHhmm(editingDay.end_time_local) || null
            : null,
        explicit_lunch_minutes:
          editingDay.status === "present" && editingDay.lunch_minutes !== ""
            ? Number(editingDay.lunch_minutes)
            : null,
        notes: editingDay.notes || null,
        ...buildLocationPayload(editingDay, editingDay.status),
      });
      setEditingDay(null);
    } finally {
      setSavingDay(false);
    }
  }

  async function handleSaveSalaryInline(e) {
    e.preventDefault();
    const num = Number(salaryDraft);
    if (!Number.isFinite(num) || num <= 0) {
      toast.error("Enter a monthly salary greater than ₹0.");
      return;
    }
    setSavingSalary(true);
    try {
      await onSetWorkerSalary(pid, num);
    } finally {
      setSavingSalary(false);
    }
  }

  async function handleConfirmPostModal() {
    if (!confirmPostModal) return;
    const target = confirmPostModal;
    if (target.mode === "all") {
      await onApproveWorkerPending(pid);
    } else if (target.group) {
      await onPostSingleGroup(target.group);
    }
    setConfirmPostModal(null);
  }

  return (
    <>
      <DrawerShell
        open={open}
        onClose={onClose}
        title={workerLabel}
        subtitle={`Monthly Labor & Payroll Sheet · ${formatMonthShort(month)}`}
        maxWidth="max-w-3xl"
        headerExtra={
          <div className="flex flex-wrap items-center gap-1.5 mt-2">
            {worker.is_attendance_tracked === false && (
              <StatusBadge tone="neutral" size="xs">
                Office Staff
              </StatusBadge>
            )}
            <button
              type="button"
              disabled={!hasPrevWorker}
              onClick={onPrevWorker}
              className="min-h-[34px] px-2 rounded-md border border-stone-200 bg-stone-50 text-xs font-semibold text-stone-700 disabled:opacity-40 inline-flex items-center gap-1"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
              <span>Prev</span>
            </button>
            <button
              type="button"
              disabled={!hasNextWorker}
              onClick={onNextWorker}
              className="min-h-[34px] px-2 rounded-md border border-stone-200 bg-stone-50 text-xs font-semibold text-stone-700 disabled:opacity-40 inline-flex items-center gap-1"
            >
              <span>Next</span>
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => copySlip(worker.whatsapp_fnf_text)}
              className="min-h-[34px] px-2.5 rounded-md border border-stone-200 bg-stone-50 hover:bg-stone-100 text-xs font-semibold text-stone-700 inline-flex items-center gap-1"
            >
              <ClipboardCopy className="w-3.5 h-3.5" />
              <span>Copy FnF Slip</span>
            </button>
          </div>
        }
        bodyClassName="p-4 overflow-y-auto flex-1 space-y-4 bg-tfc-linen/40"
      >
        {/* Financial Summary Strip */}
        <section className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 tabular-nums">
          <div className="bg-white rounded-lg border border-stone-200 p-3 shadow-sm">
            <div className="text-[11px] font-bold uppercase text-stone-500">Monthly Salary</div>
            {salary > 0 ? (
              <>
                <div className="text-base font-bold text-stone-900 mt-0.5">{formatINR(salary)}</div>
                <div className="text-[11px] text-stone-500">{formatINR(worker.hourly_rate_inr)}/hr</div>
              </>
            ) : (
              <form onSubmit={handleSaveSalaryInline} className="mt-1 flex items-center gap-1.5">
                <input
                  type="number"
                  min="1"
                  aria-label="Set monthly salary"
                  value={salaryDraft}
                  onChange={(e) => setSalaryDraft(e.target.value)}
                  placeholder="₹/mo"
                  className="w-full min-h-[36px] px-2 rounded border border-amber-300 text-xs bg-amber-50/40"
                />
                <button
                  type="submit"
                  disabled={savingSalary}
                  className="min-h-[36px] px-2.5 rounded bg-tfc-oxblood text-tfc-linen text-xs font-bold shrink-0 disabled:opacity-50"
                >
                  {savingSalary ? "..." : "Save"}
                </button>
              </form>
            )}
          </div>

          <div className="bg-white rounded-lg border border-stone-200 p-3 shadow-sm">
            <div className="text-[11px] font-bold uppercase text-stone-500">Attendance &amp; Extra</div>
            {worker.is_attendance_tracked === false ? (
              <div className="text-sm font-semibold text-stone-500 mt-1">Office (Untracked)</div>
            ) : (
              <>
                <div className="text-base font-bold text-stone-900 mt-0.5">
                  {Number(worker.days_present || 0) + Number(worker.paid_holidays || 0)}d
                  {Number(worker.absent_days || 0) > 0 && (
                    <span className="text-xs text-rose-700 ml-1.5">
                      · {worker.absent_days}A
                    </span>
                  )}
                </div>
                <div
                  className={`text-[11px] font-semibold ${
                    Number(worker.total_extra_minutes || 0) > 0
                      ? "text-emerald-700"
                      : Number(worker.total_extra_minutes || 0) < 0
                      ? "text-rose-700"
                      : "text-stone-500"
                  }`}
                >
                  Extra: {worker.extra_hours_label || "0h"}
                </div>
              </>
            )}
          </div>

          <div className="bg-white rounded-lg border border-stone-200 p-3 shadow-sm">
            <div className="text-[11px] font-bold uppercase text-stone-500">Gross Payable</div>
            <div className="text-base font-bold text-stone-900 mt-0.5">
              {formatINR(worker.gross_payable_inr ?? worker.estimated_earned_wage_inr ?? 0)}
            </div>
            <div className="text-[11px] text-stone-500">Salary − Absents + Extra</div>
          </div>

          <div className="bg-white rounded-lg border border-tfc-blush-border p-3 shadow-sm">
            <div className="text-[11px] font-bold uppercase text-tfc-terracotta">Paid (Zoho)</div>
            <div className="text-base font-bold text-tfc-oxblood mt-0.5">
              {formatINR(worker.advances_paid_inr || 0)}
            </div>
            <div className="text-[11px] text-stone-500">{advEntries.length} matched payout(s)</div>
          </div>

          <div className="bg-white rounded-lg border border-stone-200 p-3 shadow-sm">
            <div className="text-[11px] font-bold uppercase text-stone-500">Net Balance Due</div>
            <div className="flex items-center gap-1.5 mt-0.5 flex-wrap">
              <span
                className={`text-base font-bold ${
                  netDue > 0
                    ? "text-tfc-oxblood"
                    : netDue < 0
                    ? "text-amber-900"
                    : "text-emerald-700"
                }`}
              >
                {formatSignedINR(netDue)}
              </span>
              {netDue < 0 && (
                <StatusBadge tone="attention" size="xs">
                  Overpaid
                </StatusBadge>
              )}
            </div>
          </div>

          <div className="bg-white rounded-lg border border-stone-200 p-3 shadow-sm">
            <div className="text-[11px] font-bold uppercase text-stone-500">Site COGS &amp; Overhead</div>
            <div className="text-base font-bold text-stone-900 mt-0.5">
              {formatINR(worker.attributed_site_cogs_inr || 0)}
            </div>
            <div className="text-[11px] text-stone-500">
              {pendingTotalInr > 0
                ? `+${formatINR(pendingTotalInr)} pending`
                : `Factory: ${formatINR(worker.remaining_factory_overhead_inr || 0)}`}
            </div>
          </div>
        </section>

        {/* Section 1: Sites Worked This Month & COGS Approval */}
        {showAttendanceSections && (
          <section className="bg-white rounded-lg border border-stone-200 p-4 space-y-3 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <MapPin className="w-4 h-4 text-tfc-oxblood shrink-0" />
                <h3 className="text-sm font-bold text-stone-900">
                  Sites Worked This Month ({formatMonthShort(month)})
                </h3>
              </div>
              {factoryStats.days > 0 && (
                <span className="text-[11px] font-semibold text-stone-600 bg-stone-100 px-2.5 py-1 rounded-full tabular-nums">
                  Factory: {factoryStats.days}d ({factoryStats.hours}h)
                </span>
              )}
            </div>

            {Number(worker.incomplete_days || 0) > 0 && (
              <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950 flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0" />
                <span>
                  {worker.incomplete_days} incomplete day(s) missing out-time — edit them below before posting COGS.
                </span>
              </div>
            )}

            {workerUnlinked.length > 0 && (
              <UnlinkedCustomSitesBanner
                unlinkedCustomSites={workerUnlinked}
                orders={orders}
                isLocked={isLocked}
                relinkingLabel={relinkingLabel}
                handleRelinkCustomSite={onRelinkCustomSite}
                titlePrefix="Unlinked Sites for this Worker"
                subtitle="Link these free-text locations to a Customer Order so they become postable COGS."
              />
            )}

            {/* Pending Customer Sites */}
            {workerPending.length > 0 && (
              <div className="space-y-2">
                <div className="text-[11px] font-bold uppercase tracking-wide text-tfc-oxblood">
                  Pending Customer-Site COGS ({workerPending.length})
                </div>
                {workerPending.map((grp) => (
                  <div
                    key={grp.group_key}
                    className="p-3 rounded-lg bg-tfc-blush/60 border border-tfc-blush-border space-y-2 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="font-bold text-stone-900">
                          #{grp.project_code} — {grp.customer_name}
                        </div>
                        <div className="text-stone-600 tabular-nums">
                          {grp.days}d · {(grp.worked_minutes / 60).toFixed(1)} hrs @{" "}
                          {formatINR(grp.hourly_rate_inr)}/hr ={" "}
                          <b className="text-tfc-oxblood">
                            {formatINR(grp.estimated_cogs_inr)}
                          </b>
                        </div>
                      </div>
                      <button
                        type="button"
                        disabled={
                          isLocked ||
                          salary <= 0 ||
                          postingGroupKey === grp.group_key ||
                          approvingPending
                        }
                        onClick={() => setConfirmPostModal({ mode: "single", group: grp })}
                        className="min-h-[40px] px-3.5 rounded-lg bg-white border border-tfc-blush-border text-tfc-oxblood hover:bg-tfc-blush font-bold disabled:opacity-50 inline-flex items-center gap-1.5 tabular-nums"
                      >
                        {postingGroupKey === grp.group_key && (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        )}
                        <span>Post {formatINR(grp.estimated_cogs_inr)}</span>
                      </button>
                    </div>
                    {Array.isArray(grp.day_details) && grp.day_details.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 tabular-nums">
                        {grp.day_details.map((dd, i) => (
                          <span
                            key={`${grp.group_key}-d-${i}`}
                            className="px-2 py-0.5 rounded bg-white border border-tfc-blush-border text-[11px] font-medium text-stone-700"
                          >
                            {shortDateChip(dd.work_date)}
                            {dd.is_split ? ` (${dd.hours}h split)` : ` (${dd.hours}h)`}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                ))}

                <div className="pt-1 flex flex-wrap items-center justify-between gap-2">
                  {salary <= 0 ? (
                    <div className="text-xs text-amber-900 font-semibold">
                      Set {worker.full_name}&apos;s monthly salary above to enable Approve &amp; Post.
                    </div>
                  ) : (
                    <div className="text-[11px] text-stone-500">
                      Posts non-cash Zoho journal(s): Dr. Labor [Order] / Cr. Salaries Allocated.
                    </div>
                  )}
                  <button
                    type="button"
                    disabled={isLocked || salary <= 0 || approvingPending || Boolean(postingGroupKey)}
                    onClick={() => setConfirmPostModal({ mode: "all" })}
                    className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold disabled:opacity-50 inline-flex items-center gap-1.5 tabular-nums transition"
                  >
                    {approvingPending ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <CheckCircle2 className="w-4 h-4" />
                    )}
                    <span>
                      Approve &amp; Post All Pending COGS ({formatINR(pendingTotalInr)} ·{" "}
                      {workerPending.length} site{workerPending.length === 1 ? "" : "s"})
                    </span>
                  </button>
                </div>
              </div>
            )}

            {/* Posted Customer Sites */}
            {workerAllocations.length > 0 && (
              <div className="space-y-2">
                <div className="text-[11px] font-bold uppercase tracking-wide text-stone-500">
                  Posted Customer-Site COGS ({workerAllocations.length})
                </div>
                {workerAllocations.map((a) => {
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
                          : "border-emerald-200 bg-emerald-50/40"
                      }`}
                    >
                      <div>
                        <div className="font-bold text-stone-900 flex items-center gap-1.5 flex-wrap">
                          {!a.is_undone && <Lock className="w-3.5 h-3.5 text-emerald-800 shrink-0" />}
                          <span>
                            #{a.project_code} — {a.customer_name}
                          </span>
                          {a.is_undone && (
                            <StatusBadge tone="alert" size="xs" pill={false}>
                              VOIDED
                            </StatusBadge>
                          )}
                        </div>
                        <div className="text-stone-600 tabular-nums">
                          {formatDate(a.allocation_date)} · {a.days}d ({a.extra_hours >= 0 ? `+${a.extra_hours}` : a.extra_hours}h) ·{" "}
                          {formatRateSource(a.rate_source)} · Zoho:{" "}
                          {formatZohoSyncStatus(a.zoho_sync_status)}
                        </div>
                      </div>
                      <div className="flex items-center gap-2 tabular-nums">
                        <span className="font-bold text-stone-900">
                          {formatINR(a.total_inr)} {!a.is_undone ? "Posted" : ""}
                        </span>
                        {canVoid &&
                          (confirmVoidId === a.id ? (
                            <div className="inline-flex items-center gap-1.5">
                              <button
                                type="button"
                                disabled={voidingId === a.id}
                                onClick={() => {
                                  setConfirmVoidId("");
                                  onVoidAllocation(a.id);
                                }}
                                className="min-h-[36px] px-2.5 rounded-lg bg-rose-700 hover:bg-rose-800 text-white font-bold inline-flex items-center gap-1 disabled:opacity-60"
                              >
                                {voidingId === a.id ? (
                                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                ) : (
                                  <RotateCcw className="w-3.5 h-3.5" />
                                )}
                                <span>Confirm Void</span>
                              </button>
                              <button
                                type="button"
                                disabled={voidingId === a.id}
                                onClick={() => setConfirmVoidId("")}
                                className="min-h-[36px] px-2 rounded-lg border border-stone-300 bg-white text-stone-700 font-semibold"
                              >
                                Cancel
                              </button>
                            </div>
                          ) : (
                            <button
                              type="button"
                              disabled={voidingId === a.id}
                              onClick={() => setConfirmVoidId(a.id)}
                              className="min-h-[36px] px-2.5 rounded-lg border border-rose-200 bg-rose-50 text-rose-700 font-bold inline-flex items-center gap-1"
                            >
                              <RotateCcw className="w-3.5 h-3.5" />
                              <span>Void</span>
                            </button>
                          ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {workerPending.length === 0 &&
              workerAllocations.length === 0 &&
              workerUnlinked.length === 0 && (
                <div className="text-xs text-stone-500 py-2">
                  No customer-site work tagged for {worker.full_name} in {month} yet.
                </div>
              )}
          </section>
        )}

        {/* Section 2: Day-by-Day Log */}
        {showAttendanceSections && (
          <WorkerDailyLogSection
            month={month}
            workerName={worker.full_name}
            attendanceRows={workerAttRows}
            orders={orders}
            isLocked={isLocked}
            selectedAttIds={selectedAttIds}
            setSelectedAttIds={setSelectedAttIds}
            tagProjectId={tagProjectId}
            setTagProjectId={setTagProjectId}
            tagging={tagging}
            onBulkTag={onBulkTag}
            onQuickTagDay={onQuickTagDay}
            quickTagBusyId={quickTagBusyId}
            onOpenEditDay={openEditDayModal}
          />
        )}

        {/* Section 3: Paid This Month (Zoho Advances & Salaries) */}
        <section className="bg-white rounded-lg border border-stone-200 p-4 space-y-2.5 shadow-sm">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-stone-900">
              Paid This Month — Zoho Salaries &amp; Advances ({advEntries.length})
            </h3>
            <span className="text-xs font-bold text-tfc-oxblood tabular-nums">
              {formatINR(worker.advances_paid_inr || 0)}
            </span>
          </div>
          {advEntries.length === 0 ? (
            <div className="text-xs text-stone-500 py-3 text-center border border-dashed border-stone-200 rounded-lg">
              No salary or advance payouts matched for {formatMonthShort(month)}.
            </div>
          ) : (
            <div className="divide-y divide-stone-100 border border-stone-200 rounded-lg bg-white">
              {advEntries.map((adv, idx) => {
                const isCrossMonthTag =
                  adv.month_source === "tagged" &&
                  String(adv.date || "").slice(0, 7) !== month;
                return (
                  <div
                    key={`${adv.id || "adv"}-${idx}`}
                    className="px-3 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs"
                  >
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-semibold text-stone-700 tabular-nums">
                          {formatDate(adv.date)}
                        </span>
                        {isCrossMonthTag && (
                          <StatusBadge tone="info" size="xs">
                            for {formatMonthShort(adv.salary_month || month)}
                          </StatusBadge>
                        )}
                        {adv.account_name && (
                          <span className="text-stone-600 font-medium">{adv.account_name}</span>
                        )}
                        {adv.party_name && (
                          <span className="text-stone-500">• Payee: {adv.party_name}</span>
                        )}
                      </div>
                      {(adv.description || adv.category_or_offset) && (
                        <div className="text-stone-600 break-words">
                          {adv.description || adv.category_or_offset}
                        </div>
                      )}
                    </div>
                    <div className="flex items-center gap-2 shrink-0 tabular-nums">
                      <span className="font-bold text-tfc-oxblood">
                        {formatINR(adv.amount_inr)}
                      </span>
                      <AttachmentButton
                        paths={adv.attachment_paths}
                        title={`${worker.full_name} Advance`}
                        subtitle={adv.date}
                        onPreview={setPreviewMedia}
                        compact
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </DrawerShell>

      <WorkerLaborModals
        workerName={worker.full_name}
        workerPending={workerPending}
        pendingTotalInr={pendingTotalInr}
        confirmPostModal={confirmPostModal}
        onCloseConfirmPost={() => setConfirmPostModal(null)}
        onConfirmPost={handleConfirmPostModal}
        approvingPending={approvingPending}
        postingGroupKey={postingGroupKey}
        editingDay={editingDay}
        setEditingDay={setEditingDay}
        onSubmitDayEdit={handleSubmitDayEdit}
        savingDay={savingDay}
        isLocked={isLocked}
        siteOptions={siteOptions}
      />

      <MediaPreviewModal preview={previewMedia} onClose={() => setPreviewMedia(null)} />
    </>
  );
}
