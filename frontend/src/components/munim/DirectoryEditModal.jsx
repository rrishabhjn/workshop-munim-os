import { Archive, Loader2, X } from "lucide-react";
import { formatINR } from "../../lib/format";

export default function DirectoryEditModal({
  editingEntity,
  setEditingEntity,
  confirmArchive,
  setConfirmArchive,
  savingEdit,
  handleSaveEntityEdit,
  handleArchiveEntity,
}) {
  if (!editingEntity) return null;

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-3">
      <form
        onSubmit={handleSaveEntityEdit}
        className="bg-white rounded-xl border border-stone-200 w-full max-w-md p-4 space-y-3 shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-stone-100 pb-2">
          <h3 className="font-bold text-sm text-stone-900 uppercase">
            Edit {editingEntity.kind}
          </h3>
          <button
            type="button"
            onClick={() => setEditingEntity(null)}
            className="min-h-[40px] min-w-[40px] flex items-center justify-center rounded-lg hover:bg-stone-100"
          >
            <X className="w-4 h-4 text-stone-600" />
          </button>
        </div>

        {editingEntity.kind === "customer" && (
          <div className="space-y-2.5">
            <input
              value={editingEntity.full_name}
              onChange={(e) =>
                setEditingEntity({ ...editingEntity, full_name: e.target.value })
              }
              placeholder="Customer Full Name *"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              required
            />
            <div className="grid grid-cols-2 gap-2">
              <input
                value={editingEntity.area_landmark}
                onChange={(e) =>
                  setEditingEntity({
                    ...editingEntity,
                    area_landmark: e.target.value,
                  })
                }
                placeholder="Area / City (e.g. Civil Lines)"
                className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              />
              <input
                value={editingEntity.phone}
                onChange={(e) =>
                  setEditingEntity({ ...editingEntity, phone: e.target.value })
                }
                placeholder="Phone"
                className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              />
            </div>
            <input
              value={editingEntity.aliases_csv}
              onChange={(e) =>
                setEditingEntity({
                  ...editingEntity,
                  aliases_csv: e.target.value,
                })
              }
              placeholder="Voice Aliases (comma-separated)"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
            />
            <textarea
              rows={2}
              value={editingEntity.notes}
              onChange={(e) =>
                setEditingEntity({ ...editingEntity, notes: e.target.value })
              }
              placeholder="Notes (syncs to Zoho if linked)"
              className="w-full p-3 rounded-lg border border-stone-300 text-sm"
            />
          </div>
        )}

        {editingEntity.kind === "vendor" && (
          <div className="space-y-2.5">
            <input
              value={editingEntity.canonical_name}
              onChange={(e) =>
                setEditingEntity({
                  ...editingEntity,
                  canonical_name: e.target.value,
                })
              }
              placeholder="Vendor / Contractor Name *"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              required
            />
            <div className="grid grid-cols-2 gap-2">
              <select
                value={editingEntity.vendor_kind}
                onChange={(e) =>
                  setEditingEntity({
                    ...editingEntity,
                    vendor_kind: e.target.value,
                  })
                }
                className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm bg-white"
              >
                <option value="supplier">Material Supplier</option>
                <option value="contractor">Piece-Rate Contractor</option>
              </select>
              <input
                value={editingEntity.specialty}
                onChange={(e) =>
                  setEditingEntity({
                    ...editingEntity,
                    specialty: e.target.value,
                  })
                }
                placeholder="Specialty"
                className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input
                value={editingEntity.phone}
                onChange={(e) =>
                  setEditingEntity({ ...editingEntity, phone: e.target.value })
                }
                placeholder="Phone"
                className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              />
              <input
                value={editingEntity.gstin}
                onChange={(e) =>
                  setEditingEntity({ ...editingEntity, gstin: e.target.value })
                }
                placeholder="GSTIN"
                className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm uppercase"
              />
            </div>
            <input
              value={editingEntity.aliases_csv}
              onChange={(e) =>
                setEditingEntity({
                  ...editingEntity,
                  aliases_csv: e.target.value,
                })
              }
              placeholder="Voice Aliases (comma-separated)"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
            />
            <textarea
              rows={2}
              value={editingEntity.notes}
              onChange={(e) =>
                setEditingEntity({ ...editingEntity, notes: e.target.value })
              }
              placeholder="Notes"
              className="w-full p-3 rounded-lg border border-stone-300 text-sm"
            />
          </div>
        )}

        {editingEntity.kind === "person" && (
          <div className="space-y-2.5">
            <input
              value={editingEntity.full_name}
              onChange={(e) =>
                setEditingEntity({ ...editingEntity, full_name: e.target.value })
              }
              placeholder="Person / Mistri Full Name *"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              required
            />
            <input
              value={editingEntity.hindi_name}
              onChange={(e) =>
                setEditingEntity({ ...editingEntity, hindi_name: e.target.value })
              }
              placeholder="Hindi Name (हिन्दी नाम, e.g. प्रकाश जी)"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
            />
            <div className="grid grid-cols-2 gap-2">
              <select
                value={editingEntity.person_type}
                onChange={(e) =>
                  setEditingEntity({
                    ...editingEntity,
                    person_type: e.target.value,
                  })
                }
                className="min-h-[44px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white"
              >
                <option value="salaried_karigar">Salaried Karigar / Mistri</option>
                <option value="contractor_mistri">Contractor Mistri</option>
                <option value="operator">Office Staff</option>
              </select>
              <input
                value={editingEntity.phone}
                onChange={(e) =>
                  setEditingEntity({ ...editingEntity, phone: e.target.value })
                }
                placeholder="WhatsApp Phone"
                className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              />
            </div>
            <input
              value={editingEntity.role_tags_csv}
              onChange={(e) =>
                setEditingEntity({
                  ...editingEntity,
                  role_tags_csv: e.target.value,
                })
              }
              placeholder="Role Tags (e.g. mistri, estimator, qc)"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
            />
            <input
              value={editingEntity.aliases_csv}
              onChange={(e) =>
                setEditingEntity({
                  ...editingEntity,
                  aliases_csv: e.target.value,
                })
              }
              placeholder="Nicknames / Voice Aliases (comma-separated)"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
            />
            <input
              value={editingEntity.payout_aliases_csv}
              onChange={(e) =>
                setEditingEntity({
                  ...editingEntity,
                  payout_aliases_csv: e.target.value,
                })
              }
              placeholder="Bank Account Holder / Family Payee Name (e.g. Ruksar Bano)"
              className="w-full min-h-[44px] px-3 rounded-lg border border-tfc-blush-border bg-tfc-blush/40 text-sm"
            />
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 items-center">
              <input
                type="number"
                min="0"
                step="100"
                value={editingEntity.monthly_salary_inr}
                onChange={(e) =>
                  setEditingEntity({
                    ...editingEntity,
                    monthly_salary_inr: e.target.value,
                  })
                }
                placeholder="Monthly Salary (₹)"
                className="w-full min-h-[44px] px-3 rounded-lg border border-emerald-300 bg-emerald-50/30 text-sm tabular-nums"
              />
              <div className="text-xs text-stone-600 px-1 tabular-nums">
                Hourly Rate (÷240):{" "}
                <b>
                  {formatINR(
                    Number(editingEntity.monthly_salary_inr || 0) / 240
                  )}
                  /hr
                </b>
              </div>
            </div>
            <div className="p-2.5 rounded-lg border border-stone-200 bg-stone-50 space-y-1.5 text-xs">
              <div className="font-bold text-stone-700">Portal Access</div>
              <div className="flex flex-wrap gap-3">
                <label className="flex items-center gap-1.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(editingEntity.can_login_prod)}
                    onChange={(e) =>
                      setEditingEntity({
                        ...editingEntity,
                        can_login_prod: e.target.checked,
                      })
                    }
                    className="w-4 h-4 accent-tfc-oxblood"
                  />
                  <span>Production &amp; Stock</span>
                </label>
                <label className="flex items-center gap-1.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(editingEntity.can_login_munim)}
                    onChange={(e) =>
                      setEditingEntity({
                        ...editingEntity,
                        can_login_munim: e.target.checked,
                      })
                    }
                    className="w-4 h-4 accent-tfc-oxblood"
                  />
                  <span>Munim Finance</span>
                </label>
                <label className="flex items-center gap-1.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(editingEntity.can_login_attendance)}
                    onChange={(e) =>
                      setEditingEntity({
                        ...editingEntity,
                        can_login_attendance: e.target.checked,
                      })
                    }
                    className="w-4 h-4 accent-tfc-oxblood"
                  />
                  <span>Attendance Portal</span>
                </label>
                <label className="flex items-center gap-1.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(editingEntity.track_attendance)}
                    onChange={(e) =>
                      setEditingEntity({
                        ...editingEntity,
                        track_attendance: e.target.checked,
                      })
                    }
                    className="w-4 h-4 accent-tfc-oxblood"
                  />
                  <span>Track on Attendance Register</span>
                </label>
              </div>
            </div>
          </div>
        )}

        <div className="flex items-center justify-between gap-2 pt-2 border-t border-stone-100">
          {!confirmArchive ? (
            <button
              type="button"
              onClick={() => setConfirmArchive(true)}
              className="min-h-[42px] px-3 rounded-lg border border-rose-200 bg-rose-50 text-rose-700 text-xs font-semibold flex items-center gap-1"
            >
              <Archive className="w-3.5 h-3.5" />
              <span>Archive</span>
            </button>
          ) : (
            <button
              type="button"
              disabled={savingEdit}
              onClick={handleArchiveEntity}
              className="min-h-[42px] px-3 rounded-lg bg-rose-700 text-white text-xs font-bold flex items-center gap-1.5 disabled:opacity-60"
            >
              {savingEdit && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>{savingEdit ? "Archiving..." : "Confirm Archive"}</span>
            </button>
          )}

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setEditingEntity(null)}
              className="min-h-[42px] px-3.5 rounded-lg border border-stone-300 text-xs font-semibold text-stone-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={savingEdit}
              className="min-h-[42px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center gap-1.5 disabled:opacity-60 transition"
            >
              {savingEdit && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>{savingEdit ? "Saving..." : "Save Changes"}</span>
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
