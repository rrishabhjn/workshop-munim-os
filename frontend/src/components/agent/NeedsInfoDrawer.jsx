import { Inbox, Loader2 } from "lucide-react";
import AgentGoalCard from "./AgentGoalCard";
import DrawerShell from "../ui/DrawerShell";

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
    <DrawerShell
      open={showNeedsInfo}
      onClose={onCloseNeedsInfo}
      icon={Inbox}
      ariaLabel="Needs Info & Clerk Queue"
      title={
        <span className="tabular-nums">
          Needs Info &amp; Clerk Queue ({(needsInfo || []).length})
        </span>
      }
      subtitle="Pending approvals, missing details & Zoho fixes"
      headerExtra={
        checkingDuplicates ? (
          <div className="flex items-center gap-1.5 text-[11px] text-tfc-terracotta font-medium mt-1">
            <Loader2 className="w-3 h-3 animate-spin shrink-0" />
            <span>Checking Zoho &amp; recent entries for duplicates...</span>
          </div>
        ) : null
      }
      maxWidth="max-w-md"
      bodyClassName="p-4 overflow-y-auto flex-1 space-y-3"
    >
      {errorMsg && (
        <div className="text-xs text-rose-700 font-semibold bg-rose-50 border border-rose-200 rounded-lg px-3 py-2">
          {errorMsg}
        </div>
      )}
      {mergedDrawerGoals.length === 0 ? (
        <p className="text-sm text-stone-500 text-center py-8">
          No pending items or Zoho errors right now.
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
    </DrawerShell>
  );
}
