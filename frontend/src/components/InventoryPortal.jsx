import { useMemo, useState } from "react";
import { ArrowRightLeft, ClipboardList, Package, Plus, ScrollText, ShoppingCart } from "lucide-react";
import { apiFetch, parseErrorMessage } from "../lib/api";
import { generateIdempotencyKey } from "../lib/idempotency";
import { formatINR } from "../lib/format";
import { suggestOpenOrderMaterial } from "../lib/inventoryMatch";
import { matchesSearchQuery } from "../lib/search";
import { toast } from "../lib/toast";
import FurnitureLoader from "./FurnitureLoader";
import SubNavTabs from "./ui/SubNavTabs";
import AttributeAndCountModals from "./inventory/AttributeAndCountModals";
import LoadStockModal from "./inventory/LoadStockModal";
import OrderInventoryTab from "./inventory/OrderInventoryTab";
import SkuAndRateModals from "./inventory/SkuAndRateModals";
import StockLedgerTab from "./inventory/StockLedgerTab";
import ToBuyGateInTab from "./inventory/ToBuyGateInTab";
import WorkshopStockTab from "./inventory/WorkshopStockTab";
import { emptyLoadLine, parseApiError, todayIstIso } from "./inventory/inventoryUtils";
import { buildLoadPayloadExtras, getDefaultLoadSplitFreight } from "./inventory/inventoryPricing";

export default function InventoryPortal({
  inventoryData,
  canMunim = false,
  onRefresh,
  onOpenOrder,
}) {
  const [subTab, setSubTab] = useState("stock");

  const [stockSearch, setStockSearch] = useState("");
  const [lowStockOnly, setLowStockOnly] = useState(false);
  const [stockCatFilter, setStockCatFilter] = useState("all");
  const [stockSort, setStockSort] = useState({ key: "name", dir: "asc" });

  const [buySearch, setBuySearch] = useState("");
  const [buyStatusFilter, setBuyStatusFilter] = useState("all");
  const [buyCatFilter, setBuyCatFilter] = useState("all");
  const [buySort, setBuySort] = useState({ key: "material_name", dir: "asc" });

  const [ledgerSearch, setLedgerSearch] = useState("");
  const [ratePendingOnly, setRatePendingOnly] = useState(false);
  const [openingPendingOnly, setOpeningPendingOnly] = useState(false);

  const [busyKey, setBusyKey] = useState("");
  const [modalErr, setModalErr] = useState("");

  const [loadModal, setLoadModal] = useState(null);
  const [attrModal, setAttrModal] = useState(null);
  const [countModal, setCountModal] = useState(null);
  const [skuModal, setSkuModal] = useState(null);
  const [rateModal, setRateModal] = useState(null);
  const [postOpeningModal, setPostOpeningModal] = useState(null);

  const effectiveCanMunim = canMunim || inventoryData?.me?.can_login_munim === true;
  const items = useMemo(() => inventoryData?.items || [], [inventoryData?.items]);
  const toBuy = useMemo(() => inventoryData?.to_buy || [], [inventoryData?.to_buy]);
  const movements = useMemo(() => inventoryData?.movements || [], [inventoryData?.movements]);
  const orderInventory = useMemo(() => inventoryData?.order_inventory || [], [inventoryData?.order_inventory]);
  const openingBalance = inventoryData?.opening_balance || {
    movement_count: 0,
    batch_count: 0,
    gross_loaded_inr: 0,
    adjustments_inr: 0,
    net_opening_value_inr: 0,
    sku_breakdown: [],
  };
  const kpis = inventoryData?.kpis || {
    total_stock_value_inr: 0,
    sku_count: 0,
    low_stock_count: 0,
    rate_pending_count: 0,
  };
  const categories = inventoryData?.categories || [
    { code: "ply_wood", label: "Ply / Wood" },
    { code: "laminate", label: "Laminate / Sunmica" },
    { code: "hardware", label: "Hardware" },
    { code: "foam_fabric", label: "Foam / Fabric" },
    { code: "polish", label: "Polish / Adhesive" },
  ];
  const activeOrders = inventoryData?.active_orders || [];
  const vendors = inventoryData?.vendors || [];
  const accounts = inventoryData?.payment_accounts || [];

  const openOrderMaterialsByProject = useMemo(() => {
    const map = {};
    for (const row of toBuy) {
      for (const ol of row.order_lines || []) {
        if (!map[ol.project_id]) map[ol.project_id] = [];
        map[ol.project_id].push({
          ...ol,
          material_name: row.material_name,
          unit: row.unit,
          category: row.category,
        });
      }
    }
    return map;
  }, [toBuy]);

  const filteredStock = useMemo(() => {
    const list = items.filter((it) => {
      if (lowStockOnly && !it.is_low_stock) return false;
      if (stockCatFilter !== "all" && it.category !== stockCatFilter) return false;
      return matchesSearchQuery(stockSearch, [
        it.name,
        it.category_label,
        it.unit,
        it.aliases,
      ]);
    });
    const dir = stockSort.dir === "desc" ? -1 : 1;
    return [...list].sort((a, b) => {
      const k = stockSort.key;
      if (
        k === "on_hand_qty" ||
        k === "min_stock_qty" ||
        k === "avg_unit_cost_inr" ||
        k === "stock_value_inr"
      ) {
        return (Number(a[k] || 0) - Number(b[k] || 0)) * dir;
      }
      const va = String(a[k === "category" ? "category_label" : k] || "").toLowerCase();
      const vb = String(b[k === "category" ? "category_label" : k] || "").toLowerCase();
      return va.localeCompare(vb) * dir;
    });
  }, [items, stockSearch, lowStockOnly, stockCatFilter, stockSort]);

  const filteredToBuy = useMemo(() => {
    const list = toBuy.filter((r) => {
      if (buyStatusFilter !== "all" && r.status !== buyStatusFilter) return false;
      if (buyCatFilter !== "all" && r.category !== buyCatFilter) return false;
      const ordFields = (r.order_lines || []).flatMap((ol) => [
        ol.project_code,
        ol.customer_name,
        ol.item_name,
      ]);
      return matchesSearchQuery(buySearch, [
        r.material_name,
        r.category_label,
        r.unit,
        ...ordFields,
      ]);
    });
    const dir = buySort.dir === "desc" ? -1 : 1;
    return [...list].sort((a, b) => {
      const k = buySort.key;
      if (k === "total_demand_qty" || k === "in_stock_qty") {
        return (Number(a[k] || 0) - Number(b[k] || 0)) * dir;
      }
      const va = String(a[k === "category" ? "category_label" : k] || "").toLowerCase();
      const vb = String(b[k === "category" ? "category_label" : k] || "").toLowerCase();
      return va.localeCompare(vb) * dir;
    });
  }, [toBuy, buySearch, buyStatusFilter, buyCatFilter, buySort]);

  const filteredMovements = useMemo(() => {
    return movements.filter((mv) => {
      if (ratePendingOnly && !(mv.zoho_sync_status === "rate_pending" && !mv.is_undone)) {
        return false;
      }
      if (openingPendingOnly && !(mv.zoho_sync_status === "opening_pending" && !mv.is_undone)) {
        return false;
      }
      return matchesSearchQuery(ledgerSearch, [
        mv.material_label,
        mv.category_label,
        mv.customer_name,
        mv.project_code,
        mv.vendor_name,
        mv.opening_supplier_name,
        mv.account_name,
        mv.invoice_no,
        mv.notes,
        mv.total_inr,
        mv.qty_delta,
        mv.created_at,
      ]);
    });
  }, [movements, ledgerSearch, ratePendingOnly, openingPendingOnly]);

  if (!inventoryData) {
    return (
      <div className="bg-white rounded-lg border border-stone-200 p-8 text-center">
        <FurnitureLoader variant="inline" label="Loading Workshop Inventory" />
      </div>
    );
  }

  function toggleSort(setter, key) {
    setter((prev) => ({
      key,
      dir: prev.key === key && prev.dir === "asc" ? "desc" : "asc",
    }));
  }

  function openLoadStockModal(prefillLine = null) {
    setModalErr("");
    const line = prefillLine
      ? { ...emptyLoadLine(prefillLine.destination || "stock"), ...prefillLine }
      : emptyLoadLine("stock");
    if (!line.project_id && line.destination === "order" && activeOrders[0]) {
      line.project_id = activeOrders[0].id;
    }
    setLoadModal({
      idempotency_key: generateIdempotencyKey(),
      settlement_mode: "paid_now",
      payment_account_id: accounts[0]?.id || "",
      vendor_id: "",
      vendor_name: "",
      invoice_no: "",
      txn_date: "",
      allow_duplicate_invoice: false,
      ...getDefaultLoadSplitFreight(accounts),
      notes: "",
      lines: [line],
    });
  }

  function openAttributeModal(prefill = {}) {
    setModalErr("");
    const firstSku =
      items.find((i) => i.id === prefill.inventory_item_id) ||
      items.find((i) => Number(i.on_hand_qty || 0) > 0) ||
      items[0];
    setAttrModal({
      idempotency_key: generateIdempotencyKey(),
      inventory_item_id: prefill.inventory_item_id || firstSku?.id || "",
      project_id: prefill.project_id || activeOrders[0]?.id || "",
      item_id: prefill.item_id || "",
      item_material_id: prefill.item_material_id || "",
      quantity: prefill.quantity ? String(prefill.quantity) : "1",
      notes: "",
    });
  }

  function handleSetCountModal(nextOrUpdater) {
    setCountModal((prev) => {
      const next =
        typeof nextOrUpdater === "function" ? nextOrUpdater(prev) : nextOrUpdater;
      if (!next) return null;
      const key =
        next.idempotency_key ||
        prev?.idempotency_key ||
        generateIdempotencyKey();
      return { ...next, idempotency_key: key };
    });
  }

  function updateLoadLine(idx, patch) {
    setLoadModal((prev) => {
      if (!prev) return prev;
      const nextLines = prev.lines.map((ln, i) => {
        if (i !== idx) return ln;
        const merged = { ...ln, ...patch };
        if (merged.destination === "order" && !merged.fulfill_manual) {
          const openList = openOrderMaterialsByProject[merged.project_id] || [];
          const hit = suggestOpenOrderMaterial(openList, merged.material_name);
          merged.matched_item_material_id = hit ? hit.material_id : "";
          if (hit?.item_id) merged.item_id = hit.item_id;
        }
        return merged;
      });
      return { ...prev, lines: nextLines };
    });
  }

  async function handleSubmitLoad(e) {
    e.preventDefault();
    if (!loadModal) return;
    setModalErr("");
    setBusyKey("submit-load");
    try {
      const payloadLines = loadModal.lines.map((ln) => {
        if (ln.destination === "stock") {
          const creatingNew = ln.is_new_sku || !ln.inventory_item_id;
          return {
            destination: "stock",
            inventory_item_id: creatingNew ? null : ln.inventory_item_id,
            material_name: creatingNew
              ? ln.material_name.trim()
              : items.find((it) => it.id === ln.inventory_item_id)?.name || ln.material_name.trim(),
            category: ln.category,
            unit: ln.unit,
            min_stock_qty: Number(ln.min_stock_qty || 0),
            quantity: Number(ln.quantity || 0),
            unit_rate_inr: loadModal.settlement_mode === "rate_pending" ? 0 : ln.unit_rate_inr === "" ? null : Number(ln.unit_rate_inr),
            gst_pct: Number(ln.gst_pct || 0),
          };
        }
        return {
          destination: "order",
          project_id: ln.project_id || null,
          item_id: ln.item_id || null,
          matched_item_material_id: ln.matched_item_material_id || null,
          material_name: ln.material_name.trim(),
          category: ln.category,
          unit: ln.unit,
          quantity: Number(ln.quantity || 0),
          unit_rate_inr: loadModal.settlement_mode === "rate_pending" ? 0 : ln.unit_rate_inr === "" ? null : Number(ln.unit_rate_inr),
          gst_pct: Number(ln.gst_pct || 0),
        };
      });

      const res = await apiFetch("/api/inventory/load", {
        method: "POST",
        body: JSON.stringify({
          settlement_mode: loadModal.settlement_mode,
          payment_account_id:
            loadModal.settlement_mode === "paid_now" ? loadModal.payment_account_id || null : null,
          vendor_id:
            loadModal.settlement_mode === "opening_balance" ? null : loadModal.vendor_id || null,
          vendor_name:
            loadModal.settlement_mode === "opening_balance" || loadModal.vendor_id
              ? null
              : loadModal.vendor_name.trim() || null,
          invoice_no: loadModal.invoice_no.trim() || null,
          txn_date: loadModal.txn_date || null,
          allow_duplicate_invoice: Boolean(loadModal.allow_duplicate_invoice),
          notes: loadModal.notes.trim() || null,
          idempotency_key: loadModal.idempotency_key || null,
          ...buildLoadPayloadExtras(loadModal),
          lines: payloadLines,
        }),
      });
      setLoadModal(null);
      toast.success(res?.receipt || "Stock loaded.");
      await onRefresh();
    } catch (err) {
      const msg = parseApiError(err, "Failed loading inventory.");
      setModalErr(msg);
      toast.error(msg);
    } finally {
      setBusyKey("");
    }
  }

  async function handleSubmitAttribute(e) {
    e.preventDefault();
    if (!attrModal) return;
    setModalErr("");
    setBusyKey("submit-attr");
    try {
      const res = await apiFetch("/api/inventory/attribute", {
        method: "POST",
        body: JSON.stringify({
          inventory_item_id: attrModal.inventory_item_id,
          project_id: attrModal.project_id,
          item_id: attrModal.item_id || null,
          item_material_id: attrModal.item_material_id || null,
          quantity: Number(attrModal.quantity || 0),
          notes: attrModal.notes.trim() || null,
          idempotency_key: attrModal.idempotency_key || null,
        }),
      });
      setAttrModal(null);
      toast.success(res?.receipt || "Stock pulled to order.");
      await onRefresh();
    } catch (err) {
      const msg = parseApiError(err, "Failed attributing stock.");
      setModalErr(msg);
      toast.error(msg);
    } finally {
      setBusyKey("");
    }
  }

  async function handleSubmitCountAdjust(e) {
    e.preventDefault();
    if (!countModal) return;
    setModalErr("");
    setBusyKey("submit-count");
    try {
      const res = await apiFetch("/api/inventory/count-adjust", {
        method: "POST",
        body: JSON.stringify({
          inventory_item_id: countModal.sku.id,
          actual_qty: Number(countModal.actual_qty || 0),
          adjust_mode: countModal.adjust_mode || "live_cogs",
          notes: countModal.notes.trim() || null,
          idempotency_key: countModal.idempotency_key || null,
        }),
      });
      setCountModal(null);
      toast.success(res?.receipt || "Count adjusted.");
      await onRefresh();
    } catch (err) {
      const msg = parseApiError(err, "Failed adjusting count.");
      setModalErr(msg);
      toast.error(msg);
    } finally {
      setBusyKey("");
    }
  }

  async function handleSubmitPostOpening(e) {
    e.preventDefault();
    if (!postOpeningModal) return;
    setModalErr("");
    setBusyKey("submit-post-opening");
    try {
      const res = await apiFetch("/api/inventory/opening/post-zoho", {
        method: "POST",
        body: JSON.stringify({
          journal_date: postOpeningModal.journal_date || null,
          notes: postOpeningModal.notes.trim() || null,
        }),
      });
      setPostOpeningModal(null);
      toast.success(res?.receipt || "Posted Opening Inventory Balance to Zoho.");
      await onRefresh();
    } catch (err) {
      const msg = parseApiError(err, "Failed posting Opening Inventory to Zoho.");
      setModalErr(msg);
      toast.error(msg);
    } finally {
      setBusyKey("");
    }
  }

  async function handleSubmitSku(e) {
    e.preventDefault();
    if (!skuModal) return;
    setModalErr("");
    setBusyKey("submit-sku");
    try {
      const payload = {
        name: skuModal.name.trim(),
        category: skuModal.category,
        unit: skuModal.unit,
        min_stock_qty: Number(skuModal.min_stock_qty || 0),
        avg_unit_cost_inr:
          skuModal.avg_unit_cost_inr !== "" ? Number(skuModal.avg_unit_cost_inr) : null,
        aliases: skuModal.aliasesText
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        notes: skuModal.notes.trim() || null,
      };
      const path = skuModal.sku_id
        ? `/api/inventory/items/${skuModal.sku_id}`
        : "/api/inventory/items";
      const method = skuModal.sku_id ? "PATCH" : "POST";
      const res = await apiFetch(path, { method, body: JSON.stringify(payload) });
      setSkuModal(null);
      toast.success(res?.receipt || "SKU saved.");
      await onRefresh();
    } catch (err) {
      const msg = parseApiError(err, "Failed saving SKU.");
      setModalErr(msg);
      toast.error(msg);
    } finally {
      setBusyKey("");
    }
  }

  async function handleSubmitRate(e) {
    e.preventDefault();
    if (!rateModal) return;
    setModalErr("");
    setBusyKey("submit-rate");
    try {
      const res = await apiFetch(
        `/api/inventory/movements/${rateModal.mv.id}/enter-rate`,
        {
          method: "POST",
          body: JSON.stringify({
            settlement_mode: rateModal.settlement_mode,
            unit_rate_inr: Number(rateModal.unit_rate_inr || 0),
            payment_account_id:
              rateModal.settlement_mode === "paid_now"
                ? rateModal.payment_account_id || null
                : null,
            vendor_id: rateModal.vendor_id || null,
            vendor_name: rateModal.vendor_id ? null : rateModal.vendor_name.trim() || null,
            invoice_no: rateModal.invoice_no.trim() || null,
            notes: rateModal.notes.trim() || null,
          }),
        }
      );
      setRateModal(null);
      toast.success(res?.receipt || "Rate entered and synced.");
      await onRefresh();
    } catch (err) {
      const msg = parseApiError(err, "Failed entering rate.");
      setModalErr(msg);
      toast.error(msg);
    } finally {
      setBusyKey("");
    }
  }

  async function handleMarkRowOrdered(row) {
    const neededByProject = {};
    for (const ol of row.order_lines || []) {
      if (ol.status === "needed") {
        if (!neededByProject[ol.project_id]) neededByProject[ol.project_id] = [];
        neededByProject[ol.project_id].push(ol.material_id);
      }
    }
    const entries = Object.entries(neededByProject);
    if (!entries.length) return;
    setBusyKey(`ord-${row.key}`);
    try {
      for (const [pid, materialIds] of entries) {
        await apiFetch(`/api/production/orders/${pid}/materials/bulk-status`, {
          method: "POST",
          body: JSON.stringify({ material_ids: materialIds, status: "ordered" }),
        });
      }
      toast.success(`Marked "${row.material_name}" as Ordered.`);
      await onRefresh();
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed marking ordered."));
    } finally {
      setBusyKey("");
    }
  }

  async function handleUndoMovement(mv) {
    setBusyKey(`undo-${mv.id}`);
    try {
      const res = await apiFetch(`/api/inventory/movements/${mv.id}/undo`, {
        method: "POST",
      });
      toast.success(res?.receipt || "Movement undone.");
      await onRefresh();
    } catch (err) {
      toast.error(parseErrorMessage(err, "Could not undo movement."));
    } finally {
      setBusyKey("");
    }
  }

  return (
    <div className="space-y-4 pb-28">
      {/* KPI Strip + Primary Actions */}
      <div className="grid grid-cols-3 gap-2.5">
        <div className="bg-white rounded-lg border border-stone-200 p-3">
          <div className="text-[11px] font-bold uppercase tracking-wide text-stone-500">
            Stock Value
          </div>
          <div className="text-lg sm:text-xl font-bold text-tfc-oxblood mt-0.5 tabular-nums">
            {formatINR(kpis.total_stock_value_inr)}
          </div>
          <div className="text-[11px] text-stone-500 tabular-nums">{kpis.sku_count} active SKUs</div>
        </div>

        <button
          type="button"
          onClick={() => {
            setSubTab("stock");
            setLowStockOnly((v) => !v);
          }}
          className={`text-left rounded-lg border p-3 transition ${
            lowStockOnly && subTab === "stock"
              ? "bg-amber-50 border-amber-400"
              : "bg-white border-stone-200 hover:bg-stone-50"
          }`}
        >
          <div className="text-[11px] font-bold uppercase tracking-wide text-stone-500">
            Low Stock Alerts
          </div>
          <div
            className={`text-lg sm:text-xl font-bold mt-0.5 tabular-nums ${
              kpis.low_stock_count > 0 ? "text-amber-700" : "text-stone-900"
            }`}
          >
            {kpis.low_stock_count}
          </div>
          <div className="text-[11px] text-stone-500">Tap to filter</div>
        </button>

        <button
          type="button"
          onClick={() => {
            setSubTab("ledger");
            setRatePendingOnly((v) => !v);
          }}
          className={`text-left rounded-lg border p-3 transition ${
            ratePendingOnly && subTab === "ledger"
              ? "bg-amber-50 border-amber-400"
              : "bg-white border-stone-200 hover:bg-stone-50"
          }`}
        >
          <div className="text-[11px] font-bold uppercase tracking-wide text-stone-500">
            Rate Pending
          </div>
          <div
            className={`text-lg sm:text-xl font-bold mt-0.5 tabular-nums ${
              kpis.rate_pending_count > 0 ? "text-rose-700" : "text-stone-900"
            }`}
          >
            {kpis.rate_pending_count}
          </div>
          <div className="text-[11px] text-stone-500">Tap to enter rates</div>
        </button>
      </div>

      {/* Pending Opening Balance Banner */}
      {openingBalance.movement_count > 0 && (
        <div className="rounded-lg border border-tfc-blush-border bg-tfc-blush p-3.5 flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-0.5">
            <div className="text-[11px] font-bold uppercase tracking-wide text-tfc-terracotta">
              Pending Opening Stock (Godown Opening · Not Yet Posted to Zoho)
            </div>
            <div className="text-sm font-bold text-tfc-espresso tabular-nums">
              {formatINR(openingBalance.net_opening_value_inr)}{" "}
              <span className="text-xs font-semibold text-tfc-terracotta">
                ({openingBalance.batch_count} batch{openingBalance.batch_count === 1 ? "" : "es"} ·{" "}
                {openingBalance.movement_count} line{openingBalance.movement_count === 1 ? "" : "s"})
              </span>
            </div>
            <div className="text-[11px] text-stone-700">
              Edit remaining quantities anytime via Count Adjust before posting to Zoho Books.
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setSubTab("ledger");
                setOpeningPendingOnly(true);
                setRatePendingOnly(false);
              }}
              className="min-h-[42px] px-3 rounded-lg border border-tfc-blush-border bg-white text-tfc-oxblood text-xs font-bold hover:bg-stone-50"
            >
              Review Opening Entries
            </button>
            {effectiveCanMunim ? (
              <button
                type="button"
                onClick={() => {
                  setModalErr("");
                  setPostOpeningModal({
                    journal_date: todayIstIso(),
                    notes: "",
                  });
                }}
                className="min-h-[42px] px-4 rounded-lg bg-tfc-terracotta hover:bg-tfc-oxblood text-tfc-linen text-xs font-bold shadow-sm transition"
              >
                Post Opening Balance to Zoho
              </button>
            ) : (
              <span className="px-2.5 py-1.5 rounded-lg bg-tfc-travertine border border-tfc-blush-border text-tfc-espresso text-[11px] font-semibold">
                Munim approval required to post to Zoho
              </span>
            )}
          </div>
        </div>
      )}

      {/* Primary Action Strip */}
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => openLoadStockModal(null)}
          className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen text-xs font-bold flex items-center gap-1.5 shadow-sm transition"
        >
          <Plus className="w-4 h-4" />
          <span>Load Stock / Gate-In</span>
        </button>
        <button
          type="button"
          disabled={items.every((i) => Number(i.on_hand_qty || 0) <= 0)}
          onClick={() => openAttributeModal({})}
          className="min-h-[44px] px-4 rounded-lg border border-stone-300 bg-white text-stone-800 text-xs font-bold flex items-center gap-1.5 disabled:opacity-45"
        >
          <ArrowRightLeft className="w-4 h-4 text-emerald-700" />
          <span>Attribute to Order</span>
        </button>
        <button
          type="button"
          onClick={() => {
            setModalErr("");
            setSkuModal({
              sku_id: null,
              name: "",
              category: "ply_wood",
              unit: "sheets",
              min_stock_qty: "0",
              avg_unit_cost_inr: "",
              aliasesText: "",
              notes: "",
            });
          }}
          className="min-h-[44px] px-3.5 rounded-lg border border-stone-300 bg-white text-stone-700 text-xs font-bold flex items-center gap-1.5"
        >
          <Plus className="w-4 h-4" />
          <span>Add SKU</span>
        </button>
      </div>

      {/* 4 Sub-Tabs */}
      <SubNavTabs
        layout="grid-4"
        ariaLabel="Inventory sections"
        activeId={subTab}
        onChange={setSubTab}
        tabs={[
          { id: "stock", label: `Workshop Stock (${items.length})`, icon: Package },
          { id: "to_buy", label: `To Buy & Gate-In (${toBuy.length})`, icon: ShoppingCart },
          { id: "by_order", label: `By Order (${orderInventory.length})`, icon: ClipboardList },
          { id: "ledger", label: `Stock Ledger (${movements.length})`, icon: ScrollText },
        ]}
      />

      {subTab === "stock" && (
        <WorkshopStockTab
          items={items}
          filteredStock={filteredStock}
          categories={categories}
          stockSearch={stockSearch}
          setStockSearch={setStockSearch}
          stockCatFilter={stockCatFilter}
          setStockCatFilter={setStockCatFilter}
          lowStockOnly={lowStockOnly}
          setLowStockOnly={setLowStockOnly}
          setStockSort={setStockSort}
          toggleSort={toggleSort}
          openingBalance={openingBalance}
          openLoadStockModal={openLoadStockModal}
          openAttributeModal={openAttributeModal}
          setModalErr={setModalErr}
          setCountModal={handleSetCountModal}
          setSkuModal={setSkuModal}
        />
      )}

      {subTab === "to_buy" && (
        <ToBuyGateInTab
          filteredToBuy={filteredToBuy}
          categories={categories}
          buySearch={buySearch}
          setBuySearch={setBuySearch}
          buyStatusFilter={buyStatusFilter}
          setBuyStatusFilter={setBuyStatusFilter}
          buyCatFilter={buyCatFilter}
          setBuyCatFilter={setBuyCatFilter}
          setBuySort={setBuySort}
          toggleSort={toggleSort}
          busyKey={busyKey}
          onOpenOrder={onOpenOrder}
          openAttributeModal={openAttributeModal}
          handleMarkRowOrdered={handleMarkRowOrdered}
          openLoadStockModal={openLoadStockModal}
        />
      )}

      {subTab === "by_order" && (
        <OrderInventoryTab
          orderInventory={orderInventory}
          accounts={accounts}
          onOpenOrder={onOpenOrder}
          openAttributeModal={openAttributeModal}
          setModalErr={setModalErr}
          setRateModal={setRateModal}
        />
      )}

      {subTab === "ledger" && (
        <StockLedgerTab
          canMunim={effectiveCanMunim}
          filteredMovements={filteredMovements}
          ledgerSearch={ledgerSearch}
          setLedgerSearch={setLedgerSearch}
          openingPendingOnly={openingPendingOnly}
          setOpeningPendingOnly={setOpeningPendingOnly}
          ratePendingOnly={ratePendingOnly}
          setRatePendingOnly={setRatePendingOnly}
          openingBalance={openingBalance}
          kpis={kpis}
          accounts={accounts}
          busyKey={busyKey}
          onOpenOrder={onOpenOrder}
          setModalErr={setModalErr}
          setRateModal={setRateModal}
          handleUndoMovement={handleUndoMovement}
        />
      )}

      <LoadStockModal
        loadModal={loadModal}
        setLoadModal={setLoadModal}
        modalErr={modalErr}
        busyKey={busyKey}
        items={items}
        categories={categories}
        accounts={accounts}
        vendors={vendors}
        activeOrders={activeOrders}
        openOrderMaterialsByProject={openOrderMaterialsByProject}
        updateLoadLine={updateLoadLine}
        onSubmit={handleSubmitLoad}
      />

      <AttributeAndCountModals
        attrModal={attrModal}
        setAttrModal={setAttrModal}
        countModal={countModal}
        setCountModal={handleSetCountModal}
        modalErr={modalErr}
        busyKey={busyKey}
        items={items}
        activeOrders={activeOrders}
        openOrderMaterialsByProject={openOrderMaterialsByProject}
        onSubmitAttribute={handleSubmitAttribute}
        onSubmitCountAdjust={handleSubmitCountAdjust}
      />

      <SkuAndRateModals
        skuModal={skuModal}
        setSkuModal={setSkuModal}
        rateModal={rateModal}
        setRateModal={setRateModal}
        postOpeningModal={postOpeningModal}
        setPostOpeningModal={setPostOpeningModal}
        modalErr={modalErr}
        busyKey={busyKey}
        categories={categories}
        accounts={accounts}
        vendors={vendors}
        openingBalance={openingBalance}
        onSubmitSku={handleSubmitSku}
        onSubmitRate={handleSubmitRate}
        onSubmitPostOpening={handleSubmitPostOpening}
      />
    </div>
  );
}
