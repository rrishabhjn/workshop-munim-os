import { AlertTriangle, Loader2, Plus, RotateCcw, Trash2 } from "lucide-react";
import { formatDate, formatINR } from "../../lib/format";
import { formatRateSource, formatZohoSyncStatus } from "../../lib/labels";
import Field from "../ui/Field";
import StatusBadge from "../ui/StatusBadge";

/**
 * Manual crew site-labor logging form and voidable posted Zoho COGS journal history.
 */
export default function SiteLaborManualHistoryTab({
  orders,
  salariedPeople,
  summaryByPid,
  manualProjectId,
  setManualProjectId,
  manualDate,
  setManualDate,
  manualNotes,
  setManualNotes,
  crewLines,
  setCrewLines,
  postingManual,
  handlePostManualCrew,
  allocations,
  isLocked,
  nowYm,
  voidingId,
  confirmVoidId,
  setConfirmVoidId,
  handleVoidAllocation,
}) {
  return (
    <div className="space-y-4">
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

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
          <Field label="Customer Order" required>
            <select
              aria-label="Customer Order"
              value={manualProjectId}
              onChange={(e) => setManualProjectId(e.target.value)}
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-xs bg-white"
              required
            >
              <option value="">Select Customer Order *</option>
              {orders.map((o) => (
                <option key={o.id} value={o.id}>
                  #{o.project_code} — {o.customer_name}
                </option>
              ))}
            </select>
          </Field>

          <Field label="Allocation Date">
            <input
              type="date"
              aria-label="Allocation Date"
              value={manualDate}
              onChange={(e) => setManualDate(e.target.value)}
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-xs tabular-nums"
            />
          </Field>

          <Field label="Site Note">
            <input
              type="text"
              aria-label="Site Note"
              value={manualNotes}
              onChange={(e) => setManualNotes(e.target.value)}
              placeholder="e.g. Jaipur wardrobe fitout"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-xs"
            />
          </Field>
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
                className="p-2.5 rounded-lg bg-stone-50 border border-stone-200 grid grid-cols-2 sm:grid-cols-6 gap-2 items-end text-xs"
              >
                <Field label="Salaried Worker" className="col-span-2">
                  <select
                    aria-label={`Salaried Worker ${idx + 1}`}
                    value={ln.person_id}
                    onChange={(e) =>
                      setCrewLines((prev) =>
                        prev.map((row, j) => (j === idx ? { ...row, person_id: e.target.value } : row))
                      )
                    }
                    className="w-full min-h-[42px] px-2 rounded-lg border border-stone-300 bg-white"
                  >
                    <option value="">Select Salaried Worker</option>
                    {salariedPeople.map((w) => (
                      <option key={w.id} value={w.id}>
                        {w.full_name} ({w.monthly_salary_inr ? `${formatINR(w.monthly_salary_inr)}/mo` : "₹0 set"})
                      </option>
                    ))}
                  </select>
                </Field>

                <Field label="Days">
                  <input
                    type="number"
                    step="0.5"
                    min="0"
                    aria-label={`Days ${idx + 1}`}
                    value={ln.days}
                    onChange={(e) =>
                      setCrewLines((prev) =>
                        prev.map((row, j) => (j === idx ? { ...row, days: e.target.value } : row))
                      )
                    }
                    placeholder="Days"
                    className="w-full min-h-[42px] px-2 rounded-lg border border-stone-300 bg-white tabular-nums"
                  />
                </Field>

                <Field label="Extra Hrs">
                  <input
                    type="number"
                    step="0.5"
                    aria-label={`Extra Hours ${idx + 1}`}
                    value={ln.extra_hours}
                    onChange={(e) =>
                      setCrewLines((prev) =>
                        prev.map((row, j) => (j === idx ? { ...row, extra_hours: e.target.value } : row))
                      )
                    }
                    placeholder="Extra Hrs (+/-)"
                    className="w-full min-h-[42px] px-2 rounded-lg border border-stone-300 bg-white tabular-nums"
                  />
                </Field>

                <Field label="Override ₹/day">
                  <input
                    type="number"
                    min="1"
                    aria-label={`Override daily rate ${idx + 1}`}
                    value={ln.override_daily_rate_inr}
                    onChange={(e) =>
                      setCrewLines((prev) =>
                        prev.map((row, j) =>
                          j === idx ? { ...row, override_daily_rate_inr: e.target.value } : row
                        )
                      )
                    }
                    placeholder="Opt. ₹/day"
                    className="w-full min-h-[42px] px-2 rounded-lg border border-stone-300 bg-white tabular-nums"
                  />
                </Field>

                <div className="min-h-[42px] flex items-center justify-between gap-1 font-bold text-stone-900 tabular-nums">
                  <span>
                    {formatINR(previewAmt)}
                    {ln.person_id && projDays > 30 && (
                      <span className="inline-flex items-center gap-1 text-[10px] text-amber-800 ml-1">
                        <AlertTriangle className="w-3 h-3 shrink-0" />
                        <span>{projDays}d &gt; 30d</span>
                      </span>
                    )}
                  </span>
                  {crewLines.length > 1 && (
                    <button
                      type="button"
                      onClick={() => setCrewLines((prev) => prev.filter((_, j) => j !== idx))}
                      aria-label={`Remove crew line ${idx + 1}`}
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

      {/* Posted Site Labor Journals History */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-2.5 shadow-sm">
        <div className="text-sm font-bold text-stone-900 tabular-nums">
          Posted Site Labor Journals ({allocations.length})
        </div>
        {allocations.length === 0 ? (
          <div className="text-xs text-stone-500 py-4 text-center">
            No site labor journals posted for this month yet.
          </div>
        ) : (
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
                    <div className="font-bold text-stone-900 flex items-center gap-1.5 flex-wrap">
                      <span>
                        {a.person_name} → #{a.project_code} — {a.customer_name}
                      </span>
                      {a.is_undone && (
                        <StatusBadge tone="alert" size="xs" pill={false}>
                          VOIDED
                        </StatusBadge>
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
                    {canVoid &&
                      (confirmVoidId === a.id ? (
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={voidingId === a.id}
                            onClick={() => {
                              setConfirmVoidId("");
                              handleVoidAllocation(a.id);
                            }}
                            className="min-h-[38px] px-3 rounded-lg bg-rose-700 hover:bg-rose-800 text-white font-bold flex items-center gap-1 disabled:opacity-60 transition"
                          >
                            {voidingId === a.id ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <RotateCcw className="w-3.5 h-3.5" />
                            )}
                            <span>{voidingId === a.id ? "Voiding..." : "Confirm Void"}</span>
                          </button>
                          <button
                            type="button"
                            disabled={voidingId === a.id}
                            onClick={() => setConfirmVoidId("")}
                            className="min-h-[38px] px-2.5 rounded-lg border border-stone-300 bg-white text-stone-700 font-semibold"
                          >
                            Cancel
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          disabled={voidingId === a.id}
                          onClick={() => setConfirmVoidId(a.id)}
                          className="min-h-[38px] px-3 rounded-lg border border-rose-200 bg-rose-50 text-rose-700 font-bold flex items-center gap-1 disabled:opacity-60"
                        >
                          {voidingId === a.id ? (
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          ) : (
                            <RotateCcw className="w-3.5 h-3.5" />
                          )}
                          <span>{voidingId === a.id ? "Voiding..." : "Void"}</span>
                        </button>
                      ))}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
