import { Loader2, Pencil, Plus, Search, X } from "lucide-react";
import { formatDate, formatINR } from "../../lib/format";
import { formatPersonType, formatVendorKind } from "../../lib/labels";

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
  return (
    <div className="space-y-5">
      {/* Quick Onboarding Card (Vendor OR Standalone Customer) */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-3 shadow-sm">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setAddMode("vendor")}
              className={`min-h-[38px] px-3.5 rounded-lg text-xs font-bold flex items-center gap-1 ${
                addMode === "vendor"
                  ? "bg-tfc-oxblood text-tfc-linen"
                  : "bg-stone-100 text-stone-700"
              }`}
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Add Vendor / Contractor</span>
            </button>
            <button
              type="button"
              onClick={() => setAddMode("customer")}
              className={`min-h-[38px] px-3.5 rounded-lg text-xs font-bold flex items-center gap-1 ${
                addMode === "customer"
                  ? "bg-tfc-oxblood text-tfc-linen"
                  : "bg-stone-100 text-stone-700"
              }`}
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Add Customer</span>
            </button>
          </div>
          <span className="text-[11px] text-stone-500">
            Tap any record below to edit details, bank aliases, or archive
          </span>
        </div>

        {addMode === "vendor" ? (
          <form onSubmit={handleAddVendor} className="space-y-2.5">
            <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
              <input
                value={vendorName}
                onChange={(e) => setVendorName(e.target.value)}
                placeholder="Vendor Name (e.g. Patel Ply, Manish Cushioning) *"
                className="sm:col-span-2 min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                required
              />
              <select
                value={vendorKind}
                onChange={(e) => setVendorKind(e.target.value)}
                className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm bg-white"
              >
                <option value="supplier">Material Supplier</option>
                <option value="contractor">Piece-Rate Contractor</option>
              </select>
              <button
                type="submit"
                disabled={busyAddVendor}
                className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center justify-center gap-1.5 disabled:opacity-60 transition"
              >
                {busyAddVendor && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                <span>{busyAddVendor ? "Saving..." : "Save Vendor"}</span>
              </button>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <input
                value={vendorSpec}
                onChange={(e) => setVendorSpec(e.target.value)}
                placeholder="Specialty (e.g. Plywood, Hafele)"
                className="min-h-[42px] px-3 rounded-lg border border-stone-200 text-xs"
              />
              <input
                value={vendorPhone}
                onChange={(e) => setVendorPhone(e.target.value)}
                placeholder="Phone (optional)"
                className="min-h-[42px] px-3 rounded-lg border border-stone-200 text-xs"
              />
              <input
                value={vendorGstin}
                onChange={(e) => setVendorGstin(e.target.value)}
                placeholder="GSTIN (optional)"
                className="min-h-[42px] px-3 rounded-lg border border-stone-200 text-xs uppercase"
              />
            </div>
          </form>
        ) : (
          <form
            onSubmit={handleAddCustomer}
            className="grid grid-cols-1 sm:grid-cols-4 gap-2"
          >
            <input
              value={custName}
              onChange={(e) => setCustName(e.target.value)}
              placeholder="Customer Full Name *"
              className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              required
            />
            <input
              value={custArea}
              onChange={(e) => setCustArea(e.target.value)}
              placeholder="Area / City (e.g. Civil Lines, Jaipur)"
              className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
            />
            <input
              value={custPhone}
              onChange={(e) => setCustPhone(e.target.value)}
              placeholder="WhatsApp / Phone"
              className="min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
            />
            <button
              type="submit"
              disabled={busyAddCustomer}
              className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center justify-center gap-1.5 disabled:opacity-60 transition"
            >
              {busyAddCustomer && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>{busyAddCustomer ? "Saving..." : "Save Customer"}</span>
            </button>
          </form>
        )}
      </div>

      {/* Instant Filter Across All 3 Master Lists */}
      <div className="relative">
        <Search className="w-4 h-4 text-stone-400 absolute left-3.5 top-3.5 pointer-events-none" />
        <input
          value={dirSearch}
          onChange={(e) => setDirSearch(e.target.value)}
          placeholder="Filter Customers, Vendors, Mistris, Phone, or Bank Aliases..."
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

      {/* Directory Summary Cards (Tap to Edit!) */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-2">
          <div className="text-xs font-bold uppercase text-stone-500 tabular-nums">
            Customers ({filteredCustomers.length})
          </div>
          <div className="space-y-1.5 max-h-72 overflow-y-auto text-xs">
            {filteredCustomers.length === 0 ? (
              <p className="text-stone-500 py-3 text-center">
                {dirSearch.trim() ? "No matching customers." : "No customers yet."}
              </p>
            ) : (
              filteredCustomers.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => openEditModal("customer", c)}
                  className="w-full text-left p-2.5 rounded-lg bg-stone-50 hover:bg-tfc-blush/70 border border-transparent hover:border-tfc-blush-border transition flex items-start justify-between gap-2"
                >
                  <div>
                    <b>{c.full_name}</b>{" "}
                    {c.area_landmark && (
                      <span className="text-stone-500">({c.area_landmark})</span>
                    )}
                    {c.phone && (
                      <div className="text-[11px] text-stone-500 tabular-nums">{c.phone}</div>
                    )}
                  </div>
                  <Pencil className="w-3.5 h-3.5 text-stone-400 shrink-0 mt-0.5" />
                </button>
              ))
            )}
          </div>
        </div>

        <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-2">
          <div className="text-xs font-bold uppercase text-stone-500 tabular-nums">
            Vendors &amp; Contractors ({filteredVendors.length})
          </div>
          <div className="space-y-1.5 max-h-72 overflow-y-auto text-xs">
            {filteredVendors.length === 0 ? (
              <p className="text-stone-500 py-3 text-center">
                {dirSearch.trim() ? "No matching vendors." : "No vendors yet."}
              </p>
            ) : (
              filteredVendors.map((v) => (
                <button
                  key={v.id}
                  type="button"
                  onClick={() => openEditModal("vendor", v)}
                  className="w-full text-left p-2.5 rounded-lg bg-stone-50 hover:bg-tfc-blush/70 border border-transparent hover:border-tfc-blush-border transition flex items-start justify-between gap-2"
                >
                  <div>
                    <b>{v.canonical_name}</b>{" "}
                    <span className="text-stone-500">• {formatVendorKind(v.vendor_kind)}</span>
                    {(v.specialty || v.phone) && (
                      <div className="text-[11px] text-stone-500 tabular-nums">
                        {[v.specialty, v.phone].filter(Boolean).join(" • ")}
                      </div>
                    )}
                  </div>
                  <Pencil className="w-3.5 h-3.5 text-stone-400 shrink-0 mt-0.5" />
                </button>
              ))
            )}
          </div>
        </div>

        <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-2">
          <div className="text-xs font-bold uppercase text-stone-500 tabular-nums">
            Team, Karigars &amp; Bank Aliases ({filteredPeople.length})
          </div>
          <div className="space-y-1.5 max-h-72 overflow-y-auto text-xs">
            {filteredPeople.length === 0 ? (
              <p className="text-stone-500 py-3 text-center">
                {dirSearch.trim() ? "No matching people." : "No people yet."}
              </p>
            ) : (
              filteredPeople.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => openEditModal("person", p)}
                  className="w-full text-left p-2.5 rounded-lg bg-stone-50 hover:bg-tfc-blush/70 border border-transparent hover:border-tfc-blush-border transition flex items-start justify-between gap-2"
                >
                  <div>
                    <b>{p.full_name}</b>
                    {p.hindi_name ? ` (${p.hindi_name})` : ""}{" "}
                    <span className="text-stone-500">• {formatPersonType(p.person_type)}</span>
                    {Number(p.monthly_salary_inr || 0) > 0 && (
                      <div className="text-[11px] font-semibold text-emerald-800 tabular-nums">
                        Salary: {formatINR(p.monthly_salary_inr)}/mo ({formatINR(Number(p.monthly_salary_inr) / 240)}/hr)
                      </div>
                    )}
                    <div className="flex flex-wrap gap-1 mt-0.5 text-[10px]">
                      {p.can_login_prod !== false && (
                        <span className="px-1.5 py-0.5 rounded bg-stone-200 text-stone-700">Prod</span>
                      )}
                      {p.can_login_munim && (
                        <span className="px-1.5 py-0.5 rounded bg-tfc-blush text-tfc-oxblood">Munim</span>
                      )}
                      {p.can_login_attendance && (
                        <span className="px-1.5 py-0.5 rounded bg-sky-100 text-sky-900">Attend</span>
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
        </div>
      </div>

      {/* Historical Bill Archive Search */}
      <div className="bg-white rounded-lg border border-stone-200 p-4 space-y-3">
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
            className="min-h-[44px] px-4 rounded-lg bg-stone-900 text-white text-xs font-bold flex items-center gap-1.5 disabled:opacity-60"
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
          <div className="space-y-1.5 text-xs">
            {archiveRows.map((a) => (
              <div
                key={a.id}
                className="p-2.5 rounded-lg bg-stone-50 flex justify-between tabular-nums"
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
    </div>
  );
}
