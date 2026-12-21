"""End-to-end tests for Worker Attendance OCR/Parser, 3-Portal RBAC, & Site Labor COGS."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.config import Settings
from app.main import app
from app.services import agent_core, attendance_ocr, attendance_parser, labor_ai, step_executors, zoho
from app.services.goal_primitives import IST
from tests.conftest import FakeSupabase, seed_phase2_sb


def _seed_attendance_sb() -> FakeSupabase:
    sb = seed_phase2_sb()
    sb.store["people"] = [
        {
            "id": "p-munim",
            "full_name": "Shreyansh",
            "person_type": "operator",
            "email": "munim@workshop.test",
            "telegram_user_id": 1001,
            "role_tags": ["owner"],
            "aliases": [],
            "payout_aliases": [],
            "monthly_salary_inr": 0.0,
            "can_login_prod": True,
            "can_login_munim": True,
            "can_login_attendance": True,
            "is_active": True,
        },
        {
            "id": "p-prod",
            "full_name": "Ansh",
            "person_type": "operator",
            "email": "prod@workshop.test",
            "telegram_user_id": 1002,
            "role_tags": ["purchase"],
            "aliases": [],
            "payout_aliases": [],
            "monthly_salary_inr": 20000.0,
            "can_login_prod": True,
            "can_login_munim": False,
            "can_login_attendance": False,
            "is_active": True,
        },
        {
            "id": "p-clerk",
            "full_name": "Sunita Clerk",
            "person_type": "operator",
            "email": "clerk@workshop.test",
            "telegram_user_id": 1003,
            "role_tags": ["attendance"],
            "aliases": [],
            "payout_aliases": [],
            "monthly_salary_inr": 15000.0,
            "can_login_prod": False,
            "can_login_munim": False,
            "can_login_attendance": True,
            "is_active": True,
        },
        {
            "id": "p-prakash",
            "full_name": "Prakash Ji",
            "person_type": "salaried_karigar",
            "role_tags": ["carpenter"],
            "aliases": ["Prakash"],
            "payout_aliases": ["Ruksar Proxy"],
            "monthly_salary_inr": 24000.0,
            "can_login_prod": False,
            "can_login_munim": False,
            "can_login_attendance": False,
            "is_active": True,
        },
        {
            "id": "p-jitendra",
            "full_name": "Jitendra",
            "person_type": "salaried_karigar",
            "role_tags": ["carpenter"],
            "aliases": [],
            "payout_aliases": [],
            "monthly_salary_inr": 18000.0,
            "is_active": True,
        },
        {
            "id": "p-devilal",
            "full_name": "Devilal",
            "person_type": "salaried_karigar",
            "role_tags": ["helper"],
            "aliases": [],
            "payout_aliases": [],
            "monthly_salary_inr": 0.0,
            "is_active": True,
        },
        {
            "id": "p-contr",
            "full_name": "Kaleem Thekedar",
            "person_type": "contractor_mistri",
            "role_tags": ["polish"],
            "aliases": ["Kaleem"],
            "payout_aliases": [],
            "monthly_salary_inr": 0.0,
            "is_active": True,
        },
    ]
    sb.store["vendors"] = [
        {
            "id": "v-thekedar",
            "canonical_name": "Sharma Polishing Contractor",
            "vendor_kind": "contractor",
            "aliases": ["Sharma Contractor"],
            "is_active": True,
        }
    ]
    sb.store["projects"][0]["cost_cache_inr"] = 10000.0
    sb.store["worker_attendance"] = []
    sb.store["attendance_uploads"] = []
    sb.store["attendance_month_locks"] = []
    sb.store["labor_allocations"] = []
    sb.store["project_pipeline_stages"] = []
    sb.store["material_track_stages"] = []
    sb.store["payment_track_stages"] = []
    sb.store["workshop_stages"] = []
    sb.store["material_categories"] = []
    sb.store["v_whos_doing_what"] = []
    sb.store["v_needs_info_queue"] = [
        {"id": "g-prod", "domain_scope": "production", "summary_title": "Prod Q"},
        {"id": "g-munim", "domain_scope": "munim", "summary_title": "Munim Secret Bill"},
    ]
    sb.store["historical_archive"] = [
        {"id": "arch-1", "party_name": "Old Secret Vendor", "doc_date": "2024-01-01", "amount_inr": 50000}
    ]
    return sb


def test_november_register_shift_math_and_explicit_lunch():
    cases = [
        ({"raw_text": "9 to 6", "in_raw": "9", "out_raw": "6", "status_hint": "present"}, "present", "09:00", "18:00", 60, 480, 0),
        ({"raw_text": "9 to 3", "in_raw": "9", "out_raw": "3", "status_hint": "present"}, "present", "09:00", "15:00", 60, 300, -180),
        ({"raw_text": "9 to 8", "in_raw": "9", "out_raw": "8", "status_hint": "present"}, "present", "09:00", "20:00", 60, 600, 120),
        ({"raw_text": "9:30 to 6", "in_raw": "9:30", "out_raw": "6", "status_hint": "present"}, "present", "09:30", "18:00", 60, 450, -30),
        ({"raw_text": "9 to 1", "in_raw": "9", "out_raw": "1", "status_hint": "present"}, "present", "09:00", "13:00", 0, 240, -240),
        ({"raw_text": "8 to 10", "in_raw": "8", "out_raw": "10", "status_hint": "present"}, "present", "08:00", "22:00", 60, 780, 300),
        ({"raw_text": "9 to 10 pm", "in_raw": "9", "out_raw": "10 pm", "status_hint": "present"}, "present", "09:00", "22:00", 60, 720, 240),
        ({"raw_text": "12 to 7", "in_raw": "12", "out_raw": "7", "status_hint": "present"}, "present", "12:00", "19:00", 60, 360, -120),
        ({"raw_text": "8:40 to 7", "in_raw": "8:40", "out_raw": "7", "status_hint": "present"}, "present", "08:40", "19:00", 60, 560, 80),
        ({"raw_text": "8 to", "in_raw": "8", "out_raw": None, "status_hint": "incomplete"}, "incomplete", "08:00", None, 0, None, 0),
        ({"raw_text": "A", "status_hint": "absent"}, "absent", None, None, 0, 0, 0),
        ({"raw_text": "Diwali", "status_hint": "paid_holiday"}, "paid_holiday", None, None, 0, 480, 0),
        ({"raw_text": "9 to 7", "in_raw": "9", "out_raw": "7", "explicit_lunch_minutes": 120, "status_hint": "present"}, "present", "09:00", "19:00", 120, 480, 0),
    ]
    for raw_cell, exp_status, exp_s, exp_e, exp_lunch, exp_worked, exp_extra in cases:
        res = attendance_parser.parse_extracted_cell(raw_cell)
        assert res["attendance_status"] == exp_status, raw_cell
        assert res["start_time_local"] == exp_s, raw_cell
        assert res["end_time_local"] == exp_e, raw_cell
        assert res["lunch_minutes"] == exp_lunch, raw_cell
        assert res["worked_minutes"] == exp_worked, raw_cell
        assert res["extra_minutes"] == exp_extra, raw_cell


def test_devanagari_matching_diff_window_disjoint_buckets_and_attributed_protection():
    sb = _seed_attendance_sb()
    workers = attendance_ocr._load_sanitized_workers(sb)
    # Excludes contractor_mistri
    assert all(w["id"] != "p-contr" for w in workers)

    for hdr, expected_id in [
        ("प्रकाश जी", "p-prakash"),
        ("प्रकाशजी", "p-prakash"),
        ("जितेन्द्र जी", "p-jitendra"),
        ("जितेन्द्रजी", "p-jitendra"),
        ("देवीलाल जी", "p-devilal"),
        ("देवीलालजी", "p-devilal"),
    ]:
        m = attendance_parser.match_worker_header(hdr, None, workers)
        assert m["person_id"] == expected_id, f"{hdr} -> {m}"
        assert m["confidence"] >= 0.92, f"{hdr} -> {m}"

    existing = [
        {
            "id": "wa-10",
            "person_id": "p-prakash",
            "work_date": "2026-11-10",
            "attendance_status": "present",
            "start_time_local": "09:00:00",
            "end_time_local": "18:00:00",
            "lunch_minutes": 60,
            "attributed_allocation_id": "alloc-999",
        },
        {
            "id": "wa-25",
            "person_id": "p-prakash",
            "work_date": "2026-11-25",
            "attendance_status": "incomplete",
            "start_time_local": "08:00:00",
            "end_time_local": None,
            "lunch_minutes": 0,
        },
        {
            "id": "wa-28",
            "person_id": "p-prakash",
            "work_date": "2026-11-28",
            "attendance_status": "present",
            "start_time_local": "09:00:00",
            "end_time_local": "18:00:00",
            "lunch_minutes": 60,
        },
    ]
    extracted_cols = [{"col_index": 0, "header_raw": "प्रकाशजी", "header_latin": "Prakashji"}]
    extracted_cells = [
        {"day": 5, "col_index": 0, "raw_text": "9 to 6", "in_raw": "9", "out_raw": "6", "status_hint": "present"},
        {"day": 10, "col_index": 0, "raw_text": "9 to 8", "in_raw": "9", "out_raw": "8", "status_hint": "present"},
        {"day": 25, "col_index": 0, "raw_text": "8 to 6", "in_raw": "8", "out_raw": "6", "status_hint": "present"},
        {"day": 28, "col_index": 0, "raw_text": "9 to 8", "in_raw": "9", "out_raw": "8", "status_hint": "present"},
        {"day": 29, "col_index": 0, "raw_text": "8 to", "in_raw": "8", "out_raw": None, "status_hint": "incomplete", "confidence": 0.6},
    ]

    diff_3d = attendance_parser.build_attendance_diff(
        month="2026-11",
        extracted_columns=extracted_cols,
        extracted_cells=extracted_cells,
        existing_rows=existing,
        people_rows=workers,
        scan_mode="recent_3d",
        reference_day=29,
    )
    assert diff_3d["counts"]["skipped_outside_window"] == 2  # day 5 and day 10 filtered strictly
    assert [c["day"] for c in diff_3d["changed_cells"]] == [25, 28]
    assert [c["day"] for c in diff_3d["flagged_cells"]] == [29]
    assert diff_3d["new_cells"] == []

    # Full month tests disjointness & attributed protection on day 10 + flagged-on-changed disjointness
    existing_flag_change = [*existing, {
        "id": "wa-29",
        "person_id": "p-prakash",
        "work_date": "2026-11-29",
        "attendance_status": "present",
        "start_time_local": "09:00:00",
        "end_time_local": "18:00:00",
        "lunch_minutes": 60,
    }]
    diff_full = attendance_parser.build_attendance_diff(
        month="2026-11",
        extracted_columns=extracted_cols,
        extracted_cells=extracted_cells,
        existing_rows=existing_flag_change,
        people_rows=workers,
        scan_mode="full_month",
    )
    assert diff_full["counts"]["skipped_locked_attributed"] == 1  # day 10 skipped!
    # Day 29 is needs_review even though it changed from existing -> ONLY in flagged_cells, never duplicated
    assert [c["day"] for c in diff_full["flagged_cells"]] == [29]
    assert [c["day"] for c in diff_full["changed_cells"]] == [25, 28]
    assert [c["day"] for c in diff_full["new_cells"]] == [5]


@pytest.mark.asyncio
async def test_strict_3_portal_rbac_matrix_and_month_lock_and_redaction():
    sb = _seed_attendance_sb()
    sb.store["worker_attendance"] = [
        {
            "id": "wa-nov-14",
            "person_id": "p-prakash",
            "work_date": "2026-11-14",
            "attendance_status": "present",
            "start_time_local": "09:00",
            "end_time_local": "18:00",
            "lunch_minutes": 60,
            "worked_minutes": 480,
            "extra_minutes": 0,
            "overtime_minutes": 0,
            "site_project_id": "prj-ambure",
            "site_location": "PRJ-41",
            "attributed_allocation_id": "alloc-1",
            "metadata": {},
        }
    ]

    def _as(email: str, name: str):
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            identifier=email, auth_type="supabase", display_name=name
        )

    try:
        with (
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
            patch("app.services.zoho.ensure_fresh_owner_pulse", AsyncMock(return_value=None)),
            patch("app.services.storage.generate_signed_url", return_value="https://signed.example.com/a.webp"),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                # 1. Attendance-only clerk
                _as("clerk@workshop.test", "Sunita Clerk")
                me_r = await client.get("/api/me")
                assert me_r.status_code == 200
                assert me_r.json()["can_login_attendance"] is True
                assert me_r.json()["can_login_prod"] is False
                assert me_r.json()["can_login_munim"] is False

                att_r = await client.get("/api/attendance/month?month=2026-11")
                assert att_r.status_code == 200
                body = att_r.json()
                assert body["rows"][0]["is_attributed"] is True
                assert "attributed_allocation_id" not in body["rows"][0]
                assert "site_options" in body and body["site_options"]
                assert set(body["site_options"][0].keys()) == {"id", "label"}
                for forbidden in ("quoted_total", "cost_cache_inr", "paid_cache_inr", "orders", "monthly_salary_inr", "payout_aliases"):
                    assert forbidden not in str(body)

                add_w = await client.post(
                    "/api/attendance/workers",
                    json={"full_name": "Ramesh New", "hindi_name": "रमेश नया"},
                )
                assert add_w.status_code == 200
                assert add_w.json()["worker"]["hindi_name"] == "रमेश नया"
                assert "monthly_salary_inr" not in add_w.json()["worker"]

                assert (await client.get("/api/media/signed-url?path=attendance_registers/2026-11/a.webp")).status_code == 200
                assert (await client.get("/api/media/signed-url?path=bills/secret.pdf")).status_code == 403

                # Blocked across Production, Inventory, Munim, Archive, Agent
                for path in (
                    "/api/production/overview",
                    "/api/inventory/overview",
                    "/api/munim/overview",
                    "/api/munim/site-labor?month=2026-11",
                    "/api/archive",
                    "/api/agent/needs-info",
                ):
                    assert (await client.get(path)).status_code == 403, path
                assert (await client.post("/api/production/orders", json={"full_name": "Test Customer", "area_landmark": "Jaipur", "rough_scope": "Kitchen"})).status_code == 403
                assert (await client.post("/api/agent/turn", data={"text": "hi"})).status_code == 403
                assert (await client.patch("/api/munim/people/p-prakash", json={"phone": "999"})).status_code == 403

                # 2. Production-only operator
                _as("prod@workshop.test", "Ansh")
                prod_r = await client.get("/api/production/overview")
                assert prod_r.status_code == 200
                for p in prod_r.json()["people"]:
                    assert "monthly_salary_inr" not in p
                    assert "payout_aliases" not in p
                assert (await client.patch("/api/munim/people/p-prakash", json={"monthly_salary_inr": 30000})).status_code == 403
                assert (await client.patch("/api/munim/people/p-prakash", json={"can_login_attendance": True})).status_code == 403
                assert (await client.get("/api/attendance/month?month=2026-11")).status_code == 403
                assert (await client.get("/api/munim/site-labor?month=2026-11")).status_code == 403
                assert (await client.get("/api/archive")).status_code == 403

                # 3. Munim Owner -> locks month -> attendance edits return 409 -> unlocks -> works
                _as("munim@workshop.test", "Shreyansh")
                sal_r = await client.patch(
                    "/api/munim/people/p-devilal",
                    json={"monthly_salary_inr": 19200, "can_login_attendance": True},
                )
                assert sal_r.status_code == 200
                assert sal_r.json()["person"]["monthly_salary_inr"] == 19200

                lock_r = await client.post("/api/munim/attendance-lock", json={"month": "2026-11", "locked": True})
                assert lock_r.status_code == 200 and lock_r.json()["is_locked"] is True

                _as("clerk@workshop.test", "Sunita Clerk")
                assert (
                    await client.put(
                        "/api/attendance/cell",
                        json={"person_id": "p-jitendra", "work_date": "2026-11-15", "status": "present", "start_time_local": "09:00", "end_time_local": "18:00"},
                    )
                ).status_code == 409
                assert (
                    await client.post(
                        "/api/attendance/mark-today",
                        json={"work_date": "2026-11-15", "entries": [{"person_id": "p-jitendra", "status": "absent"}]},
                    )
                ).status_code == 409

                _as("munim@workshop.test", "Shreyansh")
                assert (await client.post("/api/munim/attendance-lock", json={"month": "2026-11", "locked": False})).status_code == 200
                _as("clerk@workshop.test", "Sunita Clerk")
                assert (
                    await client.put(
                        "/api/attendance/cell",
                        json={"person_id": "p-jitendra", "work_date": "2026-11-15", "status": "present", "start_time_local": "09:00", "end_time_local": "18:00"},
                    )
                ).status_code == 200
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_zoho_contra_expense_journal_non_cancellation_and_auto_coa():
    sb = _seed_attendance_sb()
    captured: dict = {}

    async def fake_zoho_request(_client, method, path, json_body=None, **_kw):
        if method == "POST" and path == "/chartofaccounts":
            captured["coa_created"] = json_body
            return SimpleNamespace(
                is_success=True,
                status_code=201,
                json=lambda: {"chart_of_account": {"account_id": "coa-contra-1", **json_body}},
            )
        raise AssertionError(f"Unexpected zoho_request {method} {path}")

    async def fake_post_fallback(_client, path, payload, **_kw):
        captured["journal_path"] = path
        captured["journal_payload"] = payload
        return SimpleNamespace(
            is_success=True,
            status_code=201,
            json=lambda: {"journal": {"journal_id": "zj-labor-1"}},
        )

    fake_cfg = Settings(zoho_org_id="org-1", zoho_client_id="cid", zoho_client_secret="csec", zoho_refresh_token="rtok", zoho_project_custom_field="cf_project_code")
    accounts = [
        {"account_id": "coa-labor", "account_name": "Labor", "account_type": "cost_of_goods_sold", "is_active": True},
        {"account_id": "coa-sub", "account_name": "Subcontractor", "account_type": "cost_of_goods_sold", "is_active": True},
        {"account_id": "coa-sal", "account_name": "Salaries and Employee Wages", "account_type": "expense", "is_active": True},
    ]

    with (
        patch("app.services.zoho.get_settings", return_value=fake_cfg),
        patch("app.services.zoho.ensure_project_zoho_bridge", AsyncMock(return_value={"cf_project_code": "PRJ-41", "zoho_tag_id": "tag-1", "zoho_tag_option_id": "opt-41"})),
        patch("app.services.zoho._find_existing_by_reference", AsyncMock(return_value=None)),
        patch("app.services.zoho._get_chart_of_accounts", AsyncMock(return_value=accounts)),
        patch("app.services.zoho._zoho_request", side_effect=fake_zoho_request),
        patch("app.services.zoho._post_zoho_with_order_tag_fallback", side_effect=fake_post_fallback),
    ):
        res = await zoho.post_site_labor_journal_to_zoho(
            sb,
            project_id="prj-ambure",
            person_name="Prakash Ji",
            amount_inr=2100.0,
            days=2.0,
            extra_hours=5.0,
            reference_number="WM-LAB-1",
            journal_date="2026-11-18",
            notes="On site PRJ-41 wardrobe",
        )

    assert res["ok"] is True and res["zoho_id"] == "zj-labor-1"
    assert captured["coa_created"]["account_name"] == "Salaries Allocated to Projects"
    assert captured["coa_created"]["account_type"] == "expense"

    jp = captured["journal_payload"]
    debit_li, credit_li = jp["line_items"]
    assert debit_li["debit_or_credit"] == "debit" and debit_li["account_id"] == "coa-labor"
    assert debit_li.get("tags")
    assert credit_li["debit_or_credit"] == "credit" and credit_li["account_id"] == "coa-contra-1"
    assert "tags" not in credit_li
    assert "PRJ-" not in credit_li["description"]

    matched_amt = zoho.extract_project_matched_doc_amount(
        jp,
        "cf_project_code",
        lambda opts, codes, _zp: "opt-41" in opts or "prj-41" in codes,
        is_journal=True,
    )
    assert matched_amt == 2100.0


@pytest.mark.asyncio
async def test_attendance_cogs_tag_post_void_and_manual_agentcore_flows():
    sb = _seed_attendance_sb()
    # Seed 2 days for Prakash Ji (24,000/mo -> ₹100/hr): 8h + 10h = 18h -> ₹1,800 COGS
    attendance_ocr.upsert_worker_attendance_cell(sb, person_id="p-prakash", work_date="2026-11-14", status="present", start_time_local="09:00", end_time_local="18:00")
    attendance_ocr.upsert_worker_attendance_cell(sb, person_id="p-prakash", work_date="2026-11-15", status="present", start_time_local="09:00", end_time_local="20:00")

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="munim@workshop.test", auth_type="supabase", display_name="Shreyansh"
    )
    try:
        with (
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
            patch("app.services.zoho.best_effort_sync_after_mutation", AsyncMock(return_value=None)),
            patch("app.services.zoho.delete_zoho_financial_entry", AsyncMock(return_value={"ok": True})),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                att_ids = [r["id"] for r in sb.store["worker_attendance"]]
                tag_r = await client.post("/api/munim/site-labor/tag-days", json={"attendance_ids": att_ids, "site_project_id": "prj-ambure"})
                assert tag_r.status_code == 200 and tag_r.json()["updated_count"] == 2

                ov_r = await client.get("/api/munim/site-labor?month=2026-11")
                assert ov_r.status_code == 200
                grps = ov_r.json()["unposted_site_groups"]
                assert len(grps) == 1
                assert grps[0]["estimated_cogs_inr"] == 1800.0

                post_r = await client.post(
                    "/api/munim/site-labor/post",
                    json={
                        "project_id": "prj-ambure",
                        "allocation_date": "2026-11-15",
                        "lines": [{"person_id": "p-prakash", "attendance_row_ids": att_ids}],
                    },
                )
                assert post_r.status_code == 200
                alloc_id = post_r.json()["allocations"][0]["id"]
                assert post_r.json()["total_inr"] == 1800.0
                assert sb.store["projects"][0]["cost_cache_inr"] == 11800.0
                assert all(r["attributed_allocation_id"] == alloc_id for r in sb.store["worker_attendance"])

                # Same-month Web Void allowed even for prior month if we align date to today's IST month
                cur_ym_date = datetime.now(IST).date().isoformat()
                sb.store["labor_allocations"][0]["allocation_date"] = cur_ym_date
                void_r = await client.post(f"/api/munim/site-labor/{alloc_id}/void")
                assert void_r.status_code == 200
                assert sb.store["projects"][0]["cost_cache_inr"] == 10000.0
                assert all(r["attributed_allocation_id"] is None for r in sb.store["worker_attendance"])
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    # Contractor hard-block (both contractor_mistri & contractor vendor)
    c_person = step_executors.is_person_eligible_for_site_labor(sb, person_name="Kaleem Thekedar")
    assert c_person["eligible"] is False and c_person["reason"] == "contractor"
    c_vendor = step_executors.is_person_eligible_for_site_labor(sb, person_name="Sharma Polishing Contractor")
    assert c_vendor["eligible"] is False and c_vendor["reason"] == "contractor"

    # Missing ₹0 salary pause & resolution ("24000 monthly") + >30 days soft warning + Same-day Undo vs Same-month Void
    slots_zero: dict = {
        "operation_kind": "site_labor_allocation",
        "project_id": "prj-ambure",
        "txn_date": datetime.now(IST).date().isoformat(),
        "labor_lines_json": '[{"person_name": "Devilal", "days": 32, "extra_hours": 0}]',
    }
    labor_ai.resolve_labor_slots(sb, slots_zero, lambda *_a: "prj-ambure")
    missing_zero = labor_ai.compute_labor_missing_slots("site_labor_allocation", slots_zero)
    assert missing_zero == ["worker_salary_or_rate"]

    labor_ai.resolve_labor_slots(sb, slots_zero, lambda *_a: "prj-ambure", user_text="24000 monthly")
    assert labor_ai.compute_labor_missing_slots("site_labor_allocation", slots_zero) == []
    confirm_msg = labor_ai.format_labor_confirmation_summary(sb, "site_labor_allocation", slots_zero)
    assert "exceeds 30 attributed days" in confirm_msg

    with patch("app.services.zoho.best_effort_sync_after_mutation", AsyncMock(return_value=None)), patch(
        "app.services.zoho.delete_zoho_financial_entry", AsyncMock(return_value={"ok": True})
    ):
        exec_res = await labor_ai.run_labor_goal_step(
            sb, goal_id="g-lab-1", step_index=0, slots=slots_zero, actor_person_id="p-munim", source_channel="telegram"
        )
        assert exec_res["ok"] is True and exec_res["warnings"]
        saved_devilal = next(p for p in sb.store["people"] if p["id"] == "p-devilal")
        assert saved_devilal["monthly_salary_inr"] == 24000.0

        goal_stub = {"steps": [{"operation": "site_labor_allocation", "result": exec_res}]}
        # Same-day IST -> Telegram Undo succeeds
        reverted, errs = await labor_ai.undo_labor_goal_steps(sb, goal_stub, actor_person_id="p-munim")
        assert len(reverted) == 1 and not errs

        # Simulate yesterday IST allocation -> Telegram Undo blocked, Web same_month Void allowed
        old_alloc_res = await labor_ai.run_labor_goal_step(
            sb, goal_id="g-lab-2", step_index=0, slots={**slots_zero, "txn_date": datetime.now(IST).date().replace(day=1).isoformat()}, actor_person_id="p-munim", source_channel="telegram"
        )
        aid2 = old_alloc_res["allocations"][0]["id"]
        yesterday_iso = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        sb.table("labor_allocations").update({"created_at": yesterday_iso}).eq("id", aid2).execute()
        tg_fail = await step_executors.void_labor_allocation(sb, aid2, enforce_window="same_day")
        assert tg_fail["ok"] is False and "same-day" in tg_fail["error"]
        web_ok = await step_executors.void_labor_allocation(sb, aid2, enforce_window="same_month")
        assert web_ok["ok"] is True


@pytest.mark.asyncio
async def test_minimal_telegram_attendance_intake_auth_and_url_button():
    sb = _seed_attendance_sb()
    settings = Settings(
        telegram_attendance_chat_id="-100999",
        telegram_webhook_secret="sec-123",
        allowed_telegram_ids="1001,1002",
        app_base_url="https://workshop.example.com",
    )

    from app.routers import telegram as tg_router

    # Unauthorized stranger vs Prod-only vs Clerk auth check
    assert attendance_ocr.is_telegram_user_authorized_for_attendance(sb, 999999, settings) == (False, None)
    assert attendance_ocr.is_telegram_user_authorized_for_attendance(sb, 1002, settings) == (False, None)
    assert attendance_ocr.is_telegram_user_authorized_for_attendance(sb, 1003, settings) == (True, "p-clerk")

    sent_messages: list[dict] = []

    async def fake_send_msg(**kw):
        sent_messages.append(kw)
        return {"ok": True, "result": {"message_id": 77}}

    fake_ocr = {
        "month_label": "November",
        "columns": [{"col_index": 0, "header_raw": "प्रकाश जी", "header_latin": "Prakash Ji"}],
        "cells": [{"day": 29, "col_index": 0, "raw_text": "9 to 6", "status_hint": "present", "in_raw": "9", "out_raw": "6", "confidence": 0.95}],
    }
    claimed = [
        {
            "id": "buf-1",
            "telegram_message_id": 50,
            "raw_payload": {
                "message": {
                    "message_id": 50,
                    "from": {"id": 1003, "first_name": "Sunita"},
                    "chat": {"id": -100999, "type": "group"},
                    "photo": [{"file_id": "photo-abc", "file_size": 1024}],
                }
            },
        }
    ]

    with (
        patch("app.services.telegram_api.download_file_bytes", AsyncMock(return_value=(b"\xff\xd8\xff\xe0jpg", "photos/p.jpg"))),
        patch("app.services.telegram_api.send_message", side_effect=fake_send_msg),
        patch("app.services.attendance_ocr.extract_register_pages_with_gemini", AsyncMock(return_value=fake_ocr)),
        patch("app.services.storage.upload_image_as_webp", return_value="attendance_registers/x.webp"),
    ):
        res = await attendance_ocr.handle_telegram_attendance_burst(
            sb, claimed_rows=claimed, chat_id=-100999, user_id=1003, settings=settings
        )

    assert res["ok"] is True
    assert len(sent_messages) == 1
    msg = sent_messages[0]
    btn = msg["reply_markup"]["inline_keyboard"][0][0]
    assert btn["url"] == f"https://workshop.example.com/attendance?upload={res['upload_id']}"
    assert "Register Draft Ready" in msg["text"]
    assert tg_router._resolve_domain_channel(-100999, settings) == "attendance"

    # Webhook blocks unauthorized user on attendance channel before dedup
    from app.config import get_settings

    app.dependency_overrides[get_settings] = lambda: settings
    try:
        with patch("app.routers.telegram.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                blocked_resp = await client.post(
                    "/telegram/webhook",
                    headers={"X-Telegram-Bot-Api-Secret-Token": "sec-123"},
                    json={
                        "update_id": 7771,
                        "message": {
                            "message_id": 91,
                            "from": {"id": 999999, "first_name": "Stranger"},
                            "chat": {"id": -100999, "type": "group"},
                            "text": "hi",
                        },
                    },
                )
        assert blocked_resp.status_code == 200
        assert blocked_resp.json().get("ignored") == "unauthorized_user"
    finally:
        app.dependency_overrides.pop(get_settings, None)


@pytest.mark.asyncio
async def test_hindi_names_site_location_picker_and_split_days():
    sb = _seed_attendance_sb()
    sb.store["people"][3]["hindi_name"] = "प्रकाश जी"
    sb.store["people"][4]["hindi_name"] = "जितेन्द्र जी"

    # Match worker directly via custom hindi_name
    assert (
        attendance_parser.match_worker_header("जितेन्द्र जी", None, attendance_ocr._load_sanitized_workers(sb))["person_id"]
        == "p-jitendra"
    )

    def _as(email: str, name: str):
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            identifier=email, auth_type="supabase", display_name=name
        )

    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                _as("clerk@workshop.test", "Sunita Clerk")
                m0 = await client.get("/api/attendance/month?month=2026-12")
                assert m0.status_code == 200
                prakash_w = next(w for w in m0.json()["workers"] if w["id"] == "p-prakash")
                assert prakash_w["hindi_name"] == "प्रकाश जी"
                assert m0.json()["site_options"] == [{"id": "prj-ambure", "label": "Ambure Ji (Jaipur)"}]

                # Mark Today: (1) Active Site, (2) Custom Location, (3) Multi-Location Split
                mt_r = await client.post(
                    "/api/attendance/mark-today",
                    json={
                        "work_date": "2026-12-02",
                        "entries": [
                            {
                                "person_id": "p-prakash",
                                "status": "present",
                                "start_time_local": "09:00",
                                "end_time_local": "18:00",
                                "site_project_id": "prj-ambure",
                            },
                            {
                                "person_id": "p-jitendra",
                                "status": "present",
                                "start_time_local": "09:00",
                                "end_time_local": "18:00",
                                "site_location": "Kishangarh Godown",
                            },
                            {
                                "person_id": "p-devilal",
                                "status": "present",
                                "start_time_local": "09:00",
                                "end_time_local": "18:00",
                                "location_splits": [
                                    {"site_location": "factory", "hours": 3.0},
                                    {"site_project_id": "prj-ambure", "site_location": "Ambure", "hours": 5.0},
                                ],
                            },
                        ],
                    },
                )
                assert mt_r.status_code == 200
                saved_by_pid = {r["person_id"]: r for r in mt_r.json()["rows"]}
                assert saved_by_pid["p-prakash"]["site_project_id"] == "prj-ambure"
                assert saved_by_pid["p-prakash"]["site_location"] == "Ambure Ji (Jaipur)"
                assert saved_by_pid["p-jitendra"]["site_project_id"] is None
                assert saved_by_pid["p-jitendra"]["site_location"] == "Kishangarh Godown"

                split_row = saved_by_pid["p-devilal"]
                assert split_row["site_project_id"] is None
                assert "Split:" in split_row["site_location"]
                assert split_row["location_splits"] == [
                    {"site_location": "factory", "site_project_id": None, "hours": 3.0},
                    {"site_location": "Ambure Ji (Jaipur)", "site_project_id": "prj-ambure", "hours": 5.0},
                ]

                # Munim Site Labor: auto-groups BOTH p-prakash full day AND p-devilal 5h split leg
                # while still blocking single-site tag-days on split row (409)
                _as("munim@workshop.test", "Shreyansh")
                sl_r = await client.get("/api/munim/site-labor?month=2026-12")
                assert sl_r.status_code == 200
                grp_pids = sorted(g["person_id"] for g in sl_r.json()["unposted_site_groups"])
                assert grp_pids == ["p-devilal", "p-prakash"]

                tag_split = await client.post(
                    "/api/munim/site-labor/tag-days",
                    json={"attendance_ids": [split_row["id"]], "site_project_id": "prj-ambure"},
                )
                assert tag_split.status_code == 409

                # Munim edits hindi_name via Directory endpoint
                patch_hn = await client.patch(
                    "/api/munim/people/p-devilal",
                    json={"hindi_name": "देवीलाल जी"},
                )
                assert patch_hn.status_code == 200
                assert patch_hn.json()["person"]["hindi_name"] == "देवीलाल जी"
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_track_attendance_operator_filter_hhmm_and_auto_lunch():
    sb = _seed_attendance_sb()
    sb.store["people"].extend(
        [
            {
                "id": "p-kamlesh",
                "full_name": "Kamlesh Bhaiya",
                "hindi_name": "कमलेश भैया",
                "person_type": "operator",
                "track_attendance": True,
                "role_tags": ["supervisor"],
                "aliases": [],
                "payout_aliases": [],
                "monthly_salary_inr": 0.0,
                "can_login_prod": False,
                "can_login_munim": False,
                "can_login_attendance": True,
                "is_active": True,
            },
            {
                "id": "p-rohit",
                "full_name": "Rohit",
                "person_type": "operator",
                "track_attendance": False,
                "role_tags": ["supervisor"],
                "aliases": [],
                "payout_aliases": [],
                "monthly_salary_inr": 0.0,
                "is_active": True,
            },
        ]
    )
    # Even if contractor_mistri somehow has track_attendance=True, must still be excluded
    sb.store["people"][6]["track_attendance"] = True
    # Seed raw DB time with :00 seconds to verify API strips seconds to HH:MM
    sb.store["worker_attendance"] = [
        {
            "id": "wa-sec-1",
            "person_id": "p-prakash",
            "work_date": "2026-12-01",
            "attendance_status": "present",
            "start_time_local": "09:00:00",
            "end_time_local": "18:00:00",
            "lunch_minutes": 60,
            "worked_minutes": 480,
            "extra_minutes": 0,
            "overtime_minutes": 0,
            "site_location": "factory",
            "location_splits": [],
            "metadata": {},
        }
    ]

    # OCR header match excludes operators without track_attendance=True
    sanitized = attendance_ocr._load_sanitized_workers(sb)
    sanitized_ids = {w["id"] for w in sanitized}
    assert "p-kamlesh" in sanitized_ids
    assert "p-prakash" in sanitized_ids
    assert {"p-munim", "p-prod", "p-rohit", "p-contr"}.isdisjoint(sanitized_ids)
    assert attendance_parser.match_worker_header("Shreyansh", None, sb.store["people"])["person_id"] is None
    assert attendance_parser.match_worker_header("Kamlesh Bhaiya", None, sb.store["people"])["person_id"] == "p-kamlesh"

    def _as(email: str, name: str):
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            identifier=email, auth_type="supabase", display_name=name
        )

    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                _as("clerk@workshop.test", "Sunita Clerk")
                m_r = await client.get("/api/attendance/month?month=2026-12")
                assert m_r.status_code == 200
                payload = m_r.json()
                w_ids = {w["id"] for w in payload["workers"]}
                s_ids = {s["person_id"] for s in payload["summary"]}
                assert w_ids == s_ids
                assert "p-kamlesh" in w_ids
                assert {"p-munim", "p-prod", "p-rohit", "p-contr"}.isdisjoint(w_ids)
                assert payload["rows"][0]["start_time_local"] == "09:00"
                assert payload["rows"][0]["end_time_local"] == "18:00"

                # Mark Today with explicit_lunch_minutes=None auto-applies 60m (>5h) and 0m (<=5h)
                mt_r = await client.post(
                    "/api/attendance/mark-today",
                    json={
                        "work_date": "2026-12-02",
                        "entries": [
                            {
                                "person_id": "p-prakash",
                                "status": "present",
                                "start_time_local": "09:00",
                                "end_time_local": "18:00",
                                "explicit_lunch_minutes": None,
                            },
                            {
                                "person_id": "p-jitendra",
                                "status": "present",
                                "start_time_local": "09:00",
                                "end_time_local": "14:00",
                                "explicit_lunch_minutes": None,
                            },
                        ],
                    },
                )
                assert mt_r.status_code == 200
                by_pid = {r["person_id"]: r for r in mt_r.json()["rows"]}
                assert by_pid["p-prakash"]["lunch_minutes"] == 60
                assert by_pid["p-prakash"]["worked_minutes"] == 480
                assert by_pid["p-jitendra"]["lunch_minutes"] == 0
                assert by_pid["p-jitendra"]["worked_minutes"] == 300

                # Prod operator blocked from editing track_attendance (403)
                _as("prod@workshop.test", "Ansh")
                assert (
                    await client.patch("/api/munim/people/p-prakash", json={"track_attendance": False})
                ).status_code == 403

                # Munim Site Labor uses same tracked filter & can toggle track_attendance
                _as("munim@workshop.test", "Shreyansh")
                sl_r = await client.get("/api/munim/site-labor?month=2026-12")
                assert sl_r.status_code == 200
                sl_ids = {w["person_id"] for w in sl_r.json()["workers_summary"]}
                assert "p-kamlesh" in sl_ids
                assert {"p-munim", "p-prod", "p-rohit", "p-contr"}.isdisjoint(sl_ids)

                tog = await client.patch("/api/munim/people/p-rohit", json={"track_attendance": True})
                assert tog.status_code == 200
                assert tog.json()["person"]["track_attendance"] is True
    finally:
        app.dependency_overrides.pop(get_current_user, None)
