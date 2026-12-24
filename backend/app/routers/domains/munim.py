"""Domain 2: Munim Finance, Master Directory, Archive & Signed Media Endpoints."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.auth import CurrentUser, clear_auth_cache, get_current_user
from app.services import media_links
from app.services.needs_info_duplicates import enrich_needs_info_rows_local
from app.services.parallel_reads import run_parallel
from .common import (
    CustomerCreateRequest,
    CustomerPatchRequest,
    PersonCreateRequest,
    PersonPatchRequest,
    VendorCreateRequest,
    VendorPatchRequest,
    _pkg,
    _require_munim_access,
    _resolve_actor_flags,
    invalidate_actor_flags_cache,
)

router = APIRouter()


@router.get("/me")
def get_current_actor_profile(
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Return authenticated user profile and 3-portal access flags without triggering domain data."""
    sb = _pkg().get_supabase_admin()
    actor_id, actor_name, can_prod, can_munim, can_attendance = _resolve_actor_flags(sb, user)
    return {
        "person_id": actor_id,
        "display_name": actor_name,
        "identifier": user.identifier,
        "auth_type": user.auth_type,
        "can_login_prod": can_prod,
        "can_login_munim": can_munim,
        "can_login_attendance": can_attendance,
    }


@router.get("/munim/overview")
async def get_munim_overview(
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, actor_name = await asyncio.to_thread(_require_munim_access, sb, user)
    _, raw_payables = await asyncio.gather(
        pkg.zoho.ensure_fresh_owner_pulse(sb),
        pkg.zoho.fetch_zoho_open_bills(),
    )
    wave = await asyncio.to_thread(
        run_parallel,
        {
            "accounts": lambda: sb.table("payment_accounts").select("*").eq("is_active", True).order("sort_order").execute().data or [],
            "pnl": lambda: sb.table("v_project_pnl").select("*").eq("project_type", "customer").order("promised_delivery_date").limit(500).execute().data or [],
            "customers": lambda: sb.table("customers").select("*").eq("is_active", True).order("full_name").limit(200).execute().data or [],
            "vendors": lambda: sb.table("vendors").select("*").eq("is_active", True).order("canonical_name").limit(200).execute().data or [],
            "people": lambda: sb.table("people").select("*").eq("is_active", True).order("full_name").limit(200).execute().data or [],
            "needs_info": lambda: sb.table("v_needs_info_queue").select("*").execute().data or [],
            "goal_attachments": lambda: media_links.load_goal_attachment_index(sb),
        },
    )
    needs_info = await asyncio.to_thread(
        enrich_needs_info_rows_local, sb, wave["needs_info"], can_munim=True
    )
    raw_pnl = wave["pnl"]
    need_fb_ids = [
        str(r["project_id"])
        for r in raw_pnl
        if r.get("project_id") and r.get("order_total_source") is None
    ]
    items_by_pid: dict[str, list[dict[str, Any]]] = {}
    if need_fb_ids:
        pi_rows = await asyncio.to_thread(
            lambda: (
                sb.table("project_items")
                .select("id,project_id,quantity,unit_price_inr")
                .in_("project_id", need_fb_ids)
                .execute()
                .data
                or []
            )
        )
        for pi in pi_rows:
            items_by_pid.setdefault(str(pi.get("project_id") or ""), []).append(pi)
    pnl_rows = [
        pkg.step_executors.enrich_pnl_row_with_item_fallback(
            r, items_by_pid.get(str(r.get("project_id") or ""))
        )
        for r in raw_pnl
    ]
    accounts_receivable = pkg.step_executors.build_confirmed_receivables_summary(
        pnl_rows, customers_rows=wave["customers"]
    )
    accounts_payable = pkg.zoho.build_open_payables_summary(
        raw_payables,
        vendors_rows=wave["vendors"],
        attachment_index=wave["goal_attachments"],
    )

    return {
        "me": {"person_id": actor_id, "display_name": actor_name, "can_login_munim": True},
        "payment_accounts": wave["accounts"],
        "project_pnl": pnl_rows,
        "accounts_receivable": accounts_receivable,
        "accounts_payable": accounts_payable,
        "customers": wave["customers"],
        "vendors": wave["vendors"],
        "people": wave["people"],
        "needs_info": needs_info,
        "zoho_enabled": pkg.zoho.get_settings().zoho_enabled,
    }


@router.get("/munim/ledger")
async def get_munim_ledger(
    limit: int = Query(default=80, ge=1, le=500),
    offset: int = Query(default=0, ge=0, le=5000),
    account: str = Query(default=""),
    q: str = Query(default=""),
    entry_type: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    force: bool = Query(default=False),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    await asyncio.to_thread(_require_munim_access, sb, user)
    return await pkg.zoho.query_ledger_passbook(
        sb,
        limit=limit,
        offset=offset,
        account_query=account,
        party_query=q,
        entry_type=entry_type,
        date_from=date_from,
        date_to=date_to,
        force_refresh=force,
        max_pages=10,
        include_pending=True,
    )


@router.post("/munim/sync-zoho")
async def trigger_zoho_pulse_sync(
    force: bool = Query(default=False),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    await asyncio.to_thread(_require_munim_access, sb, user)
    pkg.zoho.invalidate_zoho_ledger_cache()
    pulse = await pkg.zoho.sync_owner_pulse_snapshot(sb)
    project_caches = await pkg.zoho.sync_project_financial_caches(sb, force=force)
    return {**pulse, "project_caches": project_caches}


@router.post("/munim/people")
def add_person_to_roster(
    body: PersonCreateRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    sb = _pkg().get_supabase_admin()
    _, _, can_prod, can_munim, _ = _resolve_actor_flags(sb, user)
    if not can_prod and not can_munim:
        raise HTTPException(
            status_code=403,
            detail="Production or Munim access required to create roster entries.",
        )
    if not can_munim and (
        body.person_type == "operator"
        or body.payout_aliases
        or body.monthly_salary_inr is not None
        or body.can_login_prod is not None
        or body.can_login_munim is not None
        or body.can_login_attendance is not None
        or body.track_attendance is not None
    ):
        raise HTTPException(
            status_code=403,
            detail="Munim finance access required to set salaries, portal access flags, operators, or payout aliases.",
        )
    payload = body.model_dump(exclude_none=True)
    if body.track_attendance is None:
        payload["track_attendance"] = body.person_type == "salaried_karigar"
    if body.person_type == "operator":
        if body.can_login_prod is None:
            payload["can_login_prod"] = True
        if body.can_login_munim is None:
            payload["can_login_munim"] = True
    res = sb.table("people").insert(payload).execute().data
    invalidate_actor_flags_cache()
    clear_auth_cache()
    return {"ok": True, "person": res[0]}


@router.patch("/munim/people/{person_id}")
def patch_person_in_roster(
    person_id: str,
    body: PersonPatchRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    _, _, can_prod, can_munim, _ = _resolve_actor_flags(sb, user)
    if not can_prod and not can_munim:
        raise HTTPException(
            status_code=403,
            detail="Production or Munim access required to modify roster entries.",
        )
    if not can_munim:
        existing = sb.table("people").select("person_type").eq("id", person_id).limit(1).execute().data or []
        if (
            (existing and existing[0].get("person_type") == "operator")
            or body.person_type == "operator"
            or body.payout_aliases is not None
            or body.monthly_salary_inr is not None
            or body.can_login_prod is not None
            or body.can_login_munim is not None
            or body.can_login_attendance is not None
            or body.track_attendance is not None
        ):
            raise HTTPException(
                status_code=403,
                detail="Munim finance access required to modify salaries, portal flags, operators, or bank payout aliases.",
            )
    res = pkg.step_executors.update_person_record(
        sb,
        person_id=person_id,
        full_name=body.full_name,
        hindi_name=body.hindi_name,
        person_type=body.person_type,
        role_tags=body.role_tags,
        phone=body.phone,
        email=body.email,
        aliases=body.aliases,
        payout_aliases=body.payout_aliases,
        monthly_salary_inr=body.monthly_salary_inr,
        can_login_prod=body.can_login_prod,
        can_login_munim=body.can_login_munim,
        can_login_attendance=body.can_login_attendance,
        track_attendance=body.track_attendance,
        is_active=body.is_active,
        replace_lists=True,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=404, detail=res.get("error", {}).get("message", "Person not found"))
    invalidate_actor_flags_cache()
    if (
        body.is_active is not None
        or body.email is not None
        or body.can_login_prod is not None
        or body.can_login_munim is not None
        or body.can_login_attendance is not None
    ):
        clear_auth_cache()
    return res


@router.post("/munim/vendors")
def add_vendor_to_directory(
    body: VendorCreateRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    sb = _pkg().get_supabase_admin()
    _require_munim_access(sb, user)
    payload = body.model_dump(exclude_none=True)
    if payload.get("gstin"):
        payload["gstin"] = str(payload["gstin"]).strip().upper()
    res = sb.table("vendors").insert(payload).execute().data
    return {"ok": True, "vendor": res[0]}


@router.patch("/munim/vendors/{vendor_id}")
async def patch_vendor_in_directory(
    vendor_id: str,
    body: VendorPatchRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    _require_munim_access(sb, user)
    res = await pkg.step_executors.update_vendor_record(
        sb,
        vendor_id=vendor_id,
        canonical_name=body.canonical_name,
        vendor_kind=body.vendor_kind,
        phone=body.phone,
        gstin=body.gstin,
        specialty=body.specialty,
        aliases=body.aliases,
        notes=body.notes,
        tracks_inventory=body.tracks_inventory,
        default_bill_split_pct=body.default_bill_split_pct,
        is_active=body.is_active,
        replace_lists_and_notes=True,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=404, detail=res.get("error", {}).get("message", "Vendor not found"))
    return res


@router.post("/munim/customers")
def add_customer_to_directory(
    body: CustomerCreateRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    _require_munim_access(sb, user)
    res = pkg.step_executors.create_standalone_customer(
        sb,
        full_name=body.full_name,
        area_landmark=body.area_landmark,
        phone=body.phone,
        aliases=body.aliases,
        notes=body.notes,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", {}).get("message", "Invalid customer"))
    return res


@router.patch("/munim/customers/{customer_id}")
async def patch_customer_in_directory(
    customer_id: str,
    body: CustomerPatchRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    _require_munim_access(sb, user)
    res = await pkg.step_executors.update_customer_record(
        sb,
        customer_id=customer_id,
        full_name=body.full_name,
        area_landmark=body.area_landmark,
        phone=body.phone,
        aliases=body.aliases,
        notes=body.notes,
        is_active=body.is_active,
        replace_lists_and_notes=True,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=404, detail=res.get("error", {}).get("message", "Customer not found"))
    return res


@router.get("/archive")
def search_archive(
    q: str = Query(default=""),
    user: CurrentUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    sb = _pkg().get_supabase_admin()
    _require_munim_access(sb, user)
    query = sb.table("historical_archive").select("*").order("doc_date", desc=True).limit(100)
    if q.strip():
        query = query.ilike("party_name", f"%{q.strip()}%")
    return query.execute().data or []


def _authorize_and_clean_media_path(
    sb: Any, user: CurrentUser, path: str
) -> str:
    _, _, can_prod, can_munim, can_attendance = _resolve_actor_flags(sb, user)
    try:
        clean_path = media_links.validate_media_object_path(path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid object path.") from exc
    if not can_prod and not can_munim:
        if not can_attendance or not clean_path.startswith("attendance_registers/"):
            raise HTTPException(
                status_code=403,
                detail="Not authorized to view this media attachment.",
            )
    return clean_path


@router.get("/media/signed-url")
def get_media_signed_url(
    path: str = Query(...),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, str]:
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    clean_path = _authorize_and_clean_media_path(sb, user, path)
    url = pkg.storage.generate_signed_url(clean_path, expiration_minutes=30)
    return {"url": url}


@router.get("/media/content")
def get_media_content(
    path: str = Query(...),
    user: CurrentUser = Depends(get_current_user),
) -> Response:
    """Stream private GCS attachment bytes directly for authorized in-app preview/download."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    clean_path = _authorize_and_clean_media_path(sb, user, path)
    try:
        raw_bytes = pkg.storage.download_bytes(clean_path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Attachment file not found.") from exc
    except Exception as exc:
        if getattr(exc, "code", None) == 404 or type(exc).__name__ == "NotFound":
            raise HTTPException(status_code=404, detail="Attachment file not found.") from exc
        raise HTTPException(
            status_code=502,
            detail="Could not load attachment from storage.",
        ) from exc

    media_type = media_links.infer_media_content_type(clean_path, raw_bytes)
    raw_name = clean_path.rsplit("/", 1)[-1]
    filename = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_name) or "attachment"
    return Response(
        content=raw_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        },
    )
