import { useCallback, useEffect, useRef, useState } from "react";
import { Mic, Paperclip, Send, Square, X } from "lucide-react";
import { apiFetch } from "../lib/api";
import AgentResponseSheet from "./agent/AgentResponseSheet";
import NeedsInfoDrawer from "./agent/NeedsInfoDrawer";
import MediaPreviewModal from "./MediaPreviewModal";

export default function AgentCommandBar({
  domainScope,
  viewingProjectId,
  paymentAccounts = [],
  needsInfo,
  showNeedsInfo,
  onCloseNeedsInfo,
  onNeedsInfoUpdated,
  undoToast,
  onDismissUndoToast,
  onTriggerUndoEvents,
  onAfterAgentMutation,
  onViewOrder,
}) {
  const [inputText, setInputText] = useState("");
  const [sending, setSending] = useState(false);
  const [pendingStatus, setPendingStatus] = useState("");
  const [attachedFile, setAttachedFile] = useState(null);
  const [lastTurn, setLastTurn] = useState(null);
  const [qaThread, setQaThread] = useState([]);
  const [sheetHidden, setSheetHidden] = useState(false);
  const [aiToast, setAiToast] = useState(null);
  const [editingGoalId, setEditingGoalId] = useState(null);
  const [editDraft, setEditDraft] = useState({});
  const [editNote, setEditNote] = useState("");
  const [replyDrafts, setReplyDrafts] = useState({});
  const [drawerStagedGoals, setDrawerStagedGoals] = useState({});
  const [liveNeedsInfo, setLiveNeedsInfo] = useState(null);
  const [checkingDuplicates, setCheckingDuplicates] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [isRecording, setIsRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const [previewMedia, setPreviewMedia] = useState(null);

  const WINDOW_MS = 30 * 60 * 1000;
  const fileInputRef = useRef(null);
  const toastTimerRef = useRef(null);
  const sheetScrollRef = useRef(null);
  const mediaRecorderRef = useRef(null);
  const mediaStreamRef = useRef(null);
  const audioChunksRef = useRef([]);
  const recIntervalRef = useRef(null);
  const onNeedsInfoUpdatedRef = useRef(onNeedsInfoUpdated);
  onNeedsInfoUpdatedRef.current = onNeedsInfoUpdated;

  const refreshDrawerNeedsInfo = useCallback(async (isCancelled = () => false) => {
    setCheckingDuplicates(true);
    try {
      const fresh = await apiFetch("/api/agent/needs-info?include_zoho=1");
      if (!isCancelled() && Array.isArray(fresh)) {
        setLiveNeedsInfo(fresh);
        onNeedsInfoUpdatedRef.current?.(fresh);
      }
    } catch {
      // Fail open silently: keep showing already-loaded Needs Info list
    } finally {
      if (!isCancelled()) {
        setCheckingDuplicates(false);
      }
    }
  }, []);

  useEffect(() => {
    if (!showNeedsInfo) {
      setLiveNeedsInfo(null);
      setCheckingDuplicates(false);
      return;
    }
    let cancelled = false;
    refreshDrawerNeedsInfo(() => cancelled);
    return () => {
      cancelled = true;
    };
  }, [showNeedsInfo, refreshDrawerNeedsInfo]);

  function stopVoiceResources() {
    if (recIntervalRef.current) {
      clearInterval(recIntervalRef.current);
      recIntervalRef.current = null;
    }
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current = null;
    }
  }

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
        try {
          mediaRecorderRef.current.onstop = null;
          mediaRecorderRef.current.stop();
        } catch {
          // ignore cleanup stop errors
        }
      }
      stopVoiceResources();
    };
  }, []);

  useEffect(() => {
    if (!sheetHidden && sheetScrollRef.current) {
      sheetScrollRef.current.scrollTop = sheetScrollRef.current.scrollHeight;
    }
  }, [qaThread.length, lastTurn, sheetHidden]);

  function showAiToast(payload, durationMs = 6000) {
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    setAiToast(payload);
    toastTimerRef.current = setTimeout(() => {
      setAiToast(null);
    }, durationMs);
  }

  function dismissAiToast() {
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    setAiToast(null);
  }

  async function startVoiceRecording() {
    if (sending || isRecording) return;
    if (!navigator?.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setErrorMsg("Browser voice mic not supported here — type Hinglish text or attach audio.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = MediaRecorder.isTypeSupported?.("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : MediaRecorder.isTypeSupported?.("audio/webm")
        ? "audio/webm"
        : "";
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      audioChunksRef.current = [];
      mediaStreamRef.current = stream;
      mediaRecorderRef.current = recorder;
      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) audioChunksRef.current.push(e.data);
      };
      recorder.start();
      setErrorMsg("");
      setRecordingSeconds(0);
      setIsRecording(true);
      recIntervalRef.current = setInterval(() => {
        setRecordingSeconds((s) => s + 1);
      }, 1000);
    } catch {
      stopVoiceResources();
      setErrorMsg("Microphone permission denied — allow mic access or type below.");
    }
  }

  function cancelVoiceRecording() {
    const rec = mediaRecorderRef.current;
    if (rec) {
      rec.onstop = null;
      if (rec.state !== "inactive") {
        try {
          rec.stop();
        } catch {
          // ignore
        }
      }
    }
    audioChunksRef.current = [];
    stopVoiceResources();
    setIsRecording(false);
    setRecordingSeconds(0);
  }

  function sendVoiceRecording() {
    const rec = mediaRecorderRef.current;
    if (!rec || rec.state === "inactive") {
      cancelVoiceRecording();
      return;
    }
    rec.onstop = () => {
      const blob = new Blob(audioChunksRef.current, { type: rec.mimeType || "audio/webm" });
      audioChunksRef.current = [];
      stopVoiceResources();
      setIsRecording(false);
      setRecordingSeconds(0);
      if (blob.size > 0) {
        submitTurn({ audioBlob: blob });
      }
    };
    rec.stop();
  }

  async function submitTurn({ textOverride, audioBlob }) {
    const textVal = (textOverride ?? inputText).trim();
    if (!textVal && !audioBlob && !attachedFile) return;

    const submittedText = textOverride === undefined ? inputText : textVal;
    const submittedFile = attachedFile;

    // Clear input optimistically and show progress pill immediately
    if (textOverride === undefined) setInputText("");
    setAttachedFile(null);
    setErrorMsg("");
    setSending(true);
    setPendingStatus(
      audioBlob
        ? "Listening & updating…"
        : `Updating: "${
            textVal.length > 52 ? `${textVal.slice(0, 52)}…` : textVal || "Attachment"
          }"`
    );

    try {
      const fd = new FormData();
      fd.append("text", textVal);
      fd.append("domain_scope", domainScope);
      fd.append(
        "ui_context_json",
        JSON.stringify({
          viewing_project_id: viewingProjectId || null,
          domain_scope: domainScope,
        })
      );
      if (audioBlob) {
        fd.append("audio", audioBlob, "voice.webm");
      }
      if (submittedFile) {
        fd.append("attachment", submittedFile);
      }

      const res = await apiFetch("/api/agent/turn", {
        method: "POST",
        body: fd,
      });

      if (res?.is_error) {
        if (submittedText) setInputText((cur) => cur || submittedText);
        if (submittedFile) setAttachedFile((cur) => cur || submittedFile);
        setLastTurn(null);
        setErrorMsg(res.reply_text || "Could not process command.");
        return;
      }

      const goals = res?.goals || [];
      const allAutoCompleted =
        goals.length > 0 &&
        goals.every((g) => g.status === "completed") &&
        !(res?.reply_text || "").trim();

      if (allAutoCompleted) {
        setLastTurn(null);
        const receiptMsg = goals
          .map((g) => g.receipt || g.summary_title)
          .filter(Boolean)
          .join(" · ");
        const firstProjectGoal = goals.find((g) => g.project_id);
        const undoableGoal = goals.find((g) => g.undo_available && g.goal_id);
        showAiToast(
          {
            message: receiptMsg || "Updated",
            projectId: firstProjectGoal?.project_id || null,
            goalId: undoableGoal?.goal_id || null,
            undoAvailable: Boolean(undoableGoal),
            heardTranscript: res?.heard_transcript || null,
          },
          6000
        );
        Promise.resolve(onAfterAgentMutation()).catch(() => {});
      } else {
        setSheetHidden(false);
        const replyTxt = (res?.reply_text || "").trim();
        if (replyTxt) {
          const nowTs = Date.now();
          setQaThread((prev) => {
            const freshPrev =
              prev.length > 0 && nowTs - prev[prev.length - 1].ts <= WINDOW_MS
                ? prev
                : [];
            return [
              ...freshPrev,
              {
                id: String(nowTs),
                userText:
                  textVal || (audioBlob ? "Voice question" : "Attachment"),
                heardTranscript: res?.heard_transcript || null,
                replyText: replyTxt,
                ts: nowTs,
              },
            ].slice(-10);
          });
          setLastTurn(goals.length > 0 ? { ...res, reply_text: null } : null);
        } else {
          setLastTurn(res);
        }
        await onAfterAgentMutation();
      }
    } catch (err) {
      if (submittedText) setInputText((cur) => cur || submittedText);
      if (submittedFile) setAttachedFile((cur) => cur || submittedFile);
      setErrorMsg(err.message || "AI request failed");
    } finally {
      setSending(false);
      setPendingStatus("");
    }
  }

  async function handleGoalAction(goalId, action, extraBody = null, goalObj = null) {
    setSending(true);
    setErrorMsg("");
    try {
      const res = await apiFetch(`/api/agent/goals/${goalId}/${action}`, {
        method: "POST",
        body: extraBody ? JSON.stringify(extraBody) : undefined,
      });

      if (action === "undo" && res?.ok) {
        showAiToast({ message: "Action undone", undoAvailable: false }, 3500);
        if (lastTurn?.goals) {
          setLastTurn((prev) =>
            prev
              ? {
                  ...prev,
                  goals: prev.goals.filter((g) => g.goal_id !== goalId),
                }
              : null
          );
        }
        Promise.resolve(onAfterAgentMutation()).catch(() => {});
        return;
      }

      if (action === "discard" && res?.ok) {
        setDrawerStagedGoals((prev) => {
          const next = { ...prev };
          delete next[goalId];
          return next;
        });
        if (lastTurn?.goals) {
          setLastTurn((prev) => {
            if (!prev) return null;
            const remaining = prev.goals.filter((g) => g.goal_id !== goalId);
            if (remaining.length === 0 && !(prev.reply_text || "").trim()) {
              return null;
            }
            return { ...prev, goals: remaining };
          });
        }
        await onAfterAgentMutation();
        if (showNeedsInfo) await refreshDrawerNeedsInfo();
        return;
      }

      if (res?.status === "completed") {
        setDrawerStagedGoals((prev) => {
          const next = { ...prev };
          delete next[goalId];
          return next;
        });
        if (lastTurn?.goals) {
          setLastTurn((prev) => {
            if (!prev) return null;
            const remaining = prev.goals.filter((g) => g.goal_id !== goalId);
            if (remaining.length === 0 && !(prev.reply_text || "").trim()) {
              return null;
            }
            return { ...prev, goals: remaining };
          });
        }
        showAiToast(
          {
            message: res.receipt || goalObj?.summary_title || "Saved",
            projectId: res.project_id || goalObj?.project_id || null,
            goalId,
            undoAvailable: Boolean(res.undo_available),
          },
          6000
        );
        Promise.resolve(onAfterAgentMutation()).catch(() => {});
        if (showNeedsInfo) {
          Promise.resolve(refreshDrawerNeedsInfo()).catch(() => {});
        }
        return;
      }

      setDrawerStagedGoals((prev) =>
        prev[goalId] ? { ...prev, [goalId]: { ...prev[goalId], ...res } } : prev
      );
      if (lastTurn?.goals) {
        setLastTurn((prev) =>
          prev
            ? {
                ...prev,
                goals: prev.goals.map((g) =>
                  g.goal_id === goalId ? { ...g, ...res } : g
                ),
              }
            : null
        );
      }
      await onAfterAgentMutation();
      if (showNeedsInfo) await refreshDrawerNeedsInfo();
    } catch (err) {
      setErrorMsg(err.message || "Action failed");
    } finally {
      setSending(false);
    }
  }

  function openInlineEdit(g) {
    const slots = g.collected_slots || {};
    setEditingGoalId(g.goal_id);
    setEditDraft({
      party_name: slots.party_name ?? "",
      amount_inr: slots.amount_inr ?? "",
      payment_account_code: slots.payment_account_code ?? "",
      full_name: slots.full_name ?? "",
      area_landmark: slots.area_landmark ?? "",
      rough_scope: slots.rough_scope ?? "",
      phone: slots.phone ?? "",
      quoted_total: slots.quoted_total ?? "",
      item_name: slots.item_name ?? "",
      quantity: slots.quantity ?? "1",
      unit_price_inr: slots.unit_price_inr ?? "",
      notes: slots.notes ?? "",
    });
    setEditNote("");
  }

  async function handleSaveInlineEdit(e, g) {
    e.preventDefault();
    const gid = g.goal_id;
    const orig = g.collected_slots || {};
    const patch = {};

    const textKeys = [
      "party_name",
      "payment_account_code",
      "full_name",
      "area_landmark",
      "rough_scope",
      "phone",
      "item_name",
      "notes",
    ];
    for (const k of textKeys) {
      const val = String(editDraft[k] ?? "").trim();
      const origVal = String(orig[k] ?? "").trim();
      if (val && val !== origVal) {
        patch[k] = val;
      }
    }
    if (patch.payment_account_code && paymentAccounts.length > 0) {
      const acc = paymentAccounts.find((a) => a.code === patch.payment_account_code);
      if (acc?.id) patch.payment_account_id = acc.id;
    }
    if (editDraft.amount_inr !== "" && editDraft.amount_inr !== undefined) {
      const num = Number(editDraft.amount_inr);
      if (!Number.isNaN(num) && num !== Number(orig.amount_inr ?? NaN)) {
        patch.amount_inr = num;
      }
    }
    if (editDraft.quoted_total !== "" && editDraft.quoted_total !== undefined) {
      const qNum = Number(editDraft.quoted_total);
      if (!Number.isNaN(qNum) && qNum !== Number(orig.quoted_total ?? NaN)) {
        patch.quoted_total = qNum;
      }
    }
    if (editDraft.quantity !== "" && editDraft.quantity !== undefined) {
      const qtyNum = Number(editDraft.quantity);
      if (!Number.isNaN(qtyNum) && qtyNum > 0 && qtyNum !== Number(orig.quantity ?? 1)) {
        patch.quantity = qtyNum;
      }
    }
    const rawItemPrice = String(editDraft.unit_price_inr ?? "").trim();
    if (rawItemPrice === "" && orig.unit_price_inr != null) {
      patch.unit_price_inr = null;
      patch.clear_unit_price = true;
    } else if (rawItemPrice !== "") {
      const pNum = Number(rawItemPrice);
      if (!Number.isNaN(pNum) && pNum >= 0 && pNum !== Number(orig.unit_price_inr ?? NaN)) {
        patch.unit_price_inr = pNum;
        patch.clear_unit_price = false;
      }
    }

    setSending(true);
    setErrorMsg("");
    try {
      const res = await apiFetch(`/api/agent/goals/${gid}/edit`, {
        method: "POST",
        body: JSON.stringify({
          slot_patch: patch,
          correction_note: editNote.trim() || null,
        }),
      });
      setEditingGoalId(null);
      setDrawerStagedGoals((prev) => ({ ...prev, [gid]: { ...g, ...res } }));
      if (lastTurn?.goals) {
        setLastTurn((prev) =>
          prev
            ? {
                ...prev,
                goals: prev.goals.map((item) =>
                  item.goal_id === gid ? { ...item, ...res } : item
                ),
              }
            : null
        );
      }
      await onAfterAgentMutation();
      if (showNeedsInfo) await refreshDrawerNeedsInfo();
    } catch (err) {
      setErrorMsg(err.message || "Edit failed");
    } finally {
      setSending(false);
    }
  }

  async function submitGoalInlineReply(goalId) {
    const replyText = String(replyDrafts[goalId] ?? "").trim();
    if (!replyText) return;
    setSending(true);
    setErrorMsg("");
    try {
      const res = await apiFetch(`/api/agent/goals/${goalId}/reply`, {
        method: "POST",
        body: JSON.stringify({ text: replyText }),
      });
      setReplyDrafts((prev) => ({ ...prev, [goalId]: "" }));
      const goalsOut = res?.goals || [];
      const updatedGoal = goalsOut[0];
      if (updatedGoal) {
        if (updatedGoal.status === "completed") {
          setDrawerStagedGoals((prev) => {
            const next = { ...prev };
            delete next[goalId];
            return next;
          });
          showAiToast(
            {
              message: updatedGoal.receipt || updatedGoal.summary_title || "Saved",
              projectId: updatedGoal.project_id || null,
              goalId: updatedGoal.goal_id || goalId,
              undoAvailable: Boolean(updatedGoal.undo_available),
            },
            6000
          );
        } else {
          setDrawerStagedGoals((prev) => ({ ...prev, [goalId]: updatedGoal }));
        }
        if (lastTurn?.goals) {
          setLastTurn((prev) =>
            prev
              ? {
                  ...prev,
                  goals: prev.goals.map((item) =>
                    (item.goal_id || item.id) === goalId ? { ...item, ...updatedGoal } : item
                  ),
                }
              : null
          );
        }
      } else if (res?.reply_text) {
        setErrorMsg(res.reply_text);
      }
      await onAfterAgentMutation();
      if (showNeedsInfo) await refreshDrawerNeedsInfo();
    } catch (err) {
      setErrorMsg(err.message || "Reply failed");
    } finally {
      setSending(false);
    }
  }

  const nowMs = Date.now();
  const recentThread =
    qaThread.length > 0 && nowMs - qaThread[qaThread.length - 1].ts <= WINDOW_MS
      ? qaThread
      : [];
  const hasPendingGoals = Boolean(lastTurn?.goals && lastTurn.goals.length > 0);
  const showSheet =
    Boolean(errorMsg) ||
    (!sheetHidden && (recentThread.length > 0 || hasPendingGoals));

  const goalCardProps = {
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
    onPreviewAttachments: setPreviewMedia,
  };

  return (
    <>
      <NeedsInfoDrawer
        showNeedsInfo={showNeedsInfo}
        onCloseNeedsInfo={onCloseNeedsInfo}
        needsInfo={liveNeedsInfo ?? needsInfo}
        checkingDuplicates={checkingDuplicates}
        drawerStagedGoals={drawerStagedGoals}
        errorMsg={errorMsg}
        goalCardProps={goalCardProps}
      />

      {/* Persistent Bottom Command Bar + Floating Response / Undo Sheet */}
      <div className="fixed bottom-0 inset-x-0 z-[45] pointer-events-none">
        <div className="max-w-4xl mx-auto px-3 pb-3 space-y-2 pointer-events-auto">
          <AgentResponseSheet
            undoToast={undoToast}
            onTriggerUndoEvents={onTriggerUndoEvents}
            onDismissUndoToast={onDismissUndoToast}
            pendingStatus={pendingStatus}
            aiToast={aiToast}
            onViewOrder={onViewOrder}
            dismissAiToast={dismissAiToast}
            handleGoalAction={handleGoalAction}
            sheetHidden={sheetHidden}
            setSheetHidden={setSheetHidden}
            recentThread={recentThread}
            showSheet={showSheet}
            sheetScrollRef={sheetScrollRef}
            errorMsg={errorMsg}
            setErrorMsg={setErrorMsg}
            hasPendingGoals={hasPendingGoals}
            lastTurn={lastTurn}
            goalCardProps={goalCardProps}
          />

          {/* Input Pill */}
          {isRecording ? (
            <div className="bg-rose-50 rounded-xl border border-rose-300 shadow-lg p-1.5 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 px-3 min-h-[44px] text-rose-900 text-sm font-semibold tabular-nums">
                <span className="w-2.5 h-2.5 rounded-full bg-rose-600 animate-pulse" />
                <span>
                  Recording {Math.floor(recordingSeconds / 60)}:
                  {String(recordingSeconds % 60).padStart(2, "0")}
                </span>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={cancelVoiceRecording}
                  className="min-h-[44px] px-3 rounded-lg border border-stone-300 bg-white text-stone-700 font-semibold text-xs flex items-center gap-1"
                >
                  <X className="w-4 h-4" />
                  <span>Cancel</span>
                </button>
                <button
                  type="button"
                  onClick={sendVoiceRecording}
                  className="min-h-[44px] px-4 rounded-lg bg-rose-700 text-white font-bold text-xs flex items-center gap-1.5"
                >
                  <Square className="w-3.5 h-3.5 fill-current" />
                  <span>Send Voice</span>
                </button>
              </div>
            </div>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submitTurn({});
              }}
              className="bg-white rounded-xl border border-stone-300 shadow-lg p-1.5 flex items-center gap-1.5"
            >
              <input
                ref={fileInputRef}
                type="file"
                accept="image/*,application/pdf"
                onChange={(e) => setAttachedFile(e.target.files?.[0] || null)}
                className="hidden"
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                title="Attach bill PDF or photo"
                className={`min-h-[44px] min-w-[44px] rounded-lg flex items-center justify-center ${
                  attachedFile
                    ? "bg-tfc-blush text-tfc-oxblood"
                    : "text-stone-500 hover:bg-stone-100"
                }`}
              >
                <Paperclip className="w-5 h-5" />
              </button>

              <button
                type="button"
                onClick={startVoiceRecording}
                disabled={sending}
                title="Record voice note (Hinglish)"
                className="min-h-[44px] min-w-[44px] rounded-lg flex items-center justify-center text-stone-600 hover:bg-tfc-blush hover:text-tfc-oxblood disabled:opacity-40 transition"
              >
                <Mic className="w-5 h-5" />
              </button>

              <input
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                placeholder={
                  domainScope === "munim"
                    ? "Type or record money/bill update (Hinglish)..."
                    : viewingProjectId
                    ? "Update this open order, assign Mistri, or ask AI..."
                    : "Type or record lead, stage move, Mistri assign..."
                }
                className="flex-1 min-h-[44px] px-2 text-sm outline-none bg-transparent text-stone-900"
              />

              <button
                type="submit"
                disabled={sending || (!inputText.trim() && !attachedFile)}
                className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-bold text-xs flex items-center gap-1.5 disabled:opacity-40 transition"
              >
                <Send className="w-4 h-4" />
                <span className="hidden sm:inline">
                  {sending ? "..." : "Send"}
                </span>
              </button>
            </form>
          )}
        </div>
      </div>

      <MediaPreviewModal
        preview={previewMedia}
        onClose={() => setPreviewMedia(null)}
      />
    </>
  );
}
