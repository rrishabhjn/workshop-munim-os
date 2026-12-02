import { Inbox, X } from "lucide-react";
import AgentGoalCard from "./AgentGoalCard";

export default function NeedsInfoDrawer({
  showNeedsInfo,
  onCloseNeedsInfo,
  needsInfo,
  drawerStagedGoals,
  errorMsg,
  goalCardProps,
}) {
  if (!showNeedsInfo) return null;

  const mergedDrawerGoals = (needsInfo || []).map((n) => {
    const id = n.goal_id || n.id;
    return drawerStagedGoals[id] ? { ...n, ...drawerStagedGoals[id] } : n;
  });
  const seenDrawerIds = new Set(mergedDrawerGoals.map((n) => n.goal_id || n.id));
  for (const [id, st] of Object.entries(drawerStagedGoals)) {
    if (!seenDrawerIds.has(id)) mergedDrawerGoals.unshift(st);
  }

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex justify-end">
      <div className="bg-white w-full max-w-md h-full flex flex-col shadow-2xl">
        <div className="p-4 border-b border-stone-200 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Inbox className="w-5 h-5 text-amber-900" />
            <div>
              <h2 className="font-bold text-base text-stone-900">
                Needs Info &amp; Clerk Queue ({(needsInfo || []).length})
              </h2>
              <p className="text-xs text-stone-500">
                Open clarifications &amp; parked Zoho validation fixes (never auto-expires)
              </p>
            </div>
          </div>
          <button
            onClick={onCloseNeedsInfo}
            className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-xl hover:bg-stone-100"
          >
            <X className="w-5 h-5 text-stone-600" />
          </button>
        </div>

        <div className="p-4 overflow-y-auto flex-1 space-y-3">
          {errorMsg && (
            <div className="text-xs text-rose-700 font-semibold bg-rose-50 border border-rose-200 rounded-xl px-3 py-2">
              {errorMsg}
            </div>
          )}
          {mergedDrawerGoals.length === 0 ? (
            <p className="text-sm text-stone-500 text-center py-8">
              All clear — zero unfinished clarifications or Zoho errors!
            </p>
          ) : (
            mergedDrawerGoals.map((n) => (
              <AgentGoalCard key={n.goal_id || n.id} g={n} {...goalCardProps} />
            ))
          )}
        </div>
      </div>
    </div>
  );
}
