"""Nightly & manual Zoho Books India project P&L cache sync and Owner Pulse snapshot sync."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import logging
import sys
import time
from typing import Any

import httpx

from app.services.zoho.passbook import (
    _extract_party_from_desc,
    list_recent_ledger_transactions,
    query_ledger_passbook,
)

logger = logging.getLogger(__name__)
_LAST_PULSE_SYNC_MONO: dict[tuple[str, int], float] = {}
_LAST_PNL_SYNC_MONO: dict[tuple[str, int], float] = {}
_SYNC_BATCH_CTX: ContextVar[dict[str, Any] | None] = ContextVar("_SYNC_BATCH_CTX", default=None)


def _pkg() -> Any:
    return sys.modules[__package__]


_DEPOSIT_TXN_TYPES = frozenset({"deposit", "sales_without_invoices", "other_income"})


async def _collect_zoho_deposit_docs(
    client: httpx.AsyncClient, pkg: Any, bank_txns: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Filter customer-receipt deposits and hydrate missing descriptions via detail GET (capped <=100)."""
    deposit_docs: list[dict[str, Any]] = []
    detail_fetches = 0
    for bt in bank_txns:
        t_type = str(bt.get("transaction_type") or "").strip().lower()
        if t_type not in _DEPOSIT_TXN_TYPES or str(bt.get("status") or "").strip().lower() == "void":
            continue
        has_inline_keys = bool(
            (bt.get("description") or "").strip()
            or bt.get("tags")
            or bt.get("custom_fields")
            or bt.get("custom_field_hash")
            or bt.get("project_id")
        )
        if not has_inline_keys and bt.get("transaction_id") and detail_fetches < 100:
            detail_fetches += 1
            try:
                d_resp = await pkg._zoho_request(client, "GET", f"/banktransactions/{bt['transaction_id']}")
                if getattr(d_resp, "is_success", False):
                    bt_full = d_resp.json().get("banktransaction") or {}
                    if bt_full:
                        bt = {**bt, **bt_full}
            except httpx.HTTPError:
                pass
        deposit_docs.append(bt)
    return deposit_docs


async def sync_project_financial_caches(
    sb: Any, *, force: bool = True, cooldown_seconds: float = 180.0
) -> dict[str, Any]:
    """Nightly 02:00 IST & manual refresh of zoho_invoiced_cache / zoho_bills_cache / paid_cache_inr.

    Aggregates non-void Zoho invoices, bills, expenses, journals, and deposits per active project
    using Zoho Standard Plan Reporting Tags (zoho_tag_option_id) and cf_project_code, while preserving
    seeded pre-Zoho advances in metadata.opening_paid_inr.
    """
    pkg = _pkg()
    settings = pkg.get_settings()
    if not settings.zoho_enabled:
        return {"synced": 0, "stubbed": True, "reason": "Zoho credentials not configured"}

    org_key = (str(getattr(settings, "zoho_org_id", "") or ""), id(sb))
    if not force:
        last_pnl = _LAST_PNL_SYNC_MONO.get(org_key)
        if last_pnl is not None and (time.monotonic() - last_pnl) < cooldown_seconds:
            return {"synced": 0, "stubbed": False, "skipped_cooldown": True}

    projects = (
        sb.table("projects")
        .select(
            "id,project_code,cf_project_code,zoho_project_id,zoho_tag_id,zoho_tag_option_id,"
            "paid_cache_inr,quoted_total,payment_stage,metadata"
        )
        .eq("status", "active")
        .execute()
        .data
        or []
    )
    if not projects:
        return {"synced": 0, "stubbed": False}

    try:
        async with pkg._zoho_http_client(timeout=20.0) as client:
            inv_ok, invoices = await pkg._list_all_zoho_docs(client, "/invoices", "invoices")
            bill_ok, bills = await pkg._list_all_zoho_docs(client, "/bills", "bills")
            exp_ok, expenses = await pkg._list_all_zoho_docs(client, "/expenses", "expenses")
            jrn_ok, journals = await pkg._list_all_zoho_docs(client, "/journals", "journals")
            bt_ok, bank_txns = await pkg._list_all_zoho_docs(client, "/banktransactions", "banktransactions")
            cp_ok, cust_payments = await pkg._list_all_zoho_docs(client, "/customerpayments", "customerpayments")
            deposit_docs = await _collect_zoho_deposit_docs(client, pkg, bank_txns) if bt_ok else []
            if exp_ok or bill_ok:
                await pkg.backfill_zoho_tagged_expenses_to_supabase(
                    sb,
                    client,
                    projects=projects,
                    exp_docs=[d for d in expenses if d.get("status") != "void"] if exp_ok else [],
                    bill_docs=[d for d in bills if d.get("status") != "void"] if bill_ok else [],
                    cf_name=settings.zoho_project_custom_field,
                )
    except httpx.HTTPError as exc:
        logger.warning("sync_project_financial_caches failed: %s", exc)
        return {"synced": 0, "stubbed": False, "error": str(exc)}

    if not (inv_ok or bill_ok or exp_ok or jrn_ok or bt_ok or cp_ok):
        return {"synced": 0, "stubbed": False, "error": "Failed to fetch Zoho invoices, bills, expenses, journals, and receipts"}

    cf_name = settings.zoho_project_custom_field
    inv_docs = [doc for doc in invoices if doc.get("status") != "void"]
    bill_docs = [doc for doc in bills if doc.get("status") != "void"]
    exp_docs = [doc for doc in expenses if doc.get("status") != "void"]
    jrn_docs = [doc for doc in journals if doc.get("status") != "void"]
    cp_docs = [doc for doc in cust_payments if doc.get("status") != "void"]

    synced = 0
    for prj in projects:
        opt_id = str(prj.get("zoho_tag_option_id") or "").strip()
        pcode = str(prj.get("cf_project_code") or prj.get("project_code") or "").strip().lower()
        zp_id = str(prj.get("zoho_project_id") or "").strip()
        if not (opt_id or pcode or zp_id):
            continue

        def _matches(tag_opts: set[str], codes: set[str], doc_zp: str) -> bool:
            if opt_id and opt_id in tag_opts:
                return True
            if pcode and pcode in codes:
                return True
            if zp_id and doc_zp and zp_id == doc_zp:
                return True
            return False

        patch: dict[str, Any] = {"zoho_synced_at": "now()"}
        if inv_ok:
            inv_total = sum(
                pkg.extract_project_matched_doc_amount(doc, cf_name, _matches)
                for doc in inv_docs
            )
            patch["zoho_invoiced_cache"] = round(inv_total, 2)
        bill_total = 0.0
        if bill_ok:
            bill_total = sum(
                pkg.extract_project_matched_doc_amount(doc, cf_name, _matches)
                for doc in bill_docs
            )
            patch["zoho_bills_cache"] = round(bill_total, 2)
        exp_total = 0.0
        if exp_ok:
            exp_total = sum(
                pkg.extract_project_matched_doc_amount(doc, cf_name, _matches)
                for doc in exp_docs
            )
        jrn_total = 0.0
        if jrn_ok:
            jrn_total = sum(
                pkg.extract_project_matched_doc_amount(doc, cf_name, _matches, is_journal=True)
                for doc in jrn_docs
            )
        if bill_ok or exp_ok or jrn_ok:
            patch["cost_cache_inr"] = round(bill_total + exp_total + jrn_total, 2)

        if bt_ok and cp_ok:
            zoho_paid_total = round(
                sum(pkg.extract_project_matched_doc_amount(doc, cf_name, _matches) for doc in deposit_docs)
                + sum(pkg.extract_project_matched_doc_amount(doc, cf_name, _matches) for doc in cp_docs),
                2,
            )
            meta = dict(prj.get("metadata") or {}) if isinstance(prj.get("metadata"), dict) else {}
            raw_opening = meta.get("opening_paid_inr")
            if raw_opening is None:
                opening_paid = round(max(float(prj.get("paid_cache_inr") or 0) - zoho_paid_total, 0.0), 2)
                meta["opening_paid_inr"] = opening_paid
                patch["metadata"] = meta
            else:
                opening_paid = round(float(raw_opening), 2)
            new_paid = round(opening_paid + zoho_paid_total, 2)
            patch["paid_cache_inr"] = new_paid
            quoted_v = float(prj.get("quoted_total") or 0)
            cur_pay_stage = str(prj.get("payment_stage") or "advance_pending")
            if quoted_v > 0 and new_paid >= quoted_v:
                patch["payment_stage"] = "payment_complete"
            elif new_paid > 0 and cur_pay_stage == "advance_pending":
                patch["payment_stage"] = "advance_in"

        sb.table("projects").update(patch).eq("id", prj["id"]).execute()
        synced += 1

    _LAST_PNL_SYNC_MONO[org_key] = time.monotonic()
    return {"synced": synced, "stubbed": False}


def _apply_pulse_updates_sync(sb: Any, pkg: Any, zoho_accs: list[dict[str, Any]]) -> int:
    """Match Zoho bank/cash accounts to local payment_accounts and update changed balances."""
    synced = 0
    updated_rows = 0
    first_matched_id: str | None = None
    local_accs = sb.table("payment_accounts").select("*").eq("is_active", True).execute().data or []
    local_accs.sort(key=lambda a: int(a.get("sort_order") or 0))
    zoho_by_id = {
        str(z.get("account_id")): z
        for z in zoho_accs
        if z.get("account_id") and z.get("is_active") is not False
    }
    claimed_zoho_ids = {
        str(la["zoho_account_id"])
        for la in local_accs
        if la.get("zoho_account_id") and str(la["zoho_account_id"]) in zoho_by_id
    }
    for la in local_accs:
        match = zoho_by_id.get(str(la["zoho_account_id"])) if la.get("zoho_account_id") else None
        if not match:
            match = pkg._pick_matching_zoho_bank_account(la, zoho_accs, claimed_zoho_ids)
        if not match:
            continue
        zid = str(match["account_id"])
        claimed_zoho_ids.add(zid)
        if first_matched_id is None:
            first_matched_id = str(la["id"])
        new_bal = round(float(match.get("balance") or 0), 2)
        old_bal = round(float(la.get("cached_balance_inr") or 0), 2)
        needs_write = (
            zid != str(la.get("zoho_account_id") or "")
            or abs(new_bal - old_bal) >= 0.005
            or not la.get("balance_synced_at")
        )
        if needs_write:
            sb.table("payment_accounts").update(
                {
                    "zoho_account_id": zid,
                    "cached_balance_inr": new_bal,
                    "balance_synced_at": "now()",
                }
            ).eq("id", la["id"]).execute()
            updated_rows += 1
        synced += 1
    if synced > 0 and updated_rows == 0 and first_matched_id:
        sb.table("payment_accounts").update({"balance_synced_at": "now()"}).eq("id", first_matched_id).execute()
    return synced


async def sync_owner_pulse_snapshot(sb: Any) -> dict[str, Any]:
    """Refresh Zoho Bank/Cash/Float balances into payment_accounts.cached_balance_inr."""
    pkg = _pkg()
    settings = pkg.get_settings()
    if not settings.zoho_enabled:
        return {"ok": True, "stubbed": True, "accounts_synced": 0}

    try:
        async with pkg._zoho_http_client(timeout=15.0) as client:
            resp = await pkg._zoho_request(client, "GET", "/bankaccounts")
            if not resp.is_success:
                return {"ok": False, "error": f"Zoho /bankaccounts HTTP {resp.status_code}"}
            zoho_accs = resp.json().get("bankaccounts") or []
            synced = await asyncio.to_thread(_apply_pulse_updates_sync, sb, pkg, zoho_accs)
    except httpx.HTTPError as exc:
        logger.warning("sync_owner_pulse_snapshot failed: %s", exc)
        return {"ok": False, "error": str(exc)}

    _LAST_PULSE_SYNC_MONO[(str(getattr(settings, "zoho_org_id", "") or ""), id(sb))] = time.monotonic()
    return {"ok": True, "stubbed": False, "accounts_synced": synced}


def _parse_iso_utc(raw: Any) -> datetime | None:
    if not raw or not isinstance(raw, str) or raw == "now()":
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


@asynccontextmanager
async def coalesce_zoho_sync(sb: Any, *, suppress_sync: bool = False):
    """Coalesce multiple Zoho writes in one turn into a single Owner Pulse balance sync."""
    state: dict[str, Any] = {"dirty": False, "suppress": bool(suppress_sync)}
    token = _SYNC_BATCH_CTX.set(state)
    try:
        yield state
    finally:
        _SYNC_BATCH_CTX.reset(token)
        if state["dirty"] and not state["suppress"]:
            await best_effort_sync_after_mutation(sb)


async def best_effort_sync_after_mutation(sb: Any) -> None:
    """Refresh Owner Pulse balances after a Zoho write without ever failing the committed write."""
    pkg = _pkg()
    if sb is None or not pkg.get_settings().zoho_enabled:
        return
    pkg.invalidate_zoho_ledger_cache()
    ctx = _SYNC_BATCH_CTX.get()
    if ctx is not None:
        ctx["dirty"] = True
        return
    try:
        await pkg.sync_owner_pulse_snapshot(sb)
    except Exception as exc:
        logger.warning("Post-mutation Zoho balance sync skipped: %s", exc)


async def ensure_fresh_owner_pulse(sb: Any, max_age_seconds: float = 300.0) -> None:
    """Silently refresh Owner Pulse if the last Zoho balance sync is older than max_age_seconds."""
    pkg = _pkg()
    settings = pkg.get_settings()
    if sb is None or not settings.zoho_enabled:
        return
    cache_key = (str(getattr(settings, "zoho_org_id", "") or ""), id(sb))
    last_mono = _LAST_PULSE_SYNC_MONO.get(cache_key)
    if last_mono is not None and (time.monotonic() - last_mono) < max_age_seconds:
        return

    rows = await asyncio.to_thread(
        lambda: (
            sb.table("payment_accounts")
            .select("balance_synced_at")
            .eq("is_active", True)
            .execute()
            .data
            or []
        )
    )
    newest_dt = max(
        (dt for r in rows if (dt := _parse_iso_utc(r.get("balance_synced_at"))) is not None),
        default=None,
    )
    if newest_dt is not None:
        age_secs = (datetime.now(timezone.utc) - newest_dt).total_seconds()
        if 0.0 <= age_secs < max_age_seconds:
            _LAST_PULSE_SYNC_MONO[cache_key] = time.monotonic() - age_secs
            return

    await best_effort_sync_after_mutation(sb)


__all__ = [
    "_extract_party_from_desc",
    "best_effort_sync_after_mutation",
    "coalesce_zoho_sync",
    "ensure_fresh_owner_pulse",
    "list_recent_ledger_transactions",
    "query_ledger_passbook",
    "sync_owner_pulse_snapshot",
    "sync_project_financial_caches",
]
