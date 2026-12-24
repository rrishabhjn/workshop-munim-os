"""Zoho Books India Job-Costing COGS Accounts, Upfront Splits, Reclass Journals & Sync Backfill."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
import sys
from typing import Any
import uuid

import httpx

from app.services.goal_primitives import (
    IST,
    build_zoho_standard_order_tags,
    classify_external_error,
)
from app.services.zoho.bridge import zoho_http_error_result
from app.services.zoho.contacts import NON_PAYEE_WORDS
from app.services.zoho.inventory_ledger import _clean_zoho_text, _extract_zoho_error

logger = logging.getLogger(__name__)

SITE_FREIGHT_COGS_ACCOUNT_NAME = "Site Freight & Delivery"
DIRECT_SITE_EXPENSE_COGS_ACCOUNT_NAME = "Direct Site Expenses"
SITE_COST_BUCKETS: tuple[str, ...] = ("materials", "subcontractor", "transport", "site_other")

_SUBCONTRACTOR_HINTS = (
    "subcontractor",
    "contractor",
    "painter",
    "polisher",
    "theka",
    "cushion",
    "fitting",
    "job work",
    "jobwork",
    "carpenter",
    "consultant expense",
)
_MATERIAL_HINTS = (
    "raw_materials",
    "raw material",
    "materials",
    "cost of goods sold",
    "merchandise",
    "ply",
    "plywood",
    "laminate",
    "sunmica",
    "hardware",
    "glass",
    "foam",
    "fabric",
    "veneer",
    "hdhmr",
    "mdf",
    "fevicol",
)
_TRANSPORT_HINTS = (
    "transport_freight",
    "transport",
    "transportation",
    "freight",
    "delivery",
    "cartage",
    "bhada",
    "bhaada",
    "tempo",
    "automobile",
    "travel",
    "fuel",
    "diesel",
    "petrol",
    "toll",
)


def _pkg() -> Any:
    return sys.modules[__package__]


def expense_category_to_cost_bucket(category_or_account: str | None) -> str:
    """Map an expense category code or Zoho account name to one of the 4 site COGS buckets."""
    raw = str(category_or_account or "").strip().lower()
    if not raw:
        return "site_other"
    if raw == "contractor_labor" or any(k in raw for k in _SUBCONTRACTOR_HINTS):
        return "subcontractor"
    if raw == "raw_materials" or any(k in raw for k in _MATERIAL_HINTS):
        return "materials"
    if raw == "transport_freight" or any(k in raw for k in _TRANSPORT_HINTS):
        return "transport"
    return "site_other"


async def _find_or_create_custom_cogs_account(
    client: httpx.AsyncClient,
    accounts: list[dict[str, Any]],
    *,
    target_name: str,
    match_keywords: tuple[str, ...],
    description: str,
    fallback_category: str,
) -> dict[str, Any] | None:
    pkg = _pkg()
    active_cogs = [
        a
        for a in (accounts or [])
        if a.get("account_type") == "cost_of_goods_sold"
        and a.get("is_active", True)
        and not a.get("is_system_account")
    ]
    target_low = target_name.lower()
    exact = next(
        (a for a in active_cogs if (a.get("account_name") or "").strip().lower() == target_low),
        None,
    )
    if exact:
        return exact
    for kw in match_keywords:
        hit = next(
            (a for a in active_cogs if kw in (a.get("account_name") or "").strip().lower()),
            None,
        )
        if hit:
            return hit
    try:
        resp = await pkg._zoho_request(
            client,
            "POST",
            "/chartofaccounts",
            json_body={
                "account_name": target_name,
                "account_type": "cost_of_goods_sold",
                "description": description,
            },
        )
        if resp.is_success:
            created = resp.json().get("chart_of_account") or resp.json().get("account") or {}
            if created.get("account_id"):
                pkg._COA_CACHE.clear()
                return created
    except Exception as exc:
        logger.warning("Auto-create COGS account '%s' skipped: %s", target_name, exc)
    return pkg._pick_zoho_expense_account(accounts, fallback_category)


async def pick_or_create_site_cogs_account(
    client: httpx.AsyncClient,
    accounts: list[dict[str, Any]],
    *,
    cost_bucket: str,
) -> dict[str, Any] | None:
    """Resolve (or auto-create) the dedicated Zoho COGS account for a site cost bucket."""
    pkg = _pkg()
    bucket = str(cost_bucket or "site_other").strip().lower()
    if bucket == "materials":
        return pkg._pick_zoho_expense_account(accounts, "raw_materials")
    if bucket == "subcontractor":
        active_cogs = [
            a
            for a in (accounts or [])
            if a.get("account_type") == "cost_of_goods_sold" and a.get("is_active", True)
        ]
        hit = next(
            (a for a in active_cogs if "subcontractor" in (a.get("account_name") or "").strip().lower()),
            None,
        )
        return hit or pkg._pick_zoho_expense_account(accounts, "contractor_labor")
    if bucket == "transport":
        return await _find_or_create_custom_cogs_account(
            client,
            accounts,
            target_name=SITE_FREIGHT_COGS_ACCOUNT_NAME,
            match_keywords=("site freight & delivery", "site freight", "freight"),
            description="Direct customer-site delivery, tempo, and freight COGS tracked by Munim OS",
            fallback_category="transport_freight",
        )
    return await _find_or_create_custom_cogs_account(
        client,
        accounts,
        target_name=DIRECT_SITE_EXPENSE_COGS_ACCOUNT_NAME,
        match_keywords=("direct site expenses", "job costing"),
        description="Direct customer-site miscellaneous expenses COGS tracked by Munim OS",
        fallback_category="other_expense",
    )


def pick_reclass_credit_account(
    accounts: list[dict[str, Any]],
    *,
    source_account_name: str | None = None,
    cost_bucket: str = "site_other",
) -> dict[str, Any] | None:
    """Resolve the untagged Credit offset account for a retroactive expense reclass journal."""
    pkg = _pkg()
    active_non_stock = [
        a
        for a in (accounts or [])
        if a.get("is_active", True)
        and not a.get("is_system_account")
        and a.get("account_type") in ("expense", "cost_of_goods_sold", "other_expense")
    ]
    if source_account_name and source_account_name.strip():
        s_low = source_account_name.strip().lower()
        exact = next(
            (a for a in active_non_stock if (a.get("account_name") or "").strip().lower() == s_low),
            None,
        )
        if exact:
            return exact
        sub = next(
            (a for a in active_non_stock if s_low in (a.get("account_name") or "").strip().lower()),
            None,
        )
        if sub:
            return sub
    fallback_map = {
        "subcontractor": "contractor_labor",
        "materials": "raw_materials",
        "transport": "transport_freight",
        "site_other": "other_expense",
    }
    return pkg._pick_zoho_expense_account(accounts, fallback_map.get(cost_bucket, "other_expense"))


async def build_upfront_split_line_items(
    sb: Any,
    client: httpx.AsyncClient,
    accounts: list[dict[str, Any]],
    *,
    site_splits: list[dict[str, Any]],
    total_amount_inr: float,
    expense_category: str | None = None,
    notes: str = "",
    is_bill: bool = False,
) -> tuple[list[dict[str, Any]], bool]:
    """Build multi-line Zoho Expense/Bill line_items with per-site COGS accounts & Reporting Tags."""
    pkg = _pkg()
    settings = pkg.get_settings()
    default_bucket = expense_category_to_cost_bucket(expense_category)
    line_items: list[dict[str, Any]] = []
    has_any_tags = False
    site_total = 0.0

    for sp in site_splits or []:
        pid = str(sp.get("project_id") or "").strip()
        amt = round(float(sp.get("amount_inr") or 0), 2)
        if not pid or amt <= 0:
            continue
        bucket = str(sp.get("cost_bucket") or default_bucket).strip().lower()
        if bucket not in SITE_COST_BUCKETS:
            bucket = default_bucket
        bridge = await pkg.ensure_project_zoho_bridge(sb, pid) if sb is not None else {}
        order_tags = build_zoho_standard_order_tags(
            project_code=bridge.get("cf_project_code"),
            zoho_tag_id=bridge.get("zoho_tag_id") or settings.zoho_project_tag_id,
            zoho_tag_option_id=bridge.get("zoho_tag_option_id"),
            custom_field_api_name=settings.zoho_project_custom_field,
        )
        line_tags = {"tags": order_tags["tags"]} if order_tags.get("tags") else {}
        if line_tags:
            has_any_tags = True
        cogs_acc = await pick_or_create_site_cogs_account(client, accounts, cost_bucket=bucket)
        if not cogs_acc:
            continue
        proj_prefix = f"[{bridge['cf_project_code']}] " if bridge.get("cf_project_code") else ""
        label_txt = _clean_zoho_text(f"{proj_prefix}{sp.get('notes') or notes or bucket.replace('_', ' ').title()}", 95)
        if is_bill:
            line_items.append(
                {
                    "account_id": cogs_acc["account_id"],
                    "name": label_txt or "Site Expense",
                    "quantity": 1,
                    "rate": amt,
                    **line_tags,
                }
            )
        else:
            line_items.append(
                {
                    "account_id": cogs_acc["account_id"],
                    "amount": amt,
                    "description": label_txt or "Site Expense",
                    **line_tags,
                }
            )
        site_total = round(site_total + amt, 2)

    remainder = round(float(total_amount_inr or 0) - site_total, 2)
    if remainder > 0.01:
        overhead_acc = pkg._pick_zoho_expense_account(accounts, expense_category or "other_expense")
        if overhead_acc:
            oh_label = _clean_zoho_text(f"[Overhead] {notes or 'Workshop Overhead'}", 95)
            if is_bill:
                line_items.append(
                    {
                        "account_id": overhead_acc["account_id"],
                        "name": oh_label or "Workshop Overhead",
                        "quantity": 1,
                        "rate": remainder,
                    }
                )
            else:
                line_items.append(
                    {
                        "account_id": overhead_acc["account_id"],
                        "amount": remainder,
                        "description": oh_label or "Workshop Overhead",
                    }
                )

    return line_items, has_any_tags


async def post_site_expense_reclass_journal_to_zoho(
    sb: Any,
    *,
    allocations: list[dict[str, Any]],
    source_account_name: str | None = None,
    party_name: str = "",
    reference_number: str,
    journal_date: str | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """Post 1 non-cash Zoho Manual Journal: Dr. Site COGS [Tag(s)] / Cr. Original Account [Untagged]."""
    pkg = _pkg()
    settings = pkg.get_settings()
    clean_allocs = [a for a in (allocations or []) if a.get("project_id") and float(a.get("amount_inr") or 0) > 0]
    total_amt = round(sum(float(a["amount_inr"]) for a in clean_allocs), 2)
    if not clean_allocs or total_amt <= 0:
        return {
            "ok": False,
            "status_code": 400,
            "error_kind": "validation_400",
            "error": {"message": "At least one positive site allocation is required."},
        }

    if not settings.zoho_enabled:
        return {
            "ok": True,
            "stubbed": True,
            "status_code": 200,
            "error_kind": "none",
            "zoho_type": "journal",
            "zoho_id": f"STUB-{reference_number}",
        }

    bridges: dict[str, dict[str, Any]] = {}
    for a in clean_allocs:
        pid = str(a["project_id"])
        if pid not in bridges:
            bridges[pid] = await pkg.ensure_project_zoho_bridge(sb, pid)

    clean_date = journal_date or datetime.now(IST).date().isoformat()
    primary_bucket = str(clean_allocs[0].get("cost_bucket") or "site_other")
    party_clean = _clean_zoho_text(party_name or "Expense", 40)

    try:
        async with pkg._zoho_http_client(timeout=15.0) as client:
            existing_id = await pkg._find_existing_by_reference(
                client, "/journals", "journals", "journal_id", reference_number
            )
            if existing_id:
                return {
                    "ok": True,
                    "status_code": 200,
                    "error_kind": "none",
                    "zoho_type": "journal",
                    "zoho_id": existing_id,
                    "deduped": True,
                }

            accounts = await pkg._get_chart_of_accounts(client)
            debit_lines: list[dict[str, Any]] = []
            has_tags = False
            for a in clean_allocs:
                pid = str(a["project_id"])
                amt = round(float(a["amount_inr"]), 2)
                bucket = str(a.get("cost_bucket") or primary_bucket)
                br = bridges.get(pid) or {}
                order_tags = build_zoho_standard_order_tags(
                    project_code=br.get("cf_project_code"),
                    zoho_tag_id=br.get("zoho_tag_id") or settings.zoho_project_tag_id,
                    zoho_tag_option_id=br.get("zoho_tag_option_id"),
                    custom_field_api_name=settings.zoho_project_custom_field,
                )
                d_tags = {"tags": order_tags["tags"]} if order_tags.get("tags") else {}
                if d_tags:
                    has_tags = True
                d_acc = await pick_or_create_site_cogs_account(client, accounts, cost_bucket=bucket)
                if not d_acc:
                    return {
                        "ok": False,
                        "status_code": 400,
                        "error_kind": "validation_400",
                        "error": {"message": f"Missing Zoho COGS account for bucket '{bucket}'."},
                    }
                proj_prefix = f"[{br['cf_project_code']}] " if br.get("cf_project_code") else ""
                line_note = _clean_zoho_text(f"[Site Exp] {proj_prefix}{party_clean} {a.get('notes') or notes}", 95)
                debit_lines.append(
                    {
                        "account_id": d_acc["account_id"],
                        "debit_or_credit": "debit",
                        "amount": amt,
                        "description": line_note or "[Site Exp]",
                        **d_tags,
                    }
                )

            credit_acc = pick_reclass_credit_account(
                accounts,
                source_account_name=source_account_name,
                cost_bucket=primary_bucket,
            )
            if not credit_acc:
                return {
                    "ok": False,
                    "status_code": 400,
                    "error_kind": "validation_400",
                    "error": {"message": "Missing Zoho offset account for expense reclassification."},
                }

            # CRITICAL: Credit line stays UNTAGGED and free of PRJ-* codes so project reporting sums ONLY Debit lines.
            credit_desc = _clean_zoho_text(f"[Site Exp Offset] {party_clean}", 95) or "[Site Exp Offset]"
            hdr_note = _clean_zoho_text(f"[Site Exp Reclass] {party_clean} {notes}", 95) or "[Site Exp Reclass]"
            payload = {
                "journal_date": clean_date,
                "reference_number": reference_number,
                "notes": hdr_note,
                "line_items": [
                    *debit_lines,
                    {
                        "account_id": credit_acc["account_id"],
                        "debit_or_credit": "credit",
                        "amount": total_amt,
                        "description": credit_desc,
                    },
                ],
            }
            resp = await pkg._post_zoho_with_order_tag_fallback(
                client, "/journals", payload, has_order_tags=has_tags
            )
            if resp.is_success:
                jid = (resp.json().get("journal") or {}).get("journal_id")
                return {
                    "ok": True,
                    "status_code": resp.status_code,
                    "error_kind": "none",
                    "zoho_type": "journal",
                    "zoho_id": jid,
                }
            return {
                "ok": False,
                "status_code": resp.status_code,
                "error_kind": classify_external_error(resp.status_code),
                "error": _extract_zoho_error(resp, "Zoho Expense Reclass Journal error"),
            }
    except httpx.TimeoutException as exc:
        logger.warning("Zoho post_site_expense_reclass_journal_to_zoho timeout: %s", exc)
        return {
            "ok": False,
            "status_code": 504,
            "error_kind": "transient_5xx",
            "error": {"message": f"Zoho Journal request timed out: {exc}"},
        }
    except httpx.HTTPError as exc:
        logger.warning("Zoho post_site_expense_reclass_journal_to_zoho HTTP error: %s", exc)
        return zoho_http_error_result(exc, prefix="Zoho Journal HTTP error", default_status=502, as_dict_error=True)


async def backfill_zoho_tagged_expenses_to_supabase(
    sb: Any,
    client: httpx.AsyncClient,
    *,
    projects: list[dict[str, Any]],
    exp_docs: list[dict[str, Any]],
    bill_docs: list[dict[str, Any]],
    cf_name: str,
) -> int:
    """Reconcile pre-existing Zoho-tagged expenses/bills into expense_allocations (<=50 detail GETs)."""
    pkg = _pkg()
    if sb is None or not projects:
        return 0

    try:
        ex_allocs = (
            sb.table("expense_allocations")
            .select("zoho_source_type,zoho_source_id,zoho_reference_number,is_undone")
            .eq("is_undone", False)
            .execute()
            .data
            or []
        )
        inv_movs = (
            sb.table("inventory_movements")
            .select("zoho_txn_id,zoho_reference_number,is_undone,metadata")
            .eq("is_undone", False)
            .execute()
            .data
            or []
        )
        vendor_rows = (
            sb.table("vendors")
            .select("id,canonical_name,aliases,is_active")
            .eq("is_active", True)
            .execute()
            .data
            or []
        )
    except Exception as exc:
        logger.debug("Expense backfill pre-read skipped: %s", exc)
        return 0

    def _norm_tok(raw: str | None) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]+", " ", str(raw or "").lower())).strip()

    vendor_id_by_tok: dict[str, str] = {}
    for vr in vendor_rows:
        vid = str(vr.get("id") or "").strip()
        if not vid:
            continue
        for nm in [vr.get("canonical_name"), *(vr.get("aliases") or [])]:
            tok = _norm_tok(nm)
            if tok:
                vendor_id_by_tok[tok] = vid

    known_sources = {
        (str(r.get("zoho_source_type") or ""), str(r.get("zoho_source_id") or ""))
        for r in ex_allocs
        if r.get("zoho_source_id")
    }
    known_refs = {
        str(r.get("zoho_reference_number") or "").strip()
        for r in [*ex_allocs, *inv_movs]
        if r.get("zoho_reference_number")
    }
    inv_txn_ids = {str(r.get("zoho_txn_id") or "").strip() for r in inv_movs if r.get("zoho_txn_id")}
    for r in inv_movs:
        meta = r.get("metadata") or {}
        if meta.get("freight_zoho_txn_id"):
            inv_txn_ids.add(str(meta["freight_zoho_txn_id"]).strip())
        if meta.get("freight_zoho_reference_number"):
            known_refs.add(str(meta["freight_zoho_reference_number"]).strip())

    prj_matchers: list[tuple[dict[str, Any], str, str, str]] = []
    for prj in projects:
        opt_id = str(prj.get("zoho_tag_option_id") or "").strip()
        pcode = str(prj.get("cf_project_code") or prj.get("project_code") or "").strip().lower()
        zp_id = str(prj.get("zoho_project_id") or "").strip()
        if opt_id or pcode or zp_id:
            prj_matchers.append((prj, opt_id, pcode, zp_id))

    detail_fetches = 0
    inserted = 0
    now_iso = datetime.now(timezone.utc).isoformat()

    for src_type, docs, id_key, ep_prefix, obj_key in (
        ("expense", exp_docs, "expense_id", "/expenses", "expense"),
        ("bill", bill_docs, "bill_id", "/bills", "bill"),
    ):
        for raw_doc in docs:
            src_id = str(raw_doc.get(id_key) or "").strip()
            if not src_id or src_id in inv_txn_ids or (src_type, src_id) in known_sources:
                continue
            ref_no = str(raw_doc.get("reference_number") or "").strip()
            if ref_no and ref_no in known_refs:
                continue
            doc = raw_doc
            has_keys = bool(
                doc.get("tags")
                or doc.get("custom_fields")
                or doc.get("custom_field_hash")
                or doc.get("line_items")
                or doc.get("project_id")
            )
            desc_blob = f"{doc.get('description') or ''} {doc.get('notes') or ''}"
            if not has_keys and ("prj-" in desc_blob.lower()) and detail_fetches < 50:
                detail_fetches += 1
                try:
                    d_resp = await pkg._zoho_request(client, "GET", f"{ep_prefix}/{src_id}")
                    if getattr(d_resp, "is_success", False):
                        full_obj = d_resp.json().get(obj_key) or {}
                        if full_obj:
                            doc = {**doc, **full_obj}
                except httpx.HTTPError:
                    pass

            batch_id = str(uuid.uuid4())
            doc_date = str(doc.get("date") or datetime.now(IST).date().isoformat())[:10]
            party = str(doc.get("vendor_name") or "").strip()
            if not party:
                clean_desc = re.sub(r"^(?:\[[^\]]+\]\s*)+", "", str(doc.get("description") or "").strip()).strip()
                if "—" in clean_desc:
                    cand = clean_desc.split("—", 1)[0].strip(" :-")
                    if cand and len(cand) <= 45 and cand.lower() not in NON_PAYEE_WORDS:
                        party = cand
            matched_vendor_id = vendor_id_by_tok.get(_norm_tok(party)) if party else None
            acc_hint = str(doc.get("account_name") or ("raw_materials" if src_type == "bill" else "")).strip()
            bucket = expense_category_to_cost_bucket(acc_hint or desc_blob)
            doc_hits = 0

            for prj, opt_id, pcode, zp_id in prj_matchers:
                def _match(tag_opts: set[str], codes: set[str], doc_zp: str, _o=opt_id, _c=pcode, _z=zp_id) -> bool:
                    return bool((_o and _o in tag_opts) or (_c and _c in codes) or (_z and doc_zp and _z == doc_zp))

                amt = round(float(pkg.extract_project_matched_doc_amount(doc, cf_name, _match) or 0.0), 2)
                if amt <= 0:
                    continue
                sync_ref = f"ZSYNC-{src_type[:3].upper()}-{src_id}-{str(prj['id'])[:8]}"
                if sync_ref in known_refs:
                    continue
                try:
                    sb.table("expense_allocations").insert(
                        {
                            "id": str(uuid.uuid4()),
                            "batch_id": batch_id,
                            "allocation_kind": "direct_site",
                            "project_id": prj["id"],
                            "vendor_id": matched_vendor_id,
                            "party_name": party or None,
                            "cost_bucket": bucket,
                            "allocation_date": doc_date,
                            "amount_inr": amt,
                            "zoho_source_type": src_type,
                            "zoho_source_id": src_id,
                            "zoho_sync_status": "synced",
                            "zoho_reference_number": sync_ref,
                            "source_channel": "zoho_sync",
                            "notes": _clean_zoho_text(doc.get("description") or doc.get("notes") or "", 180) or None,
                            "metadata": {"zoho_account_name": acc_hint or None},
                            "created_at": now_iso,
                            "updated_at": now_iso,
                        }
                    ).execute()
                    known_refs.add(sync_ref)
                    doc_hits += 1
                    inserted += 1
                except Exception as exc:
                    logger.debug("Expense backfill insert skipped for %s: %s", sync_ref, exc)

            if doc_hits:
                known_sources.add((src_type, src_id))

    return inserted
