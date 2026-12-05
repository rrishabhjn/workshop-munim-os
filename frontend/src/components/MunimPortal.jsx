import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { apiFetch, parseErrorMessage } from "../lib/api";
import { toast } from "../lib/toast";
import SiteLaborTab from "./SiteLaborTab";
import DirectoryEditModal from "./munim/DirectoryEditModal";
import MasterDirectoryTab from "./munim/MasterDirectoryTab";
import MunimLedgerTab from "./munim/MunimLedgerTab";
import OwnerPulseTab from "./munim/OwnerPulseTab";

function csvToArray(val) {
  return (val || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export default function MunimPortal({ munimData, onRefresh }) {
  const [subTab, setSubTab] = useState("pulse");
  const [syncing, setSyncing] = useState(false);

  // Quick-add mode ("vendor" | "customer")
  const [addMode, setAddMode] = useState("vendor");
  const [vendorName, setVendorName] = useState("");
  const [vendorKind, setVendorKind] = useState("supplier");
  const [vendorSpec, setVendorSpec] = useState("");
  const [vendorPhone, setVendorPhone] = useState("");
  const [vendorGstin, setVendorGstin] = useState("");

  const [custName, setCustName] = useState("");
  const [custArea, setCustArea] = useState("");
  const [custPhone, setCustPhone] = useState("");

  const [dirSearch, setDirSearch] = useState("");
  const [editingEntity, setEditingEntity] = useState(null); // { kind: 'customer'|'vendor'|'person', data: {...} }
  const [savingEdit, setSavingEdit] = useState(false);
  const [busyAddVendor, setBusyAddVendor] = useState(false);
  const [busyAddCustomer, setBusyAddCustomer] = useState(false);
  const [searchingArchive, setSearchingArchive] = useState(false);
  const [confirmArchive, setConfirmArchive] = useState(false);

  const [archiveQuery, setArchiveQuery] = useState("");
  const [archiveRows, setArchiveRows] = useState([]);

  const [ledgerRows, setLedgerRows] = useState([]);
  const [ledgerLoading, setLedgerLoading] = useState(false);
  const [ledgerError, setLedgerError] = useState("");
  const [ledgerSearch, setLedgerSearch] = useState("");
  const [ledgerAppliedSearch, setLedgerAppliedSearch] = useState("");
  const [ledgerAccount, setLedgerAccount] = useState("");
  const [ledgerType, setLedgerType] = useState("");

  async function loadLedger({
    account = ledgerAccount,
    q = ledgerAppliedSearch,
    entryType = ledgerType,
    force = false,
  } = {}) {
    setLedgerLoading(true);
    setLedgerError("");
    try {
      const qs = new URLSearchParams({ limit: "80" });
      if (account) qs.set("account", account);
      if (q && q.trim()) qs.set("q", q.trim());
      if (entryType) qs.set("entry_type", entryType);
      if (force) qs.set("force", "1");
      const res = await apiFetch(`/api/munim/ledger?${qs.toString()}`);
      setLedgerRows(res?.transactions || []);
    } catch (err) {
      setLedgerError(err?.message || "Failed to load ledger");
    } finally {
      setLedgerLoading(false);
    }
  }

  useEffect(() => {
    if (subTab === "ledger") {
      loadLedger({
        account: ledgerAccount,
        q: ledgerAppliedSearch,
        entryType: ledgerType,
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [subTab, ledgerAccount, ledgerType, ledgerAppliedSearch]);

  function openLedgerForAccount(accDisplayName) {
    setLedgerAccount(accDisplayName || "");
    setLedgerType("");
    setLedgerSearch("");
    setLedgerAppliedSearch("");
    setSubTab("ledger");
  }

  const accounts = munimData?.payment_accounts || [];
  const pnlRows = munimData?.project_pnl || [];
  const customers = munimData?.customers || [];
  const vendors = munimData?.vendors || [];
  const people = munimData?.people || [];

  const cashGalla = accounts.filter((a) => a.account_kind === "cash_galla");
  const floats = accounts.filter((a) => a.account_kind === "supervisor_float");
  const banks = accounts.filter(
    (a) => !["cash_galla", "supervisor_float"].includes(a.account_kind)
  );

  const qLow = dirSearch.trim().toLowerCase();
  const filteredCustomers = customers.filter(
    (c) =>
      !qLow ||
      [c.full_name, c.area_landmark, c.phone, ...(c.aliases || [])]
        .filter(Boolean)
        .join(" ")
        .toLowerCase()
        .includes(qLow)
  );
  const filteredVendors = vendors.filter(
    (v) =>
      !qLow ||
      [v.canonical_name, v.specialty, v.phone, v.gstin, ...(v.aliases || [])]
        .filter(Boolean)
        .join(" ")
        .toLowerCase()
        .includes(qLow)
  );
  const filteredPeople = people.filter(
    (p) =>
      !qLow ||
      [
        p.full_name,
        p.phone,
        ...(p.aliases || []),
        ...(p.payout_aliases || []),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase()
        .includes(qLow)
  );

  async function handleSyncZoho() {
    setSyncing(true);
    try {
      await apiFetch("/api/munim/sync-zoho", { method: "POST" });
      toast.success("Zoho pulse synced");
      await onRefresh();
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed syncing Zoho balances."));
    } finally {
      setSyncing(false);
    }
  }

  async function handleAddVendor(e) {
    e.preventDefault();
    const name = vendorName.trim();
    if (!name) return;
    setBusyAddVendor(true);
    try {
      await apiFetch("/api/munim/vendors", {
        method: "POST",
        body: JSON.stringify({
          canonical_name: name,
          vendor_kind: vendorKind,
          specialty: vendorSpec.trim() || null,
          phone: vendorPhone.trim() || null,
          gstin: vendorGstin.trim() || null,
        }),
      });
      setVendorName("");
      setVendorSpec("");
      setVendorPhone("");
      setVendorGstin("");
      toast.success(`Saved vendor: ${name}`);
      await onRefresh();
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed saving vendor."));
    } finally {
      setBusyAddVendor(false);
    }
  }

  async function handleAddCustomer(e) {
    e.preventDefault();
    const name = custName.trim();
    if (!name) return;
    setBusyAddCustomer(true);
    try {
      await apiFetch("/api/munim/customers", {
        method: "POST",
        body: JSON.stringify({
          full_name: name,
          area_landmark: custArea.trim() || null,
          phone: custPhone.trim() || null,
        }),
      });
      setCustName("");
      setCustArea("");
      setCustPhone("");
      toast.success(`Saved customer: ${name}`);
      await onRefresh();
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed saving customer."));
    } finally {
      setBusyAddCustomer(false);
    }
  }

  function openEditModal(kind, row) {
    setConfirmArchive(false);
    if (kind === "customer") {
      setEditingEntity({
        kind,
        id: row.id,
        full_name: row.full_name || "",
        area_landmark: row.area_landmark || "",
        phone: row.phone || "",
        aliases_csv: (row.aliases || []).join(", "),
        notes: row.notes || "",
      });
    } else if (kind === "vendor") {
      setEditingEntity({
        kind,
        id: row.id,
        canonical_name: row.canonical_name || "",
        vendor_kind: row.vendor_kind || "supplier",
        specialty: row.specialty || "",
        phone: row.phone || "",
        gstin: row.gstin || "",
        aliases_csv: (row.aliases || []).join(", "),
        notes: row.notes || "",
      });
    } else {
      setEditingEntity({
        kind: "person",
        id: row.id,
        full_name: row.full_name || "",
        hindi_name: row.hindi_name || "",
        person_type: row.person_type || "salaried_karigar",
        role_tags_csv: (row.role_tags || []).join(", "),
        phone: row.phone || "",
        aliases_csv: (row.aliases || []).join(", "),
        payout_aliases_csv: (row.payout_aliases || []).join(", "),
        monthly_salary_inr: row.monthly_salary_inr ?? "",
        can_login_prod: row.can_login_prod !== false,
        can_login_munim: row.can_login_munim === true,
        can_login_attendance: row.can_login_attendance === true,
        track_attendance: row.track_attendance ?? row.person_type === "salaried_karigar",
      });
    }
  }

  async function handleSaveEntityEdit(e) {
    e.preventDefault();
    if (!editingEntity) return;
    setSavingEdit(true);
    try {
      const { kind, id } = editingEntity;
      if (kind === "customer") {
        await apiFetch(`/api/munim/customers/${id}`, {
          method: "PATCH",
          body: JSON.stringify({
            full_name: editingEntity.full_name.trim(),
            area_landmark: editingEntity.area_landmark.trim(),
            phone: editingEntity.phone.trim(),
            aliases: csvToArray(editingEntity.aliases_csv),
            notes: editingEntity.notes.trim(),
          }),
        });
      } else if (kind === "vendor") {
        await apiFetch(`/api/munim/vendors/${id}`, {
          method: "PATCH",
          body: JSON.stringify({
            canonical_name: editingEntity.canonical_name.trim(),
            vendor_kind: editingEntity.vendor_kind,
            specialty: editingEntity.specialty.trim(),
            phone: editingEntity.phone.trim(),
            gstin: editingEntity.gstin.trim().toUpperCase(),
            aliases: csvToArray(editingEntity.aliases_csv),
            notes: editingEntity.notes.trim(),
          }),
        });
      } else {
        await apiFetch(`/api/munim/people/${id}`, {
          method: "PATCH",
          body: JSON.stringify({
            full_name: editingEntity.full_name.trim(),
            hindi_name: editingEntity.hindi_name.trim(),
            person_type: editingEntity.person_type,
            role_tags: csvToArray(editingEntity.role_tags_csv),
            phone: editingEntity.phone.trim(),
            aliases: csvToArray(editingEntity.aliases_csv),
            payout_aliases: csvToArray(editingEntity.payout_aliases_csv),
            monthly_salary_inr:
              editingEntity.monthly_salary_inr === ""
                ? 0
                : Number(editingEntity.monthly_salary_inr),
            can_login_prod: Boolean(editingEntity.can_login_prod),
            can_login_munim: Boolean(editingEntity.can_login_munim),
            can_login_attendance: Boolean(editingEntity.can_login_attendance),
            track_attendance: Boolean(editingEntity.track_attendance),
          }),
        });
      }
      setEditingEntity(null);
      toast.success("Saved changes");
      await onRefresh();
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed saving changes."));
    } finally {
      setSavingEdit(false);
    }
  }

  async function handleArchiveEntity() {
    if (!editingEntity) return;
    setSavingEdit(true);
    try {
      const endpointMap = {
        customer: `/api/munim/customers/${editingEntity.id}`,
        vendor: `/api/munim/vendors/${editingEntity.id}`,
        person: `/api/munim/people/${editingEntity.id}`,
      };
      await apiFetch(endpointMap[editingEntity.kind], {
        method: "PATCH",
        body: JSON.stringify({ is_active: false }),
      });
      setEditingEntity(null);
      toast.success("Archived record");
      await onRefresh();
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed archiving record."));
    } finally {
      setSavingEdit(false);
    }
  }

  async function handleSearchArchive(e) {
    e.preventDefault();
    setSearchingArchive(true);
    try {
      const res = await apiFetch(
        `/api/archive?q=${encodeURIComponent(archiveQuery.trim())}`
      );
      setArchiveRows(res || []);
    } catch (err) {
      toast.error(parseErrorMessage(err, "Archive search failed."));
    } finally {
      setSearchingArchive(false);
    }
  }

  return (
    <div className="space-y-5 pb-28">
      {/* Sub-navigation */}
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-1.5 flex-wrap">
          <button
            onClick={() => setSubTab("pulse")}
            className={`min-h-[44px] px-4 rounded-full text-xs font-bold ${
              subTab === "pulse"
                ? "bg-tfc-oxblood text-tfc-linen shadow-sm"
                : "bg-white border border-stone-200 text-stone-700"
            }`}
          >
            Owner Pulse (Zoho Mirror)
          </button>
          <button
            onClick={() => setSubTab("ledger")}
            className={`min-h-[44px] px-4 rounded-full text-xs font-bold ${
              subTab === "ledger"
                ? "bg-tfc-oxblood text-tfc-linen shadow-sm"
                : "bg-white border border-stone-200 text-stone-700"
            }`}
          >
            Ledger / Passbook
          </button>
          <button
            onClick={() => setSubTab("directory")}
            className={`min-h-[44px] px-4 rounded-full text-xs font-bold ${
              subTab === "directory"
                ? "bg-tfc-oxblood text-tfc-linen shadow-sm"
                : "bg-white border border-stone-200 text-stone-700"
            }`}
          >
            Shared Master Directory &amp; Archive
          </button>
          <button
            onClick={() => setSubTab("labor")}
            className={`min-h-[44px] px-4 rounded-full text-xs font-bold ${
              subTab === "labor"
                ? "bg-tfc-oxblood text-tfc-linen shadow-sm"
                : "bg-white border border-stone-200 text-stone-700"
            }`}
          >
            👷 Site Labor
          </button>
        </div>

        <button
          onClick={handleSyncZoho}
          disabled={syncing}
          className="min-h-[42px] px-3.5 rounded-xl bg-white border border-stone-300 text-xs font-semibold text-stone-800 flex items-center gap-1.5"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${syncing ? "animate-spin" : ""}`} />
          <span>{syncing ? "Syncing Zoho..." : "Sync Zoho Balances"}</span>
        </button>
      </div>

      {subTab === "pulse" ? (
        <OwnerPulseTab
          cashGalla={cashGalla}
          floats={floats}
          banks={banks}
          pnlRows={pnlRows}
          openLedgerForAccount={openLedgerForAccount}
        />
      ) : subTab === "ledger" ? (
        <MunimLedgerTab
          ledgerSearch={ledgerSearch}
          setLedgerSearch={setLedgerSearch}
          setLedgerAppliedSearch={setLedgerAppliedSearch}
          ledgerAccount={ledgerAccount}
          setLedgerAccount={setLedgerAccount}
          accounts={accounts}
          ledgerLoading={ledgerLoading}
          loadLedger={loadLedger}
          ledgerType={ledgerType}
          setLedgerType={setLedgerType}
          ledgerRows={ledgerRows}
          ledgerError={ledgerError}
        />
      ) : subTab === "labor" ? (
        <SiteLaborTab people={people} onMutated={onRefresh} />
      ) : (
        <MasterDirectoryTab
          addMode={addMode}
          setAddMode={setAddMode}
          vendorName={vendorName}
          setVendorName={setVendorName}
          vendorKind={vendorKind}
          setVendorKind={setVendorKind}
          vendorSpec={vendorSpec}
          setVendorSpec={setVendorSpec}
          vendorPhone={vendorPhone}
          setVendorPhone={setVendorPhone}
          vendorGstin={vendorGstin}
          setVendorGstin={setVendorGstin}
          busyAddVendor={busyAddVendor}
          handleAddVendor={handleAddVendor}
          custName={custName}
          setCustName={setCustName}
          custArea={custArea}
          setCustArea={setCustArea}
          custPhone={custPhone}
          setCustPhone={setCustPhone}
          busyAddCustomer={busyAddCustomer}
          handleAddCustomer={handleAddCustomer}
          dirSearch={dirSearch}
          setDirSearch={setDirSearch}
          filteredCustomers={filteredCustomers}
          filteredVendors={filteredVendors}
          filteredPeople={filteredPeople}
          openEditModal={openEditModal}
          archiveQuery={archiveQuery}
          setArchiveQuery={setArchiveQuery}
          searchingArchive={searchingArchive}
          handleSearchArchive={handleSearchArchive}
          archiveRows={archiveRows}
        />
      )}

      <DirectoryEditModal
        editingEntity={editingEntity}
        setEditingEntity={setEditingEntity}
        confirmArchive={confirmArchive}
        setConfirmArchive={setConfirmArchive}
        savingEdit={savingEdit}
        handleSaveEntityEdit={handleSaveEntityEdit}
        handleArchiveEntity={handleArchiveEntity}
      />
    </div>
  );
}
