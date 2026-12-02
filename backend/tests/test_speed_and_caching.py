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
from app.services import attendance_ocr, attendance_parser
from app.services.parallel_reads import run_parallel
from tests.conftest import seed_phase2_sb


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
        sb_mock.table.return_value.select.return_value.ilike.return_value.limit.return_value.execute.return_value = SimpleNamespace(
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
