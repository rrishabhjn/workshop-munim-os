"""Munim-Only Site Labor COGS Attribution & Month Lock Endpoints (`/api/munim/site-labor*`)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth import CurrentUser, get_current_user
from app.services import attendance_parser, db_pagination
from app.services.goal_primitives import IST
from app.services.parallel_reads import run_parallel
from .common import _pkg, _require_munim_access

router = APIRouter()

_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


class SiteLaborTagDaysRequest(BaseModel):
    attendance_ids: list[str] = Field(min_length=1)
    site_project_id: str | None = None


class SiteLaborLinePayload(BaseModel):
    person_id: str | None = None
    person_name: str | None = None
    days: float | None = Field(default=None, ge=0)
    extra_hours: float = 0.0
    attendance_row_ids: list[str] | None = None
    override_daily_rate_inr: float | None = Field(default=None, gt=0)
    override_total_inr: float | None = Field(default=None, gt=0)
    save_monthly_salary_inr: float | None = Field(default=None, gt=0)


class SiteLaborPostRequest(BaseModel):
    project_id: str
    allocation_date: str | None = None
    notes: str = ""
    lines: list[SiteLaborLinePayload] = Field(min_length=1)


class AttendanceMonthLockRequest(BaseModel):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    locked: bool
    notes: str | None = None


class RelinkCustomSiteRequest(BaseModel):
    raw_label: str = Field(min_length=1)
    target_project_id: str | None = None
    new_site_name: str | None = None
    new_site_area: str | None = None
    month: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")


def _normalize_month(month: str | None) -> str:
    val = (month or datetime.now(IST).strftime("%Y-%m")).strip()
    if not _MONTH_RE.match(val):
        raise HTTPException(status_code=400, detail="Month must be YYYY-MM.")
    return val


def _load_site_labor_db_sync(
    sb: Any,
    user: CurrentUser,
    start_date: str,
    next_month_start: str,
    ym: str,
) -> dict[str, Any]:
    _require_munim_access(sb, user)
    return run_parallel(
        {
            "people": lambda: sb.table("people").select("*").eq("is_active", True).order("full_name").execute().data or [],
            "orders_raw": lambda: (
                sb.table("projects")
                .select("id,project_code,customer_name,site_area_landmark,status,updated_at")
                .eq("project_type", "customer")
                .order("updated_at", desc=True)
                .limit(150)
                .execute()
                .data
                or []
            ),
            "locks": lambda: (
                sb.table("attendance_month_locks")
                .select("*")
                .eq("attendance_month", ym)
                .limit(1)
                .execute()
                .data
                or []
            ),
            "all_att": lambda: db_pagination.fetch_all_rows(
                lambda: (
                    sb.table("worker_attendance")
                    .select("*")
                    .gte("work_date", start_date)
                    .lt("work_date", next_month_start)
                    .order("work_date")
                )
            ),
            "all_allocs": lambda: db_pagination.fetch_all_rows(
                lambda: (
                    sb.table("labor_allocations")
                    .select("*")
                    .gte("allocation_date", start_date)
                    .lt("allocation_date", next_month_start)
                    .order("created_at", desc=True)
                )
            ),
        }
    )


@router.get("/munim/site-labor")
async def get_munim_site_labor_overview(
    month: str | None = Query(default=None),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Return Munim monthly attendance wage sheet, salary advances, unposted site groups, and COGS journals."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    ym = _normalize_month(month)
    prefix = f"{ym}-"
    start_date, next_month_start = attendance_parser.month_date_bounds(ym)

    wave = await asyncio.to_thread(
        _load_site_labor_db_sync, sb, user, start_date, next_month_start, ym
    )
    people = wave["people"]
    orders_raw = wave["orders_raw"]
    orders = [o for o in orders_raw if o.get("status") != "deleted"]
    order_by_id = {str(o["id"]): o for o in orders_raw}
    person_by_id = {str(p["id"]): p for p in people}

    locks = wave["locks"]
    lock_info = locks[0] if locks else None

    all_att = wave["all_att"]
    att_rows = [r for r in all_att if str(r.get("work_date") or "").startswith(prefix)]

    all_allocs = wave["all_allocs"]
    month_allocs = [a for a in all_allocs if str(a.get("allocation_date") or "").startswith(prefix)]

    adv_res = await pkg.zoho.fetch_monthly_salary_advances(sb, people, month=ym)

    payroll_rows = attendance_parser.compute_worker_monthly_summary(
        people,
        att_rows,
        month=ym,
        include_financials=True,
        allocations=month_allocs,
        advances_by_pid=adv_res["by_person_id"],
        include_salaried_nontracked=True,
    )
    workers_summary = [w for w in payroll_rows if w.get("is_attendance_tracked")]

    payroll_totals = {
        "worker_count": len(payroll_rows),
        "total_monthly_salary_inr": round(sum(float(w.get("monthly_salary_inr") or 0) for w in payroll_rows), 2),
        "total_absent_deduction_inr": round(sum(float(w.get("absent_deduction_inr") or 0) for w in payroll_rows), 2),
        "total_extra_time_pay_inr": round(sum(float(w.get("extra_time_pay_inr") or 0) for w in payroll_rows), 2),
        "total_gross_payable_inr": round(sum(float(w.get("gross_payable_inr") or 0) for w in payroll_rows), 2),
        "total_advances_paid_inr": round(sum(float(w.get("advances_paid_inr") or 0) for w in payroll_rows), 2),
        "total_net_payable_inr": round(sum(float(w.get("net_payable_inr") or 0) for w in payroll_rows), 2),
        "total_site_cogs_inr": round(sum(float(w.get("attributed_site_cogs_inr") or 0) for w in payroll_rows), 2),
    }

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in att_rows:
        proj_id = r.get("site_project_id")
        if (
            proj_id
            and not (r.get("location_splits") or [])
            and not r.get("attributed_allocation_id")
            and r.get("attendance_status") in ("present", "paid_holiday")
        ):
            grouped.setdefault((str(r["person_id"]), str(proj_id)), []).append(r)

    unposted_site_groups: list[dict[str, Any]] = []
    for (pid, proj_id), grp_rows in sorted(grouped.items(), key=lambda kv: kv[0]):
        worker = person_by_id.get(pid) or {}
        ord_row = order_by_id.get(proj_id) or {}
        worked_mins = sum(int(r.get("worked_minutes") or 0) for r in grp_rows)
        extra_mins = sum(
            int(r.get("extra_minutes") or 0)
            for r in grp_rows
            if r.get("attendance_status") == "present"
        )
        salary = float(worker.get("monthly_salary_inr") or 0.0)
        hr_rate = round(salary / 240.0, 2) if salary > 0 else 0.0
        est_cogs = round((worked_mins / 60.0) * (salary / 240.0), 2) if salary > 0 else 0.0
        unposted_site_groups.append(
            {
                "group_key": f"{pid}:{proj_id}",
                "person_id": pid,
                "person_name": worker.get("full_name") or "Worker",
                "project_id": proj_id,
                "project_code": ord_row.get("project_code") or "",
                "customer_name": ord_row.get("customer_name") or "Customer Order",
                "attendance_row_ids": [str(r["id"]) for r in grp_rows],
                "dates": sorted(str(r["work_date"]) for r in grp_rows),
                "days": len(grp_rows),
                "extra_hours": round(extra_mins / 60.0, 2),
                "worked_minutes": worked_mins,
                "monthly_salary_inr": round(salary, 2),
                "hourly_rate_inr": hr_rate,
                "estimated_cogs_inr": est_cogs,
            }
        )

    enriched_allocs = [
        {
            **a,
            "person_name": (person_by_id.get(str(a.get("person_id"))) or {}).get("full_name") or "Worker",
            "project_code": (order_by_id.get(str(a.get("project_id"))) or {}).get("project_code") or "",
            "customer_name": (order_by_id.get(str(a.get("project_id"))) or {}).get("customer_name") or "Order",
        }
        for a in month_allocs
    ]

    unlinked_map: dict[str, dict[str, Any]] = {}

    def _acc_unlinked(raw_lbl: str, r: dict[str, Any], hours: float) -> None:
        key = raw_lbl.strip()
        if not key or key.lower() == "factory":
            return
        bucket = unlinked_map.setdefault(
            key,
            {
                "raw_label": key,
                "row_count": 0,
                "hours": 0.0,
                "worker_ids": set(),
                "dates": set(),
            },
        )
        bucket["row_count"] += 1
        bucket["hours"] += max(0.0, hours)
        if r.get("person_id"):
            bucket["worker_ids"].add(str(r["person_id"]))
        if r.get("work_date"):
            bucket["dates"].add(str(r["work_date"]))

    for r in att_rows:
        if r.get("attributed_allocation_id") or r.get("attendance_status") == "absent":
            continue
        splits = r.get("location_splits") or []
        if splits:
            for leg in splits:
                if not leg.get("site_project_id"):
                    _acc_unlinked(
                        str(leg.get("site_location") or ""),
                        r,
                        float(leg.get("hours") or 0.0),
                    )
        elif not r.get("site_project_id"):
            _acc_unlinked(
                str(r.get("site_location") or ""),
                r,
                float(r.get("worked_minutes") or 0.0) / 60.0,
            )

    unlinked_custom_sites = [
        {
            "raw_label": b["raw_label"],
            "row_count": b["row_count"],
            "hours": round(b["hours"], 2),
            "worker_count": len(b["worker_ids"]),
            "dates": sorted(b["dates"]),
        }
        for b in sorted(
            unlinked_map.values(),
            key=lambda x: (-int(x["row_count"]), str(x["raw_label"]).lower()),
        )
    ]

    return {
        "month": ym,
        "is_locked": bool(lock_info),
        "lock_info": lock_info,
        "orders": orders,
        "workers_summary": workers_summary,
        "payroll_rows": payroll_rows,
        "attendance_rows": att_rows,
        "unposted_site_groups": unposted_site_groups,
        "unlinked_custom_sites": unlinked_custom_sites,
        "allocations": enriched_allocs,
        "payroll_totals": payroll_totals,
        "advances_meta": {
            "zoho_enabled": bool(adv_res.get("zoho_enabled")),
            "error": adv_res.get("error"),
        },
    }


@router.post("/munim/site-labor/tag-days")
def tag_attendance_days_to_site(
    body: SiteLaborTagDaysRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Associate checked worker_attendance rows with a Customer Order site (or reset to Factory)."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    _require_munim_access(sb, user)

    rows = (
        sb.table("worker_attendance")
        .select("*")
        .in_("id", body.attendance_ids)
        .execute()
        .data
        or []
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Attendance rows not found.")

    months = {str(r.get("work_date") or "")[:7] for r in rows if r.get("work_date")}
    if months:
        locks = (
            sb.table("attendance_month_locks")
            .select("attendance_month")
            .in_("attendance_month", sorted(months))
            .execute()
            .data
            or []
        )
        if locks:
            raise HTTPException(
                status_code=409,
                detail=f"Attendance for {locks[0]['attendance_month']} is locked — unlock before tagging.",
            )

    already_attr = [r["work_date"] for r in rows if r.get("attributed_allocation_id")]
    if already_attr:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot re-tag already attributed days ({', '.join(already_attr)}); void the allocation first.",
        )

    split_days = [r["work_date"] for r in rows if (r.get("location_splits") or [])]
    if split_days:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Split-location day(s) ({', '.join(split_days)}) cannot be single-site tagged; "
                "log each customer-site leg via Manual Crew Log."
            ),
        )

    site_loc = "factory"
    target_pid: str | None = None
    if body.site_project_id:
        prj = sb.table("projects").select("id,project_code").eq("id", body.site_project_id).limit(1).execute().data or []
        if not prj:
            raise HTTPException(status_code=404, detail="Customer order not found.")
        target_pid = str(prj[0]["id"])
        site_loc = str(prj[0].get("project_code") or "site")

    now_iso = datetime.now(timezone.utc).isoformat()
    updated = (
        sb.table("worker_attendance")
        .update({"site_project_id": target_pid, "site_location": site_loc, "updated_at": now_iso})
        .in_("id", [str(r["id"]) for r in rows])
        .execute()
        .data
        or []
    )
    return {"ok": True, "updated_count": len(updated), "rows": updated}


def _resolve_or_create_relink_project(
    sb: Any,
    *,
    target_project_id: str | None,
    new_site_name: str | None,
    new_site_area: str | None,
) -> tuple[str, str, str, bool]:
    """Return (project_id, project_code, customer_name, created_new_site) for relinking."""
    if target_project_id:
        prj = (
            sb.table("projects")
            .select("id,project_code,customer_name,status")
            .eq("id", target_project_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not prj or prj[0].get("status") == "deleted":
            raise HTTPException(status_code=404, detail="Customer order not found.")
        p = prj[0]
        return (
            str(p["id"]),
            str(p.get("project_code") or "site"),
            str(p.get("customer_name") or "Customer Order"),
            False,
        )

    assert new_site_name
    existing_custs = (
        sb.table("customers")
        .select("id,full_name,area_landmark,phone,is_active")
        .eq("is_active", True)
        .ilike("full_name", new_site_name)
        .limit(1)
        .execute()
        .data
        or []
    )
    if existing_custs:
        cust = existing_custs[0]
    else:
        ins_cust = (
            sb.table("customers")
            .insert(
                {
                    "full_name": new_site_name,
                    "area_landmark": (new_site_area or "").strip() or None,
                    "aliases": [],
                }
            )
            .execute()
            .data
            or []
        )
        if not ins_cust:
            raise HTTPException(status_code=500, detail="Could not create customer for new site.")
        cust = ins_cust[0]

    existing_prjs = (
        sb.table("projects")
        .select("id,project_code,customer_name,status")
        .eq("customer_id", cust["id"])
        .eq("project_type", "customer")
        .neq("status", "deleted")
        .limit(1)
        .execute()
        .data
        or []
    )
    if existing_prjs:
        p = existing_prjs[0]
        return (
            str(p["id"]),
            str(p.get("project_code") or "site"),
            str(p.get("customer_name") or cust["full_name"]),
            False,
        )

    now_ist = datetime.now(IST)
    code = f"PRJ-{now_ist.strftime('%y%m%d-%H%M%S')}"
    ins_prj = (
        sb.table("projects")
        .insert(
            {
                "project_code": code,
                "project_type": "customer",
                "customer_id": cust["id"],
                "customer_name": cust["full_name"],
                "site_area_landmark": cust.get("area_landmark"),
                "phone": cust.get("phone"),
                "rough_scope": "Site work (relinked from Attendance)",
                "pipeline_stage": "execution",
                "material_stage": "not_started",
                "payment_stage": "advance_pending",
                "status": "active",
            }
        )
        .execute()
        .data
        or []
    )
    if not ins_prj:
        raise HTTPException(status_code=500, detail="Could not create project for new site.")
    p = ins_prj[0]
    return (
        str(p["id"]),
        str(p.get("project_code") or code),
        str(p.get("customer_name") or cust["full_name"]),
        True,
    )


def _merge_relinked_split_legs(
    splits: list[dict[str, Any]],
    *,
    raw_label: str,
    target_pid: str,
    target_code: str,
) -> list[dict[str, Any]]:
    updated: list[dict[str, Any]] = []
    for leg in splits:
        copy_leg = dict(leg)
        if not copy_leg.get("site_project_id") and str(copy_leg.get("site_location") or "").strip() == raw_label:
            copy_leg["site_project_id"] = target_pid
            copy_leg["site_location"] = target_code
        updated.append(copy_leg)

    merged: list[dict[str, Any]] = []
    by_pid: dict[str, int] = {}
    for leg in updated:
        pid = str(leg.get("site_project_id") or "").strip()
        if pid and pid in by_pid:
            idx = by_pid[pid]
            merged[idx]["hours"] = round(
                float(merged[idx].get("hours") or 0.0) + float(leg.get("hours") or 0.0),
                2,
            )
            continue
        if pid:
            by_pid[pid] = len(merged)
        merged.append(leg)
    return merged


@router.post("/munim/site-labor/relink-custom-site")
def relink_custom_site_attendance(
    body: RelinkCustomSiteRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Relink free-text custom site attendance (top-level & location_splits JSONB) to a Customer Order."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    _require_munim_access(sb, user)

    raw_label = body.raw_label.strip()
    if not raw_label or raw_label.lower() == "factory":
        raise HTTPException(status_code=400, detail="Custom site label cannot be empty or factory.")

    target_pid_in = (body.target_project_id or "").strip() or None
    new_name_in = (body.new_site_name or "").strip() or None
    if not target_pid_in and not new_name_in:
        raise HTTPException(status_code=400, detail="Select a target Customer Order or enter a New Site name.")

    if target_pid_in:
        prj_chk = (
            sb.table("projects")
            .select("id,status")
            .eq("id", target_pid_in)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not prj_chk or prj_chk[0].get("status") == "deleted":
            raise HTTPException(status_code=404, detail="Customer order not found.")

    if body.month:
        ym = _normalize_month(body.month)
        start_date, next_month_start = attendance_parser.month_date_bounds(ym)
        rows = db_pagination.fetch_all_rows(
            lambda: (
                sb.table("worker_attendance")
                .select("*")
                .gte("work_date", start_date)
                .lt("work_date", next_month_start)
                .order("work_date")
            )
        )
    else:
        rows = db_pagination.fetch_all_rows(
            lambda: sb.table("worker_attendance").select("*").order("work_date")
        )

    matched_top: list[dict[str, Any]] = []
    matched_splits: list[dict[str, Any]] = []
    skipped_attributed = 0
    for r in rows:
        splits = r.get("location_splits") or []
        if splits:
            has_match = any(
                not leg.get("site_project_id")
                and str(leg.get("site_location") or "").strip() == raw_label
                for leg in splits
            )
            if not has_match:
                continue
            if r.get("attributed_allocation_id"):
                skipped_attributed += 1
                continue
            matched_splits.append(r)
        elif not r.get("site_project_id") and str(r.get("site_location") or "").strip() == raw_label:
            if r.get("attributed_allocation_id"):
                skipped_attributed += 1
                continue
            matched_top.append(r)

    months = {
        str(r.get("work_date") or "")[:7]
        for r in (matched_top + matched_splits)
        if r.get("work_date")
    }
    if months:
        locks = (
            sb.table("attendance_month_locks")
            .select("attendance_month")
            .in_("attendance_month", sorted(months))
            .execute()
            .data
            or []
        )
        if locks:
            raise HTTPException(
                status_code=409,
                detail=f"Attendance for {locks[0]['attendance_month']} is locked — unlock before relinking.",
            )

    if not matched_top and not matched_splits:
        return {
            "ok": True,
            "updated_count": 0,
            "top_updated": 0,
            "split_updated": 0,
            "skipped_attributed_count": skipped_attributed,
            "created_new_site": False,
        }

    target_pid, target_code, customer_name, created_new_site = _resolve_or_create_relink_project(
        sb,
        target_project_id=target_pid_in,
        new_site_name=new_name_in,
        new_site_area=body.new_site_area,
    )

    now_iso = datetime.now(timezone.utc).isoformat()
    top_ids = [str(r["id"]) for r in matched_top]
    if top_ids:
        sb.table("worker_attendance").update(
            {"site_project_id": target_pid, "site_location": target_code, "updated_at": now_iso}
        ).in_("id", top_ids).execute()

    for r in matched_splits:
        merged_splits = _merge_relinked_split_legs(
            r.get("location_splits") or [],
            raw_label=raw_label,
            target_pid=target_pid,
            target_code=target_code,
        )
        if len(merged_splits) == 1 and merged_splits[0].get("site_project_id"):
            patch: dict[str, Any] = {
                "site_project_id": target_pid,
                "site_location": target_code,
                "location_splits": [],
                "updated_at": now_iso,
            }
        else:
            patch = {
                "site_project_id": None,
                "site_location": "split",
                "location_splits": merged_splits,
                "updated_at": now_iso,
            }
        sb.table("worker_attendance").update(patch).eq("id", str(r["id"])).execute()

    return {
        "ok": True,
        "updated_count": len(top_ids) + len(matched_splits),
        "top_updated": len(top_ids),
        "split_updated": len(matched_splits),
        "skipped_attributed_count": skipped_attributed,
        "project_id": target_pid,
        "project_code": target_code,
        "customer_name": customer_name,
        "created_new_site": created_new_site,
    }


@router.post("/munim/site-labor/post")
async def post_munim_site_labor(
    body: SiteLaborPostRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Post attendance-linked or manual site labor crew lines to Zoho contra-expense journals."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _ = _require_munim_access(sb, user)
    res = await pkg.step_executors.execute_site_labor_batch(
        sb,
        project_id=body.project_id,
        lines=[ln.model_dump() for ln in body.lines],
        allocation_date=body.allocation_date,
        notes=body.notes,
        actor_person_id=actor_id,
        source_channel="web",
    )
    if not res.get("ok"):
        msg = (res.get("error") or {}).get("message") or "Failed posting site labor COGS."
        code = 409 if "locked" in msg.lower() else 400
        raise HTTPException(status_code=code, detail=msg)
    return res


@router.post("/munim/site-labor/{allocation_id}/void")
async def void_munim_site_labor(
    allocation_id: str,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Void a site labor COGS journal within the current month IST (unlocking linked attendance)."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _ = _require_munim_access(sb, user)
    res = await pkg.step_executors.void_labor_allocation(
        sb,
        allocation_id,
        actor_person_id=actor_id,
        enforce_window="same_month",
    )
    if not res.get("ok"):
        msg = str(res.get("error") or "Failed voiding site labor allocation.")
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        if "locked" in msg.lower():
            raise HTTPException(status_code=409, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return res


@router.post("/munim/attendance-lock")
def toggle_attendance_month_lock(
    body: AttendanceMonthLockRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Lock or unlock a YYYY-MM attendance register month (Owner/Munim only)."""
    sb = _pkg().get_supabase_admin()
    actor_id, _ = _require_munim_access(sb, user)
    if body.locked:
        existing = (
            sb.table("attendance_month_locks")
            .select("*")
            .eq("attendance_month", body.month)
            .limit(1)
            .execute()
            .data
            or []
        )
        now_iso = datetime.now(timezone.utc).isoformat()
        clean_notes = (body.notes or "").strip() or None
        if existing:
            res = (
                sb.table("attendance_month_locks")
                .update({"locked_by_person_id": actor_id, "locked_at": now_iso, "notes": clean_notes})
                .eq("attendance_month", body.month)
                .execute()
                .data
            )
        else:
            res = (
                sb.table("attendance_month_locks")
                .insert(
                    {
                        "attendance_month": body.month,
                        "locked_by_person_id": actor_id,
                        "locked_at": now_iso,
                        "notes": clean_notes,
                    }
                )
                .execute()
                .data
            )
        return {"ok": True, "month": body.month, "is_locked": True, "lock_info": res[0]}

    sb.table("attendance_month_locks").delete().eq("attendance_month", body.month).execute()
    return {"ok": True, "month": body.month, "is_locked": False, "lock_info": None}
