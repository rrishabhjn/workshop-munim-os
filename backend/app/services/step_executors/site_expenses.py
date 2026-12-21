"""Site Expense Allocation, Overhead Dismissal & Void Step Executors."""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any
import uuid

from app.services import db_atomic, zoho
from app.services.goal_primitives import IST, format_inr
from app.services.step_executors.common import sanitize_iso_date
from app.services.step_executors.site_pnl_queries import compute_assign_expenses_state

_ALLOWED_BUCKETS = frozenset({"materials", "subcontractor", "transport", "site_other"})


def _clean_idem_ref(raw_key: str | None) -> str:
    clean = re.sub(r"[^A-Za-z0-9]+", "", str(raw_key or "")).upper()
    if not clean:
        clean = uuid.uuid4().hex[:16].upper()
    return f"EXP-{clean[:16]}"


async def _find_existing_batch_by_ref(sb: Any, base_ref: str) -> list[dict[str, Any]]:
    rows = (
        sb.table("expense_allocations")
        .select("*")
        .eq("is_undone", False)
        .ilike("zoho_reference_number", f"{base_ref}%")
        .execute()
        .data
        or []
    )
    return [r for r in rows if str(r.get("zoho_reference_number") or "").startswith(base_ref)]


async def execute_site_expense_allocation_batch(
    sb: Any,
    *,
    mode: str,  # 'vendor_pool' | 'single_expense'
    vendor_key: str | None = None,
    vendor_id: str | None = None,
    party_name: str = "",
    zoho_source_type: str | None = None,
    zoho_source_id: str | None = None,
    source_account_name: str | None = None,
    default_cost_bucket: str = "subcontractor",
    allocation_date: str | None = None,
    lines: list[dict[str, Any]] | None = None,
    overhead_amount_inr: float = 0.0,
    notes: str = "",
    idempotency_key: str | None = None,
    actor_person_id: str | None = None,
    source_channel: str = "web",
) -> dict[str, Any]:
    """Allocate a Running Vendor Pool or one-off untagged expense across customer sites (+ optional overhead)."""
    if mode not in ("vendor_pool", "single_expense"):
        return {"ok": False, "error": "Invalid allocation mode."}

    clean_lines: list[dict[str, Any]] = []
    for ln in lines or []:
        pid = str(ln.get("project_id") or "").strip()
        amt = round(float(ln.get("amount_inr") or 0), 2)
        if not pid or amt <= 0:
            continue
        bucket = str(ln.get("cost_bucket") or default_cost_bucket or "site_other").strip().lower()
        if bucket not in _ALLOWED_BUCKETS:
            return {"ok": False, "error": f"Invalid cost bucket '{bucket}'."}
        clean_lines.append(
            {
                "project_id": pid,
                "amount_inr": amt,
                "cost_bucket": bucket,
                "notes": str(ln.get("notes") or "").strip()[:240],
            }
        )

    oh_amt = round(max(float(overhead_amount_inr or 0), 0.0), 2)
    site_total = round(sum(ln["amount_inr"] for ln in clean_lines), 2)
    grand_total = round(site_total + oh_amt, 2)
    if grand_total <= 0:
        return {"ok": False, "error": "Enter at least one site amount or overhead amount > ₹0."}

    base_ref = _clean_idem_ref(idempotency_key)
    existing = await _find_existing_batch_by_ref(sb, base_ref)
    if existing:
        return {
            "ok": True,
            "deduped": True,
            "batch_id": existing[0]["batch_id"],
            "allocations": existing,
            "total_inr": round(sum(float(a.get("amount_inr") or 0) for a in existing), 2),
            "receipt": "Already assigned.",
        }

    # Validate target projects exist & are customer orders
    if clean_lines:
        pids = list({ln["project_id"] for ln in clean_lines})
        p_rows = (
            sb.table("projects")
            .select("id,project_code,customer_name,project_type")
            .in_("id", pids)
            .execute()
            .data
            or []
        )
        valid_pids = {str(p["id"]): p for p in p_rows if p.get("project_type", "customer") == "customer"}
        for pid in pids:
            if pid not in valid_pids:
                return {"ok": False, "error": f"Customer order '{pid}' not found."}

    # Enforce live available pool / expense cap
    assign_state = await compute_assign_expenses_state(sb)
    available_inr = 0.0
    resolved_party = str(party_name or "").strip()
    resolved_vid = vendor_id
    resolved_src_acc = source_account_name

    if mode == "vendor_pool":
        target_pool = next(
            (
                v
                for v in assign_state["running_vendors"]
                if (vendor_key and v["vendor_key"] == vendor_key)
                or (vendor_id and v.get("vendor_id") == vendor_id)
                or (
                    not vendor_key
                    and not vendor_id
                    and resolved_party
                    and v["vendor_name"].strip().lower() == resolved_party.lower()
                )
            ),
            None,
        )
        if not target_pool:
            return {"ok": False, "error": "Vendor pool not found or has no unassigned FY payouts."}
        available_inr = float(target_pool["unallocated_inr"])
        resolved_party = resolved_party or str(target_pool["vendor_name"])
        resolved_vid = resolved_vid or target_pool.get("vendor_id")
        resolved_src_acc = resolved_src_acc or target_pool.get("source_account_name")
    else:
        src_id = str(zoho_source_id or "").strip()
        if not src_id:
            return {"ok": False, "error": "zoho_source_id is required for single expense assignment."}
        target_doc = next(
            (d for d in assign_state["other_unassigned"] if str(d["id"]) == src_id),
            None,
        )
        if not target_doc:
            return {"ok": False, "error": "Expense not found in unassigned queue or already allocated."}
        available_inr = float(target_doc["remaining_inr"])
        resolved_party = resolved_party or str(target_doc["party_name"])
        resolved_src_acc = resolved_src_acc or target_doc.get("source_account_name")

    if grand_total > available_inr + 0.01:
        return {
            "ok": False,
            "error": (
                f"Cannot assign {format_inr(grand_total)} — only {format_inr(available_inr)} available. "
                "For any unpaid balance owed to a vendor, log a standard Open Bill (AP)."
            ),
        }

    clean_date = sanitize_iso_date(allocation_date) or datetime.now(IST).date().isoformat()
    batch_id = str(uuid.uuid4())
    now_iso = datetime.now(timezone.utc).isoformat()
    journal_id: str | None = None
    z_status = "not_applicable"

    if clean_lines:
        z_res = await zoho.post_site_expense_reclass_journal_to_zoho(
            sb,
            allocations=clean_lines,
            source_account_name=resolved_src_acc,
            party_name=resolved_party,
            reference_number=base_ref,
            journal_date=clean_date,
            notes=notes,
        )
        if not z_res.get("ok"):
            err_msg = (
                (z_res.get("error") or {}).get("message")
                if isinstance(z_res.get("error"), dict)
                else str(z_res.get("error") or "Zoho Journal failed.")
            )
            return {"ok": False, "error": err_msg}
        journal_id = str(z_res.get("zoho_id") or "") or None
        z_status = "stubbed" if z_res.get("stubbed") else "synced"
        # Non-cash reclass journal: invalidate ledger cache ONLY (never Owner Pulse sync!)
        zoho.invalidate_zoho_ledger_cache()

    alloc_kind = "pool_reclass" if mode == "vendor_pool" else "expense_reclass"
    src_type_val = (
        zoho_source_type
        if mode == "single_expense" and zoho_source_type in ("expense", "bill", "banktransaction")
        else ("expense" if mode == "single_expense" else None)
    )
    src_id_val = str(zoho_source_id) if mode == "single_expense" and zoho_source_id else None

    created_rows: list[dict[str, Any]] = []
    for idx, ln in enumerate(clean_lines):
        row_payload = {
            "id": str(uuid.uuid4()),
            "batch_id": batch_id,
            "allocation_kind": alloc_kind,
            "project_id": ln["project_id"],
            "vendor_id": resolved_vid,
            "party_name": resolved_party or None,
            "cost_bucket": ln["cost_bucket"],
            "allocation_date": clean_date,
            "amount_inr": ln["amount_inr"],
            "zoho_source_type": src_type_val,
            "zoho_source_id": src_id_val,
            "zoho_journal_id": journal_id,
            "zoho_sync_status": z_status,
            "zoho_reference_number": f"{base_ref}-L{idx}",
            "actor_person_id": actor_person_id,
            "source_channel": "web" if source_channel not in ("telegram", "system", "zoho_sync") else source_channel,
            "notes": ln["notes"] or (notes or "").strip()[:240] or None,
            "is_undone": False,
            "metadata": {"source_account_name": resolved_src_acc} if resolved_src_acc else {},
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        ins = sb.table("expense_allocations").insert(row_payload).execute().data
        created_rows.append(ins[0] if ins else row_payload)
        db_atomic.adjust_project_financial_caches(sb, ln["project_id"], cost_delta=ln["amount_inr"])

    if oh_amt > 0:
        oh_payload = {
            "id": str(uuid.uuid4()),
            "batch_id": batch_id,
            "allocation_kind": "overhead_dismissal",
            "project_id": None,
            "vendor_id": resolved_vid,
            "party_name": resolved_party or None,
            "cost_bucket": "overhead",
            "allocation_date": clean_date,
            "amount_inr": oh_amt,
            "zoho_source_type": src_type_val,
            "zoho_source_id": src_id_val,
            "zoho_journal_id": None,
            "zoho_sync_status": "not_applicable",
            "zoho_reference_number": f"{base_ref}-OH",
            "actor_person_id": actor_person_id,
            "source_channel": "web" if source_channel not in ("telegram", "system", "zoho_sync") else source_channel,
            "notes": (notes or "").strip()[:240] or "Workshop Overhead",
            "is_undone": False,
            "metadata": {},
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        ins_oh = sb.table("expense_allocations").insert(oh_payload).execute().data
        created_rows.append(ins_oh[0] if ins_oh else oh_payload)

    return {
        "ok": True,
        "batch_id": batch_id,
        "zoho_journal_id": journal_id,
        "allocations": created_rows,
        "total_inr": grand_total,
        "receipt": (
            f"Assigned {format_inr(site_total)} to {len(clean_lines)} site(s)"
            + (f" · {format_inr(oh_amt)} Overhead" if oh_amt > 0 else "")
        ),
    }


async def dismiss_expense_as_overhead(
    sb: Any,
    *,
    mode: str = "single_expense",
    vendor_key: str | None = None,
    vendor_id: str | None = None,
    party_name: str = "",
    zoho_source_type: str | None = None,
    zoho_source_id: str | None = None,
    amount_inr: float,
    allocation_date: str | None = None,
    notes: str = "",
    idempotency_key: str | None = None,
    actor_person_id: str | None = None,
) -> dict[str, Any]:
    """Mark an expense or pool remainder as Workshop Overhead (zero Zoho API calls)."""
    return await execute_site_expense_allocation_batch(
        sb,
        mode=mode,
        vendor_key=vendor_key,
        vendor_id=vendor_id,
        party_name=party_name,
        zoho_source_type=zoho_source_type,
        zoho_source_id=zoho_source_id,
        lines=[],
        overhead_amount_inr=amount_inr,
        allocation_date=allocation_date,
        notes=notes or "Marked Workshop Overhead",
        idempotency_key=idempotency_key,
        actor_person_id=actor_person_id,
        source_channel="web",
    )


async def void_site_expense_allocation(
    sb: Any,
    *,
    batch_id_or_id: str,
    actor_person_id: str | None = None,
) -> dict[str, Any]:
    """Void a retroactive expense allocation batch (deletes Zoho Journal & returns ₹ to pool)."""
    rows = (
        sb.table("expense_allocations")
        .select("*")
        .eq("batch_id", batch_id_or_id)
        .execute()
        .data
        or []
    )
    if not rows:
        rows = (
            sb.table("expense_allocations")
            .select("*")
            .eq("id", batch_id_or_id)
            .execute()
            .data
            or []
        )
    if not rows:
        return {"ok": False, "error": "Allocation not found."}

    active_rows = [r for r in rows if not r.get("is_undone")]
    if not active_rows:
        return {"ok": True, "already_undone": True, "receipt": "Already voided."}

    if any(r.get("allocation_kind") == "direct_site" for r in active_rows):
        return {
            "ok": False,
            "error": "Upfront direct-site expenses cannot be voided here — undo same-day in chat or edit in Zoho Books.",
        }

    journal_ids = list({str(r["zoho_journal_id"]).strip() for r in active_rows if r.get("zoho_journal_id")})
    for jid in journal_ids:
        z_res = await zoho.delete_zoho_financial_entry(zoho_id=jid, zoho_type="journal")
        if not z_res.get("ok"):
            return {"ok": False, "error": str(z_res.get("error") or "Failed deleting Zoho Journal.")}

    now_iso = datetime.now(timezone.utc).isoformat()
    total_reverted = 0.0
    for r in active_rows:
        sb.table("expense_allocations").update(
            {
                "is_undone": True,
                "undone_at": now_iso,
                "undone_by_person_id": actor_person_id,
                "updated_at": now_iso,
            }
        ).eq("id", r["id"]).execute()
        amt = float(r.get("amount_inr") or 0)
        total_reverted = round(total_reverted + amt, 2)
        if r.get("project_id") and amt > 0:
            db_atomic.adjust_project_financial_caches(sb, str(r["project_id"]), cost_delta=-amt)

    if journal_ids:
        zoho.invalidate_zoho_ledger_cache()

    return {
        "ok": True,
        "batch_id": active_rows[0].get("batch_id"),
        "total_reverted_inr": total_reverted,
        "receipt": f"↩️ Voided assignment ({format_inr(total_reverted)}) — returned to pool.",
    }
