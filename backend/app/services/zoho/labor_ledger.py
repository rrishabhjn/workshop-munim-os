"""Zoho Books India Contra-Expense Journals for Site Labor COGS Attribution."""

from __future__ import annotations

from datetime import datetime
import logging
import sys
from typing import Any

import httpx

from app.services.goal_primitives import IST, build_zoho_standard_order_tags, classify_external_error
from app.services.zoho.inventory_ledger import _clean_zoho_text, _extract_zoho_error

logger = logging.getLogger(__name__)

CONTRA_SALARY_ACCOUNT_NAME = "Salaries Allocated to Projects"


def _pkg() -> Any:
    return sys.modules[__package__]


def _pick_direct_labor_cogs_account(accounts: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Resolve the Zoho COGS 'Labor' account (distinct from 'Subcontractor')."""
    active_cogs = [
        a
        for a in (accounts or [])
        if a.get("account_type") == "cost_of_goods_sold" and a.get("is_active", True)
    ]
    for target in ("labor", "direct site labor", "direct labor"):
        hit = next(
            (a for a in active_cogs if (a.get("account_name") or "").strip().lower() == target),
            None,
        )
        if hit:
            return hit
    return next(
        (
            a
            for a in active_cogs
            if "labor" in (a.get("account_name") or "").strip().lower()
            and "subcontractor" not in (a.get("account_name") or "").strip().lower()
        ),
        None,
    ) or (active_cogs[0] if active_cogs else None)


async def _pick_or_create_contra_salary_account(
    client: httpx.AsyncClient, accounts: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Resolve or auto-create Operating Expense contra account 'Salaries Allocated to Projects'."""
    pkg = _pkg()
    active_exp = [
        a
        for a in (accounts or [])
        if a.get("account_type") in ("expense", "other_expense") and a.get("is_active", True)
    ]
    target_low = CONTRA_SALARY_ACCOUNT_NAME.lower()
    hit = next(
        (a for a in active_exp if (a.get("account_name") or "").strip().lower() == target_low),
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
                "account_name": CONTRA_SALARY_ACCOUNT_NAME,
                "account_type": "expense",
                "description": "Contra-expense offset for salaried labor allocated to customer projects (COGS)",
            },
        )
        if resp.is_success:
            created = resp.json().get("chart_of_account") or resp.json().get("account") or {}
            if created.get("account_id"):
                pkg._COA_CACHE.clear()
                return created
    except Exception as exc:
        logger.warning("Auto-create '%s' CoA failed, falling back to Salaries: %s", CONTRA_SALARY_ACCOUNT_NAME, exc)

    return pkg._pick_zoho_expense_account(accounts, "salary_wages")


async def post_site_labor_journal_to_zoho(
    sb: Any,
    *,
    project_id: str,
    person_name: str,
    amount_inr: float,
    days: float,
    extra_hours: float = 0.0,
    reference_number: str,
    journal_date: str | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """Post 1 non-cash Zoho Manual Journal: Dr. Labor [Project Tag] / Cr. Salaries Allocated [Untagged]."""
    pkg = _pkg()
    settings = pkg.get_settings()
    amt = round(float(amount_inr or 0), 2)
    if amt <= 0:
        return {
            "ok": False,
            "status_code": 400,
            "error_kind": "validation_400",
            "error": {"message": "Site labor amount must be greater than ₹0."},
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

    bridge = await pkg.ensure_project_zoho_bridge(sb, project_id)
    order_tags = build_zoho_standard_order_tags(
        project_code=bridge.get("cf_project_code"),
        zoho_tag_id=bridge.get("zoho_tag_id") or settings.zoho_project_tag_id,
        zoho_tag_option_id=bridge.get("zoho_tag_option_id"),
        custom_field_api_name=settings.zoho_project_custom_field,
    )
    debit_tags = {"tags": order_tags["tags"]} if order_tags.get("tags") else {}
    proj_prefix = f"[{bridge['cf_project_code']}] " if bridge.get("cf_project_code") else ""
    clean_date = journal_date or datetime.now(IST).date().isoformat()
    eh_str = f" ({extra_hours:+g}h)" if abs(float(extra_hours or 0)) >= 0.01 else ""
    desc = _clean_zoho_text(
        f"[Labor] {proj_prefix}{person_name} {days:g}d{eh_str} {notes}".strip(),
        95,
    ) or "[Labor]"
    # Keep Credit description free of PRJ-* codes so project reporting attribution sums ONLY the Debit line.
    credit_desc = _clean_zoho_text(
        f"[Labor Offset] {person_name} {days:g}d{eh_str}".strip(),
        95,
    ) or "[Labor Offset]"

    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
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
            cogs_labor = _pick_direct_labor_cogs_account(accounts)
            contra_salary = await _pick_or_create_contra_salary_account(client, accounts)
            if not cogs_labor or not contra_salary:
                return {
                    "ok": False,
                    "status_code": 400,
                    "error_kind": "validation_400",
                    "error": {"message": "Missing Zoho COGS Labor or Salaries contra-expense account."},
                }

            # CRITICAL: Project tag ONLY on Debit line so extract_project_matched_doc_amount adds +amt cleanly!
            payload: dict[str, Any] = {
                "journal_date": clean_date,
                "reference_number": reference_number,
                "notes": desc,
                "line_items": [
                    {
                        "account_id": cogs_labor["account_id"],
                        "debit_or_credit": "debit",
                        "amount": amt,
                        "description": desc,
                        **debit_tags,
                    },
                    {
                        "account_id": contra_salary["account_id"],
                        "debit_or_credit": "credit",
                        "amount": amt,
                        "description": credit_desc,
                    },
                ],
            }
            resp = await pkg._post_zoho_with_order_tag_fallback(
                client, "/journals", payload, has_order_tags=bool(debit_tags)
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
                "error": _extract_zoho_error(resp, "Zoho Labor Journal error"),
            }
    except httpx.TimeoutException as exc:
        logger.warning("Zoho post_site_labor_journal_to_zoho timeout: %s", exc)
        return {
            "ok": False,
            "status_code": 504,
            "error_kind": "transient_5xx",
            "error": {"message": f"Zoho Journal request timed out: {exc}"},
        }
    except httpx.HTTPError as exc:
        logger.warning("Zoho post_site_labor_journal_to_zoho HTTP error: %s", exc)
        return {
            "ok": False,
            "status_code": 502,
            "error_kind": "transient_5xx",
            "error": {"message": f"Zoho Journal HTTP error: {exc}"},
        }
