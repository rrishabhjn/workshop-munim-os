import { useState } from "react";
import { AlertTriangle, Check, Inbox, Pencil, Undo2 } from "lucide-react";
import { formatDate, formatDateTimeLocal } from "../../lib/format";
import { formatGoalStatus } from "../../lib/labels";
import AttachmentButton from "../AttachmentButton";
import StatusBadge from "../ui/StatusBadge";

function formatChannelLabel(raw) {
  if (!raw) return "";
  if (raw === "telegram") return "Telegram";
  if (raw === "web_command_bar" || raw === "web") return "Web";
  if (raw === "system") return "System";
  return String(raw);
}

export default function AgentGoalCard({
  g,
  showDrawerContext = false,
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
  onPreviewAttachments,
}) {
  const [confirmDupArmed, setConfirmDupArmed] = useState(false);

  const gid = g.goal_id || g.id;
  const choices = g.choices || g.repair_options || [];
  const slots = g.collected_slots || {};
  const attachmentPaths = (
    Array.isArray(g.attachment_paths)
      ? g.attachment_paths
      : Array.isArray(slots.uploaded_gcs_paths)
      ? slots.uploaded_gcs_paths
      : []
  ).filter(Boolean);
  const isEditing = editingGoalId === gid;
  const dup = showDrawerContext ? g.possible_duplicate : null;
  const channelLabel = formatChannelLabel(g.source_channel);
  const showTriggerLine =
    showDrawerContext && Boolean(g.owner_name || g.created_at || channelLabel);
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
  const isItemPriceGoal =
    slots.operation_kind === "item_upsert_or_move" ||
    slots.unit_price_inr !== undefined;

  function onConfirmClick() {
    if (dup && !confirmDupArmed) {
      setConfirmDupArmed(true);
      return;
    }
    setConfirmDupArmed(false);
    handleGoalAction(gid, "confirm", null, g);
  }

  return (
    <div className="p-3 rounded-lg bg-stone-50 border border-stone-200 space-y-2 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="font-bold text-stone-900">
          {g.summary_title || g.goal_type || "Action"}
        </span>
        <StatusBadge
          tone={
            g.status === "completed"
              ? "done"
              : g.status === "needs_error_fix"
              ? "alert"
              : g.status === "discarded"
              ? "neutral"
              : "attention"
          }
          className="shrink-0"
        >
          {formatGoalStatus(g.status)}
        </StatusBadge>
      </div>

      {showTriggerLine && (
        <div className="text-[11px] text-stone-500">
          By {g.owner_name || "Operator"}
          {g.created_at ? ` · ${formatDateTimeLocal(g.created_at)}` : ""}
          {channelLabel ? ` · ${channelLabel}` : ""}
        </div>
      )}

      {dup && (
        <div className="bg-amber-50 border border-amber-300 rounded-lg px-2.5 py-2 space-y-1">
          <div className="flex items-center gap-1.5 flex-wrap">
            <AlertTriangle className="w-3.5 h-3.5 text-amber-700 shrink-0" />
            <span className="font-bold text-amber-950">Possible Duplicate</span>
            {dup.match_count > 1 && (
              <span className="text-[10px] font-semibold text-amber-800">
                (+{dup.match_count - 1} more)
              </span>
            )}
          </div>
          <div className="text-[11px] text-amber-900 leading-snug">
            Matches {dup.source_label}
            {dup.matched_date ? ` (${formatDate(dup.matched_date)})` : ""}
            {dup.summary ? `: ${dup.summary}` : ""}
            {dup.matched_by
              ? dup.matched_by_role === "approved"
                ? ` · Approved by ${dup.matched_by}`
                : ` · By ${dup.matched_by}`
              : ""}
          </div>
        </div>
      )}

      {(g.prompt || g.pending_prompt || g.receipt) && (
        <div className="text-stone-700 whitespace-pre-line">
          {g.receipt || g.prompt || g.pending_prompt}
        </div>
      )}

      {attachmentPaths.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          <AttachmentButton
            paths={attachmentPaths}
            title={g.summary_title || "Uploaded Document"}
            subtitle={slots.party_name || ""}
            onPreview={onPreviewAttachments}
            compact
          />
        </div>
      )}

      {isEditing && (
        <form
          onSubmit={(e) => handleSaveInlineEdit(e, g)}
          className="bg-white border border-stone-300 rounded-lg p-2.5 space-y-2"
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
                className="min-h-[38px] px-2.5 rounded-lg border border-stone-300 text-xs tabular-nums"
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

          {isItemPriceGoal && (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <input
                value={editDraft.item_name}
                onChange={(e) =>
                  setEditDraft((d) => ({ ...d, item_name: e.target.value }))
                }
                placeholder="Furniture Item Name"
                className="min-h-[38px] px-2.5 rounded-lg border border-stone-300 text-xs"
              />
              <input
                type="number"
                min="0.01"
                step="any"
                value={editDraft.quantity}
                onChange={(e) =>
                  setEditDraft((d) => ({ ...d, quantity: e.target.value }))
                }
                placeholder="Qty"
                className="min-h-[38px] px-2.5 rounded-lg border border-stone-300 text-xs tabular-nums"
              />
              <input
                type="number"
                min="0"
                step="any"
                value={editDraft.unit_price_inr}
                onChange={(e) =>
                  setEditDraft((d) => ({ ...d, unit_price_inr: e.target.value }))
                }
                placeholder="Unit Price ₹"
                className="min-h-[38px] px-2.5 rounded-lg border border-stone-300 text-xs tabular-nums"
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
              className="min-h-[36px] px-3.5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold transition"
            >
              Save Edit
            </button>
          </div>
        </form>
      )}

      {dup && confirmDupArmed && (
        <div className="bg-amber-100/80 border border-amber-400 rounded-lg p-2.5 flex items-center justify-between gap-2 flex-wrap">
          <span className="text-[11px] font-semibold text-amber-950">
            Possible duplicate — confirm and post anyway?
          </span>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={sending}
              onClick={() => {
                setConfirmDupArmed(false);
                handleGoalAction(gid, "confirm", null, g);
              }}
              className="min-h-[36px] px-3 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold disabled:opacity-50 transition"
            >
              Yes, Confirm Anyway
            </button>
            <button
              type="button"
              disabled={sending}
              onClick={() => setConfirmDupArmed(false)}
              className="min-h-[36px] px-2.5 rounded-lg border border-stone-300 bg-white font-semibold text-stone-700"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      <div className="flex items-center gap-2 flex-wrap pt-1">
        {g.status === "completed" && g.undo_available && (
          <button
            disabled={sending}
            onClick={() => handleGoalAction(gid, "undo", null, g)}
            className="min-h-[38px] px-3 rounded-lg border border-stone-300 bg-white font-semibold text-stone-800 flex items-center gap-1 disabled:opacity-50"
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
                  disabled={sending}
                  onClick={() => {
                    setConfirmDupArmed(false);
                    handleGoalAction(
                      gid,
                      "choice",
                      { slot_patch: parsedPatch },
                      g
                    );
                  }}
                  className="min-h-[40px] px-3 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-semibold disabled:opacity-50 transition"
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
              disabled={sending}
              onClick={onConfirmClick}
              className="min-h-[40px] px-3.5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold flex items-center gap-1 disabled:opacity-50 transition"
            >
              <Check className="w-3.5 h-3.5" />
              <span>Confirm</span>
            </button>
            <button
              disabled={sending}
              onClick={() => {
                setConfirmDupArmed(false);
                openInlineEdit({ ...g, goal_id: gid });
              }}
              className="min-h-[40px] px-3 rounded-lg border border-stone-300 bg-white font-semibold text-stone-800 flex items-center gap-1 disabled:opacity-50"
            >
              <Pencil className="w-3.5 h-3.5" />
              <span>Edit</span>
            </button>
            <button
              disabled={sending}
              onClick={() => {
                setConfirmDupArmed(false);
                handleGoalAction(gid, "discard", null, g);
              }}
              className="min-h-[40px] px-3 rounded-lg border border-rose-200 bg-rose-50 font-semibold text-rose-700 disabled:opacity-50"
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
                disabled={sending}
                onClick={() => {
                  setConfirmDupArmed(false);
                  handleGoalAction(gid, "park", null, g);
                }}
                className="min-h-[40px] px-3 rounded-lg border border-stone-300 bg-white font-semibold text-stone-800 disabled:opacity-50 inline-flex items-center gap-1.5"
              >
                <Inbox className="w-3.5 h-3.5 shrink-0" />
                <span>Park for Clerk</span>
              </button>
            )}

            {g.status === "parked_for_clerk" && (
              <button
                disabled={sending}
                onClick={onConfirmClick}
                className="min-h-[40px] px-3 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold disabled:opacity-50 transition"
              >
                Retry Zoho Sync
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
                  className="flex-1 min-h-[44px] px-3 rounded-lg border border-stone-300 bg-white text-xs text-stone-900"
                />
                <button
                  type="submit"
                  disabled={sending || !String(replyDrafts[gid] ?? "").trim()}
                  className="min-h-[44px] px-3.5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold text-xs disabled:opacity-40 shrink-0 transition"
                >
                  Reply
                </button>
              </form>
            )}

            {!isEditing && (
              <button
                type="button"
                disabled={sending}
                onClick={() => {
                  setConfirmDupArmed(false);
                  openInlineEdit({ ...g, goal_id: gid });
                }}
                className="min-h-[40px] px-3 rounded-lg border border-stone-300 bg-white font-semibold text-stone-800 flex items-center gap-1 disabled:opacity-50"
              >
                <Pencil className="w-3.5 h-3.5" />
                <span>Edit</span>
              </button>
            )}

            <button
              disabled={sending}
              onClick={() => {
                setConfirmDupArmed(false);
                handleGoalAction(gid, "discard", null, g);
              }}
              className="min-h-[40px] px-3 rounded-lg border border-rose-200 bg-rose-50 font-semibold text-rose-700 disabled:opacity-50"
            >
              Discard
            </button>
          </>
        )}
      </div>
    </div>
  );
}
