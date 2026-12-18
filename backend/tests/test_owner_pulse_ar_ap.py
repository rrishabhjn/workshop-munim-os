"""Offline tests for Owner Pulse Accounts Receivable & Accounts Payable summaries and endpoints."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.config import Settings
from app.main import app
from app.services import step_executors, zoho
from tests.conftest import FakeSupabase


def _zoho_settings() -> Settings:
    return Settings(
        _env_file=None,
        zoho_client_id="cid",
        zoho_client_secret="csec",
        zoho_refresh_token="rtok",
        zoho_org_id="org-ar-ap",
    )


def test_build_confirmed_receivables_summary_filters_stages_and_preserves_item_fallback():
    pnl_rows = [
        {
            "project_id": "prj-exec",
            "project_code": "PRJ-101",
            "customer_name": "Ambure Ji",
            "project_type": "customer",
            "status": "active",
            "pipeline_stage": "execution",
            "payment_stage": "partial_paid",
            "promised_delivery_date": "2026-12-01",
            "quoted_total": 500000,
            "total_revenue": 200000,
            "balance_pending": 300000,
            "order_total_source": "quoted",
            "effective_order_total": 500000,
        },
        {
            "project_id": "prj-done",
            "project_code": "PRJ-102",
            "customer_name": "Sharma Ji",
            "project_type": "customer",
            "status": "completed",
            "pipeline_stage": "completed",
            "payment_stage": "advance_in",
            "promised_delivery_date": "2026-12-20",
            "quoted_total": 0,
            "items_total_inr": 75000,
            "effective_order_total": 75000,
            "order_total_source": "items_sum",
            "priced_items_count": 2,
            "total_items_count": 3,
            "is_items_pricing_partial": True,
            "total_revenue": 25000,
            "balance_pending": 50000,
        },
        {
            "project_id": "prj-sizing",
            "project_code": "PRJ-103",
            "customer_name": "Ambure Ji",
            "project_type": "customer",
            "status": "active",
            "pipeline_stage": "site_sizing_boq",
            "payment_stage": "advance_pending",
            "promised_delivery_date": None,
            "quoted_total": 120000,
            "total_revenue": 0,
            "balance_pending": 120000,
        },
        {
            "project_id": "prj-hold",
            "project_code": "PRJ-104",
            "customer_name": "Mehta Ji",
            "project_type": "customer",
            "status": "on_hold",
            "pipeline_stage": "on_hold",
            "payment_stage": "advance_in",
            "quoted_total": 80000,
            "total_revenue": 30000,
            "balance_pending": 50000,
        },
        # Excluded cases: pre-advance pipeline stages, zero balance, lost, non-customer
        {
            "project_id": "prj-quoted",
            "project_code": "PRJ-105",
            "customer_name": "Quoted Lead",
            "project_type": "customer",
            "status": "active",
            "pipeline_stage": "quoted_awaiting_advance",
            "quoted_total": 90000,
            "balance_pending": 90000,
        },
        {
            "project_id": "prj-lead",
            "project_code": "PRJ-106",
            "customer_name": "Fresh Lead",
            "project_type": "customer",
            "status": "active",
            "pipeline_stage": "lead",
            "quoted_total": 45000,
            "balance_pending": 45000,
        },
        {
            "project_id": "prj-paid",
            "project_code": "PRJ-107",
            "customer_name": "Fully Paid",
            "project_type": "customer",
            "status": "completed",
            "pipeline_stage": "completed",
            "quoted_total": 60000,
            "total_revenue": 60000,
            "balance_pending": 0,
        },
        {
            "project_id": "prj-lost",
            "project_code": "PRJ-108",
            "customer_name": "Lost Order",
            "project_type": "customer",
            "status": "lost",
            "pipeline_stage": "execution",
            "quoted_total": 70000,
            "balance_pending": 70000,
        },
        {
            "project_id": "prj-stock",
            "project_code": "GEN-STOCK",
            "customer_name": "Workshop Stock",
            "project_type": "general_stock",
            "status": "active",
            "pipeline_stage": "execution",
            "quoted_total": 10000,
            "balance_pending": 10000,
        },
    ]
    customers = [
        {"id": "c-1", "full_name": "Ambure Ji", "area_landmark": "Jaipur", "aliases": ["Ambure"]},
        {"id": "c-2", "full_name": "Sharma Ji", "area_landmark": "Beawar", "aliases": []},
    ]

    summary = step_executors.build_confirmed_receivables_summary(
        pnl_rows, customers_rows=customers, today=date(2026, 12, 5)
    )
    assert summary["total_receivable_inr"] == 520000.0
    assert summary["order_count"] == 4
    assert summary["customer_count"] == 3  # Ambure Ji (2 orders), Sharma Ji, Mehta Ji
    assert summary["overdue_count"] == 1

    codes = [it["project_code"] for it in summary["items"]]
    assert codes == ["PRJ-101", "PRJ-103", "PRJ-104", "PRJ-102"]

    first = summary["items"][0]
    assert first["area_landmark"] == "Jaipur"
    assert first["aliases"] == ["Ambure"]
    assert first["is_delivery_overdue"] is True
    assert first["days_past_delivery"] == 4

    sharma = summary["items"][3]
    assert sharma["order_total_source"] == "items_sum"
    assert sharma["effective_order_total"] == 75000.0
    assert sharma["is_items_pricing_partial"] is True
    assert sharma["is_delivery_overdue"] is False


@pytest.mark.asyncio
async def test_fetch_open_bills_grouping_cache_and_invalidation():
    # Offline when zoho_enabled=False performs zero HTTP traffic
    off = await zoho.fetch_zoho_open_bills()
    assert off == {
        "zoho_enabled": False,
        "raw_bills": [],
        "has_more_zoho": False,
        "fetched_at": None,
        "error": None,
    }

    bill_gets = [0]

    async def fake_req(_client, method: str, path: str, *, params=None, json_body=None):
        if method == "GET" and path == "/bills":
            bill_gets[0] += 1
            page = (params or {}).get("page", 1)
            if page == 1:
                return httpx.Response(
                    200,
                    json={
                        "bills": [
                            {
                                "bill_id": "b-1",
                                "bill_number": "INV-101",
                                "vendor_id": "zv-rp",
                                "vendor_name": "R P Wood",
                                "status": "open",
                                "date": "2026-11-10",
                                "due_date": "2026-11-25",
                                "total": 60000,
                                "balance": 60000,
                                "notes": "18mm HDHMR",
                            },
                            {
                                "bill_id": "b-2",
                                "bill_number": "INV-102",
                                "vendor_id": "zv-rp",
                                "vendor_name": "R P Wood",
                                "status": "partially_paid",
                                "date": "2026-11-28",
                                "due_date": "2026-12-15",
                                "total": 50000,
                                "balance": 20000,
                            },
                            {
                                "bill_id": "b-paid",
                                "bill_number": "INV-099",
                                "vendor_id": "zv-rp",
                                "vendor_name": "R P Wood",
                                "status": "paid",
                                "date": "2026-11-01",
                                "total": 30000,
                                "balance": 0,
                            },
                        ],
                        "page_context": {"has_more_page": True},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "bills": [
                        {
                            "bill_id": "b-3",
                            "bill_number": "CH-55",
                            "vendor_id": "zv-manish",
                            "vendor_name": "Manish Cushioning",
                            "status": "overdue",
                            "date": "2026-11-15",
                            "due_date": "2026-12-01",
                            "total": 18500,
                            "balance": 18500,
                        },
                        {
                            "bill_id": "b-draft",
                            "bill_number": "DR-1",
                            "vendor_id": "zv-manish",
                            "vendor_name": "Manish Cushioning",
                            "status": "draft",
                            "date": "2026-12-04",
                            "total": 4000,
                            "balance": 4000,
                        },
                        {
                            "bill_id": "b-void",
                            "bill_number": "VD-1",
                            "vendor_id": "zv-manish",
                            "vendor_name": "Manish Cushioning",
                            "status": "void",
                            "date": "2026-12-04",
                            "total": 2000,
                            "balance": 2000,
                        },
                    ],
                    "page_context": {"has_more_page": False},
                },
            )
        raise AssertionError(f"Unexpected {method} {path}")

    vendors_rows = [
        {
            "id": "v-rp",
            "canonical_name": "R P Wood",
            "vendor_kind": "supplier",
            "specialty": "Plywood",
            "aliases": ["RP Wood"],
            "zoho_contact_id": "zv-rp",
        },
        {
            "id": "v-manish",
            "canonical_name": "Manish Cushioning",
            "vendor_kind": "contractor",
            "specialty": "Upholstery",
            "aliases": [],
            "zoho_contact_id": "zv-manish",
        },
    ]

    with (
        patch("app.services.zoho.get_settings", return_value=_zoho_settings()),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
    ):
        raw1 = await zoho.fetch_zoho_open_bills()
        assert bill_gets[0] == 2
        assert [b["bill_id"] for b in raw1["raw_bills"]] == ["b-1", "b-2", "b-3"]

        # Cache hit avoids duplicate Zoho fetches
        raw2 = await zoho.fetch_zoho_open_bills()
        assert bill_gets[0] == 2
        assert len(raw2["raw_bills"]) == 3

        # Ledger invalidation clears open payables cache
        zoho.invalidate_zoho_ledger_cache()
        await zoho.fetch_zoho_open_bills()
        assert bill_gets[0] == 4

    summary = zoho.build_open_payables_summary(
        raw1, vendors_rows=vendors_rows, today=date(2026, 12, 5)
    )
    assert summary["total_payable_inr"] == 98500.0
    assert summary["open_bill_count"] == 3
    assert summary["vendor_count"] == 2
    assert summary["overdue_bill_count"] == 2  # b-1 (due 2026-11-25) and b-3 (due 2026-12-01)
    assert summary["overdue_total_inr"] == 78500.0

    assert summary["vendors"][0]["vendor_name"] == "R P Wood"
    assert summary["vendors"][0]["total_payable_inr"] == 80000.0
    assert summary["vendors"][0]["open_bill_count"] == 2
    assert summary["vendors"][0]["bills"][0]["bill_number"] == "INV-101"
    assert summary["vendors"][0]["bills"][0]["status"] == "overdue"
    assert summary["vendors"][0]["bills"][0]["days_overdue"] == 10
    assert summary["vendors"][0]["bills"][1]["status"] == "partially_paid"
    assert summary["vendors"][0]["bills"][1]["paid_inr"] == 30000.0

    assert summary["vendors"][1]["vendor_name"] == "Manish Cushioning"
    assert summary["vendors"][1]["vendor_kind"] == "contractor"

    # Verify _zoho_request POST /bills and POST /vendorpayments clear _OPEN_PAYABLES_CACHE
    zoho._OPEN_PAYABLES_CACHE[("org-ar-ap", 1)] = (9999999999.0, {"raw_bills": []})
    async with httpx.AsyncClient(timeout=5.0) as client:
        with (
            patch("app.services.zoho.get_settings", return_value=_zoho_settings()),
            patch("app.services.zoho._get_access_token", AsyncMock(return_value="tok")),
            patch.object(
                httpx.AsyncClient,
                "request",
                AsyncMock(return_value=httpx.Response(200, json={"bill": {"bill_id": "b-new"}})),
            ),
        ):
            await zoho._zoho_request(client, "POST", "/bills", json_body={"vendor_id": "zv-rp"})
    assert zoho._OPEN_PAYABLES_CACHE == {}

    zoho._OPEN_PAYABLES_CACHE[("org-ar-ap", 1)] = (9999999999.0, {"raw_bills": []})
    async with httpx.AsyncClient(timeout=5.0) as client:
        with (
            patch("app.services.zoho.get_settings", return_value=_zoho_settings()),
            patch("app.services.zoho._get_access_token", AsyncMock(return_value="tok")),
            patch.object(
                httpx.AsyncClient,
                "request",
                AsyncMock(return_value=httpx.Response(200, json={"vendorpayment": {"payment_id": "vp-1"}})),
            ),
        ):
            await zoho._zoho_request(client, "POST", "/vendorpayments", json_body={"vendor_id": "zv-rp"})
    assert zoho._OPEN_PAYABLES_CACHE == {}


@pytest.mark.asyncio
async def test_munim_overview_ar_ap_error_resilience_and_sync_invalidation():
    sb = FakeSupabase(
        {
            "payment_accounts": [
                {
                    "id": "acc-axis",
                    "code": "axis",
                    "display_name": "Axis Bank",
                    "account_kind": "bank",
                    "zoho_account_id": "za-axis",
                    "cached_balance_inr": 250000.0,
                    "balance_synced_at": "2026-12-05T10:00:00+00:00",
                    "is_active": True,
                    "sort_order": 1,
                }
            ],
            "v_project_pnl": [
                {
                    "project_id": "prj-1",
                    "project_code": "PRJ-41",
                    "customer_name": "Ambure Ji",
                    "project_type": "customer",
                    "status": "active",
                    "pipeline_stage": "execution",
                    "payment_stage": "advance_in",
                    "promised_delivery_date": "2026-12-20",
                    "quoted_total": 500000.0,
                    "total_revenue": 150000.0,
                    "balance_pending": 350000.0,
                    "order_total_source": "quoted",
                    "effective_order_total": 500000.0,
                },
                {
                    "project_id": "prj-lead",
                    "project_code": "PRJ-42",
                    "customer_name": "Unconfirmed Lead",
                    "project_type": "customer",
                    "status": "active",
                    "pipeline_stage": "lead",
                    "payment_stage": "advance_pending",
                    "quoted_total": 100000.0,
                    "total_revenue": 0.0,
                    "balance_pending": 100000.0,
                    "order_total_source": "quoted",
                    "effective_order_total": 100000.0,
                },
            ],
            "customers": [{"id": "c-1", "full_name": "Ambure Ji", "area_landmark": "Jaipur", "is_active": True}],
            "vendors": [{"id": "v-1", "canonical_name": "R P Wood", "vendor_kind": "supplier", "zoho_contact_id": "zv-1", "is_active": True}],
            "people": [{"id": "p-shr", "full_name": "Shreyansh", "email": "shr@test.com", "person_type": "operator", "can_login_munim": True, "is_active": True}],
            "v_needs_info_queue": [],
            "projects": [],
        }
    )

    bill_amount = [42000.0]
    fail_bills = [False]

    async def fake_req(_client, method: str, path: str, **_kw):
        if method == "GET" and path == "/bankaccounts":
            return httpx.Response(
                200,
                json={"bankaccounts": [{"account_id": "za-axis", "account_name": "Axis Bank", "balance": 250000.0, "is_active": True}]},
            )
        if method == "GET" and path == "/bills":
            if fail_bills[0]:
                return httpx.Response(500, text="Zoho unavailable")
            return httpx.Response(
                200,
                json={
                    "bills": [
                        {
                            "bill_id": "b-1",
                            "bill_number": "RP-01",
                            "vendor_id": "zv-1",
                            "vendor_name": "R P Wood",
                            "status": "open",
                            "date": "2026-12-01",
                            "due_date": "2026-12-15",
                            "total": bill_amount[0],
                            "balance": bill_amount[0],
                        }
                    ],
                    "page_context": {"has_more_page": False},
                },
            )
        if method == "GET" and path in (
            "/invoices",
            "/expenses",
            "/journals",
            "/banktransactions",
            "/customerpayments",
        ):
            key = path.lstrip("/")
            return httpx.Response(200, json={key: [], "page_context": {"has_more_page": False}})
        raise AssertionError(f"Unexpected {method} {path}")

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="shr@test.com", auth_type="google", display_name="Shreyansh"
    )
    try:
        with (
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
            patch("app.services.zoho.get_settings", return_value=_zoho_settings()),
            patch("app.services.zoho._zoho_request", side_effect=fake_req),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                r1 = await client.get("/api/munim/overview")
                assert r1.status_code == 200
                data1 = r1.json()
                assert data1["accounts_receivable"]["total_receivable_inr"] == 350000.0
                assert data1["accounts_receivable"]["order_count"] == 1
                assert data1["accounts_payable"]["total_payable_inr"] == 42000.0
                assert data1["accounts_payable"]["open_bill_count"] == 1

                # Mutate remote Zoho bill and verify /munim/sync-zoho invalidates payables cache
                bill_amount[0] = 25000.0
                sync_res = await client.post("/api/munim/sync-zoho")
                assert sync_res.status_code == 200

                r2 = await client.get("/api/munim/overview")
                assert r2.status_code == 200
                assert r2.json()["accounts_payable"]["total_payable_inr"] == 25000.0

                # Simulate Zoho 500 error: overview still succeeds with non-fatal error & AR intact
                zoho.invalidate_zoho_ledger_cache()
                fail_bills[0] = True
                r3 = await client.get("/api/munim/overview")
                assert r3.status_code == 200
                data3 = r3.json()
                assert data3["accounts_receivable"]["total_receivable_inr"] == 350000.0
                assert data3["accounts_payable"]["error"] == "Zoho /bills HTTP 500"
                assert data3["accounts_payable"]["bills"] == []

                # Errors are not cached; next call recovers when Zoho returns 200
                fail_bills[0] = False
                r4 = await client.get("/api/munim/overview")
                assert r4.status_code == 200
                assert r4.json()["accounts_payable"]["error"] is None
                assert r4.json()["accounts_payable"]["total_payable_inr"] == 25000.0
    finally:
        app.dependency_overrides.pop(get_current_user, None)
