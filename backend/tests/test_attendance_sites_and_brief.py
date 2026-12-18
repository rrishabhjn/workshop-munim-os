"""Offline tests for attendance site linking, custom-site relink, Zoho paid cache sync, redaction, & briefs."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import logging
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.config import Settings, get_settings
from app.logging_config import CloudRunJsonFormatter, configure_logging, redact_sensitive_tokens
from app.main import app
from app.services import agent_tools, zoho
from app.services.zoho import ledger as zoho_ledger
from tests.conftest import FakeSupabase, seed_phase2_sb


def _attendance_sb() -> FakeSupabase:
    sb = seed_phase2_sb()
    sb.store["customers"] = [
        {
            "id": "c-amb",
            "full_name": "Abhijit Ji",
            "area_landmark": "Jaipur",
            "phone": "9829000011",
            "aliases": ["Ambura", "Ambure Ji"],
            "is_active": True,
        },
        {
            "id": "c-jumbo",
            "full_name": "Jumbo Cafe",
            "area_landmark": "Ajmer Road",
            "phone": "9829000022",
            "aliases": [],
            "is_active": True,
        },
    ]
    sb.store["projects"] = [
        {
            "id": "prj-amb",
            "project_code": "PRJ-OCT-001",
            "project_type": "customer",
            "customer_id": "c-amb",
            "customer_name": "Abhijit Ji",
            "site_area_landmark": "Jaipur",
            "status": "active",
            "updated_at": "2026-12-10T10:00:00Z",
        }
    ]
    sb.store["people"] = [
        {
            "id": "p-shr",
            "full_name": "Shreyansh",
            "email": "shr@workshop.test",
            "person_type": "operator",
            "can_login_prod": True,
            "can_login_munim": True,
            "can_login_attendance": True,
            "track_attendance": False,
            "is_active": True,
        },
        {
            "id": "p-ops",
            "full_name": "Ansh",
            "email": "ops@workshop.test",
            "person_type": "operator",
            "can_login_prod": True,
            "can_login_munim": False,
            "can_login_attendance": True,
            "track_attendance": False,
            "is_active": True,
        },
        {
            "id": "p-prakash",
            "full_name": "Prakash Ji",
            "hindi_name": "प्रकाश जी",
            "person_type": "salaried_karigar",
            "monthly_salary_inr": 24000.0,
            "track_attendance": True,
            "is_active": True,
        },
        {
            "id": "p-ram",
            "full_name": "Ram Kumar",
            "person_type": "salaried_karigar",
            "monthly_salary_inr": 18000.0,
            "track_attendance": True,
            "is_active": True,
        },
    ]
    sb.store["worker_attendance"] = []
    sb.store["attendance_month_locks"] = []
    sb.store["labor_allocations"] = []
    return sb


@pytest.mark.asyncio
async def test_attendance_site_options_cust_promotion_factory_norm_and_dup_split():
    """Verify alias + cust:<id> site_options, once-per-batch cust promotion, Factory normalization, & dup split 400."""
    sb = _attendance_sb()
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="ops@workshop.test", auth_type="supabase", display_name="Ansh"
    )
    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                r = await client.get("/api/attendance/month?month=2026-12")
                assert r.status_code == 200
                opts = r.json()["site_options"]
                assert all(set(o.keys()) == {"id", "label"} for o in opts)
                amb_opt = next(o for o in opts if o["id"] == "prj-amb")
                assert "Ambura" in amb_opt["label"]
                cust_opt = next(o for o in opts if o["id"] == "cust:c-jumbo")
                assert "[New Site]" in cust_opt["label"]

                # Duplicate split legs must return HTTP 400
                bad_dup = await client.put(
                    "/api/attendance/cell",
                    json={
                        "person_id": "p-prakash",
                        "work_date": "2026-12-10",
                        "status": "present",
                        "start_time_local": "09:00",
                        "end_time_local": "18:00",
                        "location_splits": [
                            {"site_location": "Factory", "hours": 4.0},
                            {"site_location": "factory", "hours": 4.0},
                        ],
                    },
                )
                assert bad_dup.status_code == 400

                # Single "Factory" normalizes cleanly to "factory"
                ok_fac = await client.put(
                    "/api/attendance/cell",
                    json={
                        "person_id": "p-prakash",
                        "work_date": "2026-12-11",
                        "status": "present",
                        "start_time_local": "09:00",
                        "end_time_local": "18:00",
                        "site_location": "Factory",
                    },
                )
                assert ok_fac.status_code == 200
                assert ok_fac.json()["row"]["site_location"] == "factory"

                # Mark Today with 2 workers picking cust:c-jumbo creates ONE project & returns fresh site_options
                mt = await client.post(
                    "/api/attendance/mark-today",
                    json={
                        "work_date": "2026-12-12",
                        "entries": [
                            {
                                "person_id": "p-prakash",
                                "status": "present",
                                "start_time_local": "09:00",
                                "end_time_local": "18:00",
                                "site_project_id": "cust:c-jumbo",
                                "site_location": "Jumbo Cafe [New Site]",
                            },
                            {
                                "person_id": "p-ram",
                                "status": "present",
                                "start_time_local": "09:00",
                                "end_time_local": "18:00",
                                "site_project_id": "cust:c-jumbo",
                                "site_location": "Jumbo Cafe [New Site]",
                            },
                        ],
                    },
                )
                assert mt.status_code == 200
                mt_body = mt.json()
                assert "site_options" in mt_body
                jumbo_projects = [p for p in sb.store["projects"] if p.get("customer_id") == "c-jumbo"]
                assert len(jumbo_projects) == 1
                assert jumbo_projects[0]["pipeline_stage"] == "execution"
                pid_new = jumbo_projects[0]["id"]
                dec12_rows = [w for w in sb.store["worker_attendance"] if w["work_date"] == "2026-12-12"]
                assert {w["site_project_id"] for w in dec12_rows} == {pid_new}
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_munim_relink_custom_site_top_splits_attributed_lock_and_rbac():
    """Verify /munim/site-labor unlinked summary & relink-custom-site across top-level, splits, locks, & RBAC."""
    sb = _attendance_sb()
    sb.store["worker_attendance"] = [
        {
            "id": "wa-1",
            "person_id": "p-prakash",
            "work_date": "2026-12-02",
            "attendance_status": "present",
            "worked_minutes": 480,
            "extra_minutes": 0,
            "site_project_id": None,
            "site_location": "Jumbo cafe",
            "location_splits": [],
            "attributed_allocation_id": None,
        },
        {
            "id": "wa-2",
            "person_id": "p-ram",
            "work_date": "2026-12-03",
            "attendance_status": "present",
            "worked_minutes": 480,
            "extra_minutes": 0,
            "site_project_id": None,
            "site_location": "split",
            "location_splits": [
                {"site_project_id": None, "site_location": "factory", "hours": 4.0},
                {"site_project_id": None, "site_location": "Jumbo cafe", "hours": 4.0},
            ],
            "attributed_allocation_id": None,
        },
        {
            "id": "wa-attr",
            "person_id": "p-prakash",
            "work_date": "2026-12-04",
            "attendance_status": "present",
            "worked_minutes": 480,
            "extra_minutes": 0,
            "site_project_id": None,
            "site_location": "Jumbo cafe",
            "location_splits": [],
            "attributed_allocation_id": "alloc-99",
        },
    ]

    try:
        with (
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
            patch(
                "app.services.zoho.fetch_monthly_salary_advances",
                AsyncMock(return_value={"zoho_enabled": False, "by_person_id": {}, "error": None}),
            ),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                # Non-Munim blocked
                app.dependency_overrides[get_current_user] = lambda: CurrentUser(
                    identifier="ops@workshop.test", auth_type="supabase", display_name="Ansh"
                )
                deny = await client.post(
                    "/api/munim/site-labor/relink-custom-site",
                    json={"raw_label": "Jumbo cafe", "new_site_name": "Jumbo Cafe", "month": "2026-12"},
                )
                assert deny.status_code == 403

                # Munim overview lists unlinked_custom_sites (excluding attributed wa-attr)
                app.dependency_overrides[get_current_user] = lambda: CurrentUser(
                    identifier="shr@workshop.test", auth_type="supabase", display_name="Shreyansh"
                )
                ov = await client.get("/api/munim/site-labor?month=2026-12")
                assert ov.status_code == 200
                unlinked = ov.json()["unlinked_custom_sites"]
                assert len(unlinked) == 1
                assert unlinked[0]["raw_label"] == "Jumbo cafe"
                assert unlinked[0]["row_count"] == 2
                assert unlinked[0]["hours"] == 12.0

                # Month lock returns 409
                sb.store["attendance_month_locks"].append({"id": "lk-1", "attendance_month": "2026-12"})
                locked_resp = await client.post(
                    "/api/munim/site-labor/relink-custom-site",
                    json={"raw_label": "Jumbo cafe", "new_site_name": "Jumbo Cafe", "month": "2026-12"},
                )
                assert locked_resp.status_code == 409

                # Unlock & relink creating project for existing customer Jumbo Cafe
                sb.store["attendance_month_locks"].clear()
                ok_relink = await client.post(
                    "/api/munim/site-labor/relink-custom-site",
                    json={"raw_label": "Jumbo cafe", "new_site_name": "Jumbo Cafe", "month": "2026-12"},
                )
                assert ok_relink.status_code == 200
                body = ok_relink.json()
                assert body["updated_count"] == 2
                assert body["skipped_attributed_count"] == 1
                assert body["created_new_site"] is True
                new_pid = body["project_id"]

                by_id = {w["id"]: w for w in sb.store["worker_attendance"]}
                assert by_id["wa-1"]["site_project_id"] == new_pid
                assert by_id["wa-2"]["location_splits"][1]["site_project_id"] == new_pid
                assert by_id["wa-attr"]["site_project_id"] is None  # untouched!
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_sync_project_financial_caches_reconciles_paid_preserving_opening():
    """Verify paid_cache_inr reconciles Zoho receipts while preserving metadata.opening_paid_inr and skipping on partial failure."""
    sb = FakeSupabase(
        {
            "projects": [
                {
                    "id": "prj-oct-1",
                    "project_code": "PRJ-OCT-001",
                    "cf_project_code": "PRJ-OCT-001",
                    "zoho_tag_option_id": "opt-oct",
                    "paid_cache_inr": 600000.0,
                    "quoted_total": 1000000.0,
                    "payment_stage": "advance_in",
                    "metadata": {"opening_paid_inr": 600000.0},
                    "status": "active",
                }
            ]
        }
    )

    async def fake_req(client, method, path, *, params=None, json_body=None):
        if path in ("/invoices", "/bills", "/expenses", "/journals"):
            return httpx.Response(200, json={path.lstrip("/"): [], "page_context": {"has_more_page": False}})
        if path == "/banktransactions":
            return httpx.Response(
                200,
                json={
                    "banktransactions": [
                        {
                            "transaction_id": "bt-dep-1",
                            "transaction_type": "deposit",
                            "status": "categorized",
                            "amount": 100000.0,
                            "description": "",  # forces hydration via /banktransactions/bt-dep-1
                        }
                    ],
                    "page_context": {"has_more_page": False},
                },
            )
        if path == "/banktransactions/bt-dep-1":
            return httpx.Response(
                200,
                json={"banktransaction": {"transaction_id": "bt-dep-1", "description": "[Munim] PRJ-OCT-001 Receipt"}},
            )
        if path == "/customerpayments":
            return httpx.Response(
                200,
                json={
                    "customerpayments": [
                        {"payment_id": "cp-1", "status": "paid", "amount": 50000.0, "reference_number": "PRJ-OCT-001"}
                    ],
                    "page_context": {"has_more_page": False},
                },
            )
        raise AssertionError(f"Unexpected call: {method} {path}")

    settings = Settings(zoho_client_id="c", zoho_client_secret="s", zoho_refresh_token="r", zoho_org_id="o")
    with (
        patch("app.services.zoho.get_settings", return_value=settings),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
    ):
        res = await zoho.sync_project_financial_caches(sb, force=True)
    assert res["synced"] == 1
    assert sb.store["projects"][0]["paid_cache_inr"] == 750000.0
    assert sb.store["projects"][0]["metadata"]["opening_paid_inr"] == 600000.0

    # Partial Zoho failure (/banktransactions 500) must NOT wipe paid_cache_inr
    async def fake_partial_fail(client, method, path, *, params=None, json_body=None):
        if path == "/banktransactions":
            return httpx.Response(500, json={"message": "Server error"})
        if path in ("/invoices", "/bills", "/expenses", "/journals", "/customerpayments"):
            return httpx.Response(200, json={path.lstrip("/"): [], "page_context": {"has_more_page": False}})
        raise AssertionError(f"Unexpected {path}")

    with (
        patch("app.services.zoho.get_settings", return_value=settings),
        patch("app.services.zoho._zoho_request", side_effect=fake_partial_fail),
    ):
        await zoho.sync_project_financial_caches(sb, force=True)
    assert sb.store["projects"][0]["paid_cache_inr"] == 750000.0


@pytest.mark.asyncio
async def test_logging_redaction_and_zoho_unsupported_tag_and_reporting_tag_caches(monkeypatch):
    """Verify bot token redaction + httpx silencing + unsupported order-tag cache + empty reporting-tag cache."""
    sample = "HTTP Request: POST https://api.telegram.org/bot123456:AAFakeSecretToken_99/sendMessage"
    assert redact_sensitive_tokens(sample) == "HTTP Request: POST https://api.telegram.org/bot<REDACTED>/sendMessage"
    rec = logging.LogRecord("httpx", logging.INFO, __file__, 1, sample, (), None)
    assert "AAFakeSecretToken_99" not in CloudRunJsonFormatter().format(rec)

    import sys as _sys

    root_logger = logging.getLogger()
    saved_handlers = list(root_logger.handlers)
    saved_level = root_logger.level
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    fake_mods = {k: v for k, v in _sys.modules.items() if k != "pytest"}
    try:
        with patch("app.logging_config.sys.modules", fake_mods):
            configure_logging(app_env="production")
        assert logging.getLogger("httpx").level == logging.WARNING
        assert logging.getLogger("httpcore").level == logging.WARNING
    finally:
        root_logger.handlers = saved_handlers
        root_logger.setLevel(saved_level)

    # Order-tag 400 cache skips tag payload upfront on subsequent POST
    tag_calls: list[dict] = []

    async def fake_tag_req(client, method, path, *, params=None, json_body=None):
        tag_calls.append(dict(json_body or {}))
        if len(tag_calls) == 1:
            return httpx.Response(400, json={"message": "Reporting tags are not configured for this custom field."})
        return httpx.Response(200, json={"expense": {"expense_id": f"e-{len(tag_calls)}"}})

    settings = Settings(zoho_client_id="c", zoho_client_secret="s", zoho_refresh_token="r", zoho_org_id="org-tag")
    with (
        patch("app.services.zoho.get_settings", return_value=settings),
        patch("app.services.zoho._zoho_request", side_effect=fake_tag_req),
    ):
        async with httpx.AsyncClient() as hc:
            r1 = await zoho_ledger._post_zoho_with_order_tag_fallback(
                hc, "/expenses", {"amount": 100, "tags": [{"tag_id": "t1"}]}, has_order_tags=True
            )
            r2 = await zoho_ledger._post_zoho_with_order_tag_fallback(
                hc, "/expenses", {"amount": 200, "tags": [{"tag_id": "t1"}]}, has_order_tags=True
            )
    assert r1.is_success and r2.is_success
    assert len(tag_calls) == 3  # 1st failed -> retried stripped -> 2nd call sent stripped upfront!
    assert "tags" in tag_calls[0] and "tags" not in tag_calls[1] and "tags" not in tag_calls[2]

    # Empty /reportingtags cached for 30m
    rt_gets = [0]
    sb = _attendance_sb()
    sb.store["projects"].append(
        {"id": "prj-2", "project_code": "PRJ-OCT-002", "project_type": "customer", "customer_id": "c-amb", "customer_name": "Abhijit Ji"}
    )

    async def fake_bridge_req(client, method, path, *, params=None, json_body=None):
        if method == "GET" and path == "/contacts":
            return httpx.Response(200, json={"contacts": [{"contact_id": "zc-amb", "contact_name": "Abhijit Ji"}]})
        if method == "GET" and path == "/reportingtags":
            rt_gets[0] += 1
            return httpx.Response(200, json={"reporting_tags": []})
        raise AssertionError(f"Unexpected {method} {path}")

    with (
        patch("app.services.zoho.get_settings", return_value=settings),
        patch("app.services.zoho._zoho_request", side_effect=fake_bridge_req),
    ):
        await zoho.ensure_project_zoho_bridge(sb, "prj-amb")
        await zoho.ensure_project_zoho_bridge(sb, "prj-2")
    assert rt_gets[0] == 1


@pytest.mark.asyncio
async def test_query_workshop_pulse_party_hisab_account_ap_ar_and_munim_gate():
    """Verify party_hisab & account_balances AP/AR enrichments succeed for Munim and block non-Munim scopes."""
    import json as _json

    sb = _attendance_sb()
    today_ist = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
    sb.store["payment_accounts"] = [
        {"id": "a1", "code": "rgb", "display_name": "RGB", "account_kind": "bank", "cached_balance_inr": 150000.0, "is_active": True, "sort_order": 1}
    ]
    sb.store["vendors"] = [
        {"id": "v-jp", "canonical_name": "JP Minerals", "aliases": [], "zoho_contact_id": "zv-jp", "is_active": True}
    ]
    sb.store["worker_attendance"] = [
        {
            "id": "wa-p1",
            "person_id": "p-prakash",
            "work_date": today_ist,
            "attendance_status": "present",
            "worked_minutes": 600,
            "extra_minutes": 120,
        }
    ]
    sb.store["v_project_pnl"] = [
        {
            "project_id": "prj-amb",
            "project_code": "PRJ-OCT-001",
            "customer_name": "Abhijit Ji",
            "project_type": "customer",
            "status": "active",
            "order_total_source": "quoted",
            "effective_order_total": 500000.0,
            "balance_pending": 320000.0,
        }
    ]

    with (
        patch("app.services.zoho.ensure_fresh_owner_pulse", AsyncMock(return_value=None)),
        patch(
            "app.services.zoho.fetch_zoho_open_bills",
            AsyncMock(
                return_value={
                    "zoho_enabled": True,
                    "raw_bills": [
                        {
                            "bill_id": "b1",
                            "bill_number": "JP-1",
                            "vendor_id": "zv-jp",
                            "vendor_name": "JP Minerals",
                            "date": "2026-12-01",
                            "due_date": "2026-12-05",
                            "status": "overdue",
                            "total": 61950.0,
                            "balance": 61950.0,
                        }
                    ],
                }
            ),
        ),
        patch(
            "app.services.zoho.fetch_monthly_salary_advances",
            AsyncMock(return_value={"zoho_enabled": True, "by_person_id": {"p-prakash": [{"amount_inr": 2000.0, "date": today_ist}]}}),
        ),
        patch(
            "app.services.zoho.list_recent_ledger_transactions",
            AsyncMock(return_value=[{"id": "tx-1", "date": today_ist, "party_name": "Prakash Ji", "amount_inr": 2000.0}]),
        ),
    ):
        denied_ab = _json.loads(
            await agent_tools.execute_read_tool(sb, "query_workshop_pulse", {"topic": "account_balances"}, domain_scope="production")
        )
        assert "Munim-only" in denied_ab["error"]
        denied_ph = _json.loads(
            await agent_tools.execute_read_tool(sb, "query_workshop_pulse", {"topic": "party_hisab", "filter_query": "Prakash"}, domain_scope="production")
        )
        assert "Munim-only" in denied_ph["error"]

        ab = _json.loads(
            await agent_tools.execute_read_tool(sb, "query_workshop_pulse", {"topic": "account_balances"}, domain_scope="munim")
        )
        assert ab["total_open_ap_inr"] == 61950.0
        assert ab["open_bill_count"] == 1
        assert ab["total_active_ar_inr"] == 320000.0
        assert ab["active_ar_order_count"] == 1

        ph_worker = _json.loads(
            await agent_tools.execute_read_tool(sb, "query_workshop_pulse", {"topic": "party_hisab", "filter_query": "Prakash"}, domain_scope="munim")
        )
        assert len(ph_worker["workers"]) == 1
        w = ph_worker["workers"][0]
        assert w["days_present"] == 1
        assert w["prorated_earned_inr"] == 1000.0  # 600 min = 10h * (24000/240 = 100/h)
        assert w["advances_paid_inr"] == 2000.0
        assert len(w["recent_payouts"]) == 1

        ph_vendor = _json.loads(
            await agent_tools.execute_read_tool(sb, "query_workshop_pulse", {"topic": "party_hisab", "filter_query": "JP"}, domain_scope="munim")
        )
        assert len(ph_vendor["vendors"]) == 1
        assert ph_vendor["vendors"][0]["total_open_ap_inr"] == 61950.0


@pytest.mark.asyncio
async def test_morning_brief_owner_upgrades_and_quiet_production_routing():
    """Owner Brief includes overdue AP, attendance/unlinked sites, & stale >24h goals; Production stays quiet when empty."""
    sb = _attendance_sb()
    today_ist = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    yday_ist = (today_ist - timedelta(days=1)).isoformat()
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=50)).isoformat()
    sb.store["worker_attendance"] = [
        {"id": "w1", "person_id": "p-prakash", "work_date": yday_ist, "attendance_status": "present", "site_project_id": None, "site_location": "Jumbo cafe", "location_splits": []},
    ]
    sb.store["inventory_items"] = []
    sb.store["inventory_movements"] = [{"id": "im1", "zoho_sync_status": "rate_pending", "is_undone": False, "created_at": old_ts}]
    sb.store["v_whos_doing_what"] = []
    sb.store["v_project_pnl"] = [
        {"project_id": "prj-amb", "customer_name": "Abhijit Ji", "project_type": "customer", "status": "active", "order_total_source": "quoted", "balance_pending": 250000.0}
    ]
    sb.store["v_needs_info_queue"] = [
        {"goal_id": "g-old", "summary_title": "Expense: Ambure Ji", "status": "awaiting_confirmation", "domain_scope": "munim", "created_at": old_ts}
    ]

    sent_msgs: list[dict] = []
    app.dependency_overrides[get_settings] = lambda: Settings(
        app_env="production",
        cron_auth_secret="cron-sec",
        telegram_bot_token="bot-tok",
        telegram_production_chat_id="-100prod",
        telegram_munim_chat_id="-100munim",
        app_base_url="https://tfc.test",
    )
    try:
        with (
            patch("app.routers.cron.get_supabase_admin", return_value=sb),
            patch(
                "app.routers.cron.zoho.fetch_zoho_open_bills",
                AsyncMock(
                    return_value={
                        "zoho_enabled": True,
                        "raw_bills": [
                            {"bill_id": "b1", "vendor_id": "zv-1", "vendor_name": "JP Minerals", "date": "2026-12-01", "due_date": "2026-12-05", "status": "overdue", "total": 61950.0, "balance": 61950.0}
                        ],
                    }
                ),
            ),
            patch("app.routers.cron.telegram_api.send_message", AsyncMock(side_effect=lambda **kw: sent_msgs.append(kw))),
            patch("app.routers.cron.telegram_sweeper.sweep_stale_telegram_buffers_async", AsyncMock(return_value=0)),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                # 1) No upcoming_projects & no prod_needs -> ONLY Munim chat receives Owner Brief
                r1 = await client.post("/cron/morning-brief", headers={"X-Cron-Secret": "cron-sec"})
                assert r1.status_code == 200
                assert r1.json()["sent_targets"] == ["munim:-100munim"]
                assert len(sent_msgs) == 1
                txt = sent_msgs[0]["text"]
                assert "Overdue Vendor AP" in txt and "JP Minerals" in txt
                assert "1/2 marked" in txt and "Jumbo cafe" in txt
                assert "Inventory Rate Pending" in txt
                assert "Unconfirmed Goals (>24h)" in txt and "(2d)" in txt

                # 2) Add an upcoming delivery <=3d -> Production Brief ALSO sent (first!)
                sent_msgs.clear()
                sb.store["projects"][0]["promised_delivery_date"] = (today_ist + timedelta(days=1)).isoformat()
                r2 = await client.post("/cron/morning-brief", headers={"X-Cron-Secret": "cron-sec"})
                assert r2.status_code == 200
                assert r2.json()["sent_targets"] == ["production:-100prod", "munim:-100munim"]
    finally:
        app.dependency_overrides.clear()
