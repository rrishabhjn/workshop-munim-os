"""Site Labor COGS Allocations, Attendance-First Attribution, Contractor Guards & Same-Month Void."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
import uuid

from app.services import zoho
from app.services.goal_primitives import IST, format_inr, make_zoho_reference_number
from app.services.step_executors.common import sanitize_iso_date
from app.services.step_executors.inventory import _adjust_project_cost_cache
from app.services.step_executors.inventory_queries import _is_same_day_ist


def _is_same_month_ist(alloc_row: dict[str, Any]) -> bool:
    now_ym = datetime.now(IST).strftime("%Y-%m")
    adate = str(alloc_row.get("allocation_date") or "").strip()
    if len(adate) >= 7:
        return adate[:7] == now_ym
    cat = alloc_row.get("created_at")
    if not cat:
        return True
    try:
        dt = datetime.fromisoformat(str(cat).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(IST).strftime("%Y-%m") == now_ym
    except ValueError:
        return False


def _match_person_row(
    people_rows: list[dict[str, Any]],
    *,
    person_id: str | None = None,
    person_name: str | None = None,
) -> dict[str, Any] | None:
    if person_id:
        hit = next((p for p in people_rows if str(p.get("id")) == str(person_id)), None)
        if hit:
            return hit
    needle = (person_name or "").strip().lower()
    if not needle:
        return None
    for p in people_rows:
        names = [str(p.get("full_name") or "").strip().lower(), *(str(a).strip().lower() for a in (p.get("aliases") or []))]
        if needle in [n for n in names if n]:
            return p
    partial = [
        p
        for p in people_rows
        if any(
            needle in n or n in needle
            for n in [str(p.get("full_name") or "").strip().lower(), *(str(a).strip().lower() for a in (p.get("aliases") or []))]
            if len(n) >= 3
        )
    ]
    return partial[0] if len(partial) == 1 else None


def is_person_eligible_for_site_labor(
    sb: Any,
    *,
    person_id: str | None = None,
    person_name: str | None = None,
) -> dict[str, Any]:
    """Check if a worker is eligible for salaried Site Labor COGS attribution (blocks contractors)."""
    people = sb.table("people").select("*").eq("is_active", True).execute().data or []
    vendors = sb.table("vendors").select("id,canonical_name,vendor_kind,aliases,is_active").eq("is_active", True).execute().data or []

    matched_person = _match_person_row(people, person_id=person_id, person_name=person_name)
    if matched_person:
        if matched_person.get("person_type") == "contractor_mistri":
            return {
                "eligible": False,
                "reason": "contractor",
                "person": matched_person,
                "message": (
                    f"⚠️ *{matched_person['full_name']}* is a piece-rate contractor (`contractor_mistri`), "
                    "not salaried staff. Log their payout as a regular contractor expense/bill so it isn't double-counted."
                ),
            }
        return {"eligible": True, "person": matched_person}

    needle = (person_name or "").strip().lower()
    if needle:
        for v in vendors:
            v_names = [str(v.get("canonical_name") or "").strip().lower(), *(str(a).strip().lower() for a in (v.get("aliases") or []))]
            if any(vn and (vn == needle or (len(needle) >= 4 and needle in vn)) for vn in v_names):
                if v.get("vendor_kind") == "contractor":
                    return {
                        "eligible": False,
                        "reason": "contractor",
                        "vendor": v,
                        "message": (
                            f"⚠️ *{v['canonical_name']}* is a piece-rate contractor (`Subcontractor`), "
                            "not salaried staff. Log their payout as a regular contractor expense/bill so it isn't double-counted."
                        ),
                    }

    return {
        "eligible": False,
        "reason": "not_found",
        "message": f"Could not find salaried team member '{person_name or person_id}' in Roster.",
    }


def _month_attributed_days(sb: Any, person_id: str, month_ym: str) -> float:
    rows = (
        sb.table("labor_allocations")
        .select("days,allocation_date,is_undone")
        .eq("person_id", person_id)
        .execute()
        .data
        or []
    )
    return round(
        sum(
            float(r.get("days") or 0.0)
            for r in rows
            if not r.get("is_undone") and str(r.get("allocation_date") or "").startswith(f"{month_ym}-")
        ),
        2,
    )


def compute_labor_line_preview(
    sb: Any,
    *,
    person: dict[str, Any],
    allocation_date: str,
    days: float | None = None,
    extra_hours: float = 0.0,
    attendance_row_ids: list[str] | None = None,
    override_daily_rate_inr: float | None = None,
    override_total_inr: float | None = None,
    save_monthly_salary_inr: float | None = None,
) -> dict[str, Any]:
    """Deterministically compute hours, hourly rate, COGS ₹, and >30d soft warning for one worker."""
    pid = str(person["id"])
    salary = float(save_monthly_salary_inr or person.get("monthly_salary_inr") or 0.0)
    worked_minutes = 0
    resolved_days = float(days or 0.0)
    resolved_extra_hrs = float(extra_hours or 0.0)
    att_rows: list[dict[str, Any]] = []

    if attendance_row_ids:
        att_rows = (
            sb.table("worker_attendance")
            .select("*")
            .eq("person_id", pid)
            .in_("id", attendance_row_ids)
            .execute()
            .data
            or []
        )
        if not att_rows or len(att_rows) != len(set(attendance_row_ids)):
            return {"ok": False, "error": f"One or more attendance rows not found for {person['full_name']}."}
        already = [r["work_date"] for r in att_rows if r.get("attributed_allocation_id")]
        if already:
            return {"ok": False, "error": f"Attendance already attributed to Site COGS for {person['full_name']} on {', '.join(already)}."}
        incomplete = [r["work_date"] for r in att_rows if r.get("attendance_status") == "incomplete"]
        if incomplete:
            return {"ok": False, "error": f"Complete missing out-time for {person['full_name']} on {', '.join(incomplete)} before posting."}
        worked_minutes = sum(
            int(r.get("worked_minutes") or 0)
            for r in att_rows
            if r.get("attendance_status") in ("present", "paid_holiday")
        )
        extra_mins = sum(
            int(r.get("extra_minutes") or 0)
            for r in att_rows
            if r.get("attendance_status") == "present"
        )
        resolved_days = float(sum(1 for r in att_rows if r.get("attendance_status") in ("present", "paid_holiday")))
        resolved_extra_hrs = round(extra_mins / 60.0, 2)
    else:
        total_hours = max((resolved_days * 8.0) + resolved_extra_hrs, 0.0)
        worked_minutes = round(total_hours * 60.0)

    total_hours_float = worked_minutes / 60.0
    if override_total_inr is not None and float(override_total_inr) > 0:
        total_inr = round(float(override_total_inr), 2)
        hourly_rate = round(total_inr / total_hours_float, 2) if total_hours_float > 0 else 0.0
        daily_rate = round(hourly_rate * 8.0, 2)
        rate_source = "manual_override"
    elif override_daily_rate_inr is not None and float(override_daily_rate_inr) > 0:
        daily_rate = round(float(override_daily_rate_inr), 2)
        hourly_rate = round(daily_rate / 8.0, 2)
        total_inr = round(total_hours_float * (daily_rate / 8.0), 2)
        rate_source = "one_time_rate"
    elif salary > 0:
        daily_rate = round(salary / 30.0, 2)
        hourly_rate = round(salary / 240.0, 2)
        total_inr = round(total_hours_float * (salary / 240.0), 2)
        rate_source = "attendance_hourly" if attendance_row_ids else "monthly_div_30"
    else:
        return {
            "ok": False,
            "missing_salary": True,
            "error": f"{person['full_name']} has ₹0 monthly salary set.",
        }

    if total_inr <= 0:
        return {"ok": False, "error": f"Calculated Site COGS for {person['full_name']} must be > ₹0."}

    month_ym = str(allocation_date)[:7]
    prior_days = _month_attributed_days(sb, pid, month_ym)
    projected_days = round(prior_days + resolved_days, 2)
    return {
        "ok": True,
        "person": person,
        "person_id": pid,
        "person_name": person["full_name"],
        "days": round(resolved_days, 2),
        "extra_hours": round(resolved_extra_hrs, 2),
        "worked_minutes": worked_minutes,
        "hourly_rate_inr": hourly_rate,
        "daily_rate_inr": daily_rate,
        "total_inr": total_inr,
        "rate_source": rate_source,
        "monthly_salary_snapshot_inr": round(salary, 2) if salary > 0 else None,
        "save_monthly_salary_inr": round(float(save_monthly_salary_inr), 2) if save_monthly_salary_inr else None,
        "attendance_row_ids": [str(r["id"]) for r in att_rows],
        "prior_month_days": prior_days,
        "projected_month_days": projected_days,
        "exceeds_30_days": projected_days > 30.0,
    }


async def execute_site_labor_batch(
    sb: Any,
    *,
    project_id: str,
    lines: list[dict[str, Any]],
    allocation_date: str | None = None,
    notes: str = "",
    reference_number: str | None = None,
    actor_person_id: str | None = None,
    source_channel: str = "web",
) -> dict[str, Any]:
    """Post 1 Zoho contra-expense journal per worker and save labor_allocations."""
    if not project_id:
        return {"ok": False, "error_kind": "validation_400", "error": {"message": "Customer order is required."}}
    if not lines:
        return {"ok": False, "error_kind": "validation_400", "error": {"message": "At least one worker line is required."}}

    prj_rows = sb.table("projects").select("id,project_code,customer_name,cost_cache_inr").eq("id", project_id).limit(1).execute().data or []
    if not prj_rows:
        return {"ok": False, "error_kind": "validation_400", "error": {"message": "Customer order not found."}}
    prj = prj_rows[0]

    clean_date = sanitize_iso_date(allocation_date) or datetime.now(IST).date().isoformat()
    month_ym = clean_date[:7]
    lock_rows = sb.table("attendance_month_locks").select("attendance_month").eq("attendance_month", month_ym).limit(1).execute().data or []
    if lock_rows and any(ln.get("attendance_row_ids") for ln in lines):
        return {
            "ok": False,
            "error_kind": "validation_400",
            "error": {"message": f"Attendance for {month_ym} is locked — unlock first to post attendance-linked COGS."},
        }

    batch_id = str(uuid.uuid4())
    base_ref = reference_number or make_zoho_reference_number(batch_id, 0)

    existing_by_ref: dict[str, dict[str, Any]] = {
        str(r["zoho_reference_number"]): r
        for r in (
            sb.table("labor_allocations")
            .select("*")
            .eq("is_undone", False)
            .ilike("zoho_reference_number", f"{base_ref}-W%")
            .execute()
            .data
            or []
        )
        if not r.get("is_undone") and str(r.get("zoho_reference_number") or "").startswith(f"{base_ref}-W")
    }
    if existing_by_ref and len(existing_by_ref) >= len(lines):
        ex_list = list(existing_by_ref.values())
        return {
            "ok": True,
            "deduped": True,
            "batch_id": ex_list[0]["batch_id"],
            "allocations": ex_list,
            "total_inr": round(sum(float(a.get("total_inr") or 0) for a in ex_list), 2),
            "receipt": "Already recorded.",
        }

    prepared: list[dict[str, Any]] = []
    for idx, ln in enumerate(lines):
        line_ref = f"{base_ref}-W{idx}"
        if line_ref in existing_by_ref:
            ex_row = existing_by_ref[line_ref]
            prepared.append({"_existing_alloc": ex_row, "person_name": ln.get("person_name") or "Worker", "days": float(ex_row.get("days") or 0), "extra_hours": float(ex_row.get("extra_hours") or 0), "total_inr": float(ex_row.get("total_inr") or 0), "exceeds_30_days": False})
            continue
        elig = is_person_eligible_for_site_labor(
            sb,
            person_id=ln.get("person_id"),
            person_name=ln.get("person_name"),
        )
        if not elig.get("eligible"):
            return {
                "ok": False,
                "error_kind": "validation_400",
                "error": {"message": elig.get("message") or "Worker not eligible for site labor."},
            }
        prev = compute_labor_line_preview(
            sb,
            person=elig["person"],
            allocation_date=clean_date,
            days=ln.get("days"),
            extra_hours=float(ln.get("extra_hours") or 0.0),
            attendance_row_ids=ln.get("attendance_row_ids"),
            override_daily_rate_inr=ln.get("override_daily_rate_inr"),
            override_total_inr=ln.get("override_total_inr"),
            save_monthly_salary_inr=ln.get("save_monthly_salary_inr"),
        )
        if not prev.get("ok"):
            return {
                "ok": False,
                "error_kind": "validation_400",
                "error": {"message": prev.get("error") or "Invalid site labor line."},
            }
        prepared.append(prev)

    before_cost = float(prj.get("cost_cache_inr") or 0.0)
    created_allocs: list[dict[str, Any]] = []
    warnings: list[str] = []
    batch_total = 0.0
    now_iso = datetime.now(timezone.utc).isoformat()

    for idx, p_ln in enumerate(prepared):
        if p_ln.get("_existing_alloc"):
            created_allocs.append(p_ln["_existing_alloc"])
            batch_total = round(batch_total + float(p_ln["total_inr"]), 2)
            continue
        if p_ln.get("save_monthly_salary_inr"):
            sb.table("people").update({"monthly_salary_inr": p_ln["save_monthly_salary_inr"]}).eq("id", p_ln["person_id"]).execute()

        line_ref = f"{base_ref}-W{idx}"
        z_res = await zoho.post_site_labor_journal_to_zoho(
            sb,
            project_id=project_id,
            person_name=p_ln["person_name"],
            amount_inr=p_ln["total_inr"],
            days=p_ln["days"],
            extra_hours=p_ln["extra_hours"],
            reference_number=line_ref,
            journal_date=clean_date,
            notes=notes,
        )
        if not z_res.get("ok"):
            if created_allocs:
                zoho.invalidate_zoho_ledger_cache()
            return z_res

        alloc_id = str(uuid.uuid4())
        z_status = "stubbed" if z_res.get("stubbed") else "synced"
        ins = (
            sb.table("labor_allocations")
            .insert(
                {
                    "id": alloc_id,
                    "batch_id": batch_id,
                    "person_id": p_ln["person_id"],
                    "project_id": project_id,
                    "allocation_date": clean_date,
                    "days": p_ln["days"],
                    "extra_hours": p_ln["extra_hours"],
                    "worked_minutes": p_ln["worked_minutes"],
                    "hourly_rate_inr": p_ln["hourly_rate_inr"],
                    "daily_rate_inr": p_ln["daily_rate_inr"],
                    "total_inr": p_ln["total_inr"],
                    "rate_source": p_ln["rate_source"],
                    "monthly_salary_snapshot_inr": p_ln["monthly_salary_snapshot_inr"],
                    "attendance_row_ids": p_ln["attendance_row_ids"],
                    "zoho_sync_status": z_status,
                    "zoho_journal_id": z_res.get("zoho_id"),
                    "zoho_reference_number": line_ref,
                    "actor_person_id": actor_person_id,
                    "source_channel": "telegram" if source_channel == "telegram" else "web",
                    "notes": (notes or "").strip() or None,
                    "metadata": {"exceeds_30_days": p_ln["exceeds_30_days"]},
                    "created_at": now_iso,
                    "updated_at": now_iso,
                }
            )
            .execute()
            .data
        )
        created_allocs.append(ins[0])
        batch_total = round(batch_total + p_ln["total_inr"], 2)
        _adjust_project_cost_cache(sb, project_id, p_ln["total_inr"])

        if p_ln["attendance_row_ids"]:
            sb.table("worker_attendance").update(
                {
                    "site_project_id": project_id,
                    "site_location": prj.get("project_code") or "site",
                    "attributed_allocation_id": alloc_id,
                    "updated_at": now_iso,
                }
            ).in_("id", p_ln["attendance_row_ids"]).execute()

        if p_ln["exceeds_30_days"]:
            warnings.append(f"⚠️ {p_ln['person_name']} now has {p_ln['projected_month_days']:g} site days in {month_ym} (>30).")

    zoho.invalidate_zoho_ledger_cache()

    worker_bits = ", ".join(
        f"*{a_ln['person_name']}* ({a_ln['days']:g}d"
        + (f", {a_ln['extra_hours']:+g}h" if abs(a_ln["extra_hours"]) >= 0.01 else "")
        + f" = {format_inr(a_ln['total_inr'])})"
        for a_ln in prepared
    )
    warn_str = ("\n" + "\n".join(warnings)) if warnings else ""
    return {
        "ok": True,
        "status_code": 200,
        "error_kind": "none",
        "batch_id": batch_id,
        "allocations": created_allocs,
        "total_inr": batch_total,
        "warnings": warnings,
        "project_undo_snapshot": {
            "project_id": project_id,
            "deltas": {"cost_cache_inr": batch_total},
            "before": {"cost_cache_inr": before_cost},
        },
        "receipt": (
            f"👷 *Site Labor COGS Saved* → *#{prj['project_code']} — {prj['customer_name']}*\n"
            f"• {worker_bits}\n"
            f"• Total Journal (`Dr. Labor` / `Cr. Salaries Allocated`): *{format_inr(batch_total)}*{warn_str}"
        ),
    }


async def void_labor_allocation(
    sb: Any,
    allocation_id: str,
    *,
    actor_person_id: str | None = None,
    enforce_window: str = "same_month",
) -> dict[str, Any]:
    """Void one site labor allocation (deletes Zoho Journal, unlocks attendance rows, reverts Order Cost)."""
    rows = sb.table("labor_allocations").select("*").eq("id", allocation_id).limit(1).execute().data or []
    if not rows:
        return {"ok": False, "error": "Site labor allocation not found."}
    cur = rows[0]
    if cur.get("is_undone"):
        return {"ok": True, "already_undone": True, "receipt": "Already voided."}

    month_ym = str(cur.get("allocation_date") or "")[:7]
    if month_ym:
        lock_rows = sb.table("attendance_month_locks").select("attendance_month").eq("attendance_month", month_ym).limit(1).execute().data or []
        if lock_rows:
            return {"ok": False, "error": f"Month {month_ym} is locked — unlock first in Munim to void."}

    if enforce_window == "same_day" and not _is_same_day_ist(cur.get("created_at")):
        return {"ok": False, "error": "Telegram Undo sirf same-day IST tak available hai; web Site Labor tab se same-month Void karein."}
    if enforce_window == "same_month" and not _is_same_month_ist(cur):
        return {"ok": False, "error": "Same-month IST void window expired; adjust in Zoho Books directly."}

    zid = str(cur.get("zoho_journal_id") or "").strip()
    if zid:
        z_res = await zoho.delete_zoho_financial_entry(zoho_id=zid, zoho_type="journal")
        if not z_res.get("ok"):
            return {"ok": False, "error": z_res.get("error") or "Failed to delete Zoho Journal."}

    now_iso = datetime.now(timezone.utc).isoformat()
    sb.table("labor_allocations").update(
        {"is_undone": True, "undone_at": now_iso, "undone_by_person_id": actor_person_id, "updated_at": now_iso}
    ).eq("id", allocation_id).execute()

    att_ids = [str(x) for x in (cur.get("attendance_row_ids") or []) if x]
    if att_ids:
        sb.table("worker_attendance").update({"attributed_allocation_id": None, "updated_at": now_iso}).in_("id", att_ids).execute()
    else:
        linked = sb.table("worker_attendance").select("id").eq("attributed_allocation_id", allocation_id).execute().data or []
        if linked:
            sb.table("worker_attendance").update({"attributed_allocation_id": None, "updated_at": now_iso}).in_("id", [r["id"] for r in linked]).execute()

    _adjust_project_cost_cache(sb, cur.get("project_id"), -float(cur.get("total_inr") or 0.0))
    zoho.invalidate_zoho_ledger_cache()
    return {"ok": True, "allocation_id": allocation_id, "receipt": f"↩️ Voided Site Labor Journal ({format_inr(float(cur.get('total_inr') or 0))})."}
