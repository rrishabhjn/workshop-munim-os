import { useState } from "react";
import { Link2, Loader2, Lock, MapPin, Split } from "lucide-react";
import { formatINR } from "../../lib/format";

/**
 * Assign attendance register days to customer sites and post ready COGS groups to Zoho.
 */
export default function SiteLaborAssignTab({
  month,
  isLocked,
  unpostedGroups,
  unlinkedCustomSites = [],
  relinkingLabel = "",
  handleRelinkCustomSite,
  postingGroupKey,
  handlePostGroup,
  orders,
  salariedPeople,
  summaryByPid,
  tagWorkerId,
  setTagWorkerId,
  taggableAttendance,
  selectedAttIds,
  setSelectedAttIds,
  tagProjectId,
  setTagProjectId,
  tagging,
  handleTagDays,
}) {
  const [relinkTargets, setRelinkTargets] = useState({});
  const [relinkNewNames, setRelinkNewNames] = useState({});

  return (
    <div className="space-y-4">
      {/* Unlinked Custom Site Labels -> 1-Click Bulk Relink */}
      {unlinkedCustomSites.length > 0 && (
        <div className="bg-amber-50/80 rounded-lg border border-amber-300 p-4 space-y-2.5 shadow-sm">
          <div className="flex items-center gap-2">
            <Link2 className="w-4 h-4 text-amber-800 shrink-0" />
            <div>
              <div className="text-sm font-bold text-amber-950 tabular-nums">
                Unlinked Custom Sites ({unlinkedCustomSites.length})
              </div>
              <p className="text-[11px] text-amber-900/80">
                Free-text locations from Attendance not linked to a Customer Order yet. Link them here so labor COGS can post.
              </p>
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
      )}

      {/* Unposted Tagged Site Groups -> 1-Click COGS Post */}
      {unpostedGroups.length > 0 ? (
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
      ) : (
        <div className="bg-white rounded-lg border border-stone-200 px-4 py-3 text-xs text-stone-600 flex items-center justify-between gap-2 flex-wrap">
          <div>
            <span className="font-bold text-stone-800">Ready to Post: 0</span>
            <span className="text-stone-500 ml-2">
              Select present attendance days below and apply a Customer Order to queue a COGS journal.
            </span>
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
            aria-label="Filter attendance rows by worker"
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

        <div className="max-h-72 overflow-y-auto divide-y divide-stone-100 border border-stone-200 rounded-lg">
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
                      title="Log each customer-site leg using Manual & History"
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
            aria-label="Target customer site order"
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
            className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold disabled:opacity-50 flex items-center gap-1.5 tabular-nums transition"
          >
            {tagging && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            <span>
              {tagging ? "Tagging..." : `Apply to ${selectedAttIds.length} Checked Day(s)`}
            </span>
          </button>
        </div>
      </div>
    </div>
  );
}
