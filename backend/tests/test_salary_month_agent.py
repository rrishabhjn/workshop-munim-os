"""Tests for Telegram/AgentCore salary_month prompt, choice resolution, and Zoho note stamping."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.config import Settings
from app.services import agent_core, salary_month
from app.services.agent_core.schemas import AgentTurnEnvelope
from tests.conftest import seed_goal_intelligence_sb


def test_salary_month_helpers_and_may_guard():
    assert salary_month.parse_salary_month_tag("Oct salary", reference_date="2026-11-05") == "2026-10"
    assert salary_month.parse_salary_month_tag("Dec salary", reference_date="2027-01-05") == "2026-12"
    assert salary_month.parse_salary_month_tag("Jan advance", reference_date="2026-12-29") == "2027-01"
    assert salary_month.parse_salary_month_tag("He may come tomorrow", reference_date="2026-11-05") is None
    assert salary_month.parse_salary_month_tag("May salary", reference_date="2026-06-02") == "2026-05"
    assert salary_month.parse_salary_month_tag("for May", reference_date="2026-06-02") == "2026-05"
    assert salary_month.parse_salary_month_reply("previous month", reference_date="2026-12-10") == "2026-11"
    assert salary_month.parse_salary_month_reply("pichle mahine", reference_date="2026-12-10") == "2026-11"
    assert salary_month.parse_salary_month_reply("current", reference_date="2026-12-10") == "2026-12"
    reply_slots = {"txn_date": "2026-12-10"}
    salary_month.backfill_salary_month_reply(reply_slots, user_text="previous month")
    assert reply_slots["salary_month"] == "2026-11"
    assert salary_month.ensure_salary_month_note_tag("Cash advance", "2026-11", "2026-12-03") == "Cash advance [Salary: Nov 2026]"
    assert salary_month.ensure_salary_month_note_tag("Nov salary", "2026-11", "2026-12-03") == "Nov salary"
    assert salary_month.salary_month_fetch_window("2026-01") == ("2025-12-15", "2026-02-28")


@pytest.mark.asyncio
async def test_salary_wages_prompts_for_month_then_confirms_and_stamps_note():
    sb = seed_goal_intelligence_sb()
    sb.store["people"].append(
        {"id": "p-rajesh", "full_name": "Rajesh Ji", "person_type": "salaried_karigar", "is_active": True}
    )

    turn1 = SimpleNamespace(
        id="int_sm_1",
        steps=[
            SimpleNamespace(
                type="function_call",
                id="call_sm_1",
                name="stage_financial_entry",
                arguments={
                    "entry_kind": "expense",
                    "amount_inr": 5000,
                    "party_name": "Rajesh Ji",
                    "payment_account_code": "cash_galla",
                    "expense_category": "salary_wages",
                    "txn_date": "2026-12-05",
                    "notes": "Salary advance",
                },
            )
        ],
        output_text=None,
    )
    turn2 = SimpleNamespace(
        id="int_sm_2",
        steps=[],
        output_text=AgentTurnEnvelope(intent_category="goal_actions", goal_items=[]).model_dump_json(),
    )
    fake_client = MagicMock()
    fake_client.interactions.create.side_effect = [turn1, turn2]

    with (
        patch("app.services.agent_core.get_settings", return_value=Settings(gemini_api_key="test-key")),
        patch("app.services.agent_core._get_interactions_client", return_value=fake_client),
        patch("app.services.zoho.get_settings", return_value=Settings(_env_file=None)),
    ):
        out = await agent_core.run_agent_turn(
            sb,
            owner_person_id="p-shreyansh",
            actor_label="Shreyansh",
            source_channel="telegram",
            domain_scope="munim",
            text="5000 cash salary advance paid to Rajesh Ji",
        )

    assert len(out["goals"]) == 1
    g0 = out["goals"][0]
    assert g0["status"] == "gathering_info"
    assert g0["missing_slots"] == ["salary_month"]
    assert "Rajesh Ji" in g0["prompt"]
    assert len(g0["choices"]) == 2
    assert "Dec 2026 (Current)" in g0["choices"][0]["label"]
    assert "Nov 2026 (Previous)" in g0["choices"][1]["label"]

    # Tapping Previous Month moves to awaiting_confirmation with Salary Month on card
    with patch("app.services.zoho.get_settings", return_value=Settings(_env_file=None)):
        resumed = await agent_core.apply_slot_patch_and_resume(
            sb,
            goal_id=g0["goal_id"],
            slot_patch={"salary_month": "2026-11"},
            actor_person_id="p-shreyansh",
            actor_label="Shreyansh",
            source_channel="telegram",
        )
    assert resumed["status"] == "awaiting_confirmation"
    assert "Salary Month: *Nov 2026*" in resumed["prompt"]

    captured: dict[str, object] = {}

    async def fake_fin_step(_sb, **kwargs):
        captured.update(kwargs)
        return {
            "ok": True,
            "status_code": 200,
            "error_kind": "none",
            "reference_number": "MUNIM-TEST-001",
            "receipt": "Saved.",
        }

    with (
        patch("app.services.step_executors.execute_munim_financial_step", side_effect=fake_fin_step),
        patch("app.services.zoho.get_settings", return_value=Settings(_env_file=None)),
    ):
        done = await agent_core.confirm_and_execute_goal(
            sb,
            goal_id=g0["goal_id"],
            actor_person_id="p-shreyansh",
            actor_label="Shreyansh",
            source_channel="telegram",
        )
    assert done["status"] == "completed"
    assert "[Salary: Nov 2026]" in str(captured.get("notes") or "")


@pytest.mark.asyncio
async def test_salary_wages_explicit_month_skips_prompt():
    sb = seed_goal_intelligence_sb()
    sb.store["people"].append(
        {"id": "p-rajesh", "full_name": "Rajesh Ji", "person_type": "salaried_karigar", "is_active": True}
    )

    turn1 = SimpleNamespace(
        id="int_exp_1",
        steps=[
            SimpleNamespace(
                type="function_call",
                id="call_exp_1",
                name="stage_financial_entry",
                arguments={
                    "entry_kind": "expense",
                    "amount_inr": 15000,
                    "party_name": "Rajesh Ji",
                    "payment_account_code": "cash_galla",
                    "expense_category": "salary_wages",
                    "txn_date": "2026-12-05",
                    "notes": "Nov salary",
                },
            )
        ],
        output_text=None,
    )
    turn2 = SimpleNamespace(
        id="int_exp_2",
        steps=[],
        output_text=AgentTurnEnvelope(intent_category="goal_actions", goal_items=[]).model_dump_json(),
    )
    fake_client = MagicMock()
    fake_client.interactions.create.side_effect = [turn1, turn2]

    with (
        patch("app.services.agent_core.get_settings", return_value=Settings(gemini_api_key="test-key")),
        patch("app.services.agent_core._get_interactions_client", return_value=fake_client),
        patch("app.services.zoho.get_settings", return_value=Settings(_env_file=None)),
    ):
        out = await agent_core.run_agent_turn(
            sb,
            owner_person_id="p-shreyansh",
            actor_label="Shreyansh",
            source_channel="telegram",
            domain_scope="munim",
            text="15000 cash Nov salary paid to Rajesh Ji",
        )

    assert len(out["goals"]) == 1
    assert out["goals"][0]["status"] == "awaiting_confirmation"
    assert out["goals"][0]["collected_slots"]["salary_month"] == "2026-11"
    assert "Salary Month: *Nov 2026*" in out["goals"][0]["prompt"]


@pytest.mark.asyncio
async def test_split_day_post_worker_pending_lock_redaction_and_void():
    from datetime import datetime
    import httpx
    from app.auth import CurrentUser, get_current_user
    from app.main import app
    from app.services import zoho
    from app.services.goal_primitives import IST
    from tests.test_attendance_and_site_labor import _seed_attendance_sb

    ym = datetime.now(IST).strftime("%Y-%m")
    sb = _seed_attendance_sb()
    sb.store["worker_attendance"] = [
        {
            "id": "att-split-1",
            "person_id": "p-prakash",
            "work_date": f"{ym}-10",
            "attendance_status": "present",
            "start_time_local": "09:00:00",
            "end_time_local": "18:00:00",
            "lunch_minutes": 60,
            "worked_minutes": 480,
            "extra_minutes": 0,
            "overtime_minutes": 0,
            "site_location": "Split: factory 3h, Ambure Ji (Jaipur) 5h",
            "site_project_id": None,
            "location_splits": [
                {"site_location": "factory", "site_project_id": None, "hours": 3.0},
                {"site_location": "Ambure Ji (Jaipur)", "site_project_id": "prj-ambure", "hours": 5.0},
            ],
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
            patch.object(zoho, "get_settings", return_value=Settings(_env_file=None)),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                _as("munim@workshop.test", "Shreyansh")
                sl = await client.get(f"/api/munim/site-labor?month={ym}")
                assert sl.status_code == 200
                grps = sl.json()["unposted_site_groups"]
                assert len(grps) == 1
                assert grps[0]["person_id"] == "p-prakash"
                assert grps[0]["has_split_legs"] is True
                assert grps[0]["worked_minutes"] == 300
                assert grps[0]["split_attendance_row_ids"] == ["att-split-1"]

                post_r = await client.post(
                    "/api/munim/site-labor/post-worker-pending",
                    json={"person_id": "p-prakash", "month": ym},
                )
                assert post_r.status_code == 200
                assert post_r.json()["posted_count"] == 1
                assert post_r.json()["total_inr"] == 500.0
                alloc_id = post_r.json()["allocations"][0]["id"]

                # Attendance clerk sees locked flag WITHOUT allocation_id leakage
                _as("clerk@workshop.test", "Sunita Clerk")
                att_r = await client.get(f"/api/attendance/month?month={ym}")
                assert att_r.status_code == 200
                row = next(r for r in att_r.json()["rows"] if r["id"] == "att-split-1")
                assert row["is_attributed"] is True
                assert all("allocation_id" not in leg for leg in row["location_splits"])

                # Same-month void cleanly unlocks the split leg
                _as("munim@workshop.test", "Shreyansh")
                void_r = await client.post(f"/api/munim/site-labor/{alloc_id}/void")
                assert void_r.status_code == 200
                sl2 = await client.get(f"/api/munim/site-labor?month={ym}")
                assert any(g["person_id"] == "p-prakash" for g in sl2.json()["unposted_site_groups"])
    finally:
        app.dependency_overrides.pop(get_current_user, None)
