import { useEffect, useMemo, useRef, useState } from "react";
import { apiFetch, parseErrorMessage } from "../lib/api";
import { generateIdempotencyKey } from "../lib/idempotency";
import { toast } from "../lib/toast";
import DrawerShell from "./ui/DrawerShell";
import OrderItemsTab from "./production/OrderItemsTab";
import OrderMaterialRollupTab from "./production/OrderMaterialRollupTab";
import OrderPipelineHeader from "./production/OrderPipelineHeader";
import OrderPnlTab from "./production/OrderPnlTab";
import {
  buildGroupedOrderMaterials,
  computeOrderPricingSummary,
  fmtQty,
} from "./production/orderUtils";

export default function OrderDetailDrawer({
  order,
  lookups,
  people,
  inventoryItems = [],
  canMunim = false,
  onClose,
  onMutated,
  onOptimisticPatchOrder,
  onShowUndoToast,
}) {
  const [activeTab, setActiveTab] = useState("items");
  const [expandedItemId, setExpandedItemId] = useState(null);
  const [editingMistriItemId, setEditingMistriItemId] = useState(null);
  const [itemSpecDraft, setItemSpecDraft] = useState({});
  const [matFilter, setMatFilter] = useState("all");
  const [copiedMsg, setCopiedMsg] = useState(false);

  const [newMatForm, setNewMatForm] = useState({});
  const [orderWideMat, setOrderWideMat] = useState({
    material_name: "",
    quantity: "1",
    unit: "sheets",
  });
  const [newItemName, setNewItemName] = useState("");
  const [newItemQty, setNewItemQty] = useState("1");
  const [newItemUnitPrice, setNewItemUnitPrice] = useState("");
  const [newItemMistri, setNewItemMistri] = useState("");

  const [showOrderControls, setShowOrderControls] = useState(false);
  const [editingOrder, setEditingOrder] = useState(null);
  const [timeline, setTimeline] = useState(null);
  const [busyKey, setBusyKey] = useState(null);
  const [uploadErr, setUploadErr] = useState("");
  const orderAttachRef = useRef(null);
  const itemPhotoRef = useRef(null);
  const photoUploadItemIdRef = useRef(null);
  const pullIdemKeysRef = useRef({});

  useEffect(() => {
    setExpandedItemId(null);
    setEditingMistriItemId(null);
    setEditingOrder(null);
    setTimeline(null);
    setCopiedMsg(false);
    setNewItemQty("1");
    setNewItemUnitPrice("");
    pullIdemKeysRef.current = {};
  }, [order?.id]);

  useEffect(() => {
    if (!canMunim && activeTab === "pnl") setActiveTab("items");
  }, [canMunim, activeTab]);

  const peopleById = useMemo(
    () => Object.fromEntries((people || []).map((p) => [p.id, p])),
    [people]
  );
  const operators = useMemo(
    () => (people || []).filter((p) => p.person_type === "operator"),
    [people]
  );
  const mistris = useMemo(
    () => (people || []).filter((p) => p.person_type !== "operator"),
    [people]
  );
  const allAssignees = useMemo(
    () => [...mistris, ...operators],
    [mistris, operators]
  );

  const pipelineStages = lookups?.pipeline_stages || [];
  const materialStages = lookups?.material_stages || [];
  const itemStages = lookups?.item_stages || [];
  const materialCategories = useMemo(
    () =>
      lookups?.material_categories || [
        { code: "ply_wood", label: "Ply / Wood" },
        { code: "laminate", label: "Laminate / Sunmica" },
        { code: "hardware", label: "Hardware" },
        { code: "foam_fabric", label: "Foam / Fabric" },
        { code: "polish", label: "Polish / Adhesive" },
      ],
    [lookups?.material_categories]
  );
  const catLabelMap = useMemo(
    () => Object.fromEntries(materialCategories.map((c) => [c.code, c.label])),
    [materialCategories]
  );

  const items = useMemo(() => order?.items || [], [order?.items]);
  const allMaterials = useMemo(() => order?.item_materials || [], [order?.item_materials]);
  const itemNameById = useMemo(
    () => Object.fromEntries(items.map((it) => [it.id, it.item_name])),
    [items]
  );
  const toOrderTotal = allMaterials.filter((m) => m.status === "needed").length;
  const orderPricing = useMemo(() => computeOrderPricingSummary(order), [order]);

  // Build customer-level aggregated material groups across items
  const groupedByCategory = useMemo(
    () =>
      buildGroupedOrderMaterials(
        allMaterials,
        matFilter,
        materialCategories,
        itemNameById
      ),
    [allMaterials, matFilter, materialCategories, itemNameById]
  );

  if (!order) return null;

  const attachmentPaths = Array.isArray(order.metadata?.uploaded_gcs_paths)
    ? order.metadata.uploaded_gcs_paths.filter(Boolean)
    : [];

  async function handleOpenAttachment(path) {
    setBusyKey(`att:${path}`);
    try {
      const res = await apiFetch(
        `/api/media/signed-url?path=${encodeURIComponent(path)}`
      );
      if (res?.url) {
        window.open(res.url, "_blank", "noopener,noreferrer");
      }
    } catch (err) {
      toast.error(parseErrorMessage(err, "Could not open attachment."));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleOrderAttachmentFile(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !order?.id) return;
    setUploadErr("");
    setBusyKey("att_upload");
    try {
      const fd = new FormData();
      fd.append("file", file);
      await apiFetch(`/api/production/orders/${order.id}/attachments`, {
        method: "POST",
        body: fd,
      });
      toast.success("Attachment uploaded");
      await onMutated();
    } catch (err) {
      const msg = parseErrorMessage(err, "Attachment upload failed.");
      setUploadErr(msg);
      toast.error(msg);
    } finally {
      setBusyKey(null);
    }
  }

  async function handleItemPhotoFile(e) {
    const file = e.target.files?.[0];
    const targetItemId = photoUploadItemIdRef.current;
    e.target.value = "";
    photoUploadItemIdRef.current = null;
    if (!file || !targetItemId) return;
    setUploadErr("");
    setBusyKey(`item_photo:${targetItemId}`);
    try {
      const fd = new FormData();
      fd.append("file", file);
      await apiFetch(`/api/production/items/${targetItemId}/photo`, {
        method: "POST",
        body: fd,
      });
      toast.success("Item photo saved");
      await onMutated();
    } catch (err) {
      const msg = parseErrorMessage(err, "Item photo upload failed.");
      setUploadErr(msg);
      toast.error(msg);
    } finally {
      setBusyKey(null);
    }
  }

  async function handlePipelineChange(toStage, extra = {}) {
    const rollback = onOptimisticPatchOrder
      ? onOptimisticPatchOrder(order.id, (o) => ({
          ...o,
          pipeline_stage: toStage,
          ...(extra.estimator_ids ? { estimator_ids: extra.estimator_ids } : {}),
          ...(extra.sizing_mistri_id !== undefined
            ? { sizing_mistri_id: extra.sizing_mistri_id }
            : {}),
        }))
      : null;
    setBusyKey("order");
    try {
      const res = await apiFetch(`/api/production/orders/${order.id}/pipeline`, {
        method: "POST",
        body: JSON.stringify({ to_stage: toStage, ...extra }),
      });
      if (res?.undo_event_ids?.length) {
        onShowUndoToast(res.receipt || "Stage updated", res.undo_event_ids);
      } else {
        toast.success(res?.receipt || "Stage updated");
      }
      await onMutated();
    } catch (err) {
      if (rollback) rollback();
      toast.error(parseErrorMessage(err, "Failed updating pipeline stage."));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleMaterialTrackChange(toStage) {
    const rollback = onOptimisticPatchOrder
      ? onOptimisticPatchOrder(order.id, (o) => ({ ...o, material_stage: toStage }))
      : null;
    setBusyKey("order");
    try {
      const res = await apiFetch(`/api/production/orders/${order.id}/material`, {
        method: "POST",
        body: JSON.stringify({ to_stage: toStage }),
      });
      if (res?.undo_event_ids?.length) {
        onShowUndoToast(res.receipt || "Material track updated", res.undo_event_ids);
      } else {
        toast.success(res?.receipt || "Material track updated");
      }
      await onMutated();
    } catch (err) {
      if (rollback) rollback();
      toast.error(parseErrorMessage(err, "Failed updating material track."));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleToggleScopeChanged() {
    const nextFlag = !order.boq_scope_changed;
    const rollback = onOptimisticPatchOrder
      ? onOptimisticPatchOrder(order.id, (o) => ({ ...o, boq_scope_changed: nextFlag }))
      : null;
    setBusyKey("scope");
    try {
      await apiFetch(`/api/production/orders/${order.id}`, {
        method: "PATCH",
        body: JSON.stringify({ boq_scope_changed: nextFlag }),
      });
      toast.success(nextFlag ? "Marked Scope Changed" : "Marked Scope OK");
      await onMutated();
    } catch (err) {
      if (rollback) rollback();
      toast.error(parseErrorMessage(err, "Failed toggling scope flag."));
    } finally {
      setBusyKey(null);
    }
  }

  function startEditOrderDetails() {
    if (editingOrder) {
      setEditingOrder(null);
      return;
    }
    setEditingOrder({
      quoted_total: order.quoted_total ?? 0,
      paid_cache_inr: order.paid_cache_inr ?? 0,
      payment_stage: order.payment_stage || "advance_pending",
      promised_delivery_date: order.promised_delivery_date || "",
      rough_scope: order.rough_scope || "",
      site_area_landmark: order.site_area_landmark || "",
      phone: order.phone || "",
      boq_scope_note: order.boq_scope_note || "",
    });
  }

  async function handleSaveOrderDetails(e) {
    e.preventDefault();
    if (!editingOrder) return;
    setBusyKey("order-edit");
    try {
      await apiFetch(`/api/production/orders/${order.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          quoted_total: Number(editingOrder.quoted_total || 0),
          paid_cache_inr: Number(editingOrder.paid_cache_inr || 0),
          payment_stage: editingOrder.payment_stage,
          promised_delivery_date: editingOrder.promised_delivery_date || "",
          rough_scope: editingOrder.rough_scope,
          site_area_landmark: editingOrder.site_area_landmark,
          phone: editingOrder.phone,
          boq_scope_note: editingOrder.boq_scope_note,
        }),
      });
      setEditingOrder(null);
      toast.success("Order details saved");
      await onMutated();
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed saving order details."));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleSyncDealValueToItemsSum(itemsTotal) {
    const nextVal = Number(itemsTotal || 0);
    const rollback = onOptimisticPatchOrder
      ? onOptimisticPatchOrder(order.id, (o) => ({ ...o, quoted_total: nextVal }))
      : null;
    setBusyKey("sync-deal");
    try {
      await apiFetch(`/api/production/orders/${order.id}`, {
        method: "PATCH",
        body: JSON.stringify({ quoted_total: nextVal }),
      });
      toast.success("Deal Value synced to items sum");
      await onMutated();
    } catch (err) {
      if (rollback) rollback();
      toast.error(parseErrorMessage(err, "Failed syncing Deal Value."));
    } finally {
      setBusyKey(null);
    }
  }

  async function toggleTimeline() {
    if (timeline) {
      setTimeline(null);
      return;
    }
    setBusyKey("timeline");
    try {
      const rows = await apiFetch(`/api/production/orders/${order.id}/timeline`);
      setTimeline(rows);
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed loading order history."));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleAddItem(e) {
    e.preventDefault();
    const name = newItemName.trim();
    if (!name) return;
    const rawQty = Number(newItemQty || 1);
    const cleanQty = Number.isFinite(rawQty) && rawQty > 0 ? rawQty : 1;
    const priceStr = String(newItemUnitPrice ?? "").trim();
    const parsedPrice = priceStr !== "" ? Number(priceStr) : null;
    setBusyKey("add-item");
    try {
      const res = await apiFetch(`/api/production/orders/${order.id}/items`, {
        method: "POST",
        body: JSON.stringify({
          item_name: name,
          to_stage: "in_shop",
          quantity: cleanQty,
          ...(parsedPrice !== null && Number.isFinite(parsedPrice) && parsedPrice >= 0
            ? { unit_price_inr: parsedPrice }
            : {}),
          production_mistri_id: newItemMistri || null,
        }),
      });
      setNewItemName("");
      setNewItemQty("1");
      setNewItemUnitPrice("");
      setNewItemMistri("");
      if (res?.undo_event_ids?.length) {
        onShowUndoToast(res.receipt || `Added ${name}`, res.undo_event_ids);
      } else {
        toast.success(`Added ${name}`);
      }
      await onMutated();
      if (res?.item_id) setExpandedItemId(res.item_id);
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed adding item."));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleItemPatch(itemId, patch) {
    const rollback = onOptimisticPatchOrder
      ? onOptimisticPatchOrder(order.id, (o) => ({
          ...o,
          items: (o.items || []).map((it) =>
            it.id === itemId
              ? {
                  ...it,
                  ...(patch.to_stage !== undefined ? { stage: patch.to_stage } : {}),
                  ...(patch.production_mistri_id !== undefined
                    ? { production_mistri_id: patch.production_mistri_id }
                    : {}),
                  ...(patch.assembly_mistri_id !== undefined
                    ? { assembly_mistri_id: patch.assembly_mistri_id }
                    : {}),
                  ...(patch.dimensions !== undefined ? { dimensions: patch.dimensions } : {}),
                  ...(patch.specs_notes !== undefined ? { specs_notes: patch.specs_notes } : {}),
                  ...(patch.quantity !== undefined ? { quantity: patch.quantity } : {}),
                  ...(patch.clear_unit_price
                    ? { unit_price_inr: null }
                    : patch.unit_price_inr !== undefined
                    ? { unit_price_inr: patch.unit_price_inr }
                    : {}),
                }
              : it
          ),
        }))
      : null;
    setBusyKey(itemId);
    try {
      const res = await apiFetch(`/api/production/items/${itemId}`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      if (res?.undo_event_ids?.length) {
        onShowUndoToast(res.receipt || "Item updated", res.undo_event_ids);
      } else {
        toast.success(res?.receipt || "Item updated");
      }
      await onMutated();
    } catch (err) {
      if (rollback) rollback();
      toast.error(parseErrorMessage(err, "Failed updating item."));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleAddMaterial(e, itemId) {
    e.preventDefault();
    const draft = newMatForm[itemId] || {};
    const mName = (draft.material_name || "").trim();
    if (!mName) return;
    setBusyKey(`mat-${itemId}`);
    try {
      const res = await apiFetch(`/api/production/items/${itemId}/materials`, {
        method: "POST",
        body: JSON.stringify({
          material_name: mName,
          quantity: Math.max(Number(draft.quantity || 1), 0.01),
          unit: draft.unit || "sheets",
          status: "needed",
        }),
      });
      setNewMatForm((prev) => ({
        ...prev,
        [itemId]: { material_name: "", quantity: "1", unit: draft.unit || "sheets" },
      }));
      if (res?.undo_event_ids?.length) {
        onShowUndoToast(res.receipt || `Added ${mName}`, res.undo_event_ids);
      } else {
        toast.success(`Added ${mName}`);
      }
      await onMutated();
    } catch (err) {
      toast.error(parseErrorMessage(err, "Failed adding material."));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleMaterialStatusPatch(materialId, nextStatus) {
    const rollback = onOptimisticPatchOrder
      ? onOptimisticPatchOrder(order.id, (o) => ({
          ...o,
          item_materials: (o.item_materials || []).map((m) =>
            m.id === materialId ? { ...m, status: nextStatus } : m
          ),
          items: (o.items || []).map((it) => ({
            ...it,
            materials: (it.materials || []).map((m) =>
              m.id === materialId ? { ...m, status: nextStatus } : m
            ),
          })),
        }))
      : null;
    setBusyKey(materialId);
    try {
      const res = await apiFetch(`/api/production/materials/${materialId}`, {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus }),
      });
      if (res?.undo_event_ids?.length) {
        onShowUndoToast(res.receipt || "Material updated", res.undo_event_ids);
      } else {
        toast.success(res?.receipt || "Material updated");
      }
      await onMutated();
    } catch (err) {
      if (rollback) rollback();
      toast.error(parseErrorMessage(err, "Failed updating material."));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleDeleteMaterial(materialId) {
    const rollback = onOptimisticPatchOrder
      ? onOptimisticPatchOrder(order.id, (o) => ({
          ...o,
          item_materials: (o.item_materials || []).filter((m) => m.id !== materialId),
          items: (o.items || []).map((it) => ({
            ...it,
            materials: (it.materials || []).filter((m) => m.id !== materialId),
          })),
        }))
      : null;
    setBusyKey(materialId);
    try {
      const res = await apiFetch(`/api/production/materials/${materialId}`, {
        method: "DELETE",
      });
      if (res?.undo_event_ids?.length) {
        onShowUndoToast(res.receipt || "Material removed", res.undo_event_ids);
      } else {
        toast.success("Material removed");
      }
      await onMutated();
    } catch (err) {
      if (rollback) rollback();
      toast.error(parseErrorMessage(err, "Failed deleting material."));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleBulkStatus(materialIds, nextStatus) {
    if (!materialIds?.length) return;
    const idSet = new Set(materialIds);
    const rollback = onOptimisticPatchOrder
      ? onOptimisticPatchOrder(order.id, (o) => ({
          ...o,
          item_materials: (o.item_materials || []).map((m) =>
            idSet.has(m.id) ? { ...m, status: nextStatus } : m
          ),
          items: (o.items || []).map((it) => ({
            ...it,
            materials: (it.materials || []).map((m) =>
              idSet.has(m.id) ? { ...m, status: nextStatus } : m
            ),
          })),
        }))
      : null;
    setBusyKey(`bulk-${materialIds[0]}`);
    try {
      const res = await apiFetch(
        `/api/production/orders/${order.id}/materials/bulk-status`,
        {
          method: "POST",
          body: JSON.stringify({ material_ids: materialIds, status: nextStatus }),
        }
      );
      if (res?.undo_event_ids?.length) {
        onShowUndoToast(res.receipt || "Updated material status", res.undo_event_ids);
      } else {
        toast.success(res?.receipt || "Updated material status");
      }
      await onMutated();
    } catch (err) {
      if (rollback) rollback();
      toast.error(parseErrorMessage(err, "Failed updating material status."));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleAddOrderWideMaterial(e) {
    e.preventDefault();
    const mName = (orderWideMat.material_name || "").trim();
    if (!mName) return;
    setUploadErr("");
    setBusyKey("mat-order-wide");
    try {
      const res = await apiFetch(`/api/production/orders/${order.id}/materials`, {
        method: "POST",
        body: JSON.stringify({
          material_name: mName,
          quantity: Math.max(Number(orderWideMat.quantity || 1), 0.01),
          unit: orderWideMat.unit || "sheets",
          status: "needed",
        }),
      });
      setOrderWideMat((prev) => ({ ...prev, material_name: "", quantity: "1" }));
      if (res?.undo_event_ids?.length) {
        onShowUndoToast(res.receipt || `Added ${mName}`, res.undo_event_ids);
      } else {
        toast.success(`Added ${mName}`);
      }
      await onMutated();
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed adding order material");
      setUploadErr(msg);
      toast.error(msg);
    } finally {
      setBusyKey(null);
    }
  }

  async function handlePullStockForMaterial(sku, { projectId, itemId, itemMaterialId, pullQty }) {
    setUploadErr("");
    setBusyKey(`pull-${itemMaterialId || sku.id}`);
    const idemSlot = `${itemMaterialId || sku.id}:${pullQty}`;
    if (!pullIdemKeysRef.current[idemSlot]) {
      pullIdemKeysRef.current[idemSlot] = generateIdempotencyKey();
    }
    const idempotencyKey = pullIdemKeysRef.current[idemSlot];
    try {
      const res = await apiFetch("/api/inventory/attribute", {
        method: "POST",
        body: JSON.stringify({
          inventory_item_id: sku.id,
          project_id: projectId,
          item_id: itemId || null,
          item_material_id: itemMaterialId || null,
          quantity: pullQty,
          idempotency_key: idempotencyKey,
        }),
      });
      delete pullIdemKeysRef.current[idemSlot];
      if (res?.undo_event_ids?.length) {
        onShowUndoToast(res.receipt || `Pulled ${sku.name}`, res.undo_event_ids);
      } else {
        toast.success(res?.receipt || `Pulled ${sku.name}`);
      }
      await onMutated({ refreshInventory: true });
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed pulling stock for order");
      setUploadErr(msg);
      toast.error(msg);
    } finally {
      setBusyKey(null);
    }
  }

  async function handleCopyToOrderWhatsApp() {
    const neededMats = allMaterials.filter((m) => m.status === "needed");
    const sourceList = neededMats.length > 0 ? neededMats : allMaterials;
    if (!sourceList.length) return;

    const agg = new Map();
    for (const m of sourceList) {
      const cat = m.category || "ply_wood";
      const unit = (m.unit || "pcs").trim();
      const k = `${cat}::${(m.material_name || "").trim().toLowerCase()}::${unit.toLowerCase()}`;
      if (!agg.has(k)) {
        agg.set(k, {
          category: cat,
          name: (m.material_name || "").trim(),
          unit,
          qty: 0,
          items: new Map(),
        });
      }
      const row = agg.get(k);
      const q = Number(m.quantity || 0);
      row.qty = Number((row.qty + q).toFixed(2));
      const iName = itemNameById[m.item_id] || "Order-Wide";
      row.items.set(iName, Number(((row.items.get(iName) || 0) + q).toFixed(2)));
    }

    const lines = [
      `*${order.customer_name} (#${order.project_code}) — ${
        neededMats.length > 0 ? "To Order Material List" : "Full Material List"
      }*`,
    ];
    for (const cat of materialCategories) {
      const rows = Array.from(agg.values()).filter((r) => r.category === cat.code);
      if (!rows.length) continue;
      lines.push(`\n*${cat.label}:*`);
      for (const r of rows) {
        const parts = Array.from(r.items.entries())
          .map(([iName, q]) => `${iName}: ${fmtQty(q)}`)
          .join(", ");
        lines.push(`• ${r.name} — ${fmtQty(r.qty)} ${r.unit} (${parts})`);
      }
    }
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      setCopiedMsg(true);
      toast.success("Material list copied for WhatsApp");
      setTimeout(() => setCopiedMsg(false), 2200);
    } catch {
      setCopiedMsg(false);
      toast.error("Copy failed — select text manually.");
    }
  }

  return (
    <DrawerShell
      open={Boolean(order)}
      onClose={onClose}
      maxWidth="max-w-2xl"
      zIndex="z-40"
      panelBg="bg-stone-50"
      ariaLabel={`Order #${order.project_code} ${order.customer_name}`}
    >
      <input
        ref={itemPhotoRef}
        type="file"
        accept="image/*"
        onChange={handleItemPhotoFile}
        className="hidden"
      />

        <OrderPipelineHeader
          order={order}
          orderPricing={orderPricing}
          lookups={lookups}
          pipelineStages={pipelineStages}
          materialStages={materialStages}
          operators={operators}
          allAssignees={allAssignees}
          attachmentPaths={attachmentPaths}
          showOrderControls={showOrderControls}
          setShowOrderControls={setShowOrderControls}
          editingOrder={editingOrder}
          setEditingOrder={setEditingOrder}
          startEditOrderDetails={startEditOrderDetails}
          handleSaveOrderDetails={handleSaveOrderDetails}
          handleSyncDealValueToItemsSum={handleSyncDealValueToItemsSum}
          timeline={timeline}
          toggleTimeline={toggleTimeline}
          busyKey={busyKey}
          uploadErr={uploadErr}
          orderAttachRef={orderAttachRef}
          handleOrderAttachmentFile={handleOrderAttachmentFile}
          handleOpenAttachment={handleOpenAttachment}
          handlePipelineChange={handlePipelineChange}
          handleMaterialTrackChange={handleMaterialTrackChange}
          handleToggleScopeChanged={handleToggleScopeChanged}
          activeTab={activeTab}
          setActiveTab={setActiveTab}
          itemsCount={items.length}
          allMaterialsCount={allMaterials.length}
          toOrderTotal={toOrderTotal}
          canMunim={canMunim}
          onClose={onClose}
        />

        {/* Scrollable Drawer Body */}
        <div className="flex-1 overflow-y-auto p-4 pb-36 space-y-3">
          {activeTab === "items" ? (
            <OrderItemsTab
              order={order}
              orderPricing={orderPricing}
              items={items}
              peopleById={peopleById}
              allAssignees={allAssignees}
              itemStages={itemStages}
              catLabelMap={catLabelMap}
              inventoryItems={inventoryItems}
              expandedItemId={expandedItemId}
              setExpandedItemId={setExpandedItemId}
              editingMistriItemId={editingMistriItemId}
              setEditingMistriItemId={setEditingMistriItemId}
              itemSpecDraft={itemSpecDraft}
              setItemSpecDraft={setItemSpecDraft}
              newMatForm={newMatForm}
              setNewMatForm={setNewMatForm}
              newItemName={newItemName}
              setNewItemName={setNewItemName}
              newItemQty={newItemQty}
              setNewItemQty={setNewItemQty}
              newItemUnitPrice={newItemUnitPrice}
              setNewItemUnitPrice={setNewItemUnitPrice}
              newItemMistri={newItemMistri}
              setNewItemMistri={setNewItemMistri}
              busyKey={busyKey}
              itemPhotoRef={itemPhotoRef}
              photoUploadItemIdRef={photoUploadItemIdRef}
              handleItemPatch={handleItemPatch}
              handleAddMaterial={handleAddMaterial}
              handlePullStockForMaterial={handlePullStockForMaterial}
              handleMaterialStatusPatch={handleMaterialStatusPatch}
              handleDeleteMaterial={handleDeleteMaterial}
              handleOpenAttachment={handleOpenAttachment}
              handleAddItem={handleAddItem}
            />
          ) : canMunim && activeTab === "pnl" ? (
            <OrderPnlTab projectId={order.id} />
          ) : (
            <OrderMaterialRollupTab
              order={order}
              allMaterials={allMaterials}
              matFilter={matFilter}
              setMatFilter={setMatFilter}
              copiedMsg={copiedMsg}
              groupedByCategory={groupedByCategory}
              inventoryItems={inventoryItems}
              busyKey={busyKey}
              orderWideMat={orderWideMat}
              setOrderWideMat={setOrderWideMat}
              handleCopyToOrderWhatsApp={handleCopyToOrderWhatsApp}
              handlePullStockForMaterial={handlePullStockForMaterial}
              handleBulkStatus={handleBulkStatus}
              handleAddOrderWideMaterial={handleAddOrderWideMaterial}
            />
          )}
        </div>
    </DrawerShell>
  );
}
