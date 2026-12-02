import { Check, Pencil, Undo2 } from "lucide-react";

export default function AgentGoalCard({
  g,
  editingGoalId,
  setEditingGoalId,
  editDraft,
  setEditDraft,
  editNote,
  setEditNote,
  paymentAccounts,
  replyDrafts,
  setReplyDrafts,
  sending,
  openInlineEdit,
  handleSaveInlineEdit,
  handleGoalAction,
  submitGoalInlineReply,
}) {
  const gid = g.goal_id || g.id;
  const choices = g.choices || g.repair_options || [];
  const slots = g.collected_slots || {};
  const isEditing = editingGoalId === gid;
  const isFinancial =
    slots.amount_inr !== undefined ||
    Boolean(slots.payment_account_code) ||
    [
      "customer_receipt",
      "vendor_payment",
      "expense",
      "float_transfer",
      "supplier_draft_bill",
    ].includes(slots.operation_kind || g.goal_type);
  const isLeadOrEntity =
    slots.full_name !== undefined ||
    slots.area_landmark !== undefined ||
    slots.rough_scope !== undefined ||
    slots.quoted_total !== undefined;

  return (
    <div className="p-3 rounded-xl bg-stone-50 border border-stone-200 space-y-2 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="font-bold text-stone-900">
          {g.summary_title || g.goal_type || "Action"}
        </span>
        <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-950 font-semibold">
          {g.status}
        </span>
      </div>

      {(g.prompt || g.pending_prompt || g.receipt) && (
        <div className="text-stone-700 whitespace-pre-line">
          {g.receipt || g.prompt || g.pending_prompt}
        </div>
      )}

      {isEditing && (
        <form
          onSubmit={(e) => handleSaveInlineEdit(e, g)}
          className="bg-white border border-stone-300 rounded-xl p-2.5 space-y-2"
        >
          {isFinancial && (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <input
                value={editDraft.party_name}
                onChange={(e) =>
                  setEditDraft((d) => ({ ...d, party_name: e.target.value }))
                }
                placeholder="Party / Vendor Name"
                className="min-h-[38px] px-2.5 rounded-lg border border-stone-300 text-xs"
              />
              <input
                type="number"
                value={editDraft.amount_inr}
                onChange={(e) =>
                  setEditDraft((d) => ({ ...d, amount_inr: e.target.value }))
                }
                placeholder="Amount ₹"
                className="min-h-[38px] px-2.5 rounded-lg border border-stone-300 text-xs"
              />
              <select
                value={editDraft.payment_account_code}
                onChange={(e) =>
                  setEditDraft((d) => ({
                    ...d,
                    payment_account_code: e.target.value,
                  }))
                }
                className="min-h-[38px] px-2 rounded-lg border border-stone-300 text-xs bg-white"
              >
                <option value="">Select Account...</option>
                {paymentAccounts.map((a) => (
                  <option key={a.code} value={a.code}>
                    {a.display_name}
                  </option>
                ))}
              </select>
            </div>
          )}

          {isLeadOrEntity && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <input
                value={editDraft.full_name}
                onChange={(e) =>
                  setEditDraft((d) => ({ ...d, full_name: e.target.value }))
                }
                placeholder="Customer / Name"
                className="min-h-[38px] px-2.5 rounded-lg border border-stone-300 text-xs"
              />
              <input
                value={editDraft.area_landmark}
                onChange={(e) =>
                  setEditDraft((d) => ({ ...d, area_landmark: e.target.value }))
                }
                placeholder="Site Area / City"
                className="min-h-[38px] px-2.5 rounded-lg border border-stone-300 text-xs"
              />
              <input
                value={editDraft.rough_scope}
                onChange={(e) =>
                  setEditDraft((d) => ({ ...d, rough_scope: e.target.value }))
                }
                placeholder="Rough Scope"
                className="min-h-[38px] px-2.5 rounded-lg border border-stone-300 text-xs"
              />
              <input
                value={editDraft.phone}
                onChange={(e) =>
                  setEditDraft((d) => ({ ...d, phone: e.target.value }))
                }
                placeholder="Phone (optional)"
                className="min-h-[38px] px-2.5 rounded-lg border border-stone-300 text-xs"
              />
            </div>
          )}

          <input
            value={editNote}
            onChange={(e) => setEditNote(e.target.value)}
            placeholder="Optional rule/note (e.g. Lala Ji transfers always go to Ruksar Bano)"
            className="w-full min-h-[36px] px-2.5 rounded-lg border border-stone-200 text-xs"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditingGoalId(null)}
              className="min-h-[36px] px-3 rounded-lg border border-stone-300 text-stone-700 font-semibold"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={sending}
              className="min-h-[36px] px-3.5 rounded-lg bg-amber-900 text-white font-bold"
            >
              Save Edit
            </button>
          </div>
        </form>
      )}

      <div className="flex items-center gap-2 flex-wrap pt-1">
        {g.status === "completed" && g.undo_available && (
          <button
            onClick={() => handleGoalAction(gid, "undo", null, g)}
            className="min-h-[38px] px-3 rounded-lg border border-stone-300 bg-white font-semibold text-stone-800 flex items-center gap-1"
          >
            <Undo2 className="w-3.5 h-3.5" />
            <span>Undo</span>
          </button>
        )}

        {g.status !== "completed" && choices.length > 0 && (
          <>
            {choices.map((ch, i) => {
              let parsedPatch = {};
              try {
                parsedPatch =
                  typeof ch.slot_patch_json === "string"
                    ? JSON.parse(ch.slot_patch_json)
                    : ch.slot_patch || {};
              } catch {
                parsedPatch = {};
              }
              return (
                <button
                  key={ch.choice_id || i}
                  onClick={() =>
                    handleGoalAction(
                      gid,
                      "choice",
                      { slot_patch: parsedPatch },
                      g
                    )
                  }
                  className="min-h-[40px] px-3 rounded-xl bg-amber-900 text-white font-semibold"
                >
                  {ch.label}
                </button>
              );
            })}
          </>
        )}

        {g.status === "awaiting_confirmation" && (
          <>
            <button
              onClick={() => handleGoalAction(gid, "confirm", null, g)}
              className="min-h-[40px] px-3.5 rounded-xl bg-emerald-700 text-white font-bold flex items-center gap-1"
            >
              <Check className="w-3.5 h-3.5" />
              <span>Confirm</span>
            </button>
            <button
              onClick={() => openInlineEdit({ ...g, goal_id: gid })}
              className="min-h-[40px] px-3 rounded-xl border border-stone-300 bg-white font-semibold text-stone-800 flex items-center gap-1"
            >
              <Pencil className="w-3.5 h-3.5" />
              <span>Edit</span>
            </button>
            <button
              onClick={() => handleGoalAction(gid, "discard", null, g)}
              className="min-h-[40px] px-3 rounded-xl border border-rose-200 bg-rose-50 font-semibold text-rose-700"
            >
              Discard
            </button>
          </>
        )}

        {(g.status === "gathering_info" ||
          g.status === "needs_error_fix" ||
          g.status === "parked_for_clerk") && (
          <>
            {g.status === "needs_error_fix" && (
              <button
                onClick={() => handleGoalAction(gid, "park", null, g)}
                className="min-h-[40px] px-3 rounded-xl border border-stone-300 bg-white font-semibold text-stone-800"
              >
                📥 Let Clerk Fix Later
              </button>
            )}

            {g.status === "parked_for_clerk" && (
              <button
                onClick={() => handleGoalAction(gid, "confirm", null, g)}
                className="min-h-[40px] px-3 rounded-xl bg-emerald-700 text-white font-bold"
              >
                Retry Zoho Push
              </button>
            )}

            {(g.status === "gathering_info" || g.status === "needs_error_fix") && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  submitGoalInlineReply(gid);
                }}
                className="w-full flex items-center gap-1.5 pt-1"
              >
                <input
                  value={replyDrafts[gid] ?? ""}
                  onChange={(e) =>
                    setReplyDrafts((prev) => ({ ...prev, [gid]: e.target.value }))
                  }
                  placeholder="Type missing detail (e.g. Suresh Ji Painter, Jaipur, Axis)..."
                  className="flex-1 min-h-[44px] px-3 rounded-xl border border-stone-300 bg-white text-xs text-stone-900"
                />
                <button
                  type="submit"
                  disabled={sending || !String(replyDrafts[gid] ?? "").trim()}
                  className="min-h-[44px] px-3.5 rounded-xl bg-amber-900 text-white font-bold text-xs disabled:opacity-40 shrink-0"
                >
                  Reply
                </button>
              </form>
            )}

            {!isEditing && (
              <button
                type="button"
                onClick={() => openInlineEdit({ ...g, goal_id: gid })}
                className="min-h-[40px] px-3 rounded-xl border border-stone-300 bg-white font-semibold text-stone-800 flex items-center gap-1"
              >
                <Pencil className="w-3.5 h-3.5" />
                <span>Edit</span>
              </button>
            )}

            <button
              onClick={() => handleGoalAction(gid, "discard", null, g)}
              className="min-h-[40px] px-3 rounded-xl border border-rose-200 bg-rose-50 font-semibold text-rose-700"
            >
              Discard
            </button>
          </>
        )}
      </div>
    </div>
  );
}
