"""Pure pricing, receivable fallback, and per-order inventory valuation helpers."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Callable

from app.services.goal_primitives import IST

_TWO_PLACES = Decimal("0.01")
CONFIRMED_RECEIVABLE_STAGES = frozenset(
    {"site_sizing_boq", "execution", "completed", "on_hold"}
)


def _d2(val: Any) -> Decimal:
    return Decimal(str(val or 0)).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def compute_item_line_total(quantity: Any, unit_price_inr: Any) -> float | None:
    """Return rounded quantity * unit_price_inr when unit_price_inr is set, else None."""
    if unit_price_inr is None or unit_price_inr == "":
        return None
    raw_q = 1.0 if quantity in (None, "") else quantity
    qty_d = _d2(raw_q)
    if qty_d <= Decimal("0.00"):
        qty_d = Decimal("1.00")
    price_d = _d2(unit_price_inr)
    if price_d < Decimal("0.00"):
        price_d = Decimal("0.00")
    return float((qty_d * price_d).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP))


def enrich_project_item_pricing(item: dict[str, Any]) -> dict[str, Any]:
    """Attach normalized quantity, unit_price_inr, and line_total_inr onto a project_items row."""
    raw_q = item.get("quantity")
    qty = round(float(1.0 if raw_q in (None, "") else raw_q), 2)
    if qty <= 0:
        qty = 1.0
    raw_p = item.get("unit_price_inr")
    unit_price = round(max(float(raw_p), 0.0), 2) if raw_p not in (None, "") else None
    line_total = compute_item_line_total(qty, unit_price)
    return {
        **item,
        "quantity": qty,
        "unit_price_inr": unit_price,
        "line_total_inr": line_total,
    }


def summarize_order_pricing(
    quoted_total: Any, items: list[dict[str, Any]] | None
) -> dict[str, Any]:
    """Compute per-order item pricing sum, effective receivable total, and payment guard flags."""
    quoted = round(max(float(quoted_total or 0.0), 0.0), 2)
    item_list = list(items or [])
    total_items_count = len(item_list)
    priced_items_count = 0
    items_sum = Decimal("0.00")
    for it in item_list:
        lt = compute_item_line_total(it.get("quantity"), it.get("unit_price_inr"))
        if lt is not None:
            priced_items_count += 1
            items_sum += _d2(lt)

    items_total_inr = float(items_sum.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP))
    if quoted > 0:
        effective_order_total = quoted
        order_total_source = "quoted"
    elif priced_items_count > 0:
        effective_order_total = items_total_inr
        order_total_source = "items_sum"
    else:
        effective_order_total = 0.0
        order_total_source = "unset"

    is_items_pricing_partial = 0 < priced_items_count < total_items_count
    can_auto_complete_payment = (quoted > 0) or (
        total_items_count > 0 and priced_items_count == total_items_count
    )
    items_vs_quoted_diff_inr = (
        round(items_total_inr - quoted, 2)
        if (quoted > 0 and priced_items_count > 0)
        else 0.0
    )
    return {
        "quoted_total": quoted,
        "items_total_inr": items_total_inr,
        "effective_order_total": effective_order_total,
        "order_total_source": order_total_source,
        "priced_items_count": priced_items_count,
        "total_items_count": total_items_count,
        "is_items_pricing_partial": is_items_pricing_partial,
        "can_auto_complete_payment": can_auto_complete_payment,
        "items_vs_quoted_diff_inr": items_vs_quoted_diff_inr,
    }


def enrich_pnl_row_with_item_fallback(
    row: dict[str, Any], items: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Ensure a v_project_pnl row carries effective_order_total and fallback-aware balance_pending."""
    if row.get("order_total_source") in ("quoted", "items_sum", "unset") and row.get("effective_order_total") is not None:
        eff_total = round(float(row.get("effective_order_total") or 0.0), 2)
        items_total = round(float(row.get("items_total_inr") or 0.0), 2)
        source = str(row["order_total_source"])
        priced_cnt = int(row.get("priced_items_count") or 0)
        total_cnt = int(row.get("total_items_count") or 0)
        quoted = round(float(row.get("quoted_total") or 0.0), 2)
        rev_raw = row.get("total_revenue")
        if rev_raw is None:
            rev_raw = row.get("received_total") if row.get("received_total") is not None else row.get("paid_cache_inr")
        bal = (
            round(float(row["balance_pending"]), 2)
            if row.get("balance_pending") is not None
            else round(max(eff_total - float(rev_raw or 0.0), 0.0), 2)
        )
        return {
            **row,
            "quoted_total": quoted,
            "items_total_inr": items_total,
            "effective_order_total": eff_total,
            "order_total_source": source,
            "priced_items_count": priced_cnt,
            "total_items_count": total_cnt,
            "is_items_pricing_partial": 0 < priced_cnt < total_cnt,
            "can_auto_complete_payment": (quoted > 0) or (total_cnt > 0 and priced_cnt == total_cnt),
            "balance_pending": bal,
        }

    pricing = summarize_order_pricing(row.get("quoted_total"), items)
    rev_raw = row.get("total_revenue")
    if rev_raw is None:
        rev_raw = row.get("received_total") if row.get("received_total") is not None else row.get("paid_cache_inr")
    if rev_raw is not None:
        bal = round(max(pricing["effective_order_total"] - float(rev_raw or 0.0), 0.0), 2)
    elif pricing["order_total_source"] == "quoted" and row.get("balance_pending") is not None:
        bal = round(max(float(row["balance_pending"]), 0.0), 2)
    else:
        bal = pricing["effective_order_total"]

    return {
        **row,
        **pricing,
        "balance_pending": bal,
    }


def is_item_upsert_price_gated(
    slots: dict[str, Any], before_row: dict[str, Any] | None = None
) -> bool:
    """Return True when item_upsert_or_move sets, changes, or clears a ₹ unit price."""
    if str(slots.get("operation_kind") or "") != "item_upsert_or_move":
        return False
    row = before_row or {}
    if slots.get("clear_unit_price"):
        return row.get("unit_price_inr") is not None
    raw_p = slots.get("unit_price_inr")
    if raw_p is None or raw_p == "":
        return False
    new_p = round(max(float(raw_p), 0.0), 2)
    old_p = row.get("unit_price_inr")
    if old_p is None:
        return True
    return new_p != round(float(old_p), 2)


def _enrich_movement_row(
    mv: dict[str, Any],
    *,
    project_code: str | None,
    customer_name: str | None,
    item_names: dict[str, str],
    cat_labels: dict[str, str],
    vendors: dict[str, dict[str, Any]],
    accounts: dict[str, dict[str, Any]],
    is_same_day_fn: Callable[[Any], bool] | None,
) -> dict[str, Any]:
    vend = vendors.get(mv.get("vendor_id") or "")
    acc = accounts.get(mv.get("payment_account_id") or "")
    qty_abs = round(abs(float(mv.get("qty_delta") or 0.0)), 2)
    is_rp = mv.get("zoho_sync_status") == "rate_pending" or mv.get("total_inr") is None
    unit_rate = None if is_rp or mv.get("unit_rate_inr") is None else round(float(mv["unit_rate_inr"]), 2)
    total_inr = None if is_rp else round(float(mv["total_inr"]), 2)
    can_undo = (
        not mv.get("is_undone")
        and mv.get("zoho_sync_status") != "opening_pending"
        and (is_same_day_fn(mv.get("created_at")) if is_same_day_fn else False)
    )
    iid = mv.get("item_id")
    return {
        **mv,
        "qty_abs": qty_abs,
        "unit_rate_inr": unit_rate,
        "total_inr": total_inr,
        "is_rate_pending": bool(is_rp),
        "category_label": cat_labels.get(mv.get("category") or "", mv.get("category") or "Ply / Wood"),
        "project_code": project_code,
        "customer_name": customer_name,
        "item_name": item_names.get(iid, "Order-Wide") if iid else "Order-Wide",
        "vendor_name": vend.get("canonical_name") if vend else None,
        "account_name": acc.get("display_name") if acc else None,
        "can_undo": can_undo,
    }


def build_order_inventory_summary(
    *,
    project_id: str,
    project_code: str | None = None,
    customer_name: str | None = None,
    materials: list[dict[str, Any]],
    movements: list[dict[str, Any]],
    inventory_items: list[dict[str, Any]],
    item_names: dict[str, str] | None = None,
    cat_labels: dict[str, str] | None = None,
    vendors: dict[str, dict[str, Any]] | None = None,
    accounts: dict[str, dict[str, Any]] | None = None,
    is_same_day_fn: Callable[[Any], bool] | None = None,
) -> dict[str, Any]:
    """Build per-material pricing and bottom actual inventory totals for a single order."""
    from app.services.step_executors.inventory_matching import match_inventory_sku

    inames = item_names or {}
    clabels = cat_labels or {}
    vmap = vendors or {}
    amap = accounts or {}

    order_movs = [
        mv
        for mv in (movements or [])
        if str(mv.get("project_id") or "") == str(project_id)
        and not mv.get("is_undone")
        and mv.get("movement_type") in ("customer_attribution", "direct_order_receipt")
    ]
    enriched_movs = [
        _enrich_movement_row(
            mv,
            project_code=project_code,
            customer_name=customer_name,
            item_names=inames,
            cat_labels=clabels,
            vendors=vmap,
            accounts=amap,
            is_same_day_fn=is_same_day_fn,
        )
        for mv in order_movs
    ]

    actual_total_d = Decimal("0.00")
    rate_pending_count = 0
    movs_by_mat: dict[str, list[dict[str, Any]]] = {}
    mat_ids = {str(m["id"]) for m in (materials or []) if m.get("id")}
    unlinked_movements: list[dict[str, Any]] = []

    for mv in enriched_movs:
        if mv["is_rate_pending"]:
            rate_pending_count += 1
        else:
            actual_total_d += _d2(mv["total_inr"])
        mid = str(mv.get("item_material_id") or "")
        if mid and mid in mat_ids:
            movs_by_mat.setdefault(mid, []).append(mv)
        else:
            unlinked_movements.append(mv)

    estimated_total_d = Decimal("0.00")
    estimated_lines_count = 0
    unpriced_lines_count = 0
    enriched_materials: list[dict[str, Any]] = []
    material_pricing_by_id: dict[str, dict[str, Any]] = {}

    for m in materials or []:
        mid = str(m.get("id") or "")
        linked = movs_by_mat.get(mid, [])
        qty_m = round(float(m.get("quantity") or 0.0), 2)
        cat_code = m.get("category") or "ply_wood"
        item_label = inames.get(m.get("item_id") or "", "Order-Wide") if m.get("item_id") else "Order-Wide"

        if linked:
            actual_qty = round(sum(float(mv["qty_abs"]) for mv in linked), 2)
            priced_movs = [mv for mv in linked if not mv["is_rate_pending"]]
            has_rp = any(mv["is_rate_pending"] for mv in linked)
            if priced_movs:
                actual_cost = float(sum((_d2(mv["total_inr"]) for mv in priced_movs), Decimal("0.00")).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP))
                priced_qty = round(sum(float(mv["qty_abs"]) for mv in priced_movs), 2)
                eff_rate = round(actual_cost / priced_qty, 2) if priced_qty > 0 else None
                price_source = "actual"
            else:
                actual_cost = None
                eff_rate = None
                price_source = "rate_pending"
            pricing = {
                "price_source": price_source,
                "actual_cost_inr": actual_cost,
                "actual_qty": actual_qty,
                "effective_unit_rate_inr": eff_rate,
                "estimated_unit_rate_inr": None,
                "estimated_cost_inr": None,
                "matched_sku_id": m.get("inventory_item_id"),
                "has_rate_pending": has_rp,
                "movements": linked,
            }
        else:
            sku = match_inventory_sku(
                None,
                m.get("inventory_item_id") or m.get("material_name"),
                items_cache=inventory_items,
            )
            avg_cost = round(float(sku.get("avg_unit_cost_inr") or 0.0), 2) if sku else 0.0
            if sku and avg_cost > 0:
                est_cost = float((_d2(qty_m) * _d2(avg_cost)).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP))
                estimated_total_d += _d2(est_cost)
                estimated_lines_count += 1
                pricing = {
                    "price_source": "estimate",
                    "actual_cost_inr": None,
                    "actual_qty": 0.0,
                    "effective_unit_rate_inr": None,
                    "estimated_unit_rate_inr": avg_cost,
                    "estimated_cost_inr": est_cost,
                    "matched_sku_id": sku.get("id"),
                    "has_rate_pending": False,
                    "movements": [],
                }
            else:
                unpriced_lines_count += 1
                pricing = {
                    "price_source": "unpriced",
                    "actual_cost_inr": None,
                    "actual_qty": 0.0,
                    "effective_unit_rate_inr": None,
                    "estimated_unit_rate_inr": None,
                    "estimated_cost_inr": None,
                    "matched_sku_id": sku.get("id") if sku else m.get("inventory_item_id"),
                    "has_rate_pending": False,
                    "movements": [],
                }

        material_pricing_by_id[mid] = pricing
        enriched_materials.append({
            **m,
            "item_name": item_label,
            "category_label": clabels.get(cat_code, cat_code),
            **pricing,
        })

    return {
        "actual_total_inr": float(actual_total_d.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
        "rate_pending_count": rate_pending_count,
        "estimated_total_inr": float(estimated_total_d.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
        "estimated_lines_count": estimated_lines_count,
        "unpriced_lines_count": unpriced_lines_count,
        "movement_count": len(enriched_movs),
        "material_pricing_by_id": material_pricing_by_id,
        "enriched_materials": enriched_materials,
        "unlinked_movements": unlinked_movements,
    }


def _parse_iso_date(raw: Any) -> date | None:
    s = str(raw or "").strip()[:10]
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def build_confirmed_receivables_summary(
    pnl_rows: list[dict[str, Any]],
    *,
    customers_rows: list[dict[str, Any]] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Summarize confirmed customer orders (Site Sizing/BOQ onward) with balance pending > 0."""
    today_ist = today or datetime.now(IST).date()
    cust_by_name: dict[str, dict[str, Any]] = {}
    for c in customers_rows or []:
        cname = str(c.get("full_name") or "").strip().lower()
        if cname:
            cust_by_name[cname] = c

    items: list[dict[str, Any]] = []
    for r in pnl_rows or []:
        ptype = str(r.get("project_type") or "customer").strip().lower()
        if ptype != "customer":
            continue
        status = str(r.get("status") or "active").strip().lower()
        if status == "lost":
            continue
        pipeline_stage = str(r.get("pipeline_stage") or "").strip().lower()
        if pipeline_stage not in CONFIRMED_RECEIVABLE_STAGES:
            continue
        bal_pending = round(float(r.get("balance_pending") or 0.0), 2)
        if bal_pending <= 0.0:
            continue

        customer_name = str(r.get("customer_name") or "").strip()
        cust = cust_by_name.get(customer_name.lower()) if customer_name else None
        area_landmark = (
            str(
                r.get("area_landmark")
                or r.get("site_area_landmark")
                or (cust.get("area_landmark") if cust else "")
                or ""
            ).strip()
            or None
        )
        aliases = list(cust.get("aliases") or []) if cust else []

        quoted_total = round(float(r.get("quoted_total") or 0.0), 2)
        items_total_inr = round(float(r.get("items_total_inr") or 0.0), 2)
        eff_raw = r.get("effective_order_total")
        effective_order_total = round(
            float(
                eff_raw
                if eff_raw is not None
                else (quoted_total if quoted_total > 0 else items_total_inr)
            ),
            2,
        )
        order_total_source = str(
            r.get("order_total_source")
            or ("quoted" if quoted_total > 0 else ("items_sum" if items_total_inr > 0 else "unset"))
        )
        priced_items_count = int(r.get("priced_items_count") or 0)
        total_items_count = int(r.get("total_items_count") or 0)
        is_items_pricing_partial = (
            bool(r["is_items_pricing_partial"])
            if "is_items_pricing_partial" in r
            else (0 < priced_items_count < total_items_count)
        )

        rev_raw = r.get("total_revenue")
        if rev_raw is None:
            rev_raw = (
                r.get("received_total")
                if r.get("received_total") is not None
                else r.get("paid_cache_inr")
            )
        received_total = round(float(rev_raw or 0.0), 2)

        delivery_str = str(r.get("promised_delivery_date") or "")[:10] or None
        due_dt = _parse_iso_date(delivery_str)
        is_delivery_overdue = bool(due_dt is not None and due_dt < today_ist)
        days_past_delivery = (
            max((today_ist - due_dt).days, 0) if is_delivery_overdue and due_dt else 0
        )

        items.append(
            {
                "project_id": str(r.get("project_id") or r.get("id") or ""),
                "project_code": str(r.get("project_code") or ""),
                "customer_name": customer_name,
                "area_landmark": area_landmark,
                "aliases": aliases,
                "status": status,
                "pipeline_stage": pipeline_stage,
                "payment_stage": str(r.get("payment_stage") or "").strip().lower(),
                "promised_delivery_date": delivery_str,
                "is_delivery_overdue": is_delivery_overdue,
                "days_past_delivery": days_past_delivery,
                "quoted_total": quoted_total,
                "items_total_inr": items_total_inr,
                "effective_order_total": effective_order_total,
                "order_total_source": order_total_source,
                "priced_items_count": priced_items_count,
                "total_items_count": total_items_count,
                "is_items_pricing_partial": is_items_pricing_partial,
                "received_total": received_total,
                "balance_pending": bal_pending,
            }
        )

    items.sort(
        key=lambda it: (
            -it["balance_pending"],
            it["customer_name"].lower(),
            it["project_code"].lower(),
        )
    )
    return {
        "total_receivable_inr": round(sum(it["balance_pending"] for it in items), 2),
        "order_count": len(items),
        "customer_count": len({it["customer_name"].lower() for it in items if it["customer_name"]}),
        "overdue_count": sum(1 for it in items if it["is_delivery_overdue"]),
        "items": items,
    }
