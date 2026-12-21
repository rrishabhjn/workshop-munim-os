"""Site Labor COGS Allocations, Attendance-First Attribution, Contractor Guards & Same-Month Void."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
import uuid

from app.services import attendance_parser, zoho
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


def build_unposted_site_groups_and_unlinked(
    att_rows: list[dict[str, Any]],
    person_by_id: dict[str, dict[str, Any]],
    order_by_id: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build unposted customer-site COGS groups (full + split legs) and unlinked custom site labels."""
    grouped: dict[tuple[str, str], dict[str, Any]] = {}

    def _bucket(pid: str, proj_id: str) -> dict[str, Any]:
        return grouped.setdefault(
            (pid, proj_id),
            {
                "full_rows": [],
                "split_row_ids": [],
                "day_details": [],
                "dates": set(),
                "worked_minutes": 0,
                "extra_minutes": 0,
                "full_days": 0.0,
                "split_hours": 0.0,
                "has_split_legs": False,
            },
        )

    unlinked_map: dict[str, dict[str, Any]] = {}

    def _acc_unlinked(raw_lbl: str, r: dict[str, Any], hours: float) -> None:
        key = raw_lbl.strip()
        if not key or key.lower() == "factory":
            return
        bucket = unlinked_map.setdefault(
            key,
            {"raw_label": key, "row_count": 0, "hours": 0.0, "worker_ids": set(), "dates": set()},
        )
        bucket["row_count"] += 1
        bucket["hours"] += max(0.0, hours)
        if r.get("person_id"):
            bucket["worker_ids"].add(str(r["person_id"]))
        if r.get("work_date"):
            bucket["dates"].add(str(r["work_date"]))

    for r in att_rows:
        status = r.get("attendance_status")
        pid = str(r.get("person_id") or "")
        w_date = str(r.get("work_date") or "")
        att_id = str(r.get("id") or "")
        splits = r.get("location_splits") or []

        if splits:
            if status in ("present", "paid_holiday"):
                for leg in splits:
                    if not isinstance(leg, dict) or leg.get("allocation_id"):
                        continue
                    leg_pid = str(leg.get("site_project_id") or "").strip()
                    leg_hrs = max(0.0, float(leg.get("hours") or 0.0))
                    if leg_pid and pid and leg_hrs > 0:
                        b = _bucket(pid, leg_pid)
                        if att_id not in b["split_row_ids"]:
                            b["split_row_ids"].append(att_id)
                        b["dates"].add(w_date)
                        b["split_hours"] += leg_hrs
                        b["worked_minutes"] += round(leg_hrs * 60.0)
                        b["has_split_legs"] = True
                        b["day_details"].append(
                            {"work_date": w_date, "hours": round(leg_hrs, 2), "is_split": True, "attendance_id": att_id}
                        )
                    elif not leg_pid and status != "absent":
                        _acc_unlinked(str(leg.get("site_location") or ""), r, leg_hrs)
        else:
            if attendance_parser.is_attendance_row_attributed(r) or status == "absent":
                continue
            proj_id = str(r.get("site_project_id") or "").strip()
            if proj_id and pid and status in ("present", "paid_holiday"):
                b = _bucket(pid, proj_id)
                b["full_rows"].append(r)
                b["dates"].add(w_date)
                wm = int(r.get("worked_minutes") or 0)
                b["worked_minutes"] += wm
                if status == "present":
                    b["extra_minutes"] += int(r.get("extra_minutes") or 0)
                b["full_days"] += 1.0
                b["day_details"].append(
                    {"work_date": w_date, "hours": round(wm / 60.0, 2), "is_split": False, "attendance_id": att_id}
                )
            elif not proj_id:
                _acc_unlinked(str(r.get("site_location") or ""), r, float(r.get("worked_minutes") or 0.0) / 60.0)

    unposted_site_groups: list[dict[str, Any]] = []
    for (pid, proj_id), b in sorted(grouped.items(), key=lambda kv: kv[0]):
        worker = person_by_id.get(pid) or {}
        ord_row = order_by_id.get(proj_id) or {}
        worked_mins = int(b["worked_minutes"])
        extra_mins = int(b["extra_minutes"])
        salary = float(worker.get("monthly_salary_inr") or 0.0)
        hr_rate = round(salary / 240.0, 2) if salary > 0 else 0.0
        est_cogs = round((worked_mins / 60.0) * (salary / 240.0), 2) if salary > 0 else 0.0
        total_days = round(b["full_days"] + (b["split_hours"] / 8.0), 2)
        b["day_details"].sort(key=lambda d: (d["work_date"], d["attendance_id"]))
        unposted_site_groups.append(
            {
                "group_key": f"{pid}:{proj_id}",
                "person_id": pid,
                "person_name": worker.get("full_name") or "Worker",
                "project_id": proj_id,
                "project_code": ord_row.get("project_code") or "",
                "customer_name": ord_row.get("customer_name") or "Customer Order",
                "attendance_row_ids": [str(r["id"]) for r in b["full_rows"]],
                "split_attendance_row_ids": list(b["split_row_ids"]),
                "dates": sorted(d for d in b["dates"] if d),
                "day_details": b["day_details"],
                "days": total_days,
                "extra_hours": round(extra_mins / 60.0, 2),
                "worked_minutes": worked_mins,
                "monthly_salary_inr": round(salary, 2),
                "hourly_rate_inr": hr_rate,
                "estimated_cogs_inr": est_cogs,
                "has_split_legs": bool(b["has_split_legs"]),
            }
        )

    unlinked_custom_sites = [
        {
            "raw_label": b["raw_label"],
            "row_count": b["row_count"],
            "hours": round(b["hours"], 2),
            "worker_count": len(b["worker_ids"]),
            "worker_ids": sorted(b["worker_ids"]),
            "dates": sorted(b["dates"]),
        }
        for b in sorted(
            unlinked_map.values(),
            key=lambda x: (-int(x["row_count"]), str(x["raw_label"]).lower()),
        )
    ]
    return unposted_site_groups, unlinked_custom_sites


def compute_labor_line_preview(
    sb: Any,
    *,
    person: dict[str, Any],
    allocation_date: str,
    project_id: str | None = None,
    days: float | None = None,
    extra_hours: float = 0.0,
    attendance_row_ids: list[str] | None = None,
    split_attendance_row_ids: list[str] | None = None,
    override_daily_rate_inr: float | None = None,
    override_total_inr: float | None = None,
    save_monthly_salary_inr: float | None = None,
) -> dict[str, Any]:
    """Deterministically compute hours, hourly rate, COGS ₹, and >30d soft warning for one worker."""
    pid = str(person["id"])
    salary = float(save_monthly_salary_inr or person.get("monthly_salary_inr") or 0.0)
    worked_minutes = 0
    full_days = 0.0
    full_extra_mins = 0
    resolved_days = float(days or 0.0)
    resolved_extra_hrs = float(extra_hours or 0.0)
    att_rows: list[dict[str, Any]] = []
    split_att_rows: list[dict[str, Any]] = []
    has_att_source = bool(attendance_row_ids or split_attendance_row_ids)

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
        split_bad = [r["work_date"] for r in att_rows if r.get("location_splits")]
        if split_bad:
            return {"ok": False, "error": f"Split-location day(s) ({', '.join(split_bad)}) must be posted via split_attendance_row_ids."}
        incomplete = [r["work_date"] for r in att_rows if r.get("attendance_status") == "incomplete"]
        if incomplete:
            return {"ok": False, "error": f"Complete missing out-time for {person['full_name']} on {', '.join(incomplete)} before posting."}
        worked_minutes += sum(
            int(r.get("worked_minutes") or 0)
            for r in att_rows
            if r.get("attendance_status") in ("present", "paid_holiday")
        )
        full_extra_mins = sum(
            int(r.get("extra_minutes") or 0)
            for r in att_rows
            if r.get("attendance_status") == "present"
        )
        full_days = float(sum(1 for r in att_rows if r.get("attendance_status") in ("present", "paid_holiday")))

    if split_attendance_row_ids:
        if not project_id:
            return {"ok": False, "error": "Customer order project_id is required to post split-location days."}
        uniq_split_ids = list(dict.fromkeys(str(x) for x in split_attendance_row_ids if x))
        fetched_splits = (
            sb.table("worker_attendance")
            .select("*")
            .eq("person_id", pid)
            .in_("id", uniq_split_ids)
            .execute()
            .data
            or []
        )
        if not fetched_splits or len(fetched_splits) != len(uniq_split_ids):
            return {"ok": False, "error": f"One or more split attendance rows not found for {person['full_name']}."}
        incomplete_s = [r["work_date"] for r in fetched_splits if r.get("attendance_status") == "incomplete"]
        if incomplete_s:
            return {"ok": False, "error": f"Complete missing out-time for {person['full_name']} on {', '.join(incomplete_s)} before posting."}
        split_hours_total = 0.0
        for sr in fetched_splits:
            legs = [
                leg for leg in (sr.get("location_splits") or [])
                if isinstance(leg, dict)
                and str(leg.get("site_project_id") or "") == str(project_id)
                and not leg.get("allocation_id")
            ]
            if not legs:
                continue
            leg_hrs = sum(max(0.0, float(leg.get("hours") or 0.0)) for leg in legs)
            if leg_hrs > 0:
                split_hours_total += leg_hrs
                split_att_rows.append(sr)
        if not split_att_rows or split_hours_total <= 0:
            return {"ok": False, "error": f"No unposted split-location legs found for {person['full_name']} on this order."}
        worked_minutes += round(split_hours_total * 60.0)
        full_days += split_hours_total / 8.0

    if has_att_source:
        resolved_days = round(full_days, 2)
        resolved_extra_hrs = round(full_extra_mins / 60.0, 2)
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
        rate_source = "attendance_hourly" if has_att_source else "monthly_div_30"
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
        "split_attendance_row_ids": [str(r["id"]) for r in split_att_rows],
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
    if lock_rows and any(ln.get("attendance_row_ids") or ln.get("split_attendance_row_ids") for ln in lines):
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
            project_id=project_id,
            days=ln.get("days"),
            extra_hours=float(ln.get("extra_hours") or 0.0),
            attendance_row_ids=ln.get("attendance_row_ids"),
            split_attendance_row_ids=ln.get("split_attendance_row_ids"),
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
                    "metadata": {
                        "exceeds_30_days": p_ln["exceeds_30_days"],
                        "split_attendance_row_ids": p_ln.get("split_attendance_row_ids") or [],
                    },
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

        split_ids = p_ln.get("split_attendance_row_ids") or []
        if split_ids:
            s_rows = (
                sb.table("worker_attendance")
                .select("id,location_splits,attributed_allocation_id")
                .in_("id", split_ids)
                .execute()
                .data
                or []
            )
            for sr in s_rows:
                new_legs: list[dict[str, Any]] = []
                for leg in sr.get("location_splits") or []:
                    if isinstance(leg, dict):
                        leg_c = dict(leg)
                        if str(leg_c.get("site_project_id") or "") == str(project_id) and not leg_c.get("allocation_id"):
                            leg_c["allocation_id"] = alloc_id
                        new_legs.append(leg_c)
                    else:
                        new_legs.append(leg)
                all_non_factory_posted = all(
                    (
                        not isinstance(lg, dict)
                        or str(lg.get("site_location") or "").strip().lower() == "factory"
                        or bool(lg.get("allocation_id"))
                    )
                    for lg in new_legs
                )
                patch_s: dict[str, Any] = {"location_splits": new_legs, "updated_at": now_iso}
                if all_non_factory_posted and not sr.get("attributed_allocation_id"):
                    patch_s["attributed_allocation_id"] = alloc_id
                sb.table("worker_attendance").update(patch_s).eq("id", str(sr["id"])).execute()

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
        linked = sb.table("worker_attendance").select("id,location_splits").eq("attributed_allocation_id", allocation_id).execute().data or []
        plain_ids = [str(r["id"]) for r in linked if not (r.get("location_splits") or [])]
        if plain_ids:
            sb.table("worker_attendance").update({"attributed_allocation_id": None, "updated_at": now_iso}).in_("id", plain_ids).execute()

    split_ids = [str(x) for x in ((cur.get("metadata") or {}).get("split_attendance_row_ids") or []) if x]
    if split_ids:
        cand_splits = sb.table("worker_attendance").select("id,location_splits,attributed_allocation_id").in_("id", split_ids).execute().data or []
    elif month_ym and cur.get("person_id"):
        start_d, next_d = attendance_parser.month_date_bounds(month_ym)
        cand_splits = (
            sb.table("worker_attendance")
            .select("id,location_splits,attributed_allocation_id")
            .eq("person_id", str(cur["person_id"]))
            .gte("work_date", start_d)
            .lt("work_date", next_d)
            .execute()
            .data
            or []
        )
    else:
        cand_splits = []
    for sr in cand_splits:
        legs = sr.get("location_splits") or []
        if not legs:
            continue
        changed = False
        rebuilt: list[dict[str, Any]] = []
        for leg in legs:
            if isinstance(leg, dict) and leg.get("allocation_id") == allocation_id:
                leg_c = {k: v for k, v in leg.items() if k != "allocation_id"}
                rebuilt.append(leg_c)
                changed = True
            else:
                rebuilt.append(leg)
        if changed or sr.get("attributed_allocation_id") == allocation_id:
            patch_u: dict[str, Any] = {"location_splits": rebuilt, "updated_at": now_iso}
            if sr.get("attributed_allocation_id") == allocation_id:
                patch_u["attributed_allocation_id"] = None
            sb.table("worker_attendance").update(patch_u).eq("id", str(sr["id"])).execute()

    _adjust_project_cost_cache(sb, cur.get("project_id"), -float(cur.get("total_inr") or 0.0))
    zoho.invalidate_zoho_ledger_cache()
    return {"ok": True, "allocation_id": allocation_id, "receipt": f"↩️ Voided Site Labor Journal ({format_inr(float(cur.get('total_inr') or 0))})."}
