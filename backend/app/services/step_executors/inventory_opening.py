"""Opening Inventory Balance helpers: supplier-isolated staging, duplicate invoice checks, safe undo & consolidated Zoho journal."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import re
from typing import Any

from app.services import zoho
from app.services.goal_primitives import IST, format_inr
from app.services.step_executors.common import sanitize_iso_date

_TWO_PLACES = Decimal("0.01")
_GENERIC_INV_NOS = frozenset({"", "auto", "na", "n/a", "none", "null", "-", "—"})


def _q2(val: Any) -> Decimal:
    return Decimal(str(val or 0)).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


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
    mov_rows = sb.table("inventory_movements").select("*").execute().data or []
    vendor_ids = {str(r["vendor_id"]) for r in mov_rows if r.get("vendor_id")}
    vendors_map: dict[str, str] = {}
    if vendor_ids:
        for v in sb.table("vendors").select("id,canonical_name").execute().data or []:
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
        arch_rows = (
            sb.table("historical_archive")
            .select("id,party_name,invoice_no,amount_inr,doc_date")
            .execute()
            .data
            or []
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
        await zoho.best_effort_sync_after_mutation(sb)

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

    if not has_newer and not qty_drifted and before_sku:
        sb.table("inventory_items").update(before_sku).eq("id", sku_id).execute()
        if snap.get("created_sku") and float(before_sku.get("on_hand_qty") or 0) == 0:
            sb.table("inventory_items").update({"is_active": False}).eq("id", sku_id).execute()
        return

    # Replay remaining active movements cleanly if they account for all remaining stock
    sum_other_qty = round(sum(float(r.get("qty_delta") or 0) for r in active_others), 2)
    target_qty = round(max(cur_qty - float(mov_row.get("qty_delta") or 0), 0.0), 2)
    if abs(sum_other_qty - target_qty) <= 0.005:
        qty = 0.0
        avg = 0.0
        last_rate = 0.0
        ordered = sorted(
            active_others,
            key=lambda r: (str(r.get("created_at") or ""), all_movs.index(r)),
        )
        for r in ordered:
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
        sb.table("inventory_items").update(
            {"on_hand_qty": qty, "avg_unit_cost_inr": avg, "last_purchase_rate_inr": last_rate}
        ).eq("id", sku_id).execute()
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
    sb.table("inventory_items").update(
        {"on_hand_qty": target_qty, "avg_unit_cost_inr": new_avg}
    ).eq("id", sku_id).execute()
