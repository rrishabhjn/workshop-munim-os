"""Zoho Books passbook fetch, pagination, bank-txn enrichment, and search filtering."""

from __future__ import annotations

import asyncio
import logging
import re
import sys
import time
from typing import Any

import httpx

from app.services import media_links
from app.services.parallel_reads import run_parallel
from app.services.search_utils import compile_search_matcher, extract_alias_records
from app.services.zoho.contacts import NON_PAYEE_WORDS

logger = logging.getLogger(__name__)
_MUNIM_REF_RE = re.compile(r"^MUNIM-([0-9A-Fa-f]{16})-S\d+$")


def _pkg() -> Any:
    return sys.modules[__package__]


def _extract_party_from_desc(desc: str) -> str:
    clean = re.sub(r"^(?:\[[^\]]+\]\s*)+", "", (desc or "").strip()).strip()
    if "—" in clean:
        cand = clean.split("—", 1)[0].strip(" :-")
        if cand and len(cand) <= 45 and cand.lower() not in NON_PAYEE_WORDS:
            return cand
    return ""


async def _fetch_zoho_endpoint_paginated(
    client: httpx.AsyncClient,
    ep_path: str,
    resp_key: str,
    per_page: int,
    *,
    date_from: str = "",
    date_to: str = "",
    max_pages: int = 10,
) -> tuple[list[dict[str, Any]], bool, bool]:
    """Fetch Zoho list endpoint pages; returns (rows, hit_cap, ok)."""
    pkg = _pkg()
    rows: list[dict[str, Any]] = []
    capped_pages = max(1, int(max_pages or 1))
    base_params: dict[str, Any] = {"per_page": per_page}
    if date_from:
        base_params["date_start"] = date_from
    if date_to:
        base_params["date_end"] = date_to

    for page in range(1, capped_pages + 1):
        params = base_params if page == 1 else {**base_params, "page": page}
        resp = await pkg._zoho_request(client, "GET", ep_path, params=params)
        if not getattr(resp, "is_success", False):
            return rows, False, False
        data = resp.json()
        rows.extend(data.get(resp_key) or [])
        has_more = bool((data.get("page_context") or {}).get("has_more_page"))
        if not has_more:
            return rows, False, True
    return rows, True, True


def _load_local_passbook_context_sync(
    sb: Any,
    *,
    include_pending: bool,
    include_completed_goals: bool = True,
) -> dict[str, Any]:
    """Load accounts, directory aliases, and optional goal snapshots via parallel PostgREST reads."""
    if sb is None:
        return {
            "accounts": [],
            "people": [],
            "vendors": [],
            "customers": [],
            "completed_goals": [],
            "open_goals": [],
            "inv_movements": [],
        }

    def _safe(fn: Any) -> list[dict[str, Any]]:
        try:
            return fn() or []
        except Exception as exc:
            logger.debug("Passbook local read skipped: %s", exc)
            return []

    tasks: dict[str, Any] = {
        "accounts": lambda: _safe(
            lambda: sb.table("payment_accounts")
            .select("id,code,display_name,aliases,zoho_account_id,is_active")
            .eq("is_active", True)
            .execute()
            .data
        ),
        "people": lambda: _safe(
            lambda: sb.table("people")
            .select("full_name,hindi_name,aliases,payout_aliases")
            .execute()
            .data
        ),
        "vendors": lambda: _safe(
            lambda: sb.table("vendors").select("canonical_name,aliases").execute().data
        ),
        "customers": lambda: _safe(
            lambda: sb.table("customers").select("full_name,aliases").execute().data
        ),
    }
    if include_completed_goals:
        tasks["completed_goals"] = lambda: _safe(
            lambda: sb.table("agent_goals")
            .select("id,goal_type,status,summary_title,collected_slots,steps,created_at,resolved_at")
            .in_("status", ["completed", "undone"])
            .in_("goal_type", list(media_links.ATTACHMENT_GOAL_TYPES))
            .order("created_at", desc=True)
            .limit(1000)
            .execute()
            .data
        )
        tasks["inv_movements"] = lambda: _safe(
            lambda: sb.table("inventory_movements")
            .select("batch_id,zoho_txn_type,zoho_txn_id,zoho_reference_number,is_undone,metadata,created_at")
            .neq("is_undone", True)
            .order("created_at", desc=True)
            .limit(1000)
            .execute()
            .data
        )
    if include_pending:
        tasks["open_goals"] = lambda: _safe(
            lambda: sb.table("agent_goals")
            .select("id,goal_type,status,summary_title,pending_prompt,collected_slots,created_at")
            .in_("status", ["needs_info", "awaiting_confirmation"])
            .in_("goal_type", ["financial_txn", "float_transfer", "supplier_bill"])
            .order("created_at", desc=True)
            .limit(200)
            .execute()
            .data
        )

    res = run_parallel(tasks)
    res.setdefault("completed_goals", [])
    res.setdefault("inv_movements", [])
    res.setdefault("open_goals", [])
    return res


def _build_banktxn_enriched_desc(slots: dict[str, Any], summary_title: str) -> tuple[str, str]:
    party = str(slots.get("party_name") or slots.get("full_name") or "").strip()
    notes = str(slots.get("notes") or summary_title or "").strip()
    p_code = str(slots.get("project_code") or "").strip()
    prefix = f"[{p_code}] " if p_code and p_code.lower() not in notes.lower() else ""
    if party and notes and party.lower() not in notes.lower():
        body = f"{party} — {notes}"
    else:
        body = notes or party
    return party, f"{prefix}{body}".strip()


def _goal_to_ledger_row(
    g: dict[str, Any],
    local_acc_names: dict[str, str],
    *,
    is_pending: bool = False,
) -> dict[str, Any] | None:
    slots = g.get("collected_slots") or {}
    steps = g.get("steps") or []
    raw_op = str(slots.get("operation_kind") or (steps[0].get("operation") if steps else "") or "").strip()
    op = raw_op or ("supplier_draft_bill" if g.get("goal_type") == "supplier_bill" else "")
    if not is_pending:
        op = op or "expense"
        if op not in (
            "customer_receipt",
            "customer_payment",
            "vendor_payment",
            "expense",
            "float_transfer",
            "supplier_draft_bill",
            "customer_draft_invoice",
        ):
            return None

    mapped_type = (
        "bill"
        if op == "supplier_draft_bill"
        else ("invoice" if op == "customer_draft_invoice" else op)
    )
    direction = (
        "in"
        if op in ("customer_receipt", "customer_payment")
        else (
            "transfer"
            if op == "float_transfer"
            else (
                mapped_type
                if mapped_type in ("bill", "invoice")
                else ("out" if mapped_type in ("expense", "vendor_payment") else "pending")
            )
        )
    )
    acc_label = (
        local_acc_names.get(str(slots.get("payment_account_id") or ""))
        or local_acc_names.get(str(slots.get("payment_account_code") or "").lower())
        or str(slots.get("payment_account_code") or "")
    )
    party = str(slots.get("party_name") or slots.get("full_name") or "").strip()
    offset_label = (
        local_acc_names.get(str(slots.get("to_payment_account_id") or ""))
        or local_acc_names.get(str(slots.get("to_payment_account_code") or "").lower())
        or str(slots.get("to_payment_account_code") or "")
        if op == "float_transfer"
        else ""
    )
    cat_fallback = mapped_type.replace("_", " ").title() if mapped_type else "Pending Entry"
    row = {
        "id": str(g.get("id") or ""),
        "date": str(slots.get("txn_date") or str(g.get("resolved_at") or g.get("created_at") or "")[:10]),
        "created_time": str(g.get("created_at") or ""),
        "entry_type": mapped_type,
        "direction": direction,
        "amount_inr": round(float(slots.get("amount_inr") or 0), 2),
        "account_name": "" if mapped_type in ("bill", "invoice") else acc_label,
        "_account_id": "",
        "category_or_offset": str(slots.get("expense_category") or cat_fallback),
        "party_name": party,
        "customer_name": party if mapped_type in ("customer_receipt", "customer_payment", "invoice") else "",
        "description": str(slots.get("notes") or g.get("summary_title") or ""),
        "doc_number": str(slots.get("invoice_no") or ""),
        "offset_account_name": offset_label,
        "reference_number": str((steps[0].get("result") or {}).get("reference_number") if steps else ""),
        "status": str(g.get("status") or ("draft" if mapped_type in ("bill", "invoice") else "completed")),
        "attachment_paths": media_links.normalize_gcs_paths(slots.get("uploaded_gcs_paths")),
    }
    if is_pending:
        row["goal_id"] = row["id"]
        row["summary_title"] = str(g.get("summary_title") or "")
        row["pending_prompt"] = str(g.get("pending_prompt") or "")
        row["project_code"] = str(slots.get("project_code") or "")
    return row


async def query_ledger_passbook(
    sb: Any,
    *,
    limit: int = 80,
    offset: int = 0,
    account_query: str = "",
    party_query: str = "",
    entry_type: str = "",
    date_from: str = "",
    date_to: str = "",
    force_refresh: bool = False,
    max_pages: int = 10,
    include_pending: bool = False,
) -> dict[str, Any]:
    """Fetch, paginate, enrich, and search Zoho passbook entries plus optional pending Needs Info items."""
    pkg = _pkg()
    settings = pkg.get_settings()
    clamped_limit = max(1, min(int(limit or 80), 500))
    safe_offset = max(0, int(offset or 0))
    clamped_max_pages = max(1, min(int(max_pages or 10), 20))
    df = (date_from or "").strip()
    dt_to = (date_to or "").strip()

    et_map = {
        "all": "",
        "receipt": "customer_receipt",
        "receipts": "customer_receipt",
        "sales": "customer_receipt",
        "expenses": "expense",
        "payments": "vendor_payment",
        "transfer": "float_transfer",
        "transfers": "float_transfer",
        "bills": "bill",
        "invoices": "invoice",
        "journal": "journal",
        "journals": "journal",
        "opening": "opening_balance",
        "opening_balance": "opening_balance",
    }
    et_clean = et_map.get(entry_type.strip().lower(), entry_type.strip().lower())

    wanted_by_type = {
        "": ("expenses", "customerpayments", "vendorpayments", "banktransactions", "bills", "invoices"),
        "expense": ("expenses", "banktransactions"),
        "customer_receipt": ("customerpayments", "banktransactions"),
        "vendor_payment": ("vendorpayments",),
        "float_transfer": ("banktransactions",),
        "bill": ("bills",),
        "invoice": ("invoices",),
        "journal": ("journals",),
        "opening_balance": ("banktransactions",),
    }
    wanted_eps = wanted_by_type.get(et_clean, wanted_by_type[""])

    ctx = await asyncio.to_thread(
        _load_local_passbook_context_sync,
        sb,
        include_pending=bool(include_pending and et_clean not in ("journal", "opening_balance")),
        include_completed_goals=True,
    )

    aq = account_query.strip().lower()
    account_needles: set[str] = {aq} if aq else set()
    account_zoho_ids: set[str] = set()
    local_acc_names: dict[str, str] = {}
    for la in ctx["accounts"]:
        if la.get("code"):
            local_acc_names[str(la["code"]).lower()] = str(la.get("display_name") or la["code"])
        if la.get("id"):
            local_acc_names[str(la["id"])] = str(la.get("display_name") or "")
        if aq:
            tokens = [
                str(la.get("code") or ""),
                str(la.get("display_name") or ""),
                str(la.get("zoho_account_id") or ""),
                *(str(a) for a in (la.get("aliases") or [])),
            ]
            if any(aq == t.strip().lower() or aq in t.strip().lower() for t in tokens if t.strip()):
                if la.get("display_name"):
                    account_needles.add(str(la["display_name"]).strip().lower())
                if la.get("code"):
                    account_needles.add(str(la["code"]).strip().lower().replace("_", " "))
                if la.get("zoho_account_id"):
                    account_zoho_ids.add(str(la["zoho_account_id"]))

    pq = party_query.strip()
    alias_records = extract_alias_records(ctx["people"], ctx["vendors"], ctx["customers"]) if pq else []
    party_matcher = compile_search_matcher(pq, alias_records) if pq else None

    completed_only = [g for g in ctx["completed_goals"] if g.get("status") == "completed"]
    att_index = media_links.build_goal_attachment_index(ctx["completed_goals"])
    media_links.merge_movement_attachments_into_index(att_index, ctx.get("inv_movements") or [])

    goals_by_hex16: dict[str, dict[str, Any]] = {}
    for g in completed_only:
        gid = str(g.get("id") or "")
        if gid:
            goals_by_hex16[gid.replace("-", "")[:16].upper()] = g

    raw_rows: list[dict[str, Any]] = []
    any_hit_cap = False
    any_partial_error = False

    if settings.zoho_enabled:
        ep_specs = {
            "expenses": ("/expenses", "expenses", 200),
            "customerpayments": ("/customerpayments", "customerpayments", 200),
            "vendorpayments": ("/vendorpayments", "vendorpayments", 200),
            "banktransactions": ("/banktransactions", "banktransactions", 200),
            "bills": ("/bills", "bills", 200),
            "invoices": ("/invoices", "invoices", 200),
            "journals": ("/journals", "journals", 200),
        }
        org_id = str(getattr(settings, "zoho_org_id", "") or "")
        req_id = id(pkg._zoho_request)
        now_mono = time.monotonic()
        ep_data: dict[str, list[dict[str, Any]]] = {}
        missing_eps: list[str] = []
        for ep in wanted_eps:
            ck = (org_id, ep, df, dt_to, clamped_max_pages, req_id)
            cached = None if force_refresh else pkg._LEDGER_ENDPOINT_CACHE.get(ck)
            if cached and now_mono < cached[0]:
                ep_data[ep] = cached[1]
                if len(cached) > 2 and cached[2]:
                    any_hit_cap = True
            else:
                missing_eps.append(ep)

        try:
            if missing_eps:
                async with pkg._zoho_http_client(timeout=15.0) as client:
                    resps = await asyncio.gather(
                        *(
                            _fetch_zoho_endpoint_paginated(
                                client,
                                ep_specs[ep][0],
                                ep_specs[ep][1],
                                ep_specs[ep][2],
                                date_from=df,
                                date_to=dt_to,
                                max_pages=clamped_max_pages,
                            )
                            for ep in missing_eps
                        ),
                        return_exceptions=True,
                    )
                cache_exp = time.monotonic() + 120.0
                for ep, res in zip(missing_eps, resps):
                    if not isinstance(res, Exception):
                        rows_ep, hit_cap, ep_ok = res
                        ep_data[ep] = rows_ep
                        if hit_cap:
                            any_hit_cap = True
                        if ep_ok:
                            pkg._LEDGER_ENDPOINT_CACHE[(org_id, ep, df, dt_to, clamped_max_pages, req_id)] = (
                                cache_exp,
                                rows_ep,
                                hit_cap,
                            )
                        else:
                            any_partial_error = True
                    else:
                        any_partial_error = True
                        ep_data[ep] = []

            seen_ids: set[str] = set()
            seen_transfers: set[tuple[str, float]] = set()

            for x in ep_data.get("expenses", []):
                eid = str(x.get("expense_id") or "")
                if eid:
                    seen_ids.add(eid)
                exp_ref = str(x.get("reference_number") or "")
                raw_rows.append(
                    {
                        "id": eid,
                        "date": str(x.get("date") or ""),
                        "created_time": str(x.get("created_time") or ""),
                        "entry_type": "expense",
                        "direction": "out",
                        "amount_inr": round(float(x.get("total") or x.get("bcy_total") or 0), 2),
                        "account_name": str(x.get("paid_through_account_name") or ""),
                        "_account_id": str(x.get("paid_through_account_id") or ""),
                        "category_or_offset": str(x.get("account_name") or "Expense"),
                        "party_name": str(x.get("vendor_name") or "").strip()
                        or _extract_party_from_desc(str(x.get("description") or "")),
                        "customer_name": str(x.get("customer_name") or "").strip(),
                        "description": str(x.get("description") or ""),
                        "reference_number": exp_ref,
                        "status": str(x.get("status") or ""),
                        "attachment_paths": media_links.resolve_attachments_for_zoho_doc(
                            att_index, zoho_id=eid, zoho_type="expense", reference_number=exp_ref
                        ),
                    }
                )

            for x in ep_data.get("customerpayments", []):
                pid = str(x.get("payment_id") or "")
                if pid:
                    seen_ids.add(pid)
                cname = str(x.get("customer_name") or "").strip()
                cp_ref = str(x.get("reference_number") or x.get("payment_number") or "")
                raw_rows.append(
                    {
                        "id": pid,
                        "date": str(x.get("date") or ""),
                        "created_time": str(x.get("created_time") or ""),
                        "entry_type": "customer_receipt",
                        "direction": "in",
                        "amount_inr": round(float(x.get("amount") or x.get("bcy_amount") or 0), 2),
                        "account_name": str(x.get("account_name") or x.get("deposit_to_account_name") or ""),
                        "_account_id": str(x.get("account_id") or x.get("deposit_to_account_id") or ""),
                        "category_or_offset": "Customer Payment",
                        "party_name": cname,
                        "customer_name": cname,
                        "description": str(x.get("description") or ""),
                        "reference_number": cp_ref,
                        "status": str(x.get("status") or "paid"),
                        "attachment_paths": media_links.resolve_attachments_for_zoho_doc(
                            att_index, zoho_id=pid, zoho_type="customer_receipt", reference_number=cp_ref
                        ),
                    }
                )

            for x in ep_data.get("vendorpayments", []):
                vpid = str(x.get("payment_id") or "")
                if vpid:
                    seen_ids.add(vpid)
                vp_ref = str(x.get("reference_number") or x.get("payment_number") or "")
                raw_rows.append(
                    {
                        "id": vpid,
                        "date": str(x.get("date") or ""),
                        "created_time": str(x.get("created_time") or ""),
                        "entry_type": "vendor_payment",
                        "direction": "out",
                        "amount_inr": round(float(x.get("amount") or x.get("bcy_amount") or 0), 2),
                        "account_name": str(x.get("paid_through_account_name") or ""),
                        "_account_id": str(x.get("paid_through_account_id") or ""),
                        "category_or_offset": "Vendor Payment / Advance",
                        "party_name": str(x.get("vendor_name") or "").strip(),
                        "customer_name": "",
                        "description": str(x.get("description") or ""),
                        "reference_number": vp_ref,
                        "status": str(x.get("status") or "paid"),
                        "attachment_paths": media_links.resolve_attachments_for_zoho_doc(
                            att_index, zoho_id=vpid, zoho_type="vendor_payment", reference_number=vp_ref
                        ),
                    }
                )

            for x in ep_data.get("banktransactions", []):
                tid = str(x.get("transaction_id") or "")
                if not tid or tid in seen_ids:
                    continue
                ttype = str(x.get("transaction_type") or "").lower()
                amt = round(float(x.get("amount") or 0), 2)
                ref = str(x.get("reference_number") or "")
                dt = str(x.get("date") or "")
                acc_name = str(x.get("account_name") or "")
                acc_id = str(x.get("account_id") or "")
                offset_name = str(x.get("offset_account_name") or "").strip()
                desc_raw = str(x.get("description") or "")
                party_resolved = str(x.get("payee") or "").strip() or _extract_party_from_desc(desc_raw)

                row_id = tid
                if ttype == "opening_balance":
                    acc_slug = re.sub(r"[^a-z0-9]+", "_", (acc_id or acc_name or "acc").lower()).strip("_") or "acc"
                    row_id = f"{tid}:{acc_slug}"
                    mapped_type, direction = "opening_balance", "opening"
                    cat = str(x.get("transaction_type_formatted") or "Opening Balance")
                    cust_name = ""
                elif "transfer" in ttype:
                    xfer_key = (ref or dt, amt)
                    if xfer_key in seen_transfers:
                        continue
                    seen_transfers.add(xfer_key)
                    mapped_type, direction = "float_transfer", "transfer"
                    cat = f"Transfer -> {offset_name}".strip(" ->") or "Float Transfer"
                    cust_name = ""
                elif ttype in ("vendor_payment", "vendor_advance", "vendor_payment_refund") or str(
                    x.get("transaction_type_formatted") or ""
                ).strip().lower() in ("vendor payment", "vendor advance"):
                    mapped_type, direction = "vendor_payment", "out"
                    cat = str(x.get("transaction_type_formatted") or offset_name or "Vendor Payment")
                    cust_name = ""
                elif ttype in ("customer_payment", "customer_advance") or str(
                    x.get("transaction_type_formatted") or ""
                ).strip().lower() in ("customer payment", "customer advance"):
                    mapped_type, direction = "customer_receipt", "in"
                    cat = offset_name or str(x.get("transaction_type_formatted") or "Customer Payment")
                    cust_name = party_resolved
                else:
                    is_out = str(x.get("debit_or_credit") or "").lower() == "credit"
                    mapped_type = "expense" if is_out else "customer_receipt"
                    direction = "out" if is_out else "in"
                    cat = (
                        offset_name or str(x.get("transaction_type_formatted") or "Sales")
                        if not is_out
                        else str(x.get("transaction_type_formatted") or offset_name or "Bank Entry")
                    )
                    cust_name = "" if is_out else party_resolved

                if ref and (not desc_raw.strip() or not party_resolved):
                    m_ref = _MUNIM_REF_RE.match(ref.strip())
                    if m_ref:
                        g = goals_by_hex16.get(m_ref.group(1).upper())
                        if g:
                            g_party, g_desc = _build_banktxn_enriched_desc(
                                g.get("collected_slots") or {}, str(g.get("summary_title") or "")
                            )
                            if not party_resolved and g_party:
                                party_resolved = g_party
                                if mapped_type == "customer_receipt" and not cust_name:
                                    cust_name = g_party
                            if not desc_raw.strip() and g_desc:
                                desc_raw = g_desc

                raw_rows.append(
                    {
                        "id": row_id,
                        "date": dt,
                        "created_time": str(x.get("created_time") or ""),
                        "entry_type": mapped_type,
                        "direction": direction,
                        "amount_inr": amt,
                        "account_name": acc_name,
                        "_account_id": acc_id,
                        "category_or_offset": cat,
                        "party_name": party_resolved,
                        "customer_name": cust_name,
                        "description": desc_raw,
                        "offset_account_name": offset_name,
                        "reference_number": ref,
                        "status": str(x.get("status") or ""),
                        "attachment_paths": media_links.resolve_attachments_for_zoho_doc(
                            att_index, zoho_id=tid, zoho_type=mapped_type, reference_number=ref
                        ),
                    }
                )

            for x in ep_data.get("bills", []):
                bid = str(x.get("bill_id") or "")
                b_ref = str(x.get("reference_number") or x.get("bill_number") or "")
                raw_rows.append(
                    {
                        "id": bid,
                        "date": str(x.get("date") or ""),
                        "created_time": str(x.get("created_time") or ""),
                        "entry_type": "bill",
                        "direction": "bill",
                        "amount_inr": round(float(x.get("total") or x.get("bcy_total") or 0), 2),
                        "account_name": "",
                        "_account_id": "",
                        "category_or_offset": f"Supplier Bill ({x.get('status') or 'draft'})",
                        "party_name": str(x.get("vendor_name") or "").strip(),
                        "customer_name": "",
                        "description": f"Bill #{x.get('bill_number') or ''} {x.get('notes') or ''}".strip(),
                        "doc_number": str(x.get("bill_number") or ""),
                        "reference_number": b_ref,
                        "status": str(x.get("status") or "draft"),
                        "attachment_paths": media_links.resolve_attachments_for_zoho_doc(
                            att_index, zoho_id=bid, zoho_type="bill", reference_number=b_ref
                        ),
                    }
                )

            for x in ep_data.get("invoices", []):
                iid = str(x.get("invoice_id") or "")
                cname = str(x.get("customer_name") or "").strip()
                inv_ref = str(x.get("reference_number") or x.get("invoice_number") or "")
                raw_rows.append(
                    {
                        "id": iid,
                        "date": str(x.get("date") or ""),
                        "created_time": str(x.get("created_time") or ""),
                        "entry_type": "invoice",
                        "direction": "invoice",
                        "amount_inr": round(float(x.get("total") or x.get("bcy_total") or 0), 2),
                        "account_name": "",
                        "_account_id": "",
                        "category_or_offset": f"Customer Invoice ({x.get('status') or 'draft'})",
                        "party_name": cname,
                        "customer_name": cname,
                        "description": f"Inv #{x.get('invoice_number') or ''} {x.get('notes') or ''}".strip(),
                        "doc_number": str(x.get("invoice_number") or ""),
                        "reference_number": inv_ref,
                        "status": str(x.get("status") or "draft"),
                        "attachment_paths": media_links.resolve_attachments_for_zoho_doc(
                            att_index, zoho_id=iid, zoho_type="invoice", reference_number=inv_ref
                        ),
                    }
                )

            for x in ep_data.get("journals", []):
                jid = str(x.get("journal_id") or "")
                entry_no = str(x.get("entry_number") or "").strip()
                notes = str(x.get("notes") or "").strip()
                ref = str(x.get("reference_number") or entry_no or "").strip()
                raw_rows.append(
                    {
                        "id": jid,
                        "date": str(x.get("journal_date") or x.get("date") or ""),
                        "created_time": str(x.get("created_time") or x.get("last_modified_time") or ""),
                        "entry_type": "journal",
                        "direction": "journal",
                        "amount_inr": round(float(x.get("total") or x.get("bcy_total") or 0), 2),
                        "account_name": "",
                        "_account_id": "",
                        "category_or_offset": f"Journal #{entry_no}" if entry_no else "Journal Entry",
                        "party_name": _extract_party_from_desc(notes)
                        or (f"Journal #{entry_no}" if entry_no else "Workshop Journal"),
                        "customer_name": "",
                        "description": notes,
                        "doc_number": entry_no,
                        "reference_number": ref,
                        "status": str(x.get("status") or "published"),
                        "attachment_paths": media_links.resolve_attachments_for_zoho_doc(
                            att_index, zoho_id=jid, zoho_type="journal", reference_number=ref
                        ),
                    }
                )
        except httpx.HTTPError as exc:
            logger.warning("query_ledger_passbook Zoho fetch failed: %s", exc)
            return {
                "transactions": [],
                "total_matched": 0,
                "offset": safe_offset,
                "limit": clamped_limit,
                "truncated": False,
                "has_more_zoho": False,
                "total_in_inr": 0.0,
                "total_out_inr": 0.0,
                "pending_matches": [],
                "partial_zoho_error": True,
                "zoho_enabled": settings.zoho_enabled,
            }
    elif sb is not None:
        for g in completed_only:
            row = _goal_to_ledger_row(g, local_acc_names, is_pending=False)
            if row is not None:
                raw_rows.append(row)

    filtered: list[dict[str, Any]] = []
    for r in raw_rows:
        if et_clean and r["entry_type"] != et_clean:
            continue
        if account_needles or account_zoho_ids:
            if r["entry_type"] in ("bill", "invoice", "journal") and et_clean not in ("bill", "invoice", "journal"):
                continue
            acc_hay = r["account_name"].lower()
            if r["entry_type"] == "float_transfer":
                acc_hay = f"{acc_hay} {r['category_or_offset'].lower()}"
            if not (any(n in acc_hay for n in account_needles) or (r.get("_account_id") in account_zoho_ids)):
                continue
        if party_matcher is not None:
            if not party_matcher(
                [
                    r["party_name"],
                    r["customer_name"],
                    r["description"],
                    r["reference_number"],
                    r["category_or_offset"],
                    r["account_name"],
                    r["date"],
                    r.get("doc_number", ""),
                ],
                r["amount_inr"],
            ):
                continue
        if df and r["date"] and r["date"] < df:
            continue
        if dt_to and r["date"] and r["date"] > dt_to:
            continue
        r.pop("_account_id", None)
        filtered.append(r)

    filtered.sort(key=lambda r: (r["date"], r["created_time"], r["id"]), reverse=True)
    total_in_inr = round(
        sum(float(r.get("amount_inr") or 0) for r in filtered if r.get("direction") == "in"),
        2,
    )
    total_out_inr = round(
        sum(float(r.get("amount_inr") or 0) for r in filtered if r.get("direction") == "out"),
        2,
    )
    page_rows = filtered[safe_offset : safe_offset + clamped_limit]
    if sb is not None and page_rows:
        try:
            from app.services.step_executors.site_pnl_queries import annotate_passbook_rows_with_site_badges

            await asyncio.to_thread(annotate_passbook_rows_with_site_badges, sb, page_rows)
        except Exception as exc:
            logger.debug("Passbook site badge annotation skipped: %s", exc)

    pending_matches: list[dict[str, Any]] = []
    if include_pending and et_clean not in ("journal", "opening_balance"):
        for g in ctx["open_goals"]:
            prow = _goal_to_ledger_row(g, local_acc_names, is_pending=True)
            if prow is None:
                continue
            p_type = prow["entry_type"]
            if et_clean:
                if p_type and p_type != et_clean:
                    continue
                if not p_type and not pq:
                    continue
            if account_needles:
                p_acc = prow["account_name"].lower()
                if p_acc and not any(n in p_acc for n in account_needles):
                    continue
                if not p_acc and not pq:
                    continue
            if df and prow["date"] and prow["date"] < df:
                continue
            if dt_to and prow["date"] and prow["date"] > dt_to:
                continue
            if party_matcher is not None:
                amt_val = float(prow["amount_inr"] or 0)
                if not party_matcher(
                    [
                        prow["party_name"],
                        prow["description"],
                        prow.get("summary_title", ""),
                        prow["account_name"],
                        prow["date"],
                        prow["category_or_offset"],
                        prow.get("doc_number", ""),
                        prow.get("project_code", ""),
                        prow.get("pending_prompt", ""),
                    ],
                    amt_val if amt_val > 0 else None,
                ):
                    continue
            prow.pop("_account_id", None)
            pending_matches.append(prow)

    return {
        "transactions": page_rows,
        "total_matched": len(filtered),
        "offset": safe_offset,
        "limit": clamped_limit,
        "truncated": (safe_offset + len(page_rows)) < len(filtered),
        "has_more_zoho": any_hit_cap,
        "total_in_inr": total_in_inr,
        "total_out_inr": total_out_inr,
        "pending_matches": pending_matches,
        "partial_zoho_error": any_partial_error,
        "zoho_enabled": settings.zoho_enabled,
    }


async def list_recent_ledger_transactions(
    sb: Any,
    *,
    limit: int = 50,
    account_query: str = "",
    party_query: str = "",
    entry_type: str = "",
    date_from: str = "",
    date_to: str = "",
    force_refresh: bool = False,
) -> list[dict[str, Any]]:
    """Backward-compatible list wrapper returning matching Zoho passbook rows."""
    res = await query_ledger_passbook(
        sb,
        limit=limit,
        offset=0,
        account_query=account_query,
        party_query=party_query,
        entry_type=entry_type,
        date_from=date_from,
        date_to=date_to,
        force_refresh=force_refresh,
        max_pages=10 if (party_query.strip() or date_from.strip() or date_to.strip()) else 1,
        include_pending=False,
    )
    return res["transactions"]
