import { useState } from "react";
import { Archive, Hammer, Loader2, Pencil, UserPlus } from "lucide-react";
import { apiFetch, parseErrorMessage } from "../lib/api";
import { toast } from "../lib/toast";
import DrawerShell from "./ui/DrawerShell";
import Field from "./ui/Field";

function csvToArray(val) {
  return (val || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export default function RosterDrawer({ open, onClose, people, onSaved }) {
  const [editingId, setEditingId] = useState(null);
  const [fullName, setFullName] = useState("");
  const [personType, setPersonType] = useState("salaried_karigar");
  const [roleTag, setRoleTag] = useState("mistri");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [aliases, setAliases] = useState("");
  const [payoutAliases, setPayoutAliases] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");
  const [confirmArchiveId, setConfirmArchiveId] = useState(null);

  if (!open) return null;

  function resetForm() {
    setEditingId(null);
    setFullName("");
    setPersonType("salaried_karigar");
    setRoleTag("mistri");
    setPhone("");
    setEmail("");
    setAliases("");
    setPayoutAliases("");
    setErr("");
  }

  function startEdit(p) {
    setEditingId(p.id);
    setFullName(p.full_name || "");
    setPersonType(p.person_type || "salaried_karigar");
    setRoleTag((p.role_tags || [])[0] || "mistri");
    setPhone(p.phone || "");
    setEmail(p.email || "");
    setAliases((p.aliases || []).join(", "));
    setPayoutAliases((p.payout_aliases || []).join(", "));
    setErr("");
  }

  async function handleSubmit(e) {
    e.preventDefault();
    if (!fullName.trim()) return;
    setSaving(true);
    setErr("");
    try {
      const payload = {
        full_name: fullName.trim(),
        person_type: personType,
        role_tags: [roleTag],
        phone: phone.trim() || null,
        email: personType === "operator" && email.trim() ? email.trim() : null,
        aliases: csvToArray(aliases),
        payout_aliases: csvToArray(payoutAliases),
      };
      if (editingId) {
        await apiFetch(`/api/munim/people/${editingId}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
      } else {
        await apiFetch("/api/munim/people", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      resetForm();
      toast.success(editingId ? `Updated ${payload.full_name}` : `Added ${payload.full_name} to roster`);
      await onSaved();
    } catch (error) {
      const msg = parseErrorMessage(error, "Failed saving person");
      setErr(msg);
      toast.error(msg);
    } finally {
      setSaving(false);
    }
  }

  async function handleArchivePerson(personId) {
    setConfirmArchiveId(null);
    setSaving(true);
    try {
      await apiFetch(`/api/munim/people/${personId}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: false }),
      });
      if (editingId === personId) resetForm();
      toast.success("Archived from roster");
      await onSaved();
    } catch (error) {
      const msg = parseErrorMessage(error, "Failed archiving person");
      setErr(msg);
      toast.error(msg);
    } finally {
      setSaving(false);
    }
  }

  function handleDrawerClose() {
    setConfirmArchiveId(null);
    onClose?.();
  }

  return (
    <DrawerShell
      open={open}
      onClose={handleDrawerClose}
      title="Team & Mistri Roster"
      subtitle="Office staff log in; Mistris & Karigars receive WhatsApp Job Cards"
      maxWidth="max-w-md"
      bodyClassName="p-4 overflow-y-auto flex-1 space-y-5"
    >
      <form
        onSubmit={handleSubmit}
        className="bg-stone-50 rounded-lg border border-stone-200 p-3.5 space-y-3"
      >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5 text-xs font-bold text-tfc-oxblood uppercase">
                <UserPlus className="w-4 h-4" />
                <span>
                  {editingId ? "Edit Roster Member" : "Add Person / Mistri"}
                </span>
              </div>
              {editingId && (
                <button
                  type="button"
                  onClick={resetForm}
                  className="min-h-0 py-1 text-xs font-semibold text-stone-500 underline"
                >
                  Cancel Edit
                </button>
              )}
            </div>
            {err && (
              <div className="text-xs text-rose-700 bg-rose-50 p-2 rounded-lg">
                {err}
              </div>
            )}
            <Field label="Full Name" required>
              <input
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Full Name (e.g. Ramesh Mistri, Rahul)"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                required
              />
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Worker Type">
                <select
                  value={personType}
                  onChange={(e) => {
                    setPersonType(e.target.value);
                    setRoleTag(
                      e.target.value === "operator" ? "estimator" : "mistri"
                    );
                  }}
                  className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 text-sm bg-white"
                >
                  <option value="salaried_karigar">Shop / Site Mistri (Salaried)</option>
                  <option value="contractor_mistri">Contractor Mistri</option>
                  <option value="operator">Office Staff (App Login)</option>
                </select>
              </Field>
              <Field label="Role">
                <select
                  value={roleTag}
                  onChange={(e) => setRoleTag(e.target.value)}
                  className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 text-sm bg-white"
                >
                  <option value="mistri">Mistri / Karigar</option>
                  <option value="estimator">Estimator</option>
                  <option value="purchase">Inventory / Purchase</option>
                  <option value="qc">QC / Head Karigar</option>
                  <option value="clerk">Clerk / Munim</option>
                </select>
              </Field>
            </div>
            <Field label="WhatsApp Phone">
              <input
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="WhatsApp Phone (optional)"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm tabular-nums"
              />
            </Field>
            {personType === "operator" && (
              <Field label="Google Login Email">
                <input
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="Google Login Email (optional)"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                />
              </Field>
            )}
            <Field label="Nicknames / Voice Aliases">
              <input
                value={aliases}
                onChange={(e) => setAliases(e.target.value)}
                placeholder="Nicknames / Voice Aliases (comma-separated, e.g. Ramu)"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              />
            </Field>
            <Field label="Bank Account Holder / Family Payee">
              <input
                value={payoutAliases}
                onChange={(e) => setPayoutAliases(e.target.value)}
                placeholder="Bank Account Holder Name (if paid via family/other, e.g. Ruksar Bano)"
                className="w-full min-h-[44px] px-3 rounded-lg border border-tfc-blush-border bg-white text-sm"
              />
            </Field>
            <button
              type="submit"
              disabled={saving}
              className="w-full min-h-[44px] rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-semibold text-sm shadow-sm disabled:opacity-50 flex items-center justify-center gap-1.5 transition"
            >
              {saving && <Loader2 className="w-4 h-4 animate-spin" />}
              <span>
                {saving
                  ? "Saving..."
                  : editingId
                  ? "Save Roster Changes"
                  : "Add to Roster"}
              </span>
            </button>
          </form>

          <div className="space-y-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-stone-500 tabular-nums">
              Active Roster ({(people || []).length})
            </h3>
            {(people || []).map((p) => (
              <div
                key={p.id}
                className="p-3 rounded-lg border border-stone-200 flex items-center justify-between gap-2 text-sm"
              >
                <div className="min-w-0">
                  <div className="font-semibold text-stone-900 truncate">
                    {p.full_name}
                  </div>
                  <div className="text-xs text-stone-500 flex items-center gap-1.5 flex-wrap">
                    {p.person_type === "operator" ? (
                      <span className="inline-flex items-center gap-1">
                        <span className="w-2 h-2 rounded-full bg-emerald-500 shrink-0" />
                        <span>Office Staff</span>
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1">
                        <Hammer className="w-3 h-3 shrink-0" />
                        <span>Mistri / Karigar</span>
                      </span>
                    )}
                    <span>• {(p.role_tags || []).join(", ")}</span>
                    {p.phone && <span>• {p.phone}</span>}
                    {p.aliases?.length > 0 && <span>• aka {p.aliases.join(", ")}</span>}
                  </div>
                  {p.payout_aliases?.length > 0 && (
                    <div className="text-[11px] text-tfc-terracotta">
                      Paid via: {p.payout_aliases.join(", ")}
                    </div>
                  )}
                </div>

                <div className="flex items-center gap-1 shrink-0">
                  <button
                    type="button"
                    onClick={() => startEdit(p)}
                    title="Edit"
                    className="min-h-[38px] min-w-[38px] rounded-lg border border-stone-200 flex items-center justify-center hover:bg-stone-100"
                  >
                    <Pencil className="w-3.5 h-3.5 text-stone-600" />
                  </button>
                  {confirmArchiveId === p.id ? (
                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        disabled={saving}
                        onClick={() => handleArchivePerson(p.id)}
                        className="min-h-[38px] px-2.5 rounded-lg bg-rose-700 hover:bg-rose-800 text-white text-xs font-bold disabled:opacity-60 transition"
                      >
                        Confirm
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfirmArchiveId(null)}
                        className="min-h-[38px] px-2.5 rounded-lg border border-stone-300 bg-white text-xs font-semibold text-stone-700"
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setConfirmArchiveId(p.id)}
                      title="Archive"
                      aria-label={`Archive ${p.full_name}`}
                      className="min-h-[38px] min-w-[38px] rounded-lg border border-rose-200 bg-rose-50 flex items-center justify-center hover:bg-rose-100"
                    >
                      <Archive className="w-3.5 h-3.5 text-rose-700" />
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
    </DrawerShell>
  );
}
