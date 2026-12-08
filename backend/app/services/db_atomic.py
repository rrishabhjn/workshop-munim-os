"""Atomic Supabase Postgres RPC wrappers for row-locked stock, caches, and Telegram ingest."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any


def _unwrap_rpc_dict(res: Any) -> dict[str, Any]:
    data = getattr(res, "data", res)
    if isinstance(data, list):
        data = data[0] if data else {}
    return dict(data) if isinstance(data, dict) else {}


def apply_inventory_stock_movement(
    sb: Any,
    *,
    sku_id: str,
    mode: str,
    qty_delta: float = 0.0,
    unit_rate: float | None = None,
    target_qty: float | None = None,
    target_avg: float | None = None,
    target_last: float | None = None,
    movement: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Row-lock an inventory SKU (FOR UPDATE), update qty/WAC, and insert movement atomically."""
    params: dict[str, Any] = {
        "p_sku_id": str(sku_id),
        "p_mode": str(mode),
        "p_qty_delta": round(float(qty_delta or 0.0), 2),
        "p_unit_rate": round(float(unit_rate), 2) if unit_rate is not None else None,
        "p_target_qty": round(float(target_qty), 2) if target_qty is not None else None,
        "p_target_avg": round(float(target_avg), 2) if target_avg is not None else None,
        "p_target_last": round(float(target_last), 2) if target_last is not None else None,
        "p_movement": movement,
    }
    res = sb.rpc("apply_inventory_stock_movement", params).execute()
    out = _unwrap_rpc_dict(res)
    if not out:
        return {"ok": False, "code": "rpc_empty"}
    return out


def adjust_project_financial_caches(
    sb: Any,
    project_id: str | None,
    *,
    paid_delta: float = 0.0,
    cost_delta: float = 0.0,
    invoiced_delta: float = 0.0,
    bills_delta: float = 0.0,
    recompute_payment_stage: bool = False,
    effective_order_total: float = 0.0,
    can_auto_complete: bool = False,
    advance_pipeline_if_early: bool = False,
    revert_pipeline_stage: str | None = None,
    expected_pipeline_stage: str = "site_sizing_boq",
) -> dict[str, Any]:
    """Atomically increment/decrement project financial caches under row lock (FOR UPDATE)."""
    if not project_id:
        return {
            "ok": False,
            "code": "missing_project_id",
            "applied_deltas": {
                "paid_cache_inr": 0.0,
                "cost_cache_inr": 0.0,
                "zoho_invoiced_cache": 0.0,
                "zoho_bills_cache": 0.0,
            },
        }
    params: dict[str, Any] = {
        "p_project_id": str(project_id),
        "p_paid_delta": round(float(paid_delta or 0.0), 2),
        "p_cost_delta": round(float(cost_delta or 0.0), 2),
        "p_invoiced_delta": round(float(invoiced_delta or 0.0), 2),
        "p_bills_delta": round(float(bills_delta or 0.0), 2),
        "p_recompute_payment_stage": bool(recompute_payment_stage),
        "p_effective_order_total": round(float(effective_order_total or 0.0), 2),
        "p_can_auto_complete": bool(can_auto_complete),
        "p_advance_pipeline_if_early": bool(advance_pipeline_if_early),
        "p_revert_pipeline_stage": revert_pipeline_stage,
        "p_expected_pipeline_stage": expected_pipeline_stage,
    }
    res = sb.rpc("adjust_project_financial_caches", params).execute()
    out = _unwrap_rpc_dict(res)
    if not out:
        return {
            "ok": False,
            "code": "rpc_empty",
            "applied_deltas": {
                "paid_cache_inr": 0.0,
                "cost_cache_inr": 0.0,
                "zoho_invoiced_cache": 0.0,
                "zoho_bills_cache": 0.0,
            },
        }
    return out


def ingest_telegram_update(
    sb: Any,
    *,
    update_id: int,
    chat_id: int,
    user_id: int | None = None,
    insert_buffer: bool = False,
    domain_channel: str = "dm",
    message_id: int | None = None,
    reply_to_message_id: int | None = None,
    media_group_id: str | None = None,
    raw_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Atomically dedup update_id and (optionally) enqueue telegram_inbox_buffer row."""
    params: dict[str, Any] = {
        "p_update_id": int(update_id),
        "p_chat_id": int(chat_id or 0),
        "p_user_id": int(user_id) if user_id is not None else None,
        "p_insert_buffer": bool(insert_buffer),
        "p_domain_channel": str(domain_channel or "dm"),
        "p_message_id": int(message_id) if message_id is not None else None,
        "p_reply_to_message_id": int(reply_to_message_id) if reply_to_message_id is not None else None,
        "p_media_group_id": str(media_group_id) if media_group_id else None,
        "p_raw_payload": raw_payload or {},
    }
    res = sb.rpc("ingest_telegram_update", params).execute()
    out = _unwrap_rpc_dict(res)
    return out or {"ok": False, "deduped": False}


def rollback_telegram_update(sb: Any, *, update_id: int) -> dict[str, Any]:
    """Erase dedup + buffered row if webhook dispatch fails so Telegram retry can succeed."""
    res = sb.rpc("rollback_telegram_update", {"p_update_id": int(update_id)}).execute()
    return _unwrap_rpc_dict(res) or {"ok": False, "rolled_back": False}


def find_stale_buffered_pairs(
    sb: Any,
    *,
    older_than_seconds: float = 30.0,
    exclude_pair: tuple[int, int] | None = None,
    limit: int = 20,
) -> list[tuple[int, int]]:
    """Find distinct (chat_id, user_id) pairs stuck in 'buffered' status past older_than_seconds."""
    if sb is None or limit <= 0:
        return []
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(seconds=float(older_than_seconds))).isoformat()
    try:
        rows = (
            sb.table("telegram_inbox_buffer")
            .select("chat_id,user_id,created_at")
            .eq("status", "buffered")
            .lt("created_at", cutoff_iso)
            .order("created_at")
            .limit(100)
            .execute()
            .data
        )
    except Exception:
        return []

    if not isinstance(rows, list):
        return []

    pairs: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        cid = row.get("chat_id")
        uid = row.get("user_id")
        if cid is None or uid is None:
            continue
        pair = (int(cid), int(uid))
        if exclude_pair is not None and pair == exclude_pair:
            continue
        if pair in seen:
            continue
        seen.add(pair)
        pairs.append(pair)
        if len(pairs) >= limit:
            break
    return pairs
