"""Zoho Books India open supplier bills (Accounts Payable) fetch & vendor grouping."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
import logging
import sys
import time
from typing import Any

import httpx

from app.services import media_links
from app.services.goal_primitives import IST

logger = logging.getLogger(__name__)
_OPEN_BILL_STATUSES = frozenset({"open", "overdue", "partially_paid"})
_PAYABLES_CACHE_TTL_SEC = 120.0


def _pkg() -> Any:
    return sys.modules[__package__]


def _parse_iso_date(raw: Any) -> date | None:
    s = str(raw or "").strip()[:10]
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


async def fetch_zoho_open_bills(
    *, force_refresh: bool = False, max_pages: int = 10
) -> dict[str, Any]:
    """Fetch unpaid Zoho Books supplier bills (open, overdue, partially_paid) with 120s cache."""
    pkg = _pkg()
    settings = pkg.get_settings()
    if not settings.zoho_enabled:
        return {
            "zoho_enabled": False,
            "raw_bills": [],
            "has_more_zoho": False,
            "fetched_at": None,
            "error": None,
        }

    cache_key = (str(getattr(settings, "zoho_org_id", "") or ""), id(pkg._zoho_request))
    if not force_refresh:
        cached = pkg._OPEN_PAYABLES_CACHE.get(cache_key)
        if cached and time.monotonic() < cached[0]:
            payload = cached[1]
            return {**payload, "raw_bills": list(payload.get("raw_bills") or [])}

    capped_pages = max(1, min(int(max_pages or 10), 20))
    all_bills: list[dict[str, Any]] = []
    has_more_zoho = False

    try:
        async with pkg._zoho_http_client(timeout=15.0) as client:
            for page in range(1, capped_pages + 1):
                resp = await pkg._zoho_request(
                    client, "GET", "/bills", params={"per_page": 200, "page": page}
                )
                if not getattr(resp, "is_success", False):
                    return {
                        "zoho_enabled": True,
                        "raw_bills": [],
                        "has_more_zoho": False,
                        "fetched_at": None,
                        "error": f"Zoho /bills HTTP {resp.status_code}",
                    }
                data = resp.json()
                all_bills.extend(data.get("bills") or [])
                has_more = bool((data.get("page_context") or {}).get("has_more_page"))
                if not has_more:
                    has_more_zoho = False
                    break
                if page == capped_pages:
                    has_more_zoho = True
    except httpx.HTTPError as exc:
        logger.warning("fetch_zoho_open_bills failed: %s", exc)
        return {
            "zoho_enabled": True,
            "raw_bills": [],
            "has_more_zoho": False,
            "fetched_at": None,
            "error": str(exc),
        }

    open_raw: list[dict[str, Any]] = []
    for b in all_bills:
        raw_status = str(b.get("status") or "").strip().lower()
        if raw_status not in _OPEN_BILL_STATUSES:
            continue
        total_val = float(b.get("total") or b.get("bcy_total") or 0)
        bal_val = round(
            float(b["balance"] if b.get("balance") is not None else total_val), 2
        )
        if bal_val > 0:
            open_raw.append(b)

    result = {
        "zoho_enabled": True,
        "raw_bills": open_raw,
        "has_more_zoho": has_more_zoho,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "error": None,
    }
    pkg._OPEN_PAYABLES_CACHE[cache_key] = (
        time.monotonic() + _PAYABLES_CACHE_TTL_SEC,
        {**result, "raw_bills": list(open_raw)},
    )
    return result


def build_open_payables_summary(
    fetch_result: dict[str, Any],
    *,
    vendors_rows: list[dict[str, Any]] | None = None,
    attachment_index: dict[str, Any] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Normalize unpaid Zoho supplier bills and group them by vendor."""
    today_ist = today or datetime.now(IST).date()

    by_zoho_id: dict[str, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    for v in vendors_rows or []:
        zid = str(v.get("zoho_contact_id") or "").strip()
        if zid:
            by_zoho_id[zid] = v
        cname = str(v.get("canonical_name") or "").strip().lower()
        if cname:
            by_name[cname] = v
        for al in v.get("aliases") or []:
            al_low = str(al or "").strip().lower()
            if al_low and al_low not in by_name:
                by_name[al_low] = v

    norm_bills: list[dict[str, Any]] = []
    groups: dict[str, dict[str, Any]] = {}

    for b in fetch_result.get("raw_bills") or []:
        raw_status = str(b.get("status") or "").strip().lower()
        if raw_status not in _OPEN_BILL_STATUSES:
            continue
        total_inr = round(float(b.get("total") or b.get("bcy_total") or 0), 2)
        balance_inr = round(
            float(b["balance"] if b.get("balance") is not None else total_inr), 2
        )
        if balance_inr <= 0:
            continue

        zoho_vid = str(b.get("vendor_id") or "").strip()
        raw_vname = str(b.get("vendor_name") or "").strip()
        local_v = by_zoho_id.get(zoho_vid) if zoho_vid else None
        if local_v is None and raw_vname:
            local_v = by_name.get(raw_vname.lower())

        vendor_name = (
            raw_vname
            or (str(local_v.get("canonical_name") or "").strip() if local_v else "")
            or "Unknown Vendor"
        )
        local_vendor_id = str(local_v.get("id") or "") or None if local_v else None
        vendor_kind = local_v.get("vendor_kind") if local_v else None
        specialty = local_v.get("specialty") if local_v else None
        aliases = list(local_v.get("aliases") or []) if local_v else []

        date_str = str(b.get("date") or "")[:10]
        due_str = str(b.get("due_date") or "")[:10]
        bill_dt = _parse_iso_date(date_str)
        due_dt = _parse_iso_date(due_str)
        is_overdue = (raw_status == "overdue") or (due_dt is not None and due_dt < today_ist)
        days_overdue = (
            max((today_ist - due_dt).days, 0) if (is_overdue and due_dt is not None) else 0
        )
        age_days = max((today_ist - bill_dt).days, 0) if bill_dt is not None else 0
        paid_inr = round(max(total_inr - balance_inr, 0.0), 2)

        if is_overdue:
            status = "overdue"
        elif raw_status == "partially_paid" or (total_inr > 0 and 0 < balance_inr < total_inr):
            status = "partially_paid"
        else:
            status = "open"

        bill_obj = {
            "bill_id": str(b.get("bill_id") or ""),
            "bill_number": str(b.get("bill_number") or ""),
            "vendor_id": zoho_vid or None,
            "local_vendor_id": local_vendor_id,
            "vendor_name": vendor_name,
            "vendor_kind": vendor_kind,
            "specialty": specialty,
            "date": date_str,
            "due_date": due_str,
            "total_inr": total_inr,
            "balance_inr": balance_inr,
            "paid_inr": paid_inr,
            "is_overdue": is_overdue,
            "days_overdue": days_overdue,
            "age_days": age_days,
            "status": status,
            "reference_number": str(b.get("reference_number") or ""),
            "notes": str(b.get("notes") or "").strip(),
            "attachment_paths": media_links.resolve_attachments_for_zoho_doc(
                attachment_index,
                zoho_id=str(b.get("bill_id") or ""),
                zoho_type="bill",
                reference_number=str(b.get("reference_number") or ""),
            ),
        }
        norm_bills.append(bill_obj)

        vkey = (
            f"zoho:{zoho_vid}"
            if zoho_vid
            else (
                f"local:{local_vendor_id}"
                if local_vendor_id
                else f"name:{vendor_name.lower()}"
            )
        )
        grp = groups.get(vkey)
        if grp is None:
            grp = {
                "vendor_key": vkey,
                "vendor_id": zoho_vid or None,
                "local_vendor_id": local_vendor_id,
                "vendor_name": vendor_name,
                "vendor_kind": vendor_kind,
                "specialty": specialty,
                "aliases": aliases,
                "open_bill_count": 0,
                "overdue_bill_count": 0,
                "total_payable_inr": 0.0,
                "overdue_total_inr": 0.0,
                "oldest_bill_date": "",
                "bills": [],
            }
            groups[vkey] = grp
        grp["bills"].append(bill_obj)

    vendors_list: list[dict[str, Any]] = []
    for grp in groups.values():
        gbills = grp["bills"]
        gbills.sort(
            key=lambda it: (
                not it["is_overdue"],
                it["due_date"] or "9999-99-99",
                it["date"] or "9999-99-99",
                -it["balance_inr"],
            )
        )
        grp["open_bill_count"] = len(gbills)
        grp["overdue_bill_count"] = sum(1 for it in gbills if it["is_overdue"])
        grp["total_payable_inr"] = round(sum(it["balance_inr"] for it in gbills), 2)
        grp["overdue_total_inr"] = round(
            sum(it["balance_inr"] for it in gbills if it["is_overdue"]), 2
        )
        grp["oldest_bill_date"] = min((it["date"] for it in gbills if it["date"]), default="")
        vendors_list.append(grp)

    vendors_list.sort(key=lambda v: (-v["total_payable_inr"], v["vendor_name"].lower()))
    norm_bills.sort(key=lambda it: (-it["balance_inr"], it["date"] or "9999-99-99"))

    return {
        "total_payable_inr": round(sum(it["balance_inr"] for it in norm_bills), 2),
        "open_bill_count": len(norm_bills),
        "vendor_count": len(vendors_list),
        "overdue_bill_count": sum(1 for it in norm_bills if it["is_overdue"]),
        "overdue_total_inr": round(
            sum(it["balance_inr"] for it in norm_bills if it["is_overdue"]), 2
        ),
        "vendors": vendors_list,
        "bills": norm_bills,
        "has_more_zoho": bool(fetch_result.get("has_more_zoho")),
        "zoho_enabled": bool(fetch_result.get("zoho_enabled")),
        "fetched_at": fetch_result.get("fetched_at"),
        "error": fetch_result.get("error"),
    }


async def get_open_payables_summary(
    sb: Any = None,
    *,
    vendors_rows: list[dict[str, Any]] | None = None,
    attachment_index: dict[str, Any] | None = None,
    force_refresh: bool = False,
    max_pages: int = 10,
) -> dict[str, Any]:
    """Fetch open Zoho supplier bills and enrich with local vendor metadata."""
    fetch_res = await fetch_zoho_open_bills(force_refresh=force_refresh, max_pages=max_pages)
    vrows = vendors_rows
    att_idx = attachment_index

    def _load_vendors() -> list[dict[str, Any]]:
        try:
            return (
                sb.table("vendors")
                .select("id,canonical_name,vendor_kind,specialty,aliases,zoho_contact_id,is_active")
                .eq("is_active", True)
                .execute()
                .data
                or []
            )
        except Exception as exc:
            logger.debug("Vendors preload skipped in get_open_payables_summary: %s", exc)
            return []

    if sb is not None:
        if vrows is None and att_idx is None:
            vrows, att_idx = await asyncio.gather(
                asyncio.to_thread(_load_vendors),
                asyncio.to_thread(media_links.load_goal_attachment_index, sb),
            )
        elif vrows is None:
            vrows = await asyncio.to_thread(_load_vendors)
        elif att_idx is None:
            att_idx = await asyncio.to_thread(media_links.load_goal_attachment_index, sb)
    return build_open_payables_summary(fetch_res, vendors_rows=vrows, attachment_index=att_idx)
