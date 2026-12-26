"""Prompt summaries, Before->After confirmation cards, step compilation, and goal persistence."""

from __future__ import annotations

import json
import re
from typing import Any

from app.services import goal_intelligence, inventory_ai, labor_ai, salary_month, site_expense_ai
from app.services.goal_primitives import (
    CheckpointedStep,
    MATERIAL_TRACK_STAGES,
    PROJECT_PIPELINE_STAGES,
    format_inr,
    get_expense_category_label,
)
from app.services.step_executors.common import normalize_stage_code_for_op


def _default_missing_question(op: str, missing: list[str], slots: dict[str, Any] | None = None) -> str:
    if missing == ["salary_month"]:
        s = slots or {}
        party = str(s.get("party_name") or "Staff").strip()
        amt_val = float(s.get("amount_inr") or 0)
        amt_part = f" ({format_inr(amt_val)})" if amt_val > 0 else ""
        return f"📅 *{party}*{amt_part} — yeh salary/advance kis mahine ke liye hai?"
    if missing == ["external_freight"]:
        return inventory_ai.format_inventory_freight_prompt(None, slots or {})
    labels = {
        "full_name": "Full Name",
        "area_landmark": "Site Area / Landmark (e.g. Civil Lines, Jaipur)",
        "rough_scope": "Rough Scope (items/rooms)",
        "payment_account_code": "Payment Account (Cash Galla / Axis / Float)",
        "to_payment_account_code": "Destination Account / Float",
        "amount_inr": "Amount (₹)",
        "party_name": "Customer / Vendor Name",
        "customer_id": "Which Customer",
        "vendor_id": "Which Vendor",
        "person_id": "Which Person / Mistri",
        "project_id": "Which Customer Order",
        "archive_entity_kind": "Record Type (Customer / Vendor / Person / Order)",
        "item_name": "Furniture Item Name (e.g. Kitchen, Bed)",
        "material_lines_json": "Raw Material Name & Quantity (e.g. 8 sheets 18mm Ply)",
        "inventory_lines_json": "Material Name & Quantity",
        "inventory_item_id": "Workshop Stock SKU",
        "quantity": "Quantity",
        "actual_qty": "Actual Physical Count",
        "unit_rate_inr": "Unit Rate (₹)",
        "external_freight": "External Freight / Bhada (₹ + account or No Freight)",
        "freight_payment_account_code": "Freight Payment Account (or Already Logged Earlier)",
        "to_stage": "Target Stage",
        "labor_lines_json": "Worker Name(s) & Site Days",
        "days": "Number of Site Days",
        "worker_salary_or_rate": "Worker Monthly Salary or Daily Rate (₹)",
        "eligible_salaried_worker": "Salaried Worker Name (not piece-rate contractor)",
        "salary_month": "Salary Month (Current / Previous month)",
    }
    nice = ", ".join(labels.get(m, m) for m in missing)
    return f"Kripya yeh details batayein ({op.replace('_', ' ')}): *{nice}*"


def _format_confirmation_summary(
    op: str, slots: dict[str, Any], before_row: dict[str, Any] | None = None, *, sb: Any = None
) -> str:
    if op in inventory_ai.INVENTORY_OPS:
        return inventory_ai.format_inventory_confirmation_summary(sb, op, slots)
    if op in labor_ai.LABOR_OPS:
        return labor_ai.format_labor_confirmation_summary(sb, op, slots)
    row = before_row or {}
    if op == "new_lead":
        from app.services.agent_core.slot_resolvers import parse_initial_items_slot

        q_str = f" · Est: {format_inr(slots['quoted_total'])}" if slots.get("quoted_total") else ""
        items = parse_initial_items_slot(slots)
        items_str = f"\n• Items: *{len(items)} furniture item(s)* parsed" if items else ""
        adv_amt = float(slots.get("advance_amount_inr") or 0)
        explicit_stage = (
            normalize_stage_code_for_op("pipeline_stage_move", slots.get("to_stage"))
            if slots.get("to_stage")
            else None
        )
        stage_norm = explicit_stage or ("site_sizing_boq" if adv_amt > 0 else None)
        stage_str = (
            f"\n• Start Stage: *{stage_norm.replace('_', ' ').title()}*"
            if stage_norm and stage_norm in PROJECT_PIPELINE_STAGES and stage_norm != "lead"
            else ""
        )
        adv_str = ""
        if adv_amt > 0:
            adv_acc = (slots.get("payment_account_code") or "").upper() or "TBD"
            adv_str = f"\n• Initial Advance: *{format_inr(adv_amt)}* (`{adv_acc}` → Zoho Receipt)"
        return (
            f"🆕 *Confirm New Lead{' + Advance' if adv_amt > 0 else ''}*\n"
            f"• Customer: *{slots.get('full_name')}* ({slots.get('area_landmark')})\n"
            f"• Scope: _{slots.get('rough_scope')}_{q_str}{items_str}{stage_str}{adv_str}"
        )
    if op == "add_customer":
        cname = slots.get("full_name") or slots.get("party_name")
        area = f" ({slots['area_landmark']})" if slots.get("area_landmark") else ""
        ph = f"\n• Phone: `{slots['phone']}`" if slots.get("phone") else ""
        return f"👤 *Confirm New Customer*\n• Name: *{cname}*{area}{ph}"
    if op == "add_person_or_vendor":
        name = slots.get("full_name") or slots.get("party_name")
        kind = slots.get("person_or_vendor_kind") or "salaried_karigar"
        ph = f"\n• Phone: `{slots['phone']}`" if slots.get("phone") else ""
        gst = f"\n• GSTIN: `{slots['gstin']}`" if slots.get("gstin") else ""
        spec = f"\n• Specialty: _{slots['specialty']}_" if slots.get("specialty") else ""
        return f"🆕 *Confirm Directory Onboarding*\n• Name: *{name}* (`{kind}`){ph}{gst}{spec}"
    if op == "archive_record":
        kind = (slots.get("archive_entity_kind") or "record").title()
        label = (
            row.get("full_name")
            or row.get("canonical_name")
            or row.get("customer_name")
            or slots.get("full_name")
            or slots.get("party_name")
            or kind
        )
        code = f" (`{row['project_code']}`)" if row.get("project_code") else ""
        action_desc = "Mark Order *Lost / Closed*" if kind.lower() == "order" else "Soft-Archive (`is_active = false`, preserves history)"
        return f"🗂️ *Confirm Archive {kind}*\n• Target: *{label}*{code}\n• Action: {action_desc}"
    if op in ("update_customer", "update_vendor", "update_person", "update_order_details"):
        label = (
            row.get("full_name")
            or row.get("canonical_name")
            or row.get("customer_name")
            or slots.get("summary_title")
            or "Record"
        )
        diffs: list[str] = []
        old_name = row.get("full_name") or row.get("canonical_name") or ""
        if slots.get("new_name") and str(slots["new_name"]).strip().lower() != str(old_name).strip().lower():
            diffs.append(f"• Name: _{old_name or '-'}_ → *{slots['new_name']}*")
        if op == "update_order_details" and slots.get("quoted_total") is not None:
            old_q = format_inr(float(row.get("quoted_total") or 0))
            new_q = format_inr(float(slots["quoted_total"]))
            diffs.append(f"• Deal Value: {old_q} → *{new_q}*")
        if slots.get("gstin"):
            diffs.append(f"• GSTIN: `{row.get('gstin') or '-'}` → *`{str(slots['gstin']).upper()}`*")
        if op == "update_vendor" and slots.get("default_bill_split_pct") is not None:
            pct = int(slots["default_bill_split_pct"])
            lbl = "100% Full Bill" if pct >= 100 else f"{pct}% Bill / {100 - pct}% Cash"
            diffs.append(f"• Default Split: *{lbl}*")
        if slots.get("payout_aliases"):
            old_pa = ", ".join(row.get("payout_aliases") or []) or "None"
            diffs.append(f"• Bank Payout Proxy: _{old_pa}_ → + *{', '.join(slots['payout_aliases'])}*")
        if slots.get("phone"):
            diffs.append(f"• Phone: `{row.get('phone') or '-'}` → `{slots['phone']}`")
        if slots.get("area_landmark"):
            old_a = row.get("area_landmark") or row.get("site_area_landmark") or "-"
            diffs.append(f"• Area: _{old_a}_ → *{slots['area_landmark']}*")
        if slots.get("promised_delivery_date"):
            diffs.append(f"• Delivery: `{row.get('promised_delivery_date') or '-'}` → *`{slots['promised_delivery_date']}`*")
        if slots.get("rough_scope"):
            diffs.append(f"• Scope: _{slots['rough_scope']}_")
        diff_body = "\n".join(diffs) if diffs else f"• {slots.get('summary_title') or op}"
        return f"✏️ *Confirm Update — {label}*\n{diff_body}"
    if op == "item_upsert_or_move":
        iname = slots.get("item_name") or row.get("item_name") or "Furniture Item"
        qty_v = round(float(slots.get("quantity") if slots.get("quantity") is not None else row.get("quantity") or 1.0), 2)
        qty_s = f" ×{qty_v:g}" if qty_v != 1.0 else ""
        old_p = row.get("unit_price_inr")
        old_s = format_inr(float(old_p)) if old_p is not None else "Unpriced"
        new_p = None if slots.get("clear_unit_price") else slots.get("unit_price_inr")
        new_s = "Cleared" if slots.get("clear_unit_price") else (format_inr(float(new_p)) if new_p is not None else old_s)
        tot_v = round(qty_v * float(new_p), 2) if new_p is not None else None
        tot_s = f" (Total: *{format_inr(tot_v)}*)" if tot_v is not None else ""
        prj_label = ""
        if sb is not None and slots.get("project_id"):
            pr = sb.table("projects").select("project_code,customer_name").eq("id", slots["project_id"]).limit(1).execute().data or []
            if pr:
                prj_label = f"\n• Order: *#{pr[0]['project_code']} — {pr[0]['customer_name']}*"
        return f"🪑 *Confirm Furniture Item Price*\n• Item: *{iname}*{qty_s}{prj_label}\n• Unit Price: {old_s} → *{new_s}*{tot_s}"
    if op in ("customer_receipt", "customer_payment", "vendor_payment", "expense", "float_transfer"):
        amt = format_inr(float(slots.get("amount_inr") or 0))
        acc = (slots.get("payment_account_code") or "").upper()
        is_inflow = op in ("customer_receipt", "customer_payment")
        is_loan_prin = op == "expense" and slots.get("expense_category") == "loan_principal"
        badge = "🟢 PAISA AAYA (IN)" if is_inflow else ("🔄 TRANSFER" if op == "float_transfer" else ("🏦 PAISA GAYA — LOAN PRINCIPAL (OUT)" if is_loan_prin else "🔴 PAISA GAYA (OUT)"))
        party = slots.get("party_name") or slots.get("to_payment_account_code") or op
        if op == "float_transfer" and slots.get("to_payment_account_code"):
            party = f"{party} ({str(slots['to_payment_account_code']).upper()})"
        match_tag = ""
        if op != "float_transfer" and slots.get("party_name"):
            if slots.get("is_generic_expense_label") or slots.get("expense_category") in ("loan_principal", "loan_interest"):
                match_tag = " _(🏦 Loan Ledger)_" if is_loan_prin else " _(🧾 Direct Expense)_"
            elif slots.get("matched_customer_as_site"):
                match_tag = " _(🏠 Customer Site)_"
            elif slots.get("is_new_payee") is True:
                match_tag = " _(🆕 New Customer)_" if is_inflow else " _(🆕 New Vendor)_"
            elif slots.get("is_new_payee") is False or any(slots.get(k) for k in ("zoho_contact_id", "vendor_id", "person_id")):
                match_tag = " _(✅ Matched)_"
        cat_line = ""
        if op == "expense":
            cat_lbl = "Loan Principal (Reduces Zoho Loan Liability)" if is_loan_prin else get_expense_category_label(slots.get("expense_category"))
            acct_ovr = f"\n• Loan Account: *{slots['account_name']}*" if slots.get("account_name") else ""
            sal_mo_line = (
                f"\n• Salary Month: *{salary_month.format_salary_month_label(slots['salary_month'])}*"
                if slots.get("expense_category") == "salary_wages" and slots.get("salary_month")
                else ""
            )
            cat_line = f"\n• Category: *{cat_lbl}*{sal_mo_line}{acct_ovr}"
        elif op == "float_transfer":
            cat_line = "\n• Type: *Wallet / Float Transfer (Custodian)*"
        elif op == "customer_receipt":
            cat_line = "\n• Type: *Sales / Revenue (Zoho Sales)*"
        elif op == "customer_payment":
            cat_line = "\n• Type: *AR Settlement (Against Invoice)*"
        elif op == "vendor_payment":
            matched_bills = slots.get("smart_ap_matched_bills") or []
            if matched_bills:
                bill_bits = [
                    f"  ↳ Clears Bill `{b.get('bill_number') or b.get('bill_id')}` ({format_inr(float(b.get('balance') or 0))}) → *{format_inr(float(b.get('amount_applied') or 0))}*"
                    for b in matched_bills[:4]
                ]
                excess_v = float(slots.get("smart_ap_excess_advance_inr") or 0)
                if excess_v > 0:
                    bill_bits.append(f"  ↳ Excess Vendor Advance: *{format_inr(excess_v)}*")
                cat_line = "\n• Type: *AP Settlement (Clears Open Bill)*\n" + "\n".join(bill_bits)
            else:
                cat_line = "\n• Type: *AP Settlement (Against Bill)*"
        order_line = ""
        if slots.get("site_splits_json") or slots.get("site_splits"):
            order_line = site_expense_ai.format_site_splits_confirm_block(sb, slots)
        elif slots.get("project_id"):
            if row.get("project_code"):
                adv_hint = (
                    " _(→ Site Sizing / BOQ)_"
                    if is_inflow
                    and slots.get("is_explicit_advance")
                    and row.get("pipeline_stage") in ("lead", "design", "estimating", "quoted_awaiting_advance")
                    else ""
                )
                order_line = f"\n• Order: *#{row['project_code']} — {row.get('customer_name') or party}*{adv_hint}"
            else:
                order_line = f"\n• Order ID: `{slots['project_id']}`"
        elif slots.get("auto_create_site_order") and slots.get("site_customer_name"):
            order_line = f"\n• Order: *➕ Auto-create new Order for {slots['site_customer_name']}* _(Site Sizing / BOQ)_"
        amend_hdr = ""
        if slots.get("amends_goal_id"):
            prior_lbl = slots.get("amend_prior_summary") or f"Entry {str(slots['amends_goal_id'])[:8]}"
            amend_hdr = f"✏️ *AMEND TODAY'S ENTRY* _(Voids `{prior_lbl}` & saves below)_\n"
        return f"{amend_hdr}{badge}: *{amt}*\n• Party/To: *{party}*{match_tag}{order_line}{cat_line}\n• Account: `{acc}`\n• Note: _{slots.get('notes') or slots.get('summary_title') or '-'}_"
    if op == "supplier_draft_bill":
        amt = format_inr(float(slots.get("amount_inr") or 0))
        match_tag = " _(🆕 New Vendor)_" if slots.get("is_new_payee") is True else (" _(✅ Matched)_" if slots.get("is_new_payee") is False or slots.get("zoho_contact_id") or slots.get("vendor_id") else "")
        amend_hdr = (
            f"✏️ *AMEND TODAY'S BILL* _(Voids `{slots.get('amend_prior_summary') or str(slots['amends_goal_id'])[:8]}`)_\n"
            if slots.get("amends_goal_id")
            else ""
        )
        site_line = (
            site_expense_ai.format_site_splits_confirm_block(sb, slots)
            if (slots.get("site_splits_json") or slots.get("site_splits"))
            else (
                f"\n• Order: *#{row['project_code']} — {row.get('customer_name') or ''}*"
                if slots.get("project_id") and row.get("project_code")
                else (
                    f"\n• Order: *➕ Auto-create new Order for {slots.get('site_customer_name')}*"
                    if slots.get("auto_create_site_order") and slots.get("site_customer_name")
                    else ""
                )
            )
        )
        lump_hint = (
            "\n_(Tap Confirm, or reply with a revised total like '52000')_"
            if slots.get("convert_to_lump_sum_bill")
            else ""
        )
        return (
            f"{amend_hdr}🧾 *Confirm Zoho Open Bill (AP / Udhaar)*\n"
            f"• Vendor: *{slots.get('party_name')}*{match_tag}{site_line}\n"
            f"• Invoice: `{slots.get('invoice_no') or 'Auto'}` · Total: *{amt}*\n"
            f"_(Posts as Open Accounts Payable; auto-clears FIFO when vendor payment is logged)_{lump_hint}"
        )
    if op == "customer_draft_invoice":
        amt = format_inr(float(slots.get("amount_inr") or 0))
        match_tag = " _(🆕 New Customer)_" if slots.get("is_new_payee") is True else (" _(✅ Matched)_" if slots.get("is_new_payee") is False or slots.get("zoho_contact_id") or slots.get("customer_id") else "")
        return (
            f"📄 *Confirm Zoho Draft Invoice (Receivable)*\n"
            f"• Customer: *{slots.get('party_name')}*{match_tag}\n"
            f"• Amount Due: *{amt}*\n"
            f"• Note: _{slots.get('notes') or slots.get('summary_title') or '-'}_\n"
            f"_(Strictly saved as Draft in Zoho Books for Clerk review)_"
        )
    return f"📝 *Confirm*: {slots.get('summary_title') or op}"


def _build_steps_for_slots(op: str, slots: dict[str, Any]) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    if slots.get("amends_goal_id"):
        steps.append(
            CheckpointedStep(
                step_index=0,
                target="zoho",
                operation="void_prior_goal",
                payload={"prior_goal_id": str(slots["amends_goal_id"])},
            ).model_dump()
        )
    if (
        op in ("expense", "supplier_draft_bill", "vendor_payment")
        and slots.get("auto_create_site_order")
        and not slots.get("project_id")
    ):
        steps.append(
            CheckpointedStep(
                step_index=len(steps),
                target="supabase",
                operation="auto_create_site_order",
                payload={
                    "customer_id": slots.get("customer_id"),
                    "full_name": slots.get("site_customer_name") or slots.get("party_name"),
                    "area_landmark": slots.get("site_area_hint"),
                    "rough_scope": slots.get("notes") or slots.get("summary_title") or "Site Work",
                },
            ).model_dump()
        )

    steps.append(
        CheckpointedStep(
            step_index=len(steps),
            target="zoho" if op in ("customer_receipt", "customer_payment", "vendor_payment", "expense", "float_transfer", "supplier_draft_bill", "customer_draft_invoice", *inventory_ai.INVENTORY_OPS, *labor_ai.LABOR_OPS) else "supabase",
            operation=op,
            payload=slots,
        ).model_dump()
    )
    if op in ("new_lead", "update_order_details"):
        from app.services.agent_core.slot_resolvers import parse_initial_items_slot

        for it in parse_initial_items_slot(slots):
            steps.append(
                CheckpointedStep(
                    step_index=len(steps),
                    target="supabase",
                    operation="item_upsert_or_move",
                    payload={
                        "item_name": it["item_name"],
                        "dimensions": it.get("dimensions"),
                        "specs_notes": it.get("specs_notes"),
                        **({"quantity": it["quantity"]} if it.get("quantity") is not None else {}),
                        **({"unit_price_inr": it["unit_price_inr"]} if it.get("unit_price_inr") is not None else {}),
                        "to_stage": "in_shop",
                    },
                ).model_dump()
            )
    if op == "new_lead":
        adv_amt = float(slots.get("advance_amount_inr") or 0)
        explicit_lead_stage = (
            normalize_stage_code_for_op("pipeline_stage_move", slots.get("to_stage"))
            if slots.get("to_stage")
            else None
        )
        lead_stage = explicit_lead_stage or ("site_sizing_boq" if adv_amt > 0 else None)
        if lead_stage and lead_stage in PROJECT_PIPELINE_STAGES and lead_stage != "lead":
            steps.append(
                CheckpointedStep(
                    step_index=len(steps),
                    target="supabase",
                    operation="pipeline_stage_move",
                    payload={"to_stage": lead_stage},
                ).model_dump()
            )
        mat_stage = (
            normalize_stage_code_for_op("material_stage_move", slots.get("material_stage"))
            if slots.get("material_stage")
            else None
        )
        if (
            mat_stage
            and mat_stage in MATERIAL_TRACK_STAGES
            and mat_stage != "not_started"
            and not (lead_stage == "execution" and mat_stage == "check_stock")
        ):
            steps.append(
                CheckpointedStep(
                    step_index=len(steps),
                    target="supabase",
                    operation="material_stage_move",
                    payload={"to_stage": mat_stage},
                ).model_dump()
            )
        if adv_amt > 0:
            steps.append(
                CheckpointedStep(
                    step_index=len(steps),
                    target="zoho",
                    operation="customer_receipt",
                    payload={
                        "amount_inr": adv_amt,
                        "payment_account_code": slots.get("payment_account_code"),
                        "payment_account_id": slots.get("payment_account_id"),
                        "party_name": slots.get("full_name") or slots.get("party_name"),
                        "customer_id": slots.get("customer_id"),
                        "is_explicit_advance": True,
                        "txn_date": slots.get("txn_date"),
                        "notes": slots.get("advance_notes") or slots.get("notes") or "Initial advance",
                    },
                ).model_dump()
            )
    return steps


def _upsert_goal_row(
    sb: Any,
    *,
    goal_id: str | None,
    owner_person_id: str | None,
    source_channel: str,
    domain_scope: str,
    telegram_chat_id: int | None,
    ui_context: dict[str, Any],
    goal_type: str,
    status: str,
    thinking_level: str,
    heard_transcript: str | None,
    summary_title: str,
    collected_slots: dict[str, Any],
    missing_slots: list[str],
    pending_prompt: str | None,
    steps: list[dict[str, Any]],
    repair_options: list[dict[str, Any]],
    project_id: str | None,
    customer_id: str | None,
    user_message: str | None = None,
) -> dict[str, Any]:
    safe_owner = goal_intelligence._safe_uuid_for_db(sb, owner_person_id)
    safe_proj = goal_intelligence._safe_uuid_for_db(sb, project_id, project_lookup=True)
    safe_cust = goal_intelligence._safe_uuid_for_db(sb, customer_id)
    payload: dict[str, Any] = {
        "owner_person_id": safe_owner,
        "source_channel": source_channel,
        "domain_scope": domain_scope,
        "telegram_chat_id": telegram_chat_id,
        "ui_context": ui_context,
        "goal_type": goal_type,
        "status": status,
        "thinking_level_used": thinking_level,
        "heard_transcript": heard_transcript,
        "summary_title": summary_title[:180],
        "collected_slots": collected_slots,
        "missing_slots": missing_slots,
        "pending_prompt": pending_prompt,
        "steps": steps,
        "repair_options": repair_options,
        "project_id": safe_proj,
        "customer_id": safe_cust,
    }
    if user_message and user_message.strip():
        payload["turn_digest"] = [{"user": user_message.strip()[:400]}]
    if goal_id:
        res = sb.table("agent_goals").update(payload).eq("id", goal_id).execute().data
        return res[0]
    res = sb.table("agent_goals").insert(payload).execute().data
    return res[0]


def _format_quick_account_label(code: str, display_name: str, account_kind: str) -> str:
    c_low = code.strip().lower()
    raw_name = re.sub(r"\s*\([^)]*\)", "", display_name or "").strip()
    if account_kind == "cash_galla" or c_low == "cash_galla":
        icon = "💵"
        short = raw_name or "Cash Galla"
    elif account_kind == "supervisor_float" or c_low.startswith("float_"):
        icon = "👛"
        short = re.sub(r"\s+(?:wallet|float)$", "", raw_name, flags=re.IGNORECASE).strip() or raw_name or c_low
    else:
        icon = "🏦"
        short = raw_name or c_low.upper()
    return f"{icon} {short}"[:22].strip()


def _build_default_missing_slot_choices(
    sb: Any, missing_slot: str, op: str, slots: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Build 1-tap quick-pick choices for single-slot prompts with predictable workshop defaults."""
    if missing_slot == "salary_month":
        return salary_month.build_salary_month_choices((slots or {}).get("txn_date"))
    if missing_slot == "area_landmark":
        return [
            {"choice_id": f"area_{city.lower()}", "label": f"📍 {city}", "slot_patch_json": json.dumps({"area_landmark": city})}
            for city in ("Beawar", "Jaipur", "Ajmer", "Chittorgarh")
        ]

    if missing_slot in ("payment_account_code", "to_payment_account_code", "freight_payment_account_code"):
        acc_rows = sb.table("payment_accounts").select("code,display_name,account_kind,sort_order").eq("is_active", True).order("sort_order").execute().data or []
        is_freight_acc = missing_slot == "freight_payment_account_code"
        pref_order = (
            ("cash_galla", "float_rohit", "float_kamlesh", "axis", "rgb", "ccrgb", "float_ansh")
            if is_freight_acc
            else ("cash_galla", "axis", "rgb", "ccrgb", "float_rohit", "float_kamlesh", "float_ansh")
        )
        pref_rank = {c: idx for idx, c in enumerate(pref_order)}
        ordered = sorted(
            [a for a in acc_rows if a.get("code")],
            key=lambda a: (pref_rank.get(str(a["code"]).strip().lower(), len(pref_rank)), int(a.get("sort_order") or 999), str(a["code"])),
        )
        out_choices = [
            {
                "choice_id": f"acc_{a['code']}",
                "label": _format_quick_account_label(str(a["code"]), str(a.get("display_name") or a["code"]), str(a.get("account_kind") or "")),
                "slot_patch_json": json.dumps({missing_slot: str(a["code"])}),
            }
            for a in ordered[: (5 if is_freight_acc else 6)]
        ]
        if is_freight_acc:
            out_choices.append({
                "choice_id": "frt_already_logged",
                "label": "📒 Already Logged",
                "slot_patch_json": json.dumps({"freight_mode": "already_logged", "freight_checked": True}),
            })
        return out_choices

    if missing_slot == "to_stage" and op == "material_stage_move":
        return [
            {"choice_id": f"mat_{sc}", "label": lbl, "slot_patch_json": json.dumps({"to_stage": sc})}
            for sc, lbl in (("check_stock", "📦 Check Stock"), ("ordered_pending", "🚚 Ordered"), ("all_in_shop", "✅ All In Shop"))
        ]

    return []
