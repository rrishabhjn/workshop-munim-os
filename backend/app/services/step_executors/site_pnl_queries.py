"""Site P&L Aggregation, Running Vendor Hisab Pool Math & Passbook Site Badges."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
import re
from typing import Any

from app.services import zoho
from app.services.goal_primitives import IST, normalize_or_infer_expense_category
from app.services.parallel_reads import run_parallel
from app.services.step_executors.order_pricing import summarize_order_pricing

SITE_LIKELY_CATEGORIES: frozenset[str] = frozenset(
    {"contractor_labor", "raw_materials", "transport_freight"}
)
EXCLUDED_OVERHEAD_CATEGORIES: frozenset[str] = frozenset(
    {"salary_wages", "loan_principal", "loan_interest", "rent", "utilities_office", "repairs_maintenance"}
)
_GENERIC_LABELS: frozenset[str] = frozenset(
    {
        "fuel", "petrol", "diesel", "cng", "food", "tea", "chai", "coffee",
        "nashta", "snacks", "lunch", "dinner", "mess", "ration", "transport",
        "tempo", "rickshaw", "auto", "freight", "bhada", "bhaada", "loading",
        "unloading", "factory expense", "shop expense", "office expense",
        "workshop expense", "misc", "miscellaneous", "utility", "utilities",
        "electricity", "water", "bill", "rent", "kiraya", "stationery",
        "tools", "consumables", "petty cash", "cash", "galla", "general",
        "other", "expense", "kharcha", "salary", "wages", "labour", "labor",
        "loan", "emi", "kisht", "interest", "byaaj", "principal",
        "transportation expense", "other expenses", "materials", "subcontractor",
    }
)
_PRJ_CODE_RE = re.compile(r"\b(PRJ-[A-Z0-9-]+)\b", re.IGNORECASE)
_CONTRACTOR_SPEC_RE = re.compile(
    r"\b(paint|polish|cushion|upholster|fit|carpent|cnc|labor|labour|contractor|theka|mistri)\b",
    re.IGNORECASE,
)


def get_indian_fy_range_ist(today: date | None = None) -> tuple[str, str]:
    """Return (fy_start_iso, today_iso) for the Indian Financial Year (Apr 1 .. Mar 31)."""
    d = today or datetime.now(IST).date()
    fy_year = d.year if d.month >= 4 else d.year - 1
    return f"{fy_year:04d}-04-01", d.isoformat()


def _norm_party_token(raw: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]+", " ", str(raw or "").lower())).strip()


def _build_vendor_lookup(vendors: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_token: dict[str, dict[str, Any]] = {}
    for v in vendors or []:
        if v.get("is_active") is False:
            continue
        names = [v.get("canonical_name"), *(v.get("aliases") or [])]
        for nm in names:
            tok = _norm_party_token(nm)
            if tok:
                by_token[tok] = v
    return by_token


_GENERIC_WORDS: frozenset[str] = frozenset(
    {
        "fuel", "petrol", "diesel", "cng", "food", "tea", "chai", "coffee",
        "nashta", "snacks", "lunch", "dinner", "mess", "ration", "transport",
        "transportation", "tempo", "rickshaw", "auto", "truck", "pickup",
        "freight", "delivery", "cartage", "bhada", "bhaada", "toll", "loading",
        "unloading", "factory", "shop", "office", "workshop", "misc",
        "miscellaneous", "utility", "utilities", "electricity", "bijli", "water",
        "bill", "rent", "kiraya", "stationery", "tools", "consumables", "petty",
        "cash", "galla", "general", "other", "expense", "expenses", "kharcha",
        "salary", "wages", "labour", "labor", "loan", "emi", "kisht", "interest",
        "byaaj", "principal", "automobile", "travel", "materials", "subcontractor",
        "ka", "ke", "ki", "charge", "charges", "cost", "site", "repair", "repairs",
    }
)


def _resolve_named_vendor(
    party_name: str | None, vendor_by_token: dict[str, dict[str, Any]]
) -> tuple[str | None, str | None, str | None, dict[str, Any] | None]:
    """Return (vendor_key, vendor_id, display_name, vendor_row) if named vendor/contractor else Nones."""
    clean = str(party_name or "").strip()
    tok = _norm_party_token(clean)
    if not tok:
        return None, None, None, None
    matched = vendor_by_token.get(tok)
    if matched:
        vid = str(matched["id"])
        return f"vid:{vid}", vid, str(matched.get("canonical_name") or clean), matched
    if tok in _GENERIC_LABELS:
        return None, None, None, None
    words = [w for w in tok.split() if w]
    if words and all(w in _GENERIC_WORDS for w in words):
        return None, None, None, None
    # Non-generic named party (e.g. a contractor/supplier not yet in vendors table)
    return f"name:{tok}", None, clean, None


def _default_bucket_for_vendor_or_doc(
    vendor_row: dict[str, Any] | None, category_code: str, doc_text: str
) -> str:
    if vendor_row:
        if str(vendor_row.get("vendor_kind") or "").lower() == "contractor":
            return "subcontractor"
        spec = str(vendor_row.get("specialty") or "")
        if spec and _CONTRACTOR_SPEC_RE.search(spec):
            return "subcontractor"
    if category_code == "contractor_labor":
        return "subcontractor"
    if category_code == "raw_materials":
        return "materials"
    if category_code == "transport_freight":
        return "transport"
    return zoho.expense_category_to_cost_bucket(doc_text)


def _safe_select(fn: Any) -> list[dict[str, Any]]:
    try:
        return fn() or []
    except Exception:
        return []


def classify_zoho_doc_for_triage(
    doc: dict[str, Any],
    *,
    vendor_by_token: dict[str, dict[str, Any]],
    inv_txn_ids: set[str],
    inv_refs: set[str],
    labor_refs: set[str],
    allocs_by_doc_id: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Classify one Zoho expense/bill row for Assign Expenses pool math & Passbook badges."""
    et = str(doc.get("entry_type") or "").strip().lower()
    if et not in ("expense", "bill"):
        return {"status": "excluded", "reason": "non_expense", "can_assign": False}

    doc_id = str(doc.get("id") or "").strip()
    ref_no = str(doc.get("reference_number") or "").strip()
    cat_label = str(doc.get("category_or_offset") or "")
    desc = str(doc.get("description") or "")
    party = str(doc.get("party_name") or "").strip()

    if (doc_id and doc_id in inv_txn_ids) or (ref_no and ref_no in inv_refs):
        return {"status": "inventory_managed", "label": "📦 Inventory", "can_assign": False}
    cat_low = cat_label.strip().lower()
    desc_low = desc.strip().lower()
    if "workshop inventory" in cat_low or "workshop stock" in cat_low or desc_low.startswith("[inventory freight]"):
        return {"status": "inventory_managed", "label": "📦 Inventory", "can_assign": False}
    if ref_no and ref_no in labor_refs:
        return {"status": "labor_managed", "label": "Site Labor", "can_assign": False}

    cat_code = normalize_or_infer_expense_category(None, cat_label, desc, party)
    if et == "bill" and cat_code == "other_expense":
        cat_code = "raw_materials"
    if cat_code in EXCLUDED_OVERHEAD_CATEGORIES:
        return {
            "status": "excluded",
            "reason": cat_code,
            "category_code": cat_code,
            "can_assign": False,
        }

    amt = round(float(doc.get("amount_inr") or 0), 2)
    doc_allocs = allocs_by_doc_id.get(doc_id) or []
    site_allocs = [a for a in doc_allocs if a.get("allocation_kind") != "overhead_dismissal"]
    overhead_allocs = [a for a in doc_allocs if a.get("allocation_kind") == "overhead_dismissal"]
    allocated_site_amt = round(sum(float(a.get("amount_inr") or 0) for a in site_allocs), 2)
    allocated_oh_amt = round(sum(float(a.get("amount_inr") or 0) for a in overhead_allocs), 2)
    remaining = round(max(amt - allocated_site_amt - allocated_oh_amt, 0.0), 2)

    has_prj_tag_in_text = bool(_PRJ_CODE_RE.search(desc))
    vendor_key, vendor_id, vendor_name, vendor_row = _resolve_named_vendor(party, vendor_by_token)
    site_likely = cat_code in SITE_LIKELY_CATEGORIES or bool(
        vendor_row and str(vendor_row.get("vendor_kind") or "") == "contractor"
    )
    default_bucket = _default_bucket_for_vendor_or_doc(vendor_row, cat_code, f"{cat_label} {desc}")

    base = {
        "category_code": cat_code,
        "default_bucket": default_bucket,
        "site_likely": site_likely,
        "vendor_key": vendor_key,
        "vendor_id": vendor_id,
        "vendor_name": vendor_name,
        "allocated_site_inr": allocated_site_amt,
        "allocated_overhead_inr": allocated_oh_amt,
        "remaining_inr": remaining,
        "alloc_count": len(site_allocs),
        "project_ids": list({str(a["project_id"]) for a in site_allocs if a.get("project_id")}),
    }
    if site_allocs:
        status = "direct_tagged" if all(a.get("allocation_kind") == "direct_site" for a in site_allocs) else "assigned"
        return {**base, "status": status, "can_assign": bool(vendor_key) or remaining > 0.01}
    if overhead_allocs and remaining <= 0.01:
        return {**base, "status": "overhead", "label": "Overhead", "can_assign": bool(vendor_key)}
    if has_prj_tag_in_text and not site_allocs:
        return {**base, "status": "direct_tagged", "can_assign": False}
    if vendor_row and vendor_row.get("tracks_inventory") is True:
        return {**base, "status": "inventory_vendor", "label": "📦 Inventory", "can_assign": remaining > 0.01}
    if vendor_key and site_likely and cat_code != "transport_freight":
        return {**base, "status": "pool", "label": "Running Pool", "can_assign": True}
    if site_likely:
        return {**base, "status": "unassigned", "label": "Unassigned", "can_assign": remaining > 0.01}
    return {**base, "status": "optional_overhead", "label": "Overhead", "can_assign": remaining > 0.01}


def _load_assign_local_context_sync(sb: Any, *, date_from: str, date_to: str) -> dict[str, Any]:
    if sb is None:
        return {"vendors": [], "projects": [], "inv_movs": [], "exp_allocs": [], "labor_allocs": []}
    return run_parallel(
        {
            "vendors": lambda: _safe_select(lambda: sb.table("vendors").select("*").eq("is_active", True).limit(500).execute().data),
            "projects": lambda: _safe_select(
                lambda: sb.table("projects")
                .select("id,project_code,customer_name,site_area_landmark,status,pipeline_stage,project_type")
                .eq("project_type", "customer")
                .order("updated_at", desc=True)
                .limit(500)
                .execute()
                .data
            ),
            "inv_movs": lambda: _safe_select(
                lambda: sb.table("inventory_movements")
                .select("zoho_txn_id,zoho_reference_number,is_undone,created_at,metadata")
                .neq("is_undone", True)
                .gte("created_at", f"{date_from}T00:00:00")
                .limit(1000)
                .execute()
                .data
            ),
            "exp_allocs": lambda: _safe_select(
                lambda: sb.table("expense_allocations")
                .select("*")
                .eq("is_undone", False)
                .gte("allocation_date", date_from)
                .lte("allocation_date", date_to)
                .order("allocation_date", desc=True)
                .limit(1000)
                .execute()
                .data
            ),
            "labor_allocs": lambda: _safe_select(
                lambda: sb.table("labor_allocations")
                .select("zoho_reference_number,is_undone,allocation_date")
                .eq("is_undone", False)
                .gte("allocation_date", date_from)
                .lte("allocation_date", date_to)
                .limit(1000)
                .execute()
                .data
            ),
        }
    )


async def _fetch_fy_zoho_expenses_and_bills(
    sb: Any, *, date_from: str, date_to: str, force_refresh: bool
) -> list[dict[str, Any]]:
    res_exp, res_bill = await asyncio.gather(
        zoho.query_ledger_passbook(
            sb,
            limit=500,
            entry_type="expense",
            date_from=date_from,
            date_to=date_to,
            force_refresh=force_refresh,
            max_pages=10,
            include_pending=False,
        ),
        zoho.query_ledger_passbook(
            sb,
            limit=500,
            entry_type="bill",
            date_from=date_from,
            date_to=date_to,
            force_refresh=force_refresh,
            max_pages=10,
            include_pending=False,
        ),
    )
    docs: list[dict[str, Any]] = []
    for res in (res_exp, res_bill):
        for tx in (res or {}).get("transactions") or []:
            docs.append(tx)
    return docs


async def compute_assign_expenses_state(
    sb: Any,
    *,
    date_from: str = "",
    date_to: str = "",
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Build Running Vendor Pools, Other Unassigned Expenses, Recent Assignments & Overhead FY total."""
    fy_start, today_iso = get_indian_fy_range_ist()
    df = (date_from or "").strip() or fy_start
    dt_to = (date_to or "").strip() or today_iso

    docs, ctx = await asyncio.gather(
        _fetch_fy_zoho_expenses_and_bills(sb, date_from=df, date_to=dt_to, force_refresh=force_refresh),
        asyncio.to_thread(_load_assign_local_context_sync, sb, date_from=df, date_to=dt_to),
    )

    vendors = ctx["vendors"]
    projects = ctx["projects"]
    prj_by_id = {str(p["id"]): p for p in projects if p.get("id")}
    vendor_by_token = _build_vendor_lookup(vendors)
    vendor_by_id = {str(v["id"]): v for v in vendors if v.get("id")}

    inv_txn_ids = {str(m["zoho_txn_id"]) for m in ctx["inv_movs"] if m.get("zoho_txn_id")}
    inv_refs = {str(m["zoho_reference_number"]) for m in ctx["inv_movs"] if m.get("zoho_reference_number")}
    for m in ctx["inv_movs"]:
        _meta = m.get("metadata") or {}
        if _meta.get("freight_zoho_txn_id"):
            inv_txn_ids.add(str(_meta["freight_zoho_txn_id"]))
        if _meta.get("freight_zoho_reference_number"):
            inv_refs.add(str(_meta["freight_zoho_reference_number"]))
    labor_refs = {str(la["zoho_reference_number"]) for la in ctx["labor_allocs"] if la.get("zoho_reference_number")}

    exp_allocs: list[dict[str, Any]] = ctx["exp_allocs"]
    allocs_by_doc_id: dict[str, list[dict[str, Any]]] = {}
    pool_reclass_by_vkey: dict[str, float] = {}
    pool_overhead_by_vkey: dict[str, float] = {}
    pool_assigns_by_vkey: dict[str, list[dict[str, Any]]] = {}
    overhead_dismissals_total = 0.0

    for a in exp_allocs:
        amt = round(float(a.get("amount_inr") or 0), 2)
        src_id = str(a.get("zoho_source_id") or "").strip()
        if src_id:
            allocs_by_doc_id.setdefault(src_id, []).append(a)
        kind = str(a.get("allocation_kind") or "")
        if kind == "overhead_dismissal":
            overhead_dismissals_total = round(overhead_dismissals_total + amt, 2)
        vid = str(a.get("vendor_id") or "").strip()
        vkey = f"vid:{vid}" if vid else (
            f"name:{_norm_party_token(a.get('party_name'))}" if a.get("party_name") else ""
        )
        if vkey:
            if kind == "pool_reclass":
                pool_reclass_by_vkey[vkey] = round(pool_reclass_by_vkey.get(vkey, 0.0) + amt, 2)
            elif kind == "overhead_dismissal" and not src_id:
                pool_overhead_by_vkey[vkey] = round(pool_overhead_by_vkey.get(vkey, 0.0) + amt, 2)
            if kind != "overhead_dismissal" and a.get("project_id"):
                prj = prj_by_id.get(str(a["project_id"])) or {}
                pool_assigns_by_vkey.setdefault(vkey, []).append(
                    {
                        "id": a.get("id"),
                        "batch_id": a.get("batch_id"),
                        "date": str(a.get("allocation_date") or ""),
                        "project_id": a.get("project_id"),
                        "project_code": prj.get("project_code") or "",
                        "customer_name": prj.get("customer_name") or "",
                        "amount_inr": amt,
                        "cost_bucket": a.get("cost_bucket"),
                        "allocation_kind": kind,
                        "notes": a.get("notes") or "",
                    }
                )

    vendor_pools_raw: dict[str, dict[str, Any]] = {}
    excluded_inv_by_vid: dict[str, dict[str, Any]] = {}
    other_unassigned: list[dict[str, Any]] = []
    unallocated_overhead_fy = overhead_dismissals_total

    for doc in docs:
        info = classify_zoho_doc_for_triage(
            doc,
            vendor_by_token=vendor_by_token,
            inv_txn_ids=inv_txn_ids,
            inv_refs=inv_refs,
            labor_refs=labor_refs,
            allocs_by_doc_id=allocs_by_doc_id,
        )
        status = info.get("status")
        amt = round(float(doc.get("amount_inr") or 0), 2)
        if status == "inventory_vendor":
            ev_id = str(info.get("vendor_id") or info.get("vendor_key") or "")
            if ev_id:
                rec = excluded_inv_by_vid.setdefault(
                    ev_id,
                    {
                        "vendor_id": info.get("vendor_id"),
                        "vendor_name": info.get("vendor_name") or doc.get("party_name") or "Vendor",
                        "doc_count": 0,
                        "total_fy_inr": 0.0,
                    },
                )
                rec["doc_count"] += 1
                rec["total_fy_inr"] = round(rec["total_fy_inr"] + amt, 2)
            continue
        if status == "excluded" and info.get("reason") not in ("salary_wages", "loan_principal"):
            unallocated_overhead_fy = round(unallocated_overhead_fy + amt, 2)
            continue
        if status in ("inventory_managed", "labor_managed", "excluded"):
            continue
        if status == "optional_overhead":
            unallocated_overhead_fy = round(unallocated_overhead_fy + float(info.get("remaining_inr") or 0), 2)
            continue
        if not info.get("site_likely") and status not in ("pool", "unassigned", "direct_tagged", "assigned"):
            continue

        vkey = info.get("vendor_key")
        if vkey and info.get("category_code") != "transport_freight":
            pool = vendor_pools_raw.get(vkey)
            if not pool:
                vrow = vendor_by_id.get(str(info.get("vendor_id") or ""))
                pool = {
                    "vendor_key": vkey,
                    "vendor_id": info.get("vendor_id"),
                    "vendor_name": info.get("vendor_name") or doc.get("party_name") or "Vendor",
                    "vendor_kind": str((vrow or {}).get("vendor_kind") or "supplier"),
                    "specialty": (vrow or {}).get("specialty") or "",
                    "default_bucket": info.get("default_bucket") or "subcontractor",
                    "source_account_name": str(doc.get("category_or_offset") or ""),
                    "paid_fy_inr": 0.0,
                    "doc_direct_or_reclass_inr": 0.0,
                    "doc_overhead_inr": 0.0,
                    "payouts": [],
                }
                vendor_pools_raw[vkey] = pool
            pool["paid_fy_inr"] = round(pool["paid_fy_inr"] + amt, 2)
            if status == "direct_tagged" and float(info.get("allocated_site_inr") or 0) <= 0:
                pool["doc_direct_or_reclass_inr"] = round(pool["doc_direct_or_reclass_inr"] + amt, 2)
            else:
                pool["doc_direct_or_reclass_inr"] = round(
                    pool["doc_direct_or_reclass_inr"] + float(info.get("allocated_site_inr") or 0), 2
                )
            pool["doc_overhead_inr"] = round(pool["doc_overhead_inr"] + float(info.get("allocated_overhead_inr") or 0), 2)
            if not pool["source_account_name"] and doc.get("category_or_offset"):
                pool["source_account_name"] = str(doc.get("category_or_offset") or "")
            pool["payouts"].append(
                {
                    "id": doc.get("id"),
                    "entry_type": doc.get("entry_type"),
                    "date": str(doc.get("date") or ""),
                    "amount_inr": amt,
                    "account_name": str(doc.get("account_name") or ""),
                    "category_or_offset": str(doc.get("category_or_offset") or ""),
                    "description": str(doc.get("description") or ""),
                    "status": status,
                }
            )
        elif status == "unassigned" and float(info.get("remaining_inr") or 0) > 0.01:
            other_unassigned.append(
                {
                    "id": str(doc.get("id") or ""),
                    "entry_type": str(doc.get("entry_type") or "expense"),
                    "date": str(doc.get("date") or ""),
                    "party_name": str(doc.get("party_name") or doc.get("category_or_offset") or "Workshop Expense"),
                    "description": str(doc.get("description") or ""),
                    "account_name": str(doc.get("account_name") or ""),
                    "source_account_name": str(doc.get("category_or_offset") or ""),
                    "default_bucket": info.get("default_bucket") or "transport",
                    "amount_inr": amt,
                    "remaining_inr": float(info["remaining_inr"]),
                }
            )

    running_vendors: list[dict[str, Any]] = []
    for vkey, p in vendor_pools_raw.items():
        pool_reclass = pool_reclass_by_vkey.get(vkey, 0.0)
        pool_oh = pool_overhead_by_vkey.get(vkey, 0.0)
        assigned_total = round(p["doc_direct_or_reclass_inr"] + pool_reclass, 2)
        overhead_total = round(p["doc_overhead_inr"] + pool_oh, 2)
        unallocated = round(max(p["paid_fy_inr"] - assigned_total - overhead_total, 0.0), 2)
        p["payouts"].sort(key=lambda x: (x["date"], str(x["id"])), reverse=True)
        recent_va = sorted(pool_assigns_by_vkey.get(vkey) or [], key=lambda x: x["date"], reverse=True)
        running_vendors.append(
            {
                "vendor_key": vkey,
                "vendor_id": p["vendor_id"],
                "vendor_name": p["vendor_name"],
                "vendor_kind": p["vendor_kind"],
                "specialty": p["specialty"],
                "default_bucket": p["default_bucket"],
                "source_account_name": p["source_account_name"],
                "paid_fy_inr": p["paid_fy_inr"],
                "assigned_inr": assigned_total,
                "overhead_inr": overhead_total,
                "unallocated_inr": unallocated,
                "payout_count": len(p["payouts"]),
                "payouts": p["payouts"],
                "recent_site_assignments": recent_va[:10],
            }
        )
    running_vendors.sort(key=lambda v: (v["unallocated_inr"], v["paid_fy_inr"]), reverse=True)
    other_unassigned.sort(key=lambda x: (x["date"], x["id"]), reverse=True)

    # Group recent assignments by batch_id
    batches: dict[str, dict[str, Any]] = {}
    for a in exp_allocs:
        bid = str(a.get("batch_id") or a.get("id") or "")
        amt = round(float(a.get("amount_inr") or 0), 2)
        prj = prj_by_id.get(str(a.get("project_id") or "")) or {}
        if bid not in batches:
            kind = str(a.get("allocation_kind") or "")
            batches[bid] = {
                "batch_id": bid,
                "allocation_kind": kind,
                "allocation_date": str(a.get("allocation_date") or ""),
                "party_name": str(a.get("party_name") or (prj.get("customer_name") if prj else "Workshop Expense")),
                "vendor_id": a.get("vendor_id"),
                "zoho_journal_id": a.get("zoho_journal_id"),
                "zoho_sync_status": a.get("zoho_sync_status") or "synced",
                "can_void": kind in ("pool_reclass", "expense_reclass", "overhead_dismissal"),
                "total_inr": 0.0,
                "lines": [],
            }
        batches[bid]["total_inr"] = round(batches[bid]["total_inr"] + amt, 2)
        batches[bid]["lines"].append(
            {
                "id": a.get("id"),
                "project_id": a.get("project_id"),
                "project_code": prj.get("project_code") or "",
                "customer_name": prj.get("customer_name") or ("Workshop Overhead" if not a.get("project_id") else ""),
                "cost_bucket": a.get("cost_bucket"),
                "amount_inr": amt,
                "notes": a.get("notes") or "",
            }
        )
    recent_assignments = sorted(
        batches.values(),
        key=lambda b: (b["allocation_date"], b["batch_id"]),
        reverse=True,
    )[:50]

    unassigned_total = round(
        sum(v["unallocated_inr"] for v in running_vendors)
        + sum(x["remaining_inr"] for x in other_unassigned),
        2,
    )

    active_orders = [p for p in projects if p.get("status", "active") == "active" and p.get("pipeline_stage") != "lost"]
    completed_orders = [p for p in projects if p.get("status") != "active" or p.get("pipeline_stage") == "completed"]
    orders_picker = [*active_orders, *[p for p in completed_orders if p not in active_orders]]

    excluded_inventory_vendors = sorted(
        excluded_inv_by_vid.values(), key=lambda x: x["total_fy_inr"], reverse=True
    )

    return {
        "fy_start": fy_start,
        "date_from": df,
        "date_to": dt_to,
        "unassigned_total_inr": unassigned_total,
        "unallocated_overhead_fy_inr": round(unallocated_overhead_fy, 2),
        "running_vendors": running_vendors,
        "excluded_inventory_vendors": excluded_inventory_vendors,
        "other_unassigned": other_unassigned,
        "recent_assignments": recent_assignments,
        "orders": orders_picker,
    }


def _load_pnl_tables_sync(sb: Any, *, project_id: str | None = None) -> dict[str, Any]:
    def _prj_q() -> list[dict[str, Any]]:
        q = (
            sb.table("projects")
            .select(
                "id,project_code,customer_name,site_area_landmark,status,pipeline_stage,"
                "payment_stage,promised_delivery_date,quoted_total,paid_cache_inr,cost_cache_inr,project_type"
            )
            .eq("project_type", "customer")
        )
        if project_id:
            q = q.eq("id", project_id)
        return _safe_select(lambda: q.order("updated_at", desc=True).limit(500).execute().data)

    def _items_q() -> list[dict[str, Any]]:
        q = sb.table("project_items").select("id,project_id,quantity,unit_price_inr")
        if project_id:
            q = q.eq("project_id", project_id)
        return _safe_select(lambda: q.limit(2000).execute().data)

    def _inv_q() -> list[dict[str, Any]]:
        q = (
            sb.table("inventory_movements")
            .select("id,project_id,movement_type,material_label,qty_delta,unit,unit_rate_inr,total_inr,created_at,is_undone")
            .neq("is_undone", True)
        )
        if project_id:
            q = q.eq("project_id", project_id)
        return _safe_select(lambda: q.order("created_at", desc=True).limit(1000).execute().data)

    def _labor_q() -> list[dict[str, Any]]:
        q = (
            sb.table("labor_allocations")
            .select("id,person_id,project_id,allocation_date,days,extra_hours,total_inr,notes,zoho_sync_status,is_undone")
            .eq("is_undone", False)
        )
        if project_id:
            q = q.eq("project_id", project_id)
        return _safe_select(lambda: q.order("allocation_date", desc=True).limit(1000).execute().data)

    def _exp_q() -> list[dict[str, Any]]:
        q = sb.table("expense_allocations").select("*").eq("is_undone", False)
        if project_id:
            q = q.eq("project_id", project_id)
        return _safe_select(lambda: q.order("allocation_date", desc=True).limit(1000).execute().data)

    return run_parallel(
        {
            "projects": _prj_q,
            "items": _items_q,
            "inv_movs": _inv_q,
            "labor_allocs": _labor_q,
            "exp_allocs": _exp_q,
            "people": lambda: _safe_select(lambda: sb.table("people").select("id,full_name").execute().data),
        }
    )


def compute_site_pnl_overview(
    sb: Any, *, status_filter: str = "all", project_id: str | None = None
) -> dict[str, Any]:
    """Compute canonical 5-bucket Per-Site P&L with Deal Margin, Cash Position & itemized drill-down."""
    data = _load_pnl_tables_sync(sb, project_id=project_id)
    projects = data["projects"]
    people_map = {str(p["id"]): str(p.get("full_name") or "Worker") for p in data["people"] if p.get("id")}

    items_by_pid: dict[str, list[dict[str, Any]]] = {}
    for it in data["items"]:
        if it.get("project_id"):
            items_by_pid.setdefault(str(it["project_id"]), []).append(it)

    inv_by_pid: dict[str, list[dict[str, Any]]] = {}
    for m in data["inv_movs"]:
        pid = str(m.get("project_id") or "")
        if pid and m.get("movement_type") in ("customer_attribution", "direct_order_receipt"):
            inv_by_pid.setdefault(pid, []).append(m)

    labor_by_pid: dict[str, list[dict[str, Any]]] = {}
    for la in data["labor_allocs"]:
        if la.get("project_id"):
            labor_by_pid.setdefault(str(la["project_id"]), []).append(la)

    exp_by_pid: dict[str, list[dict[str, Any]]] = {}
    for ea in data["exp_allocs"]:
        if ea.get("project_id") and ea.get("allocation_kind") != "overhead_dismissal":
            exp_by_pid.setdefault(str(ea["project_id"]), []).append(ea)

    sf = (status_filter or "all").strip().lower()
    sites: list[dict[str, Any]] = []
    for p in projects:
        pid = str(p["id"])
        p_status = str(p.get("status") or "active").lower()
        pipe = str(p.get("pipeline_stage") or "").lower()
        is_completed = p_status == "completed" or pipe == "completed"
        if sf == "active" and (p_status != "active" or pipe in ("completed", "lost")):
            continue
        if sf == "completed" and not is_completed:
            continue

        pricing = summarize_order_pricing(p.get("quoted_total"), items_by_pid.get(pid) or [])
        eff_total = round(float(pricing["effective_order_total"] or 0), 2)
        collected = round(float(p.get("paid_cache_inr") or 0), 2)
        pending = round(max(eff_total - collected, 0.0), 2)

        inv_lines = [
            {
                "id": m.get("id"),
                "date": str(m.get("created_at") or "")[:10],
                "source": "inventory",
                "label": str(m.get("material_label") or "Material"),
                "detail": f"{abs(float(m.get('qty_delta') or 0)):g} {m.get('unit') or ''}".strip(),
                "amount_inr": round(float(m.get("total_inr") or 0), 2),
            }
            for m in (inv_by_pid.get(pid) or [])
            if float(m.get("total_inr") or 0) > 0
        ]
        lab_lines = [
            {
                "id": la.get("id"),
                "date": str(la.get("allocation_date") or ""),
                "source": "labor",
                "label": people_map.get(str(la.get("person_id") or ""), "Worker"),
                "detail": f"{float(la.get('days') or 0):g}d"
                + (f" {float(la.get('extra_hours') or 0):+g}h" if abs(float(la.get("extra_hours") or 0)) >= 0.01 else ""),
                "amount_inr": round(float(la.get("total_inr") or 0), 2),
                "notes": la.get("notes") or "",
            }
            for la in (labor_by_pid.get(pid) or [])
        ]

        mat_exp_lines: list[dict[str, Any]] = []
        sub_lines: list[dict[str, Any]] = []
        site_lines: list[dict[str, Any]] = []
        exp_mat = 0.0
        exp_sub = 0.0
        exp_tr = 0.0
        exp_oth = 0.0
        for ea in exp_by_pid.get(pid) or []:
            amt = round(float(ea.get("amount_inr") or 0), 2)
            bucket = str(ea.get("cost_bucket") or "site_other")
            item_obj = {
                "id": ea.get("id"),
                "batch_id": ea.get("batch_id"),
                "date": str(ea.get("allocation_date") or ""),
                "source": ea.get("allocation_kind") or "expense",
                "label": str(ea.get("party_name") or bucket.replace("_", " ").title()),
                "detail": ea.get("notes") or "",
                "cost_bucket": bucket,
                "amount_inr": amt,
                "can_void": ea.get("allocation_kind") in ("pool_reclass", "expense_reclass"),
            }
            if bucket == "materials":
                exp_mat = round(exp_mat + amt, 2)
                mat_exp_lines.append(item_obj)
            elif bucket == "subcontractor":
                exp_sub = round(exp_sub + amt, 2)
                sub_lines.append(item_obj)
            elif bucket == "transport":
                exp_tr = round(exp_tr + amt, 2)
                site_lines.append(item_obj)
            else:
                exp_oth = round(exp_oth + amt, 2)
                site_lines.append(item_obj)

        materials_inr = round(sum(x["amount_inr"] for x in inv_lines) + exp_mat, 2)
        labor_inr = round(sum(x["amount_inr"] for x in lab_lines), 2)
        subcontractor_inr = round(exp_sub, 2)
        transport_inr = round(exp_tr, 2)
        site_other_inr = round(exp_oth, 2)
        total_cost = round(materials_inr + labor_inr + subcontractor_inr + transport_inr + site_other_inr, 2)
        deal_margin_inr = round(eff_total - total_cost, 2) if eff_total > 0 else 0.0
        deal_margin_pct = round((deal_margin_inr / eff_total) * 100.0, 1) if eff_total > 0 else 0.0
        cash_position_inr = round(collected - total_cost, 2)

        sites.append(
            {
                "project_id": pid,
                "project_code": p.get("project_code") or "",
                "customer_name": p.get("customer_name") or "",
                "site_area_landmark": p.get("site_area_landmark") or "",
                "status": p_status,
                "pipeline_stage": pipe,
                "payment_stage": p.get("payment_stage") or "",
                "promised_delivery_date": p.get("promised_delivery_date"),
                "effective_order_total": eff_total,
                "collected_inr": collected,
                "balance_pending_inr": pending,
                "materials_inr": materials_inr,
                "labor_inr": labor_inr,
                "subcontractor_inr": subcontractor_inr,
                "transport_inr": transport_inr,
                "site_other_inr": site_other_inr,
                "total_cost_inr": total_cost,
                "deal_margin_inr": deal_margin_inr,
                "deal_margin_pct": deal_margin_pct,
                "cash_position_inr": cash_position_inr,
                "itemized": {
                    "materials": [*inv_lines, *mat_exp_lines],
                    "labor": lab_lines,
                    "contractors": sub_lines,
                    "transport_and_other": site_lines,
                },
            }
        )

    tot_deal = round(sum(s["effective_order_total"] for s in sites), 2)
    tot_cost = round(sum(s["total_cost_inr"] for s in sites), 2)
    tot_coll = round(sum(s["collected_inr"] for s in sites), 2)
    tot_margin = round(tot_deal - tot_cost, 2) if tot_deal > 0 else 0.0
    avg_margin_pct = round((tot_margin / tot_deal) * 100.0, 1) if tot_deal > 0 else 0.0

    return {
        "summary": {
            "total_deal_value_inr": tot_deal,
            "total_site_costs_inr": tot_cost,
            "total_collected_inr": tot_coll,
            "total_margin_inr": tot_margin,
            "avg_margin_pct": avg_margin_pct,
            "site_count": len(sites),
        },
        "sites": sites,
    }


def annotate_passbook_rows_with_site_badges(sb: Any, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach lightweight local-only `site_badge` metadata to expense/bill passbook rows."""
    if sb is None or not rows:
        return rows
    has_exp_or_bill = any(str(r.get("entry_type") or "") in ("expense", "bill") for r in rows)
    if not has_exp_or_bill:
        return rows

    fy_start, _ = get_indian_fy_range_ist()
    dates = [str(r.get("date") or "") for r in rows if r.get("date")]
    min_date = min(dates) if dates else fy_start
    ctx = run_parallel(
        {
            "vendors": lambda: _safe_select(lambda: sb.table("vendors").select("id,canonical_name,aliases,vendor_kind,specialty,tracks_inventory,is_active").eq("is_active", True).execute().data),
            "projects": lambda: _safe_select(lambda: sb.table("projects").select("id,project_code,customer_name").eq("project_type", "customer").limit(500).execute().data),
            "inv_movs": lambda: _safe_select(
                lambda: sb.table("inventory_movements")
                .select("zoho_txn_id,zoho_reference_number,is_undone,metadata")
                .neq("is_undone", True)
                .gte("created_at", f"{min_date}T00:00:00")
                .limit(1000)
                .execute()
                .data
            ),
            "exp_allocs": lambda: _safe_select(
                lambda: sb.table("expense_allocations")
                .select("id,allocation_kind,project_id,vendor_id,party_name,cost_bucket,amount_inr,zoho_source_id,is_undone")
                .eq("is_undone", False)
                .gte("allocation_date", min_date)
                .limit(1000)
                .execute()
                .data
            ),
            "labor_allocs": lambda: _safe_select(
                lambda: sb.table("labor_allocations")
                .select("zoho_reference_number,is_undone")
                .eq("is_undone", False)
                .gte("allocation_date", min_date)
                .limit(1000)
                .execute()
                .data
            ),
        }
    )
    vendor_by_token = _build_vendor_lookup(ctx["vendors"])
    prj_by_id = {str(p["id"]): p for p in ctx["projects"] if p.get("id")}
    inv_txn_ids = {str(m["zoho_txn_id"]) for m in ctx["inv_movs"] if m.get("zoho_txn_id")}
    inv_refs = {str(m["zoho_reference_number"]) for m in ctx["inv_movs"] if m.get("zoho_reference_number")}
    for m in ctx["inv_movs"]:
        _meta = m.get("metadata") or {}
        if _meta.get("freight_zoho_txn_id"):
            inv_txn_ids.add(str(_meta["freight_zoho_txn_id"]))
        if _meta.get("freight_zoho_reference_number"):
            inv_refs.add(str(_meta["freight_zoho_reference_number"]))
    labor_refs = {str(la["zoho_reference_number"]) for la in ctx["labor_allocs"] if la.get("zoho_reference_number")}
    allocs_by_doc_id: dict[str, list[dict[str, Any]]] = {}
    for a in ctx["exp_allocs"]:
        sid = str(a.get("zoho_source_id") or "").strip()
        if sid:
            allocs_by_doc_id.setdefault(sid, []).append(a)

    for r in rows:
        if str(r.get("entry_type") or "") not in ("expense", "bill"):
            continue
        info = classify_zoho_doc_for_triage(
            r,
            vendor_by_token=vendor_by_token,
            inv_txn_ids=inv_txn_ids,
            inv_refs=inv_refs,
            labor_refs=labor_refs,
            allocs_by_doc_id=allocs_by_doc_id,
        )
        st = info.get("status")
        if st == "excluded":
            continue
        label = str(info.get("label") or "")
        if st in ("direct_tagged", "assigned"):
            pids = info.get("project_ids") or []
            if len(pids) == 1 and pids[0] in prj_by_id:
                label = f"#{prj_by_id[pids[0]]['project_code']}"
            elif len(pids) >= 2:
                label = f"Split ({len(pids)})"
            else:
                m_code = _PRJ_CODE_RE.search(str(r.get("description") or ""))
                label = f"#{m_code.group(1).upper()}" if m_code else "Site Tagged"
        r["site_badge"] = {
            "status": st,
            "label": label,
            "can_assign": bool(info.get("can_assign")),
            "mode": "vendor_pool" if (info.get("vendor_key") and st == "pool") else "single_expense",
            "vendor_key": info.get("vendor_key"),
            "vendor_id": info.get("vendor_id"),
            "vendor_name": info.get("vendor_name"),
            "default_bucket": info.get("default_bucket"),
            "remaining_inr": info.get("remaining_inr"),
        }
    return rows
