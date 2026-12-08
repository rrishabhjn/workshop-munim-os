"""In-memory FakeSupabase RPC executor mirroring Postgres 016_p0_data_integrity.sql RPCs."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
import uuid

_TWO_PLACES = Decimal("0.01")


def _q2(val: Any) -> Decimal:
    return Decimal(str(val or 0)).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _rpc_apply_inventory_stock_movement(
    store: dict[str, list[dict[str, Any]]], params: dict[str, Any]
) -> dict[str, Any]:
    sku_id = str(params.get("p_sku_id") or "")
    mode = str(params.get("p_mode") or "")
    items = store.setdefault("inventory_items", [])
    sku = next((r for r in items if str(r.get("id")) == sku_id), None)
    if sku is None:
        return {"ok": False, "code": "sku_not_found"}

    old_qty = _q2(sku.get("on_hand_qty") or 0)
    old_avg = _q2(sku.get("avg_unit_cost_inr") or 0)
    old_last = _q2(sku.get("last_purchase_rate_inr") or 0)
    before_sku = {
        "on_hand_qty": float(old_qty),
        "avg_unit_cost_inr": float(old_avg),
        "last_purchase_rate_inr": float(old_last),
    }

    delta = Decimal("0.00")
    issue_cost = Decimal("0.00")
    rate_used: Decimal | None = None

    if mode == "stock_load_priced":
        add_q = _q2(params.get("p_qty_delta"))
        rate = _q2(params.get("p_unit_rate"))
        line_tot = (add_q * rate).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
        new_qty = max((old_qty + add_q).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP), Decimal("0.00"))
        if new_qty <= Decimal("0.00"):
            new_avg = rate
        else:
            new_avg = (((old_qty * old_avg) + line_tot) / new_qty).quantize(
                _TWO_PLACES, rounding=ROUND_HALF_UP
            )
        new_last = rate
        delta = add_q
        rate_used = rate
        issue_cost = line_tot

    elif mode == "stock_load_rate_pending":
        add_q = _q2(params.get("p_qty_delta"))
        new_qty = max((old_qty + add_q).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP), Decimal("0.00"))
        new_avg = old_avg
        new_last = old_last
        delta = add_q

    elif mode == "attribute":
        req = abs(_q2(params.get("p_qty_delta")))
        if req <= Decimal("0.00") or (old_qty - req) < Decimal("-0.000001"):
            return {
                "ok": False,
                "code": "insufficient_stock",
                "available_qty": float(old_qty),
                "unit": sku.get("unit") or "pcs",
                "sku_name": sku.get("name") or "",
            }
        new_qty = max((old_qty - req).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP), Decimal("0.00"))
        if new_qty == Decimal("0.00"):
            issue_cost = (old_qty * old_avg).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
            new_avg = Decimal("0.00")
        else:
            issue_cost = (req * old_avg).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
            new_avg = old_avg
        new_last = old_last
        delta = -req
        rate_used = old_avg

    elif mode == "count_adjust":
        if params.get("p_target_qty") is not None:
            target = max(_q2(params.get("p_target_qty")), Decimal("0.00"))
            delta = (target - old_qty).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
        else:
            delta = _q2(params.get("p_qty_delta"))
            target = max((old_qty + delta).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP), Decimal("0.00"))

        if abs(delta) < Decimal("0.000001"):
            return {
                "ok": True,
                "unchanged": True,
                "before_sku": before_sku,
                "after_sku": before_sku,
                "delta_qty": 0.0,
                "issue_cost_inr": 0.0,
                "unit_rate_used": float(old_avg),
                "movement": None,
            }

        if delta < Decimal("0.00"):
            new_qty = target
            if new_qty == Decimal("0.00"):
                issue_cost = (old_qty * old_avg).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
                new_avg = Decimal("0.00")
            else:
                issue_cost = (abs(delta) * old_avg).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
                new_avg = old_avg
            rate_used = old_avg
        else:
            rate_used = old_avg if old_avg > Decimal("0.00") else old_last
            issue_cost = (delta * rate_used).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
            new_qty = (old_qty + delta).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
            if new_qty <= Decimal("0.00"):
                new_avg = rate_used
            else:
                new_avg = (((old_qty * old_avg) + issue_cost) / new_qty).quantize(
                    _TWO_PLACES, rounding=ROUND_HALF_UP
                )
        new_last = old_last

    elif mode == "rate_pending_price_only":
        req = abs(_q2(params.get("p_qty_delta")))
        rate = _q2(params.get("p_unit_rate"))
        new_qty = old_qty
        new_last = rate
        if old_qty <= Decimal("0.00"):
            new_avg = Decimal("0.00")
        else:
            prior_qty = max((old_qty - req).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP), Decimal("0.00"))
            denom = prior_qty + req
            if denom <= Decimal("0.00"):
                new_avg = rate
            else:
                line_tot = (req * rate).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
                new_avg = (((prior_qty * old_avg) + line_tot) / denom).quantize(
                    _TWO_PLACES, rounding=ROUND_HALF_UP
                )
        delta = Decimal("0.00")

    elif mode == "direct_set":
        new_qty = max(
            _q2(params["p_target_qty"]) if params.get("p_target_qty") is not None else old_qty,
            Decimal("0.00"),
        )
        new_avg = max(
            _q2(params["p_target_avg"]) if params.get("p_target_avg") is not None else old_avg,
            Decimal("0.00"),
        )
        new_last = max(
            _q2(params["p_target_last"]) if params.get("p_target_last") is not None else old_last,
            Decimal("0.00"),
        )
        delta = (new_qty - old_qty).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)

    else:
        return {"ok": False, "code": "invalid_mode", "mode": mode}

    sku["on_hand_qty"] = float(new_qty)
    sku["avg_unit_cost_inr"] = float(new_avg)
    sku["last_purchase_rate_inr"] = float(new_last)
    after_sku = {
        "on_hand_qty": float(new_qty),
        "avg_unit_cost_inr": float(new_avg),
        "last_purchase_rate_inr": float(new_last),
    }

    mov_row = None
    raw_mov = params.get("p_movement")
    if isinstance(raw_mov, dict):
        movs = store.setdefault("inventory_movements", [])
        mov = deepcopy(raw_mov)
        mov_ref = mov.get("zoho_reference_number")
        if mov_ref and any(r.get("zoho_reference_number") == mov_ref for r in movs):
            raise RuntimeError(f"duplicate key violates unique constraint zoho_reference_number={mov_ref}")
        meta = dict(mov.get("metadata") or {})
        snap = dict(meta.get("undo_snapshot") or {})
        snap["before_sku"] = dict(before_sku)
        meta["undo_snapshot"] = snap
        mov["metadata"] = meta
        mov["id"] = mov.get("id") or f"id-{len(movs) + 1}"
        mov["batch_id"] = mov.get("batch_id") or str(uuid.uuid4())
        mov["inventory_item_id"] = mov.get("inventory_item_id") or sku_id
        mov.setdefault("is_undone", False)
        if mode in ("attribute", "count_adjust"):
            mov["qty_delta"] = float(delta)
            mov["unit_rate_inr"] = float(rate_used) if rate_used is not None else None
            mov["total_inr"] = float(issue_cost)
        movs.append(mov)
        mov_row = deepcopy(mov)

    return {
        "ok": True,
        "unchanged": False,
        "before_sku": before_sku,
        "after_sku": after_sku,
        "delta_qty": float(delta),
        "issue_cost_inr": float(issue_cost),
        "unit_rate_used": float(rate_used) if rate_used is not None else None,
        "movement": mov_row,
    }


def _rpc_adjust_project_financial_caches(
    store: dict[str, list[dict[str, Any]]], params: dict[str, Any]
) -> dict[str, Any]:
    pid = str(params.get("p_project_id") or "")
    projects = store.setdefault("projects", [])
    prj = next((r for r in projects if str(r.get("id")) == pid), None)
    if prj is None:
        return {"ok": False, "code": "project_not_found"}

    old_paid = _q2(prj.get("paid_cache_inr") or 0)
    old_cost = _q2(prj.get("cost_cache_inr") or 0)
    old_inv = _q2(prj.get("zoho_invoiced_cache") or 0)
    old_bills = _q2(prj.get("zoho_bills_cache") or 0)

    new_paid = max((old_paid + _q2(params.get("p_paid_delta"))).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP), Decimal("0.00"))
    new_cost = max((old_cost + _q2(params.get("p_cost_delta"))).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP), Decimal("0.00"))
    new_inv = max((old_inv + _q2(params.get("p_invoiced_delta"))).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP), Decimal("0.00"))
    new_bills = max((old_bills + _q2(params.get("p_bills_delta"))).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP), Decimal("0.00"))

    old_pstage = prj.get("payment_stage")
    new_pstage = old_pstage
    if params.get("p_recompute_payment_stage"):
        eff_total = _q2(params.get("p_effective_order_total") or 0)
        can_auto = bool(params.get("p_can_auto_complete"))
        if eff_total > Decimal("0.00") and new_paid >= eff_total and can_auto:
            new_pstage = "payment_complete"
        elif new_paid <= Decimal("0.00"):
            new_pstage = "advance_pending"
        elif (old_pstage or "") in ("", "advance_pending") or (old_pstage == "advance_in" and old_paid <= Decimal("0.00")):
            new_pstage = "advance_in"
        else:
            new_pstage = "partial_paid"

    old_pipe = prj.get("pipeline_stage")
    new_pipe = old_pipe
    pipe_advanced = False
    pipe_reverted = False
    now_iso = datetime.now(timezone.utc).isoformat()
    if params.get("p_advance_pipeline_if_early") and old_pipe in (
        "lead",
        "design",
        "estimating",
        "quoted_awaiting_advance",
    ):
        new_pipe = "site_sizing_boq"
        prj["pipeline_stage_at"] = now_iso
        pipe_advanced = True
    elif (
        params.get("p_revert_pipeline_stage") is not None
        and new_paid <= Decimal("0.00")
        and old_pipe == (params.get("p_expected_pipeline_stage") or "site_sizing_boq")
    ):
        new_pipe = params["p_revert_pipeline_stage"]
        prj["pipeline_stage_at"] = now_iso
        pipe_reverted = True

    prj["paid_cache_inr"] = float(new_paid)
    prj["cost_cache_inr"] = float(new_cost)
    prj["zoho_invoiced_cache"] = float(new_inv)
    prj["zoho_bills_cache"] = float(new_bills)
    prj["payment_stage"] = new_pstage
    prj["pipeline_stage"] = new_pipe

    return {
        "ok": True,
        "before": {
            "paid_cache_inr": float(old_paid),
            "cost_cache_inr": float(old_cost),
            "zoho_invoiced_cache": float(old_inv),
            "zoho_bills_cache": float(old_bills),
            "payment_stage": old_pstage,
            "pipeline_stage": old_pipe,
        },
        "after": {
            "paid_cache_inr": float(new_paid),
            "cost_cache_inr": float(new_cost),
            "zoho_invoiced_cache": float(new_inv),
            "zoho_bills_cache": float(new_bills),
            "payment_stage": new_pstage,
            "pipeline_stage": new_pipe,
        },
        "applied_deltas": {
            "paid_cache_inr": float((new_paid - old_paid).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
            "cost_cache_inr": float((new_cost - old_cost).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
            "zoho_invoiced_cache": float((new_inv - old_inv).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
            "zoho_bills_cache": float((new_bills - old_bills).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
        },
        "pipeline_advanced": pipe_advanced,
        "pipeline_reverted": pipe_reverted,
    }


def _rpc_ingest_telegram_update(
    store: dict[str, list[dict[str, Any]]], params: dict[str, Any]
) -> dict[str, Any]:
    update_id = int(params["p_update_id"])
    dedups = store.setdefault("telegram_webhook_dedup", [])
    if any(int(r.get("telegram_update_id") or 0) == update_id for r in dedups):
        return {"ok": True, "deduped": True, "buffer_id": None}

    dedups.append(
        {
            "telegram_update_id": update_id,
            "chat_id": int(params.get("p_chat_id") or 0),
            "user_id": params.get("p_user_id"),
            "received_at": datetime.now(timezone.utc).isoformat(),
        }
    )

    buf_id = None
    if params.get("p_insert_buffer"):
        bufs = store.setdefault("telegram_inbox_buffer", [])
        buf_id = f"id-{len(bufs) + 1}"
        bufs.append(
            {
                "id": buf_id,
                "telegram_update_id": update_id,
                "chat_id": int(params["p_chat_id"]),
                "user_id": int(params["p_user_id"]),
                "domain_channel": params.get("p_domain_channel") or "dm",
                "message_id": params.get("p_message_id"),
                "reply_to_message_id": params.get("p_reply_to_message_id"),
                "media_group_id": params.get("p_media_group_id"),
                "raw_payload": deepcopy(params.get("p_raw_payload") or {}),
                "status": "buffered",
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
    return {"ok": True, "deduped": False, "buffer_id": buf_id}


def _rpc_rollback_telegram_update(
    store: dict[str, list[dict[str, Any]]], params: dict[str, Any]
) -> dict[str, Any]:
    update_id = int(params["p_update_id"])
    bufs = store.setdefault("telegram_inbox_buffer", [])
    if any(
        int(r.get("telegram_update_id") or 0) == update_id and r.get("status") != "buffered"
        for r in bufs
    ):
        return {"ok": False, "rolled_back": False, "reason": "already_claimed"}

    store["telegram_inbox_buffer"] = [
        r
        for r in bufs
        if not (int(r.get("telegram_update_id") or 0) == update_id and r.get("status") == "buffered")
    ]
    dedups = store.setdefault("telegram_webhook_dedup", [])
    store["telegram_webhook_dedup"] = [
        r for r in dedups if int(r.get("telegram_update_id") or 0) != update_id
    ]
    return {"ok": True, "rolled_back": True}


def execute_fake_rpc(
    store: dict[str, list[dict[str, Any]]], fn_name: str, params: dict[str, Any]
) -> Any:
    if fn_name == "apply_inventory_stock_movement":
        return _rpc_apply_inventory_stock_movement(store, params)
    if fn_name == "adjust_project_financial_caches":
        return _rpc_adjust_project_financial_caches(store, params)
    if fn_name == "ingest_telegram_update":
        return _rpc_ingest_telegram_update(store, params)
    if fn_name == "rollback_telegram_update":
        return _rpc_rollback_telegram_update(store, params)
    raise ValueError(f"Unsupported FakeSupabase RPC: {fn_name}")
