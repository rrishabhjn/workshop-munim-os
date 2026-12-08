"""Comprehensive regression tests for all 7 P0 data-integrity, CAS, Zoho, webhook & auth fixes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlencode

from fastapi import HTTPException
import httpx
import pytest

from app.auth import CurrentUser, get_current_user, verify_supabase_bearer_token, verify_telegram_init_data
from app.config import Settings, get_settings, validate_production_security
from app.main import app
from app.services import agent_core, db_atomic, opening_picker, step_executors, zoho
from app.services.agent_core import goal_transitions
from app.services.goal_primitives import claim_goal_for_execution
from app.services.zoho.bridge import ZohoDedupLookupError
from tests.conftest import FakeSupabase, seed_goal_intelligence_sb

MIGRATION_016 = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "016_p0_data_integrity.sql"
)


def _make_p0_sb() -> FakeSupabase:
    sb = seed_goal_intelligence_sb()
    sb.store["people"][0].update(
        {
            "email": "shreyansh@workshop.test",
            "can_login_prod": True,
            "can_login_munim": True,
            "can_login_attendance": True,
        }
    )
    sb.store["projects"][0].update(
        {
            "paid_cache_inr": 0.0,
            "cost_cache_inr": 0.0,
            "zoho_invoiced_cache": 0.0,
            "zoho_bills_cache": 0.0,
            "pipeline_stage": "lead",
            "payment_stage": "advance_pending",
            "quoted_total": 100000.0,
        }
    )
    sb.store["inventory_items"] = [
        {
            "id": "sku-ply",
            "name": "18mm Ply",
            "category": "ply_wood",
            "unit": "sheets",
            "aliases": [],
            "on_hand_qty": 10.0,
            "min_stock_qty": 2.0,
            "avg_unit_cost_inr": 2000.0,
            "last_purchase_rate_inr": 2000.0,
            "is_active": True,
        }
    ]
    sb.store["inventory_movements"] = []
    sb.store["item_materials"] = []
    return sb


# ---------------------------------------------------------------------------
# P0-1: Atomic Stock & Project Cache RPCs + Delta-Based Undo
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_p0_1_concurrent_stock_depletion_compensates_zoho_and_preserves_invariant():
    sb = _make_p0_sb()
    deleted_zoho: list[tuple[str, str]] = []

    async def _push_then_race(*_args, **_kwargs):
        # Simulate another concurrent operator draining stock from 10 -> 3 while Zoho HTTP is in flight
        sb.store["inventory_items"][0]["on_hand_qty"] = 3.0
        return {"ok": True, "stubbed": False, "zoho_type": "journal", "zoho_id": "zj-race-1"}

    with (
        patch("app.services.zoho.push_inventory_journal_to_zoho", side_effect=_push_then_race),
        patch(
            "app.services.zoho.delete_zoho_financial_entry",
            side_effect=lambda **kw: deleted_zoho.append((kw["zoho_id"], kw["zoho_type"])) or {"ok": True},
        ),
    ):
        res = await step_executors.execute_customer_stock_attribution(
            sb,
            inventory_item_id="sku-ply",
            project_id="prj-ambure",
            quantity=5.0,
            reference_number="MUNIM-RACE-S0",
        )

    assert res["ok"] is False
    assert res["error"]["code"] == "INSUFFICIENT_STOCK"
    assert deleted_zoho == [("zj-race-1", "journal")]
    assert sb.store["inventory_items"][0]["on_hand_qty"] == 3.0
    assert sb.store["inventory_movements"] == []


@pytest.mark.asyncio
async def test_p0_1_delta_undo_preserves_concurrent_receipt_and_reverts_when_last_paid():
    sb = _make_p0_sb()
    with (
        patch(
            "app.services.zoho.push_management_entry_to_zoho",
            side_effect=[
                {"ok": True, "stubbed": False, "zoho_type": "sales_deposit", "zoho_id": "zd-1"},
                {"ok": True, "stubbed": False, "zoho_type": "sales_deposit", "zoho_id": "zd-2"},
                {"ok": True, "stubbed": False, "zoho_type": "sales_deposit", "zoho_id": "zd-3"},
            ],
        ),
        patch("app.services.zoho.delete_zoho_financial_entry", AsyncMock(return_value={"ok": True})),
        patch("app.services.zoho.best_effort_sync_after_mutation", AsyncMock()),
    ):
        s1 = await step_executors.execute_munim_financial_step(
            sb,
            goal_id="g-p0-1-a",
            step_index=0,
            entry_kind="customer_receipt",
            amount_inr=50000.0,
            payment_account_id="acc-axis",
            project_id="prj-ambure",
            is_explicit_advance=True,
        )
        assert sb.store["projects"][0]["paid_cache_inr"] == 50000.0
        assert sb.store["projects"][0]["pipeline_stage"] == "site_sizing_boq"

        s2 = await step_executors.execute_munim_financial_step(
            sb,
            goal_id="g-p0-1-b",
            step_index=0,
            entry_kind="customer_receipt",
            amount_inr=30000.0,
            payment_account_id="acc-axis",
            project_id="prj-ambure",
        )
        assert sb.store["projects"][0]["paid_cache_inr"] == 80000.0

        now_iso = datetime.now(timezone.utc).isoformat()
        sb.store["agent_goals"].extend(
            [
                {
                    "id": "g-p0-1-a",
                    "status": "completed",
                    "resolved_at": now_iso,
                    "collected_slots": {"operation_kind": "customer_receipt"},
                    "steps": [{"operation": "customer_receipt", "status": "succeeded", "result": s1}],
                    "undo_event_ids": [],
                },
                {
                    "id": "g-p0-1-b",
                    "status": "completed",
                    "resolved_at": now_iso,
                    "collected_slots": {"operation_kind": "customer_receipt"},
                    "steps": [{"operation": "customer_receipt", "status": "succeeded", "result": s2}],
                    "undo_event_ids": [],
                },
            ]
        )

        # Undoing Receipt 1 while Receipt 2 is active must leave Receipt 2's ₹30,000 intact and keep site_sizing_boq
        u1 = await agent_core.undo_completed_goal_async(sb, goal_id="g-p0-1-a")
        assert u1["ok"] is True
        assert sb.store["projects"][0]["paid_cache_inr"] == 30000.0
        assert sb.store["projects"][0]["pipeline_stage"] == "site_sizing_boq"

        # Undoing Receipt 2 brings paid_cache_inr to 0 and payment_stage to advance_pending
        u2 = await agent_core.undo_completed_goal_async(sb, goal_id="g-p0-1-b")
        assert u2["ok"] is True
        assert sb.store["projects"][0]["paid_cache_inr"] == 0.0
        assert sb.store["projects"][0]["payment_stage"] == "advance_pending"

        # Single advance that moved lead -> site_sizing_boq reverts pipeline_stage when undone alone
        sb.store["projects"][0]["pipeline_stage"] = "lead"
        s3 = await step_executors.execute_munim_financial_step(
            sb,
            goal_id="g-p0-1-c",
            step_index=0,
            entry_kind="customer_receipt",
            amount_inr=20000.0,
            payment_account_id="acc-axis",
            project_id="prj-ambure",
            is_explicit_advance=True,
        )
        assert sb.store["projects"][0]["pipeline_stage"] == "site_sizing_boq"
        sb.store["agent_goals"].append(
            {
                "id": "g-p0-1-c",
                "status": "completed",
                "resolved_at": now_iso,
                "collected_slots": {"operation_kind": "customer_receipt"},
                "steps": [{"operation": "customer_receipt", "status": "succeeded", "result": s3}],
                "undo_event_ids": [],
            }
        )
        u3 = await agent_core.undo_completed_goal_async(sb, goal_id="g-p0-1-c")
        assert u3["ok"] is True
        assert sb.store["projects"][0]["paid_cache_inr"] == 0.0
        assert sb.store["projects"][0]["pipeline_stage"] == "lead"


# ---------------------------------------------------------------------------
# P0-2: Retry Dedup Cache Skip, Per-Step Checkpointing & Crash Guard
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_p0_2_deduped_zoho_writes_skip_project_cache_bumps():
    sb = _make_p0_sb()
    sb.store["projects"][0]["paid_cache_inr"] = 50000.0
    sb.store["projects"][0]["cost_cache_inr"] = 10000.0
    sb.store["projects"][0]["zoho_invoiced_cache"] = 40000.0
    sb.store["projects"][0]["zoho_bills_cache"] = 12000.0

    with patch(
        "app.services.zoho.push_management_entry_to_zoho",
        AsyncMock(return_value={"ok": True, "deduped": True, "zoho_type": "sales_deposit", "zoho_id": "zd-dup"}),
    ):
        r1 = await step_executors.execute_munim_financial_step(
            sb,
            goal_id="g-dup-1",
            step_index=0,
            entry_kind="customer_receipt",
            amount_inr=50000.0,
            payment_account_id="acc-axis",
            project_id="prj-ambure",
        )
    assert r1["ok"] is True and r1["deduped"] is True
    assert sb.store["projects"][0]["paid_cache_inr"] == 50000.0

    with (
        patch("app.services.zoho.find_existing_zoho_bill_by_reference", AsyncMock(return_value={"ok": True, "bill_id": None})),
        patch("app.services.zoho.check_duplicate_bill", AsyncMock(return_value=None)),
        patch("app.services.zoho.resolve_payee_zoho_vendor", AsyncMock(return_value={"contact_id": "zv-1", "canonical_name": "Patel Ply"})),
        patch(
            "app.services.zoho.create_draft_bill",
            AsyncMock(return_value={"stubbed": False, "deduped": True, "bill": {"bill_id": "zb-dup", "status": "open"}}),
        ),
        patch(
            "app.services.zoho.create_draft_invoice",
            AsyncMock(return_value={"stubbed": False, "deduped": True, "invoice": {"invoice_id": "zi-dup", "status": "draft"}}),
        ),
    ):
        r2 = await step_executors.execute_munim_draft_doc_step(
            sb,
            goal_id="g-dup-2",
            step_index=0,
            op="supplier_draft_bill",
            slots={"party_name": "Patel Ply", "amount_inr": 12000.0, "project_id": "prj-ambure"},
        )
        r3 = await step_executors.execute_munim_draft_doc_step(
            sb,
            goal_id="g-dup-3",
            step_index=0,
            op="customer_draft_invoice",
            slots={"party_name": "Ambure Ji", "amount_inr": 40000.0, "project_id": "prj-ambure"},
        )
    assert r2["ok"] is True and r2["deduped"] is True
    assert r3["ok"] is True and r3["deduped"] is True
    assert sb.store["projects"][0]["cost_cache_inr"] == 10000.0
    assert sb.store["projects"][0]["zoho_bills_cache"] == 12000.0
    assert sb.store["projects"][0]["zoho_invoiced_cache"] == 40000.0


@pytest.mark.asyncio
async def test_p0_2_per_step_checkpointing_and_unhandled_exception_recovery():
    sb = _make_p0_sb()
    gid = "g-ckpt-1"
    sb.store["agent_goals"].append(
        {
            "id": gid,
            "status": "awaiting_confirmation",
            "summary_title": "2-step goal",
            "collected_slots": {"operation_kind": "expense", "project_id": "prj-ambure"},
            "steps": [
                {"step_index": 0, "operation": "update_order_details", "status": "pending", "payload": {}},
                {"step_index": 1, "operation": "expense", "status": "pending", "payload": {}},
            ],
            "undo_event_ids": [],
        }
    )

    calls: list[int] = []

    async def _fake_step(_sb, **kw):
        idx = kw["step_index"]
        calls.append(idx)
        if idx == 0:
            return {"ok": True, "receipt": "Step 0 OK"}
        if len(calls) == 2:
            return {"ok": False, "error_kind": "transient_5xx", "error": {"message": "503 busy"}}
        return {"ok": True, "reference_number": "MUNIM-g-ckpt-1-S1", "receipt": "Step 1 OK"}

    with (
        patch("app.services.agent_core._run_single_step", side_effect=_fake_step),
        patch("app.services.goal_intelligence.enqueue_goal_retry_task", return_value={"queued": True}),
    ):
        out1 = await agent_core.confirm_and_execute_goal(
            sb, goal_id=gid, actor_person_id="p-shreyansh", actor_label="Shreyansh"
        )
        assert out1["status"] == "transient_retry_pending"
        # Step 0 was checkpointed as succeeded before Step 1 failed
        assert sb.store["agent_goals"][0]["steps"][0]["status"] == "succeeded"

        out2 = await agent_core.confirm_and_execute_goal(
            sb, goal_id=gid, actor_person_id="p-shreyansh", actor_label="Shreyansh"
        )
        assert out2["status"] == "completed"
    # Step 0 must NOT re-run on retry
    assert calls == [0, 1, 1]

    # Unhandled exception in _run_single_step moves goal to needs_error_fix (never stuck in executing)
    gid_crash = "g-crash-1"
    sb.store["agent_goals"].append(
        {
            "id": gid_crash,
            "status": "awaiting_confirmation",
            "summary_title": "Crash goal",
            "collected_slots": {"operation_kind": "expense"},
            "steps": [{"step_index": 0, "operation": "expense", "status": "pending", "payload": {}}],
            "undo_event_ids": [],
        }
    )
    with patch("app.services.agent_core._run_single_step", AsyncMock(side_effect=RuntimeError("boom"))):
        crash_out = await agent_core.confirm_and_execute_goal(
            sb, goal_id=gid_crash, actor_person_id="p-shreyansh", actor_label="Shreyansh"
        )
    assert crash_out["status"] == "needs_error_fix"
    assert crash_out["can_park_for_clerk"] is True
    assert sb.store["agent_goals"][1]["status"] == "needs_error_fix"


# ---------------------------------------------------------------------------
# P0-3: Goal State Machine CAS & Stale Undo / Choice / Park / Discard Guards
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_p0_3_goal_state_cas_guards_choice_undo_park_discard_and_stale_reclaim():
    sb = _make_p0_sb()
    now_iso = datetime.now(timezone.utc).isoformat()
    sb.store["agent_goals"].extend(
        [
            {
                "id": "g-done",
                "status": "completed",
                "resolved_at": now_iso,
                "updated_at": now_iso,
                "collected_slots": {"operation_kind": "expense", "amount_inr": 500.0},
                "steps": [{"operation": "expense", "status": "succeeded", "result": {"ok": True, "zoho_id": "ze-1", "zoho_type": "expense"}}],
                "undo_event_ids": [],
            },
            {
                "id": "g-exec",
                "status": "executing",
                "updated_at": now_iso,
                "collected_slots": {"operation_kind": "expense"},
                "steps": [],
            },
        ]
    )

    # Stale choice tap on completed or executing goal cannot re-open or re-run confirm
    with patch("app.services.agent_core.confirm_and_execute_goal", AsyncMock()) as mock_exec:
        r_done = await agent_core.apply_slot_patch_and_resume(
            sb, goal_id="g-done", slot_patch={"amount_inr": 999.0}, actor_person_id="p-shreyansh", actor_label="Shreyansh"
        )
        r_exec = await agent_core.apply_slot_patch_and_resume(
            sb, goal_id="g-exec", slot_patch={"amount_inr": 999.0}, actor_person_id="p-shreyansh", actor_label="Shreyansh"
        )
    assert r_done["already_closed"] is True and r_exec["already_closed"] is True
    assert mock_exec.await_count == 0

    # Park & discard cannot overwrite completed or executing goals
    assert agent_core.park_goal_for_clerk(sb, "g-done")["already_closed"] is True
    assert agent_core.discard_goal(sb, "g-exec")["already_closed"] is True
    assert sb.store["agent_goals"][0]["status"] == "completed"
    assert sb.store["agent_goals"][1]["status"] == "executing"

    # Undo rolls back undoing -> completed if Zoho delete fails, then completes on retry
    with (
        patch(
            "app.services.zoho.delete_zoho_financial_entry",
            side_effect=[{"ok": False, "error": "Zoho 503"}, {"ok": True}],
        ),
        patch("app.services.zoho.best_effort_sync_after_mutation", AsyncMock()),
    ):
        u_fail = await agent_core.undo_completed_goal_async(sb, goal_id="g-done")
        assert u_fail["ok"] is False
        assert sb.store["agent_goals"][0]["status"] == "completed"

        u_ok = await agent_core.undo_completed_goal_async(sb, goal_id="g-done")
        assert u_ok["ok"] is True
        assert sb.store["agent_goals"][0]["status"] == "undone"

    # Fresh 'undoing' blocks concurrent undo; stale >5min 'undoing' reclaims via updated_at CAS
    old_ts = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    sb.store["agent_goals"].append(
        {"id": "g-undo-lock", "status": "undoing", "updated_at": now_iso}
    )
    _, err_live = goal_transitions.claim_goal_for_undo(sb, "g-undo-lock")
    assert err_live == "undo_in_progress"

    sb.store["agent_goals"][-1]["updated_at"] = old_ts
    claimed_stale, err_stale = goal_transitions.claim_goal_for_undo(sb, "g-undo-lock")
    assert err_stale is None and claimed_stale["id"] == "g-undo-lock"

    # Stale-executing claim uses updated_at CAS
    sb_cas = MagicMock()
    sb_cas.table.return_value.update.return_value.eq.return_value.in_.return_value.execute.return_value.data = []
    sb_cas.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
        {"id": "g-1", "status": "executing", "updated_at": old_ts}
    ]
    sb_cas.table.return_value.update.return_value.eq.return_value.eq.return_value.eq.return_value.execute.return_value.data = [
        {"id": "g-1", "status": "executing"}
    ]
    assert claim_goal_for_execution(sb_cas, "g-1") == {"id": "g-1", "status": "executing"}

    # opening_picker CAS: cannot overwrite a goal that moved out of open state
    sb.store["agent_goals"].append(
        {
            "id": "g-opick-race",
            "status": "executing",
            "collected_slots": {
                "operation_kind": "inventory_load",
                "settlement_mode": "opening_balance",
                "inventory_lines_json": json.dumps([{"material_name": "Ply", "quantity": 1, "unit_rate_inr": 100}]),
            },
            "steps": [{"operation": "inventory_load", "payload": {}}],
        }
    )
    assert opening_picker._sync_goal_opening_lines(sb, sb.store["agent_goals"][-1], [{"material_name": "Ply", "quantity": 1}]) is None


# ---------------------------------------------------------------------------
# P0-4: Atomic Webhook Dedup + Rollback on Dispatch Failure + Stale Sweeper
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_p0_4_webhook_rollback_on_dispatch_error_and_stale_buffer_sweeper():
    sb = _make_p0_sb()
    prod_settings = Settings(
        app_env="production",
        gcp_project_id="proj-1",
        app_base_url="https://munim.run.app",
        telegram_webhook_secret="sec-tg",
        cron_auth_secret="cron-sec",
        allowed_telegram_user_ids="1001",
        telegram_bot_token="bot-tok",
        telegram_burst_debounce_seconds=2.5,
    )
    app.dependency_overrides[get_settings] = lambda: prod_settings
    msg_payload = {
        "update_id": 7001,
        "message": {
            "message_id": 11,
            "from": {"id": 1001, "first_name": "Shreyansh"},
            "chat": {"id": -1001, "type": "group"},
            "text": "Ambure ji 50k advance",
        },
    }
    cb_payload = {
        "update_id": 7002,
        "callback_query": {
            "id": "cq-7002",
            "from": {"id": 1001, "first_name": "Shreyansh"},
            "message": {"message_id": 12, "chat": {"id": -1001}},
            "data": "ag_confirm:g-1",
        },
    }

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with (
                patch("app.routers.telegram.get_supabase_admin", return_value=sb),
                patch("app.routers.telegram._dispatch_to_cloud_tasks", side_effect=RuntimeError("Cloud Tasks 503")),
            ):
                r_fail = await client.post("/telegram/webhook", headers={"X-Telegram-Bot-Api-Secret-Token": "sec-tg"}, json=msg_payload)
                assert r_fail.status_code == 500
                # Dedup + buffer MUST have been rolled back so Telegram's retry succeeds
                assert sb.store["telegram_webhook_dedup"] == []
                assert sb.store["telegram_inbox_buffer"] == []

            dispatched: list[tuple[dict, float]] = []
            with (
                patch("app.routers.telegram.get_supabase_admin", return_value=sb),
                patch("app.routers.telegram._dispatch_to_cloud_tasks", side_effect=lambda p, s, delay_seconds=0.0: dispatched.append((p, delay_seconds))),
            ):
                r_retry = await client.post("/telegram/webhook", headers={"X-Telegram-Bot-Api-Secret-Token": "sec-tg"}, json=msg_payload)
                assert r_retry.status_code == 200 and r_retry.json() == {"ok": True, "buffered": True}
                r_dup = await client.post("/telegram/webhook", headers={"X-Telegram-Bot-Api-Secret-Token": "sec-tg"}, json=msg_payload)
                assert r_dup.status_code == 200 and r_dup.json() == {"ok": True, "deduped": True}

            # Callback dispatch failure must NOT answer callback query and must erase dedup row
            ans_mock = AsyncMock()
            with (
                patch("app.routers.telegram.get_supabase_admin", return_value=sb),
                patch("app.routers.telegram.telegram_api.answer_callback_query", ans_mock),
                patch("app.routers.telegram._dispatch_to_cloud_tasks", side_effect=RuntimeError("Cloud Tasks 503")),
            ):
                cb_fail = await client.post("/telegram/webhook", headers={"X-Telegram-Bot-Api-Secret-Token": "sec-tg"}, json=cb_payload)
                assert cb_fail.status_code == 500
                assert ans_mock.await_count == 0
                assert all(r["telegram_update_id"] != 7002 for r in sb.store["telegram_webhook_dedup"])

            # Stale (>30s) buffered orphan rescued via /cron/sweep-telegram-buffer AND opportunistic sweep
            sb.store["telegram_inbox_buffer"].append(
                {
                    "id": "buf-stale",
                    "telegram_update_id": 7999,
                    "chat_id": -2002,
                    "user_id": 1002,
                    "status": "buffered",
                    "created_at": (datetime.now(timezone.utc) - timedelta(seconds=90)).isoformat(),
                }
            )
            swept_dispatches: list[dict] = []
            with (
                patch("app.routers.cron.get_supabase_admin", return_value=sb),
                patch("app.routers.telegram._dispatch_to_cloud_tasks", side_effect=lambda p, s, delay_seconds=0.0: swept_dispatches.append(p)),
            ):
                bad_sweep = await client.post("/cron/sweep-telegram-buffer", headers={"X-Cron-Secret": "wrong"})
                assert bad_sweep.status_code == 403
                ok_sweep = await client.post("/cron/sweep-telegram-buffer", headers={"X-Cron-Secret": "cron-sec"})
                assert ok_sweep.status_code == 200
                assert ok_sweep.json()["swept_count"] == 1
                assert swept_dispatches == [{"chat_id": -2002, "user_id": 1002}]
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# P0-5: Zoho Dedup Lookup Fails Closed + Supplier Bill Dedup Ordering
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_p0_5_zoho_dedup_lookup_fails_closed_and_supplier_bill_dedup_order():
    sb = _make_p0_sb()
    sb.store["payment_accounts"][0]["zoho_account_id"] = "za-cash"
    zoho_settings = Settings(
        zoho_org_id="org-1",
        zoho_client_id="cid",
        zoho_client_secret="sec",
        zoho_refresh_token="rtok",
    )

    for status_code, expected_kind in [(429, "transient_5xx"), (500, "transient_5xx"), (401, "auth_401")]:
        seen_methods: list[tuple[str, str]] = []

        async def _req(_client, method, path, **_kw):
            seen_methods.append((method, path))
            return httpx.Response(status_code, json={"message": f"err {status_code}"})

        with (
            patch("app.services.zoho.get_settings", return_value=zoho_settings),
            patch("app.services.zoho._zoho_request", side_effect=_req),
            patch("app.services.zoho.bridge.ensure_project_zoho_bridge", AsyncMock(return_value={})),
        ):
            exp_res = await zoho.push_management_entry_to_zoho(
                sb,
                entry_kind="expense",
                amount_inr=500.0,
                payment_account_id="acc-cash",
                party_name="Tea",
                reference_number="MUNIM-FAILCLOSE-S0",
            )
        assert exp_res["ok"] is False
        assert exp_res["error_kind"] == expected_kind
        # Crucially: NEVER issued POST after GET dedup lookup failed!
        assert all(m == "GET" for m, _ in seen_methods)

    # Timeout on dedup GET fails closed (never POSTs!)
    async def _timeout_req(_client, _method, _path, **_kw):
        raise httpx.ReadTimeout("timed out")

    with (
        patch("app.services.zoho.get_settings", return_value=zoho_settings),
        patch("app.services.zoho._zoho_request", side_effect=_timeout_req),
        patch("app.services.zoho.bridge.ensure_project_zoho_bridge", AsyncMock(return_value={})),
    ):
        to_res = await zoho.create_draft_bill(
            supplier_name="Patel Ply",
            invoice_no="INV-TO",
            bill_date="2026-12-08",
            line_items=[{"description": "Ply", "rate": 100, "quantity": 1}],
            vendor_id="zv-1",
            reference_number="MUNIM-TIMEOUT-S0",
            sb=sb,
        )
    assert to_res["error_kind"] == "transient_5xx"

    # Supplier draft bill retry finds existing bill by reference_number BEFORE check_duplicate_bill runs
    sb.store["projects"][0]["cost_cache_inr"] = 5000.0
    sb.store["projects"][0]["zoho_bills_cache"] = 5000.0
    dup_check_mock = AsyncMock(return_value={"source": "zoho_books", "match": {"bill_id": "zb-existing"}})
    with (
        patch("app.services.zoho.get_settings", return_value=zoho_settings),
        patch("app.services.zoho._find_existing_by_reference", AsyncMock(return_value="zb-existing")),
        patch("app.services.zoho.check_duplicate_bill", dup_check_mock),
    ):
        bill_res = await step_executors.execute_munim_draft_doc_step(
            sb,
            goal_id="g-bill-retry",
            step_index=0,
            op="supplier_draft_bill",
            slots={"party_name": "Patel Ply", "invoice_no": "INV-88", "amount_inr": 5000.0, "project_id": "prj-ambure"},
        )
    assert bill_res["ok"] is True and bill_res["deduped"] is True
    assert bill_res["zoho_id"] == "zb-existing"
    assert dup_check_mock.await_count == 0
    assert sb.store["projects"][0]["cost_cache_inr"] == 5000.0


# ---------------------------------------------------------------------------
# P0-6: Migration 016 RLS Lockdown & Security Contract
# ---------------------------------------------------------------------------
def test_p0_6_migration_016_security_and_rls_lockdown():
    sql = MIGRATION_016.read_text(encoding="utf-8")
    non_comment = "\n".join(ln for ln in sql.splitlines() if not ln.strip().startswith("--")).lower()

    assert "security definer" not in non_comment
    assert "create type " not in non_comment
    assert "auth.role()" not in non_comment
    assert "user_metadata" not in non_comment

    assert "'undoing'" in sql
    assert "apply_inventory_stock_movement" in sql
    assert "adjust_project_financial_caches" in sql
    assert "ingest_telegram_update" in sql
    assert "rollback_telegram_update" in sql
    assert "enable row level security" in non_comment
    assert "drop policy if exists" in non_comment
    assert "from public, anon, authenticated" in non_comment
    assert "to service_role" in non_comment
    assert "try_lock_user_inbox" in sql


# ---------------------------------------------------------------------------
# P0-7: Fail-Closed Startup, Runtime Secrets/Allowlists & Active People Gate
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_p0_7_fail_closed_production_startup_secrets_and_active_people_gate():
    with pytest.raises(RuntimeError, match="TELEGRAM_WEBHOOK_SECRET"):
        validate_production_security(Settings(app_env="production", telegram_webhook_secret="", cron_auth_secret="c", allowed_telegram_user_ids="1"))
    with pytest.raises(RuntimeError, match="CRON_AUTH_SECRET"):
        validate_production_security(Settings(app_env="production", telegram_webhook_secret="t", cron_auth_secret="", allowed_telegram_user_ids="1"))
    with pytest.raises(RuntimeError, match="ALLOWED_TELEGRAM_USER_IDS"):
        validate_production_security(Settings(app_env="production", telegram_webhook_secret="t", cron_auth_secret="c", allowed_telegram_user_ids=""))

    # Passes cleanly in production when all 3 set, and in development when blank
    validate_production_security(Settings(app_env="production", telegram_webhook_secret="t", cron_auth_secret="c", allowed_telegram_user_ids="1001"))
    validate_production_security(Settings(app_env="development", telegram_webhook_secret="", cron_auth_secret="", allowed_telegram_user_ids=""))

    # Blank allowlist rejects even validly-signed Telegram Mini App initData with 403
    bot_tok = "123456:test-bot-token"
    payload = {
        "auth_date": str(int(time.time())),
        "user": json.dumps({"id": 1001, "first_name": "Shreyansh"}),
    }
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(payload.items()))
    sk = hmac.new(b"WebAppData", bot_tok.encode(), hashlib.sha256).digest()
    payload["hash"] = hmac.new(sk, dcs.encode(), hashlib.sha256).hexdigest()
    with pytest.raises(HTTPException) as exc_tg:
        verify_telegram_init_data(urlencode(payload), bot_tok, set())
    assert exc_tg.value.status_code == 403

    sb_auth = FakeSupabase({"app_users": []})
    sb_mock = MagicMock()
    sb_mock.auth.get_user.return_value = SimpleNamespace(user=SimpleNamespace(email="intruder@gmail.com", user_metadata={}))
    sb_mock.table = sb_auth.table
    with patch("app.auth.get_supabase_admin", return_value=sb_mock):
        with pytest.raises(Exception) as exc_sup:
            verify_supabase_bearer_token("tok-123", Settings(allowed_emails=""))
        assert getattr(exc_sup.value, "status_code", None) == 403

    # Blank webhook/cron secrets fail closed (403); inactive or missing people row gets 403 across all 4 portals
    sb_users = _make_p0_sb()
    sb_users.store["people"].append(
        {
            "id": "p-inactive",
            "full_name": "Inactive Operator",
            "email": "inactive@workshop.test",
            "can_login_prod": True,
            "can_login_munim": True,
            "can_login_attendance": True,
            "is_active": False,
        }
    )

    app.dependency_overrides[get_settings] = lambda: Settings(telegram_webhook_secret="", cron_auth_secret="", allowed_telegram_user_ids="")
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.post("/telegram/webhook", json={"update_id": 1})).status_code == 403
            assert (await client.post("/tasks/telegram-worker", json={})).status_code == 403
            assert (await client.post("/tasks/goal-retry", json={"goal_id": "g"})).status_code == 403
            assert (await client.post("/cron/morning-brief")).status_code == 403
            assert (await client.post("/cron/nightly-sync")).status_code == 403
            assert (await client.post("/cron/sweep-telegram-buffer")).status_code == 403

            for ident in ("missing@workshop.test", "inactive@workshop.test"):
                app.dependency_overrides[get_current_user] = lambda i=ident: CurrentUser(
                    auth_type="supabase", identifier=i, display_name="Test"
                )
                with patch("app.routers.domains.get_supabase_admin", return_value=sb_users):
                    assert (await client.get("/api/production/overview")).status_code == 403
                    assert (await client.get("/api/inventory/overview")).status_code == 403
                    assert (await client.get("/api/munim/overview")).status_code == 403
                    assert (await client.get("/api/attendance/month")).status_code == 403
    finally:
        app.dependency_overrides.clear()
