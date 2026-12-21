import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronRight, Loader2, Plus, Split, Trash2, X } from "lucide-react";
import { apiFetch, parseErrorMessage } from "../../lib/api";
import { formatDate, formatINR } from "../../lib/format";
import { generateIdempotencyKey } from "../../lib/idempotency";
import { toast } from "../../lib/toast";

const BUCKET_OPTIONS = [
  { value: "subcontractor", label: "Subcontractor" },
  { value: "materials", label: "Materials" },
  { value: "transport", label: "Transport / Freight" },
  { value: "site_other", label: "Other Site Expense" },
];

function todayIST() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

export default function AssignExpenseModal({ target, orders = [], onClose, onSaved }) {
  const [allocationDate, setAllocationDate] = useState(todayIST);
  const [rows, setRows] = useState([]);
  const [remainderAction, setRemainderAction] = useState("pool");
  const [showPayouts, setShowPayouts] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const idemKeyRef = useRef("");
  const nextRowKeyRef = useRef(2);

  useEffect(() => {
    if (!target) return;
    const defBucket = target.default_bucket || "subcontractor";
    const defAmt =
      target.mode === "single_expense" && target.available_inr > 0
        ? String(target.available_inr)
        : "";
    setAllocationDate(todayIST());
    setRows([
      {
        key: 1,
        project_id: "",
        amount_inr: defAmt,
        notes: "",
        cost_bucket: defBucket,
      },
    ]);
    setRemainderAction(target.mode === "single_expense" ? "overhead" : "pool");
    setShowPayouts(false);
    setError("");
    idemKeyRef.current = generateIdempotencyKey();
    nextRowKeyRef.current = 2;
  }, [target]);

  const { activeOrders, completedOrders } = useMemo(() => {
    const act = [];
    const comp = [];
    for (const o of orders || []) {
      const st = String(o.status || "active").toLowerCase();
      const pipe = String(o.pipeline_stage || "").toLowerCase();
      if (st === "active" && pipe !== "completed" && pipe !== "lost") {
        act.push(o);
      } else if (st === "completed" || pipe === "completed") {
        comp.push(o);
      }
    }
    return { activeOrders: act, completedOrders: comp };
  }, [orders]);

  if (!target) return null;

  const isPool = target.mode === "vendor_pool";
  const available = Number(target.available_inr || 0);
  const titleName = isPool
    ? target.vendor_name || "Vendor"
    : target.party_name || "Expense";
  const payouts = Array.isArray(target.payouts) ? target.payouts : [];

  const siteTotal = rows.reduce((sum, r) => {
    const val = Number(r.amount_inr || 0);
    return sum + (r.project_id && val > 0 ? val : 0);
  }, 0);
  const roundedSiteTotal = Math.round(siteTotal * 100) / 100;
  const remaining = Math.round((available - roundedSiteTotal) * 100) / 100;
  const exceedsCap = roundedSiteTotal > available + 0.01;
  const overheadAmt =
    remainderAction === "overhead" && remaining > 0.01 ? remaining : 0;
  const commitTotal = Math.round((roundedSiteTotal + overheadAmt) * 100) / 100;
  const hasInvalidAmountRow = rows.some(
    (r) => Number(r.amount_inr || 0) > 0 && !r.project_id
  );
  const canSave = !saving && !exceedsCap && !hasInvalidAmountRow && commitTotal > 0;

  function addRow() {
    const key = nextRowKeyRef.current++;
    setRows((prev) => [
      ...prev,
      {
        key,
        project_id: "",
        amount_inr: "",
        notes: "",
        cost_bucket: target.default_bucket || "subcontractor",
      },
    ]);
  }

  function removeRow(key) {
    setRows((prev) => (prev.length > 1 ? prev.filter((r) => r.key !== key) : prev));
  }

  function updateRow(key, patch) {
    setRows((prev) => prev.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  }

  function handleSplitEqually() {
    if (!rows.length || available <= 0) return;
    const n = rows.length;
    const baseShare = Math.floor((available / n) * 100) / 100;
    let running = 0;
    setRows((prev) =>
      prev.map((r, idx) => {
        if (idx === n - 1) {
          return { ...r, amount_inr: String(Math.round((available - running) * 100) / 100) };
        }
        running = Math.round((running + baseShare) * 100) / 100;
        return { ...r, amount_inr: String(baseShare) };
      })
    );
  }

  async function handleSubmit(e) {
    e.preventDefault();
    if (!canSave) return;
    setSaving(true);
    setError("");
    const validLines = rows
      .filter((r) => r.project_id && Number(r.amount_inr || 0) > 0)
      .map((r) => ({
        project_id: r.project_id,
        amount_inr: Math.round(Number(r.amount_inr) * 100) / 100,
        cost_bucket: r.cost_bucket || target.default_bucket || "subcontractor",
        notes: r.notes.trim() || null,
      }));
    try {
      const payload = {
        mode: target.mode,
        vendor_key: target.vendor_key || null,
        vendor_id: target.vendor_id || null,
        party_name: titleName,
        zoho_source_type: isPool ? null : target.zoho_source_type || "expense",
        zoho_source_id: isPool ? null : target.zoho_source_id || null,
        source_account_name: target.source_account_name || null,
        default_cost_bucket: target.default_bucket || "subcontractor",
        allocation_date: allocationDate,
        lines: validLines,
        overhead_amount_inr: overheadAmt,
        notes: "",
        idempotency_key: idemKeyRef.current,
      };
      const res = await apiFetch("/api/munim/site-expenses/allocate", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      toast.success(res?.receipt || "Expense assigned");
      onSaved?.(res);
      onClose?.();
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed assigning expense.");
      setError(msg);
      toast.error(msg);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/45 p-0 sm:p-4"
      role="dialog"
      aria-modal="true"
      aria-label={`Assign ${titleName}`}
    >
      <div className="bg-white w-full sm:max-w-lg rounded-t-2xl sm:rounded-2xl shadow-xl border border-stone-200 max-h-[92vh] flex flex-col">
        <div className="px-4 py-3.5 border-b border-stone-200 flex items-center justify-between gap-2">
          <div className="min-w-0">
            <h3 className="text-sm font-bold text-tfc-oxblood truncate">
              Assign {titleName}
            </h3>
            <p className="text-xs text-stone-600 tabular-nums">
              Available: <b className="text-stone-900">{formatINR(available)}</b>
              {isPool ? " (Running Pool)" : " (One-Off Expense)"}
            </p>
          </div>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-lg text-stone-500 hover:bg-stone-100"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-4 overflow-y-auto space-y-3.5 flex-1">
          {isPool && payouts.length > 0 && (
            <div className="rounded-lg border border-stone-200 bg-stone-50">
              <button
                type="button"
                onClick={() => setShowPayouts((v) => !v)}
                className="w-full min-h-[40px] px-3 flex items-center justify-between text-xs font-semibold text-stone-700"
              >
                <span>View {payouts.length} payout{payouts.length === 1 ? "" : "s"} in pool</span>
                {showPayouts ? (
                  <ChevronDown className="w-4 h-4 shrink-0" />
                ) : (
                  <ChevronRight className="w-4 h-4 shrink-0" />
                )}
              </button>
              {showPayouts && (
                <div className="px-3 pb-2.5 divide-y divide-stone-200/70 text-[11px] max-h-32 overflow-y-auto">
                  {payouts.map((p, idx) => (
                    <div key={`${p.id}-${idx}`} className="py-1 flex items-center justify-between gap-2 tabular-nums">
                      <span className="text-stone-600 truncate">
                        {formatDate(p.date)} · {p.account_name || p.entry_type}
                      </span>
                      <span className="font-semibold text-stone-900">{formatINR(p.amount_inr)}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          <div className="space-y-2.5">
            {rows.map((r, idx) => (
              <div
                key={r.key}
                className="p-3 rounded-lg border border-stone-200 bg-tfc-linen/40 space-y-2"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-bold uppercase text-stone-500">
                    Site {idx + 1}
                  </span>
                  {rows.length > 1 && (
                    <button
                      type="button"
                      aria-label={`Remove site ${idx + 1}`}
                      onClick={() => removeRow(r.key)}
                      className="min-h-[36px] min-w-[36px] flex items-center justify-center rounded-md text-rose-700 hover:bg-rose-50"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  <select
                    aria-label={`Customer site ${idx + 1}`}
                    value={r.project_id}
                    onChange={(e) => updateRow(r.key, { project_id: e.target.value })}
                    className="sm:col-span-2 min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white text-xs text-stone-900"
                  >
                    <option value="">Select Customer Site...</option>
                    {activeOrders.length > 0 && (
                      <optgroup label="Active Orders">
                        {activeOrders.map((o) => (
                          <option key={o.id} value={o.id}>
                            #{o.project_code} — {o.customer_name}
                          </option>
                        ))}
                      </optgroup>
                    )}
                    {completedOrders.length > 0 && (
                      <optgroup label="Completed Orders">
                        {completedOrders.map((o) => (
                          <option key={o.id} value={o.id}>
                            #{o.project_code} — {o.customer_name}
                          </option>
                        ))}
                      </optgroup>
                    )}
                  </select>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    aria-label={`Amount INR site ${idx + 1}`}
                    placeholder="Amount ₹"
                    value={r.amount_inr}
                    onChange={(e) => updateRow(r.key, { amount_inr: e.target.value })}
                    className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white text-xs font-semibold text-stone-900 tabular-nums"
                  />
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  <input
                    type="text"
                    placeholder="Note (optional)"
                    value={r.notes}
                    onChange={(e) => updateRow(r.key, { notes: e.target.value })}
                    className="sm:col-span-2 min-h-[40px] px-2.5 rounded-lg border border-stone-300 bg-white text-xs text-stone-800"
                  />
                  <select
                    aria-label={`Cost bucket site ${idx + 1}`}
                    value={r.cost_bucket}
                    onChange={(e) => updateRow(r.key, { cost_bucket: e.target.value })}
                    className="min-h-[40px] px-2 rounded-lg border border-stone-300 bg-white text-xs text-stone-700"
                  >
                    {BUCKET_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={addRow}
                className="min-h-[40px] px-3 rounded-lg border border-stone-300 bg-white hover:bg-stone-50 text-xs font-semibold text-stone-700 inline-flex items-center gap-1"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Add Site</span>
              </button>
              <button
                type="button"
                onClick={handleSplitEqually}
                className="min-h-[40px] px-3 rounded-lg border border-stone-300 bg-white hover:bg-stone-50 text-xs font-semibold text-stone-700 inline-flex items-center gap-1"
              >
                <Split className="w-3.5 h-3.5" />
                <span>Split Equally</span>
              </button>
            </div>
            <input
              type="date"
              aria-label="Allocation date"
              value={allocationDate}
              onChange={(e) => setAllocationDate(e.target.value)}
              className="min-h-[40px] px-2.5 rounded-lg border border-stone-300 bg-white text-xs text-stone-800 tabular-nums"
            />
          </div>

          {remaining > 0.01 && (
            <div className="p-3 rounded-lg border border-amber-200 bg-amber-50/70 space-y-1.5 text-xs">
              <div className="font-bold text-amber-950 tabular-nums">
                Remaining {formatINR(remaining)}:
              </div>
              <label className="flex items-center gap-2 cursor-pointer min-h-[32px]">
                <input
                  type="radio"
                  name="remainderAction"
                  checked={remainderAction === "pool"}
                  onChange={() => setRemainderAction("pool")}
                  className="accent-tfc-oxblood"
                />
                <span>
                  {isPool
                    ? `Keep in ${titleName}'s pool for later`
                    : "Leave unassigned for later"}
                </span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer min-h-[32px]">
                <input
                  type="radio"
                  name="remainderAction"
                  checked={remainderAction === "overhead"}
                  onChange={() => setRemainderAction("overhead")}
                  className="accent-tfc-oxblood"
                />
                <span>Mark as Shop Overhead</span>
              </label>
            </div>
          )}

          {exceedsCap && (
            <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">
              Assigned total ({formatINR(roundedSiteTotal)}) exceeds available pool (
              {formatINR(available)}). For any unpaid balance owed to a vendor, log an Open Bill (AP).
            </div>
          )}
          {hasInvalidAmountRow && (
            <div className="p-2.5 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-900">
              Please select a Customer Site for every row with an amount.
            </div>
          )}
          {error && (
            <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">
              {error}
            </div>
          )}

          <div className="pt-2 border-t border-stone-200 flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="min-h-[44px] px-4 rounded-lg border border-stone-300 bg-white text-xs font-semibold text-stone-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!canSave}
              className="min-h-[44px] px-5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold inline-flex items-center gap-1.5 disabled:opacity-50 tabular-nums"
            >
              {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>
                {saving
                  ? "Posting..."
                  : `Save & Post ${formatINR(commitTotal)}`}
              </span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
