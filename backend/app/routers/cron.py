import asyncio
from datetime import date, datetime, timedelta, timezone
import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status

from app.config import Settings, get_settings
from app.db import get_supabase_admin
from app.routers import telegram as telegram_router
from app.services import (
    attendance_parser,
    db_pagination,
    sheets_backup,
    step_executors,
    telegram_api,
    telegram_sweeper,
    zoho,
)
from app.services.goal_primitives import IST, format_inr

router = APIRouter(prefix="/cron", tags=["cron"])


def _verify_cron_secret(header_val: str | None, expected: str) -> None:
    if not expected or not hmac.compare_digest(header_val or "", expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid cron auth secret.",
        )


def _collect_morning_brief_snapshot(sb: Any, today: date) -> tuple[list, list, list, list, int, list, list]:
    three_days = (today + timedelta(days=3)).isoformat()
    upcoming_projects = (
        sb.table("projects")
        .select("project_code,customer_name,promised_delivery_date,pipeline_stage")
        .eq("status", "active")
        .eq("project_type", "customer")
        .lte("promised_delivery_date", three_days)
        .order("promised_delivery_date")
        .execute()
        .data
        or []
    )
    wdw = step_executors.enrich_whos_doing_what_rows(
        sb, sb.table("v_whos_doing_what").select("*").execute().data or []
    )
    inv_items = (
        sb.table("inventory_items")
        .select("name,on_hand_qty,min_stock_qty")
        .eq("is_active", True)
        .execute()
        .data
        or []
    )
    low_stock_names = [
        it["name"]
        for it in inv_items
        if float(it.get("min_stock_qty") or 0) > 0
        and float(it.get("on_hand_qty") or 0) <= float(it.get("min_stock_qty") or 0)
    ]
    rate_pending_rows = (
        sb.table("inventory_movements")
        .select("id,is_undone")
        .eq("zoho_sync_status", "rate_pending")
        .execute()
        .data
        or []
    )
    rate_pending_cnt = sum(1 for m in rate_pending_rows if not m.get("is_undone"))
    needs_info = (
        sb.table("v_needs_info_queue")
        .select("goal_id,summary_title,status,domain_scope,created_at,updated_at")
        .limit(30)
        .execute()
        .data
        or []
    )
    raw_pnl = (
        sb.table("v_project_pnl")
        .select("*")
        .eq("status", "active")
        .eq("project_type", "customer")
        .limit(500)
        .execute()
        .data
        or []
    )
    need_fb_ids = [
        str(r["project_id"])
        for r in raw_pnl
        if r.get("project_id") and r.get("order_total_source") is None
    ]
    items_by_pid: dict[str, list[dict[str, Any]]] = {}
    if need_fb_ids:
        pi_rows = (
            sb.table("project_items")
            .select("id,project_id,quantity,unit_price_inr")
            .in_("project_id", need_fb_ids)
            .execute()
            .data
            or []
        )
        for pi in pi_rows:
            items_by_pid.setdefault(str(pi.get("project_id") or ""), []).append(pi)
    pnl_enriched = [
        step_executors.enrich_pnl_row_with_item_fallback(
            r, items_by_pid.get(str(r.get("project_id") or ""))
        )
        for r in raw_pnl
    ]
    pnl_rows = sorted(
        [r for r in pnl_enriched if float(r.get("balance_pending") or 0) > 0],
        key=lambda r: float(r.get("balance_pending") or 0),
        reverse=True,
    )[:4]
    return upcoming_projects, wdw, low_stock_names, rate_pending_cnt, needs_info, pnl_rows


def _parse_utc_ts(raw: Any) -> datetime | None:
    s = str(raw or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _collect_owner_brief_extras(sb: Any, today: date) -> dict[str, Any]:
    people = (
        sb.table("people")
        .select("id,full_name,person_type,track_attendance,is_active")
        .eq("is_active", True)
        .execute()
        .data
        or []
    )
    tracked_count = sum(1 for p in people if attendance_parser.is_attendance_tracked_person(p))
    yday = (today - timedelta(days=1)).isoformat()
    yday_rows = (
        sb.table("worker_attendance")
        .select("person_id,attendance_status")
        .eq("work_date", yday)
        .execute()
        .data
        or []
    )
    yesterday_marked = len({str(r["person_id"]) for r in yday_rows if r.get("person_id")})

    ym = today.strftime("%Y-%m")
    start_date, next_month_start = attendance_parser.month_date_bounds(ym)
    month_att = db_pagination.fetch_all_rows(
        lambda: (
            sb.table("worker_attendance")
            .select("id,site_project_id,site_location,location_splits,attendance_status,attributed_allocation_id")
            .gte("work_date", start_date)
            .lt("work_date", next_month_start)
            .order("work_date")
        )
    )
    unlinked_counts: dict[str, int] = {}
    for r in month_att:
        if r.get("attributed_allocation_id") or r.get("attendance_status") == "absent":
            continue
        splits = r.get("location_splits") or []
        if splits:
            for leg in splits:
                if not leg.get("site_project_id"):
                    lbl = str(leg.get("site_location") or "").strip()
                    if lbl and lbl.lower() != "factory":
                        unlinked_counts[lbl] = unlinked_counts.get(lbl, 0) + 1
        elif not r.get("site_project_id"):
            lbl = str(r.get("site_location") or "").strip()
            if lbl and lbl.lower() != "factory":
                unlinked_counts[lbl] = unlinked_counts.get(lbl, 0) + 1

    now_utc = datetime.now(timezone.utc)
    rp_rows = (
        sb.table("inventory_movements")
        .select("id,is_undone,created_at")
        .eq("zoho_sync_status", "rate_pending")
        .execute()
        .data
        or []
    )
    stale_rate_pending_cnt = 0
    for m in rp_rows:
        if m.get("is_undone"):
            continue
        dt = _parse_utc_ts(m.get("created_at"))
        if dt is not None and (now_utc - dt).total_seconds() >= 86400:
            stale_rate_pending_cnt += 1

    return {
        "tracked_count": tracked_count,
        "yesterday_marked": yesterday_marked,
        "unlinked_row_count": sum(unlinked_counts.values()),
        "unlinked_labels": [
            lbl for lbl, _ in sorted(unlinked_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
        ],
        "stale_rate_pending_cnt": stale_rate_pending_cnt,
    }


def _extract_stale_goals_24h(
    needs_info: list[dict[str, Any]], now_utc: datetime
) -> list[dict[str, str]]:
    stale: list[tuple[float, dict[str, str]]] = []
    for g in needs_info:
        dt = _parse_utc_ts(g.get("created_at") or g.get("updated_at"))
        if dt is None:
            continue
        age_sec = (now_utc - dt).total_seconds()
        if age_sec < 86400:
            continue
        hrs = int(age_sec // 3600)
        age_label = f"{hrs // 24}d" if hrs >= 48 else f"{hrs}h"
        stale.append(
            (
                age_sec,
                {
                    "summary_title": str(g.get("summary_title") or g.get("status") or "Open Goal"),
                    "age_label": age_label,
                },
            )
        )
    stale.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in stale]


@router.post("/morning-brief")
async def morning_brief(
    x_cron_secret: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """08:30 IST Daily Brief: always sends rich Owner Brief to Munim; Production Brief only when actionable."""
    _verify_cron_secret(x_cron_secret, settings.cron_auth_secret)
    sb = get_supabase_admin()

    today = datetime.now(IST).date()
    snapshot_task = asyncio.to_thread(_collect_morning_brief_snapshot, sb, today)
    extras_task = asyncio.to_thread(_collect_owner_brief_extras, sb, today)

    async def _safe_open_bills() -> dict[str, Any]:
        try:
            return await zoho.fetch_zoho_open_bills()
        except Exception:
            return {"zoho_enabled": False, "raw_bills": [], "error": "AP fetch failed"}

    (
        upcoming_projects,
        wdw,
        low_stock_names,
        rate_pending_cnt,
        needs_info,
        pnl_rows,
    ), extras, ap_fetch = await asyncio.gather(snapshot_task, extras_task, _safe_open_bills())
    ap_summary = zoho.build_open_payables_summary(ap_fetch, today=today)
    stale_goals = _extract_stale_goals_24h(needs_info, datetime.now(timezone.utc))

    stale_items = [w for w in wdw if int(w.get("days_in_stage") or 0) >= 3]
    ansh_pending = [w for w in wdw if w.get("work_kind") == "material_track"]
    packed_gate = [w for w in wdw if w.get("stage_code") == "packed_ready"]
    inv_line = (
        f"\n• *Inventory Radar:* {len(low_stock_names)} low stock, {rate_pending_cnt} rate pending"
        if (low_stock_names or rate_pending_cnt)
        else ""
    )

    due_summary = (
        ", ".join(f"{p['customer_name']} ({p['promised_delivery_date']})" for p in upcoming_projects[:4])
        or "None due ≤3d"
    )
    stale_summary = (
        ", ".join(f"{s['customer_name']} [{s['stage_label']} · {s['days_in_stage']}d]" for s in stale_items[:4])
        or "Nothing stuck ≥3d"
    )
    receivables_summary = (
        ", ".join(f"{r['customer_name']} ({format_inr(float(r.get('balance_pending') or 0))})" for r in pnl_rows)
        or "All caught up"
    )
    overdue_vendors = [
        v for v in (ap_summary.get("vendors") or []) if float(v.get("overdue_total_inr") or 0) > 0
    ]
    if overdue_vendors:
        top3_ap = ", ".join(
            f"{v['vendor_name']} ({format_inr(float(v.get('overdue_total_inr') or 0))})"
            for v in overdue_vendors[:3]
        )
        ap_line = f"\n• *Overdue Vendor AP ({format_inr(float(ap_summary.get('overdue_total_inr') or 0))}):* {top3_ap}"
    elif float(ap_summary.get("total_payable_inr") or 0) > 0:
        ap_line = (
            f"\n• *Open Vendor AP:* {format_inr(float(ap_summary['total_payable_inr']))} "
            f"({int(ap_summary.get('open_bill_count') or 0)} bill(s))"
        )
    else:
        ap_line = "\n• *Overdue Vendor AP:* None"

    yday_label = (today - timedelta(days=1)).strftime("%d %b")
    att_line = (
        f"\n• *Attendance ({yday_label}):* {extras['yesterday_marked']}/{extras['tracked_count']} marked"
    )
    if extras["unlinked_row_count"] > 0:
        att_line += (
            f" · ⚠️ {extras['unlinked_row_count']} unlinked site row(s) "
            f"({', '.join(extras['unlinked_labels'][:3])})"
        )

    rate_line = ""
    if rate_pending_cnt:
        stale_rp = int(extras.get("stale_rate_pending_cnt") or 0)
        rate_line = f"\n• *Inventory Rate Pending:* {rate_pending_cnt}" + (
            f" ({stale_rp} >24h)" if stale_rp else ""
        )

    stale_goals_line = (
        "\n• *Unconfirmed Goals (>24h):* "
        + ", ".join(f"{g['summary_title']} ({g['age_label']})" for g in stale_goals[:3])
        if stale_goals
        else ""
    )

    prod_needs = [n for n in needs_info if n.get("domain_scope") != "munim"]
    munim_needs = [n for n in needs_info if n.get("domain_scope") in ("munim", "shared")]
    prod_footer = (
        f"\n\n📌 *Needs Info / Clerk Queue ({len(prod_needs)}):* "
        + "; ".join(n.get("summary_title") or n["status"] for n in prod_needs[:3])
        if prod_needs
        else ""
    )
    munim_footer = (
        f"\n\n📌 *Needs Info / Clerk Queue ({len(munim_needs)}):* "
        + "; ".join(n.get("summary_title") or n["status"] for n in munim_needs[:3])
        if munim_needs
        else ""
    )

    prod_brief = (
        f"☀️ *Production Morning Brief ({today.strftime('%d %b')})*\n\n"
        f"• *Deliveries Due (≤3d):* {due_summary}\n"
        f"• *Stuck ≥3 Days:* {stale_summary}\n"
        f"• *Ansh Material Queue:* {len(ansh_pending)} order(s) | *Packed / Ready Gate:* {len(packed_gate)} piece(s)"
        f"{inv_line}"
        f"{prod_footer}"
    )
    munim_brief = (
        f"📒 *Owner & Munim Morning Brief ({today.strftime('%d %b')})*\n\n"
        f"• *Top Pending Receivables:* {receivables_summary}"
        f"{ap_line}"
        f"{att_line}"
        f"{rate_line}"
        f"\n• *Deliveries Due (≤3d):* {due_summary}"
        f"{stale_goals_line}"
        f"{munim_footer}"
    )

    prod_kb = {"inline_keyboard": [[{"text": "🏭 Open Production", "url": f"{settings.app_base_url.rstrip('/')}/production"}]]}
    munim_kb = {"inline_keyboard": [[{"text": "📒 Open Munim", "url": f"{settings.app_base_url.rstrip('/')}/munim"}]]}

    sent_targets: list[str] = []
    send_prod = bool(upcoming_projects) or bool(prod_needs)
    if settings.telegram_bot_token:
        prod_target = settings.effective_production_chat_id
        munim_target = settings.effective_munim_chat_id

        if prod_target and send_prod:
            await telegram_api.send_message(chat_id=prod_target, text=prod_brief, reply_markup=prod_kb)
            sent_targets.append(f"production:{prod_target}")

        if munim_target:
            await telegram_api.send_message(chat_id=munim_target, text=munim_brief, reply_markup=munim_kb)
            sent_targets.append(f"munim:{munim_target}")

        if not prod_target and not munim_target:
            fallback = settings.telegram_morning_brief_chat_id.strip() or (
                str(next(iter(settings.allowed_telegram_id_set))) if settings.allowed_telegram_id_set else ""
            )
            if fallback:
                fb_text = f"{prod_brief}\n\n{munim_brief}" if send_prod else munim_brief
                await telegram_api.send_message(
                    chat_id=fallback,
                    text=fb_text,
                    reply_markup=munim_kb,
                )
                sent_targets.append(f"fallback:{fallback}")

    try:
        await telegram_sweeper.sweep_stale_telegram_buffers_async(
            sb,
            settings,
            dispatch_fn=telegram_router._dispatch_to_cloud_tasks,
            local_process_fn=telegram_router.process_debounced_burst,
            limit=20,
        )
    except Exception:
        pass
    return {"ok": True, "sent_targets": sent_targets}


def _run_nightly_sheets_and_cleanup(sb: Any) -> dict[str, Any]:
    sheet_res = sheets_backup.export_readonly_sheet_snapshot(sb)
    cutoff = (date.today() - timedelta(days=30)).isoformat()
    sb.table("telegram_webhook_dedup").delete().lt("received_at", f"{cutoff}T00:00:00Z").execute()
    sb.table("telegram_inbox_buffer").delete().in_("status", ["processed", "ignored", "failed"]).lt("created_at", f"{cutoff}T00:00:00Z").execute()
    return sheet_res


@router.post("/nightly-sync")
async def nightly_sync(
    x_cron_secret: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """02:00 IST Zoho Owner Pulse balance sync + project P&L cache sync + read-only Google Sheet backup."""
    _verify_cron_secret(x_cron_secret, settings.cron_auth_secret)
    sb = get_supabase_admin()
    pulse_res = await zoho.sync_owner_pulse_snapshot(sb)
    prj_sync_res = await zoho.sync_project_financial_caches(sb)
    sheet_res = await asyncio.to_thread(_run_nightly_sheets_and_cleanup, sb)
    swept: list[tuple[int, int]] = []
    try:
        swept = await telegram_sweeper.sweep_stale_telegram_buffers_async(
            sb,
            settings,
            dispatch_fn=telegram_router._dispatch_to_cloud_tasks,
            local_process_fn=telegram_router.process_debounced_burst,
            limit=20,
        )
    except Exception:
        pass
    return {
        "ok": True,
        "zoho_pulse": pulse_res,
        "project_caches": prj_sync_res,
        "sheets": sheet_res,
        **({"swept_buffers": len(swept)} if swept else {}),
    }


@router.post("/sweep-telegram-buffer")
async def sweep_telegram_buffer_endpoint(
    x_cron_secret: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Re-dispatch any orphaned buffered Telegram updates older than 30 seconds."""
    _verify_cron_secret(x_cron_secret, settings.cron_auth_secret)
    sb = get_supabase_admin()
    swept = await telegram_sweeper.sweep_stale_telegram_buffers_async(
        sb,
        settings,
        dispatch_fn=telegram_router._dispatch_to_cloud_tasks,
        local_process_fn=telegram_router.process_debounced_burst,
        limit=20,
    )
    return {"ok": True, "swept_count": len(swept), "pairs": [list(p) for p in swept]}
