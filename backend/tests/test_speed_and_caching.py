"""Tests for auth token cache, domain caches, parallel DB reads, and batch mark-today preloading."""

from __future__ import annotations

import base64
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import HTTPException

from app import auth as auth_mod
from app.auth import CurrentUser, clear_auth_cache, verify_supabase_bearer_token
from app.config import Settings
from app.main import app
from app.routers.domains.common import (
    _resolve_actor_flags,
    clear_domain_caches,
    get_cached_production_lookups,
    invalidate_actor_flags_cache,
)
from app.services import agent_tools, attendance_ocr, attendance_parser, step_executors, zoho
from app.services.parallel_reads import run_parallel
from tests.conftest import FakeSupabase, seed_phase2_sb


def _make_jwt(exp: int, sub: str = "u1") -> str:
    hdr = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode().rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps({"sub": sub, "exp": exp}).encode()).decode().rstrip("=")
    return f"{hdr}.{body}.sig"


def test_bearer_token_cache_hits_and_never_caches_expired_or_failures():
    clear_auth_cache()
    try:
        settings = Settings(allowed_emails="shreyansh@workshop.test")

        # 1. Valid future JWT -> 1 get_user call for 2 verifications
        sb_ok = MagicMock()
        sb_ok.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(email="shreyansh@workshop.test", user_metadata={"full_name": "Shreyansh"})
        )
        tok_valid = _make_jwt(int(time.time()) + 300)
        with patch("app.auth.get_supabase_admin", return_value=sb_ok):
            u1 = verify_supabase_bearer_token(tok_valid, settings)
            u2 = verify_supabase_bearer_token(tok_valid, settings)
        assert u1 == u2
        assert u1.identifier == "shreyansh@workshop.test"
        assert sb_ok.auth.get_user.call_count == 1

        clear_auth_cache()
        with patch("app.auth.get_supabase_admin", return_value=sb_ok):
            verify_supabase_bearer_token(tok_valid, settings)
        assert sb_ok.auth.get_user.call_count == 2

        # 2. Expired JWT -> never cached
        tok_exp = _make_jwt(int(time.time()) - 30)
        with patch("app.auth.get_supabase_admin", return_value=sb_ok):
            verify_supabase_bearer_token(tok_exp, settings)
            verify_supabase_bearer_token(tok_exp, settings)
        assert sb_ok.auth.get_user.call_count == 4

        # 3. 401 failure -> never cached
        sb_err = MagicMock()
        sb_err.auth.get_user.side_effect = RuntimeError("invalid token")
        with patch("app.auth.get_supabase_admin", return_value=sb_err):
            for _ in range(2):
                with pytest.raises(HTTPException) as exc_401:
                    verify_supabase_bearer_token("bad-tok", settings)
                assert exc_401.value.status_code == 401
        assert sb_err.auth.get_user.call_count == 2

        # 4. 403 allowlist denial -> never cached
        sb_denied = MagicMock()
        sb_denied.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(email="stranger@other.test", user_metadata={})
        )
        sb_denied.table.return_value.select.return_value.eq.return_value.ilike.return_value.limit.return_value.execute.return_value = SimpleNamespace(
            data=[]
        )
        tok_denied = _make_jwt(int(time.time()) + 300, sub="u-denied")
        with patch("app.auth.get_supabase_admin", return_value=sb_denied):
            for _ in range(2):
                with pytest.raises(HTTPException) as exc_403:
                    verify_supabase_bearer_token(tok_denied, settings)
                assert exc_403.value.status_code == 403
        assert sb_denied.auth.get_user.call_count == 2
    finally:
        clear_auth_cache()


def test_run_parallel_collects_results_and_propagates_errors():
    assert run_parallel({}) == {}
    assert run_parallel({"only": lambda: 42}) == {"only": 42}
    res = run_parallel({"a": lambda: 1, "b": lambda: "ok", "c": lambda: [1, 2]})
    assert res == {"a": 1, "b": "ok", "c": [1, 2]}

    def _boom():
        raise ValueError("parallel boom")

    with pytest.raises(ValueError, match="parallel boom"):
        run_parallel({"ok": lambda: 1, "bad": _boom})


def test_actor_flags_and_lookups_caches_and_invalidation():
    clear_domain_caches()
    try:
        sb_mock = MagicMock(spec=["table"])
        sb_mock.table.return_value.select.return_value.ilike.return_value.eq.return_value.limit.return_value.execute.return_value = SimpleNamespace(
            data=[
                {
                    "id": "p-1",
                    "full_name": "Kamlesh Bhaiya",
                    "can_login_prod": False,
                    "can_login_munim": False,
                    "can_login_attendance": True,
                }
            ]
        )
        user = CurrentUser(auth_type="supabase", identifier="k@test.com", display_name="Kamlesh")
        f1 = _resolve_actor_flags(sb_mock, user)
        f2 = _resolve_actor_flags(sb_mock, user)
        assert f1 == ("p-1", "Kamlesh Bhaiya", False, False, True)
        assert f2 == f1
        assert sb_mock.table.call_count == 1

        invalidate_actor_flags_cache()
        _resolve_actor_flags(sb_mock, user)
        assert sb_mock.table.call_count == 2

        sb_look = MagicMock(spec=["table"])
        sb_look.table.return_value.select.return_value.order.return_value.execute.return_value = SimpleNamespace(
            data=[{"code": "lead", "label": "Lead"}]
        )
        l1 = get_cached_production_lookups(sb_look)
        l2 = get_cached_production_lookups(sb_look)
        assert l1 == l2 and len(l1) == 5
        assert sb_look.table.call_count == 5  # Cached on second call
    finally:
        clear_domain_caches()


@pytest.mark.asyncio
async def test_parallel_overviews_and_batch_mark_today_preload():
    from app.auth import get_current_user

    sb = seed_phase2_sb()
    sb.store["people"] = [
        {
            "id": "p-munim",
            "full_name": "Shreyansh",
            "person_type": "operator",
            "email": "munim@workshop.test",
            "can_login_prod": True,
            "can_login_munim": True,
            "can_login_attendance": True,
            "track_attendance": False,
            "is_active": True,
        },
        {
            "id": "p-prakash",
            "full_name": "Prakash Ji",
            "hindi_name": "प्रकाश जी",
            "person_type": "salaried_karigar",
            "track_attendance": True,
            "monthly_salary_inr": 24000.0,
            "is_active": True,
        },
        {
            "id": "p-jitendra",
            "full_name": "Jeetu",
            "hindi_name": "जितेन्द्र जी",
            "person_type": "salaried_karigar",
            "track_attendance": True,
            "monthly_salary_inr": 24000.0,
            "is_active": True,
        },
        {
            "id": "p-devilal",
            "full_name": "Devilal Ji",
            "hindi_name": "देवीलाल जी",
            "person_type": "salaried_karigar",
            "track_attendance": True,
            "monthly_salary_inr": 24000.0,
            "is_active": True,
        },
    ]
    sb.store["worker_attendance"] = [
        {
            "id": "wa-existing",
            "person_id": "p-prakash",
            "work_date": "2026-12-02",
            "attendance_status": "present",
            "start_time_local": "09:00",
            "end_time_local": "18:00",
            "lunch_minutes": 60,
            "worked_minutes": 480,
            "extra_minutes": 0,
            "overtime_minutes": 0,
            "site_location": "factory",
            "location_splits": [],
            "metadata": {},
        },
        {
            "id": "wa-locked",
            "person_id": "p-devilal",
            "work_date": "2026-12-02",
            "attendance_status": "present",
            "start_time_local": "09:00",
            "end_time_local": "18:00",
            "lunch_minutes": 60,
            "worked_minutes": 480,
            "extra_minutes": 0,
            "overtime_minutes": 0,
            "attributed_allocation_id": "alloc-lock",
            "site_location": "Ambure Ji",
            "site_project_id": "prj-ambure",
            "location_splits": [],
            "metadata": {},
        },
    ]
    sb.store["attendance_uploads"] = []
    sb.store["attendance_month_locks"] = []
    sb.store["labor_allocations"] = []
    sb.store["project_pipeline_stages"] = [{"code": "lead", "label": "Lead", "sort_order": 1}]
    sb.store["material_track_stages"] = [{"code": "check_stock", "label": "Check Stock", "sort_order": 1}]
    sb.store["payment_track_stages"] = [{"code": "advance_pending", "label": "Advance Pending", "sort_order": 1}]
    sb.store["workshop_stages"] = [{"code": "in_shop", "label": "In Shop", "sort_order": 1}]
    sb.store["material_categories"] = [{"code": "ply_wood", "label": "Ply / Wood", "sort_order": 1}]
    sb.store["v_whos_doing_what"] = []
    sb.store["v_needs_info_queue"] = []

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="munim@workshop.test", auth_type="supabase", display_name="Shreyansh"
    )
    try:
        with (
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
            patch("app.services.zoho.ensure_fresh_owner_pulse", AsyncMock(return_value=None)),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                for path in (
                    "/api/production/overview",
                    "/api/munim/overview",
                    "/api/inventory/overview",
                    "/api/attendance/month?month=2026-12",
                    "/api/munim/site-labor?month=2026-12",
                ):
                    r = await client.get(path)
                    assert r.status_code == 200, f"{path}: {r.text}"

                # Verify mark-today batch preloads worker_attendance without N per-worker SELECTs
                orig_table = sb.table
                wa_queries = []

                def tracked_table(name: str):
                    q = orig_table(name)
                    if name == "worker_attendance":
                        orig_select = q.select

                        def tracked_select(*args, **kwargs):
                            wa_queries.append("select")
                            return orig_select(*args, **kwargs)

                        q.select = tracked_select
                    return q

                with patch.object(sb, "table", side_effect=tracked_table):
                    mt = await client.post(
                        "/api/attendance/mark-today",
                        json={
                            "work_date": "2026-12-02",
                            "entries": [
                                {
                                    "person_id": "p-prakash",
                                    "status": "present",
                                    "start_time_local": "09:00",
                                    "end_time_local": "19:00",
                                },
                                {
                                    "person_id": "p-jitendra",
                                    "status": "present",
                                    "start_time_local": "09:00",
                                    "end_time_local": "18:00",
                                },
                                {
                                    "person_id": "p-devilal",
                                    "status": "absent",
                                },
                            ],
                        },
                    )
                assert mt.status_code == 200
                body = mt.json()
                assert body["saved_count"] == 2
                assert body["skipped_locked_count"] == 1
                assert wa_queries == ["select"]  # Only 1 preload SELECT for all 3 entries
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_bearer_cache_full_jwt_ttl_and_roster_revocation():
    from app.auth import get_current_user

    clear_auth_cache()
    clear_domain_caches()
    try:
        assert auth_mod._BEARER_CACHE_TTL_SEC == 3600.0
        settings = Settings(allowed_emails="shreyansh@workshop.test")
        sb_ok = MagicMock()
        sb_ok.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(email="shreyansh@workshop.test", user_metadata={"full_name": "Shreyansh"})
        )
        base_now = 1_800_000_000.0
        tok = _make_jwt(int(base_now) + 3000, sub="u-long")

        with patch("app.auth.get_supabase_admin", return_value=sb_ok):
            with patch("app.auth.time.time", return_value=base_now):
                u1 = verify_supabase_bearer_token(tok, settings)
            # 5 minutes later (300s) -> still cached under 1h TTL
            with patch("app.auth.time.time", return_value=base_now + 300.0):
                u2 = verify_supabase_bearer_token(tok, settings)
            assert u1 == u2
            assert sb_ok.auth.get_user.call_count == 1

            # Past (exp - 5s) -> cache entry expired, re-verifies against Supabase
            with patch("app.auth.time.time", return_value=base_now + 2996.0):
                verify_supabase_bearer_token(tok, settings)
            assert sb_ok.auth.get_user.call_count == 2

        # Deactivating a person in Munim roster immediately clears Bearer cache
        assert len(auth_mod._BEARER_CACHE) >= 1
        sb = seed_phase2_sb()
        sb.store["people"] = [
            {
                "id": "p-munim",
                "full_name": "Shreyansh",
                "person_type": "operator",
                "email": "munim@workshop.test",
                "can_login_prod": True,
                "can_login_munim": True,
                "can_login_attendance": True,
                "is_active": True,
            },
            {
                "id": "p-worker",
                "full_name": "Ramesh",
                "person_type": "salaried_karigar",
                "email": "ramesh@workshop.test",
                "track_attendance": True,
                "is_active": True,
            },
        ]
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            identifier="munim@workshop.test", auth_type="supabase", display_name="Shreyansh"
        )
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                r = await client.patch("/api/munim/people/p-worker", json={"is_active": False})
                assert r.status_code == 200
        assert auth_mod._BEARER_CACHE == {}
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        clear_auth_cache()
        clear_domain_caches()


def test_nested_run_parallel_never_deadlocks():
    def _outer(idx: int) -> dict[str, int]:
        inner = run_parallel({f"in-{j}": (lambda j=j: (time.sleep(0.01) or (idx * 10 + j))) for j in range(5)})
        return {k: (idx * 10 + int(k.split("-")[1])) for k in inner}

    res = run_parallel({f"out-{i}": (lambda i=i: _outer(i)) for i in range(16)})
    assert len(res) == 16
    assert res["out-15"]["in-4"] == 154


@pytest.mark.asyncio
async def test_month_sql_range_bounds_applied_to_attendance_and_site_labor():
    from app.auth import get_current_user

    assert attendance_parser.month_date_bounds("2026-12") == ("2026-12-01", "2027-01-01")
    assert attendance_parser.month_date_bounds("2026-02") == ("2026-02-01", "2026-03-01")

    sb = seed_phase2_sb()
    sb.store["people"] = [
        {
            "id": "p-munim",
            "full_name": "Shreyansh",
            "person_type": "operator",
            "email": "munim@workshop.test",
            "can_login_prod": True,
            "can_login_munim": True,
            "can_login_attendance": True,
            "track_attendance": False,
            "is_active": True,
        },
        {
            "id": "p-prakash",
            "full_name": "Prakash Ji",
            "person_type": "salaried_karigar",
            "track_attendance": True,
            "monthly_salary_inr": 24000.0,
            "is_active": True,
        },
    ]
    sb.store["worker_attendance"] = [
        {"id": "wa-prev", "person_id": "p-prakash", "work_date": "2026-11-30", "attendance_status": "present", "worked_minutes": 480},
        {"id": "wa-in", "person_id": "p-prakash", "work_date": "2026-12-02", "attendance_status": "present", "worked_minutes": 480},
        {"id": "wa-next", "person_id": "p-prakash", "work_date": "2027-01-01", "attendance_status": "present", "worked_minutes": 480},
    ]
    sb.store["labor_allocations"] = [
        {"id": "al-prev", "person_id": "p-prakash", "allocation_date": "2026-11-30", "total_inr": 1000, "days": 1},
        {"id": "al-in", "person_id": "p-prakash", "allocation_date": "2026-12-02", "total_inr": 1000, "days": 1},
        {"id": "al-next", "person_id": "p-prakash", "allocation_date": "2027-01-01", "total_inr": 1000, "days": 1},
    ]
    sb.store["attendance_month_locks"] = []

    ops: list[tuple[str, str, str, Any]] = []
    orig_table = sb.table

    def spy_table(name: str):
        tbl = orig_table(name)
        if name in ("worker_attendance", "labor_allocations"):
            orig_select = tbl.select

            def wrap_select(*args, **kwargs):
                q = orig_select(*args, **kwargs)
                orig_gte = q.gte
                orig_lt = q.lt

                def wrap_gte(col, val):
                    ops.append((name, "gte", col, val))
                    return orig_gte(col, val)

                def wrap_lt(col, val):
                    ops.append((name, "lt", col, val))
                    return orig_lt(col, val)

                q.gte = wrap_gte
                q.lt = wrap_lt
                return q

            tbl.select = wrap_select
        return tbl

    with patch.object(sb, "table", side_effect=spy_table):
        loaded = attendance_ocr._load_month_existing_rows(sb, "2026-12")
    assert [r["id"] for r in loaded] == ["wa-in"]
    assert ("worker_attendance", "gte", "work_date", "2026-12-01") in ops
    assert ("worker_attendance", "lt", "work_date", "2027-01-01") in ops

    ops.clear()
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="munim@workshop.test", auth_type="supabase", display_name="Shreyansh"
    )
    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                with patch.object(sb, "table", side_effect=spy_table):
                    r = await client.get("/api/munim/site-labor?month=2026-12")
                assert r.status_code == 200
                data = r.json()
                assert data["workers_summary"][0]["days_present"] == 1
                assert data["workers_summary"][0]["attributed_site_days"] == 1.0
                assert ("worker_attendance", "gte", "work_date", "2026-12-01") in ops
                assert ("worker_attendance", "lt", "work_date", "2027-01-01") in ops
                assert ("labor_allocations", "gte", "allocation_date", "2026-12-01") in ops
                assert ("labor_allocations", "lt", "allocation_date", "2027-01-01") in ops
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_attendance_write_validation_strict_new_and_allows_historical_edits():
    from app.auth import get_current_user

    sb = seed_phase2_sb()
    sb.store["people"] = [
        {"id": "p-clerk", "full_name": "Kamlesh", "person_type": "operator", "email": "clerk@workshop.test", "can_login_attendance": True, "track_attendance": False, "is_active": True},
        {"id": "p-active", "full_name": "Prakash Ji", "person_type": "salaried_karigar", "track_attendance": True, "is_active": True},
        {"id": "p-untracked", "full_name": "Rishabh", "person_type": "operator", "track_attendance": False, "is_active": True},
        {"id": "p-inactive", "full_name": "Former Worker", "person_type": "salaried_karigar", "track_attendance": True, "is_active": False},
        {"id": "p-contr", "full_name": "Kaleem", "person_type": "contractor_mistri", "is_active": True},
    ]
    sb.store["projects"].extend(
        [
            {"id": "prj-internal", "project_code": "INT-1", "customer_name": "Factory", "project_type": "internal", "status": "active"},
            {"id": "prj-completed", "project_code": "PRJ-OLD", "customer_name": "Old Site", "project_type": "customer", "status": "completed"},
            {"id": "prj-deleted", "project_code": "PRJ-DEL", "customer_name": "Deleted Site", "project_type": "customer", "status": "deleted"},
        ]
    )
    sb.store["worker_attendance"] = [
        {
            "id": "wa-old-inactive",
            "person_id": "p-inactive",
            "work_date": "2026-12-01",
            "attendance_status": "present",
            "start_time_local": "09:00",
            "end_time_local": "18:00",
            "lunch_minutes": 60,
            "worked_minutes": 480,
            "site_location": "Old Site",
            "site_project_id": "prj-completed",
            "location_splits": [],
            "metadata": {},
        }
    ]
    sb.store["attendance_month_locks"] = []

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="clerk@workshop.test", auth_type="supabase", display_name="Kamlesh"
    )
    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                bad_cells = [
                    {"person_id": "p-missing", "work_date": "2026-12-02", "status": "absent"},
                    {"person_id": "p-untracked", "work_date": "2026-12-02", "status": "absent"},
                    {"person_id": "p-inactive", "work_date": "2026-12-02", "status": "absent"},
                    {"person_id": "p-contr", "work_date": "2026-12-02", "status": "absent"},
                    {"person_id": "p-active", "work_date": "2026-12-02", "status": "present", "start_time_local": "09:00", "end_time_local": "18:00", "site_project_id": "prj-nope"},
                    {"person_id": "p-active", "work_date": "2026-12-02", "status": "present", "start_time_local": "09:00", "end_time_local": "18:00", "site_project_id": "prj-internal"},
                    {"person_id": "p-active", "work_date": "2026-12-02", "status": "present", "start_time_local": "09:00", "end_time_local": "18:00", "site_project_id": "prj-completed"},
                    {"person_id": "p-active", "work_date": "2026-12-02", "status": "present", "start_time_local": "09:00", "end_time_local": "18:00", "location_splits": [{"site_location": "factory", "hours": 4}, {"site_location": "Bad", "site_project_id": "prj-nope", "hours": 4}]},
                ]
                for payload in bad_cells:
                    r = await client.put("/api/attendance/cell", json=payload)
                    assert r.status_code == 400, f"Expected 400 for {payload}, got {r.status_code}: {r.text}"

                # Atomic batch rejection: 1 valid + 1 invalid writes 0 new rows
                before_count = len(sb.store["worker_attendance"])
                mt_bad = await client.post(
                    "/api/attendance/mark-today",
                    json={
                        "work_date": "2026-12-02",
                        "entries": [
                            {"person_id": "p-active", "status": "absent"},
                            {"person_id": "p-untracked", "status": "absent"},
                        ],
                    },
                )
                assert mt_bad.status_code == 400
                assert len(sb.store["worker_attendance"]) == before_count

                # Existing historical row edit succeeds even though p-inactive is inactive and prj-completed is completed
                ok_edit = await client.put(
                    "/api/attendance/cell",
                    json={
                        "person_id": "p-inactive",
                        "work_date": "2026-12-01",
                        "status": "present",
                        "start_time_local": "09:00",
                        "end_time_local": "19:00",
                        "site_project_id": "prj-completed",
                    },
                )
                assert ok_edit.status_code == 200, ok_edit.text
                assert ok_edit.json()["row"]["extra_minutes"] == 60

                # Deleted / unknown projects are still rejected even on existing rows
                bad_deleted = await client.put(
                    "/api/attendance/cell",
                    json={
                        "person_id": "p-inactive",
                        "work_date": "2026-12-01",
                        "status": "present",
                        "start_time_local": "09:00",
                        "end_time_local": "18:00",
                        "site_project_id": "prj-deleted",
                    },
                )
                assert bad_deleted.status_code == 400
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def _live_zoho_cfg() -> Settings:
    return Settings(
        zoho_org_id="org-opt",
        zoho_client_id="cid",
        zoho_client_secret="csec",
        zoho_refresh_token="rtok",
        zoho_project_custom_field="cf_project_code",
    )


@pytest.mark.asyncio
async def test_zoho_contacts_supabase_first_and_search_cache():
    sb = FakeSupabase(
        {
            "vendors": [{"id": "v-1", "canonical_name": "Patel Plywood", "aliases": ["Patel Ply"], "specialty": "Ply", "zoho_contact_id": "zv-1", "is_active": True}],
            "people": [{"id": "p-1", "full_name": "Shreyansh", "person_type": "operator", "role_tags": [], "aliases": [], "payout_aliases": [], "metadata": {}, "is_active": True}],
            "customers": [{"id": "c-1", "full_name": "Ambure Ji", "area_landmark": "Jaipur", "aliases": [], "zoho_contact_id": "zc-1", "is_active": True}],
            "projects": [{"id": "prj-1", "project_code": "PRJ-41", "customer_id": "c-1", "customer_name": "Ambure Ji", "project_type": "customer", "status": "active", "quoted_total": 100000}],
        }
    )
    zoho_search_calls: list[tuple[str, str]] = []

    async def fake_req(_client, method: str, path: str, *, params=None, json_body=None):
        if method == "GET" and path == "/contacts":
            q = (params or {}).get("contact_name_contains", "")
            ct = (params or {}).get("contact_type", "")
            zoho_search_calls.append((q, ct))
            if "legacy" in q.lower():
                return httpx.Response(200, json={"contacts": [{"contact_id": "z-leg", "contact_name": "Legacy Timber Co"}]})
            return httpx.Response(200, json={"contacts": []})
        if method == "POST" and path == "/contacts":
            return httpx.Response(201, json={"contact": {"contact_id": "z-new", "contact_name": json_body["contact_name"]}})
        raise AssertionError(f"Unexpected Zoho request {method} {path}")

    with (
        patch("app.services.zoho.get_settings", return_value=_live_zoho_cfg()),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
    ):
        # Local Supabase matches make ZERO Zoho contact calls
        p_hit = await zoho.match_existing_payee(sb, "Patel Ply")
        c_hit = await zoho.match_existing_customer(sb, "Ambure Ji")
        t_cust = json.loads(await agent_tools.execute_read_tool(sb, "search_customers", {"query": "Ambure"}))
        t_vend = json.loads(await agent_tools.execute_read_tool(sb, "search_people_and_vendors", {"query": "Patel"}))
        assert p_hit["status"] == "matched" and c_hit["status"] == "matched"
        assert len(t_cust["customers"]) == 1 and len(t_vend["vendors"]) == 1
        assert zoho_search_calls == []

        # 0 local matches fall back to Zoho & cache non-empty results (misses are never cached)
        leg1 = await zoho.match_existing_payee(sb, "Legacy Timber")
        leg2 = await zoho.match_existing_payee(sb, "Legacy Timber")
        assert leg1["zoho_contact_id"] == "z-leg" and leg2["zoho_contact_id"] == "z-leg"
        assert len(zoho_search_calls) == 1

        miss1 = await zoho.search_zoho_contacts("UnknownGhost", "vendor")
        miss2 = await zoho.search_zoho_contacts("UnknownGhost", "vendor")
        assert miss1 == [] and miss2 == [] and len(zoho_search_calls) == 3

        # Creating a contact clears the contact search cache
        await zoho.create_zoho_contact("Legacy Two", "vendor")
        await zoho.match_existing_payee(sb, "Legacy Timber")
        assert len(zoho_search_calls) == 4


@pytest.mark.asyncio
async def test_zoho_pulse_timestamp_and_non_cash_ledger_invalidation():
    stale_dt = "2026-11-01T00:00:00+00:00"
    sb = FakeSupabase(
        {
            "payment_accounts": [
                {"id": "acc-cash", "code": "cash_galla", "display_name": "Cash Galla", "account_kind": "cash_galla", "zoho_account_id": "za-cash", "cached_balance_inr": 5000.0, "balance_synced_at": stale_dt, "is_active": True, "sort_order": 1},
            ],
            "inventory_items": [{"id": "sku-1", "name": "18mm Ply", "unit": "sheets", "on_hand_qty": 10.0, "avg_unit_cost_inr": 1000.0, "is_active": True}],
            "inventory_movements": [
                {"id": "mov-open", "batch_id": "b-open", "inventory_item_id": "sku-1", "movement_type": "load", "settlement_mode": "opening_balance", "quantity": 5.0, "zoho_sync_status": "opening_pending", "zoho_txn_type": "journal", "zoho_txn_id": "zj-op", "created_at": stale_dt, "is_undone": False, "metadata": {"undo_snapshot": {"sku_id": "sku-1", "before_sku": {"on_hand_qty": 5.0, "avg_unit_cost_inr": 1000.0}}}},
            ],
            "projects": [],
            "item_materials": [],
        }
    )
    bank_calls = [0]

    async def fake_req(_client, method: str, path: str, **_kw):
        if method == "GET" and path == "/bankaccounts":
            bank_calls[0] += 1
            return httpx.Response(200, json={"bankaccounts": [{"account_id": "za-cash", "account_name": "Cash Galla", "account_type": "cash", "balance": 5000.0, "is_active": True}]})
        raise AssertionError(f"Unexpected {method} {path}")

    with (
        patch("app.services.zoho.get_settings", return_value=_live_zoho_cfg()),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
    ):
        res = await zoho.sync_owner_pulse_snapshot(sb)
        assert res["ok"] is True and bank_calls[0] == 1
        # Even with 0 balance change, balance_synced_at is stamped
        assert sb.store["payment_accounts"][0]["balance_synced_at"] == "now()"

        # Non-cash opening inventory undo does NOT hit /bankaccounts
        undo_res = await step_executors.undo_inventory_movement(sb, "mov-open", actor_person_id="p-1")
        assert undo_res["ok"] is True and bank_calls[0] == 1

        # Simulate warm timestamp persisted in Postgres across cold start (clearing RAM cache)
        from datetime import datetime, timezone
        sb.store["payment_accounts"][0]["balance_synced_at"] = datetime.now(timezone.utc).isoformat()
        zoho.sync._LAST_PULSE_SYNC_MONO.clear()
        await zoho.ensure_fresh_owner_pulse(sb)
        assert bank_calls[0] == 1


@pytest.mark.asyncio
async def test_zoho_ledger_narrowing_cache_force_and_reporting_tags(caplog):
    sb = FakeSupabase(
        {
            "payment_accounts": [{"id": "acc-1", "code": "cash_galla", "display_name": "Cash Galla", "account_kind": "cash_galla", "zoho_account_id": "za-1", "cached_balance_inr": 1000.0, "is_active": True}],
            "people": [{"id": "p-shr", "full_name": "Shreyansh", "email": "shr@test.com", "person_type": "operator", "can_login_munim": True, "is_active": True}],
            "vendors": [],
            "customers": [],
            "projects": [
                {"id": "prj-a", "project_code": "PRJ-101", "customer_name": "A", "status": "active"},
                {"id": "prj-b", "project_code": "PRJ-102", "customer_name": "B", "status": "active"},
            ],
        }
    )
    paths_hit: list[str] = []

    async def fake_req(_client, method: str, path: str, **_kw):
        paths_hit.append(f"{method} {path}")
        if path == "/bills":
            return httpx.Response(200, json={"bills": [{"bill_id": "b-1", "date": "2026-12-01", "total": 500.0, "vendor_name": "V1", "status": "open"}]})
        if path == "/expenses":
            return httpx.Response(200, json={"expenses": [{"expense_id": "e-1", "date": "2026-12-01", "total": 100.0, "paid_through_account_name": "Cash Galla"}]})
        if path == "/banktransactions":
            return httpx.Response(200, json={"banktransactions": [{"transaction_id": "bt-1", "transaction_type": "expense", "debit_or_credit": "credit", "date": "2026-12-01", "amount": 200.0, "account_name": "Cash Galla", "offset_account_name": "Loan"}]})
        if path == "/vendorpayments":
            return httpx.Response(200, json={"vendorpayments": []})
        if path == "/customerpayments":
            return httpx.Response(200, json={"customerpayments": []})
        if path == "/invoices":
            return httpx.Response(200, json={"invoices": []})
        if path == "/journals":
            return httpx.Response(200, json={"journals": []})
        if path == "/reportingtags":
            return httpx.Response(200, json={"reporting_tags": [{"tag_id": "tag-prj", "tag_name": "Project", "is_active": True}]})
        if path == "/reportingtags/tag-prj":
            return httpx.Response(200, json={"reporting_tag": {"tag_options": [{"tag_option_id": "opt-101", "tag_option_name": "PRJ-101 - A"}, {"tag_option_id": "opt-102", "tag_option_name": "PRJ-102 - B"}]}})
        if path == "/bankaccounts":
            return httpx.Response(200, json={"bankaccounts": [{"account_id": "za-1", "account_name": "Cash Galla", "account_type": "cash", "balance": 1000.0, "is_active": True}]})
        if path == "/chartofaccounts":
            return httpx.Response(200, json={"chartofaccounts": [{"account_id": "coa-1", "account_name": "Labor", "account_type": "cost_of_goods_sold", "is_active": True}]})
        raise AssertionError(f"Unexpected {method} {path}")

    app.dependency_overrides[auth_mod.get_current_user] = lambda: CurrentUser(identifier="shr@test.com", auth_type="google", display_name="Shreyansh")
    try:
        with (
            patch("app.services.zoho.get_settings", return_value=_live_zoho_cfg()),
            patch("app.services.zoho._zoho_request", side_effect=fake_req),
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
        ):
            # Narrowing by entry_type + 2-min endpoint cache + force_refresh
            bills = await zoho.list_recent_ledger_transactions(sb, entry_type="bill")
            assert len(bills) == 1 and paths_hit == ["GET /bills"]
            await zoho.list_recent_ledger_transactions(sb, entry_type="bill")
            assert paths_hit == ["GET /bills"]

            exps = await zoho.list_recent_ledger_transactions(sb, entry_type="expense")
            assert len(exps) == 2 and sorted(paths_hit[1:]) == ["GET /banktransactions", "GET /expenses"]

            await zoho.list_recent_ledger_transactions(sb, entry_type="bill", force_refresh=True)
            assert paths_hit[-1] == "GET /bills" and len(paths_hit) == 4

            # Reporting tag options cached 30m across multiple projects
            paths_hit.clear()
            b1 = await zoho.ensure_project_zoho_bridge(sb, "prj-a")
            b2 = await zoho.ensure_project_zoho_bridge(sb, "prj-b")
            assert b1["zoho_tag_option_id"] == "opt-101" and b2["zoho_tag_option_id"] == "opt-102"
            assert paths_hit == ["GET /reportingtags", "GET /reportingtags/tag-prj"]

            # sync-zoho cooldown skips repeated P&L scans unless ?force=true
            paths_hit.clear()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                r1 = await client.post("/api/munim/sync-zoho")
                r2 = await client.post("/api/munim/sync-zoho")
                r3 = await client.post("/api/munim/sync-zoho?force=true")
                assert r1.status_code == 200 and r1.json()["project_caches"].get("skipped_cooldown") is not True
                assert r2.status_code == 200 and r2.json()["project_caches"].get("skipped_cooldown") is True
                assert r3.status_code == 200 and r3.json()["project_caches"].get("skipped_cooldown") is not True

        # Verify 1h CoA cache TTL + zoho_api_call structured telemetry log
        async with httpx.AsyncClient(timeout=5.0) as client:
            with (
                patch("app.services.zoho.get_settings", return_value=_live_zoho_cfg()),
                patch("app.services.zoho._get_access_token", AsyncMock(return_value="tok")),
                patch.object(httpx.AsyncClient, "request", AsyncMock(return_value=httpx.Response(200, json={"chartofaccounts": [{"account_id": "coa-1"}]}))),
                caplog.at_level("INFO", logger="workshop_munim.zoho"),
            ):
                await zoho._get_chart_of_accounts(client)
        assert any(rec.message == "zoho_api_call" and getattr(rec, "zoho_module", "") == "chartofaccounts" for rec in caplog.records)
        ttl_rem = next(iter(zoho._COA_CACHE.values()))[0] - time.time()
        assert 3500.0 <= ttl_rem <= 3605.0
    finally:
        app.dependency_overrides.pop(auth_mod.get_current_user, None)
