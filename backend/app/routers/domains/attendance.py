"""Isolated Worker Attendance Portal Endpoints (`/api/attendance/*`, strictly zero financials)."""

from __future__ import annotations

import asyncio
from datetime import datetime
import re
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from app.auth import CurrentUser, get_current_user
from app.services import attendance_ocr, attendance_parser
from app.services.goal_primitives import IST
from app.services.parallel_reads import run_parallel
from .common import (
    MAX_ATTENDANCE_UPLOAD_FILES,
    MAX_IMAGE_UPLOAD_BYTES,
    _pkg,
    _require_attendance_access,
    read_upload_limited,
)

router = APIRouter()

_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class LocationSplitPayload(BaseModel):
    site_location: str = Field(min_length=1, max_length=120)
    site_project_id: str | None = None
    hours: float = Field(gt=0, le=24)


class AttendanceCellUpsertRequest(BaseModel):
    person_id: str
    work_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    status: str = Field(default="present")
    start_time_local: str | None = None
    end_time_local: str | None = None
    explicit_lunch_minutes: int | None = Field(default=None, ge=0)
    raw_cell_text: str | None = None
    notes: str | None = None
    site_location: str | None = None
    site_project_id: str | None = None
    location_splits: list[LocationSplitPayload] | None = None


class MarkTodayEntryPayload(BaseModel):
    person_id: str
    status: str = "present"
    start_time_local: str | None = None
    end_time_local: str | None = None
    explicit_lunch_minutes: int | None = Field(default=None, ge=0)
    notes: str | None = None
    site_location: str | None = None
    site_project_id: str | None = None
    location_splits: list[LocationSplitPayload] | None = None


class MarkTodayRequest(BaseModel):
    work_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    entries: list[MarkTodayEntryPayload] = Field(min_length=1)


class UploadCommitRequest(BaseModel):
    cells: list[dict[str, Any]] = Field(default_factory=list)
    column_mappings: list[dict[str, Any]] = Field(default_factory=list)


class AttendanceWorkerCreateRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    hindi_name: str | None = None
    aliases: list[str] = Field(default_factory=list)
    role_tags: list[str] = Field(default_factory=list)


def _normalize_month(month: str | None) -> str:
    val = (month or datetime.now(IST).strftime("%Y-%m")).strip()
    if not _MONTH_RE.match(val):
        raise HTTPException(status_code=400, detail="Month must be YYYY-MM.")
    return val


def _format_site_option_label(row: dict[str, Any], *, aliases: list[str] | None = None) -> str | None:
    cname = str(row.get("customer_name") or row.get("full_name") or "").strip()
    area = str(row.get("site_area_landmark") or row.get("area_landmark") or "").strip()
    if not cname:
        return None
    label = (
        f"{cname} ({area})"
        if area and f"({area})".lower() not in cname.lower()
        else cname
    )
    extra_aliases: list[str] = []
    low_lbl = label.lower()
    for a in aliases or []:
        clean_a = str(a or "").strip()
        if clean_a and clean_a.lower() not in low_lbl and clean_a.lower() not in {x.lower() for x in extra_aliases}:
            extra_aliases.append(clean_a)
        if len(extra_aliases) >= 2:
            break
    if extra_aliases:
        label = f"{label} · {', '.join(extra_aliases)}"
    return label[:120]


def _load_sanitized_site_options(sb: Any) -> list[dict[str, str]]:
    """Return active Customer Site ID + non-financial label pairs ONLY (zero orders/INR/phones)."""
    rows = (
        sb.table("projects")
        .select("id,customer_id,customer_name,site_area_landmark,status")
        .eq("project_type", "customer")
        .order("updated_at", desc=True)
        .limit(120)
        .execute()
        .data
        or []
    )
    cust_rows = (
        sb.table("customers")
        .select("id,full_name,area_landmark,aliases,is_active")
        .execute()
        .data
        or []
    )
    cust_by_id = {
        str(c["id"]): c for c in cust_rows if c.get("id") and c.get("is_active", True) is not False
    }
    customers_with_active_project: set[str] = set()
    out: list[dict[str, str]] = []
    for r in rows:
        if str(r.get("status") or "active") != "active":
            continue
        cid = str(r.get("customer_id") or "").strip()
        if cid:
            customers_with_active_project.add(cid)
        cname_low = str(r.get("customer_name") or "").strip().lower()
        if cname_low:
            customers_with_active_project.add(cname_low)
        cust = cust_by_id.get(cid)
        label = _format_site_option_label(r, aliases=(cust or {}).get("aliases"))
        if not label:
            continue
        out.append({"id": str(r["id"]), "label": label})

    for c in sorted(cust_by_id.values(), key=lambda x: str(x.get("full_name") or "").lower()):
        cid = str(c["id"])
        cname_low = str(c.get("full_name") or "").strip().lower()
        if cid in customers_with_active_project or (cname_low and cname_low in customers_with_active_project):
            continue
        lbl = _format_site_option_label(c, aliases=c.get("aliases"))
        if not lbl:
            continue
        out.append({"id": f"cust:{cid}", "label": f"{lbl[:109]} [New Site]"})
    return out


def _load_customer_site_maps(
    sb: Any,
) -> tuple[set[str], set[str], dict[str, str]]:
    """Return (active_customer_site_ids, non_deleted_customer_site_ids, label_by_id)."""
    rows = (
        sb.table("projects")
        .select("id,customer_name,site_area_landmark,status")
        .eq("project_type", "customer")
        .order("updated_at", desc=True)
        .limit(500)
        .execute()
        .data
        or []
    )
    active_ids: set[str] = set()
    all_ids: set[str] = set()
    label_by_id: dict[str, str] = {}
    for r in rows:
        sid = str(r.get("id") or "").strip()
        if not sid:
            continue
        st = str(r.get("status") or "active").lower()
        if st == "deleted":
            continue
        all_ids.add(sid)
        if st == "active":
            active_ids.add(sid)
        label = _format_site_option_label(r)
        if label:
            label_by_id[sid] = label
    return active_ids, all_ids, label_by_id


def _load_people_validation_sets(sb: Any) -> tuple[set[str], set[str]]:
    """Return (all_person_ids, active_tracked_person_ids) for Attendance write validation."""
    rows = (
        sb.table("people")
        .select("id,person_type,is_active,track_attendance")
        .execute()
        .data
        or []
    )
    all_ids: set[str] = set()
    tracked_ids: set[str] = set()
    for r in rows:
        pid = str(r.get("id") or "").strip()
        if not pid:
            continue
        all_ids.add(pid)
        if attendance_parser.is_attendance_tracked_person(r):
            tracked_ids.add(pid)
    return all_ids, tracked_ids


def _validate_attendance_write_entry(
    *,
    person_id: str,
    site_project_id: str | None,
    location_splits: list[LocationSplitPayload] | None,
    existing_row: dict[str, Any] | None,
    all_person_ids: set[str],
    tracked_person_ids: set[str],
    active_site_ids: set[str],
    all_customer_site_ids: set[str],
) -> None:
    """Validate worker & customer site references (strict for new rows; allows historical edits)."""
    pid = str(person_id or "").strip()
    if pid not in all_person_ids:
        raise HTTPException(status_code=400, detail="Unknown worker person_id.")
    if existing_row is None and pid not in tracked_person_ids:
        raise HTTPException(
            status_code=400,
            detail="Worker is not an active attendance-tracked employee.",
        )

    referenced_sites: list[str] = []
    if site_project_id and str(site_project_id).strip():
        referenced_sites.append(str(site_project_id).strip())
    for sp in location_splits or []:
        spid = str(getattr(sp, "site_project_id", None) or "").strip()
        if spid:
            referenced_sites.append(spid)

    for sid in referenced_sites:
        if existing_row is None:
            if sid not in active_site_ids:
                raise HTTPException(
                    status_code=400,
                    detail="Selected customer site is invalid or no longer active.",
                )
        if sid not in all_customer_site_ids:
            raise HTTPException(
                status_code=400,
                detail="Invalid customer site_project_id.",
            )


def _resolve_customer_site_token(
    sb: Any,
    raw_sid: str,
    *,
    resolved_cache: dict[str, str],
    active_site_ids: set[str],
    all_customer_site_ids: set[str],
    site_label_by_id: dict[str, str],
) -> tuple[str, bool]:
    """Promote 'cust:<customer_id>' to an active customer execution project (once per batch)."""
    cid = raw_sid[5:].strip()
    if cid in resolved_cache:
        return resolved_cache[cid], False

    cust_rows = (
        sb.table("customers").select("id,full_name,area_landmark,phone,is_active").eq("id", cid).limit(1).execute().data
        or []
    )
    if not cust_rows or cust_rows[0].get("is_active") is False:
        raise HTTPException(status_code=400, detail="Selected customer site is invalid or no longer active.")
    cust = cust_rows[0]
    existing_prjs = (
        sb.table("projects")
        .select("id,customer_name,site_area_landmark,status")
        .eq("customer_id", cid).eq("project_type", "customer").eq("status", "active").limit(1).execute().data
        or []
    )
    created_new = False
    if existing_prjs:
        prj = existing_prjs[0]
    else:
        code = f"PRJ-{datetime.now(IST).strftime('%y%m%d-%H%M%S')}"
        ins = sb.table("projects").insert({
            "project_code": code,
            "project_type": "customer",
            "customer_id": cust["id"],
            "customer_name": cust["full_name"],
            "site_area_landmark": cust.get("area_landmark"),
            "phone": cust.get("phone"),
            "rough_scope": "Site work (from Attendance)",
            "pipeline_stage": "execution",
            "material_stage": "not_started",
            "payment_stage": "advance_pending",
            "status": "active",
        }).execute().data or []
        prj = ins[0]
        created_new = True

    pid = str(prj["id"])
    resolved_cache[cid] = pid
    active_site_ids.add(pid)
    all_customer_site_ids.add(pid)
    lbl = _format_site_option_label(prj)
    if lbl:
        site_label_by_id[pid] = lbl
    return pid, created_new


def _normalize_and_resolve_attendance_location(
    sb: Any,
    *,
    site_location: str | None,
    site_project_id: str | None,
    location_splits: list[LocationSplitPayload] | None,
    resolved_cache: dict[str, str],
    active_site_ids: set[str],
    all_customer_site_ids: set[str],
    site_label_by_id: dict[str, str],
) -> tuple[str | None, str | None, list[LocationSplitPayload] | None, bool]:
    """Normalize 'Factory' casing, block duplicate split legs, and promote cust:<id> site options."""
    created_any = False
    norm_loc = site_location
    norm_pid = str(site_project_id).strip() if site_project_id and str(site_project_id).strip() else None

    if norm_loc and norm_loc.strip().lower() == "factory":
        norm_loc = "factory"
        if not norm_pid:
            norm_pid = None

    if norm_pid and norm_pid.startswith("cust:"):
        norm_pid, created = _resolve_customer_site_token(
            sb, norm_pid, resolved_cache=resolved_cache, active_site_ids=active_site_ids,
            all_customer_site_ids=all_customer_site_ids, site_label_by_id=site_label_by_id,
        )
        created_any = created_any or created
        norm_loc = site_label_by_id.get(norm_pid) or norm_loc

    norm_splits: list[LocationSplitPayload] | None = None
    if location_splits is not None:
        norm_splits = []
        seen_keys: set[tuple[str, ...]] = set()
        for sp in location_splits:
            sp_loc = str(sp.site_location or "").strip()
            sp_pid = str(sp.site_project_id).strip() if sp.site_project_id and str(sp.site_project_id).strip() else None
            if sp_loc.lower() == "factory":
                sp_loc, sp_pid = "factory", None
            elif sp_pid and sp_pid.startswith("cust:"):
                sp_pid, created = _resolve_customer_site_token(
                    sb, sp_pid, resolved_cache=resolved_cache, active_site_ids=active_site_ids,
                    all_customer_site_ids=all_customer_site_ids, site_label_by_id=site_label_by_id,
                )
                created_any = created_any or created
                sp_loc = site_label_by_id.get(sp_pid) or sp_loc

            dup_key: tuple[str, ...] = (
                ("project", sp_pid)
                if sp_pid
                else (("factory",) if sp_loc.lower() == "factory" else ("custom", sp_loc.lower()))
            )
            if dup_key in seen_keys:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot split into the same location twice — combine hours into one row.",
                )
            seen_keys.add(dup_key)
            norm_splits.append(LocationSplitPayload(site_location=sp_loc or "factory", site_project_id=sp_pid, hours=sp.hours))
    return norm_loc, norm_pid, norm_splits, created_any


def _fmt_hhmm(val: Any) -> str | None:
    txt = str(val or "").strip()
    return txt[:5] if len(txt) >= 5 else (txt or None)


def _sanitize_attendance_row(row: dict[str, Any]) -> dict[str, Any]:
    """Strip allocation UUIDs while keeping non-financial site label, active site ID & splits."""
    meta = row.get("metadata") or {}
    clean_splits = [
        {k: v for k, v in leg.items() if k != "allocation_id"}
        for leg in (row.get("location_splits") or [])
        if isinstance(leg, dict)
    ]
    return {
        "id": str(row.get("id") or ""),
        "person_id": str(row.get("person_id") or ""),
        "work_date": str(row.get("work_date") or ""),
        "attendance_status": str(row.get("attendance_status") or "present"),
        "start_time_local": _fmt_hhmm(row.get("start_time_local")),
        "end_time_local": _fmt_hhmm(row.get("end_time_local")),
        "lunch_minutes": int(row.get("lunch_minutes") or 0),
        "worked_minutes": row.get("worked_minutes"),
        "extra_minutes": int(row.get("extra_minutes") or 0),
        "overtime_minutes": int(row.get("overtime_minutes") or 0),
        "raw_cell_text": row.get("raw_cell_text"),
        "notes": row.get("notes"),
        "site_location": str(row.get("site_location") or "factory"),
        "site_project_id": str(row["site_project_id"]) if row.get("site_project_id") else None,
        "location_splits": clean_splits,
        "is_attributed": attendance_parser.is_attendance_row_attributed(row),
        "needs_review": bool(meta.get("needs_review")),
        "raw_site_note": meta.get("raw_site_note"),
    }


def _sanitize_worker_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row.get("id") or ""),
        "full_name": str(row.get("full_name") or ""),
        "hindi_name": (str(row.get("hindi_name") or "").strip() or None),
        "aliases": list(row.get("aliases") or []),
        "role_tags": list(row.get("role_tags") or []),
        "person_type": str(row.get("person_type") or "salaried_karigar"),
    }


def _ensure_month_unlocked(sb: Any, month: str) -> None:
    if attendance_ocr._is_month_locked(sb, month):
        raise HTTPException(
            status_code=409,
            detail=f"Attendance for {month} is locked by Owner/Munim.",
        )


def _sign_paths_best_effort(pkg: Any, paths: list[str]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for p in paths or []:
        url = ""
        try:
            url = pkg.storage.generate_signed_url(p, expiration_minutes=30)
        except Exception:
            url = f"/api/media/signed-url?path={p}"
        out.append({"path": p, "url": url})
    return out


@router.get("/attendance/month")
def get_attendance_month_view(
    month: str | None = Query(default=None),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Return non-financial monthly grid, sanitized workers, hours summary, and recent register uploads."""
    sb = _pkg().get_supabase_admin()
    _require_attendance_access(sb, user)
    ym = _normalize_month(month)

    wave = run_parallel(
        {
            "workers": lambda: attendance_ocr._load_sanitized_workers(sb),
            "lock_info": lambda: attendance_ocr._is_month_locked(sb, ym),
            "raw_rows": lambda: attendance_ocr._load_month_existing_rows(sb, ym),
            "uploads_raw": lambda: (
                sb.table("attendance_uploads")
                .select("id,attendance_month,status,scan_mode,source_channel,gcs_paths,diff_summary,created_at")
                .eq("attendance_month", ym)
                .order("created_at", desc=True)
                .limit(5)
                .execute()
                .data
                or []
            ),
            "site_options": lambda: _load_sanitized_site_options(sb),
        }
    )
    workers = wave["workers"]
    lock_info = wave["lock_info"]
    raw_rows = wave["raw_rows"]
    sanitized_rows = [_sanitize_attendance_row(r) for r in raw_rows]
    summary = attendance_parser.compute_worker_monthly_summary(
        workers,
        raw_rows,
        month=ym,
        include_financials=False,
    )

    recent_uploads = [
        {
            "id": str(u["id"]),
            "attendance_month": u["attendance_month"],
            "status": u["status"],
            "scan_mode": u["scan_mode"],
            "source_channel": u["source_channel"],
            "counts": (u.get("diff_summary") or {}).get("counts") or {},
            "created_at": u.get("created_at"),
        }
        for u in wave["uploads_raw"]
    ]

    site_options = wave["site_options"]
    return {
        "month": ym,
        "is_locked": bool(lock_info),
        "lock_info": lock_info,
        "workers": workers,
        "site_options": site_options,
        "rows": sanitized_rows,
        "summary": summary,
        "recent_uploads": recent_uploads,
    }


@router.post("/attendance/upload")
async def upload_register_photos(
    files: list[UploadFile] = File(...),
    month: str = Form(...),
    scan_mode: str = Form(default="recent_3d"),
    reference_day: int | None = Form(default=None),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Upload 1+ handwritten register photos -> Gemini Helium OCR -> draft + recent 3-day diff."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _, _ = await asyncio.to_thread(_require_attendance_access, sb, user)
    ym = _normalize_month(month)

    if not files:
        raise HTTPException(status_code=400, detail="Upload at least one register photo.")
    if len(files) > MAX_ATTENDANCE_UPLOAD_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"Upload at most {MAX_ATTENDANCE_UPLOAD_FILES} register photos per scan.",
        )

    img_payloads: list[tuple[bytes, str]] = []
    for f in files:
        raw = await read_upload_limited(
            f, max_bytes=MAX_IMAGE_UPLOAD_BYTES, label="Register photo"
        )
        if not raw:
            continue
        ct = (f.content_type or "image/jpeg").lower()
        if not (ct.startswith("image/") or raw.startswith(b"\xff\xd8") or raw.startswith(b"\x89PNG")):
            raise HTTPException(status_code=400, detail="Only JPG, PNG, or WEBP register photos are supported.")
        img_payloads.append((raw, ct if ct.startswith("image/") else "image/jpeg"))

    if not img_payloads:
        raise HTTPException(status_code=400, detail="Uploaded image file is empty.")

    draft = await attendance_ocr.create_attendance_upload_draft(
        sb,
        files=img_payloads,
        month=ym,
        scan_mode="full_month" if scan_mode == "full_month" else "recent_3d",
        uploaded_by_person_id=actor_id,
        source_channel="web",
        reference_day=reference_day,
    )
    draft["media"] = await asyncio.to_thread(
        _sign_paths_best_effort, pkg, draft.get("gcs_paths") or []
    )
    return draft


@router.get("/attendance/uploads/{upload_id}")
def get_attendance_upload_draft(
    upload_id: str,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Load a pending or committed register OCR draft (including ?upload=<id> from Telegram)."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    _require_attendance_access(sb, user)

    rows = sb.table("attendance_uploads").select("*").eq("id", upload_id).limit(1).execute().data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Attendance upload draft not found.")
    u = rows[0]
    ym = str(u.get("attendance_month") or datetime.now(IST).strftime("%Y-%m"))
    workers = attendance_ocr._load_sanitized_workers(sb)
    lock_info = attendance_ocr._is_month_locked(sb, ym)
    return {
        "upload_id": str(u["id"]),
        "month": ym,
        "scan_mode": u.get("scan_mode") or "recent_3d",
        "status": u.get("status") or "draft",
        "source_channel": u.get("source_channel") or "web",
        "gcs_paths": list(u.get("gcs_paths") or []),
        "media": _sign_paths_best_effort(pkg, list(u.get("gcs_paths") or [])),
        "is_locked": bool(lock_info),
        "lock_info": lock_info,
        "workers": workers,
        "site_options": _load_sanitized_site_options(sb),
        "diff": u.get("diff_summary") or {},
    }


@router.post("/attendance/uploads/{upload_id}/commit")
def commit_attendance_upload(
    upload_id: str,
    body: UploadCommitRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Commit reviewed OCR cells & column mappings for an upload draft."""
    sb = _pkg().get_supabase_admin()
    actor_id, _, _ = _require_attendance_access(sb, user)
    res = attendance_ocr.commit_attendance_upload_draft(
        sb,
        upload_id=upload_id,
        cells=body.cells,
        column_mappings=body.column_mappings,
        actor_person_id=actor_id,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=int(res.get("status_code") or 400), detail=res.get("error") or "Failed committing upload.")
    return {
        "ok": True,
        "upload_id": res["upload_id"],
        "month": res["month"],
        "saved_count": res["saved_count"],
        "skipped_locked_count": res["skipped_locked_count"],
        "rows": [_sanitize_attendance_row(r) for r in res.get("rows") or []],
    }


@router.put("/attendance/cell")
def update_single_attendance_cell(
    body: AttendanceCellUpsertRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Directly edit or create a single (person_id, work_date) cell with deterministic hour math."""
    sb = _pkg().get_supabase_admin()
    actor_id, _, _ = _require_attendance_access(sb, user)
    _ensure_month_unlocked(sb, body.work_date[:7])
    pre = run_parallel(
        {
            "people_sets": lambda: _load_people_validation_sets(sb),
            "site_maps": lambda: _load_customer_site_maps(sb),
            "existing_rows": lambda: (
                sb.table("worker_attendance")
                .select("*")
                .eq("person_id", body.person_id)
                .eq("work_date", body.work_date)
                .limit(1)
                .execute()
                .data
                or []
            ),
        }
    )
    all_person_ids, tracked_person_ids = pre["people_sets"]
    active_site_ids, all_customer_site_ids, site_label_by_id = pre["site_maps"]
    existing_row = pre["existing_rows"][0] if pre["existing_rows"] else None
    norm_loc, norm_pid, norm_splits, created_any = _normalize_and_resolve_attendance_location(
        sb,
        site_location=body.site_location,
        site_project_id=body.site_project_id,
        location_splits=body.location_splits,
        resolved_cache={},
        active_site_ids=active_site_ids,
        all_customer_site_ids=all_customer_site_ids,
        site_label_by_id=site_label_by_id,
    )
    _validate_attendance_write_entry(
        person_id=body.person_id,
        site_project_id=norm_pid,
        location_splits=norm_splits,
        existing_row=existing_row,
        all_person_ids=all_person_ids,
        tracked_person_ids=tracked_person_ids,
        active_site_ids=active_site_ids,
        all_customer_site_ids=all_customer_site_ids,
    )
    res = attendance_ocr.upsert_worker_attendance_cell(
        sb,
        person_id=body.person_id,
        work_date=body.work_date,
        status=body.status,
        start_time_local=body.start_time_local,
        end_time_local=body.end_time_local,
        explicit_lunch_minutes=body.explicit_lunch_minutes,
        raw_cell_text=body.raw_cell_text,
        notes=body.notes,
        edited_by_person_id=actor_id,
        site_location=norm_loc,
        site_project_id=norm_pid,
        location_splits=(
            [sp.model_dump() for sp in norm_splits]
            if norm_splits is not None
            else None
        ),
        site_label_by_id=site_label_by_id,
        existing_row=existing_row,
        skip_existing_lookup=True,
    )
    if not res.get("ok"):
        code = 409 if res.get("skipped_locked_attributed") else 400
        raise HTTPException(status_code=code, detail=res.get("error") or "Failed saving attendance cell.")
    out_cell: dict[str, Any] = {"ok": True, "action": res["action"], "row": _sanitize_attendance_row(res["row"])}
    if created_any:
        out_cell["site_options"] = _load_sanitized_site_options(sb)
    return out_cell


@router.post("/attendance/mark-today")
def mark_today_attendance_batch(
    body: MarkTodayRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Quick batch upsert for today's IST worker attendance."""
    sb = _pkg().get_supabase_admin()
    actor_id, _, _ = _require_attendance_access(sb, user)
    w_date = body.work_date or datetime.now(IST).date().isoformat()
    if not _DATE_RE.match(w_date):
        raise HTTPException(status_code=400, detail="work_date must be YYYY-MM-DD.")
    _ensure_month_unlocked(sb, w_date[:7])
    pre = run_parallel(
        {
            "people_sets": lambda: _load_people_validation_sets(sb),
            "site_maps": lambda: _load_customer_site_maps(sb),
            "existing_rows": lambda: (
                sb.table("worker_attendance")
                .select("*")
                .eq("work_date", w_date)
                .execute()
                .data
                or []
            ),
        }
    )
    all_person_ids, tracked_person_ids = pre["people_sets"]
    active_site_ids, all_customer_site_ids, site_label_by_id = pre["site_maps"]
    existing_by_pid = {str(r["person_id"]): r for r in pre["existing_rows"]}
    resolved_cache: dict[str, str] = {}
    created_any_site = False
    norm_entries: list[MarkTodayEntryPayload] = []
    for entry in body.entries:
        n_loc, n_pid, n_splits, created = _normalize_and_resolve_attendance_location(
            sb,
            site_location=entry.site_location,
            site_project_id=entry.site_project_id,
            location_splits=entry.location_splits,
            resolved_cache=resolved_cache,
            active_site_ids=active_site_ids,
            all_customer_site_ids=all_customer_site_ids,
            site_label_by_id=site_label_by_id,
        )
        created_any_site = created_any_site or created
        _validate_attendance_write_entry(
            person_id=entry.person_id,
            site_project_id=n_pid,
            location_splits=n_splits,
            existing_row=existing_by_pid.get(entry.person_id),
            all_person_ids=all_person_ids,
            tracked_person_ids=tracked_person_ids,
            active_site_ids=active_site_ids,
            all_customer_site_ids=all_customer_site_ids,
        )
        norm_entries.append(
            entry.model_copy(
                update={
                    "site_location": n_loc,
                    "site_project_id": n_pid,
                    "location_splits": n_splits,
                }
            )
        )

    def _run_entry(entry: MarkTodayEntryPayload) -> dict[str, Any]:
        return attendance_ocr.upsert_worker_attendance_cell(
            sb,
            person_id=entry.person_id,
            work_date=w_date,
            status=entry.status,
            start_time_local=entry.start_time_local,
            end_time_local=entry.end_time_local,
            explicit_lunch_minutes=entry.explicit_lunch_minutes,
            notes=entry.notes,
            edited_by_person_id=actor_id,
            site_location=entry.site_location,
            site_project_id=entry.site_project_id,
            location_splits=(
                [sp.model_dump() for sp in entry.location_splits]
                if entry.location_splits is not None
                else None
            ),
            site_label_by_id=site_label_by_id,
            existing_row=existing_by_pid.get(entry.person_id),
            skip_existing_lookup=True,
        )

    if hasattr(sb, "store") or len(norm_entries) <= 1:
        results = [_run_entry(entry) for entry in norm_entries]
    else:
        raw_res = run_parallel({str(i): (lambda e=entry: _run_entry(e)) for i, entry in enumerate(norm_entries)})
        results = [raw_res[str(i)] for i in range(len(norm_entries))]

    saved_rows: list[dict[str, Any]] = []
    skipped_locked: list[dict[str, str]] = []
    for entry, res in zip(norm_entries, results):
        if res.get("ok"):
            saved_rows.append(_sanitize_attendance_row(res["row"]))
        elif res.get("skipped_locked_attributed"):
            skipped_locked.append({"person_id": entry.person_id, "work_date": w_date})

    out_batch: dict[str, Any] = {
        "ok": True,
        "work_date": w_date,
        "saved_count": len(saved_rows),
        "skipped_locked_count": len(skipped_locked),
        "rows": saved_rows,
    }
    if created_any_site:
        out_batch["site_options"] = _load_sanitized_site_options(sb)
    return out_batch


@router.post("/attendance/workers")
def create_attendance_worker(
    body: AttendanceWorkerCreateRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Allow an attendance clerk to onboard a new salaried workshop worker (non-financial only)."""
    sb = _pkg().get_supabase_admin()
    _require_attendance_access(sb, user)
    name = body.full_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Worker name is required.")
    clean_hn = (body.hindi_name or "").strip() or None

    existing = (
        sb.table("people")
        .select("id,full_name,hindi_name,aliases,role_tags,person_type,is_active,track_attendance")
        .ilike("full_name", name)
        .limit(1)
        .execute()
        .data
        or []
    )
    if existing:
        patch_ex: dict[str, Any] = {}
        if existing[0].get("is_active") is False:
            patch_ex["is_active"] = True
        if existing[0].get("track_attendance") is not True:
            patch_ex["track_attendance"] = True
        if clean_hn and not existing[0].get("hindi_name"):
            patch_ex["hindi_name"] = clean_hn
        if patch_ex:
            upd = sb.table("people").update(patch_ex).eq("id", existing[0]["id"]).execute().data
            return {"ok": True, "worker": _sanitize_worker_row(upd[0]), "reused": True}
        return {"ok": True, "worker": _sanitize_worker_row(existing[0]), "reused": True}

    res = (
        sb.table("people")
        .insert(
            {
                "full_name": name,
                "hindi_name": clean_hn,
                "person_type": "salaried_karigar",
                "aliases": [a.strip() for a in body.aliases if a and a.strip()],
                "role_tags": [t.strip() for t in body.role_tags if t and t.strip()],
                "monthly_salary_inr": 0,
                "can_login_prod": False,
                "can_login_munim": False,
                "can_login_attendance": False,
                "track_attendance": True,
                "is_active": True,
            }
        )
        .execute()
        .data
    )
    return {"ok": True, "worker": _sanitize_worker_row(res[0]), "reused": False}
