"""Zero-Friction Multi-Site Expense Split Parsing, Resolution & Confirm-Card Formatting."""

from __future__ import annotations

import json
from typing import Any, Callable

from app.services.goal_primitives import format_inr

SITE_SPLITS_TOOL_PROP: dict[str, Any] = {
    "type": "array",
    "description": "Optional multi-site split when expense/bill explicitly covers 2+ customer orders (or partial overhead). Omit completely if no site is mentioned.",
    "items": {
        "type": "object",
        "properties": {
            "project_id": {"type": "string"},
            "customer_name": {"type": "string"},
            "amount_inr": {"type": "number"},
            "split_equally": {"type": "boolean"},
            "notes": {"type": "string"},
        },
    },
}


def parse_site_splits_slot(slots: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse structured `site_splits_json` (or `site_splits`) into normalized split line dicts."""
    raw = slots.get("site_splits")
    if not isinstance(raw, list):
        raw_str = slots.get("site_splits_json")
        if not raw_str:
            return []
        try:
            raw = json.loads(str(raw_str))
        except (TypeError, ValueError):
            return []
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        amt_raw = entry.get("amount_inr")
        try:
            amt = round(float(amt_raw), 2) if amt_raw not in (None, "") else None
        except (TypeError, ValueError):
            amt = None
        out.append(
            {
                "project_id": str(entry.get("project_id") or "").strip() or None,
                "customer_name": str(entry.get("customer_name") or "").strip() or None,
                "amount_inr": amt if (amt is not None and amt > 0) else None,
                "split_equally": bool(entry.get("split_equally")),
                "cost_bucket": str(entry.get("cost_bucket") or "").strip().lower() or None,
                "notes": str(entry.get("notes") or "").strip()[:240] or None,
            }
        )
    return out


def resolve_site_splits_slot(
    sb: Any,
    slots: dict[str, Any],
    resolve_project_fn: Callable[[Any, str | None], str | None],
) -> None:
    """Resolve hints/names to project UUIDs, divide equal splits, and sync single-project slot."""
    if str(slots.get("operation_kind") or "") not in ("expense", "supplier_draft_bill"):
        return
    splits = parse_site_splits_slot(slots)
    if not splits:
        return

    resolved: list[dict[str, Any]] = []
    for sp in splits:
        pid = sp.get("project_id")
        hint = pid or sp.get("customer_name")
        if pid and sb is not None:
            exists = (
                sb.table("projects").select("id").eq("id", pid).limit(1).execute().data
                if len(pid) >= 16 or not hasattr(sb, "store")
                else [r for r in (sb.store.get("projects") or []) if str(r.get("id")) == pid]
            )
            if not exists:
                pid = resolve_project_fn(sb, pid)
        elif not pid and hint:
            pid = resolve_project_fn(sb, hint)
        if not pid:
            continue
        resolved.append({**sp, "project_id": str(pid)})

    if not resolved:
        return

    total_amt = round(float(slots.get("amount_inr") or 0), 2)
    wants_equal = any(sp.get("split_equally") for sp in resolved) or all(
        sp.get("amount_inr") is None for sp in resolved
    )
    if wants_equal and total_amt > 0:
        n = len(resolved)
        base_share = round(total_amt / n, 2)
        running = 0.0
        for idx, sp in enumerate(resolved):
            if idx == n - 1:
                sp["amount_inr"] = round(max(total_amt - running, 0.0), 2)
            else:
                sp["amount_inr"] = base_share
                running = round(running + base_share, 2)
    else:
        resolved = [sp for sp in resolved if float(sp.get("amount_inr") or 0) > 0]
        if not resolved:
            return
        if total_amt > 0:
            sum_amt = round(sum(float(sp["amount_inr"]) for sp in resolved), 2)
            if sum_amt > total_amt + 0.01:
                return
        elif total_amt <= 0:
            slots["amount_inr"] = round(sum(float(sp["amount_inr"]) for sp in resolved), 2)

    slots["site_splits_json"] = json.dumps(resolved, ensure_ascii=False)
    slots["site_splits"] = resolved
    if len(resolved) == 1 and abs(float(resolved[0]["amount_inr"]) - float(slots.get("amount_inr") or 0)) <= 0.01:
        slots["project_id"] = resolved[0]["project_id"]
    elif len(resolved) >= 2:
        slots["project_id"] = None


def format_site_splits_confirm_block(sb: Any, slots: dict[str, Any]) -> str:
    """Format multi-site split breakdown lines for Telegram / Web Confirm cards."""
    splits = parse_site_splits_slot(slots)
    if not splits:
        return ""
    pids = list({str(sp["project_id"]) for sp in splits if sp.get("project_id")})
    prj_map: dict[str, dict[str, Any]] = {}
    if sb is not None and pids:
        try:
            rows = (
                sb.table("projects")
                .select("id,project_code,customer_name")
                .in_("id", pids)
                .execute()
                .data
                or []
            )
            prj_map = {str(r["id"]): r for r in rows if r.get("id")}
        except Exception:
            prj_map = {}

    lines: list[str] = []
    split_sum = 0.0
    for sp in splits:
        pid = str(sp.get("project_id") or "")
        amt = float(sp.get("amount_inr") or 0)
        if not pid or amt <= 0:
            continue
        pr = prj_map.get(pid) or {}
        lbl = (
            f"#{pr['project_code']} — {pr['customer_name']}"
            if pr.get("project_code")
            else (sp.get("customer_name") or pid[:8])
        )
        lines.append(f"  ↳ *{lbl}*: *{format_inr(amt)}*")
        split_sum = round(split_sum + amt, 2)

    if not lines:
        return ""
    total_amt = round(float(slots.get("amount_inr") or 0), 2)
    remainder = round(total_amt - split_sum, 2)
    if remainder > 0.01:
        lines.append(f"  ↳ _Workshop Overhead_: *{format_inr(remainder)}*")
    return "\n• Split:\n" + "\n".join(lines)
