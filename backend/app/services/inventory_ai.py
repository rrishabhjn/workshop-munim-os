"""Lean 2-Tool Inventory AI handlers, slot resolvers, Zoho-safety boundaries & undo hooks."""

from __future__ import annotations

import json
import re
from typing import Any

from app.services import inventory_pricing, step_executors
from app.services.goal_primitives import format_inr, make_zoho_reference_number

INVENTORY_SPLIT_RESOLVE_PROPS: dict[str, Any] = {
    "bill_split_pct": {"type": "integer", "description": "Bill % of pre-GST split (e.g. 50 for 50/50, 60 for 60% bill / 40% cash, 100 for full bill)"},
    "cash_addon_inr": {"type": "number", "description": "Exact cash amount ₹ paid on top of bill instead of % ratio"},
    "external_freight_inr": {"type": "number", "description": "External tempo/freight (bhada) ₹ paid outside the invoice"},
    "freight_mode": {"type": "string", "enum": ["paid_now", "already_logged", "opening_only"]},
    "freight_payment_account_code": {"type": "string", "description": "Payment account code for external freight (e.g. 'cash_galla', 'float_rohit', 'axis')"},
    "freight_checked": {"type": "boolean", "description": "True when user explicitly stated whether external freight applies"},
}

INVENTORY_READ_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "search_inventory",
        "description": (
            "Search Workshop Stock SKUs (on-hand qty, avg rate ₹, low-stock alerts), "
            "consolidated To-Buy demand across active orders, and Rate Pending gate receipts."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Material name or Hinglish alias (empty to list top SKUs)"},
                "low_stock_only": {"type": "boolean"},
                "include_to_buy": {"type": "boolean"},
                "include_rate_pending": {"type": "boolean"},
            },
        },
    }
]

INVENTORY_ACTION_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "stage_inventory_action",
        "description": (
            "Default tool for ALL itemized material/product supplier bills (photos/PDFs/text) and Workshop Inventory operations: "
            "1) 'load' (loads Workshop Stock or direct Customer Order lines AND registers the Zoho Open AP Bill ['vendor_udhaar'] "
            "or Zoho Expense ['paid_now'] in one step; also supports 'manual' and 'rate_pending' for unpriced challans); "
            "2) 'attribute' (CUJ 1 pull workshop stock onto a Customer Order, furniture item optional); "
            "3) 'count_adjust' (set actual physical count on hand and write off shrinkage/variance)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action_kind": {"type": "string", "enum": ["load", "attribute", "count_adjust"]},
                "settlement_mode": {"type": "string", "enum": ["paid_now", "vendor_udhaar", "manual", "opening_balance", "rate_pending"]},
                "payment_account_code": {"type": "string", "description": "Account code for paid_now loads (e.g. 'axis', 'cash_galla', 'float_ansh')"},
                "party_name": {"type": "string", "description": "Supplier/vendor name for loads"},
                "phone": {"type": "string", "description": "Supplier phone from bill header if present"},
                "gstin": {"type": "string", "description": "Supplier GSTIN from bill header if present"},
                "invoice_no": {"type": "string"},
                "txn_date": {"type": "string", "description": "YYYY-MM-DD"},
                "inventory_item_id": {"type": "string", "description": "SKU UUID or name for attribute/count_adjust"},
                "material_name": {"type": "string", "description": "Material/SKU name if inventory_item_id not known"},
                "project_id": {"type": "string", "description": "Customer order UUID/code/name for attribute"},
                "item_name": {"type": "string", "description": "Optional furniture item name ('Kitchen', 'Master Bed')"},
                "matched_item_material_id": {"type": "string", "description": "Open item_materials UUID being fulfilled if matched"},
                "quantity": {"type": "number", "description": "Quantity pulled for attribute"},
                "actual_qty": {"type": "number", "description": "Physical shop count for count_adjust"},
                "lines": {
                    "type": "array",
                    "description": "Line items for action_kind='load' (mixed stock and/or direct customer lines)",
                    "items": {
                        "type": "object",
                        "properties": {
                            "destination": {"type": "string", "enum": ["stock", "order"]},
                            "material_name": {"type": "string"},
                            "inventory_item_id": {"type": "string"},
                            "quantity": {"type": "number"},
                            "unit": {"type": "string"},
                            "unit_rate_inr": {"type": "number"},
                            "taxable_amount_inr": {"type": "number", "description": "Pre-GST line taxable amount ₹ from invoice"},
                            "gst_amount_inr": {"type": "number", "description": "Line GST ₹ (CGST+SGST or IGST) from invoice"},
                            "total_inr": {"type": "number"},
                            "project_id": {"type": "string"},
                            "item_name": {"type": "string"},
                            "matched_item_material_id": {"type": "string"},
                        },
                        "required": ["material_name", "quantity"],
                    },
                },
                **INVENTORY_SPLIT_RESOLVE_PROPS,
                "notes": {"type": "string"},
                "clarification_question": {"type": "string"},
                "allow_missing_clarification": {"type": "boolean"},
            },
            "required": ["action_kind"],
        },
    }
]

INVENTORY_OPS = frozenset({"inventory_load", "inventory_attribution", "inventory_count_adjust"})

OPENING_INVENTORY_CUE_RE = re.compile(
    r"(?:\b(?:opening\s+(?:stock|inventory|balance)|inventory\s+only|stock\s+only|"
    r"only\s+inventory|only\s+stock|without\s+(?:vendor|payment|vendors|payments)|"
    r"no\s+(?:vendor|payment|vendors|payments)|bina\s+(?:payment|vendor)|"
    r"sirf\s+inventory|sirf\s+stock)\b)",
    re.IGNORECASE,
)

_OPENING_DISALLOWED_TOOLS = frozenset({
    "stage_financial_entry",
    "stage_site_labor_allocation",
    "stage_new_order",
    "upsert_order_items",
    "move_order_or_material_stage",
    "upsert_item_materials",
    "amend_recent_financial_entry",
})


def partition_opening_media_batches(
    media_files: list[tuple[bytes, str]],
) -> list[list[tuple[bytes, str]]]:
    """Split multi-PDF bursts into one batch per PDF while keeping multi-page photos together."""
    if not media_files:
        return []
    pdfs = [(b, m) for b, m in media_files if m == "application/pdf"]
    imgs = [(b, m) for b, m in media_files if m != "application/pdf"]
    batches: list[list[tuple[bytes, str]]] = [[p] for p in pdfs]
    if imgs:
        batches.append(imgs)
    return batches


def guard_opening_action_tool_call(
    name: str,
    arguments: dict[str, Any],
    *,
    domain_scope: str | None = None,
    user_text: str | None = None,
    heard_transcript: str | None = None,
) -> str | None:
    """Enforce stock-only Opening Balance rules on incoming tool calls before drafting."""
    is_opening_channel = domain_scope == "inventory_opening"
    if is_opening_channel and name in _OPENING_DISALLOWED_TOOLS:
        return json.dumps(
            {
                "ok": False,
                "staged": False,
                "error": (
                    "This Opening Inventory channel only updates Workshop Stock (no vendor bills, payments, or customer orders). "
                    "Call stage_inventory_action(action_kind='load', settlement_mode='opening_balance') instead."
                ),
            },
            ensure_ascii=False,
        )

    cue_blob = f"{user_text or ''} {heard_transcript or ''}"
    has_explicit_cue = bool(OPENING_INVENTORY_CUE_RE.search(cue_blob))
    is_opening_tool = is_opening_channel or (
        name == "stage_inventory_action"
        and (
            str(arguments.get("settlement_mode") or "").strip().lower() == "opening_balance"
            or has_explicit_cue
        )
    )
    if not is_opening_tool:
        return None

    if name == "stage_inventory_action":
        kind = str(arguments.get("action_kind") or "load").strip().lower()
        if is_opening_channel and kind == "attribute":
            return json.dumps(
                {
                    "ok": False,
                    "staged": False,
                    "error": "Customer order attribution is disabled in Opening Inventory; use action_kind='load' or 'count_adjust'.",
                },
                ensure_ascii=False,
            )
        arguments["settlement_mode"] = "opening_balance"
        arguments.pop("payment_account_code", None)
        arguments.pop("freight_payment_account_code", None)
        arguments.pop("project_id", None)
        arguments.pop("item_name", None)
        arguments.pop("matched_item_material_id", None)
        for ln in arguments.get("lines") or []:
            if isinstance(ln, dict):
                ln["destination"] = "stock"
                ln.pop("project_id", None)
                ln.pop("item_name", None)
                ln.pop("matched_item_material_id", None)
    elif name == "resolve_open_goal" and is_opening_channel:
        arguments["settlement_mode"] = "opening_balance"
        arguments.pop("payment_account_code", None)
        arguments.pop("freight_payment_account_code", None)
        arguments.pop("project_id", None)
        for ln in arguments.get("inventory_lines") or []:
            if isinstance(ln, dict):
                ln["destination"] = "stock"
                ln.pop("project_id", None)
                ln.pop("item_name", None)
                ln.pop("matched_item_material_id", None)
    return None


def enforce_opening_inventory_guard(
    sb: Any,
    slots: dict[str, Any],
    *,
    domain_scope: str | None = None,
    user_text: str | None = None,
    heard_transcript: str | None = None,
) -> None:
    """Lock slots to supplier-free, payment-free Opening Inventory mode and compute duplicate warning."""
    op = str(slots.get("operation_kind") or "")
    if op not in INVENTORY_OPS:
        return
    cue_blob = f"{user_text or ''} {heard_transcript or ''}"
    is_opening = (
        domain_scope == "inventory_opening"
        or str(slots.get("settlement_mode") or "").strip().lower() == "opening_balance"
        or bool(slots.get("opening_locked"))
        or (op == "inventory_load" and bool(OPENING_INVENTORY_CUE_RE.search(cue_blob)))
    )
    if not is_opening:
        return

    if op == "inventory_count_adjust":
        slots["settlement_mode"] = "opening_balance"
        slots["opening_locked"] = True
        return
    if op != "inventory_load":
        return

    slots["settlement_mode"] = "opening_balance"
    slots["opening_locked"] = True
    slots["is_new_payee"] = False
    for k in (
        "payment_account_code",
        "payment_account_id",
        "freight_payment_account_code",
        "freight_payment_account_id",
        "vendor_id",
        "zoho_contact_id",
        "person_id",
        "project_id",
        "item_id",
        "item_name",
        "matched_item_material_id",
    ):
        slots.pop(k, None)

    lines = _parse_lines(slots)
    if lines:
        cleaned_lines = [
            {k: v for k, v in ln.items() if k not in ("project_id", "item_id", "item_name", "matched_item_material_id")}
            | {"destination": "stock"}
            for ln in lines
        ]
        for ln_clean in cleaned_lines:
            if not ln_clean.get("excluded"):
                ln_clean.pop("excluded", None)
        slots["inventory_lines_json"] = json.dumps(cleaned_lines, ensure_ascii=False)
        lines = cleaned_lines
    if slots.get("external_freight_inr") and float(slots.get("external_freight_inr") or 0) > 0:
        slots["freight_mode"] = "opening_only"

    selected_for_tot = [ln for ln in lines if not ln.get("excluded")] or lines
    tot = round(
        sum(
            float(ln["total_inr"])
            if ln.get("total_inr") is not None
            else float(ln.get("quantity") or 0) * float(ln.get("unit_rate_inr") or 0)
            for ln in selected_for_tot
        ),
        2,
    )
    inv_no = slots.get("invoice_no")
    if inv_no and sb is not None:
        dup = step_executors.check_duplicate_opening_invoice(
            sb,
            invoice_no=str(inv_no),
            supplier_name=slots.get("party_name"),
            total_inr=tot,
        )
        if dup:
            slots["duplicate_warning"] = dup
        else:
            slots.pop("duplicate_warning", None)
    else:
        slots.pop("duplicate_warning", None)


def execute_inventory_read_tool(sb: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    data = step_executors.get_inventory_overview_data(sb)
    q = str(arguments.get("query") or "").strip().lower()
    items = data["items"]
    if q:
        items = [
            it
            for it in items
            if q in " ".join([it.get("name") or "", it.get("category_label") or "", *(it.get("aliases") or [])]).lower()
        ]
    if arguments.get("low_stock_only"):
        items = [it for it in items if it.get("is_low_stock")]

    out: dict[str, Any] = {"kpis": data["kpis"], "stock_items": items[:25]}
    if arguments.get("include_to_buy"):
        tb = data["to_buy"]
        if q:
            tb = [r for r in tb if q in str(r.get("material_name") or "").lower()]
        out["to_buy"] = tb[:20]
    if arguments.get("include_rate_pending"):
        out["rate_pending_movements"] = [
            m for m in data["movements"] if m.get("zoho_sync_status") == "rate_pending" and not m.get("is_undone")
        ][:15]
    return out


def build_inventory_candidates_from_tool(args: dict[str, Any]) -> list[dict[str, Any]]:
    kind = str(args.get("action_kind") or "load").strip().lower()
    op_map = {
        "load": "inventory_load",
        "attribute": "inventory_attribution",
        "count_adjust": "inventory_count_adjust",
    }
    op = op_map.get(kind, "inventory_load")
    lines = args.get("lines") or []
    mat_lbl = str(args.get("material_name") or "").strip()
    if op == "inventory_load" and not lines and mat_lbl and args.get("quantity"):
        lines = [{
            "destination": "order" if args.get("project_id") else "stock",
            "material_name": mat_lbl,
            "quantity": args.get("quantity"),
            "unit": args.get("unit") or "pcs",
            "unit_rate_inr": args.get("unit_rate_inr"),
            "project_id": args.get("project_id"),
            "item_name": args.get("item_name"),
            "matched_item_material_id": args.get("matched_item_material_id"),
        }]
    summary = (
        f"Inventory Load ({len(lines)} line{'s' if len(lines) != 1 else ''})"
        if op == "inventory_load"
        else (f"Pull Stock: {mat_lbl or 'Item'}" if op == "inventory_attribution" else f"Count Adjust: {mat_lbl or 'Item'}")
    )
    return [{
        "operation_kind": op,
        "summary_title": summary,
        "settlement_mode": args.get("settlement_mode") or "manual",
        "payment_account_code": args.get("payment_account_code"),
        "party_name": args.get("party_name"),
        "phone": args.get("phone"),
        "gstin": args.get("gstin"),
        "invoice_no": args.get("invoice_no"),
        "txn_date": args.get("txn_date"),
        "inventory_item_id": args.get("inventory_item_id"),
        "full_name": mat_lbl or None,
        "project_id": args.get("project_id"),
        "item_name": args.get("item_name"),
        "matched_item_material_id": args.get("matched_item_material_id"),
        "quantity": args.get("quantity"),
        "actual_qty": args.get("actual_qty"),
        "inventory_lines_json": json.dumps(lines, ensure_ascii=False) if lines else None,
        "bill_split_pct": args.get("bill_split_pct"),
        "cash_addon_inr": args.get("cash_addon_inr"),
        "external_freight_inr": args.get("external_freight_inr"),
        "freight_mode": args.get("freight_mode"),
        "freight_payment_account_code": args.get("freight_payment_account_code"),
        "freight_checked": args.get("freight_checked"),
        "notes": args.get("notes"),
        "clarification_question": args.get("clarification_question"),
    }]


def resolve_inventory_slots(
    sb: Any,
    slots: dict[str, Any],
    resolve_project_fn: Any,
    *,
    user_text: str | None = None,
    heard_transcript: str | None = None,
) -> None:
    op = str(slots.get("operation_kind") or "")
    if op not in INVENTORY_OPS:
        return

    if op in ("inventory_attribution", "inventory_count_adjust"):
        sku_needle = slots.get("inventory_item_id") or slots.get("full_name") or slots.get("material_name")
        sku = step_executors.match_inventory_sku(sb, str(sku_needle or ""))
        if sku:
            slots["inventory_item_id"] = sku["id"]
            slots["full_name"] = sku["name"]
            slots.setdefault("unit", sku["unit"])
        else:
            slots.pop("inventory_item_id", None)

    if op in ("inventory_attribution", "inventory_load") and slots.get("project_id"):
        raw_pid = str(slots["project_id"])
        resolved_pid = resolve_project_fn(sb, raw_pid)
        if resolved_pid:
            slots["project_id"] = resolved_pid
        else:
            direct = sb.table("projects").select("id").eq("id", raw_pid).limit(1).execute().data
            if not direct:
                slots.pop("project_id", None)

    if op == "inventory_attribution" and slots.get("project_id") and slots.get("item_name") and not slots.get("item_id"):
        it_rows = (
            sb.table("project_items")
            .select("id")
            .eq("project_id", slots["project_id"])
            .ilike("item_name", str(slots["item_name"]).strip())
            .limit(1)
            .execute()
            .data
            or []
        )
        if it_rows:
            slots["item_id"] = it_rows[0]["id"]

    if slots.get("inventory_lines_json"):
        try:
            raw_lines = json.loads(str(slots["inventory_lines_json"]))
        except (TypeError, ValueError):
            raw_lines = []
        if isinstance(raw_lines, list):
            top_pid = slots.get("project_id") if op == "inventory_load" else None
            for ln in raw_lines:
                if not isinstance(ln, dict):
                    continue
                if top_pid and not ln.get("project_id"):
                    ln["destination"] = "order"
                    ln["project_id"] = top_pid
                if ln.get("destination") == "order" and ln.get("project_id"):
                    resolved_pid = resolve_project_fn(sb, str(ln["project_id"]))
                    if resolved_pid:
                        ln["project_id"] = resolved_pid
            slots["inventory_lines_json"] = json.dumps(raw_lines, ensure_ascii=False)

    enforce_opening_inventory_guard(sb, slots, user_text=user_text, heard_transcript=heard_transcript)
    if op == "inventory_load" and str(slots.get("settlement_mode") or "").lower() != "rate_pending":
        is_opening = str(slots.get("settlement_mode") or "").lower() == "opening_balance" or bool(slots.get("opening_locked"))
        cue_txt = " ".join(str(x).strip() for x in (user_text, heard_transcript) if x and str(x).strip())
        if cue_txt:
            sp_cue = inventory_pricing.parse_split_spec_from_text(cue_txt)
            if sp_cue:
                slots["bill_split_pct"] = sp_cue["bill_split_pct"]
                slots["cash_addon_inr"] = sp_cue.get("cash_addon_inr")
                slots["split_source"] = "user"
            fr_cue = inventory_pricing.parse_freight_reply_from_text(sb, cue_txt, is_opening=is_opening)
            if fr_cue:
                slots.update(fr_cue)
        if slots.get("bill_split_pct") is None and not slots.get("cash_addon_inr"):
            v_pct = inventory_pricing.lookup_vendor_default_split_pct(
                sb, vendor_id=slots.get("vendor_id"), vendor_name=slots.get("party_name")
            )
            if v_pct < 100:
                slots["bill_split_pct"] = v_pct
                slots["split_source"] = "vendor_default"
        has_split = bool(
            (slots.get("bill_split_pct") is not None and int(slots.get("bill_split_pct") or 100) < 100)
            or (slots.get("cash_addon_inr") and float(slots.get("cash_addon_inr") or 0) > 0)
        )
        if not is_opening and has_split and str(slots.get("settlement_mode") or "manual").lower() == "paid_now" and not slots.get("payment_account_id"):
            slots["settlement_mode"] = "vendor_udhaar"
        if not is_opening and slots.get("freight_payment_account_code") and not slots.get("freight_payment_account_id") and sb is not None:
            fcode = str(slots["freight_payment_account_code"]).strip().lower()
            acc_rows = sb.table("payment_accounts").select("id,code").eq("is_active", True).execute().data or []
            hit_acc = next((a for a in acc_rows if str(a.get("code") or "").strip().lower() == fcode), None)
            if hit_acc:
                slots["freight_payment_account_id"] = str(hit_acc["id"])
        lines_now = _parse_lines(slots)
        if lines_now:
            upd_lines, p_sum = inventory_pricing.recalculate_inventory_lines(
                lines_now,
                bill_split_pct=slots.get("bill_split_pct"),
                cash_addon_inr=slots.get("cash_addon_inr"),
                external_freight_inr=slots.get("external_freight_inr"),
            )
            slots["inventory_lines_json"] = json.dumps(upd_lines, ensure_ascii=False)
            slots["pricing_summary"] = p_sum
            if p_sum.get("has_external_freight") and not slots.get("freight_mode"):
                slots["freight_mode"] = "opening_only" if is_opening else "paid_now"
        if slots.get("external_freight_inr") is not None and float(slots.get("external_freight_inr") or 0) >= 0:
            slots["freight_checked"] = True


def backfill_inventory_freight_reply(
    sb: Any,
    slots: dict[str, Any],
    *,
    user_text: str | None,
    heard_transcript: str | None,
    prior_missing_slots: list[str] | None = None,
) -> None:
    """Parse short user reply ('800 cash', 'no freight', 'cash', 'already logged') onto an awaiting inventory_load goal."""
    if str(slots.get("operation_kind") or "") != "inventory_load":
        return
    is_opening = str(slots.get("settlement_mode") or "").lower() == "opening_balance" or bool(slots.get("opening_locked"))
    needs_account = prior_missing_slots == ["freight_payment_account_code"] or float(slots.get("external_freight_inr") or 0) > 0
    for raw_t in (user_text, heard_transcript):
        if not raw_t:
            continue
        parsed = inventory_pricing.parse_freight_reply_from_text(sb, raw_t, is_opening=is_opening, allow_bare_amount=True)
        if parsed:
            slots.update(parsed)
            return
        if needs_account:
            acc_parsed = inventory_pricing.parse_freight_account_reply_from_text(
                sb, raw_t, is_opening=is_opening, strict_short=False
            )
            if acc_parsed:
                slots.update(acc_parsed)
                return


def compute_inventory_missing_slots(op: str, slots: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    if op == "inventory_load":
        lines = _parse_lines(slots)
        if not lines:
            missing.append("inventory_lines_json")
        mode = str(slots.get("settlement_mode") or "manual").lower()
        if mode == "paid_now" and not slots.get("payment_account_id"):
            missing.append("payment_account_code")
        elif mode == "vendor_udhaar" and not slots.get("party_name"):
            missing.append("party_name")
        if mode != "rate_pending" and lines:
            if any(
                ln.get("unit_rate_inr") in (None, "")
                and ln.get("total_inr") in (None, "")
                and ln.get("taxable_amount_inr") in (None, "")
                and ln.get("raw_billed_landed_inr") in (None, "")
                for ln in lines
            ):
                missing.append("unit_rate_inr")
        is_opening = mode == "opening_balance" or bool(slots.get("opening_locked"))
        if not is_opening and mode in ("vendor_udhaar", "paid_now"):
            if not slots.get("freight_checked") and slots.get("external_freight_inr") is None:
                missing.append("external_freight")
            elif (
                float(slots.get("external_freight_inr") or 0) > 0
                and str(slots.get("freight_mode") or "paid_now").lower() == "paid_now"
                and not slots.get("freight_payment_account_id")
            ):
                missing.append("freight_payment_account_code")
    elif op == "inventory_attribution":
        if not slots.get("inventory_item_id"):
            missing.append("inventory_item_id")
        if not slots.get("project_id"):
            missing.append("project_id")
        if not slots.get("quantity") or float(slots.get("quantity") or 0) <= 0:
            missing.append("quantity")
    elif op == "inventory_count_adjust":
        if not slots.get("inventory_item_id"):
            missing.append("inventory_item_id")
        if slots.get("actual_qty") is None:
            missing.append("actual_qty")
    return missing


def is_inventory_auto_commit(op: str, slots: dict[str, Any]) -> bool:
    """Pure physical Rate Pending Gate-Ins auto-commit with Undo; all Zoho-touching moves require Confirm."""
    return op == "inventory_load" and str(slots.get("settlement_mode") or "").lower() == "rate_pending"


def _format_pricing_breakdown_lines(slots: dict[str, Any]) -> str:
    p_sum = slots.get("pricing_summary") or {}
    if not (p_sum.get("has_split") or p_sum.get("has_external_freight")):
        return ""
    bits: list[str] = []
    if p_sum.get("has_split"):
        src_note = " _(vendor default)_" if slots.get("split_source") == "vendor_default" else ""
        bits.append(f"• Split: *{p_sum.get('split_label')}*{src_note}")
        bits.append(
            f"• Invoice: {format_inr(float(p_sum.get('billed_total_inr') or 0))} + "
            f"Cash: {format_inr(float(p_sum.get('cash_addon_total_inr') or 0))} = "
            f"*{format_inr(float(p_sum.get('supplier_bill_total_inr') or 0))}*"
        )
    if p_sum.get("has_external_freight"):
        f_mode = str(slots.get("freight_mode") or "paid_now").lower()
        f_acc = str(slots.get("freight_payment_account_code") or "").upper()
        f_tag = (
            "Opening Stock only"
            if f_mode == "opening_only"
            else ("Already logged earlier → Reclass Journal" if f_mode == "already_logged" else f"Paid: `{f_acc or 'TBD'}`")
        )
        bits.append(f"• External Freight: *{format_inr(float(p_sum.get('external_freight_total_inr') or 0))}* ({f_tag})")
    return ("\n" + "\n".join(bits)) if bits else ""


def format_inventory_freight_prompt(sb: Any, slots: dict[str, Any]) -> str:
    """Compact pause prompt asking whether external freight (bhada) applies to the parsed invoice."""
    lines = _parse_lines(slots)
    p_sum = slots.get("pricing_summary") or {}
    sup_tot = float(p_sum.get("supplier_bill_total_inr") or sum(float(ln.get("total_inr") or 0) for ln in lines))
    vend = f" — *{slots['party_name']}*" if slots.get("party_name") else ""
    inv = f" (`{slots['invoice_no']}`)" if slots.get("invoice_no") else ""
    split_blk = _format_pricing_breakdown_lines(slots)
    is_opening = str(slots.get("settlement_mode") or "").lower() == "opening_balance" or bool(slots.get("opening_locked"))
    how_txt = (
        "Reply e.g. `800` ya `freight 1200` — ya tap below:"
        if is_opening
        else "Reply e.g. `800 cash`, `1200 Rohit wallet`, ya `800 already logged` — ya tap below:"
    )
    return (
        f"🚚 *External Freight (Bhada)?*{vend}{inv}\n"
        f"• Items parsed: *{len(lines)} line(s)* · Subtotal: *{format_inr(sup_tot)}*{split_blk}\n\n"
        f"Koi external tempo/freight (bhada) laga kya is invoice pe?\n_{how_txt}_"
    )


def format_inventory_confirmation_summary(sb: Any, op: str, slots: dict[str, Any]) -> str:
    if op == "inventory_load":
        raw_mode = str(slots.get("settlement_mode") or "manual").lower()
        is_opening = raw_mode == "opening_balance"
        mode = raw_mode.replace("_", " ").title()
        lines = _parse_lines(slots)
        if is_opening:
            has_excluded = any(ln.get("excluded") for ln in lines)
            selected_lines = [ln for ln in lines if not ln.get("excluded")]
            tot = sum(
                float(ln["total_inr"]) if ln.get("total_inr") is not None else float(ln.get("quantity") or 0) * float(ln.get("unit_rate_inr") or 0)
                for ln in selected_lines
            )
            bullet_lines: list[str] = []
            char_len = 0
            for idx, ln in enumerate(lines):
                rate_str = f" @ {format_inr(float(ln['unit_rate_inr']))}" if ln.get("unit_rate_inr") is not None else ""
                qty_val = ln.get("quantity")
                unit_val = ln.get("unit") or "pcs"
                if has_excluded:
                    if ln.get("excluded"):
                        row_txt = f"{idx + 1}. ⬜ _{ln.get('material_name')} — {qty_val} {unit_val}{rate_str} (skipped)_"
                    else:
                        row_txt = f"{idx + 1}. ✅ *{ln.get('material_name')}* — {qty_val} {unit_val}{rate_str}"
                else:
                    row_txt = f"{idx + 1}. *{ln.get('material_name')}* — {qty_val} {unit_val}{rate_str}"
                if bullet_lines and char_len + len(row_txt) > 3400:
                    bullet_lines.append(f"• _... +{len(lines) - idx} more line(s)_")
                    break
                bullet_lines.append(row_txt)
                char_len += len(row_txt) + 1

            dup = slots.get("duplicate_warning")
            dup_hdr = (
                f"⚠️ *POSSIBLE DUPLICATE INVOICE:* `{dup.get('invoice_no')}` "
                f"({dup.get('supplier_name') or 'Prior upload'}, {format_inr(float(dup.get('total_inr') or 0))}) "
                f"already exists in `{dup.get('source')}`!\n"
                if dup
                else ""
            )
            sup = f"\n• Supplier (ref only): *{slots['party_name']}*" if slots.get("party_name") else ""
            inv = f"\n• Invoice: `{slots['invoice_no']}`" if slots.get("invoice_no") else ""
            dt = f"\n• Bill Date: `{slots['txn_date']}`" if slots.get("txn_date") else ""
            sel_cnt = len(selected_lines)
            tot_lbl = f"Final Landed ({sel_cnt}/{len(lines)} selected)" if sel_cnt < len(lines) else "Final Landed"
            split_blk = _format_pricing_breakdown_lines(slots)
            hint = (
                '_(Tap Pick Lines or reply "only 1, 3" / "skip 2, 4" to filter · zero Zoho/vendor entries)_'
                if len(lines) >= 2
                else "_(Saves to Supabase Opening Pending only — zero Zoho/vendor/bank entries; edit qty later on /inventory)_"
            )
            return (
                f"{dup_hdr}🏗️ *Confirm Opening Inventory (Stock Only — No Payment / No Vendor)*\n"
                + "\n".join(bullet_lines)
                + f"{sup}{inv}{dt}{split_blk}\n• {tot_lbl}: *{format_inr(tot)}*\n"
                + hint
            )

        tot = sum(
            float(ln["total_inr"]) if ln.get("total_inr") is not None else float(ln.get("quantity") or 0) * float(ln.get("unit_rate_inr") or 0)
            for ln in lines
        )
        bullet_lines = []
        char_len = 0
        for idx, ln in enumerate(lines):
            dest_lbl = "Workshop Stock" if ln.get("destination", "stock") == "stock" else "Customer Order"
            rate_str = f" @ {format_inr(float(ln['unit_rate_inr']))}" if ln.get("unit_rate_inr") is not None else ""
            row_txt = f"• *{ln.get('material_name')}* — {ln.get('quantity')} {ln.get('unit') or 'pcs'}{rate_str} → _{dest_lbl}_"
            if bullet_lines and char_len + len(row_txt) > 3200:
                bullet_lines.append(f"• _... +{len(lines) - idx} more line(s)_")
                break
            bullet_lines.append(row_txt)
            char_len += len(row_txt) + 1

        v_badge = (
            " _(🆕 New Vendor)_"
            if slots.get("is_new_payee") is True
            else (" _(✅ Matched)_" if (slots.get("is_new_payee") is False or slots.get("vendor_id") or slots.get("zoho_contact_id")) else "")
        )
        extra = f"\n• Vendor: *{slots['party_name']}*{v_badge}" if slots.get("party_name") else ""
        inv = f"\n• Invoice: `{slots['invoice_no']}`" if slots.get("invoice_no") else ""
        acc = f"\n• Account: `{str(slots['payment_account_code']).upper()}`" if slots.get("payment_account_code") else ""
        split_blk = _format_pricing_breakdown_lines(slots)
        return (
            f"📦 *Confirm Inventory Load ({mode})*\n"
            + "\n".join(bullet_lines)
            + f"{extra}{inv}{acc}{split_blk}\n• Total Landed: *{format_inr(tot)}*"
        )
    if op == "inventory_attribution":
        sku = step_executors.match_inventory_sku(sb, str(slots.get("inventory_item_id") or ""))
        qty = float(slots.get("quantity") or 0)
        avg = float((sku or {}).get("avg_unit_cost_inr") or 0)
        cost = round(qty * avg, 2)
        prj_rows = sb.table("projects").select("project_code,customer_name").eq("id", slots.get("project_id")).limit(1).execute().data or []
        ord_lbl = f"#{prj_rows[0]['project_code']} — {prj_rows[0]['customer_name']}" if prj_rows else str(slots.get("project_id"))
        return (
            f"📤 *Confirm Stock Attribution to Order*\n"
            f"• Material: *{(sku or {}).get('name') or slots.get('full_name')}* ({qty:g} {(sku or {}).get('unit') or 'pcs'})\n"
            f"• Order: *{ord_lbl}*\n"
            f"• Zoho COGS Journal: *{format_inr(cost)}*"
        )
    sku = step_executors.match_inventory_sku(sb, str(slots.get("inventory_item_id") or ""))
    actual = float(slots.get("actual_qty") or 0)
    old_qty = float((sku or {}).get("on_hand_qty") or 0)
    avg = float((sku or {}).get("avg_unit_cost_inr") or 0)
    delta_cost = round(abs(actual - old_qty) * avg, 2)
    if str(slots.get("settlement_mode") or "").lower() == "opening_balance":
        sign = "-" if actual < old_qty else "+"
        return (
            f"🏗️ *Confirm Opening Stock Count Adjust (No Zoho COGS)*\n"
            f"• Material: *{(sku or {}).get('name') or slots.get('full_name')}*\n"
            f"• Count: {old_qty:g} → *{actual:g} {(sku or {}).get('unit') or 'pcs'}*\n"
            f"• Pending Opening Δ: *{sign}{format_inr(delta_cost)}*"
        )
    return (
        f"⚖️ *Confirm Stock Count Adjust*\n"
        f"• Material: *{(sku or {}).get('name') or slots.get('full_name')}*\n"
        f"• Count: {old_qty:g} → *{actual:g} {(sku or {}).get('unit') or 'pcs'}*\n"
        f"• Zoho Variance Journal: *{format_inr(delta_cost)}*"
    )


async def run_inventory_goal_step(
    sb: Any,
    *,
    goal_id: str,
    step_index: int,
    op: str,
    slots: dict[str, Any],
    actor_person_id: str | None,
    source_channel: str,
) -> dict[str, Any]:
    ref_no = make_zoho_reference_number(goal_id, step_index)
    src = "telegram" if source_channel == "telegram" else "web"
    if op == "inventory_load":
        parsed_lines = _parse_lines(slots)
        is_opening = str(slots.get("settlement_mode") or "").lower() == "opening_balance"
        if is_opening:
            selected_lines = [
                {k: v for k, v in ln.items() if k != "excluded"}
                for ln in parsed_lines
                if not ln.get("excluded")
            ]
            if not selected_lines:
                return {
                    "ok": False,
                    "error_kind": "validation_400",
                    "error": {"message": "Select at least one line to save."},
                }
        else:
            selected_lines = parsed_lines
        return await step_executors.execute_inventory_load(
            sb,
            settlement_mode=str(slots.get("settlement_mode") or "manual"),
            lines=selected_lines,
            payment_account_id=slots.get("payment_account_id"),
            vendor_id=slots.get("vendor_id"),
            vendor_name=slots.get("party_name"),
            vendor_phone=slots.get("phone"),
            vendor_gstin=slots.get("gstin"),
            invoice_no=slots.get("invoice_no"),
            txn_date=slots.get("txn_date"),
            notes=slots.get("notes"),
            reference_number=ref_no,
            actor_person_id=actor_person_id,
            source_channel=src,
            allow_duplicate_invoice=bool(slots.get("duplicate_warning")),
            uploaded_gcs_paths=slots.get("uploaded_gcs_paths"),
            bill_split_pct=slots.get("bill_split_pct"),
            cash_addon_inr=slots.get("cash_addon_inr"),
            external_freight_inr=slots.get("external_freight_inr"),
            freight_mode=slots.get("freight_mode"),
            freight_payment_account_id=slots.get("freight_payment_account_id"),
        )
    if op == "inventory_attribution":
        return await step_executors.execute_customer_stock_attribution(
            sb,
            inventory_item_id=str(slots["inventory_item_id"]),
            project_id=str(slots["project_id"]),
            quantity=float(slots.get("quantity") or 0),
            item_id=slots.get("item_id"),
            item_material_id=slots.get("matched_item_material_id"),
            notes=slots.get("notes"),
            reference_number=ref_no,
            actor_person_id=actor_person_id,
            source_channel=src,
        )
    adj_mode = "opening_balance" if str(slots.get("settlement_mode") or "").lower() == "opening_balance" else "live_cogs"
    return await step_executors.execute_inventory_count_adjust(
        sb,
        inventory_item_id=str(slots["inventory_item_id"]),
        actual_qty=float(slots.get("actual_qty") or 0),
        notes=slots.get("notes"),
        reference_number=ref_no,
        actor_person_id=actor_person_id,
        source_channel=src,
        adjust_mode=adj_mode,
    )


async def undo_inventory_goal_steps(
    sb: Any, goal_row: dict[str, Any], *, actor_person_id: str | None = None
) -> tuple[list[str], list[str]]:
    reverted: list[str] = []
    errors: list[str] = []
    for step in reversed(goal_row.get("steps") or []):
        if step.get("operation") not in INVENTORY_OPS:
            continue
        res = step.get("result") or {}
        if not res.get("ok"):
            continue
        movs = res.get("movements") or ([res["movement"]] if res.get("movement") else [])
        if movs:
            mov_ids = [str(m["id"]) for m in movs if isinstance(m, dict) and m.get("id")]
            target_id = mov_ids[0] if mov_ids else None
            if len(mov_ids) > 1:
                live = (
                    sb.table("inventory_movements")
                    .select("id,is_undone")
                    .in_("id", mov_ids)
                    .execute()
                    .data
                    or []
                )
                active_ids = [str(r["id"]) for r in live if not r.get("is_undone")]
                if live and not active_ids:
                    reverted.append("Already undone.")
                    continue
                if active_ids:
                    target_id = active_ids[0]
            if target_id:
                u_res = await step_executors.undo_inventory_movement(
                    sb, target_id, actor_person_id=actor_person_id, scope="batch"
                )
                if u_res.get("ok"):
                    reverted.append(u_res.get("receipt") or "Reverted inventory movement")
                else:
                    errors.append(str(u_res.get("error") or "Inventory undo failed"))
    return reverted, errors


def _parse_lines(slots: dict[str, Any]) -> list[dict[str, Any]]:
    raw = slots.get("inventory_lines_json")
    if not raw:
        return []
    try:
        loaded = json.loads(str(raw)) if isinstance(raw, str) else raw
        return [dict(x) for x in loaded if isinstance(x, dict)] if isinstance(loaded, list) else []
    except (TypeError, ValueError):
        return []
