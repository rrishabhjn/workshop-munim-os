"""Munim -> Zoho Books Standard Plan step executor + Payment Track Smart Auto-Bridge."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any
import uuid

from app.services import db_atomic, goal_intelligence, zoho
from app.services.goal_primitives import (
    PAYMENT_TRACK_STAGES,
    format_inr,
    get_expense_category_label,
    make_zoho_reference_number,
)
from app.services.step_executors.common import sanitize_iso_date
from app.services.step_executors.order_pricing import summarize_order_pricing


def _record_direct_expense_allocations(
    sb: Any,
    *,
    batch_id: str,
    alloc_specs: list[dict[str, Any]],
    cost_bucket: str,
    vendor_id: str | None,
    party_name: str,
    alloc_date: str,
    zoho_source_type: str,
    zoho_source_id: str | None,
    ref_no: str,
    stubbed: bool,
    actor_person_id: str | None,
    source_channel: str,
    notes: str,
) -> bool:
    """Persist direct_site expense_allocations rows for upfront tagged expenses/bills."""
    if sb is None or not alloc_specs:
        return False
    now_iso = datetime.now(timezone.utc).isoformat()
    z_status = "stubbed" if stubbed else "synced"
    src_ch = "telegram" if source_channel == "telegram" else ("web" if source_channel == "web" else "system")
    inserted_any = False
    for idx, sp in enumerate(alloc_specs):
        pid = str(sp.get("project_id") or "").strip()
        amt = round(float(sp.get("amount_inr") or 0), 2)
        if not pid or amt <= 0:
            continue
        bucket = str(sp.get("cost_bucket") or cost_bucket or "site_other").strip().lower()
        if bucket not in ("materials", "subcontractor", "transport", "site_other"):
            bucket = "site_other"
        try:
            sb.table("expense_allocations").insert(
                {
                    "id": str(uuid.uuid4()),
                    "batch_id": batch_id,
                    "allocation_kind": "direct_site",
                    "project_id": pid,
                    "vendor_id": vendor_id or None,
                    "party_name": (party_name or "").strip() or None,
                    "cost_bucket": bucket,
                    "allocation_date": alloc_date,
                    "amount_inr": amt,
                    "zoho_source_type": zoho_source_type,
                    "zoho_source_id": str(zoho_source_id) if zoho_source_id else None,
                    "zoho_sync_status": z_status,
                    "zoho_reference_number": f"{ref_no}-E{idx}",
                    "actor_person_id": actor_person_id,
                    "source_channel": src_ch,
                    "notes": str(sp.get("notes") or notes or "").strip()[:240] or None,
                    "is_undone": False,
                    "metadata": {},
                    "created_at": now_iso,
                    "updated_at": now_iso,
                }
            ).execute()
            inserted_any = True
        except Exception:
            continue
    return inserted_any


async def execute_munim_financial_step(
    sb: Any,
    *,
    goal_id: str,
    step_index: int,
    entry_kind: str,  # 'customer_receipt' | 'customer_payment' | 'vendor_payment' | 'expense' | 'float_transfer'
    amount_inr: float,
    payment_account_id: str,
    to_payment_account_id: str | None = None,
    party_name: str = "",
    project_id: str | None = None,
    zoho_contact_id: str | None = None,
    txn_date: str | None = None,
    notes: str = "",
    actor_label: str = "Munim",
    expense_category: str | None = None,
    account_name: str | None = None,
    is_explicit_advance: bool = False,
    allow_vendor_create: bool = True,
    site_splits: list[dict[str, Any]] | None = None,
    vendor_id: str | None = None,
    actor_person_id: str | None = None,
    source_channel: str = "telegram",
) -> dict[str, Any]:
    """Idempotent Munim -> Zoho Books Standard push + Smart Auto-Bridge Payment Track sync."""
    ref_no = make_zoho_reference_number(goal_id, step_index)
    clean_txn_date = sanitize_iso_date(txn_date)
    clean_splits = [
        sp for sp in (site_splits or []) if sp.get("project_id") and float(sp.get("amount_inr") or 0) > 0
    ]

    # 1. Push to Zoho Books (with reference_number idempotency + Reporting Tag bridge)
    z_res = await zoho.push_management_entry_to_zoho(
        sb,
        entry_kind=entry_kind,
        amount_inr=amount_inr,
        payment_account_id=payment_account_id,
        to_payment_account_id=to_payment_account_id,
        party_name=party_name,
        zoho_contact_id=zoho_contact_id,
        project_id=None if clean_splits else project_id,
        reference_number=ref_no,
        txn_date=clean_txn_date,
        notes=notes,
        actor_label=actor_label,
        expense_category=expense_category,
        account_name=account_name,
        allow_vendor_create=allow_vendor_create,
        site_splits=clean_splits or None,
    )
    if not z_res.get("ok"):
        return z_res

    # 2. Smart Auto-Bridge: Inflow matching an active Production order updates Payment Track
    pay_stage_note = ""
    project_undo_snapshot: dict[str, Any] | None = None
    is_deduped = bool(z_res.get("deduped"))
    project_undo_snapshots: list[dict[str, Any]] = []
    expense_alloc_batch_id: str | None = None
    if not is_deduped and entry_kind in ("customer_receipt", "customer_payment") and project_id:
        p_rows = (
            sb.table("projects")
            .select("id,quoted_total,paid_cache_inr,payment_stage,pipeline_stage,pipeline_stage_at")
            .eq("id", project_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if p_rows:
            p = p_rows[0]
            p_items = (
                sb.table("project_items")
                .select("quantity,unit_price_inr")
                .eq("project_id", project_id)
                .execute()
                .data
                or []
            )
            pricing = summarize_order_pricing(p.get("quoted_total"), p_items)
            adj = db_atomic.adjust_project_financial_caches(
                sb,
                project_id,
                paid_delta=float(amount_inr),
                recompute_payment_stage=True,
                effective_order_total=pricing["effective_order_total"],
                can_auto_complete=pricing["can_auto_complete_payment"],
                advance_pipeline_if_early=bool(is_explicit_advance),
            )
            if adj.get("ok"):
                after_prj = adj.get("after") or {}
                new_pstage = str(after_prj.get("payment_stage") or "")
                if new_pstage in PAYMENT_TRACK_STAGES:
                    pay_stage_note = f" · Order Payment → *{new_pstage.replace('_', ' ').title()}*"
                if adj.get("pipeline_advanced"):
                    pay_stage_note += " · Pipeline → *Site Sizing / BOQ*"
                project_undo_snapshot = {
                    "project_id": project_id,
                    "deltas": adj.get("applied_deltas") or {"paid_cache_inr": round(float(amount_inr), 2)},
                    "before": adj.get("before") or {},
                    "pipeline_advanced": bool(adj.get("pipeline_advanced")),
                }
    elif (
        not is_deduped
        and entry_kind == "expense"
        and (clean_splits or project_id)
        and float(amount_inr or 0) > 0
        and expense_category != "loan_principal"
    ):
        alloc_specs = (
            clean_splits
            if clean_splits
            else [{"project_id": project_id, "amount_inr": round(float(amount_inr), 2), "notes": notes}]
        )
        cost_bucket = str(
            z_res.get("cost_bucket") or zoho.expense_category_to_cost_bucket(expense_category or notes or party_name)
        )
        alloc_date = clean_txn_date or datetime.now(timezone.utc).date().isoformat()
        batch_id = str(uuid.uuid4())
        if _record_direct_expense_allocations(
            sb,
            batch_id=batch_id,
            alloc_specs=alloc_specs,
            cost_bucket=cost_bucket,
            vendor_id=vendor_id,
            party_name=party_name,
            alloc_date=alloc_date,
            zoho_source_type="expense",
            zoho_source_id=str(z_res.get("zoho_id") or "") or None,
            ref_no=ref_no,
            stubbed=bool(z_res.get("stubbed")),
            actor_person_id=actor_person_id,
            source_channel=source_channel,
            notes=notes,
        ):
            expense_alloc_batch_id = batch_id
        total_bumped = 0.0
        for sp in alloc_specs:
            sp_pid = str(sp["project_id"])
            sp_amt = round(float(sp["amount_inr"]), 2)
            adj = db_atomic.adjust_project_financial_caches(sb, sp_pid, cost_delta=sp_amt)
            if adj.get("ok"):
                total_bumped = round(total_bumped + sp_amt, 2)
                project_undo_snapshots.append(
                    {
                        "project_id": sp_pid,
                        "deltas": adj.get("applied_deltas") or {"cost_cache_inr": sp_amt},
                        "before": adj.get("before") or {},
                    }
                )
        if len(project_undo_snapshots) == 1:
            project_undo_snapshot = project_undo_snapshots[0]
        if total_bumped > 0:
            if len(alloc_specs) > 1:
                pay_stage_note = f" · Split across {len(alloc_specs)} sites (+{format_inr(total_bumped)})"
            else:
                pay_stage_note = f" · Order Cost Updated (+{format_inr(total_bumped)})"

    acc_row = sb.table("payment_accounts").select("display_name").eq("id", payment_account_id).limit(1).execute().data
    acc_label = acc_row[0]["display_name"] if acc_row else "Account"
    arrow = (
        "🟢 IN"
        if entry_kind in ("customer_receipt", "customer_payment")
        else ("🔄 TRANSFER" if entry_kind == "float_transfer" else "🔴 OUT")
    )
    z_badge = "Zoho Stub" if z_res.get("stubbed") else f"Zoho `{z_res.get('zoho_type')}`"
    cat_note = ""
    if entry_kind == "expense":
        cat_lbl = z_res.get("expense_account_name") or get_expense_category_label(expense_category)
        cat_note = f" · _{cat_lbl}_"
    elif entry_kind == "customer_receipt":
        cat_note = f" · _{z_res.get('income_account_name') or 'Sales'}_"

    return {
        "ok": True,
        "status_code": 200,
        "error_kind": "none",
        "deduped": is_deduped,
        "zoho_id": z_res.get("zoho_id"),
        "zoho_type": z_res.get("zoho_type"),
        "reference_number": ref_no,
        **({"project_undo_snapshot": project_undo_snapshot} if project_undo_snapshot else {}),
        **({"project_undo_snapshots": project_undo_snapshots} if project_undo_snapshots else {}),
        **({"expense_allocation_batch_id": expense_alloc_batch_id} if expense_alloc_batch_id else {}),
        "receipt": f"{arrow} *{format_inr(amount_inr)}* ({acc_label}) — {party_name or entry_kind}{cat_note} [{z_badge}]{pay_stage_note}",
    }


def _bump_project_doc_caches(
    sb: Any, project_id: str | None, *, amount_inr: float, cols: tuple[str, ...]
) -> dict[str, Any] | None:
    """Atomically increment one or more project financial cache columns and return an undo snapshot."""
    if not project_id or amount_inr <= 0:
        return None
    pid = str(project_id)
    amt = float(amount_inr)
    adj = db_atomic.adjust_project_financial_caches(
        sb,
        pid,
        cost_delta=amt if "cost_cache_inr" in cols else 0.0,
        invoiced_delta=amt if "zoho_invoiced_cache" in cols else 0.0,
        bills_delta=amt if "zoho_bills_cache" in cols else 0.0,
    )
    if not adj.get("ok"):
        return None
    before_all = adj.get("before") or {}
    deltas_all = adj.get("applied_deltas") or {}
    return {
        "project_id": pid,
        "deltas": {col: float(deltas_all.get(col) or 0.0) for col in cols},
        "before": {col: float(before_all.get(col) or 0.0) for col in cols},
    }


async def execute_munim_draft_doc_step(
    sb: Any,
    *,
    goal_id: str,
    step_index: int,
    op: str,
    slots: dict[str, Any],
) -> dict[str, Any]:
    """Create strictly DRAFT-only AP Supplier Bills or AR Customer Invoices in Zoho Books India."""
    party_name = str(slots.get("party_name") or slots.get("full_name") or "").strip()
    amt = float(slots.get("amount_inr") or 0)
    line_items: list[dict[str, Any]] = []
    if slots.get("bill_line_items_json"):
        try:
            line_items = json.loads(str(slots["bill_line_items_json"]))
        except json.JSONDecodeError:
            line_items = []
    default_desc = "Workshop Material" if op == "supplier_draft_bill" else "Custom Furniture / Interior Work"
    if not line_items:
        line_items = [{"description": slots.get("notes") or default_desc, "quantity": 1, "rate": amt, "amount": amt}]
    ref_no = make_zoho_reference_number(goal_id, step_index)
    clean_date = sanitize_iso_date(slots.get("txn_date"))

    if op == "customer_draft_invoice":
        draft_res = await zoho.create_draft_invoice(
            customer_name=party_name or "Customer",
            invoice_date=clean_date,
            line_items=line_items,
            notes=str(slots.get("notes") or ""),
            customer_zoho_id=slots.get("zoho_contact_id"),
            reference_number=ref_no,
            project_id=slots.get("project_id"),
            sb=sb,
        )
        if draft_res.get("error"):
            err_msg = str(draft_res["error"])
            return {
                "ok": False,
                "error_kind": (
                    draft_res.get("error_kind")
                    if draft_res.get("error_kind") in ("transient_5xx", "auth_401", "validation_400")
                    else (
                        "transient_5xx"
                        if goal_intelligence.is_transient_zoho_error_message(err_msg)
                        else "validation_400"
                    )
                ),
                "error": {"message": err_msg},
            }
        draft_status = str(draft_res.get("status") or (draft_res.get("invoice") or {}).get("status") or "draft")
        inv_id = str((draft_res.get("invoice") or {}).get("invoice_id") or "")
        is_deduped = bool(draft_res.get("deduped"))
        inv_undo_snap = (
            None
            if is_deduped
            else _bump_project_doc_caches(
                sb, slots.get("project_id"), amount_inr=amt, cols=("zoho_invoiced_cache",)
            )
        )
        return {
            "ok": True,
            "deduped": is_deduped,
            "draft_status": draft_status,
            "zoho_id": inv_id or None,
            "zoho_type": "invoice",
            "reference_number": ref_no,
            **({"project_undo_snapshot": inv_undo_snap} if inv_undo_snap else {}),
            "receipt": f"📄 Zoho *Draft Invoice (AR)* saved: *{party_name}* · *{format_inr(amt)}*",
        }

    # supplier_draft_bill — P0-5: reference_number dedup BEFORE business-duplicate check
    inv_no = slots.get("invoice_no")
    ref_check = await zoho.find_existing_zoho_bill_by_reference(ref_no)
    if not ref_check.get("ok"):
        return ref_check
    if ref_check.get("bill_id"):
        return {
            "ok": True,
            "deduped": True,
            "draft_status": "open",
            "zoho_id": ref_check["bill_id"],
            "zoho_type": "bill",
            "reference_number": ref_no,
            "receipt": f"🧾 Zoho *Open Bill (AP)* already saved: *{party_name}* (`{inv_no or 'AP'}`) · *{format_inr(amt)}*",
        }

    dup = await zoho.check_duplicate_bill(sb, party_name, inv_no, amt)
    if dup and not slots.get("force_ignore_duplicate"):
        return {
            "ok": False,
            "error_kind": "validation_400",
            "error": {
                "code": "DUPLICATE_BILL",
                "message": f"Bill `{inv_no}` for `{party_name}` ({format_inr(amt)}) already exists in {dup['source']}.",
            },
        }
    payee = await zoho.resolve_payee_zoho_vendor(sb, party_name, allow_adhoc_create=True)
    if payee.get("error") and not payee.get("contact_id") and goal_intelligence.is_transient_zoho_error_message(
        str(payee.get("error") or "")
    ):
        return {"ok": False, "error_kind": "transient_5xx", "error": {"message": payee.get("error")}}
    bill_splits_raw = slots.get("site_splits")
    if not isinstance(bill_splits_raw, list) and slots.get("site_splits_json"):
        try:
            bill_splits_raw = json.loads(str(slots["site_splits_json"]))
        except (TypeError, ValueError):
            bill_splits_raw = []
    clean_bill_splits = [
        sp
        for sp in (bill_splits_raw or [])
        if isinstance(sp, dict) and sp.get("project_id") and float(sp.get("amount_inr") or 0) > 0
    ]
    draft_res = await zoho.create_draft_bill(
        supplier_name=payee.get("canonical_name") or party_name,
        invoice_no=inv_no,
        bill_date=clean_date,
        line_items=line_items,
        notes=str(slots.get("notes") or ""),
        vendor_id=payee.get("contact_id"),
        reference_number=ref_no,
        project_id=None if clean_bill_splits else slots.get("project_id"),
        expense_category=slots.get("expense_category"),
        account_name=slots.get("account_name"),
        site_splits=clean_bill_splits or None,
        sb=sb,
    )
    if draft_res.get("error"):
        err_msg = str(draft_res["error"])
        return {
            "ok": False,
            "error_kind": (
                draft_res.get("error_kind")
                if draft_res.get("error_kind") in ("transient_5xx", "auth_401", "validation_400")
                else (
                    "transient_5xx"
                    if goal_intelligence.is_transient_zoho_error_message(err_msg)
                    else "validation_400"
                )
            ),
            "error": {"message": err_msg},
        }
    bill_obj = draft_res.get("bill") or {}
    bill_status = str(draft_res.get("status") or bill_obj.get("status") or "open")
    bill_id = str(bill_obj.get("bill_id") or "")
    is_deduped = bool(draft_res.get("deduped"))
    bill_undo_snaps: list[dict[str, Any]] = []
    bill_alloc_batch_id: str | None = None
    if not is_deduped and (clean_bill_splits or slots.get("project_id")):
        bill_specs = (
            clean_bill_splits
            if clean_bill_splits
            else [{"project_id": slots["project_id"], "amount_inr": amt, "notes": str(slots.get("notes") or "")}]
        )
        b_batch = str(uuid.uuid4())
        b_bucket = zoho.expense_category_to_cost_bucket(slots.get("expense_category") or "raw_materials")
        if _record_direct_expense_allocations(
            sb,
            batch_id=b_batch,
            alloc_specs=bill_specs,
            cost_bucket=b_bucket,
            vendor_id=slots.get("vendor_id"),
            party_name=payee.get("canonical_name") or party_name,
            alloc_date=clean_date or datetime.now(timezone.utc).date().isoformat(),
            zoho_source_type="bill",
            zoho_source_id=bill_id or None,
            ref_no=ref_no,
            stubbed=bool(draft_res.get("stubbed")),
            actor_person_id=slots.get("actor_person_id"),
            source_channel=str(slots.get("source_channel") or "telegram"),
            notes=str(slots.get("notes") or ""),
        ):
            bill_alloc_batch_id = b_batch
        for sp in bill_specs:
            snap = _bump_project_doc_caches(
                sb, str(sp["project_id"]), amount_inr=float(sp["amount_inr"]), cols=("cost_cache_inr", "zoho_bills_cache")
            )
            if snap:
                bill_undo_snaps.append(snap)
    bill_undo_snap = bill_undo_snaps[0] if len(bill_undo_snaps) == 1 else None
    acc_note = f" · _{draft_res['expense_account_name']}_" if draft_res.get("expense_account_name") else ""
    return {
        "ok": True,
        "deduped": is_deduped,
        "draft_status": bill_status,
        "zoho_id": bill_id or None,
        "zoho_type": "bill",
        "reference_number": ref_no,
        "expense_account_name": draft_res.get("expense_account_name"),
        **({"project_undo_snapshot": bill_undo_snap} if bill_undo_snap else {}),
        **({"project_undo_snapshots": bill_undo_snaps} if bill_undo_snaps else {}),
        **({"expense_allocation_batch_id": bill_alloc_batch_id} if bill_alloc_batch_id else {}),
        "receipt": f"🧾 Zoho *Open Bill (AP)* saved: *{party_name}* (`{inv_no or 'AP'}`) · *{format_inr(amt)}*{acc_note}",
    }
