"""Opening Inventory Balance helpers: supplier-isolated staging, duplicate invoice checks, safe undo & consolidated Zoho journal."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import re
from typing import Any

from app.services import db_atomic, db_pagination, zoho
from app.services.goal_primitives import IST, format_inr
from app.services.step_executors.common import sanitize_iso_date

_TWO_PLACES = Decimal("0.01")
_GENERIC_INV_NOS = frozenset({"", "auto", "na", "n/a", "none", "null", "-", "—"})


def _q2(val: Any) -> Decimal:
    return Decimal(str(val or 0)).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def find_opening_movement_by_ref(sb: Any, reference_number: str | None) -> list[dict[str, Any]]:
    """Find active opening_balance movements matching metadata.source_ref."""
    if not reference_number:
        return []
    opening_rows = (
        sb.table("inventory_movements")
        .select("*")
        .eq("settlement_mode", "opening_balance")
        .execute()
        .data
        or []
    )
    return [
        r
        for r in opening_rows
        if not r.get("is_undone")
        and (r.get("metadata") or {}).get("source_ref") == reference_number
    ]


def maybe_deactivate_unused_opening_sku(
    sb: Any,
    sku_id: str,
    *,
    all_movs: list[dict[str, Any]] | None = None,
    exclude_mov_ids: set[str] | None = None,
) -> bool:
    """Auto-hide an Opening-created SKU if 0 qty, no Min Alert, and no remaining/non-opening history."""
    sku_rows = sb.table("inventory_items").select("*").eq("id", sku_id).limit(1).execute().data or []
    if not sku_rows:
        return False
    sku = sku_rows[0]
    if float(sku.get("on_hand_qty") or 0) > 0.005 or float(sku.get("min_stock_qty") or 0) > 0.005:
        return False

    movs = (
        all_movs
        if all_movs is not None
        else (sb.table("inventory_movements").select("*").eq("inventory_item_id", sku_id).execute().data or [])
    )
    excl = {str(x) for x in (exclude_mov_ids or set())}
    if any((not r.get("is_undone")) and (str(r.get("id")) not in excl) for r in movs):
        return False
    if any(str(r.get("settlement_mode") or "").lower() != "opening_balance" for r in movs):
        return False
    if not any(bool(((r.get("metadata") or {}).get("undo_snapshot") or {}).get("created_sku")) for r in movs):
        return False

    sb.table("inventory_items").update({"is_active": False}).eq("id", sku_id).execute()
    return True


def resolve_undo_target_rows(
    sb: Any, cur: dict[str, Any], *, scope: str | None = None
) -> list[dict[str, Any]]:
    """Determine whether an inventory Undo reverts one line or its entire batch."""
    zid = str(cur.get("zoho_txn_id") or "").strip()
    if zid and cur.get("zoho_sync_status") in ("synced", "stubbed"):
        effective = "batch"
    else:
        default_scope = "line" if cur.get("zoho_sync_status") == "opening_pending" else "batch"
        effective = (scope or default_scope).strip().lower()

    if effective == "line":
        return [cur]

    return [
        r
        for r in (
            sb.table("inventory_movements")
            .select("*")
            .eq("batch_id", cur["batch_id"])
            .execute()
            .data
            or []
        )
        if not r.get("is_undone")
    ]


def _replay_movements_for_sku(
    ordered_active: list[dict[str, Any]],
    *,
    base_qty: float,
    base_avg: float,
    base_last_rate: float,
    weighted_avg_fn: Any,
    issue_cost_fn: Any,
) -> tuple[float, float, float]:
    qty = round(base_qty, 2)
    avg = round(base_avg, 2) if qty > 0 else 0.0
    last_rate = round(base_last_rate, 2)
    for r in ordered_active:
        qd = float(r.get("qty_delta") or 0)
        ur = r.get("unit_rate_inr")
        if r.get("movement_type") == "stock_load":
            if r.get("zoho_sync_status") == "rate_pending" or ur is None:
                qty = round(qty + qd, 2)
            else:
                qty, avg, _ = weighted_avg_fn(qty, avg, qd, float(ur))
                last_rate = round(float(ur), 2)
        elif r.get("movement_type") == "customer_attribution" or qd < 0:
            qty, avg, _ = issue_cost_fn(qty, avg, abs(qd))
        else:
            r_use = float(ur) if ur is not None else (avg if avg > 0 else last_rate)
            qty, avg, _ = weighted_avg_fn(qty, avg, qd, r_use)
    if qty <= 0.005:
        qty = 0.0
        avg = 0.0
        if not ordered_active:
            last_rate = 0.0
    return qty, avg, last_rate


def apply_direct_opening_count_edit(
    sb: Any,
    *,
    sku: dict[str, Any],
    target_qty: float,
    notes: str | None,
    actor_person_id: str | None,
    weighted_avg_fn: Any,
    issue_cost_fn: Any,
) -> dict[str, Any] | None:
    """Edit/void pending opening_balance stock_load rows in-place without creating count_adjust rows."""
    sku_id = str(sku["id"])
    raw_movs = sb.table("inventory_movements").select("*").eq("inventory_item_id", sku_id).execute().data or []
    ordered_all = sorted(
        raw_movs,
        key=lambda r: (str(r.get("created_at") or ""), raw_movs.index(r)),
    )
    active_movs = [r for r in ordered_all if not r.get("is_undone")]
    pending_loads = [
        r for r in active_movs
        if r.get("zoho_sync_status") == "opening_pending" and r.get("movement_type") == "stock_load"
    ]
    pending_adjusts = [
        r for r in active_movs
        if r.get("zoho_sync_status") == "opening_pending" and r.get("movement_type") == "count_adjust"
    ]

    old_qty = round(float(sku.get("on_hand_qty") or 0), 2)
    pending_net = round(sum(float(r.get("qty_delta") or 0) for r in [*pending_loads, *pending_adjusts]), 2)
    base_locked = round(max(old_qty - pending_net, 0.0), 2)
    if not pending_loads or target_qty < base_locked - 1e-6:
        return None

    desired_pending = round(target_qty - base_locked, 2)
    now_iso = datetime.now(timezone.utc).isoformat()
    undone_ids: set[str] = set()
    updated_rows: dict[str, dict[str, Any]] = {}

    for adj in pending_adjusts:
        sb.table("inventory_movements").update(
            {"is_undone": True, "undone_at": now_iso, "undone_by_person_id": actor_person_id}
        ).eq("id", adj["id"]).execute()
        undone_ids.add(str(adj["id"]))

    current_loads_qty = round(sum(float(r.get("qty_delta") or 0) for r in pending_loads), 2)
    clean_note = (notes or "").strip()

    def _effective_rate(row: dict[str, Any], q_val: float) -> float:
        if row.get("unit_rate_inr") is not None:
            return float(row["unit_rate_inr"])
        if q_val > 0 and row.get("total_inr") is not None:
            return round(float(row["total_inr"]) / q_val, 2)
        return float(sku.get("avg_unit_cost_inr") or sku.get("last_purchase_rate_inr") or 0)

    def _append_note_patch(row: dict[str, Any], patch: dict[str, Any]) -> None:
        if not clean_note:
            return
        old_n = str(row.get("notes") or "").strip()
        if clean_note.lower() not in old_n.lower():
            patch["notes"] = f"{old_n} · {clean_note}" if old_n else clean_note

    if desired_pending <= 0.005:
        for r in pending_loads:
            sb.table("inventory_movements").update(
                {"is_undone": True, "undone_at": now_iso, "undone_by_person_id": actor_person_id}
            ).eq("id", r["id"]).execute()
            undone_ids.add(str(r["id"]))
    elif desired_pending < current_loads_qty - 0.005:
        to_reduce = round(current_loads_qty - desired_pending, 2)
        for r in pending_loads:
            if to_reduce <= 0.005:
                break
            rq = round(float(r.get("qty_delta") or 0), 2)
            if rq <= to_reduce + 0.005:
                sb.table("inventory_movements").update(
                    {"is_undone": True, "undone_at": now_iso, "undone_by_person_id": actor_person_id}
                ).eq("id", r["id"]).execute()
                undone_ids.add(str(r["id"]))
                to_reduce = round(to_reduce - rq, 2)
            else:
                new_rq = round(rq - to_reduce, 2)
                ur = _effective_rate(r, rq)
                meta = dict(r.get("metadata") or {})
                meta.setdefault("original_invoice_qty", rq)
                patch: dict[str, Any] = {
                    "qty_delta": new_rq,
                    "unit_rate_inr": round(ur, 2),
                    "total_inr": round(new_rq * ur, 2),
                    "metadata": meta,
                }
                _append_note_patch(r, patch)
                sb.table("inventory_movements").update(patch).eq("id", r["id"]).execute()
                updated_rows[str(r["id"])] = {**r, **patch}
                to_reduce = 0.0
    elif desired_pending > current_loads_qty + 0.005:
        add_q = round(desired_pending - current_loads_qty, 2)
        r = pending_loads[-1]
        rq = round(float(r.get("qty_delta") or 0), 2)
        new_rq = round(rq + add_q, 2)
        ur = _effective_rate(r, rq)
        meta = dict(r.get("metadata") or {})
        meta.setdefault("original_invoice_qty", rq)
        patch = {
            "qty_delta": new_rq,
            "unit_rate_inr": round(ur, 2),
            "total_inr": round(new_rq * ur, 2),
            "metadata": meta,
        }
        _append_note_patch(r, patch)
        sb.table("inventory_movements").update(patch).eq("id", r["id"]).execute()
        updated_rows[str(r["id"])] = {**r, **patch}

    remaining_active = [
        updated_rows.get(str(r["id"]), r)
        for r in active_movs
        if str(r["id"]) not in undone_ids
    ]
    sum_active_qty = round(sum(float(r.get("qty_delta") or 0) for r in remaining_active), 2)
    pre_ledger_qty = round(max(target_qty - sum_active_qty, 0.0), 2)
    new_qty, new_avg, new_last = _replay_movements_for_sku(
        remaining_active,
        base_qty=pre_ledger_qty,
        base_avg=float(sku.get("avg_unit_cost_inr") or 0),
        base_last_rate=float(sku.get("last_purchase_rate_inr") or 0),
        weighted_avg_fn=weighted_avg_fn,
        issue_cost_fn=issue_cost_fn,
    )
    db_atomic.apply_inventory_stock_movement(
        sb,
        sku_id=sku_id,
        mode="direct_set",
        target_qty=new_qty,
        target_avg=new_avg,
        target_last=new_last,
    )

    deactivated = maybe_deactivate_unused_opening_sku(sb, sku_id)
    receipt = (
        f"🗑️ Removed *{sku['name']}* from Opening Stock"
        if new_qty <= 0.005
        else f"🏗️ Updated Opening Qty *{sku['name']}*: {old_qty:g} → *{new_qty:g} {sku['unit']}*"
    )
    return {
        "ok": True,
        "edited_in_place": True,
        "sku_deactivated": deactivated,
        "delta": round(new_qty - old_qty, 2),
        "new_on_hand_qty": new_qty,
        "receipt": receipt,
    }


def normalize_invoice_no(raw: str | None) -> str:
    """Normalize an invoice/bill number for duplicate detection across formatting differences."""
    txt = str(raw or "").strip()
    if txt.lower() in _GENERIC_INV_NOS:
        return ""
    return re.sub(r"[^A-Z0-9]", "", txt.upper())


def _norm_supplier_key(raw: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", str(raw or "").strip().lower())


def build_opening_notes(
    supplier_name: str | None,
    invoice_date: str | None,
    notes: str | None,
) -> str | None:
    """Format plain-text opening stock notes preserving supplier/date without touching vendors."""
    parts: list[str] = []
    if supplier_name and supplier_name.strip():
        parts.append(f"Supplier: {supplier_name.strip()}")
    if invoice_date and invoice_date.strip():
        parts.append(f"Bill Date: {invoice_date.strip()}")
    if notes and notes.strip():
        clean_n = notes.strip()
        if not any(clean_n.lower() in p.lower() for p in parts):
            parts.append(clean_n)
    return " · ".join(parts) if parts else None


def check_duplicate_opening_invoice(
    sb: Any,
    *,
    invoice_no: str | None,
    supplier_name: str | None = None,
    total_inr: float | None = None,
) -> dict[str, Any] | None:
    """Detect duplicate invoice numbers across active inventory_movements and historical_archive."""
    norm_inv = normalize_invoice_no(invoice_no)
    if not norm_inv:
        return None

    clean_sup = _norm_supplier_key(supplier_name)
    mov_rows = db_pagination.fetch_all_rows(
        lambda: (
            sb.table("inventory_movements")
            .select("id,batch_id,vendor_id,invoice_no,total_inr,created_at,is_undone,metadata")
            .eq("is_undone", False)
            .not_.is_("invoice_no", "null")
            .order("id")
        )
    )
    vendor_ids = sorted({str(r["vendor_id"]) for r in mov_rows if r.get("vendor_id")})
    vendors_map: dict[str, str] = {}
    for start in range(0, len(vendor_ids), 200):
        chunk = vendor_ids[start : start + 200]
        for v in (
            sb.table("vendors").select("id,canonical_name").in_("id", chunk).execute().data
            or []
        ):
            vendors_map[str(v["id"])] = str(v.get("canonical_name") or "")

    batches: dict[str, list[dict[str, Any]]] = {}
    for r in mov_rows:
        if r.get("is_undone"):
            continue
        if normalize_invoice_no(r.get("invoice_no")) != norm_inv:
            continue
        bid = str(r.get("batch_id") or r.get("id") or "")
        batches.setdefault(bid, []).append(r)

    for bid, rows in batches.items():
        batch_total = round(sum(float(x.get("total_inr") or 0) for x in rows), 2)
        first = rows[0]
        meta = first.get("metadata") or {}
        batch_sup = (
            str(meta.get("opening_supplier_name") or "").strip()
            or vendors_map.get(str(first.get("vendor_id") or ""), "")
        )
        batch_sup_key = _norm_supplier_key(batch_sup)
        sup_match = (
            not clean_sup
            or not batch_sup_key
            or clean_sup in batch_sup_key
            or batch_sup_key in clean_sup
        )
        amt_match = total_inr is not None and abs(batch_total - float(total_inr)) < 1.0
        if sup_match or amt_match:
            return {
                "source": "inventory_movements",
                "batch_id": bid,
                "invoice_no": first.get("invoice_no") or invoice_no,
                "supplier_name": batch_sup or None,
                "total_inr": batch_total,
                "created_at": first.get("created_at"),
                "line_count": len(rows),
            }

    try:
        arch_rows = db_pagination.fetch_all_rows(
            lambda: (
                sb.table("historical_archive")
                .select("id,party_name,invoice_no,amount_inr,doc_date")
                .not_.is_("invoice_no", "null")
                .order("id")
            )
        )
        for ar in arch_rows:
            if normalize_invoice_no(ar.get("invoice_no")) != norm_inv:
                continue
            ar_sup = str(ar.get("party_name") or "").strip()
            ar_sup_key = _norm_supplier_key(ar_sup)
            ar_amt = float(ar.get("amount_inr") or 0)
            sup_match = (
                not clean_sup
                or not ar_sup_key
                or clean_sup in ar_sup_key
                or ar_sup_key in clean_sup
            )
            amt_match = total_inr is not None and abs(ar_amt - float(total_inr)) < 1.0
            if sup_match or amt_match:
                return {
                    "source": "historical_archive",
                    "invoice_no": ar.get("invoice_no") or invoice_no,
                    "supplier_name": ar_sup or None,
                    "total_inr": round(ar_amt, 2),
                    "created_at": ar.get("doc_date"),
                }
    except Exception:
        pass

    return None


def validate_opening_duplicate_error(
    sb: Any,
    *,
    invoice_no: str | None,
    supplier_name: str | None,
    total_inr: float,
) -> dict[str, Any] | None:
    """Return a validation_400 payload if an opening invoice duplicates an existing record."""
    dup = check_duplicate_opening_invoice(
        sb, invoice_no=invoice_no, supplier_name=supplier_name, total_inr=total_inr
    )
    if not dup:
        return None
    return {
        "ok": False,
        "error_kind": "validation_400",
        "error": {
            "code": "DUPLICATE_OPENING_INVOICE",
            "message": (
                f"Invoice '{dup.get('invoice_no')}' "
                f"({dup.get('supplier_name') or 'Opening'}, {format_inr(float(dup.get('total_inr') or 0))}) "
                f"is already loaded in {dup['source']}."
            ),
            "duplicate": dup,
        },
    }


def compute_opening_pending_summary(
    sb: Any, *, raw_rows: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Summarize all unposted opening_pending inventory movements using exact Decimal math."""
    if raw_rows is None:
        raw_rows = (
            sb.table("inventory_movements")
            .select("*")
            .eq("zoho_sync_status", "opening_pending")
            .order("created_at", desc=False)
            .execute()
            .data
            or []
        )
    pending_rows = [r for r in raw_rows if not r.get("is_undone")]

    gross_loaded = Decimal("0.00")
    adjustments = Decimal("0.00")
    net_total = Decimal("0.00")
    batch_ids: set[str] = set()
    movement_ids: list[str] = []
    sku_acc: dict[str, dict[str, Any]] = {}

    for r in pending_rows:
        movement_ids.append(str(r["id"]))
        if r.get("batch_id"):
            batch_ids.add(str(r["batch_id"]))
        qty_d = _q2(r.get("qty_delta") or 0)
        tot_d = _q2(r.get("total_inr") or 0)
        signed_tot = tot_d if qty_d >= Decimal("0.00") else -tot_d
        net_total += signed_tot
        if r.get("movement_type") == "count_adjust":
            adjustments += signed_tot
        else:
            gross_loaded += signed_tot

        key = str(r.get("inventory_item_id") or r.get("material_label") or r["id"])
        if key not in sku_acc:
            sku_acc[key] = {
                "inventory_item_id": r.get("inventory_item_id"),
                "name": str(r.get("material_label") or "Material"),
                "unit": str(r.get("unit") or "pcs"),
                "net_qty": Decimal("0.00"),
                "net_value_inr": Decimal("0.00"),
            }
        sku_acc[key]["net_qty"] += qty_d
        sku_acc[key]["net_value_inr"] += signed_tot

    breakdown = [
        {
            "inventory_item_id": v["inventory_item_id"],
            "name": v["name"],
            "unit": v["unit"],
            "net_qty": float(v["net_qty"].quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
            "net_value_inr": float(v["net_value_inr"].quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
        }
        for v in sorted(sku_acc.values(), key=lambda x: str(x["name"]).lower())
    ]

    return {
        "movement_count": len(pending_rows),
        "batch_count": len(batch_ids),
        "gross_loaded_inr": float(gross_loaded.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
        "adjustments_inr": float(adjustments.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
        "net_opening_value_inr": float(net_total.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
        "sku_breakdown": breakdown,
        "movement_ids": movement_ids,
        "rows": pending_rows,
    }


async def post_opening_balance_to_zoho(
    sb: Any,
    *,
    journal_date: str | None = None,
    notes: str | None = None,
    actor_person_id: str | None = None,
) -> dict[str, Any]:
    """Post all pending Opening Inventory entries as one consolidated Zoho Manual Journal."""
    summary = compute_opening_pending_summary(sb)
    pending_rows = summary["rows"]
    if not pending_rows:
        return {
            "ok": False,
            "error_kind": "validation_400",
            "error": {"message": "No pending Opening Inventory entries to post to Zoho."},
        }

    clean_date = sanitize_iso_date(journal_date) or datetime.now(IST).date().isoformat()
    net_amount = float(summary["net_opening_value_inr"])
    now_iso = datetime.now(timezone.utc).isoformat()

    if abs(net_amount) < 0.005:
        for r in pending_rows:
            meta = dict(r.get("metadata") or {})
            meta.update(
                {
                    "opening_posted_at": now_iso,
                    "opening_journal_date": clean_date,
                    "opening_posted_by": actor_person_id,
                    "opening_batch_net_inr": 0.0,
                }
            )
            sb.table("inventory_movements").update(
                {"zoho_sync_status": "not_applicable", "metadata": meta}
            ).eq("id", r["id"]).eq("zoho_sync_status", "opening_pending").execute()
        return {
            "ok": True,
            "movement_count": summary["movement_count"],
            "batch_count": summary["batch_count"],
            "amount_inr": 0.0,
            "journal_date": clean_date,
            "zoho_id": None,
            "zoho_type": None,
            "zoho_sync_status": "not_applicable",
            "receipt": "Zero net Opening Inventory entries cleared without a Zoho journal.",
        }

    sorted_ids = ",".join(sorted(summary["movement_ids"]))
    digest = hashlib.sha1(sorted_ids.encode("utf-8")).hexdigest()[:12].upper()
    ref_no = f"INV-OPEN-{digest}"
    direction = "opening_balance_debit" if net_amount > 0 else "opening_balance_credit"
    j_notes = (notes or "").strip() or (
        f"Consolidated Opening Inventory ({summary['batch_count']} batch(es), {summary['movement_count']} line(s))"
    )

    zoho_res = await zoho.push_inventory_journal_to_zoho(
        sb,
        amount_inr=abs(net_amount),
        direction=direction,
        reference_number=ref_no,
        journal_date=clean_date,
        notes=j_notes,
    )
    if not zoho_res.get("ok"):
        return zoho_res

    z_status = "stubbed" if zoho_res.get("stubbed") else "synced"
    zid = zoho_res.get("zoho_id")
    for idx, r in enumerate(pending_rows):
        line_ref = ref_no if idx == 0 else f"{ref_no}-L{idx}"
        meta = dict(r.get("metadata") or {})
        meta.update(
            {
                "opening_posted_at": now_iso,
                "opening_journal_date": clean_date,
                "opening_posted_by": actor_person_id,
                "opening_batch_net_inr": net_amount,
            }
        )
        sb.table("inventory_movements").update(
            {
                "zoho_sync_status": z_status,
                "zoho_txn_type": "journal",
                "zoho_txn_id": zid,
                "zoho_reference_number": line_ref,
                "metadata": meta,
            }
        ).eq("id", r["id"]).eq("zoho_sync_status", "opening_pending").execute()

    if not zoho_res.get("stubbed"):
        zoho.invalidate_zoho_ledger_cache()

    return {
        "ok": True,
        "movement_count": summary["movement_count"],
        "batch_count": summary["batch_count"],
        "amount_inr": net_amount,
        "journal_date": clean_date,
        "zoho_id": zid,
        "zoho_type": "journal",
        "zoho_sync_status": z_status,
        "reference_number": ref_no,
        "receipt": (
            f"📒 Posted Consolidated Opening Inventory ({format_inr(net_amount)}) "
            f"→ Zoho Journal (`{clean_date}`)"
        ),
    }


def recompute_sku_after_movement_undo(
    sb: Any,
    sku_id: str,
    mov_row: dict[str, Any],
    snap: dict[str, Any],
    *,
    weighted_avg_fn: Any,
    issue_cost_fn: Any,
) -> None:
    """Restore or recompute SKU on_hand_qty & avg_unit_cost_inr safely when undoing an older movement."""
    sku_rows = sb.table("inventory_items").select("*").eq("id", sku_id).limit(1).execute().data or []
    if not sku_rows:
        return
    sku = sku_rows[0]
    before_sku = snap.get("before_sku") or {}

    all_movs = (
        sb.table("inventory_movements")
        .select("*")
        .eq("inventory_item_id", sku_id)
        .execute()
        .data
        or []
    )
    active_others = [
        r for r in all_movs if not r.get("is_undone") and str(r.get("id")) != str(mov_row.get("id"))
    ]

    mov_ts = str(mov_row.get("created_at") or "")
    mov_idx = next(
        (i for i, r in enumerate(all_movs) if str(r.get("id")) == str(mov_row.get("id"))),
        -1,
    )
    has_newer = any(
        (
            (r.get("created_at") and mov_ts and str(r["created_at"]) > mov_ts)
            or (
                (not r.get("created_at") or not mov_ts)
                and mov_idx >= 0
                and all_movs.index(r) > mov_idx
            )
        )
        for r in active_others
    )
    cur_qty = float(sku.get("on_hand_qty") or 0)
    expected_after = float(before_sku.get("on_hand_qty") or 0) + float(mov_row.get("qty_delta") or 0)
    qty_drifted = abs(cur_qty - expected_after) > 0.005

    mov_id = str(mov_row.get("id") or "")
    if not has_newer and not qty_drifted and before_sku:
        db_atomic.apply_inventory_stock_movement(
            sb,
            sku_id=sku_id,
            mode="direct_set",
            target_qty=float(before_sku.get("on_hand_qty") or 0),
            target_avg=float(before_sku.get("avg_unit_cost_inr") or 0),
            target_last=float(before_sku.get("last_purchase_rate_inr") or 0),
        )
        if str(mov_row.get("settlement_mode") or "").lower() == "opening_balance":
            maybe_deactivate_unused_opening_sku(sb, sku_id, all_movs=all_movs, exclude_mov_ids={mov_id})
        elif snap.get("created_sku") and float(before_sku.get("on_hand_qty") or 0) == 0:
            sb.table("inventory_items").update({"is_active": False}).eq("id", sku_id).execute()
        return

    # Replay remaining active movements cleanly if they account for all remaining stock
    sum_other_qty = round(sum(float(r.get("qty_delta") or 0) for r in active_others), 2)
    target_qty = round(max(cur_qty - float(mov_row.get("qty_delta") or 0), 0.0), 2)
    if abs(sum_other_qty - target_qty) <= 0.005:
        ordered = sorted(
            active_others,
            key=lambda r: (str(r.get("created_at") or ""), all_movs.index(r)),
        )
        qty, avg, last_rate = _replay_movements_for_sku(
            ordered,
            base_qty=0.0,
            base_avg=0.0,
            base_last_rate=0.0,
            weighted_avg_fn=weighted_avg_fn,
            issue_cost_fn=issue_cost_fn,
        )
        db_atomic.apply_inventory_stock_movement(
            sb,
            sku_id=sku_id,
            mode="direct_set",
            target_qty=qty,
            target_avg=avg,
            target_last=last_rate,
        )
        maybe_deactivate_unused_opening_sku(sb, sku_id, all_movs=all_movs, exclude_mov_ids={mov_id})
        return

    # Fallback value-delta adjustment when SKU had pre-ledger baseline stock
    cur_avg = float(sku.get("avg_unit_cost_inr") or 0)
    qd = float(mov_row.get("qty_delta") or 0)
    mov_tot = float(mov_row.get("total_inr") or 0)
    signed_val = mov_tot if qd >= 0 else -mov_tot
    if target_qty <= 0:
        new_avg = 0.0
    else:
        rem_val = max((cur_qty * cur_avg) - signed_val, 0.0)
        new_avg = round(rem_val / target_qty, 2)
    db_atomic.apply_inventory_stock_movement(
        sb,
        sku_id=sku_id,
        mode="direct_set",
        target_qty=target_qty,
        target_avg=new_avg,
    )
    maybe_deactivate_unused_opening_sku(sb, sku_id, all_movs=all_movs, exclude_mov_ids={mov_id})
