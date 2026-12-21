import { useState } from "react";
import { Link2, Loader2 } from "lucide-react";

/**
 * Bulk-relink card for free-text custom site labels from Attendance to Customer Orders.
 */
export default function UnlinkedCustomSitesBanner({
  unlinkedCustomSites = [],
  orders = [],
  isLocked = false,
  relinkingLabel = "",
  handleRelinkCustomSite,
  titlePrefix = "Unlinked Custom Sites",
  subtitle = "Free-text locations from Attendance not linked to a Customer Order yet. Link them here so labor COGS can post.",
}) {
  const [relinkTargets, setRelinkTargets] = useState({});
  const [relinkNewNames, setRelinkNewNames] = useState({});

  if (!unlinkedCustomSites.length) return null;

  return (
    <div className="bg-amber-50/80 rounded-lg border border-amber-300 p-4 space-y-2.5 shadow-sm">
      <div className="flex items-center gap-2">
        <Link2 className="w-4 h-4 text-amber-800 shrink-0" />
        <div>
          <div className="text-sm font-bold text-amber-950 tabular-nums">
            {titlePrefix} ({unlinkedCustomSites.length})
          </div>
          {subtitle && (
            <p className="text-[11px] text-amber-900/80">{subtitle}</p>
          )}
        </div>
      </div>
      <div className="space-y-2">
        {unlinkedCustomSites.map((item) => {
          const sel = relinkTargets[item.raw_label] || "";
          const isNew = sel === "__new__";
          const newNameVal =
            relinkNewNames[item.raw_label] !== undefined
              ? relinkNewNames[item.raw_label]
              : item.raw_label;
          const isBusy = relinkingLabel === item.raw_label;
          const canSubmit =
            !isLocked &&
            !isBusy &&
            Boolean(sel) &&
            (!isNew || Boolean(String(newNameVal || "").trim()));
          return (
            <div
              key={item.raw_label}
              className="p-3 rounded-lg bg-white border border-amber-200 flex flex-wrap items-center justify-between gap-2 text-xs"
            >
              <div>
                <div className="font-bold text-tfc-espresso">{item.raw_label}</div>
                <div className="text-stone-600 tabular-nums">
                  {item.row_count} row(s) · {item.hours}h · {item.worker_count} worker(s)
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label={`Target order for ${item.raw_label}`}
                  disabled={isLocked || isBusy}
                  value={sel}
                  onChange={(e) => {
                    const v = e.target.value;
                    setRelinkTargets((prev) => ({ ...prev, [item.raw_label]: v }));
                  }}
                  className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white text-xs text-stone-800"
                >
                  <option value="">Select Customer Order...</option>
                  {(orders || []).map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.customer_name} ({o.project_code})
                    </option>
                  ))}
                  <option value="__new__">➕ Create New Site...</option>
                </select>
                {isNew && (
                  <input
                    type="text"
                    aria-label={`New site name for ${item.raw_label}`}
                    disabled={isLocked || isBusy}
                    value={newNameVal}
                    onChange={(e) =>
                      setRelinkNewNames((prev) => ({
                        ...prev,
                        [item.raw_label]: e.target.value,
                      }))
                    }
                    placeholder="New Customer / Site Name"
                    className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 bg-white text-xs text-stone-800"
                  />
                )}
                <button
                  type="button"
                  disabled={!canSubmit}
                  onClick={() =>
                    handleRelinkCustomSite?.({
                      raw_label: item.raw_label,
                      target_project_id: isNew ? null : sel,
                      new_site_name: isNew ? String(newNameVal || "").trim() : null,
                    })
                  }
                  className="min-h-[44px] px-3 rounded-lg bg-amber-800 hover:bg-amber-900 disabled:opacity-50 text-white text-xs font-bold inline-flex items-center gap-1.5"
                >
                  {isBusy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  <span>{isBusy ? "Relinking..." : "Relink All"}</span>
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
