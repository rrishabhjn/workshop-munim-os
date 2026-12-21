import { useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Columns3,
  LayoutGrid,
  List,
  Loader2,
  Plus,
  Search,
  X,
} from "lucide-react";
import { apiFetch, parseErrorMessage } from "../lib/api";
import { formatINR } from "../lib/format";
import { matchesSearchQuery } from "../lib/search";
import { toast } from "../lib/toast";
import OrderDetailDrawer from "./OrderDetailDrawer";
import Field from "./ui/Field";
import OrderBoardViews from "./production/OrderBoardViews";
import OrderCommandRow from "./production/OrderCommandRow";
import OrdersKpiStrip from "./production/OrdersKpiStrip";
import {
  buildMistriFilterOptions,
  computeOrderBoardMeta,
  computeOrdersKpis,
  groupEnrichedOrders,
  PRE_PROD_CODES,
  sortEnrichedOrders,
} from "./production/ordersBoardUtils";

const VIEW_MODE_STORAGE_KEY = "tfc_orders_view_mode";
const VALID_VIEW_MODES = new Set(["list", "cards", "board"]);

function readStoredViewMode() {
  try {
    const raw = window?.localStorage?.getItem(VIEW_MODE_STORAGE_KEY);
    return VALID_VIEW_MODES.has(raw) ? raw : "list";
  } catch {
    return "list";
  }
}

function writeStoredViewMode(mode) {
  try {
    window?.localStorage?.setItem(VIEW_MODE_STORAGE_KEY, mode);
  } catch {
    // Ignore storage errors in private browsing or test environments
  }
}

function matchesStatusFilter(entry, filter, hasSearch) {
  const { order, meta } = entry;
  if (filter === "pre_prod") return PRE_PROD_CODES.has(order.pipeline_stage);
  if (filter === "execution") return order.pipeline_stage === "execution";
  if (filter === "needs_material") return meta.isActive && meta.needsMaterial;
  if (filter === "packed_gate") {
    return (order.items || []).some((it) => it.stage === "packed_ready");
  }
  if (filter === "payment_pending") return meta.isActive && meta.balanceInr > 0;
  if (filter === "completed") return order.pipeline_stage === "completed";
  if (filter === "on_hold") {
    return order.pipeline_stage === "on_hold" || order.status === "on_hold";
  }
  if (filter === "lost") {
    return order.pipeline_stage === "lost" || order.status === "lost";
  }
  return (
    meta.isActive ||
    (hasSearch &&
      (order.pipeline_stage === "completed" || order.status === "completed"))
  );
}

function matchesMistriFilter(entry, mistriFilter) {
  if (mistriFilter === "all") return true;
  if (mistriFilter === "unassigned") return !entry.meta.mistris.hasMistri;
  return entry.meta.mistris.keySet.has(mistriFilter);
}

export default function AllOrdersBoard({
  lookups,
  people,
  orders,
  inventoryItems = [],
  selectedOrderId,
  onSelectOrder,
  canMunim = false,
  onMutated,
  onOptimisticPatchOrder,
  onShowUndoToast,
}) {
  const [filter, setFilter] = useState("active_all");
  const [mistriFilter, setMistriFilter] = useState("all");
  const [sortBy, setSortBy] = useState("default");
  const [viewMode, setViewMode] = useState(readStoredViewMode);
  const [searchQuery, setSearchQuery] = useState("");
  const [collapsedGroups, setCollapsedGroups] = useState({});
  const [expandedOrderIds, setExpandedOrderIds] = useState({});

  const [showNewLead, setShowNewLead] = useState(false);
  const [fullName, setFullName] = useState("");
  const [areaLandmark, setAreaLandmark] = useState("");
  const [roughScope, setRoughScope] = useState("");
  const [phone, setPhone] = useState("");
  const [busyNew, setBusyNew] = useState(false);

  const peopleById = useMemo(
    () => Object.fromEntries((people || []).map((p) => [p.id, p])),
    [people]
  );

  const enrichedOrders = useMemo(
    () =>
      (orders || []).map((order) => ({
        order,
        meta: computeOrderBoardMeta(order, peopleById, lookups),
      })),
    [orders, peopleById, lookups]
  );

  const kpis = useMemo(
    () => computeOrdersKpis(enrichedOrders),
    [enrichedOrders]
  );

  const mistriOptions = useMemo(
    () => buildMistriFilterOptions(enrichedOrders, people),
    [enrichedOrders, people]
  );

  const filterCounts = useMemo(() => {
    let preProd = 0;
    let execution = 0;
    let packedGate = 0;
    let completed = 0;
    let onHold = 0;
    let lost = 0;
    for (const { order } of enrichedOrders) {
      if (PRE_PROD_CODES.has(order.pipeline_stage)) preProd += 1;
      if (order.pipeline_stage === "execution") execution += 1;
      if ((order.items || []).some((it) => it.stage === "packed_ready")) {
        packedGate += 1;
      }
      if (order.pipeline_stage === "completed") completed += 1;
      if (order.pipeline_stage === "on_hold" || order.status === "on_hold") {
        onHold += 1;
      }
      if (order.pipeline_stage === "lost" || order.status === "lost") {
        lost += 1;
      }
    }
    return {
      active_all: kpis.activeCount,
      pre_prod: preProd,
      execution,
      needs_material: kpis.needsMaterialCount,
      packed_gate: packedGate,
      payment_pending: kpis.pendingPaymentOrdersCount,
      completed,
      on_hold: onHold,
      lost,
    };
  }, [enrichedOrders, kpis]);

  const selectionGuardRef = useRef({ enrichedOrders: [], filter: "active_all", mistriFilter: "all" });
  selectionGuardRef.current = { enrichedOrders, filter, mistriFilter };

  useEffect(() => {
    if (!selectedOrderId) return;
    const {
      enrichedOrders: curOrders,
      filter: curFilter,
      mistriFilter: curMistri,
    } = selectionGuardRef.current;
    const entry = curOrders.find((e) => e.order.id === selectedOrderId);
    if (!entry) return;
    if (curMistri !== "all" && !matchesMistriFilter(entry, curMistri)) {
      setMistriFilter("all");
    }
    if (!matchesStatusFilter(entry, curFilter, false)) {
      const stage = entry.order.pipeline_stage;
      setFilter(
        stage === "completed" || stage === "on_hold" || stage === "lost"
          ? stage
          : "active_all"
      );
    }
    setCollapsedGroups((prev) =>
      prev[entry.meta.phase] ? { ...prev, [entry.meta.phase]: false } : prev
    );
  }, [selectedOrderId]);

  const filteredEnriched = useMemo(() => {
    const hasSearch = Boolean(searchQuery.trim());
    const matched = enrichedOrders.filter((entry) => {
      if (!matchesStatusFilter(entry, filter, hasSearch)) return false;
      if (!matchesMistriFilter(entry, mistriFilter)) return false;
      if (!hasSearch) return true;

      const o = entry.order;
      const fields = [
        o.customer_name,
        o.project_code,
        o.site_area_landmark,
        o.rough_scope,
        o.pipeline_stage === "completed" ? "completed" : "",
        ...(o.items || []).flatMap((it) => {
          const shop = peopleById[it.production_mistri_id];
          const site = peopleById[it.assembly_mistri_id];
          return [
            it.item_name,
            it.assigned_karigar,
            shop?.full_name,
            shop?.hindi_name,
            shop?.aliases,
            site?.full_name,
            site?.hindi_name,
            site?.aliases,
          ];
        }),
        ...(o.item_materials || []).map((m) => m.material_name),
      ];
      return matchesSearchQuery(searchQuery, fields);
    });
    return sortEnrichedOrders(matched, sortBy);
  }, [enrichedOrders, filter, mistriFilter, searchQuery, sortBy, peopleById]);

  const orderGroups = useMemo(
    () => groupEnrichedOrders(filteredEnriched, filter),
    [filteredEnriched, filter]
  );

  const selectedOrder = useMemo(
    () => (orders || []).find((o) => o.id === selectedOrderId) || null,
    [orders, selectedOrderId]
  );

  function handleChangeViewMode(nextMode) {
    setViewMode(nextMode);
    writeStoredViewMode(nextMode);
  }

  function handleToggleGroup(groupId) {
    setCollapsedGroups((prev) => ({ ...prev, [groupId]: !prev[groupId] }));
  }

  function handleToggleExpandOrder(orderId) {
    setExpandedOrderIds((prev) => ({ ...prev, [orderId]: !prev[orderId] }));
  }

  function handleResetFilters() {
    setFilter("active_all");
    setMistriFilter("all");
    setSearchQuery("");
  }

  async function handleCreateLead(e) {
    e.preventDefault();
    if (!fullName.trim() || !areaLandmark.trim() || !roughScope.trim()) return;
    const createdName = fullName.trim();
    setBusyNew(true);
    try {
      const res = await apiFetch("/api/production/orders", {
        method: "POST",
        body: JSON.stringify({
          full_name: createdName,
          area_landmark: areaLandmark.trim(),
          rough_scope: roughScope.trim(),
          phone: phone.trim() || null,
        }),
      });
      setFullName("");
      setAreaLandmark("");
      setRoughScope("");
      setPhone("");
      setShowNewLead(false);
      toast.success(`Created order for ${createdName}`);
      await onMutated();
      if (res?.project_id) onSelectOrder(res.project_id);
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed creating order."));
    } finally {
      setBusyNew(false);
    }
  }

  const filterPills = [
    { id: "active_all", label: `All Active (${filterCounts.active_all})` },
    { id: "pre_prod", label: `Pre-Prod (${filterCounts.pre_prod})` },
    { id: "execution", label: `In Execution (${filterCounts.execution})` },
    {
      id: "needs_material",
      label: `Needs Material (${filterCounts.needs_material})`,
    },
    { id: "packed_gate", label: `Packed Gate (${filterCounts.packed_gate})` },
    {
      id: "payment_pending",
      label: `Balance Due (${filterCounts.payment_pending})`,
    },
    { id: "completed", label: `Completed (${filterCounts.completed})` },
    ...(filterCounts.on_hold > 0 || filter === "on_hold"
      ? [{ id: "on_hold", label: `On Hold (${filterCounts.on_hold})` }]
      : []),
    ...(filterCounts.lost > 0 || filter === "lost"
      ? [{ id: "lost", label: `Lost (${filterCounts.lost})` }]
      : []),
  ];

  const hasActiveFilters =
    filter !== "active_all" ||
    mistriFilter !== "all" ||
    Boolean(searchQuery.trim());

  return (
    <div className="space-y-4 pb-28">
      {/* Clickable Summary KPI Strip */}
      <OrdersKpiStrip
        kpis={kpis}
        activeFilter={filter}
        onSelectFilter={setFilter}
      />

      {/* Search + View Switcher + New Lead + Filters */}
      <div className="space-y-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative flex-1 min-w-[220px]">
            <Search className="w-4 h-4 text-stone-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search customer, city, sofa, Mistri, material..."
              className="w-full min-h-[44px] pl-10 pr-9 rounded-lg border border-stone-200 bg-white text-sm outline-none focus:border-tfc-oxblood"
            />
            {searchQuery && (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => setSearchQuery("")}
                className="min-h-0 absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-stone-400 hover:text-stone-700"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>

          <div
            role="group"
            aria-label="Orders view switcher"
            className="flex items-center bg-white border border-stone-200 rounded-lg p-1 gap-0.5 shrink-0"
          >
            {[
              { id: "list", label: "List", Icon: List },
              { id: "cards", label: "Cards", Icon: LayoutGrid },
              { id: "board", label: "Board", Icon: Columns3 },
            ].map(({ id, label, Icon }) => (
              <button
                key={id}
                type="button"
                onClick={() => handleChangeViewMode(id)}
                aria-pressed={viewMode === id}
                className={`min-h-[36px] px-2.5 rounded-md text-xs font-semibold flex items-center gap-1.5 transition ${
                  viewMode === id
                    ? "bg-tfc-oxblood text-tfc-linen shadow-sm"
                    : "text-stone-600 hover:text-stone-900 hover:bg-stone-100"
                }`}
              >
                <Icon className="w-3.5 h-3.5 shrink-0" />
                <span>{label}</span>
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => setShowNewLead((v) => !v)}
            className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center gap-1.5 shadow-sm shrink-0 transition"
          >
            <Plus className="w-4 h-4" />
            <span>New Lead</span>
          </button>
        </div>

        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
            {filterPills.map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => setFilter(f.id)}
                className={`min-h-[38px] px-3.5 py-1 rounded-full text-xs font-semibold whitespace-nowrap tabular-nums transition ${
                  filter === f.id
                    ? "bg-tfc-oxblood text-tfc-linen shadow-sm"
                    : "bg-white text-stone-700 border border-stone-200 hover:bg-stone-50"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2 shrink-0 flex-wrap">
            <select
              aria-label="Filter by Mistri"
              value={mistriFilter}
              onChange={(e) => setMistriFilter(e.target.value)}
              className="min-h-[40px] px-3 rounded-lg border border-stone-200 bg-white text-xs font-semibold text-stone-700 outline-none focus:border-tfc-oxblood"
            >
              <option value="all">All Mistris</option>
              <option value="unassigned">
                Unassigned ({mistriOptions.unassignedCount})
              </option>
              {mistriOptions.options.map((m) => (
                <option key={m.key} value={m.key}>
                  {m.name} ({m.count})
                </option>
              ))}
            </select>

            <select
              aria-label="Sort orders"
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              className="min-h-[40px] px-3 rounded-lg border border-stone-200 bg-white text-xs font-semibold text-stone-700 outline-none focus:border-tfc-oxblood"
            >
              <option value="default">Sort: Phase &amp; Recent</option>
              <option value="recent">Sort: Recent Activity</option>
              <option value="balance_desc">Sort: Highest Balance Due</option>
              <option value="value_desc">Sort: Highest Deal Value</option>
              <option value="name_asc">Sort: Customer A–Z</option>
            </select>
          </div>
        </div>
      </div>

      {/* Onboarding Card (Full Name + Site Area + Rough Scope) */}
      {showNewLead && (
        <form
          onSubmit={handleCreateLead}
          className="bg-white rounded-lg border-2 border-tfc-oxblood/40 p-4 space-y-3 shadow-sm"
        >
          <div>
            <div className="font-bold text-sm text-tfc-oxblood">
              New Customer Lead
            </div>
            <p className="text-[11px] text-stone-500">
              Stays in Workshop OS until confirmed — no Zoho contact created yet.
            </p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <Field label="Customer Full Name" required>
              <input
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Customer Full Name *"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                required
              />
            </Field>
            <Field label="Site Area / City" required>
              <input
                value={areaLandmark}
                onChange={(e) => setAreaLandmark(e.target.value)}
                placeholder="Site Area / City (e.g. Civil Lines, Jaipur) *"
                className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
                required
              />
            </Field>
          </div>
          <Field label="Rough Scope" required>
            <input
              value={roughScope}
              onChange={(e) => setRoughScope(e.target.value)}
              placeholder="Rough Scope (e.g. Modular Kitchen + 2 Wardrobes) *"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm"
              required
            />
          </Field>
          <Field label="Phone">
            <input
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              placeholder="Phone (optional)"
              className="w-full min-h-[44px] px-3 rounded-lg border border-stone-300 text-sm tabular-nums"
            />
          </Field>
          <p className="text-[11px] text-stone-500">
            Order code is generated automatically. Deal ₹ can be added later.
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowNewLead(false)}
              className="min-h-[44px] px-4 rounded-lg border border-stone-300 text-xs font-semibold text-stone-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busyNew}
              className="min-h-[44px] px-5 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center gap-1.5 disabled:opacity-60 transition"
            >
              {busyNew && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>{busyNew ? "Saving..." : "Save Lead"}</span>
            </button>
          </div>
        </form>
      )}

      {/* Orders Display: Grouped Command List / Cards / Board */}
      {orderGroups.length === 0 ? (
        <div className="bg-white rounded-lg border border-stone-200 p-8 text-center space-y-3">
          <p className="text-sm text-stone-500">
            No orders match this filter. Tap <b>New Lead</b> or tell the AI bar{" "}
            <i>
              &ldquo;Manoj Sharma Ajmer Road ka naya lead daal do, modular
              kitchen&rdquo;
            </i>
            .
          </p>
          {hasActiveFilters && (
            <button
              type="button"
              onClick={handleResetFilters}
              className="min-h-[40px] px-4 rounded-lg border border-stone-300 text-xs font-bold text-stone-700 hover:bg-stone-50 transition"
            >
              Clear Filters
            </button>
          )}
        </div>
      ) : viewMode === "list" ? (
        <div className="space-y-5">
          {orderGroups.map((group) => {
            const isCollapsed = Boolean(collapsedGroups[group.id]);
            return (
              <section key={group.id} className="space-y-2">
                <button
                  type="button"
                  onClick={() => handleToggleGroup(group.id)}
                  aria-expanded={!isCollapsed}
                  className="w-full min-h-[44px] px-3.5 py-2 rounded-lg bg-white border border-stone-200 flex items-center justify-between gap-2 text-left hover:bg-stone-50 transition"
                >
                  <div className="flex items-center gap-2 min-w-0">
                    {isCollapsed ? (
                      <ChevronRight className="w-4 h-4 text-stone-500 shrink-0" />
                    ) : (
                      <ChevronDown className="w-4 h-4 text-stone-500 shrink-0" />
                    )}
                    <span
                      className={`w-2.5 h-2.5 rounded-full shrink-0 ${group.dotClass}`}
                    />
                    <span className="font-bold text-sm text-stone-900">
                      {group.title}
                    </span>
                    <span
                      className={`text-[11px] font-bold px-2 py-0.5 rounded-full border tabular-nums ${group.badgeClass}`}
                    >
                      {group.entries.length}
                    </span>
                    <span className="hidden sm:inline text-xs text-stone-500 truncate">
                      · {group.subtitle}
                    </span>
                  </div>
                  {group.pendingInr > 0 && (
                    <span className="text-xs font-bold text-tfc-oxblood tabular-nums shrink-0">
                      {formatINR(group.pendingInr)} due
                    </span>
                  )}
                </button>

                {!isCollapsed && (
                  <div className="space-y-2">
                    <div className="hidden md:grid md:grid-cols-12 gap-3 px-3.5 pt-0.5 text-[11px] font-bold uppercase tracking-wider text-stone-500">
                      <div className="md:col-span-4 pl-10">
                        Order &amp; Scope
                      </div>
                      <div className="md:col-span-2">Stage &amp; Material</div>
                      <div className="md:col-span-2">Item Progress</div>
                      <div className="md:col-span-2">Mistris</div>
                      <div className="md:col-span-2 text-right pr-5">
                        Payment
                      </div>
                    </div>

                    <div className="space-y-2">
                      {group.entries.map((entry) => (
                        <OrderCommandRow
                          key={entry.order.id}
                          entry={entry}
                          peopleById={peopleById}
                          isSelected={selectedOrderId === entry.order.id}
                          isExpanded={Boolean(expandedOrderIds[entry.order.id])}
                          onToggleExpand={handleToggleExpandOrder}
                          onSelectOrder={onSelectOrder}
                        />
                      ))}
                    </div>
                  </div>
                )}
              </section>
            );
          })}
        </div>
      ) : (
        <OrderBoardViews
          viewMode={viewMode}
          groups={orderGroups}
          selectedOrderId={selectedOrderId}
          collapsedGroups={collapsedGroups}
          onToggleGroup={handleToggleGroup}
          onSelectOrder={onSelectOrder}
        />
      )}

      {/* Slide-Over Order Workspace Drawer */}
      {selectedOrder && (
        <OrderDetailDrawer
          order={selectedOrder}
          lookups={lookups}
          people={people}
          inventoryItems={inventoryItems}
          canMunim={canMunim}
          onClose={() => onSelectOrder(null)}
          onMutated={onMutated}
          onOptimisticPatchOrder={onOptimisticPatchOrder}
          onShowUndoToast={onShowUndoToast}
        />
      )}
    </div>
  );
}
