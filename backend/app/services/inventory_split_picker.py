"""Telegram inline Split/Freight picker & zero-LLM reply shortcuts for inventory_load cards."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Any

from app.services import inventory_ai, inventory_pricing, opening_picker, telegram_api
from app.services.goal_primitives import _parse_goal_utc

logger = logging.getLogger(__name__)

_FRESH_CARD_WINDOW_SECONDS = 900

INVENTORY_SPLIT_CALLBACKS = frozenset({
    "ag_isplit",
    "ag_iset",
    "ag_ifrt_no",
    "ag_ifrt_ask",
    "ag_iback",
})


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _is_inventory_load_slots(slots: dict[str, Any] | None) -> bool:
    return isinstance(slots, dict) and str(slots.get("operation_kind") or "") == "inventory_load"


def _is_opening_slots(slots: dict[str, Any] | None) -> bool:
    return _is_inventory_load_slots(slots) and (
        str(slots.get("settlement_mode") or "").strip().lower() == "opening_balance"
        or bool(slots.get("opening_locked"))
    )


def _split_button_label(slots: dict[str, Any]) -> str:
    lbl = inventory_pricing.format_split_label(
        slots.get("bill_split_pct"),
        slots.get("cash_addon_inr"),
    )
    return f"⚖️ Split: {lbl}"


def _freight_button_label(slots: dict[str, Any]) -> str:
    frt = float(slots.get("external_freight_inr") or 0)
    if frt > 0:
        return f"🚚 Frt: ₹{frt:,.0f}"
    return "🚚 Freight"


def _build_split_menu_rows(gid: str, slots: dict[str, Any]) -> list[list[dict[str, str]]]:
    cur_pct = inventory_pricing.normalize_bill_split_pct(slots.get("bill_split_pct"), 100)
    has_cash_ovr = bool(slots.get("cash_addon_inr") and float(slots.get("cash_addon_inr") or 0) > 0)

    def _lbl(pct: int) -> str:
        base = "100% Bill" if pct == 100 else f"{pct}/{100 - pct}"
        return f"✓ {base}" if (not has_cash_ovr and cur_pct == pct) else base

    return [
        [
            {"text": _lbl(100), "callback_data": f"ag_iset:{gid}:100"},
            {"text": _lbl(60), "callback_data": f"ag_iset:{gid}:60"},
        ],
        [
            {"text": _lbl(50), "callback_data": f"ag_iset:{gid}:50"},
            {"text": _lbl(40), "callback_data": f"ag_iset:{gid}:40"},
        ],
        [
            {"text": "↩️ Back", "callback_data": f"ag_iback:{gid}"},
            {"text": "❌ Discard", "callback_data": f"ag_discard:{gid}"},
        ],
    ]


def build_inventory_load_keyboard(
    goal_out: dict[str, Any], *, split_menu: bool = False
) -> dict[str, Any] | None:
    """Build inline keyboard for inventory_load in gathering_info (freight) or awaiting_confirmation."""
    status = str(goal_out.get("status") or "")
    slots = goal_out.get("collected_slots") or {}
    if not _is_inventory_load_slots(slots):
        return None
    mode = str(slots.get("settlement_mode") or "manual").strip().lower()
    if mode == "rate_pending":
        return None

    gid = str(goal_out.get("goal_id") or goal_out.get("id") or "")
    missing = list(goal_out.get("missing_slots") or [])
    is_opening = _is_opening_slots(slots)

    if split_menu:
        return {"inline_keyboard": _build_split_menu_rows(gid, slots)}

    if status == "gathering_info" and missing == ["external_freight"]:
        return {
            "inline_keyboard": [
                [{"text": "✅ No Freight → Confirm", "callback_data": f"ag_ifrt_no:{gid}"}],
                [
                    {"text": _split_button_label(slots), "callback_data": f"ag_isplit:{gid}"},
                    {"text": "❌ Discard", "callback_data": f"ag_discard:{gid}"},
                ],
            ]
        }

    if status not in ("awaiting_confirmation", "transient_retry_pending"):
        return None

    rows: list[list[dict[str, str]]] = []
    # Preserve any existing guard choices (e.g. Log Lump-Sum Bill Only) on live purchases
    for ch in (goal_out.get("choices") or [])[:4]:
        if isinstance(ch, dict) and ch.get("label"):
            rows.append([{"text": str(ch["label"])[:48], "callback_data": f"ag_choice:{gid}:{(goal_out.get('choices') or []).index(ch)}"}])

    split_frt_row = [
        {"text": _split_button_label(slots), "callback_data": f"ag_isplit:{gid}"},
        {"text": _freight_button_label(slots), "callback_data": f"ag_ifrt_ask:{gid}"},
    ]

    all_lines = opening_picker.parse_opening_lines(slots, selected_only=False) if is_opening else []
    if is_opening and len(all_lines) >= 2:
        sel = sum(1 for ln in all_lines if not ln.get("excluded"))
        c_lbl = f"✅ Confirm ({sel}/{len(all_lines)})" if sel < len(all_lines) else f"✅ Confirm ({len(all_lines)})"
        rows.append([
            {"text": c_lbl, "callback_data": f"ag_confirm:{gid}"},
            {"text": "☑️ Pick Lines", "callback_data": f"ag_opick:{gid}:0"},
        ])
        rows.append(split_frt_row)
        rows.append([
            {"text": "📥 Clerk Later", "callback_data": f"ag_park:{gid}"},
            {"text": "❌ Discard", "callback_data": f"ag_discard:{gid}"},
        ])
    else:
        rows.append(split_frt_row)
        rows.append([
            {"text": "✅ Confirm", "callback_data": f"ag_confirm:{gid}"},
            {"text": "📥 Clerk Later", "callback_data": f"ag_park:{gid}"},
            {"text": "❌ Discard", "callback_data": f"ag_discard:{gid}"},
        ])
    return {"inline_keyboard": rows}


def _recompute_and_sync_goal(
    sb: Any,
    goal_row: dict[str, Any],
    slots: dict[str, Any],
) -> dict[str, Any] | None:
    """Recompute line math, rebuild steps + prompt + status, and persist on agent_goals."""
    gid = str(goal_row["id"])
    is_opening = _is_opening_slots(slots)
    inventory_ai.resolve_inventory_slots(
        sb,
        slots,
        lambda _sb, _h: None,
    )
    if is_opening:
        inventory_ai.enforce_opening_inventory_guard(
            sb, slots, domain_scope=goal_row.get("domain_scope") or "inventory_opening"
        )
    missing = inventory_ai.compute_inventory_missing_slots("inventory_load", slots)
    from app.services.agent_core.formatting import _build_steps_for_slots, _default_missing_question, _build_default_missing_slot_choices

    steps = _build_steps_for_slots("inventory_load", slots)
    if missing:
        new_status = "gathering_info"
        prompt_text = (
            inventory_ai.format_inventory_freight_prompt(sb, slots)
            if missing == ["external_freight"]
            else _default_missing_question("inventory_load", missing, slots=slots)
        )
        repair_opts = (
            _build_default_missing_slot_choices(sb, missing[0], "inventory_load", slots=slots)
            if len(missing) == 1 and missing[0] != "external_freight"
            else []
        )
    else:
        new_status = "awaiting_confirmation"
        prompt_text = inventory_ai.format_inventory_confirmation_summary(sb, "inventory_load", slots)
        if is_opening:
            repair_opts = []
        else:
            from app.services.agent_core.financial_amendments import build_financial_guard_choices

            repair_opts = build_financial_guard_choices("inventory_load", slots)

    updated = (
        sb.table("agent_goals")
        .update({
            "status": new_status,
            "collected_slots": slots,
            "missing_slots": missing,
            "pending_prompt": prompt_text,
            "steps": steps,
            "repair_options": repair_opts,
        })
        .eq("id", gid)
        .in_("status", ["gathering_info", "awaiting_confirmation", "transient_retry_pending"])
        .execute()
        .data
        or []
    )
    if not updated:
        return None
    return {
        "goal_id": gid,
        "status": new_status,
        "collected_slots": slots,
        "missing_slots": missing,
        "prompt": prompt_text,
        "choices": repair_opts,
    }


async def handle_inventory_split_callback(
    sb: Any,
    *,
    cmd: str,
    parts: list[str],
    chat_id: int,
    message_id: int,
    cq_id: str,
    already_answered: bool = False,
) -> dict[str, Any]:
    """Handle ag_isplit / ag_iset / ag_ifrt_no / ag_ifrt_ask / ag_iback callbacks in-place."""
    goal_id = parts[1] if len(parts) > 1 else ""
    rows = sb.table("agent_goals").select("*").eq("id", goal_id).limit(1).execute().data or []
    if not rows or rows[0].get("status") not in ("gathering_info", "awaiting_confirmation", "transient_retry_pending"):
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, "This card is no longer active.")
        return {"ok": False}

    goal_row = rows[0]
    slots = dict(goal_row.get("collected_slots") or {})
    if not _is_inventory_load_slots(slots):
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, "Not an inventory load card.")
        return {"ok": False}

    if cmd == "ag_isplit":
        kb = build_inventory_load_keyboard(
            {
                "goal_id": goal_id,
                "status": goal_row.get("status"),
                "collected_slots": slots,
                "missing_slots": goal_row.get("missing_slots") or [],
            },
            split_menu=True,
        )
        cur_txt = str(goal_row.get("pending_prompt") or "")
        hint = '\n\n⚖️ _Select Bill % / Cash % below — or reply e.g. `70-30` or `+10000 cash`_'
        txt = cur_txt if "Select Bill %" in cur_txt else f"{cur_txt}{hint}"
        await telegram_api.edit_message_text(chat_id=chat_id, message_id=message_id, text=txt, reply_markup=kb)
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, "Choose split ratio")
        return {"ok": True}

    if cmd == "ag_iset":
        pct = inventory_pricing.normalize_bill_split_pct(parts[2] if len(parts) > 2 else 100, 100)
        slots["bill_split_pct"] = pct
        slots["cash_addon_inr"] = None
        slots["split_source"] = "user"
        synced = _recompute_and_sync_goal(sb, goal_row, slots)
        if synced is None:
            if not already_answered:
                await telegram_api.answer_callback_query(cq_id, "Card already closed.")
            return {"ok": False}
        kb = build_inventory_load_keyboard(synced)
        await telegram_api.edit_message_text(chat_id=chat_id, message_id=message_id, text=synced["prompt"], reply_markup=kb)
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, f"Split set to {inventory_pricing.format_split_label(pct)}")
        return {"ok": True}

    if cmd == "ag_ifrt_no":
        slots["external_freight_inr"] = 0.0
        slots["freight_checked"] = True
        slots.pop("freight_mode", None)
        slots.pop("freight_payment_account_code", None)
        slots.pop("freight_payment_account_id", None)
        synced = _recompute_and_sync_goal(sb, goal_row, slots)
        if synced is None:
            if not already_answered:
                await telegram_api.answer_callback_query(cq_id, "Card already closed.")
            return {"ok": False}
        kb = build_inventory_load_keyboard(synced)
        await telegram_api.edit_message_text(chat_id=chat_id, message_id=message_id, text=synced["prompt"], reply_markup=kb)
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, "No freight — ready to confirm")
        return {"ok": True}

    if cmd == "ag_ifrt_ask":
        is_opening = _is_opening_slots(slots)
        slots["freight_checked"] = False
        prompt_text = inventory_ai.format_inventory_freight_prompt(sb, slots)
        sb.table("agent_goals").update({
            "status": "gathering_info",
            "collected_slots": slots,
            "missing_slots": ["external_freight"],
            "pending_prompt": prompt_text,
        }).eq("id", goal_id).execute()
        kb = build_inventory_load_keyboard({
            "goal_id": goal_id,
            "status": "gathering_info",
            "collected_slots": slots,
            "missing_slots": ["external_freight"],
        })
        await telegram_api.edit_message_text(chat_id=chat_id, message_id=message_id, text=prompt_text, reply_markup=kb)
        if not already_answered:
            msg = "Reply with freight ₹ (e.g. '800')" if is_opening else "Reply e.g. '800 cash'"
            await telegram_api.answer_callback_query(cq_id, msg)
        return {"ok": True}

    # ag_iback
    synced = _recompute_and_sync_goal(sb, goal_row, slots)
    if synced is None:
        return {"ok": False}
    kb = build_inventory_load_keyboard(synced)
    await telegram_api.edit_message_text(chat_id=chat_id, message_id=message_id, text=synced["prompt"], reply_markup=kb)
    if not already_answered:
        await telegram_api.answer_callback_query(cq_id, "Back")
    return {"ok": True}


def _is_goal_fresh(goal: dict[str, Any], now_utc: datetime, window_s: int = _FRESH_CARD_WINDOW_SECONDS) -> bool:
    ts = _parse_goal_utc(goal.get("updated_at")) or _parse_goal_utc(goal.get("created_at"))
    if ts is None:
        return False
    return (now_utc - ts).total_seconds() <= window_s


async def try_handle_inventory_split_freight_reply(
    sb: Any,
    *,
    chat_id: int,
    text: str,
    reply_to_message_id: int | None,
    latest_message_id: int | None,
    open_goals: list[dict[str, Any]],
) -> bool:
    """Zero-LLM shortcut handling '50-50', '60/40', '+10000 cash', '800 cash', '800 already logged', 'no freight'."""
    clean = str(text or "").strip()
    if not clean or len(clean) > 80:
        return False

    target_row: dict[str, Any] | None = None
    matched_by_reply = False
    reply_mid = _safe_int(reply_to_message_id, 0)
    eligible = [
        g for g in open_goals
        if g.get("status") in ("gathering_info", "awaiting_confirmation")
        and g.get("goal_type") == "inventory_load"
        and (g.get("telegram_chat_id") is None or _safe_int(g.get("telegram_chat_id"), 0) == int(chat_id))
    ]
    if reply_mid:
        target_row = next((g for g in eligible if _safe_int(g.get("telegram_bot_msg_id"), 0) == reply_mid), None)
        matched_by_reply = target_row is not None
    if target_row is None:
        if len(eligible) == 1:
            target_row = eligible[0]
        elif len(eligible) > 1:
            now_utc = datetime.now(timezone.utc)
            fresh = [g for g in eligible if _is_goal_fresh(g, now_utc)]
            if len(fresh) == 1:
                target_row = fresh[0]
    if target_row is None or not target_row.get("id"):
        return False

    full_rows = sb.table("agent_goals").select("*").eq("id", target_row["id"]).limit(1).execute().data or []
    if not full_rows:
        return False
    goal_full = full_rows[0]
    slots = dict(goal_full.get("collected_slots") or {})
    if not _is_inventory_load_slots(slots) or str(slots.get("settlement_mode") or "").lower() == "rate_pending":
        return False

    is_opening = _is_opening_slots(slots)
    missing_now = list(goal_full.get("missing_slots") or [])
    waiting_freight = missing_now == ["external_freight"]
    waiting_freight_account = missing_now == ["freight_payment_account_code"]
    split_spec = inventory_pricing.parse_split_spec_from_text(clean)
    freight_spec = inventory_pricing.parse_freight_reply_from_text(
        sb,
        clean,
        is_opening=is_opening,
        allow_bare_amount=waiting_freight,
        strict_bare_amount=(not matched_by_reply),
    )
    if not freight_spec and waiting_freight_account:
        freight_spec = inventory_pricing.parse_freight_account_reply_from_text(
            sb,
            clean,
            is_opening=is_opening,
            strict_short=(not matched_by_reply),
        )
    if not split_spec and not freight_spec:
        return False

    if split_spec:
        slots["bill_split_pct"] = split_spec["bill_split_pct"]
        slots["cash_addon_inr"] = split_spec.get("cash_addon_inr")
        slots["split_source"] = "user"
    if freight_spec:
        slots.update(freight_spec)
        if freight_spec.get("freight_mode") == "already_logged":
            slots.pop("freight_payment_account_code", None)
            slots.pop("freight_payment_account_id", None)
        elif freight_spec.get("external_freight_inr") == 0.0:
            slots.pop("freight_mode", None)
            slots.pop("freight_payment_account_code", None)
            slots.pop("freight_payment_account_id", None)

    synced = _recompute_and_sync_goal(sb, goal_full, slots)
    if synced is None:
        return False

    gid = str(goal_full["id"])
    old_mid = _safe_int(goal_full.get("telegram_bot_msg_id"), 0)
    if old_mid:
        try:
            await telegram_api.edit_message_text(
                chat_id=chat_id,
                message_id=old_mid,
                text="⤵️ _Updated below_",
                reply_markup={"inline_keyboard": []},
            )
        except Exception as exc:
            logger.warning("Could not retire superseded inventory card msg=%s: %s", old_mid, exc)

    kb = build_inventory_load_keyboard(synced)
    if kb is None and synced.get("choices"):
        from app.services.telegram_sweeper import build_goal_keyboard

        kb = build_goal_keyboard(synced)
    elif synced["status"] == "gathering_info" and synced.get("missing_slots") == ["freight_payment_account_code"]:
        from app.services.telegram_sweeper import build_goal_keyboard

        kb = build_goal_keyboard(synced)

    sent = await telegram_api.send_message(
        chat_id=chat_id,
        text=synced["prompt"],
        reply_markup=kb,
        reply_to_message_id=latest_message_id,
    )
    new_mid = (sent.get("result") or {}).get("message_id")
    if new_mid:
        sb.table("agent_goals").update({"telegram_bot_msg_id": new_mid}).eq("id", gid).execute()
    return True
