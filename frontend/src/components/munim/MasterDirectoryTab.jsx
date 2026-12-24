import { useState } from "react";
import {
  Loader2,
  Pencil,
  Plus,
  ScrollText,
  Search,
  Truck,
  UserCheck,
  Users,
  X,
} from "lucide-react";
import { formatDate, formatINR } from "../../lib/format";
import { formatPersonType, formatVendorKind } from "../../lib/labels";
import Field from "../ui/Field";
import ModalShell from "../ui/ModalShell";
import StatusBadge from "../ui/StatusBadge";
import SubNavTabs from "../ui/SubNavTabs";

export default function MasterDirectoryTab({
  addMode,
  setAddMode,
  vendorName,
  setVendorName,
  vendorKind,
  setVendorKind,
  vendorSpec,
  setVendorSpec,
  vendorPhone,
  setVendorPhone,
  vendorGstin,
  setVendorGstin,
  busyAddVendor,
  handleAddVendor,
  custName,
  setCustName,
  custArea,
  setCustArea,
  custPhone,
  setCustPhone,
  busyAddCustomer,
  handleAddCustomer,
  dirSearch,
  setDirSearch,
  filteredCustomers,
  filteredVendors,
  filteredPeople,
  openEditModal,
  archiveQuery,
  setArchiveQuery,
  searchingArchive,
  handleSearchArchive,
  archiveRows,
}) {
  const [activeTab, setActiveTab] = useState("customers");
  const [showAddModal, setShowAddModal] = useState(false);

  const isBusyAdd = addMode === "vendor" ? busyAddVendor : busyAddCustomer;

  async function handleModalSubmit(e) {
    const ok = await (addMode === "vendor"
      ? handleAddVendor(e)
      : handleAddCustomer(e));
    if (ok !== false) {
      setShowAddModal(false);
    }
  }

  function handleOpenAddModal() {
    if (activeTab === "customers") setAddMode("customer");
    else if (activeTab === "vendors") setAddMode("vendor");
    setShowAddModal(true);
  }

  return (
    <div className="space-y-4">
      {/* Top Toolbar: Instant Directory Search + Add Button */}
      <div className="flex flex-wrap items-center gap-2">
        {activeTab !== "archive" ? (
          <div className="relative flex-1 min-w-[220px]">
            <Search className="w-4 h-4 text-stone-400 absolute left-3.5 top-3.5 pointer-events-none" />
            <input
              value={dirSearch}
              onChange={(e) => setDirSearch(e.target.value)}
              placeholder="Search Customers, Vendors, Team, Phone, or Bank Aliases..."
              className="w-full min-h-[44px] pl-10 pr-11 rounded-lg border border-stone-300 bg-white text-sm"
            />
            {dirSearch && (
              <button
                type="button"
                aria-label="Clear directory filter"
                onClick={() => setDirSearch("")}
                className="absolute right-0.5 top-0 min-h-[44px] min-w-[44px] flex items-center justify-center text-stone-400 hover:text-stone-700"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>
        ) : (
          <div className="flex-1 text-xs text-stone-500 px-1">
            Search historical supplier bills imported before the Zoho Books cutover.
          </div>
        )}

        <button
          type="button"
          onClick={handleOpenAddModal}
          className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center gap-1.5 shadow-sm transition shrink-0"
        >
          <Plus className="w-4 h-4" />
          <span>Add</span>
        </button>
      </div>

      {/* 4 Full-Page Directory Sections */}
      <SubNavTabs
        layout="grid-4"
        ariaLabel="Master Directory sections"
        activeId={activeTab}
        onChange={setActiveTab}
        tabs={[
          {
            id: "customers",
            label: `Customers (${filteredCustomers.length})`,
            icon: UserCheck,
          },
          {
            id: "vendors",
            label: `Vendors (${filteredVendors.length})`,
            icon: Truck,
          },
          {
            id: "people",
            label: `Team (${filteredPeople.length})`,
            icon: Users,
          },
          {
            id: "archive",
            label: "Legacy Bills",
            icon: ScrollText,
          },
        ]}
      />

      {activeTab === "customers" && (
        <div className="bg-white rounded-lg border border-stone-200 divide-y divide-stone-100 shadow-sm overflow-hidden">
          {filteredCustomers.length === 0 ? (
            <p className="text-xs text-stone-500 py-8 text-center">
              {dirSearch.trim() ? "No matching customers." : "No customers yet."}
            </p>
          ) : (
            filteredCustomers.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => openEditModal("customer", c)}
                className="w-full text-left px-4 py-3 hover:bg-tfc-blush/50 transition flex items-center justify-between gap-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="font-bold text-stone-900">
                    {c.full_name}
                    {c.area_landmark && (
                      <span className="font-normal text-stone-500 ml-1.5">
                        ({c.area_landmark})
                      </span>
                    )}
                  </div>
                  {c.phone && (
                    <div className="text-[11px] text-stone-500 tabular-nums mt-0.5">
                      {c.phone}
                    </div>
                  )}
                </div>
                <Pencil className="w-3.5 h-3.5 text-stone-400 shrink-0" />
              </button>
            ))
          )}
        </div>
      )}

      {activeTab === "vendors" && (
        <div className="bg-white rounded-lg border border-stone-200 divide-y divide-stone-100 shadow-sm overflow-hidden">
          {filteredVendors.length === 0 ? (
            <p className="text-xs text-stone-500 py-8 text-center">
              {dirSearch.trim() ? "No matching vendors." : "No vendors yet."}
            </p>
          ) : (
            filteredVendors.map((v) => (
              <button
                key={v.id}
                type="button"
                onClick={() => openEditModal("vendor", v)}
                className="w-full text-left px-4 py-3 hover:bg-tfc-blush/50 transition flex items-center justify-between gap-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="font-bold text-stone-900 flex items-center gap-1.5 flex-wrap">
                    <span>{v.canonical_name}</span>
                    <span className="font-normal text-stone-500">
                      • {formatVendorKind(v.vendor_kind)}
                    </span>
                    {v.tracks_inventory === true && (
                      <span className="px-2 py-0.5 rounded-full bg-stone-100 border border-stone-200 text-stone-700 text-[10px] font-semibold">
                        📦 Inventory
                      </span>
                    )}
                    {Number(v.default_bill_split_pct || 100) < 100 && (
                      <span className="px-2 py-0.5 rounded-full bg-amber-50 border border-amber-200 text-amber-800 text-[10px] font-semibold tabular-nums">
                        {v.default_bill_split_pct}/{100 - Number(v.default_bill_split_pct)} Split
                      </span>
                    )}
                  </div>
                  {(v.specialty || v.phone) && (
                    <div className="text-[11px] text-stone-500 tabular-nums mt-0.5">
                      {[v.specialty, v.phone].filter(Boolean).join(" • ")}
                    </div>
                  )}
                </div>
                <Pencil className="w-3.5 h-3.5 text-stone-400 shrink-0" />
              </button>
            ))
          )}
        </div>
      )}

      {activeTab === "people" && (
        <div className="bg-white rounded-lg border border-stone-200 divide-y divide-stone-100 shadow-sm overflow-hidden">
          {filteredPeople.length === 0 ? (
            <p className="text-xs text-stone-500 py-8 text-center">
              {dirSearch.trim() ? "No matching team members." : "No people yet."}
            </p>
          ) : (
            filteredPeople.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => openEditModal("person", p)}
                className="w-full text-left px-4 py-3 hover:bg-tfc-blush/50 transition flex items-start justify-between gap-2 text-xs"
              >
                <div className="min-w-0 space-y-1">
                  <div>
                    <b className="text-stone-900">{p.full_name}</b>
                    {p.hindi_name ? ` (${p.hindi_name})` : ""}
                    <span className="text-stone-500 ml-1.5">
                      • {formatPersonType(p.person_type)}
                    </span>
                  </div>
                  {Number(p.monthly_salary_inr || 0) > 0 && (
                    <div className="text-[11px] font-semibold text-emerald-800 tabular-nums">
                      Salary: {formatINR(p.monthly_salary_inr)}/mo (
                      {formatINR(Number(p.monthly_salary_inr) / 240)}/hr)
                    </div>
                  )}
                  <div className="flex flex-wrap gap-1">
                    {p.can_login_prod !== false && (
                      <StatusBadge tone="neutral" size="xs" pill={false}>
                        Prod
                      </StatusBadge>
                    )}
                    {p.can_login_munim && (
                      <StatusBadge tone="brand" size="xs" pill={false}>
                        Munim
                      </StatusBadge>
                    )}
                    {p.can_login_attendance && (
                      <StatusBadge tone="attention" size="xs" pill={false}>
                        Attend
                      </StatusBadge>
                    )}
                  </div>
                  {p.payout_aliases?.length > 0 && (
                    <div className="text-[11px] text-tfc-terracotta">
                      Paid via: {p.payout_aliases.join(", ")}
                    </div>
                  )}
                </div>
                <Pencil className="w-3.5 h-3.5 text-stone-400 shrink-0 mt-0.5" />
              </button>
            ))
          )}
        </div>
      )}

      {activeTab === "archive" && (
        <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-3 shadow-sm">
          <form onSubmit={handleSearchArchive} className="flex gap-2">
            <input
              value={archiveQuery}
              onChange={(e) => setArchiveQuery(e.target.value)}
              placeholder="Search older bills (before Zoho cutover) by party or bill #..."
              className="flex-1 min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
            />
            <button
              type="submit"
              disabled={searchingArchive}
              className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center gap-1.5 disabled:opacity-60 transition"
            >
              {searchingArchive ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Search className="w-4 h-4" />
              )}
              <span>{searchingArchive ? "Searching..." : "Search"}</span>
            </button>
          </form>
          {archiveRows.length > 0 && (
            <div className="divide-y divide-stone-100 border border-stone-200 rounded-lg text-xs">
              {archiveRows.map((a) => (
                <div
                  key={a.id}
                  className="px-3 py-2.5 flex justify-between tabular-nums"
                >
                  <span>
                    <b>{a.party_name}</b> • #{a.invoice_no || "N/A"} (
                    {formatDate(a.doc_date)})
                  </span>
                  <span className="font-bold">{formatINR(a.amount_inr)}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* + Add Vendor / Customer Modal */}
      <ModalShell
        open={showAddModal}
        onClose={() => setShowAddModal(false)}
        title={
          addMode === "vendor" ? "Add Vendor / Contractor" : "Add Customer"
        }
        align="center"
        maxWidth="max-w-lg"
        onSubmit={handleModalSubmit}
        footer={
          <>
            <button
              type="button"
              onClick={() => setShowAddModal(false)}
              className="min-h-[44px] px-4 rounded-lg border border-stone-300 bg-white text-xs font-semibold text-stone-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isBusyAdd}
              className="min-h-[44px] px-5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center justify-center gap-1.5 disabled:opacity-60 transition"
            >
              {isBusyAdd && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>
                {isBusyAdd
                  ? "Saving..."
                  : addMode === "vendor"
                  ? "Save Vendor"
                  : "Save Customer"}
              </span>
            </button>
          </>
        }
      >
        <div className="grid grid-cols-2 gap-1.5 bg-stone-100 p-1 rounded-lg">
          <button
            type="button"
            onClick={() => setAddMode("vendor")}
            className={`min-h-[38px] rounded-md text-xs font-bold transition ${
              addMode === "vendor"
                ? "bg-white text-tfc-oxblood shadow-sm"
                : "text-stone-600"
            }`}
          >
            Vendor / Contractor
          </button>
          <button
            type="button"
            onClick={() => setAddMode("customer")}
            className={`min-h-[38px] rounded-md text-xs font-bold transition ${
              addMode === "customer"
                ? "bg-white text-tfc-oxblood shadow-sm"
                : "text-stone-600"
            }`}
          >
            Customer
          </button>
        </div>

        {addMode === "vendor" ? (
          <div className="space-y-3">
            <Field label="Vendor Name" required>
              <input
                value={vendorName}
                onChange={(e) => setVendorName(e.target.value)}
                placeholder="e.g. Patel Ply, Manish Cushioning"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                required
              />
            </Field>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <Field label="Vendor Type">
                <select
                  value={vendorKind}
                  onChange={(e) => setVendorKind(e.target.value)}
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm bg-white"
                >
                  <option value="supplier">Material Supplier</option>
                  <option value="contractor">Piece-Rate Contractor</option>
                </select>
              </Field>
              <Field label="Specialty">
                <input
                  value={vendorSpec}
                  onChange={(e) => setVendorSpec(e.target.value)}
                  placeholder="e.g. Plywood, Hafele"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                />
              </Field>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <Field label="Phone">
                <input
                  value={vendorPhone}
                  onChange={(e) => setVendorPhone(e.target.value)}
                  placeholder="Optional"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm tabular-nums"
                />
              </Field>
              <Field label="GSTIN">
                <input
                  value={vendorGstin}
                  onChange={(e) => setVendorGstin(e.target.value)}
                  placeholder="Optional"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm uppercase"
                />
              </Field>
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            <Field label="Customer Full Name" required>
              <input
                value={custName}
                onChange={(e) => setCustName(e.target.value)}
                placeholder="Customer Full Name"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                required
              />
            </Field>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <Field label="Area / City">
                <input
                  value={custArea}
                  onChange={(e) => setCustArea(e.target.value)}
                  placeholder="e.g. Civil Lines, Jaipur"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                />
              </Field>
              <Field label="WhatsApp / Phone">
                <input
                  value={custPhone}
                  onChange={(e) => setCustPhone(e.target.value)}
                  placeholder="Optional"
                  className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm tabular-nums"
                />
              </Field>
            </div>
          </div>
        )}
      </ModalShell>
    </div>
  );
}
