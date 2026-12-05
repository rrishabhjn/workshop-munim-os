"""Offline tests for Munim passbook pagination, search expansion, opening balances, and pending matches."""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.config import Settings
from app.main import app
from app.services import search_utils, zoho
from tests.conftest import FakeSupabase


def _zoho_settings() -> Settings:
    return Settings(
        _env_file=None,
        zoho_client_id="cid",
        zoho_client_secret="csec",
        zoho_refresh_token="rtok",
        zoho_org_id="org-1",
    )


def _seed_passbook_sb() -> FakeSupabase:
    return FakeSupabase(
        {
            "payment_accounts": [
                {
                    "id": "acc-rgb",
                    "code": "rgb",
                    "display_name": "RGB",
                    "aliases": ["rgb bank"],
                    "zoho_account_id": "za-rgb",
                    "is_active": True,
                },
                {
                    "id": "acc-galla",
                    "code": "cash_galla",
                    "display_name": "Cash Galla",
                    "aliases": ["cash", "galla"],
                    "zoho_account_id": "za-galla",
                    "is_active": True,
                },
                {
                    "id": "acc-axis",
                    "code": "axis",
                    "display_name": "Axis Bank",
                    "aliases": ["axis"],
                    "zoho_account_id": "za-axis",
                    "is_active": True,
                },
            ],
            "people": [
                {
                    "id": "p-shr",
                    "full_name": "Shreyansh",
                    "email": "shr@example.com",
                    "person_type": "operator",
                    "can_login_munim": True,
                    "is_active": True,
                },
                {
                    "id": "p-jeetu",
                    "full_name": "Jeetu",
                    "hindi_name": "जितेन्द्र जी",
                    "aliases": ["Jitender Jangid", "Jeetu Ji"],
                    "payout_aliases": [],
                    "is_active": True,
                },
                {
                    "id": "p-lalit",
                    "full_name": "Lalit Ji",
                    "hindi_name": "ललित जी",
                    "aliases": ["Lalit Ji Khati", "Lalit"],
                    "payout_aliases": [],
                    "is_active": True,
                },
                {
                    "id": "p-lala",
                    "full_name": "Lala Ji",
                    "hindi_name": "लाला जी",
                    "aliases": ["Lala Mistri"],
                    "payout_aliases": ["Ruksar Bano"],
                    "is_active": True,
                },
            ],
            "vendors": [],
            "customers": [],
            "agent_goals": [
                {
                    "id": "62d7af6b-0499-4cf3-8111-111111111111",
                    "status": "completed",
                    "goal_type": "financial_txn",
                    "summary_title": "Pandit Ji receipt",
                    "created_at": "2026-11-30T10:00:00+00:00",
                    "resolved_at": "2026-11-30T10:05:00+00:00",
                    "collected_slots": {
                        "operation_kind": "customer_receipt",
                        "party_name": "Pandit Ji",
                        "project_code": "PRJ-OCT-008",
                        "notes": "Final payment",
                        "amount_inr": 115125.0,
                        "payment_account_code": "rgb",
                    },
                    "steps": [],
                },
                {
                    "id": "8e741d6e-00d3-4652-94ab-d8893f3657aa",
                    "status": "awaiting_confirmation",
                    "goal_type": "financial_txn",
                    "summary_title": "Lalit Ji Salary Advance ₹15,000",
                    "pending_prompt": "Confirm ₹15,000 to Lalit Ji?",
                    "created_at": "2026-12-02T15:46:18+00:00",
                    "collected_slots": {
                        "operation_kind": "expense",
                        "party_name": "Lalit Ji",
                        "amount_inr": 15000.0,
                        "notes": "Salary advance",
                        "expense_category": "salary_wages",
                        "payment_account_id": "acc-axis",
                        "payment_account_code": "axis",
                    },
                    "steps": [],
                },
            ],
        }
    )


def test_search_utils_tokens_hindi_and_stopword_guard():
    sb = _seed_passbook_sb()
    records = search_utils.extract_alias_records(
        sb.store["people"], sb.store["vendors"], sb.store["customers"]
    )

    m_multi = search_utils.compile_search_matcher("jeetu salary", records)
    assert m_multi(["Jeetu", "Salaries and Employee Wages", "RGB"], 2000.0)
    assert not m_multi(["Jeetu", "Tea Expense", "RGB"], 200.0)

    m_amt = search_utils.compile_search_matcher("Lalit ₹15,000", records)
    assert m_amt(["Lalit Ji", "Salary advance"], 15000.0)
    assert not m_amt(["Lalit Ji", "Salary advance"], 5000.0)

    m_hindi = search_utils.compile_search_matcher("ललित", records)
    assert m_hindi(["Lalit Ji", "Salary advance"], 15000.0)

    m_ji = search_utils.compile_search_matcher("ji", records)
    assert not m_ji(["Jeetu", "Salaries and Employee Wages"], 2000.0)
    assert m_ji(["Lalit Ji", "Salary advance"], 15000.0)


@pytest.mark.asyncio
async def test_passbook_opening_balances_aliases_enrichment_and_journals():
    sb = _seed_passbook_sb()
    calls: list[tuple[str, dict]] = []

    async def fake_req(_client, method: str, path: str, *, params=None, **_kw):
        assert method == "GET"
        calls.append((path, dict(params or {})))
        if path == "/expenses":
            return httpx.Response(
                200,
                json={
                    "expenses": [
                        {
                            "expense_id": "ze-jeetu",
                            "date": "2026-12-04",
                            "created_time": "2026-12-04T20:00:00+0530",
                            "total": 2000.0,
                            "paid_through_account_name": "RGB",
                            "paid_through_account_id": "za-rgb",
                            "account_name": "Salaries and Employee Wages",
                            "vendor_name": "Jeetu",
                            "description": "[Shreyansh] Jeetu — Salary",
                            "reference_number": "MUNIM-JEETU-S0",
                        },
                        {
                            "expense_id": "ze-lala",
                            "date": "2026-12-03",
                            "created_time": "2026-12-03T12:00:00+0530",
                            "total": 5000.0,
                            "paid_through_account_name": "Cash Galla",
                            "paid_through_account_id": "za-galla",
                            "account_name": "Salaries and Employee Wages",
                            "vendor_name": "Lala Ji",
                            "description": "[Shreyansh] Lala Ji — Advance",
                            "reference_number": "MUNIM-LALA-S0",
                        },
                    ]
                },
            )
        if path == "/customerpayments":
            return httpx.Response(200, json={"customerpayments": []})
        if path == "/vendorpayments":
            return httpx.Response(200, json={"vendorpayments": []})
        if path == "/bills":
            return httpx.Response(200, json={"bills": []})
        if path == "/invoices":
            return httpx.Response(200, json={"invoices": []})
        if path == "/banktransactions":
            return httpx.Response(
                200,
                json={
                    "banktransactions": [
                        {
                            "transaction_id": "3564379000000185001",
                            "transaction_type": "opening_balance",
                            "transaction_type_formatted": "Opening Balance",
                            "debit_or_credit": "debit",
                            "date": "2026-11-23",
                            "amount": 42469.68,
                            "account_name": "RGB",
                            "account_id": "za-rgb",
                            "description": "",
                        },
                        {
                            "transaction_id": "3564379000000185001",
                            "transaction_type": "opening_balance",
                            "transaction_type_formatted": "Opening Balance",
                            "debit_or_credit": "debit",
                            "date": "2026-11-23",
                            "amount": 130000.0,
                            "account_name": "Cash Galla",
                            "account_id": "za-galla",
                            "description": "",
                        },
                        {
                            "transaction_id": "3564379000000185001",
                            "transaction_type": "opening_balance",
                            "transaction_type_formatted": "Opening Balance",
                            "debit_or_credit": "credit",
                            "date": "2026-11-23",
                            "amount": 1421360.0,
                            "account_name": "CCRGB",
                            "account_id": "za-ccrgb",
                            "description": "",
                        },
                        {
                            "transaction_id": "bt-pandit",
                            "transaction_type": "deposit",
                            "transaction_type_formatted": "Deposit",
                            "debit_or_credit": "debit",
                            "date": "2026-11-30",
                            "amount": 115125.0,
                            "account_name": "RGB",
                            "account_id": "za-rgb",
                            "offset_account_name": "Sales",
                            "payee": "",
                            "description": "",
                            "reference_number": "MUNIM-62D7AF6B04994CF3-S0",
                        },
                    ]
                },
            )
        if path == "/journals":
            return httpx.Response(
                200,
                json={
                    "journals": [
                        {
                            "journal_id": "j-1",
                            "journal_date": "2026-12-02",
                            "entry_number": "24",
                            "total": 3614.0,
                            "notes": "[Inventory] [PRJ-OCT-001] Flush Door for Abhijit Ji (Jaipur)",
                            "reference_number": "MUNIM-INV-1",
                            "status": "published",
                        }
                    ]
                },
            )
        raise AssertionError(f"Unexpected Zoho path: {path}")

    with (
        patch("app.services.zoho.get_settings", return_value=_zoho_settings()),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
    ):
        # 1. Default All does NOT call /journals and keeps opening balances as direction="opening"
        all_res = await zoho.query_ledger_passbook(sb, include_pending=True)
        assert all(p != "/journals" for p, _ in calls)
        opening_rows = [r for r in all_res["transactions"] if r["entry_type"] == "opening_balance"]
        assert len(opening_rows) == 3
        assert len({r["id"] for r in opening_rows}) == 3
        assert all(r["direction"] == "opening" for r in opening_rows)
        # Totals exclude opening balances (only Pandit +115125 and Jeetu/Lala -7000)
        assert all_res["total_in_inr"] == 115125.0
        assert all_res["total_out_inr"] == 7000.0
        assert len(all_res["pending_matches"]) == 1

        # 2. Opening balances excluded from Money In / Expense pills, included in account view
        exp_only = await zoho.query_ledger_passbook(sb, entry_type="expense")
        assert [r["id"] for r in exp_only["transactions"]] == ["ze-jeetu", "ze-lala"]
        rgb_only = await zoho.query_ledger_passbook(sb, account_query="RGB")
        assert any(r["entry_type"] == "opening_balance" and r["account_name"] == "RGB" for r in rgb_only["transactions"])

        # 3. Search "jiten" -> only Jeetu (no opening balances), "jeetu salary", "jeetu 2000", "Ruksar Bano"
        res_jiten = await zoho.query_ledger_passbook(sb, party_query="jiten")
        assert [r["id"] for r in res_jiten["transactions"]] == ["ze-jeetu"]
        res_multi = await zoho.query_ledger_passbook(sb, party_query="jeetu salary rgb ₹2,000")
        assert [r["id"] for r in res_multi["transactions"]] == ["ze-jeetu"]
        res_proxy = await zoho.query_ledger_passbook(sb, party_query="Ruksar Bano")
        assert [r["id"] for r in res_proxy["transactions"]] == ["ze-lala"]

        # 4. BankTransaction MUNIM-* enrichment restores Pandit Ji & PRJ-OCT-008
        res_pandit = await zoho.query_ledger_passbook(sb, party_query="Pandit PRJ-OCT-008")
        assert [r["id"] for r in res_pandit["transactions"]] == ["bt-pandit"]
        assert res_pandit["transactions"][0]["party_name"] == "Pandit Ji"

        # 5. Search "lalit" finds 0 Zoho rows and surfaces 1 pending_match via HTTP route
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            identifier="shr@example.com", auth_type="google", display_name="Shreyansh"
        )
        try:
            with patch("app.routers.domains.get_supabase_admin", return_value=sb):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    resp = await client.get("/api/munim/ledger?q=lalit")
                    assert resp.status_code == 200
                    body = resp.json()
                    assert body["transactions"] == []
                    assert body["total_in_inr"] == 0.0 and body["total_out_inr"] == 0.0
                    assert len(body["pending_matches"]) == 1
                    assert body["pending_matches"][0]["party_name"] == "Lalit Ji"
                    assert body["pending_matches"][0]["amount_inr"] == 15000.0
        finally:
            app.dependency_overrides.clear()

        # 6. Journals pill fetches /journals and keeps cash totals 0
        res_jrn = await zoho.query_ledger_passbook(sb, entry_type="journal", party_query="Abhijit 3614")
        assert any(p == "/journals" for p, _ in calls)
        assert [r["id"] for r in res_jrn["transactions"]] == ["j-1"]
        assert res_jrn["transactions"][0]["direction"] == "journal"
        assert res_jrn["total_in_inr"] == 0.0 and res_jrn["total_out_inr"] == 0.0


@pytest.mark.asyncio
async def test_passbook_pagination_date_filters_and_cache():
    sb = _seed_passbook_sb()
    exp_calls: list[dict] = []

    async def fake_req(_client, _method: str, path: str, *, params=None, **_kw):
        p = dict(params or {})
        if path == "/expenses":
            exp_calls.append(p)
            page = int(p.get("page") or 1)
            if page == 1:
                return httpx.Response(
                    200,
                    json={
                        "expenses": [
                            {"expense_id": "e1", "date": "2026-12-05", "total": 100.0, "vendor_name": "A"},
                            {"expense_id": "e2", "date": "2026-12-04", "total": 200.0, "vendor_name": "B"},
                        ],
                        "page_context": {"has_more_page": True},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "expenses": [
                        {"expense_id": "e3", "date": "2026-12-01", "total": 300.0, "vendor_name": "C"},
                    ],
                    "page_context": {"has_more_page": False},
                },
            )
        if path == "/banktransactions":
            return httpx.Response(200, json={"banktransactions": []})
        return httpx.Response(200, json={})

    with (
        patch("app.services.zoho.get_settings", return_value=_zoho_settings()),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
    ):
        res1 = await zoho.query_ledger_passbook(
            sb,
            entry_type="expense",
            date_from="2026-12-01",
            date_to="2026-12-31",
            limit=2,
            offset=0,
        )
        assert len(exp_calls) == 2
        assert exp_calls[0]["per_page"] == 200
        assert exp_calls[0]["date_start"] == "2026-12-01"
        assert exp_calls[0]["date_end"] == "2026-12-31"
        assert exp_calls[1]["page"] == 2
        assert res1["total_matched"] == 3
        assert res1["truncated"] is True
        assert res1["total_out_inr"] == 600.0
        assert [r["id"] for r in res1["transactions"]] == ["e1", "e2"]

        # Cache hit on page 2 offset
        res2 = await zoho.query_ledger_passbook(
            sb,
            entry_type="expense",
            date_from="2026-12-01",
            date_to="2026-12-31",
            limit=2,
            offset=2,
        )
        assert len(exp_calls) == 2
        assert res2["truncated"] is False
        assert [r["id"] for r in res2["transactions"]] == ["e3"]
        assert res2["total_out_inr"] == 600.0

        # force_refresh bypasses cache
        await zoho.query_ledger_passbook(
            sb,
            entry_type="expense",
            date_from="2026-12-01",
            date_to="2026-12-31",
            force_refresh=True,
        )
        assert len(exp_calls) == 4
