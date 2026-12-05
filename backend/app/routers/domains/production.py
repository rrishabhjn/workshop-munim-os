"""Domain 1: Production Lifecycle Endpoints (`/api/production/*`)."""

from __future__ import annotations

import asyncio
from typing import Any
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.auth import CurrentUser, get_current_user
from app.services.goal_primitives import merge_unique_str_list
from app.services.needs_info_duplicates import enrich_needs_info_rows_local
from app.services.parallel_reads import run_parallel
from .common import (
    BulkMaterialStatusRequest,
    FlatItemUpsertRequest,
    ItemMaterialCreateRequest,
    ItemMaterialPatchRequest,
    MAX_IMAGE_UPLOAD_BYTES,
    MAX_PDF_UPLOAD_BYTES,
    MaterialMoveRequest,
    OrderCreateRequest,
    OrderPatchRequest,
    PipelineMoveRequest,
    UndoEventsRequest,
    _filter_needs_info_rows,
    _pkg,
    _require_prod_access,
    _resolve_actor_flags,
    get_cached_production_lookups,
    read_upload_limited,
)

router = APIRouter()


@router.get("/production/overview")
def get_production_overview(
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, actor_name, can_prod, can_munim, can_attendance = _resolve_actor_flags(sb, user)
    if not can_prod and not can_munim:
        raise HTTPException(
            status_code=403,
            detail="Production portal access is disabled for your account.",
        )

    lookups = get_cached_production_lookups(sb)
    wave1 = run_parallel(
        {
            "people": lambda: (
                sb.table("people")
                .select("*")
                .eq("is_active", True)
                .order("full_name")
                .execute()
                .data
                or []
            ),
            "customers": lambda: (
                sb.table("customers")
                .select("*")
                .eq("is_active", True)
                .order("full_name")
                .limit(200)
                .execute()
                .data
                or []
            ),
            "orders": lambda: (
                sb.table("projects")
                .select("*")
                .eq("project_type", "customer")
                .order("updated_at", desc=True)
                .limit(120)
                .execute()
                .data
                or []
            ),
            "whos_raw": lambda: sb.table("v_whos_doing_what").select("*").execute().data or [],
            "needs_raw": lambda: sb.table("v_needs_info_queue").select("*").execute().data or [],
        }
    )
    people = wave1["people"]
    customers = wave1["customers"]
    orders = wave1["orders"]
    order_ids = [o["id"] for o in orders]
    items: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    order_movs: list[dict[str, Any]] = []
    inv_skus: list[dict[str, Any]] = []
    if order_ids:
        wave2 = run_parallel(
            {
                "items": lambda: (
                    sb.table("project_items")
                    .select("*")
                    .in_("project_id", order_ids)
                    .order("created_at")
                    .execute()
                    .data
                    or []
                ),
                "materials": lambda: (
                    sb.table("item_materials")
                    .select("*")
                    .in_("project_id", order_ids)
                    .order("created_at")
                    .execute()
                    .data
                    or []
                ),
                "order_movs": lambda: (
                    sb.table("inventory_movements")
                    .select("*")
                    .in_("project_id", order_ids)
                    .neq("is_undone", True)
                    .in_("movement_type", ["customer_attribution", "direct_order_receipt"])
                    .order("created_at", desc=True)
                    .execute()
                    .data
                    or []
                ),
                "inv_skus": lambda: (
                    sb.table("inventory_items")
                    .select("id,name,category,unit,aliases,avg_unit_cost_inr,on_hand_qty")
                    .eq("is_active", True)
                    .execute()
                    .data
                    or []
                ),
            }
        )
        items = wave2["items"]
        materials = wave2["materials"]
        order_movs = wave2["order_movs"]
        inv_skus = wave2["inv_skus"]

    cat_labels = {
        c["code"]: c["label"]
        for c in (lookups.get("material_categories") or [])
        if c.get("code")
    }
    raw_items_by_order: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        raw_items_by_order.setdefault(it["project_id"], []).append(
            pkg.step_executors.enrich_project_item_pricing(it)
        )
    raw_mats_by_order: dict[str, list[dict[str, Any]]] = {}
    for m in materials:
        raw_mats_by_order.setdefault(m["project_id"], []).append(m)
    movs_by_order: dict[str, list[dict[str, Any]]] = {}
    for mv in order_movs:
        if mv.get("project_id"):
            movs_by_order.setdefault(mv["project_id"], []).append(mv)

    enriched_orders: list[dict[str, Any]] = []
    for o in orders:
        oid = o["id"]
        o_items = raw_items_by_order.get(oid, [])
        o_mats = raw_mats_by_order.get(oid, [])
        item_name_map = {it["id"]: it.get("item_name") or "" for it in o_items}
        inv_sum = pkg.step_executors.build_order_inventory_summary(
            project_id=oid,
            project_code=o.get("project_code"),
            customer_name=o.get("customer_name"),
            materials=o_mats,
            movements=movs_by_order.get(oid, []),
            inventory_items=inv_skus,
            item_names=item_name_map,
            cat_labels=cat_labels,
        )
        pricing_by_mid = inv_sum["material_pricing_by_id"]
        priced_mats = [{**m, **pricing_by_mid.get(str(m.get("id") or ""), {})} for m in o_mats]
        mats_by_item: dict[str, list[dict[str, Any]]] = {}
        for pm in priced_mats:
            if pm.get("item_id"):
                mats_by_item.setdefault(pm["item_id"], []).append(pm)
        enriched_o_items = [{**it, "materials": mats_by_item.get(it["id"], [])} for it in o_items]
        order_pricing = pkg.step_executors.summarize_order_pricing(o.get("quoted_total"), enriched_o_items)
        enriched_orders.append(
            {
                **o,
                **order_pricing,
                "items": enriched_o_items,
                "item_materials": priced_mats,
                "inventory_summary": {
                    "actual_total_inr": inv_sum["actual_total_inr"],
                    "rate_pending_count": inv_sum["rate_pending_count"],
                    "estimated_total_inr": inv_sum["estimated_total_inr"],
                    "estimated_lines_count": inv_sum["estimated_lines_count"],
                    "unpriced_lines_count": inv_sum["unpriced_lines_count"],
                    "movement_count": inv_sum["movement_count"],
                    "unlinked_movements": inv_sum["unlinked_movements"],
                },
            }
        )
    whos_doing_what = pkg.step_executors.enrich_whos_doing_what_rows(sb, wave1["whos_raw"])
    needs_info = enrich_needs_info_rows_local(
        sb,
        _filter_needs_info_rows(wave1["needs_raw"], can_munim=can_munim),
        can_munim=can_munim,
    )
    sanitized_people = (
        people
        if can_munim
        else [
            {
                k: v
                for k, v in p.items()
                if k not in ("monthly_salary_inr", "payout_aliases", "metadata")
            }
            for p in people
        ]
    )

    return {
        "me": {
            "person_id": actor_id,
            "display_name": actor_name,
            "identifier": user.identifier,
            "auth_type": user.auth_type,
            "can_login_prod": can_prod,
            "can_login_munim": can_munim,
            "can_login_attendance": can_attendance,
        },
        "lookups": lookups,
        "people": sanitized_people,
        "customers": customers,
        "orders": enriched_orders,
        "whos_doing_what": whos_doing_what,
        "needs_info": needs_info,
    }


@router.post("/production/orders")
def create_production_order(
    body: OrderCreateRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _, _ = _require_prod_access(sb, user)
    return pkg.step_executors.create_customer_and_lead(
        sb,
        full_name=body.full_name,
        area_landmark=body.area_landmark,
        rough_scope=body.rough_scope,
        phone=body.phone,
        quoted_total=body.quoted_total,
        promised_delivery_date=body.promised_delivery_date,
        existing_customer_id=body.existing_customer_id,
        actor_person_id=actor_id,
    )


@router.patch("/production/orders/{project_id}")
def patch_production_order(
    project_id: str,
    body: OrderPatchRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    _require_prod_access(sb, user)
    res = pkg.step_executors.update_order_metadata(
        sb,
        project_id=project_id,
        quoted_total=body.quoted_total,
        paid_cache_inr=body.paid_cache_inr,
        promised_delivery_date=body.promised_delivery_date,
        rough_scope=body.rough_scope,
        site_area_landmark=body.site_area_landmark,
        phone=body.phone,
        boq_scope_changed=body.boq_scope_changed,
        boq_scope_note=body.boq_scope_note,
        payment_stage=body.payment_stage,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    extra_patch: dict[str, Any] = {}
    if body.customer_name is not None and body.customer_name.strip():
        extra_patch["customer_name"] = body.customer_name.strip()
    if extra_patch:
        upd = sb.table("projects").update(extra_patch).eq("id", project_id).execute().data
        if upd:
            res["order"] = upd[0]
    return res


@router.post("/production/orders/{project_id}/pipeline")
async def move_order_pipeline_stage(
    project_id: str,
    body: PipelineMoveRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _, _ = _require_prod_access(sb, user)
    res = await pkg.step_executors.transition_project_pipeline(
        sb,
        project_id=project_id,
        to_stage=body.to_stage,
        actor_person_id=actor_id,
        estimator_ids=body.estimator_ids,
        sizing_mistri_id=body.sizing_mistri_id,
        boq_scope_changed=body.boq_scope_changed,
        boq_scope_note=body.boq_scope_note,
        source_channel="web",
        note=body.note,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", {}).get("message", "Invalid transition"))
    return res


@router.post("/production/orders/{project_id}/material")
async def move_order_material_stage(
    project_id: str,
    body: MaterialMoveRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _, _ = _require_prod_access(sb, user)
    res = await pkg.step_executors.transition_material_track(
        sb,
        project_id=project_id,
        to_stage=body.to_stage,
        actor_person_id=actor_id,
        material_owner_id=body.material_owner_id,
        source_channel="web",
        note=body.note,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", {}).get("message", "Invalid transition"))
    return res


@router.post("/production/orders/{project_id}/items")
async def create_order_flat_item(
    project_id: str,
    body: FlatItemUpsertRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _, _ = _require_prod_access(sb, user)
    res = await pkg.step_executors.upsert_or_transition_item(
        sb,
        project_id=project_id,
        item_name=body.item_name,
        to_stage=body.to_stage,
        production_mistri_id=body.production_mistri_id,
        assembly_mistri_id=body.assembly_mistri_id,
        dimensions=body.dimensions,
        specs_notes=body.specs_notes,
        quantity=body.quantity,
        unit_price_inr=body.unit_price_inr,
        clear_unit_price=body.clear_unit_price,
        actor_person_id=actor_id,
        source_channel="web",
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", {}).get("message", "Failed adding item"))
    return res


@router.patch("/production/items/{item_id}")
async def update_order_flat_item(
    item_id: str,
    body: FlatItemUpsertRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _, _ = _require_prod_access(sb, user)
    cur = sb.table("project_items").select("project_id,stage").eq("id", item_id).limit(1).execute().data
    if not cur:
        raise HTTPException(status_code=404, detail="Item not found")
    res = await pkg.step_executors.upsert_or_transition_item(
        sb,
        project_id=cur[0]["project_id"],
        item_id=item_id,
        to_stage=body.to_stage or cur[0]["stage"],
        production_mistri_id=body.production_mistri_id,
        assembly_mistri_id=body.assembly_mistri_id,
        qc_passed_by_id=body.qc_passed_by_id,
        dimensions=body.dimensions,
        specs_notes=body.specs_notes,
        quantity=body.quantity,
        unit_price_inr=body.unit_price_inr,
        clear_unit_price=body.clear_unit_price,
        actor_person_id=actor_id,
        source_channel="web",
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", {}).get("message", "Failed updating item"))
    return res


@router.post("/production/items/{item_id}/materials")
async def add_item_raw_material(
    item_id: str,
    body: ItemMaterialCreateRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _, _ = _require_prod_access(sb, user)
    cur = sb.table("project_items").select("project_id").eq("id", item_id).limit(1).execute().data
    if not cur:
        raise HTTPException(status_code=404, detail="Item not found")
    res = await pkg.step_executors.add_item_materials_batch(
        sb,
        project_id=cur[0]["project_id"],
        item_id=item_id,
        materials=[body.model_dump()],
        actor_person_id=actor_id,
        source_channel="web",
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", {}).get("message", "Failed adding material"))
    return res


@router.post("/production/orders/{project_id}/materials")
async def add_order_wide_raw_material(
    project_id: str,
    body: ItemMaterialCreateRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Add a shared Order-Wide raw material line (no furniture item required)."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _, _ = _require_prod_access(sb, user)
    cur = sb.table("projects").select("id").eq("id", project_id).limit(1).execute().data
    if not cur:
        raise HTTPException(status_code=404, detail="Order not found")
    res = await pkg.step_executors.add_item_materials_batch(
        sb,
        project_id=project_id,
        item_id=None,
        materials=[body.model_dump()],
        actor_person_id=actor_id,
        source_channel="web",
        allow_order_wide=True,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", {}).get("message", "Failed adding order material"))
    return res


@router.patch("/production/materials/{material_id}")
def patch_item_raw_material(
    material_id: str,
    body: ItemMaterialPatchRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _, _ = _require_prod_access(sb, user)
    res = pkg.step_executors.update_item_materials_rows(
        sb,
        material_ids=[material_id],
        patch=body.model_dump(exclude_none=True),
        actor_person_id=actor_id,
        source_channel="web",
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", {}).get("message", "Failed updating material"))
    return res


@router.post("/production/orders/{project_id}/materials/bulk-status")
def bulk_update_order_materials_status(
    project_id: str,
    body: BulkMaterialStatusRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _, _ = _require_prod_access(sb, user)
    rows = (
        sb.table("item_materials")
        .select("id")
        .eq("project_id", project_id)
        .in_("id", body.material_ids)
        .execute()
        .data
        or []
    )
    valid_ids = [r["id"] for r in rows]
    if not valid_ids:
        raise HTTPException(status_code=404, detail="No matching material lines on this order")
    res = pkg.step_executors.update_item_materials_rows(
        sb,
        material_ids=valid_ids,
        patch={"status": body.status},
        actor_person_id=actor_id,
        source_channel="web",
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", {}).get("message", "Failed updating material status"))
    return res


@router.delete("/production/materials/{material_id}")
def delete_item_raw_material(
    material_id: str,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _, _ = _require_prod_access(sb, user)
    res = pkg.step_executors.delete_item_material_row(
        sb,
        material_id=material_id,
        actor_person_id=actor_id,
        source_channel="web",
    )
    if not res.get("ok"):
        raise HTTPException(status_code=404, detail=res.get("error", {}).get("message", "Material line not found"))
    return res


@router.post("/production/undo")
def undo_production_events(
    body: UndoEventsRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _, _ = _require_prod_access(sb, user)
    reverted = pkg.step_executors.undo_stage_events(sb, body.event_ids, actor_person_id=actor_id)
    return {"ok": True, "reverted": reverted}


@router.get("/production/orders/{project_id}/timeline")
def get_order_timeline(
    project_id: str,
    user: CurrentUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    sb = _pkg().get_supabase_admin()
    _require_prod_access(sb, user)
    events = (
        sb.table("stage_events")
        .select("*")
        .eq("project_id", project_id)
        .order("created_at", desc=True)
        .limit(60)
        .execute()
        .data
        or []
    )
    people_map = {
        p["id"]: p["full_name"]
        for p in (sb.table("people").select("id,full_name").execute().data or [])
    }
    items_map = {
        i["id"]: i["item_name"]
        for i in (sb.table("project_items").select("id,item_name").eq("project_id", project_id).execute().data or [])
    }
    return [
        {
            **e,
            "actor_name": people_map.get(e.get("actor_person_id"), "System"),
            "assigned_names": [people_map.get(pid, "") for pid in (e.get("assigned_people_ids") or []) if pid in people_map],
            "item_name": items_map.get(e.get("item_id")),
        }
        for e in events
    ]


def _detect_upload_kind(raw: bytes, declared_mime: str | None, filename: str | None, *, allow_pdf: bool) -> str:
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    dm = (declared_mime or "").split(";")[0].strip().lower()
    fname = (filename or "").strip().lower()
    kind: str | None = None
    if raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n" or (len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"):
        kind = "image"
    elif allow_pdf and raw[:16].lstrip().startswith(b"%PDF-"):
        kind = "pdf"
    elif dm in {"image/jpeg", "image/jpg", "image/png", "image/webp"} or fname.endswith((".jpg", ".jpeg", ".png", ".webp")):
        kind = "image"
    elif allow_pdf and (dm == "application/pdf" or fname.endswith(".pdf")):
        kind = "pdf"
    if kind is None:
        allowed = "JPG, PNG, WEBP, or PDF" if allow_pdf else "JPG, PNG, or WEBP image"
        raise HTTPException(status_code=400, detail=f"Unsupported file format. Upload {allowed}.")
    if kind == "pdf" and len(raw) > MAX_PDF_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds the 10 MB upload limit.")
    if kind == "image" and len(raw) > MAX_IMAGE_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Image exceeds the 5 MB upload limit.")
    return kind


@router.post("/production/orders/{project_id}/attachments")
async def upload_order_attachment(
    project_id: str,
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    raw = await read_upload_limited(
        file, max_bytes=MAX_PDF_UPLOAD_BYTES, label="Attachment"
    )
    kind = _detect_upload_kind(raw, file.content_type, file.filename, allow_pdf=True)

    def _save() -> dict[str, Any]:
        _require_prod_access(sb, user)
        p_rows = sb.table("projects").select("id,metadata").eq("id", project_id).limit(1).execute().data or []
        if not p_rows:
            raise HTTPException(status_code=404, detail="Order not found")

        tok = uuid.uuid4().hex[:10]
        if kind == "pdf":
            gcs_path = f"orders/{project_id}/spec-{tok}.pdf"
            pkg.storage.upload_bytes(gcs_path, raw, content_type="application/pdf")
        else:
            gcs_path = f"orders/{project_id}/att-{tok}.webp"
            pkg.storage.upload_image_as_webp(gcs_path, raw)

        meta = dict(p_rows[0].get("metadata") or {})
        merged_paths = merge_unique_str_list(meta.get("uploaded_gcs_paths"), [gcs_path])
        meta["uploaded_gcs_paths"] = merged_paths
        sb.table("projects").update({"metadata": meta}).eq("id", project_id).execute()
        return {"ok": True, "project_id": project_id, "path": gcs_path, "uploaded_gcs_paths": merged_paths}

    return await asyncio.to_thread(_save)


@router.post("/production/items/{item_id}/photo")
async def upload_item_photo(
    item_id: str,
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    raw = await read_upload_limited(
        file, max_bytes=MAX_IMAGE_UPLOAD_BYTES, label="Photo"
    )
    _detect_upload_kind(raw, file.content_type, file.filename, allow_pdf=False)

    def _save() -> dict[str, Any]:
        _require_prod_access(sb, user)
        it_rows = sb.table("project_items").select("id,project_id,metadata").eq("id", item_id).limit(1).execute().data or []
        if not it_rows:
            raise HTTPException(status_code=404, detail="Furniture item not found")

        gcs_path = f"items/{item_id}/photo-{uuid.uuid4().hex[:10]}.webp"
        pkg.storage.upload_image_as_webp(gcs_path, raw)

        meta = dict(it_rows[0].get("metadata") or {})
        photo_paths = merge_unique_str_list(meta.get("photo_paths"), [gcs_path])
        meta["photo_paths"] = photo_paths
        sb.table("project_items").update({"pre_pack_photo_path": gcs_path, "metadata": meta}).eq("id", item_id).execute()
        return {"ok": True, "item_id": item_id, "pre_pack_photo_path": gcs_path, "photo_paths": photo_paths}

    return await asyncio.to_thread(_save)
