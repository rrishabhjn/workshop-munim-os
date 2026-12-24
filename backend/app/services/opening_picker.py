"""Telegram pre-confirm line picker and deterministic reply shortcuts for Opening Inventory."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.services import inventory_ai, telegram_api

logger = logging.getLogger(__name__)

PAGE_SIZE = 15
OPENING_PICKER_CALLBACKS = frozenset({"ag_opick", "ag_otog", "ag_oall", "ag_onone", "ag_oback"})

_REJECT_TOKENS_RE = re.compile(
    r"(?:\b(?:qty|quantity|pcs|pc|piece|pieces|sheet|sheets|kg|kgs|ltr|ltrs|liter|liters|box|boxes|"
    r"rate|rs|inr|price|amount|total|change|make|set|update|edit|instead|replace|rename|to|se|"
    r"for|of|with|per|unit|units)\b|₹|\.)",
    re.IGNORECASE,
)
_ALL_CMD_RE = re.compile(r"^(?:all|select\s+all|keep\s+all|include\s+all|sab|sabhi)$", re.IGNORECASE)
_CMD_PREFIX_RE = re.compile(
    r"^(?P<verb>"
    r"only|keep(?:\s+only)?|include(?:\s+only)?|sirf|bas|"
    r"skip|drop|remove|exclude|without|except|no|hatado|hata\s+do|nikal\s+do|nikaldo|mat\s+dalo|chhod\s+do|"
    r"add\s+back|include\s+back|restore|wapas\s+dalo"
    r")\s+(?P<rest>.+)$",
    re.IGNORECASE,
)
_CONNECTOR_WORDS_RE = re.compile(r"\b(?:and|aur)\b", re.IGNORECASE)
_RANGE_OR_NUM_RE = re.compile(r"(?<!\d)(\d{1,4})(?:\s*[-–]\s*(\d{1,4}))?(?!\d)")


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def is_opening_load_slots(slots: dict[str, Any] | None) -> bool:
    """Return True if collected_slots represent an opening_balance inventory_load."""
    if not isinstance(slots, dict):
        return False
    return (
        str(slots.get("operation_kind") or "") == "inventory_load"
        and str(slots.get("settlement_mode") or "").strip().lower() == "opening_balance"
    )


def parse_opening_lines(
    slots: dict[str, Any] | None, *, selected_only: bool = False
) -> list[dict[str, Any]]:
    """Parse inventory_lines_json from goal slots, optionally keeping only included lines."""
    if not isinstance(slots, dict):
        return []
    raw = slots.get("inventory_lines_json")
    if not raw:
        return []
    try:
        loaded = json.loads(str(raw)) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    if not isinstance(loaded, list):
        return []
    lines = [dict(x) for x in loaded if isinstance(x, dict)]
    if selected_only:
        return [ln for ln in lines if not ln.get("excluded")]
    return lines


def compute_line_total(ln: dict[str, Any]) -> float:
    """Return exact line total ₹ preserving explicit total_inr when present."""
    if ln.get("total_inr") is not None:
        return float(ln["total_inr"])
    return float(ln.get("quantity") or 0) * float(ln.get("unit_rate_inr") or 0)


def _default_confirm_keyboard(gid: str) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "✅ Confirm", "callback_data": f"ag_confirm:{gid}"},
                {"text": "📥 Clerk Later", "callback_data": f"ag_park:{gid}"},
                {"text": "❌ Discard", "callback_data": f"ag_discard:{gid}"},
            ]
        ]
    }


def build_opening_confirm_keyboard(
    goal_out: dict[str, Any], *, picker_mode: bool = False, page: int = 0
) -> dict[str, Any] | None:
    """Build compact Confirm + Pick Lines keyboard (or 5-per-row paginated picker) for >=2 opening lines."""
    status = goal_out.get("status")
    if status not in ("awaiting_confirmation", "transient_retry_pending"):
        return None
    slots = goal_out.get("collected_slots") or {}
    if not is_opening_load_slots(slots):
        return None
    all_lines = parse_opening_lines(slots, selected_only=False)
    total = len(all_lines)
    if total < 2:
        return None

    gid = str(goal_out.get("goal_id") or goal_out.get("id") or "")
    sel = sum(1 for ln in all_lines if not ln.get("excluded"))
    confirm_lbl = f"✅ Confirm ({sel}/{total})" if sel < total else f"✅ Confirm ({total})"
    confirm_btn = {"text": confirm_lbl, "callback_data": f"ag_confirm:{gid}"}

    if not picker_mode:
        return {
            "inline_keyboard": [
                [
                    confirm_btn,
                    {"text": "☑️ Pick Lines", "callback_data": f"ag_opick:{gid}:0"},
                ],
                [
                    {"text": "📥 Clerk Later", "callback_data": f"ag_park:{gid}"},
                    {"text": "❌ Discard", "callback_data": f"ag_discard:{gid}"},
                ],
            ]
        }

    max_page = max((total - 1) // PAGE_SIZE, 0)
    clamped_page = max(0, min(_safe_int(page, 0), max_page))
    start = clamped_page * PAGE_SIZE
    end = min(start + PAGE_SIZE, total)

    rows: list[list[dict[str, str]]] = []
    grid_btns = [
        {
            "text": f"{'✅' if not all_lines[idx].get('excluded') else '⬜'} {idx + 1}",
            "callback_data": f"ag_otog:{gid}:{idx}:{clamped_page}",
        }
        for idx in range(start, end)
    ]
    for i in range(0, len(grid_btns), 5):
        rows.append(grid_btns[i : i + 5])

    if total > PAGE_SIZE:
        nav_row: list[dict[str, str]] = []
        if clamped_page > 0:
            p_start = (clamped_page - 1) * PAGE_SIZE + 1
            p_end = clamped_page * PAGE_SIZE
            nav_row.append(
                {
                    "text": f"◀️ {p_start}-{p_end}",
                    "callback_data": f"ag_opick:{gid}:{clamped_page - 1}",
                }
            )
        if clamped_page < max_page:
            n_start = (clamped_page + 1) * PAGE_SIZE + 1
            n_end = min((clamped_page + 2) * PAGE_SIZE, total)
            nav_row.append(
                {
                    "text": f"{n_start}-{n_end} ▶️",
                    "callback_data": f"ag_opick:{gid}:{clamped_page + 1}",
                }
            )
        if nav_row:
            rows.append(nav_row)

    util_row: list[dict[str, str]] = []
    if sel > 0:
        util_row.append({"text": "⬜ Clear All", "callback_data": f"ag_onone:{gid}:{clamped_page}"})
    if sel < total:
        util_row.append({"text": "☑️ Select All", "callback_data": f"ag_oall:{gid}:{clamped_page}"})
    util_row.append({"text": "↩️ Done", "callback_data": f"ag_oback:{gid}"})
    rows.append(util_row)

    rows.append(
        [
            confirm_btn,
            {"text": "❌ Discard", "callback_data": f"ag_discard:{gid}"},
        ]
    )
    return {"inline_keyboard": rows}


def validate_opening_selection_before_confirm(sb: Any, goal_id: str) -> str | None:
    """Block Confirm when an opening_balance card has all lines excluded."""
    if not goal_id:
        return None
    rows = sb.table("agent_goals").select("collected_slots").eq("id", goal_id).limit(1).execute().data or []
    if not rows:
        return None
    slots = rows[0].get("collected_slots") or {}
    if not is_opening_load_slots(slots):
        return None
    all_lines = parse_opening_lines(slots, selected_only=False)
    sel_lines = parse_opening_lines(slots, selected_only=True)
    if len(all_lines) > 0 and len(sel_lines) == 0:
        return "Select at least 1 line first (or tap Discard)."
    return None


def _sync_goal_opening_lines(
    sb: Any,
    goal_row: dict[str, Any],
    lines: list[dict[str, Any]],
) -> tuple[dict[str, Any], str] | None:
    """Persist updated line exclusions, refresh duplicate warning, steps & confirmation card text."""
    gid = str(goal_row["id"])
    slots = dict(goal_row.get("collected_slots") or {})
    slots["inventory_lines_json"] = json.dumps(lines, ensure_ascii=False)
    if (
        slots.get("bill_split_pct") is not None
        or slots.get("cash_addon_inr")
        or slots.get("external_freight_inr")
    ):
        from app.services import inventory_pricing

        recalc_lines, p_sum = inventory_pricing.recalculate_inventory_lines(
            lines,
            bill_split_pct=slots.get("bill_split_pct"),
            cash_addon_inr=slots.get("cash_addon_inr"),
            external_freight_inr=slots.get("external_freight_inr"),
        )
        slots["inventory_lines_json"] = json.dumps(recalc_lines, ensure_ascii=False)
        slots["pricing_summary"] = p_sum
    inventory_ai.enforce_opening_inventory_guard(
        sb, slots, domain_scope=goal_row.get("domain_scope") or "inventory_opening"
    )
    prompt_text = inventory_ai.format_inventory_confirmation_summary(sb, "inventory_load", slots)

    steps = [dict(s) for s in (goal_row.get("steps") or []) if isinstance(s, dict)]
    if steps and steps[0].get("operation") == "inventory_load":
        steps[0]["payload"] = slots
        if "slots" in steps[0]:
            steps[0]["slots"] = slots

    updated = (
        sb.table("agent_goals")
        .update(
            {
                "collected_slots": slots,
                "pending_prompt": prompt_text,
                "steps": steps,
            }
        )
        .eq("id", gid)
        .in_("status", ["awaiting_confirmation", "gathering_info"])
        .execute()
        .data
        or []
    )
    if not updated:
        return None
    return slots, prompt_text


async def handle_opening_picker_callback(
    sb: Any,
    *,
    cmd: str,
    parts: list[str],
    chat_id: int,
    message_id: int,
    cq_id: str,
    already_answered: bool = False,
) -> dict[str, Any]:
    """Handle ag_opick / ag_otog / ag_oall / ag_onone / ag_oback inline callbacks in-place."""
    goal_id = parts[1] if len(parts) > 1 else ""
    rows = sb.table("agent_goals").select("*").eq("id", goal_id).limit(1).execute().data or []
    if not rows or rows[0].get("status") not in ("awaiting_confirmation", "transient_retry_pending"):
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, "This card is no longer active.")
        return {"ok": False}

    goal_row = rows[0]
    slots = dict(goal_row.get("collected_slots") or {})
    lines = parse_opening_lines(slots, selected_only=False)
    if not is_opening_load_slots(slots) or not lines:
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, "No lines found.")
        return {"ok": False}

    picker_mode = True
    page = 0
    if cmd == "ag_opick":
        page = _safe_int(parts[2] if len(parts) > 2 else 0, 0)
    elif cmd == "ag_otog":
        idx = _safe_int(parts[2] if len(parts) > 2 else -1, -1)
        page = _safe_int(parts[3] if len(parts) > 3 else 0, 0)
        if 0 <= idx < len(lines):
            if lines[idx].get("excluded"):
                lines[idx].pop("excluded", None)
            else:
                lines[idx]["excluded"] = True
    elif cmd == "ag_onone":
        page = _safe_int(parts[2] if len(parts) > 2 else 0, 0)
        for ln in lines:
            ln["excluded"] = True
    elif cmd == "ag_oall":
        page = _safe_int(parts[2] if len(parts) > 2 else 0, 0)
        for ln in lines:
            ln.pop("excluded", None)
    elif cmd == "ag_oback":
        picker_mode = False

    synced = _sync_goal_opening_lines(sb, goal_row, lines)
    if synced is None:
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, "This card is no longer active.")
        return {"ok": False}
    updated_slots, prompt_text = synced
    goal_payload = {"goal_id": goal_id, "status": goal_row.get("status"), "collected_slots": updated_slots}
    if not picker_mode:
        from app.services import inventory_split_picker

        kb = (
            inventory_split_picker.build_inventory_load_keyboard(goal_payload)
            or build_opening_confirm_keyboard(goal_payload, picker_mode=False, page=page)
            or _default_confirm_keyboard(goal_id)
        )
    else:
        kb = build_opening_confirm_keyboard(
            goal_payload,
            picker_mode=True,
            page=page,
        ) or _default_confirm_keyboard(goal_id)

    await telegram_api.edit_message_text(
        chat_id=chat_id,
        message_id=message_id,
        text=prompt_text,
        reply_markup=kb,
    )
    if not already_answered:
        sel = sum(1 for ln in lines if not ln.get("excluded"))
        await telegram_api.answer_callback_query(cq_id, f"{sel}/{len(lines)} selected")
    return {"ok": True}


def parse_opening_line_selection_command(
    text: str, total_lines: int
) -> tuple[str, set[int]] | None:
    """Parse deterministic line-selection commands ('only 2, 5', 'skip 3-6', 'all') cleanly."""
    clean = str(text or "").strip()
    if not clean or total_lines < 1:
        return None
    if _REJECT_TOKENS_RE.search(clean):
        return None
    if _ALL_CMD_RE.match(clean):
        return ("all", set(range(1, total_lines + 1)))

    m = _CMD_PREFIX_RE.match(clean)
    if not m:
        return None

    verb_raw = re.sub(r"\s+", " ", m.group("verb").strip().lower())
    rest = m.group("rest").strip()

    if verb_raw in ("only", "keep", "keep only", "include", "include only", "sirf", "bas"):
        action = "only"
    elif verb_raw in ("add back", "include back", "restore", "wapas dalo"):
        action = "include_add"
    else:
        action = "skip"

    leftover = _RANGE_OR_NUM_RE.sub(" ", rest)
    leftover = _CONNECTOR_WORDS_RE.sub(" ", leftover)
    leftover = re.sub(r"[,&#\s]+", "", leftover)
    if leftover:
        return None

    nums: set[int] = set()
    bad_nums: set[int] = set()
    for match in _RANGE_OR_NUM_RE.finditer(rest):
        a = int(match.group(1))
        b_raw = match.group(2)
        if b_raw is None:
            if 1 <= a <= total_lines:
                nums.add(a)
            else:
                bad_nums.add(a)
        else:
            b = int(b_raw)
            if a > b:
                return None
            if a < 1:
                bad_nums.add(a)
            if b > total_lines:
                bad_nums.add(b)
            if a >= 1 and b <= total_lines:
                nums.update(range(a, b + 1))

    if bad_nums:
        return ("out_of_range", bad_nums)
    if not nums:
        return None
    return (action, nums)


async def try_handle_opening_reply_shortcut(
    sb: Any,
    *,
    chat_id: int,
    text: str,
    reply_to_message_id: int | None,
    latest_message_id: int | None,
    open_goals: list[dict[str, Any]],
) -> bool:
    """Apply instant reply shortcut ('only 1, 3' / 'skip 2') on an open opening_balance card."""
    if not str(text or "").strip():
        return False

    target_row: dict[str, Any] | None = None
    reply_mid = _safe_int(reply_to_message_id, 0)
    awaiting = [g for g in open_goals if g.get("status") == "awaiting_confirmation"]

    if reply_mid:
        for g in awaiting:
            if _safe_int(g.get("telegram_bot_msg_id"), 0) == reply_mid:
                target_row = g
                break
    if target_row is None:
        inv_loads = [g for g in awaiting if g.get("goal_type") == "inventory_load"]
        if len(inv_loads) == 1:
            target_row = inv_loads[0]

    if not target_row or not target_row.get("id"):
        return False

    full_rows = (
        sb.table("agent_goals")
        .select("*")
        .eq("id", target_row["id"])
        .limit(1)
        .execute()
        .data
        or []
    )
    if not full_rows:
        return False
    goal_full = full_rows[0]
    if goal_full.get("status") != "awaiting_confirmation":
        return False
    slots = dict(goal_full.get("collected_slots") or {})
    if not is_opening_load_slots(slots):
        return False
    lines = parse_opening_lines(slots, selected_only=False)
    if len(lines) < 2:
        return False

    parsed = parse_opening_line_selection_command(text, len(lines))
    if parsed is None:
        return False

    action, nums = parsed
    if action == "out_of_range":
        await telegram_api.send_message(
            chat_id=chat_id,
            text=f"⚠️ Valid line numbers are 1–{len(lines)}.",
            reply_to_message_id=latest_message_id,
        )
        return True

    for idx, ln in enumerate(lines):
        line_no = idx + 1
        if action == "only":
            if line_no in nums:
                ln.pop("excluded", None)
            else:
                ln["excluded"] = True
        elif action == "skip":
            if line_no in nums:
                ln["excluded"] = True
        elif action == "include_add":
            if line_no in nums:
                ln.pop("excluded", None)
        elif action == "all":
            ln.pop("excluded", None)

    updated_slots, prompt_text = _sync_goal_opening_lines(sb, goal_full, lines)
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
            logger.warning("Could not retire superseded Telegram card msg=%s: %s", old_mid, exc)

    from app.services import inventory_split_picker

    goal_payload = {"goal_id": gid, "status": "awaiting_confirmation", "collected_slots": updated_slots}
    kb = (
        inventory_split_picker.build_inventory_load_keyboard(goal_payload)
        or build_opening_confirm_keyboard(goal_payload)
        or _default_confirm_keyboard(gid)
    )
    sent = await telegram_api.send_message(
        chat_id=chat_id,
        text=prompt_text,
        reply_markup=kb,
        reply_to_message_id=latest_message_id,
    )
    new_mid = (sent.get("result") or {}).get("message_id")
    if new_mid:
        sb.table("agent_goals").update({"telegram_bot_msg_id": new_mid}).eq("id", gid).execute()
    return True
