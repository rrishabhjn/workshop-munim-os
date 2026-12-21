"""Zoho Books India Contra-Expense Journals for Site Labor COGS Attribution."""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
import re
import sys
from typing import Any

import httpx

from app.services import salary_month
from app.services.goal_primitives import IST, build_zoho_standard_order_tags, classify_external_error
from app.services.zoho.bridge import zoho_http_error_result
from app.services.zoho.inventory_ledger import _clean_zoho_text, _extract_zoho_error

logger = logging.getLogger(__name__)

CONTRA_SALARY_ACCOUNT_NAME = "Salaries Allocated to Projects"

_SALARY_CAT_RE = re.compile(
    r"\b(?:salary|salaries|wage|wages|payroll|staff\s+advance|employee\s+advance|"
    r"salary\s+advance|karigar\s+advance|labor|labour)\b",
    re.IGNORECASE,
)
_SALARY_DESC_RE = re.compile(
    r"\b(?:salary|salaries|wage|wages|payroll|advance|tankhwah|tankha|pagar|fnf|"
    r"dihadi|kharchi|bonus|karigar\s+advance|salary\s+advance|staff\s+advance)\b",
    re.IGNORECASE,
)
_NON_SALARY_RE = re.compile(
    r"\b(?:raw\s+materials?|plywood|laminates?|sunmica|hardware|freight|transport|"
    r"rent|electricity|loans?|petrol|diesel|fuel|tea|snacks|stationery|repairs?|"
    r"maintenance|gst|tax(?:es)?|purchases?|reimburs\w*)\b",
    re.IGNORECASE,
)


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
        async with pkg._zoho_http_client(timeout=12.0) as client:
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
        return zoho_http_error_result(exc, prefix="Zoho Journal HTTP error", default_status=502, as_dict_error=True)


def _norm_space(val: Any) -> str:
    return " ".join(str(val or "").strip().lower().split())


def _is_salary_advance_ledger_row(row: dict[str, Any]) -> bool:
    """Return True when an outgoing Zoho row looks like salary/karigar advance payout."""
    if str(row.get("direction") or "").lower() != "out":
        return False
    if float(row.get("amount_inr") or 0) <= 0:
        return False
    cat = f"{row.get('category_or_offset') or ''} {row.get('offset_account_name') or ''}".strip()
    desc = str(row.get("description") or "").strip()
    if cat and _NON_SALARY_RE.search(cat):
        return False
    if cat and _SALARY_CAT_RE.search(cat):
        if desc and _NON_SALARY_RE.search(desc) and not _SALARY_DESC_RE.search(desc):
            return False
        return True
    return bool(desc and _SALARY_DESC_RE.search(desc) and not _NON_SALARY_RE.search(desc))


def match_salary_advances_to_people(
    ledger_rows: list[dict[str, Any]],
    people: list[dict[str, Any]],
    *,
    month: str,
) -> dict[str, list[dict[str, Any]]]:
    """Deterministically assign month's outgoing salary/advance payouts (tag-first, date fallback)."""
    candidates: list[tuple[str, list[str]]] = []
    for p in people or []:
        if not p.get("is_active", True):
            continue
        if str(p.get("person_type") or "") == "contractor_mistri":
            continue
        pid = str(p.get("id") or "").strip()
        if not pid:
            continue
        tokens: list[str] = []
        seen_tok: set[str] = set()
        raw_vals = [
            p.get("full_name"),
            p.get("hindi_name"),
            *(p.get("aliases") or []),
            *(p.get("payout_aliases") or []),
        ]
        for rv in raw_vals:
            tok = _norm_space(rv)
            if tok and tok not in seen_tok:
                seen_tok.add(tok)
                tokens.append(tok)
        if tokens:
            candidates.append((pid, tokens))

    by_pid: dict[str, list[dict[str, Any]]] = {}
    for row in ledger_rows or []:
        dt = str(row.get("date") or "")
        if not _is_salary_advance_ledger_row(row):
            continue
        tag_blob = f"{row.get('description') or ''} {row.get('reference_number') or ''}".strip()
        tagged_ym = salary_month.parse_salary_month_tag(tag_blob, reference_date=dt)
        effective_ym = tagged_ym or (dt[:7] if len(dt) >= 7 else "")
        if effective_ym != month:
            continue
        party_norm = _norm_space(row.get("party_name"))
        desc_norm = _norm_space(row.get("description"))
        best_pid: str | None = None
        best_score = 0

        for pid, tokens in candidates:
            person_best = 0
            for tok in tokens:
                if party_norm and tok == party_norm:
                    person_best = max(person_best, 100 + len(tok))
                elif len(tok) >= 3:
                    pat = re.compile(rf"(?<!\w){re.escape(tok)}(?!\w)")
                    if party_norm and pat.search(party_norm):
                        person_best = max(person_best, 60 + len(tok))
                    elif desc_norm and pat.search(desc_norm):
                        person_best = max(person_best, 30 + len(tok))
            if person_best > best_score:
                best_score = person_best
                best_pid = pid

        if best_pid:
            by_pid.setdefault(best_pid, []).append(
                {
                    "id": str(row.get("id") or ""),
                    "date": dt,
                    "salary_month": effective_ym,
                    "month_source": "tagged" if tagged_ym else "date",
                    "amount_inr": round(float(row.get("amount_inr") or 0), 2),
                    "account_name": str(row.get("account_name") or ""),
                    "category_or_offset": str(row.get("category_or_offset") or ""),
                    "party_name": str(row.get("party_name") or ""),
                    "description": str(row.get("description") or ""),
                    "entry_type": str(row.get("entry_type") or "expense"),
                    "reference_number": str(row.get("reference_number") or ""),
                    "attachment_paths": list(row.get("attachment_paths") or []),
                }
            )

    for rows_list in by_pid.values():
        rows_list.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    return by_pid


async def fetch_monthly_salary_advances(
    sb: Any,
    people: list[dict[str, Any]],
    *,
    month: str,
) -> dict[str, Any]:
    """Fetch Zoho outgoing expense/vendor_payment entries around `month` and match salary advances."""
    pkg = _pkg()
    settings = pkg.get_settings()
    date_from, date_to = salary_month.salary_month_fetch_window(month)

    try:
        res_exp, res_vp = await asyncio.gather(
            pkg.query_ledger_passbook(
                sb,
                limit=500,
                entry_type="expense",
                date_from=date_from,
                date_to=date_to,
                include_pending=False,
            ),
            pkg.query_ledger_passbook(
                sb,
                limit=500,
                entry_type="vendor_payment",
                date_from=date_from,
                date_to=date_to,
                include_pending=False,
            ),
            return_exceptions=True,
        )
        merged: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str, str, float]] = set()
        errors: list[str] = []
        for res in (res_exp, res_vp):
            if isinstance(res, Exception):
                errors.append(str(res))
                continue
            for tx in (res or {}).get("transactions") or []:
                key = (
                    str(tx.get("entry_type") or ""),
                    str(tx.get("id") or ""),
                    str(tx.get("date") or ""),
                    round(float(tx.get("amount_inr") or 0), 2),
                )
                if key not in seen_keys:
                    seen_keys.add(key)
                    merged.append(tx)
        matched = match_salary_advances_to_people(merged, people, month=month)
        return {
            "by_person_id": matched,
            "zoho_enabled": bool(getattr(settings, "zoho_enabled", False)),
            "error": "; ".join(errors) if errors else None,
        }
    except Exception as exc:
        logger.warning("fetch_monthly_salary_advances failed for %s: %s", month, exc)
        return {
            "by_person_id": {},
            "zoho_enabled": bool(getattr(settings, "zoho_enabled", False)),
            "error": str(exc),
        }
