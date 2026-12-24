import { Archive, Loader2 } from "lucide-react";
import { formatINR } from "../../lib/format";
import Field from "../ui/Field";
import ModalShell from "../ui/ModalShell";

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
    <ModalShell
      open={Boolean(editingEntity)}
      onClose={() => setEditingEntity(null)}
      title={`Edit ${editingEntity.kind}`}
      align="center"
      maxWidth="max-w-md"
      onSubmit={handleSaveEntityEdit}
      footerClassName="justify-between"
      footer={
        <>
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
              className="min-h-[42px] px-3.5 rounded-lg border border-stone-300 bg-white text-xs font-semibold text-stone-700"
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
        </>
      }
    >

        {editingEntity.kind === "customer" && (
          <div className="space-y-2.5">
            <Field label="Customer Full Name" required>
              <input
                value={editingEntity.full_name}
                onChange={(e) =>
                  setEditingEntity({ ...editingEntity, full_name: e.target.value })
                }
                placeholder="Customer Full Name *"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                required
              />
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Area / City">
                <input
                  value={editingEntity.area_landmark}
                  onChange={(e) =>
                    setEditingEntity({
                      ...editingEntity,
                      area_landmark: e.target.value,
                    })
                  }
                  placeholder="Area / City (e.g. Civil Lines)"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                />
              </Field>
              <Field label="Phone">
                <input
                  value={editingEntity.phone}
                  onChange={(e) =>
                    setEditingEntity({ ...editingEntity, phone: e.target.value })
                  }
                  placeholder="Phone"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm tabular-nums"
                />
              </Field>
            </div>
            <Field label="Voice Aliases">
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
            </Field>
            <Field label="Notes">
              <textarea
                rows={2}
                value={editingEntity.notes}
                onChange={(e) =>
                  setEditingEntity({ ...editingEntity, notes: e.target.value })
                }
                placeholder="Notes (syncs to Zoho if linked)"
                className="w-full p-3 rounded-lg border border-stone-300 text-sm"
              />
            </Field>
          </div>
        )}

        {editingEntity.kind === "vendor" && (
          <div className="space-y-2.5">
            <Field label="Vendor / Contractor Name" required>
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
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Vendor Type">
                <select
                  value={editingEntity.vendor_kind}
                  onChange={(e) =>
                    setEditingEntity({
                      ...editingEntity,
                      vendor_kind: e.target.value,
                    })
                  }
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm bg-white"
                >
                  <option value="supplier">Material Supplier</option>
                  <option value="contractor">Piece-Rate Contractor</option>
                </select>
              </Field>
              <Field label="Specialty">
                <input
                  value={editingEntity.specialty}
                  onChange={(e) =>
                    setEditingEntity({
                      ...editingEntity,
                      specialty: e.target.value,
                    })
                  }
                  placeholder="Specialty"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                />
              </Field>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Phone">
                <input
                  value={editingEntity.phone}
                  onChange={(e) =>
                    setEditingEntity({ ...editingEntity, phone: e.target.value })
                  }
                  placeholder="Phone"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm tabular-nums"
                />
              </Field>
              <Field label="GSTIN">
                <input
                  value={editingEntity.gstin}
                  onChange={(e) =>
                    setEditingEntity({ ...editingEntity, gstin: e.target.value })
                  }
                  placeholder="GSTIN"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm uppercase"
                />
              </Field>
            </div>
            <Field label="Voice Aliases">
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
            </Field>
            <label className="flex items-center gap-3 min-h-[44px] px-3 rounded-lg border border-stone-200 bg-stone-50 cursor-pointer text-xs font-medium text-stone-800">
              <input
                type="checkbox"
                checked={Boolean(editingEntity.tracks_inventory)}
                onChange={(e) =>
                  setEditingEntity({
                    ...editingEntity,
                    tracks_inventory: e.target.checked,
                  })
                }
                className="w-4 h-4 accent-tfc-oxblood shrink-0"
              />
              <span>
                Inventory Supplier (tracked via Stock — exclude untagged payouts from Assign Expenses)
              </span>
            </label>
            <Field label="Default Bill / Cash Split" hint="Bill % / Cash % on pre-GST amount">
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={
                    [100, 60, 50, 40].includes(Number(editingEntity.default_bill_split_pct ?? 100))
                      ? String(editingEntity.default_bill_split_pct ?? 100)
                      : "custom"
                  }
                  onChange={(e) => {
                    const v = e.target.value;
                    setEditingEntity({
                      ...editingEntity,
                      default_bill_split_pct: v === "custom" ? 70 : Number(v),
                      split_custom_open: v === "custom",
                    });
                  }}
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm bg-white"
                >
                  <option value="100">100% Full Bill</option>
                  <option value="60">60% Bill / 40% Cash</option>
                  <option value="50">50% Bill / 50% Cash</option>
                  <option value="40">40% Bill / 60% Cash</option>
                  <option value="custom">Custom %</option>
                </select>
                {(editingEntity.split_custom_open ||
                  ![100, 60, 50, 40].includes(Number(editingEntity.default_bill_split_pct ?? 100))) && (
                  <input
                    type="number"
                    min="1"
                    max="99"
                    value={editingEntity.default_bill_split_pct ?? 70}
                    onChange={(e) =>
                      setEditingEntity({
                        ...editingEntity,
                        default_bill_split_pct: e.target.value === "" ? "" : Number(e.target.value),
                      })
                    }
                    placeholder="Bill % (1–99)"
                    className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm tabular-nums"
                  />
                )}
              </div>
            </Field>
            <Field label="Notes">
              <textarea
                rows={2}
                value={editingEntity.notes}
                onChange={(e) =>
                  setEditingEntity({ ...editingEntity, notes: e.target.value })
                }
                placeholder="Notes"
                className="w-full p-3 rounded-lg border border-stone-300 text-sm"
              />
            </Field>
          </div>
        )}

        {editingEntity.kind === "person" && (
          <div className="space-y-2.5">
            <Field label="Person / Mistri Full Name" required>
              <input
                value={editingEntity.full_name}
                onChange={(e) =>
                  setEditingEntity({ ...editingEntity, full_name: e.target.value })
                }
                placeholder="Person / Mistri Full Name *"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                required
              />
            </Field>
            <Field label="Hindi Name">
              <input
                value={editingEntity.hindi_name}
                onChange={(e) =>
                  setEditingEntity({ ...editingEntity, hindi_name: e.target.value })
                }
                placeholder="Hindi Name (हिन्दी नाम, e.g. प्रकाश जी)"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              />
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Person Type">
                <select
                  value={editingEntity.person_type}
                  onChange={(e) =>
                    setEditingEntity({
                      ...editingEntity,
                      person_type: e.target.value,
                    })
                  }
                  className="w-full min-h-[44px] px-2.5 rounded-lg border border-stone-300 text-xs bg-white"
                >
                  <option value="salaried_karigar">Salaried Karigar / Mistri</option>
                  <option value="contractor_mistri">Contractor Mistri</option>
                  <option value="operator">Office Staff</option>
                </select>
              </Field>
              <Field label="WhatsApp Phone">
                <input
                  value={editingEntity.phone}
                  onChange={(e) =>
                    setEditingEntity({ ...editingEntity, phone: e.target.value })
                  }
                  placeholder="WhatsApp Phone"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm tabular-nums"
                />
              </Field>
            </div>
            <Field label="Role Tags">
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
            </Field>
            <Field label="Nicknames / Voice Aliases">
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
            </Field>
            <Field label="Bank Account Holder / Family Payee">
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
            </Field>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 items-end">
              <Field label="Monthly Salary (₹)">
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
              </Field>
              <div className="text-xs text-stone-600 px-1 pb-2.5 tabular-nums">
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
    </ModalShell>
  );
}
