import { AlertTriangle, Check, Split, X } from "lucide-react";
import { findDuplicateSplitLabels, selectModeChange } from "./attendanceUtils";

export default function LocationSplitPicker({
  value,
  onChange,
  siteOptions = [],
  disabled = false,
  netMinutes = 480,
}) {
  const netHrs =
    netMinutes !== null && netMinutes !== undefined
      ? Math.round((netMinutes / 60) * 100) / 100
      : null;
  const allocatedHrs = (value.location_splits || []).reduce(
    (acc, leg) => acc + (Number(leg.hours || 0) > 0 ? Number(leg.hours) : 0),
    0
  );
  const sumMatches = netHrs !== null && Math.abs(allocatedHrs - netHrs) < 0.05;
  const duplicateLabels = findDuplicateSplitLabels(value.location_splits || []);
  const hasFactoryLeg = (value.location_splits || []).some(
    (leg) =>
      leg?.location_mode === "factory" ||
      (!leg?.location_mode?.startsWith("site:") &&
        String(leg?.custom_text ?? leg?.site_location ?? "").trim().toLowerCase() === "factory")
  );

  if (!value.splitEnabled) {
    return (
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <select
          disabled={disabled}
          value={value.location_mode || "factory"}
          onChange={(e) => onChange({ ...value, ...selectModeChange(e.target.value, siteOptions) })}
          className="flex-1 min-w-[160px] min-h-[40px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white disabled:opacity-50"
        >
          <option value="factory">Factory</option>
          {siteOptions.map((s) => (
            <option key={s.id} value={`site:${s.id}`}>
              {s.label}
            </option>
          ))}
          <option value="custom">Custom location...</option>
        </select>

        {value.location_mode === "custom" && (
          <input
            type="text"
            disabled={disabled}
            value={value.custom_text ?? ""}
            onChange={(e) =>
              onChange({
                ...value,
                custom_text: e.target.value,
                site_location: e.target.value,
                site_project_id: null,
              })
            }
            placeholder="Type site / location name"
            className="flex-1 min-w-[140px] min-h-[40px] px-2.5 rounded-lg border border-tfc-blush-border focus:border-tfc-oxblood text-xs bg-white"
          />
        )}

        <button
          type="button"
          disabled={disabled}
          onClick={() => {
            const total = netHrs && netHrs > 0 ? netHrs : 8;
            const half = Math.round((total / 2) * 2) / 2;
            const rem = Math.max(Math.round((total - half) * 100) / 100, 0.5);
            const firstLeg = {
              location_mode: value.location_mode || "factory",
              site_project_id: value.site_project_id || null,
              site_location: value.site_location || "factory",
              custom_text: value.custom_text || "",
              hours: String(half),
            };
            const secondLeg = {
              location_mode: value.location_mode === "factory" ? "custom" : "factory",
              site_project_id: null,
              site_location: value.location_mode === "factory" ? "" : "factory",
              custom_text: "",
              hours: String(rem),
            };
            onChange({ ...value, splitEnabled: true, location_splits: [firstLeg, secondLeg] });
          }}
          className="min-h-[40px] px-2.5 rounded-lg border border-stone-300 bg-white text-[11px] font-bold text-stone-700 hover:bg-stone-100 disabled:opacity-40"
        >
          + Split
        </button>
      </div>
    );
  }

  return (
    <div className="p-2.5 rounded-lg border border-tfc-blush-border bg-tfc-blush/40 space-y-2 mt-1">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <span className="font-bold text-tfc-oxblood inline-flex items-center gap-1">
          <Split className="w-3.5 h-3.5 shrink-0" />
          <span>Split Hours Across Locations</span>
        </span>
        <div className="flex items-center gap-2">
          {netHrs !== null && (
            <span
              className={`px-2 py-0.5 rounded-full font-bold tabular-nums inline-flex items-center gap-1 ${
                sumMatches ? "bg-emerald-100 text-emerald-900" : "bg-amber-200 text-amber-950"
              }`}
            >
              {sumMatches ? (
                <>
                  <Check className="w-3 h-3 shrink-0" />
                  <span>
                    {allocatedHrs}h / {netHrs}h
                  </span>
                </>
              ) : (
                <>
                  <AlertTriangle className="w-3 h-3 shrink-0" />
                  <span>
                    {allocatedHrs}h allocated vs {netHrs}h net
                  </span>
                </>
              )}
            </span>
          )}
          <button
            type="button"
            disabled={disabled}
            onClick={() => {
              const first = (value.location_splits || [])[0];
              onChange({
                ...value,
                splitEnabled: false,
                location_splits: [],
                location_mode: first?.location_mode || "factory",
                site_project_id: first?.site_project_id || null,
                site_location: first?.site_location || "factory",
                custom_text: first?.custom_text || "",
              });
            }}
            className="text-stone-600 underline font-semibold min-h-0 py-1"
          >
            Single Location
          </button>
        </div>
      </div>

      <div className="space-y-1.5">
        {(value.location_splits || []).map((leg, i) => (
          <div key={i} className="flex flex-wrap items-center gap-1.5">
            <select
              disabled={disabled}
              value={leg.location_mode || "factory"}
              onChange={(e) => {
                const updated = selectModeChange(e.target.value, siteOptions);
                onChange({
                  ...value,
                  location_splits: value.location_splits.map((r, j) =>
                    j === i ? { ...r, ...updated } : r
                  ),
                });
              }}
              className="flex-1 min-w-[140px] min-h-[38px] px-2 rounded-lg border border-stone-300 text-xs bg-white"
            >
              <option value="factory">Factory</option>
              {siteOptions.map((s) => (
                <option key={s.id} value={`site:${s.id}`}>
                  {s.label}
                </option>
              ))}
              <option value="custom">Custom...</option>
            </select>

            {leg.location_mode === "custom" && (
              <input
                type="text"
                disabled={disabled}
                value={leg.custom_text ?? ""}
                onChange={(e) =>
                  onChange({
                    ...value,
                    location_splits: value.location_splits.map((r, j) =>
                      j === i
                        ? {
                            ...r,
                            custom_text: e.target.value,
                            site_location: e.target.value,
                            site_project_id: null,
                          }
                        : r
                    ),
                  })
                }
                placeholder="Custom site"
                className="w-28 min-h-[38px] px-2 rounded-lg border border-tfc-blush-border focus:border-tfc-oxblood text-xs bg-white"
              />
            )}

            <input
              type="number"
              min="0.5"
              max="24"
              step="0.5"
              disabled={disabled}
              value={leg.hours}
              onChange={(e) =>
                onChange({
                  ...value,
                  location_splits: value.location_splits.map((r, j) =>
                    j === i ? { ...r, hours: e.target.value } : r
                  ),
                })
              }
              placeholder="Hrs"
              className="w-20 min-h-[38px] px-2 rounded-lg border border-stone-300 text-xs bg-white tabular-nums"
            />
            <span className="text-[11px] text-stone-500">h</span>

            {(value.location_splits || []).length > 1 && (
              <button
                type="button"
                disabled={disabled}
                onClick={() => {
                  const rem = value.location_splits.filter((_, j) => j !== i);
                  onChange({
                    ...value,
                    location_splits: rem,
                    splitEnabled: rem.length > 1,
                  });
                }}
                className="min-h-[38px] px-2 rounded-lg text-rose-600 text-xs font-bold flex items-center justify-center"
                aria-label="Remove location split"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        ))}
      </div>

      {duplicateLabels.length > 0 && (
        <div
          role="alert"
          className="flex items-center gap-1.5 rounded-lg bg-amber-50 border border-amber-300 px-2.5 py-1.5 text-[11px] font-medium text-amber-900"
        >
          <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-700" />
          <span>
            Duplicate location in split ({duplicateLabels.join(", ")}). Combine hours into one leg or pick different sites.
          </span>
        </div>
      )}
      <button
        type="button"
        disabled={disabled}
        onClick={() =>
          onChange({
            ...value,
            location_splits: [
              ...(value.location_splits || []),
              hasFactoryLeg
                ? {
                    location_mode: "custom",
                    site_project_id: null,
                    site_location: "",
                    custom_text: "",
                    hours: "1",
                  }
                : {
                    location_mode: "factory",
                    site_project_id: null,
                    site_location: "factory",
                    custom_text: "",
                    hours: "1",
                  },
            ],
          })
        }
        className="text-[11px] font-bold text-tfc-oxblood underline min-h-0 py-1"
      >
        + Add another location
      </button>
    </div>
  );
}
