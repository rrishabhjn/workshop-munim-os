import { Inbox, Loader2, X } from "lucide-react";
import AgentGoalCard from "./AgentGoalCard";

export default function NeedsInfoDrawer({
  showNeedsInfo,
  onCloseNeedsInfo,
  needsInfo,
  checkingDuplicates = false,
  drawerStagedGoals,
  errorMsg,
  goalCardProps,
}) {
  if (!showNeedsInfo) return null;

  const mergedDrawerGoals = (needsInfo || []).map((n) => {
    const id = n.goal_id || n.id;
    const staged = drawerStagedGoals[id];
    if (!staged) return n;
    return {
      ...n,
      ...staged,
      owner_name: staged.owner_name ?? n.owner_name,
      created_at: staged.created_at ?? n.created_at,
      source_channel: staged.source_channel ?? n.source_channel,
      possible_duplicate:
        staged.possible_duplicate !== undefined
          ? staged.possible_duplicate
          : n.possible_duplicate,
    };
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
            <Inbox className="w-5 h-5 text-tfc-oxblood" />
            <div>
              <h2 className="font-bold text-base text-stone-900">
                Needs Info &amp; Clerk Queue ({(needsInfo || []).length})
              </h2>
              <p className="text-xs text-stone-500">
                Open clarifications &amp; parked Zoho validation fixes (never auto-expires)
              </p>
              {checkingDuplicates && (
                <div className="flex items-center gap-1.5 text-[11px] text-tfc-terracotta font-medium mt-1">
                  <Loader2 className="w-3 h-3 animate-spin shrink-0" />
                  <span>Checking Zoho &amp; recent entries for duplicates...</span>
                </div>
              )}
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
              <AgentGoalCard
                key={n.goal_id || n.id}
                g={n}
                showDrawerContext={true}
                {...goalCardProps}
              />
            ))
          )}
        </div>
      </div>
    </div>
  );
}
