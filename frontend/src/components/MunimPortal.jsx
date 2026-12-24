import { useEffect, useRef, useState } from "react";
import { Activity, BookOpen, HardHat, PieChart, RefreshCw, Users } from "lucide-react";
import { apiFetch, parseErrorMessage } from "../lib/api";
import { matchesSearchQuery } from "../lib/search";
import { toast } from "../lib/toast";
import SiteLaborTab from "./SiteLaborTab";
import SubNavTabs from "./ui/SubNavTabs";
import AssignExpenseModal from "./munim/AssignExpenseModal";
import DirectoryEditModal from "./munim/DirectoryEditModal";
import MasterDirectoryTab from "./munim/MasterDirectoryTab";
import MunimLedgerTab from "./munim/MunimLedgerTab";
import OwnerPulseTab from "./munim/OwnerPulseTab";
import SitePnlTab from "./munim/SitePnlTab";
import { resolvePresetRange } from "./munim/ledgerDatePresets";

function csvToArray(val) {
  return (val || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export default function MunimPortal({ munimData, onRefresh, onOpenNeedsInfo }) {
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
  const [ledgerLoadingMore, setLedgerLoadingMore] = useState(false);
  const [ledgerError, setLedgerError] = useState("");
  const [ledgerSearch, setLedgerSearch] = useState("");
  const [ledgerDebouncedSearch, setLedgerDebouncedSearch] = useState("");
  const [ledgerAccount, setLedgerAccount] = useState("");
  const [ledgerType, setLedgerType] = useState("");
  const [ledgerPreset, setLedgerPreset] = useState("current_fy");
  const [ledgerDateFrom, setLedgerDateFrom] = useState(
    () => resolvePresetRange("current_fy").dateFrom
  );
  const [ledgerDateTo, setLedgerDateTo] = useState(
    () => resolvePresetRange("current_fy").dateTo
  );
  const [ledgerMeta, setLedgerMeta] = useState({
    total_matched: 0,
    truncated: false,
    has_more_zoho: false,
    total_in_inr: null,
    total_out_inr: null,
  });
  const [ledgerPending, setLedgerPending] = useState([]);
  const [ledgerAssignTarget, setLedgerAssignTarget] = useState(null);
  const [ledgerAssignOrders, setLedgerAssignOrders] = useState([]);
  const ledgerSeqRef = useRef(0);
  const skipNextLedgerEffectRef = useRef(false);

  async function loadLedger({
    account = ledgerAccount,
    q = ledgerDebouncedSearch,
    entryType = ledgerType,
    dateFrom = ledgerDateFrom,
    dateTo = ledgerDateTo,
    offset = 0,
    append = false,
    force = false,
  } = {}) {
    const seq = ++ledgerSeqRef.current;
    if (append) {
      setLedgerLoadingMore(true);
    } else {
      setLedgerLoading(true);
    }
    setLedgerError("");
    try {
      const qs = new URLSearchParams({ limit: "80" });
      if (offset > 0) qs.set("offset", String(offset));
      if (account) qs.set("account", account);
      if (q && q.trim()) qs.set("q", q.trim());
      if (entryType) qs.set("entry_type", entryType);
      if (dateFrom) qs.set("date_from", dateFrom);
      if (dateTo) qs.set("date_to", dateTo);
      if (force) qs.set("force", "1");
      const res = await apiFetch(`/api/munim/ledger?${qs.toString()}`);
      if (seq !== ledgerSeqRef.current) return;
      const txRows = res?.transactions || [];
      setLedgerRows((prev) => (append ? [...prev, ...txRows] : txRows));
      setLedgerMeta({
        total_matched:
          typeof res?.total_matched === "number"
            ? res.total_matched
            : append
            ? offset + txRows.length
            : txRows.length,
        truncated: Boolean(res?.truncated),
        has_more_zoho: Boolean(res?.has_more_zoho),
        total_in_inr: typeof res?.total_in_inr === "number" ? res.total_in_inr : null,
        total_out_inr: typeof res?.total_out_inr === "number" ? res.total_out_inr : null,
      });
      setLedgerPending(Array.isArray(res?.pending_matches) ? res.pending_matches : []);
    } catch (err) {
      if (seq !== ledgerSeqRef.current) return;
      setLedgerError(err?.message || "Failed to load ledger");
    } finally {
      if (seq === ledgerSeqRef.current) {
        setLedgerLoading(false);
        setLedgerLoadingMore(false);
      }
    }
  }

  useEffect(() => {
    const trimmed = ledgerSearch.trim();
    if (trimmed === ledgerDebouncedSearch) return undefined;
    const timer = setTimeout(() => {
      setLedgerDebouncedSearch(trimmed);
    }, 300);
    return () => clearTimeout(timer);
  }, [ledgerSearch, ledgerDebouncedSearch]);

  useEffect(() => {
    if (subTab !== "ledger") return;
    if (skipNextLedgerEffectRef.current) {
      skipNextLedgerEffectRef.current = false;
      return;
    }
    loadLedger({
      account: ledgerAccount,
      q: ledgerDebouncedSearch,
      entryType: ledgerType,
      dateFrom: ledgerDateFrom,
      dateTo: ledgerDateTo,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    subTab,
    ledgerAccount,
    ledgerType,
    ledgerDebouncedSearch,
    ledgerDateFrom,
    ledgerDateTo,
  ]);

  function openLedgerForAccount(accDisplayName) {
    const fyRange = resolvePresetRange("current_fy");
    setLedgerAccount(accDisplayName || "");
    setLedgerType("");
    setLedgerSearch("");
    setLedgerDebouncedSearch("");
    setLedgerPreset("current_fy");
    setLedgerDateFrom(fyRange.dateFrom);
    setLedgerDateTo(fyRange.dateTo);
    setSubTab("ledger");
  }

  function handleSelectLedgerAccount(val) {
    setLedgerAccount(val);
    setLedgerDebouncedSearch(ledgerSearch.trim());
  }

  function handleSelectLedgerType(val) {
    setLedgerType(val);
    setLedgerDebouncedSearch(ledgerSearch.trim());
  }

  function handleSelectLedgerPreset(presetId) {
    setLedgerPreset(presetId);
    setLedgerDebouncedSearch(ledgerSearch.trim());
    if (presetId === "custom") return;
    const range = resolvePresetRange(presetId);
    setLedgerDateFrom(range.dateFrom);
    setLedgerDateTo(range.dateTo);
  }

  function handleChangeLedgerDate(which, val) {
    setLedgerPreset("custom");
    setLedgerDebouncedSearch(ledgerSearch.trim());
    if (which === "from") setLedgerDateFrom(val);
    else setLedgerDateTo(val);
  }

  function handleSubmitLedgerSearch(e) {
    e.preventDefault();
    const trimmed = ledgerSearch.trim();
    if (trimmed !== ledgerDebouncedSearch) {
      setLedgerDebouncedSearch(trimmed);
    } else {
      loadLedger({ q: trimmed });
    }
  }

  function handleClearLedgerSearch() {
    setLedgerSearch("");
    setLedgerDebouncedSearch("");
  }

  function handleRefreshLedger() {
    const trimmed = ledgerSearch.trim();
    if (trimmed !== ledgerDebouncedSearch) {
      skipNextLedgerEffectRef.current = true;
      setLedgerDebouncedSearch(trimmed);
    }
    loadLedger({ q: trimmed, force: true });
  }

  function handleLoadMoreLedger() {
    if (ledgerLoadingMore || ledgerLoading || !ledgerMeta.truncated) return;
    loadLedger({
      q: ledgerSearch.trim(),
      offset: ledgerRows.length,
      append: true,
    });
  }

  async function handleAssignFromLedger(tx) {
    const badge = tx?.site_badge;
    if (!badge?.can_assign) return;
    try {
      const q = await apiFetch("/api/munim/site-expenses/assign-queue");
      setLedgerAssignOrders(q?.orders || []);
      if (badge.mode === "vendor_pool") {
        const pool = (q?.running_vendors || []).find(
          (v) =>
            (badge.vendor_key && v.vendor_key === badge.vendor_key) ||
            (badge.vendor_id && v.vendor_id === badge.vendor_id) ||
            (badge.vendor_name &&
              String(v.vendor_name || "").toLowerCase() ===
                String(badge.vendor_name).toLowerCase())
        );
        if (!pool || Number(pool.unallocated_inr || 0) <= 0.01) {
          toast.info("This vendor pool has no unassigned balance left.");
          return;
        }
        setLedgerAssignTarget({
          mode: "vendor_pool",
          vendor_key: pool.vendor_key,
          vendor_id: pool.vendor_id,
          vendor_name: pool.vendor_name,
          available_inr: Number(pool.unallocated_inr || 0),
          default_bucket: pool.default_bucket || badge.default_bucket || "subcontractor",
          source_account_name: pool.source_account_name || tx.category_or_offset || "",
          payouts: pool.payouts || [],
        });
      } else {
        setLedgerAssignTarget({
          mode: "single_expense",
          zoho_source_type: tx.entry_type === "bill" ? "bill" : "expense",
          zoho_source_id: tx.id,
          party_name: tx.party_name || tx.category_or_offset || "Expense",
          available_inr: Number(badge.remaining_inr ?? tx.amount_inr ?? 0),
          default_bucket: badge.default_bucket || "transport",
          source_account_name: tx.category_or_offset || "",
        });
      }
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed loading assignment pool."));
    }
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

  const filteredCustomers = customers.filter((c) =>
    matchesSearchQuery(dirSearch, [c.full_name, c.area_landmark, c.phone, c.aliases])
  );
  const filteredVendors = vendors.filter((v) =>
    matchesSearchQuery(dirSearch, [
      v.canonical_name,
      v.specialty,
      v.phone,
      v.gstin,
      v.aliases,
    ])
  );
  const filteredPeople = people.filter((p) =>
    matchesSearchQuery(dirSearch, [
      p.full_name,
      p.hindi_name,
      p.phone,
      p.aliases,
      p.payout_aliases,
    ])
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
    if (!name) return false;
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
      return true;
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed saving vendor."));
      return false;
    } finally {
      setBusyAddVendor(false);
    }
  }

  async function handleAddCustomer(e) {
    e.preventDefault();
    const name = custName.trim();
    if (!name) return false;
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
      return true;
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed saving customer."));
      return false;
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
        tracks_inventory: Boolean(row.tracks_inventory),
        default_bill_split_pct: Number(row.default_bill_split_pct || 100),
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
            tracks_inventory: Boolean(editingEntity.tracks_inventory),
            default_bill_split_pct: Math.min(100, Math.max(1, Math.round(Number(editingEntity.default_bill_split_pct || 100)))),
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
      <SubNavTabs
        layout="wrap"
        ariaLabel="Munim sections"
        activeId={subTab}
        onChange={setSubTab}
        tabs={[
          { id: "pulse", label: "Owner Pulse", icon: Activity },
          { id: "pnl", label: "Site P&L", icon: PieChart },
          { id: "ledger", label: "Ledger / Passbook", icon: BookOpen },
          { id: "directory", label: "Master Directory & Archive", icon: Users },
          { id: "labor", label: "Site Labor", icon: HardHat },
        ]}
        rightSlot={
          <button
            type="button"
            onClick={handleSyncZoho}
            disabled={syncing}
            className="min-h-[44px] px-3.5 rounded-lg bg-white border border-stone-300 text-xs font-semibold text-stone-800 flex items-center gap-1.5 disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${syncing ? "animate-spin" : ""}`} />
            <span>{syncing ? "Syncing Zoho..." : "Sync Zoho Balances"}</span>
          </button>
        }
      />

      {subTab === "pulse" ? (
        <OwnerPulseTab
          cashGalla={cashGalla}
          floats={floats}
          banks={banks}
          pnlRows={pnlRows}
          openLedgerForAccount={openLedgerForAccount}
          accountsReceivable={munimData?.accounts_receivable || null}
          accountsPayable={munimData?.accounts_payable || null}
        />
      ) : subTab === "pnl" ? (
        <SitePnlTab onMutated={onRefresh} />
      ) : subTab === "ledger" ? (
        <MunimLedgerTab
          ledgerSearch={ledgerSearch}
          setLedgerSearch={setLedgerSearch}
          activeSearch={ledgerDebouncedSearch}
          onSubmitSearch={handleSubmitLedgerSearch}
          onClearSearch={handleClearLedgerSearch}
          ledgerAccount={ledgerAccount}
          onSelectAccount={handleSelectLedgerAccount}
          accounts={accounts}
          ledgerLoading={ledgerLoading}
          ledgerLoadingMore={ledgerLoadingMore}
          onRefresh={handleRefreshLedger}
          onLoadMore={handleLoadMoreLedger}
          ledgerType={ledgerType}
          onSelectType={handleSelectLedgerType}
          ledgerPreset={ledgerPreset}
          onSelectPreset={handleSelectLedgerPreset}
          ledgerDateFrom={ledgerDateFrom}
          ledgerDateTo={ledgerDateTo}
          onChangeDate={handleChangeLedgerDate}
          ledgerRows={ledgerRows}
          ledgerMeta={ledgerMeta}
          ledgerPending={ledgerPending}
          ledgerError={ledgerError}
          onOpenNeedsInfo={onOpenNeedsInfo}
          onAssignExpense={handleAssignFromLedger}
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

      <AssignExpenseModal
        target={ledgerAssignTarget}
        orders={ledgerAssignOrders}
        onClose={() => setLedgerAssignTarget(null)}
        onSaved={() => {
          loadLedger({ force: true });
          onRefresh?.();
        }}
      />
    </div>
  );
}
