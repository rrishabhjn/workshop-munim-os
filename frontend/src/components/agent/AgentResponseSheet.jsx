import { ExternalLink, Loader2, MessageSquare, Mic, Undo2, X } from "lucide-react";
import AgentGoalCard from "./AgentGoalCard";

export default function AgentResponseSheet({
  undoToast,
  onTriggerUndoEvents,
  onDismissUndoToast,
  pendingStatus,
  aiToast,
  onViewOrder,
  dismissAiToast,
  handleGoalAction,
  sheetHidden,
  setSheetHidden,
  recentThread,
  showSheet,
  sheetScrollRef,
  errorMsg,
  setErrorMsg,
  hasPendingGoals,
  lastTurn,
  goalCardProps,
}) {
  return (
    <>
      {/* Quick UI Stage Undo Toast */}
      {undoToast && (
        <div className="bg-stone-900 text-white rounded-xl px-4 py-2.5 shadow-lg flex items-center justify-between gap-3 text-xs">
          <span className="truncate">{undoToast.message}</span>
          <div className="flex items-center gap-2 shrink-0">
            <button
              onClick={() => onTriggerUndoEvents(undoToast.eventIds)}
              className="min-h-[36px] px-3 rounded-lg bg-tfc-linen text-tfc-oxblood hover:bg-white font-bold flex items-center gap-1 transition"
            >
              <Undo2 className="w-3.5 h-3.5" />
              <span>Undo</span>
            </button>
            <button onClick={onDismissUndoToast} className="p-1">
              <X className="w-4 h-4 text-stone-400" />
            </button>
          </div>
        </div>
      )}

      {/* Optimistic Progress Pill While AI Turn Runs */}
      {pendingStatus && (
        <div className="bg-tfc-blush border border-tfc-blush-border text-tfc-espresso rounded-xl px-3.5 py-2.5 shadow-md flex items-center gap-2.5 text-xs font-semibold">
          <Loader2 className="w-4 h-4 animate-spin text-tfc-oxblood shrink-0" />
          <span className="truncate">{pendingStatus}</span>
        </div>
      )}

      {/* Auto-Commit 6s Toast (with View Order + Undo) */}
      {aiToast && (
        <div className="bg-stone-900 text-white rounded-xl px-4 py-3 shadow-xl flex items-center justify-between gap-2.5 text-xs">
          <div className="min-w-0 flex-1 space-y-0.5">
            {aiToast.heardTranscript && (
              <div className="text-tfc-linen/80 italic inline-flex items-center gap-1 max-w-full">
                <Mic className="w-3 h-3 shrink-0" />
                <span className="truncate">&ldquo;{aiToast.heardTranscript}&rdquo;</span>
              </div>
            )}
            <div className="font-medium break-words">
              {aiToast.message}
            </div>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            {aiToast.projectId && onViewOrder && (
              <button
                onClick={() => {
                  const pid = aiToast.projectId;
                  dismissAiToast();
                  onViewOrder(pid);
                }}
                className="min-h-[36px] px-2.5 rounded-lg text-tfc-linen hover:bg-tfc-oxblood font-bold flex items-center gap-1 underline"
              >
                <span>View Order</span>
                <ExternalLink className="w-3 h-3" />
              </button>
            )}
            {aiToast.undoAvailable && aiToast.goalId && (
              <button
                onClick={() =>
                  handleGoalAction(aiToast.goalId, "undo", null, null)
                }
                className="min-h-[36px] px-3 rounded-lg bg-tfc-linen text-tfc-oxblood hover:bg-white font-bold flex items-center gap-1 transition"
              >
                <Undo2 className="w-3.5 h-3.5" />
                <span>Undo</span>
              </button>
            )}
            <button
              onClick={dismissAiToast}
              className="p-1 rounded-lg hover:bg-stone-800"
            >
              <X className="w-4 h-4 text-stone-400" />
            </button>
          </div>
        </div>
      )}

      {/* Reopen Recent Q&A Chip When Sheet Is Hidden */}
      {sheetHidden &&
        recentThread.length > 0 &&
        !pendingStatus &&
        !aiToast && (
          <div className="flex justify-start">
            <button
              type="button"
              onClick={() => setSheetHidden(false)}
              className="px-3.5 py-1.5 rounded-full bg-white border border-stone-300 shadow-sm text-xs font-semibold text-stone-700 hover:bg-stone-50 inline-flex items-center gap-1.5 tabular-nums"
            >
              <MessageSquare className="w-3.5 h-3.5 shrink-0" />
              <span>Show recent Q&amp;A ({recentThread.length})</span>
            </button>
          </div>
        )}

      {/* Latest AI Thread & Confirmation Sheet */}
      {showSheet && (
        <div
          ref={sheetScrollRef}
          className="bg-white rounded-xl border-2 border-tfc-blush-border p-3.5 shadow-xl space-y-2.5 max-h-80 overflow-y-auto"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] font-bold uppercase tracking-wide text-stone-500 inline-flex items-center gap-1.5 tabular-nums">
              {recentThread.length > 0 ? (
                <>
                  <MessageSquare className="w-3.5 h-3.5 shrink-0" />
                  <span>Assistant Thread ({recentThread.length})</span>
                </>
              ) : (
                <span>Action Review</span>
              )}
            </span>
            <button
              onClick={() => {
                setSheetHidden(true);
                setErrorMsg("");
              }}
              title="Hide sheet (keeps 30m conversation context)"
              className="p-1 rounded-lg hover:bg-stone-100"
            >
              <X className="w-4 h-4 text-stone-500" />
            </button>
          </div>

          {errorMsg && (
            <div className="text-xs text-rose-700 font-semibold bg-rose-50 border border-rose-200 rounded-lg px-3 py-2">
              {errorMsg}
            </div>
          )}

          {recentThread.length > 0 && (
            <div className="space-y-2.5">
              {recentThread.map((item) => (
                <div key={item.id} className="space-y-1">
                  <div className="flex justify-end">
                    <div className="bg-tfc-oxblood text-tfc-linen rounded-lg rounded-br-sm px-3 py-1.5 text-xs max-w-[85%] space-y-0.5">
                      <div>{item.userText}</div>
                      {item.heardTranscript && (
                        <div className="text-tfc-linen/80 italic text-[11px] inline-flex items-center gap-1">
                          <Mic className="w-3 h-3 shrink-0" />
                          <span>&ldquo;{item.heardTranscript}&rdquo;</span>
                        </div>
                      )}
                    </div>
                  </div>
                  <div className="bg-stone-50 border border-stone-200 rounded-lg rounded-bl-sm px-3 py-2 text-xs sm:text-sm text-stone-800 whitespace-pre-line">
                    {item.replyText}
                  </div>
                </div>
              ))}
            </div>
          )}

          {hasPendingGoals && (
            <div className="space-y-2">
              {lastTurn.goals.map((g) => (
                <AgentGoalCard
                  key={g.goal_id || g.id}
                  g={g}
                  {...goalCardProps}
                />
              ))}
            </div>
          )}
        </div>
      )}
    </>
  );
}
