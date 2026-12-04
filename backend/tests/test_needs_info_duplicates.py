"""Tests for Needs Info trigger context, approver metadata, and strict 4-source duplicate tagging."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.config import Settings, get_settings
from app.main import app
from app.services import agent_core
from app.services.needs_info_duplicates import enrich_needs_info_rows, enrich_needs_info_rows_local
from tests.conftest import FakeSupabase


def _iso_days_ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def _base_sb() -> FakeSupabase:
    return FakeSupabase(
        {
            "people": [
                {
                    "id": "p-shreyansh",
                    "full_name": "Shreyansh",
                    "person_type": "operator",
                    "email": "shreyansh@example.com",
                    "aliases": [],
                    "can_login_prod": True,
                    "can_login_munim": True,
                    "is_active": True,
                },
                {
                    "id": "p-ansh",
                    "full_name": "Ansh",
                    "person_type": "operator",
                    "email": "prodonly@example.com",
                    "aliases": ["Ansh Ji"],
                    "can_login_prod": True,
                    "can_login_munim": False,
                    "is_active": True,
                },
                {
                    "id": "p-lalit",
                    "full_name": "Lalit Ji",
                    "person_type": "salaried_karigar",
                    "aliases": ["Lalit"],
                    "is_active": True,
                },
            ],
            "vendors": [
                {
                    "id": "v-jp",
                    "canonical_name": "J.P. Minerals",
                    "aliases": ["JP Minerals"],
                    "is_active": True,
                },
                {
                    "id": "v-vista",
                    "canonical_name": "Vista Industries",
                    "aliases": ["Vista"],
                    "is_active": True,
                },
            ],
            "customers": [
                {
                    "id": "c-ambure",
                    "full_name": "Ambure Ji",
                    "aliases": ["Ambure"],
                    "is_active": True,
                }
            ],
            "payment_accounts": [
                {
                    "id": "acc-axis",
                    "code": "axis",
                    "display_name": "Axis Bank",
                    "aliases": ["axis"],
                    "is_active": True,
                },
                {
                    "id": "acc-cash",
                    "code": "cash_galla",
                    "display_name": "Cash Galla",
                    "aliases": ["cash", "cash galla"],
                    "is_active": True,
                },
            ],
            "projects": [],
            "agent_goals": [],
            "inventory_movements": [],
            "historical_archive": [],
            "v_needs_info_queue": [],
        }
    )


@pytest.mark.asyncio
async def test_confirm_goal_records_approver_metadata():
    sb = _base_sb()
    sb.store["agent_goals"].append(
        {
            "id": "g-exec",
            "owner_person_id": "p-ansh",
            "status": "awaiting_confirmation",
            "domain_scope": "munim",
            "goal_type": "financial_txn",
            "summary_title": "Expense ₹5,000",
            "collected_slots": {
                "operation_kind": "expense",
                "amount_inr": 5000.0,
                "party_name": "Lalit Ji",
                "payment_account_code": "axis",
                "payment_account_id": "acc-axis",
            },
            "steps": [
                {
                    "step_index": 0,
                    "target": "zoho",
                    "operation": "expense",
                    "status": "pending",
                    "retry_count": 0,
                }
            ],
            "metadata": {},
        }
    )

    with patch(
        "app.services.step_executors.execute_munim_financial_step",
        AsyncMock(return_value={"ok": True, "receipt": "Saved", "reference_number": "MUNIM-GEXEC-S0"}),
    ):
        out = await agent_core.confirm_and_execute_goal(
            sb,
            goal_id="g-exec",
            actor_person_id="p-shreyansh",
            actor_label="Shreyansh",
            source_channel="web",
        )

    assert out["status"] == "completed"
    saved = sb.store["agent_goals"][0]
    assert saved["metadata"]["approved_by_person_id"] == "p-shreyansh"
    assert saved["metadata"]["approved_by_name"] == "Shreyansh"


@pytest.mark.asyncio
async def test_needs_info_api_context_and_strict_invoice_matches():
    sb = _base_sb()
    created_open = _iso_days_ago(0)
    sb.store["agent_goals"].append(
        {
            "id": "g-done-inv",
            "owner_person_id": "p-ansh",
            "domain_scope": "inventory",
            "goal_type": "inventory_load",
            "status": "completed",
            "summary_title": "Inventory Load (1 line)",
            "collected_slots": {
                "party_name": "Vista Industries",
                "vendor_id": "v-vista",
                "invoice_no": "INV/5836",
                "txn_date": (datetime.now(timezone.utc) - timedelta(days=20)).date().isoformat(),
                "inventory_lines_json": json.dumps([{"material_name": "Sheet", "quantity": 2, "total_inr": 7316}]),
            },
            "metadata": {"approved_by_name": "Shreyansh"},
            "created_at": _iso_days_ago(20),
            "resolved_at": _iso_days_ago(20),
        }
    )
    sb.store["inventory_movements"].extend(
        [
            {
                "id": "im-undone",
                "batch_id": "b-undone",
                "vendor_id": "v-jp",
                "invoice_no": "UNDONE-99",
                "total_inr": 4400.0,
                "is_undone": True,
                "actor_person_id": "p-ansh",
                "created_at": _iso_days_ago(15),
            },
            {
                "id": "im-live",
                "batch_id": "b-live",
                "vendor_id": "v-jp",
                "invoice_no": "JP-2026-77",
                "total_inr": 12000.0,
                "is_undone": False,
                "actor_person_id": "p-ansh",
                "material_label": "19mm Ply",
                "created_at": _iso_days_ago(18),
            },
        ]
    )
    sb.store["historical_archive"].append(
        {
            "id": "arch-1",
            "party_name": "Vista Industries",
            "invoice_no": "ARC-8801",
            "amount_inr": 9500.0,
            "doc_date": (datetime.now(timezone.utc) - timedelta(days=25)).date().isoformat(),
            "created_at": _iso_days_ago(25),
        }
    )
    sb.store["v_needs_info_queue"] = [
        {
            "goal_id": "g-open-inv-goal",
            "owner_person_id": "p-shreyansh",
            "owner_name": "Shreyansh",
            "source_channel": "telegram",
            "domain_scope": "inventory",
            "goal_type": "inventory_load",
            "status": "awaiting_confirmation",
            "summary_title": "Vista Bill",
            "collected_slots": {
                "party_name": "Vista",
                "invoice_no": "INV-5836",
                "txn_date": datetime.now(timezone.utc).date().isoformat(),
                "inventory_lines_json": json.dumps([{"material_name": "Sheet", "quantity": 2, "total_inr": 7316}]),
            },
            "created_at": created_open,
        },
        {
            "goal_id": "g-open-undone",
            "owner_name": "Ansh",
            "source_channel": "telegram",
            "domain_scope": "inventory",
            "goal_type": "inventory_load",
            "status": "awaiting_confirmation",
            "summary_title": "Undone Check",
            "collected_slots": {"party_name": "JP Minerals", "invoice_no": "UNDONE-99", "amount_inr": 4400.0},
            "created_at": created_open,
        },
        {
            "goal_id": "g-open-mov",
            "owner_name": "Ansh",
            "source_channel": "web_command_bar",
            "domain_scope": "inventory",
            "goal_type": "inventory_load",
            "status": "awaiting_confirmation",
            "summary_title": "JP Stock",
            "collected_slots": {"party_name": "JP Minerals", "invoice_no": "JP202677", "amount_inr": 12000.0},
            "created_at": created_open,
        },
        {
            "goal_id": "g-open-arch",
            "owner_name": "Ansh",
            "source_channel": "telegram",
            "domain_scope": "munim",
            "goal_type": "supplier_bill",
            "status": "awaiting_confirmation",
            "summary_title": "Archive Bill",
            "collected_slots": {"party_name": "Vista Industries", "invoice_no": "ARC8801", "amount_inr": 9500.0},
            "created_at": created_open,
        },
        {
            "goal_id": "g-open-zoho",
            "owner_name": "Shreyansh",
            "source_channel": "telegram",
            "domain_scope": "munim",
            "goal_type": "supplier_bill",
            "status": "awaiting_confirmation",
            "summary_title": "Zoho Bill Match",
            "collected_slots": {"party_name": "Vista Industries", "invoice_no": "Z-9910", "amount_inr": 6200.0},
            "created_at": created_open,
        },
        {
            "goal_id": "g-other-vendor-101",
            "owner_name": "Shreyansh",
            "source_channel": "telegram",
            "domain_scope": "munim",
            "goal_type": "supplier_bill",
            "status": "awaiting_confirmation",
            "summary_title": "Other Vendor 101",
            "collected_slots": {"party_name": "Other Hardware", "invoice_no": "101", "amount_inr": 500.0},
            "created_at": created_open,
        },
        {
            "goal_id": "g-vista-101",
            "owner_name": "Ansh",
            "source_channel": "telegram",
            "domain_scope": "munim",
            "goal_type": "supplier_bill",
            "status": "awaiting_confirmation",
            "summary_title": "Vista 101",
            "collected_slots": {"party_name": "Vista", "invoice_no": "101", "amount_inr": 500.0},
            "created_at": created_open,
        },
    ]

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        auth_type="supabase", identifier="shreyansh@example.com", display_name="Shreyansh"
    )
    fake_zoho_ledger = [
        {
            "id": "zb-1",
            "date": (datetime.now(timezone.utc) - timedelta(days=19)).date().isoformat(),
            "entry_type": "bill",
            "direction": "bill",
            "amount_inr": 6200.0,
            "party_name": "Vista Industries",
            "doc_number": "Z-9910",
            "description": "Bill #Z-9910",
            "reference_number": "Z-9910",
        }
    ]
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with (
                patch("app.routers.domains.get_supabase_admin", return_value=sb),
                patch("app.services.zoho.get_settings", return_value=Settings(zoho_org_id="o", zoho_client_id="c", zoho_client_secret="s", zoho_refresh_token="r")),
                patch("app.services.zoho.list_recent_ledger_transactions", AsyncMock(return_value=fake_zoho_ledger)),
            ):
                resp = await client.get("/api/agent/needs-info?include_zoho=1")
                assert resp.status_code == 200
                rows = {r["goal_id"]: r for r in resp.json()}
    finally:
        app.dependency_overrides.clear()

    assert rows["g-open-inv-goal"]["owner_name"] == "Shreyansh"
    assert rows["g-open-inv-goal"]["source_channel"] == "telegram"
    assert rows["g-open-inv-goal"]["created_at"] == created_open
    assert rows["g-open-inv-goal"]["possible_duplicate"]["source"] == "completed_goal"
    assert rows["g-open-inv-goal"]["possible_duplicate"]["matched_by"] == "Shreyansh"
    assert rows["g-open-inv-goal"]["possible_duplicate"]["matched_by_role"] == "approved"

    assert rows["g-open-undone"]["possible_duplicate"] is None
    assert rows["g-open-mov"]["possible_duplicate"]["source"] == "inventory_movement"
    assert rows["g-open-arch"]["possible_duplicate"]["source"] == "historical_archive"
    assert rows["g-open-zoho"]["possible_duplicate"]["source"] == "zoho_books"
    assert rows["g-other-vendor-101"]["possible_duplicate"] is None
    assert rows["g-vista-101"]["possible_duplicate"] is None


def test_strict_party_amount_window_and_direction_rules():
    sb = _base_sb()
    today = datetime.now(timezone.utc).date()
    sb.store["agent_goals"].extend(
        [
            {
                "id": "g-done-5d",
                "owner_person_id": "p-shreyansh",
                "domain_scope": "munim",
                "goal_type": "financial_txn",
                "status": "completed",
                "summary_title": "Expense: J.P. Minerals",
                "collected_slots": {
                    "operation_kind": "expense",
                    "party_name": "J.P. Minerals",
                    "vendor_id": "v-jp",
                    "amount_inr": 15000.0,
                    "txn_date": (today - timedelta(days=5)).isoformat(),
                },
                "metadata": {"approved_by_name": "Shreyansh"},
                "created_at": _iso_days_ago(5),
            },
            {
                "id": "g-done-9d",
                "owner_person_id": "p-shreyansh",
                "domain_scope": "munim",
                "goal_type": "financial_txn",
                "status": "completed",
                "summary_title": "Expense: Lalit Ji",
                "collected_slots": {
                    "operation_kind": "expense",
                    "party_name": "Lalit Ji",
                    "person_id": "p-lalit",
                    "amount_inr": 8000.0,
                    "txn_date": (today - timedelta(days=9)).isoformat(),
                },
                "metadata": {},
                "created_at": _iso_days_ago(9),
            },
        ]
    )

    open_rows = [
        {
            "goal_id": "g-alias-match",
            "owner_name": "Ansh",
            "source_channel": "telegram",
            "domain_scope": "munim",
            "goal_type": "financial_txn",
            "status": "awaiting_confirmation",
            "summary_title": "JP Minerals 15k",
            "collected_slots": {"operation_kind": "expense", "party_name": "JP Minerals", "amount_inr": 15000.0, "txn_date": today.isoformat()},
            "created_at": _iso_days_ago(0),
        },
        {
            "goal_id": "g-amt-diff",
            "owner_name": "Ansh",
            "source_channel": "telegram",
            "domain_scope": "munim",
            "goal_type": "financial_txn",
            "status": "awaiting_confirmation",
            "summary_title": "JP Minerals 15005",
            "collected_slots": {"operation_kind": "expense", "party_name": "JP Minerals", "amount_inr": 15005.0, "txn_date": today.isoformat()},
            "created_at": _iso_days_ago(0),
        },
        {
            "goal_id": "g-opposite-dir",
            "owner_name": "Ansh",
            "source_channel": "telegram",
            "domain_scope": "munim",
            "goal_type": "financial_txn",
            "status": "awaiting_confirmation",
            "summary_title": "Receipt JP 15k",
            "collected_slots": {"operation_kind": "customer_receipt", "party_name": "JP Minerals", "amount_inr": 15000.0, "txn_date": today.isoformat()},
            "created_at": _iso_days_ago(0),
        },
        {
            "goal_id": "g-outside-7d",
            "owner_name": "Ansh",
            "source_channel": "telegram",
            "domain_scope": "munim",
            "goal_type": "financial_txn",
            "status": "awaiting_confirmation",
            "summary_title": "Lalit 8k",
            "collected_slots": {"operation_kind": "expense", "party_name": "Lalit Ji", "amount_inr": 8000.0, "txn_date": today.isoformat()},
            "created_at": _iso_days_ago(0),
        },
    ]

    res = {r["goal_id"]: r for r in enrich_needs_info_rows_local(sb, open_rows, can_munim=True)}
    assert res["g-alias-match"]["possible_duplicate"]["source"] == "completed_goal"
    assert res["g-amt-diff"]["possible_duplicate"] is None
    assert res["g-opposite-dir"]["possible_duplicate"] is None
    assert res["g-outside-7d"]["possible_duplicate"] is None


@pytest.mark.asyncio
async def test_open_vs_open_float_transfer_and_production_matches():
    sb = _base_sb()
    today = datetime.now(timezone.utc).date()
    sb.store["projects"].append(
        {
            "id": "prj-sharma",
            "project_code": "PRJ-99",
            "customer_name": "Sharma Ji",
            "site_area_landmark": "Jaipur",
            "created_at": _iso_days_ago(3),
        }
    )
    sb.store["agent_goals"].append(
        {
            "id": "g-stage-done",
            "owner_person_id": "p-shreyansh",
            "domain_scope": "production",
            "goal_type": "stage_update",
            "status": "completed",
            "summary_title": "Move Kitchen -> Execution",
            "project_id": "prj-sharma",
            "collected_slots": {
                "operation_kind": "item_upsert_or_move",
                "project_id": "prj-sharma",
                "item_name": "Kitchen",
                "to_stage": "at_site",
            },
            "metadata": {"approved_by_name": "Shreyansh"},
            "created_at": _iso_days_ago(2),
        }
    )

    open_rows = [
        {
            "goal_id": "g-open-a",
            "owner_name": "Ansh",
            "source_channel": "telegram",
            "domain_scope": "munim",
            "goal_type": "financial_txn",
            "status": "awaiting_confirmation",
            "summary_title": "Lalit Advance",
            "collected_slots": {"operation_kind": "expense", "party_name": "Lalit Ji", "amount_inr": 3500.0, "txn_date": today.isoformat()},
            "created_at": _iso_days_ago(1),
        },
        {
            "goal_id": "g-open-b",
            "owner_name": "Shreyansh",
            "source_channel": "web_command_bar",
            "domain_scope": "munim",
            "goal_type": "financial_txn",
            "status": "gathering_info",
            "summary_title": "Lalit Advance Retry",
            "collected_slots": {"operation_kind": "expense", "party_name": "Lalit", "amount_inr": 3500.0, "txn_date": today.isoformat()},
            "created_at": _iso_days_ago(0),
        },
        {
            "goal_id": "g-xfer-same",
            "owner_name": "Shreyansh",
            "source_channel": "telegram",
            "domain_scope": "munim",
            "goal_type": "float_transfer",
            "status": "awaiting_confirmation",
            "summary_title": "Transfer 10k",
            "collected_slots": {
                "operation_kind": "float_transfer",
                "amount_inr": 10000.0,
                "payment_account_code": "axis",
                "to_payment_account_code": "cash_galla",
                "txn_date": today.isoformat(),
            },
            "created_at": _iso_days_ago(0),
        },
        {
            "goal_id": "g-xfer-diff",
            "owner_name": "Shreyansh",
            "source_channel": "telegram",
            "domain_scope": "munim",
            "goal_type": "float_transfer",
            "status": "awaiting_confirmation",
            "summary_title": "Transfer 9k",
            "collected_slots": {
                "operation_kind": "float_transfer",
                "amount_inr": 9000.0,
                "payment_account_code": "axis",
                "to_payment_account_code": "cash_galla",
                "txn_date": today.isoformat(),
            },
            "created_at": _iso_days_ago(0),
        },
        {
            "goal_id": "g-lead-dup",
            "owner_name": "Ansh",
            "source_channel": "telegram",
            "domain_scope": "production",
            "goal_type": "new_lead",
            "status": "gathering_info",
            "summary_title": "New Lead: Sharma Ji",
            "collected_slots": {"operation_kind": "new_lead", "full_name": "Sharma Ji", "area_landmark": "Jaipur"},
            "created_at": _iso_days_ago(0),
        },
        {
            "goal_id": "g-stage-dup",
            "owner_name": "Ansh",
            "source_channel": "telegram",
            "domain_scope": "production",
            "goal_type": "stage_update",
            "status": "awaiting_confirmation",
            "summary_title": "Kitchen At Site",
            "project_id": "prj-sharma",
            "collected_slots": {
                "operation_kind": "item_upsert_or_move",
                "project_id": "prj-sharma",
                "item_name": "Kitchen",
                "to_stage": "at_site",
            },
            "created_at": _iso_days_ago(0),
        },
    ]

    zoho_mod = MagicMock()
    zoho_mod.get_settings.return_value = Settings(zoho_org_id="o", zoho_client_id="c", zoho_client_secret="s", zoho_refresh_token="r")
    zoho_mod.list_recent_ledger_transactions = AsyncMock(
        return_value=[
            {
                "id": "zt-1",
                "date": (today - timedelta(days=1)).isoformat(),
                "entry_type": "float_transfer",
                "direction": "transfer",
                "amount_inr": 10000.0,
                "account_name": "Axis Bank",
                "offset_account_name": "Cash Galla",
                "party_name": "",
                "description": "Transfer -> Cash Galla",
                "reference_number": "",
            }
        ]
    )

    enriched = await enrich_needs_info_rows(sb, open_rows, can_munim=True, include_zoho=True, zoho_module=zoho_mod)
    by_id = {r["goal_id"]: r for r in enriched}
    assert by_id["g-open-a"]["possible_duplicate"]["source"] == "open_goal"
    assert by_id["g-open-a"]["possible_duplicate"]["matched_id"] == "g-open-b"
    assert by_id["g-open-b"]["possible_duplicate"]["matched_id"] == "g-open-a"
    assert by_id["g-xfer-same"]["possible_duplicate"]["source"] == "zoho_books"
    assert by_id["g-xfer-diff"]["possible_duplicate"] is None
    assert by_id["g-lead-dup"]["possible_duplicate"]["source"] == "project"
    assert by_id["g-stage-dup"]["possible_duplicate"]["source"] == "completed_goal"


@pytest.mark.asyncio
async def test_rbac_fail_open_and_completed_zoho_dedup():
    sb = _base_sb()
    today = datetime.now(timezone.utc).date()
    completed_id = "11111111-2222-3333-4444-555555555555"
    sb.store["agent_goals"].append(
        {
            "id": completed_id,
            "owner_person_id": "p-shreyansh",
            "domain_scope": "munim",
            "goal_type": "financial_txn",
            "status": "completed",
            "summary_title": "Expense: Vista",
            "collected_slots": {
                "operation_kind": "expense",
                "party_name": "Vista Industries",
                "vendor_id": "v-vista",
                "amount_inr": 2500.0,
                "txn_date": today.isoformat(),
            },
            "metadata": {"approved_by_name": "Shreyansh"},
            "created_at": _iso_days_ago(0),
        }
    )
    sb.store["v_needs_info_queue"] = [
        {
            "goal_id": "g-munim-dup",
            "owner_name": "Ansh",
            "source_channel": "telegram",
            "domain_scope": "munim",
            "goal_type": "financial_txn",
            "status": "awaiting_confirmation",
            "summary_title": "Vista 2500",
            "collected_slots": {"operation_kind": "expense", "party_name": "Vista", "amount_inr": 2500.0, "txn_date": today.isoformat()},
            "created_at": _iso_days_ago(0),
        },
        {
            "goal_id": "g-prod-item",
            "owner_name": "Ansh",
            "source_channel": "telegram",
            "domain_scope": "production",
            "goal_type": "financial_txn",
            "status": "awaiting_confirmation",
            "summary_title": "Prod Vista 2500",
            "collected_slots": {"operation_kind": "expense", "party_name": "Vista", "amount_inr": 2500.0, "txn_date": today.isoformat()},
            "created_at": _iso_days_ago(0),
        },
    ]

    # 1. Production-only user must never trigger Zoho or see Munim completed goal matches
    prod_zoho_mock = AsyncMock(return_value=[])
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        auth_type="supabase", identifier="prodonly@example.com", display_name="Ansh"
    )
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with (
                patch("app.routers.domains.get_supabase_admin", return_value=sb),
                patch("app.services.zoho.get_settings", return_value=Settings(zoho_org_id="o", zoho_client_id="c", zoho_client_secret="s", zoho_refresh_token="r")),
                patch("app.services.zoho.list_recent_ledger_transactions", prod_zoho_mock),
            ):
                r = await client.get("/api/agent/needs-info?include_zoho=1")
                assert r.status_code == 200
                data = r.json()
                assert [x["goal_id"] for x in data] == ["g-prod-item"]
                assert data[0]["possible_duplicate"] is None
                assert prod_zoho_mock.call_count == 0
    finally:
        app.dependency_overrides.clear()

    # 2. Zoho error fails open gracefully while preserving local match
    zoho_err_mod = MagicMock()
    zoho_err_mod.get_settings.return_value = Settings(zoho_org_id="o", zoho_client_id="c", zoho_client_secret="s", zoho_refresh_token="r")
    zoho_err_mod.list_recent_ledger_transactions = AsyncMock(side_effect=RuntimeError("Zoho timeout"))
    out_err = await enrich_needs_info_rows(
        sb, [sb.store["v_needs_info_queue"][0]], can_munim=True, include_zoho=True, zoho_module=zoho_err_mod
    )
    assert out_err[0]["possible_duplicate"]["source"] == "completed_goal"
    assert out_err[0]["possible_duplicate"]["matched_by"] == "Shreyansh"

    # 3. Completed goal + matching Zoho entry collapse into 1 hit (preserving approver name)
    zoho_dup_mod = MagicMock()
    zoho_dup_mod.get_settings.return_value = Settings(zoho_org_id="o", zoho_client_id="c", zoho_client_secret="s", zoho_refresh_token="r")
    zoho_dup_mod.list_recent_ledger_transactions = AsyncMock(
        return_value=[
            {
                "id": "zx-1",
                "date": today.isoformat(),
                "entry_type": "expense",
                "direction": "out",
                "amount_inr": 2500.0,
                "party_name": "Vista Industries",
                "reference_number": "MUNIM-1111111122223333-S0",
                "description": "Vista Industries",
            }
        ]
    )
    out_dedup = await enrich_needs_info_rows(
        sb, [sb.store["v_needs_info_queue"][0]], can_munim=True, include_zoho=True, zoho_module=zoho_dup_mod
    )
    assert out_dedup[0]["possible_duplicate"]["source"] == "completed_goal"
    assert out_dedup[0]["possible_duplicate"]["match_count"] == 1
    assert out_dedup[0]["possible_duplicate"]["matched_by"] == "Shreyansh"
