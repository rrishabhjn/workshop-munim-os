"""Site Labor COGS AgentCore Vertical Slice (1 Tool, Server-Side Salary Math, Contra-Expense Zoho)."""

from __future__ import annotations

from datetime import datetime
import json
import re
from typing import Any

from app.services import step_executors, zoho
from app.services.goal_primitives import IST, format_inr, make_zoho_reference_number

LABOR_OPS = frozenset({"site_labor_allocation"})

LABOR_ACTION_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "stage_site_labor_allocation",
        "description": (
            "Attribute salaried workshop staff's site working days (and optional +/- extra hours) to a "
            "Customer Order's COGS via non-cash Zoho Manual Journal (Dr. Labor [Order] / Cr. Salaries Allocated to Projects). "
            "Use ONLY when told a salaried worker worked days/hours at a customer site — NEVER for cash salary/advance payouts "
            "(use stage_financial_entry(expense, salary_wages) for cash payouts). Always shows a Confirm card."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "project_id": {
                    "type": "string",
                    "description": "Customer Order UUID, project code, or customer name (e.g. 'Abhijit Ji', 'PRJ-OCT-001')",
                },
                "allocation_date": {
                    "type": "string",
                    "description": "Optional YYYY-MM-DD (defaults to today IST)",
                },
                "notes": {
                    "type": "string",
                    "description": "Optional context note (e.g. 'Jaipur wardrobe installation')",
                },
                "lines": {
                    "type": "array",
                    "description": "One entry per salaried worker in the crew",
                    "items": {
                        "type": "object",
                        "properties": {
                            "person_name": {"type": "string", "description": "Worker name from team roster"},
                            "person_id": {"type": "string", "description": "Worker UUID if known"},
                            "days": {"type": "number", "description": "Number of site days (supports half-days like 2.5)"},
                            "extra_hours": {
                                "type": "number",
                                "description": "Optional signed extra hours across those days (e.g. +4 or -2)",
                            },
                            "override_daily_rate_inr": {
                                "type": "number",
                                "description": "Optional one-time daily rate INR if worker salary is ₹0 and not saving monthly salary",
                            },
                            "override_total_inr": {
                                "type": "number",
                                "description": "Optional manual total INR override",
                            },
                            "save_monthly_salary_inr": {
                                "type": "number",
                                "description": "Monthly salary INR to save to Roster when setting an unset worker's salary",
                            },
                        },
                        "required": ["person_name", "days"],
                    },
                },
                "clarification_question": {"type": "string"},
                "allow_missing_clarification": {"type": "boolean"},
            },
            "required": ["project_id", "lines"],
        },
    }
]


def _parse_lines(slots: dict[str, Any]) -> list[dict[str, Any]]:
    raw = slots.get("labor_lines_json")
    if not raw:
        return []
    try:
        loaded = json.loads(str(raw)) if isinstance(raw, str) else raw
        return [dict(x) for x in loaded if isinstance(x, dict)] if isinstance(loaded, list) else []
    except (TypeError, ValueError):
        return []


def build_labor_candidates_from_tool(args: dict[str, Any]) -> list[dict[str, Any]]:
    lines = args.get("lines") or []
    names = ", ".join(str(ln.get("person_name") or "Worker") for ln in lines[:3] if isinstance(ln, dict))
    if len(lines) > 3:
        names = f"{names} +{len(lines) - 3}"
    summary = f"Site Labor COGS: {names}" if names else "Site Labor COGS"
    return [
        {
            "operation_kind": "site_labor_allocation",
            "summary_title": summary[:180],
            "project_id": args.get("project_id"),
            "txn_date": args.get("allocation_date"),
            "labor_lines_json": json.dumps(lines, ensure_ascii=False) if lines else None,
            "notes": args.get("notes"),
            "clarification_question": args.get("clarification_question"),
        }
    ]


def _maybe_extract_salary_reply(
    user_text: str | None, heard_transcript: str | None, amount_slot: Any
) -> tuple[float | None, float | None]:
    """Parse '18000 monthly' vs '600/day' when resolving a worker's missing salary."""
    blob = " ".join(str(x or "").strip() for x in (user_text, heard_transcript) if x and str(x).strip())
    amt: float | None = None
    if amount_slot not in (None, "", 0, 0.0):
        try:
            amt = float(amount_slot)
        except (TypeError, ValueError):
            amt = None
    if amt is None and blob:
        m = re.search(r"(\d[\d,]*(?:\.\d{1,2})?)\s*([kKlL])?", blob)
        if m:
            val = float(m.group(1).replace(",", ""))
            suf = (m.group(2) or "").lower()
            if suf == "k":
                val *= 1000.0
            elif suf == "l":
                val *= 100000.0
            if val > 0:
                amt = round(val, 2)
    if amt is None or amt <= 0:
        return None, None

    low = blob.lower()
    is_daily = bool(re.search(r"(?:/day|\bper\s+day\b|\bdaily\b|\broz\b|\bdihadi\b)", low))
    is_monthly = bool(re.search(r"(?:/mo\b|/month\b|\bmonthly\b|\bmonth\b|\bsalary\b|\bmahina\b)", low))
    if is_daily and not is_monthly:
        return None, amt
    if is_monthly or amt >= 3000:
        return amt, None
    return None, amt


def resolve_labor_slots(
    sb: Any,
    slots: dict[str, Any],
    resolve_project_fn: Any,
    *,
    user_text: str | None = None,
    heard_transcript: str | None = None,
) -> None:
    """Resolve order, worker eligibility, contractor guard, and server-side hourly COGS math."""
    if str(slots.get("operation_kind") or "") not in LABOR_OPS:
        return

    raw_pid = str(slots.get("project_id") or "").strip()
    if raw_pid:
        resolved_pid = resolve_project_fn(sb, raw_pid)
        if not resolved_pid:
            om = zoho.match_existing_order_or_customer(sb, raw_pid)
            if om.get("status") == "matched":
                resolved_pid = om["project_id"]
        if resolved_pid:
            slots["project_id"] = resolved_pid
        else:
            direct = sb.table("projects").select("id").eq("id", raw_pid).limit(1).execute().data
            if not direct:
                slots.pop("project_id", None)

    alloc_date = str(slots.get("txn_date") or "").strip() or datetime.now(IST).date().isoformat()
    slots["txn_date"] = alloc_date

    lines = _parse_lines(slots)
    if not lines:
        return

    # If replying to a missing-salary prompt with '18000 monthly' or '600/day', apply to unset line(s)
    unset_indices = [
        idx
        for idx, ln in enumerate(lines)
        if ln.get("missing_salary")
        and not ln.get("save_monthly_salary_inr")
        and not ln.get("override_daily_rate_inr")
        and not ln.get("override_total_inr")
    ]
    if len(unset_indices) == 1:
        save_sal, daily_ov = _maybe_extract_salary_reply(user_text, heard_transcript, slots.get("amount_inr"))
        if save_sal:
            lines[unset_indices[0]]["save_monthly_salary_inr"] = save_sal
        elif daily_ov:
            lines[unset_indices[0]]["override_daily_rate_inr"] = daily_ov

    resolved_lines: list[dict[str, Any]] = []
    blocked_msgs: list[str] = []
    missing_sal_names: list[str] = []
    slots.pop("contractor_blocked_message", None)
    slots.pop("missing_salary_worker_name", None)

    for ln in lines:
        elig = step_executors.is_person_eligible_for_site_labor(
            sb,
            person_id=ln.get("person_id"),
            person_name=ln.get("person_name"),
        )
        if not elig.get("eligible"):
            if elig.get("reason") == "contractor":
                blocked_msgs.append(str(elig.get("message") or "Piece-rate contractor cannot use salary attribution."))
                ln_copy = {**ln, "blocked_contractor": True}
            else:
                ln_copy = {**ln, "unmatched_worker": True}
            resolved_lines.append(ln_copy)
            continue

        person = elig["person"]
        days_val = ln.get("days")
        try:
            days_f = float(days_val) if days_val is not None else 0.0
        except (TypeError, ValueError):
            days_f = 0.0
        extra_f = float(ln.get("extra_hours") or 0.0)

        prev = step_executors.compute_labor_line_preview(
            sb,
            person=person,
            allocation_date=alloc_date,
            days=days_f,
            extra_hours=extra_f,
            attendance_row_ids=ln.get("attendance_row_ids"),
            override_daily_rate_inr=ln.get("override_daily_rate_inr"),
            override_total_inr=ln.get("override_total_inr"),
            save_monthly_salary_inr=ln.get("save_monthly_salary_inr"),
        )
        merged_ln = {
            **ln,
            "person_id": str(person["id"]),
            "person_name": str(person["full_name"]),
            "days": days_f,
            "extra_hours": extra_f,
        }
        merged_ln.pop("blocked_contractor", None)
        merged_ln.pop("unmatched_worker", None)
        if prev.get("missing_salary"):
            merged_ln["missing_salary"] = True
            missing_sal_names.append(str(person["full_name"]))
        elif prev.get("ok"):
            merged_ln.pop("missing_salary", None)
            merged_ln.update(
                {
                    "worked_minutes": prev["worked_minutes"],
                    "hourly_rate_inr": prev["hourly_rate_inr"],
                    "daily_rate_inr": prev["daily_rate_inr"],
                    "total_inr": prev["total_inr"],
                    "rate_source": prev["rate_source"],
                    "prior_month_days": prev["prior_month_days"],
                    "projected_month_days": prev["projected_month_days"],
                    "exceeds_30_days": prev["exceeds_30_days"],
                }
            )
        else:
            merged_ln["line_error"] = prev.get("error")
        resolved_lines.append(merged_ln)

    if blocked_msgs:
        slots["contractor_blocked_message"] = "\n".join(blocked_msgs)
    if missing_sal_names:
        slots["missing_salary_worker_name"] = missing_sal_names[0]

    slots["labor_lines_json"] = json.dumps(resolved_lines, ensure_ascii=False)


def compute_labor_missing_slots(op: str, slots: dict[str, Any]) -> list[str]:
    if op not in LABOR_OPS:
        return []
    if slots.get("contractor_blocked_message"):
        return ["eligible_salaried_worker"]
    missing: list[str] = []
    if not slots.get("project_id"):
        missing.append("project_id")
    lines = _parse_lines(slots)
    if not lines:
        missing.append("labor_lines_json")
        return missing
    if any(ln.get("unmatched_worker") for ln in lines):
        missing.append("person_id")
    if any(ln.get("missing_salary") for ln in lines):
        missing.append("worker_salary_or_rate")
    if any(float(ln.get("days") or 0) <= 0 and float(ln.get("extra_hours") or 0) <= 0 for ln in lines):
        missing.append("days")
    return missing


def get_labor_missing_question(slots: dict[str, Any], missing: list[str]) -> str | None:
    if slots.get("contractor_blocked_message"):
        return str(slots["contractor_blocked_message"])
    if "worker_salary_or_rate" in missing:
        wname = slots.get("missing_salary_worker_name") or "Worker"
        return (
            f"❓ *{wname}* ki monthly salary abhi set nahi hai.\n"
            f"Unki *monthly salary* batayein (Roster mein save ho jayegi, e.g. `18000 monthly`) "
            f"ya sirf is entry ke liye *daily rate* batayein (e.g. `600/day`)."
        )
    return None


def format_labor_confirmation_summary(sb: Any, op: str, slots: dict[str, Any]) -> str:
    _ = op
    lines = _parse_lines(slots)
    pid = slots.get("project_id")
    prj_rows = (
        sb.table("projects").select("project_code,customer_name").eq("id", pid).limit(1).execute().data or []
        if pid
        else []
    )
    ord_lbl = (
        f"#{prj_rows[0]['project_code']} — {prj_rows[0]['customer_name']}"
        if prj_rows
        else str(pid or "Customer Order")
    )

    bullet_lines: list[str] = []
    total = 0.0
    warnings: list[str] = []
    save_notes: list[str] = []
    month_ym = str(slots.get("txn_date") or datetime.now(IST).date().isoformat())[:7]

    for ln in lines:
        name = str(ln.get("person_name") or "Worker")
        days = float(ln.get("days") or 0.0)
        extra_h = float(ln.get("extra_hours") or 0.0)
        hr_rate = float(ln.get("hourly_rate_inr") or 0.0)
        amt = float(ln.get("total_inr") or 0.0)
        total = round(total + amt, 2)
        eh_tag = f" ({extra_h:+g}h)" if abs(extra_h) >= 0.01 else ""
        m_days = ln.get("projected_month_days")
        m_tag = f" _({m_days:g}/30 days in {month_ym})_" if m_days is not None else ""
        bullet_lines.append(f"• *{name}* — `{days:g} days{eh_tag}` @ {format_inr(hr_rate)}/hr = *{format_inr(amt)}*{m_tag}")
        if ln.get("exceeds_30_days"):
            warnings.append(f"⚠️ *{name}* exceeds 30 attributed days this month ({m_days:g}d).")
        if ln.get("save_monthly_salary_inr"):
            save_notes.append(f"💾 Will save *{format_inr(float(ln['save_monthly_salary_inr']))}/mo* to *{name}*'s Roster")

    extra_blocks = [*warnings, *save_notes]
    extra_txt = ("\n" + "\n".join(extra_blocks)) if extra_blocks else ""
    note_line = f"\n• Note: _{slots['notes']}_" if slots.get("notes") else ""
    return (
        f"👷 *Confirm Site Labor Allocation*\n"
        f"• Order: *{ord_lbl}*\n"
        + "\n".join(bullet_lines)
        + f"\n• Total to COGS (`Labor`): *{format_inr(total)}*{note_line}{extra_txt}\n"
        f"_(Non-cash journal: Dr. Labor [Order] / Cr. Salaries Allocated to Projects — cash/bank unchanged)_"
    )


async def run_labor_goal_step(
    sb: Any,
    *,
    goal_id: str,
    step_index: int,
    slots: dict[str, Any],
    actor_person_id: str | None,
    source_channel: str,
) -> dict[str, Any]:
    ref_no = make_zoho_reference_number(goal_id, step_index)
    src = "telegram" if source_channel == "telegram" else "web"
    return await step_executors.execute_site_labor_batch(
        sb,
        project_id=str(slots["project_id"]),
        lines=_parse_lines(slots),
        allocation_date=slots.get("txn_date"),
        notes=str(slots.get("notes") or ""),
        reference_number=ref_no,
        actor_person_id=actor_person_id,
        source_channel=src,
    )


async def undo_labor_goal_steps(
    sb: Any, goal_row: dict[str, Any], *, actor_person_id: str | None = None
) -> tuple[list[str], list[str]]:
    reverted: list[str] = []
    errors: list[str] = []
    for step in reversed(goal_row.get("steps") or []):
        if step.get("operation") not in LABOR_OPS:
            continue
        res = step.get("result") or {}
        if not res.get("ok"):
            continue
        allocs = res.get("allocations") or []
        for alloc in reversed(allocs):
            aid = str(alloc.get("id") or "").strip()
            if not aid:
                continue
            u_res = await step_executors.void_labor_allocation(
                sb, aid, actor_person_id=actor_person_id, enforce_window="same_day"
            )
            if u_res.get("ok"):
                reverted.append(u_res.get("receipt") or "Voided site labor journal")
            else:
                errors.append(str(u_res.get("error") or "Site labor undo failed"))
    return reverted, errors
