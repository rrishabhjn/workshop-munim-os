import { Truck } from "lucide-react";
import { formatINR } from "../../lib/format";
import Field from "../ui/Field";
import { SPLIT_PRESETS } from "./inventoryPricing";

export default function LoadSplitFreightSection({
  loadModal,
  setLoadModal,
  accounts,
  pricingPreview,
}) {
  if (!loadModal || loadModal.settlement_mode === "rate_pending") return null;

  const isOpening = loadModal.settlement_mode === "opening_balance";
  const curMode = loadModal.split_mode || "100";
  const totals = pricingPreview?.totals || {};
  const frtAmt = Number(loadModal.external_freight_inr || 0);

  function selectSplitPreset(presetId, pct) {
    setLoadModal((prev) => {
      const activatingSplit = presetId !== "100";
      const nextLines = activatingSplit
        ? prev.lines.map((ln) =>
            !ln.gst_touched && Number(ln.gst_pct || 0) === 0 ? { ...ln, gst_pct: "18" } : ln
          )
        : prev.lines;
      return {
        ...prev,
        split_mode: presetId,
        bill_split_pct: pct != null ? pct : prev.bill_split_pct || 50,
        cash_addon_inr: presetId === "cash_inr" ? prev.cash_addon_inr : "",
        split_from_vendor_default: false,
        lines: nextLines,
      };
    });
  }

  return (
    <div className="rounded-lg border border-stone-200 bg-stone-50/70 p-3 space-y-3 text-xs">
      <div className="space-y-1.5">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <span className="font-bold text-stone-800">
            Bill / Cash Split{" "}
            <span className="font-normal text-stone-500">(Bill % / Cash % on pre-GST)</span>
          </span>
          {loadModal.split_from_vendor_default && (
            <span className="px-2 py-0.5 rounded-full bg-amber-100 border border-amber-200 text-amber-900 text-[10px] font-semibold">
              Vendor default applied
            </span>
          )}
        </div>
        <div className="grid grid-cols-3 sm:grid-cols-6 gap-1.5">
          {SPLIT_PRESETS.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => selectSplitPreset(p.id, p.pct)}
              className={`min-h-[38px] px-2 rounded-lg border font-bold text-[11px] ${
                curMode === p.id
                  ? "bg-tfc-oxblood text-tfc-linen border-tfc-oxblood"
                  : "bg-white text-stone-700 border-stone-200 hover:bg-stone-100"
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>

        {curMode === "custom" && (
          <div className="grid grid-cols-2 gap-2 pt-1">
            <Field label="Bill % (1–99)" required>
              <input
                type="number"
                min="1"
                max="99"
                step="1"
                value={loadModal.bill_split_pct}
                onChange={(e) =>
                  setLoadModal((prev) => ({
                    ...prev,
                    bill_split_pct: e.target.value,
                    split_from_vendor_default: false,
                  }))
                }
                className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 bg-white font-bold tabular-nums"
              />
            </Field>
            <div className="flex items-end pb-2 text-[11px] text-stone-600 font-semibold">
              Cash %:{" "}
              {Math.max(0, 100 - Math.min(100, Math.max(1, Number(loadModal.bill_split_pct || 100))))}%
            </div>
          </div>
        )}

        {curMode === "cash_inr" && (
          <Field label="Exact Cash Add-On (₹)" hint="Spread proportionally across lines" required>
            <input
              type="number"
              min="0"
              step="any"
              value={loadModal.cash_addon_inr}
              onChange={(e) =>
                setLoadModal((prev) => ({
                  ...prev,
                  cash_addon_inr: e.target.value,
                  split_from_vendor_default: false,
                }))
              }
              placeholder="e.g. 10000"
              className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 bg-white font-bold tabular-nums"
            />
          </Field>
        )}
      </div>

      <div className="border-t border-stone-200 pt-2.5 space-y-2">
        <div className="font-bold text-stone-800 flex items-center gap-1.5">
          <Truck className="w-3.5 h-3.5 text-stone-600" />
          <span>External Freight / Bhada (optional)</span>
        </div>
        <div className={`grid grid-cols-1 gap-2 ${isOpening || frtAmt <= 0 ? "sm:grid-cols-2" : "sm:grid-cols-3"}`}>
          <Field label="Freight Amount (₹)">
            <input
              type="number"
              min="0"
              step="any"
              value={loadModal.external_freight_inr}
              onChange={(e) =>
                setLoadModal((prev) => ({ ...prev, external_freight_inr: e.target.value }))
              }
              placeholder="0 if none"
              className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 bg-white font-bold tabular-nums"
            />
          </Field>

          {!isOpening && frtAmt > 0 && (
            <>
              <Field label="Freight Entry Mode">
                <select
                  value={loadModal.freight_mode || "paid_now"}
                  onChange={(e) =>
                    setLoadModal((prev) => ({ ...prev, freight_mode: e.target.value }))
                  }
                  className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold"
                >
                  <option value="paid_now">Paid Now (new expense)</option>
                  <option value="already_logged">Already Logged (reclass)</option>
                </select>
              </Field>
              {(loadModal.freight_mode || "paid_now") === "paid_now" && (
                <Field label="Freight Paid From" required>
                  <select
                    value={loadModal.freight_payment_account_id || ""}
                    onChange={(e) =>
                      setLoadModal((prev) => ({
                        ...prev,
                        freight_payment_account_id: e.target.value,
                      }))
                    }
                    className="w-full min-h-[40px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold"
                  >
                    <option value="">Select Account...</option>
                    {accounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.display_name}
                      </option>
                    ))}
                  </select>
                </Field>
              )}
            </>
          )}
        </div>
      </div>

      {(totals.has_split || totals.has_freight || totals.gst_total_inr > 0) && (
        <div className="rounded-lg bg-white border border-stone-200 px-3 py-2 text-[11px] flex flex-wrap items-center justify-between gap-2 tabular-nums">
          <span className="text-stone-600">
            Bill <b>{formatINR(totals.billed_total_inr || 0)}</b>
            {totals.cash_addon_total_inr > 0 && (
              <>
                {" "}
                + Cash <b>{formatINR(totals.cash_addon_total_inr)}</b>
              </>
            )}
            {totals.external_freight_total_inr > 0 && (
              <>
                {" "}
                + Freight <b>{formatINR(totals.external_freight_total_inr)}</b>
              </>
            )}
          </span>
          <span className="font-bold text-tfc-oxblood">
            Landed Total: {formatINR(totals.final_landed_total_inr || 0)}
          </span>
        </div>
      )}
    </div>
  );
}
