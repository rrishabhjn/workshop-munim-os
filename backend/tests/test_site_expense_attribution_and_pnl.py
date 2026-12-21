"""Tests for Per-Site Expense Attribution, Running Vendor Pools, COGS Reclass Journals & Site P&L."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
import pytest

from app.auth import CurrentUser, get_current_user
from app.main import app
from app.services import site_expense_ai, step_executors, zoho
from app.services.agent_core import financial_amendments
from tests.conftest import FakeSupabase

_MIGRATION_017 = Path(__file__).resolve().parents[2] / "supabase/migrations/017_site_expense_allocations.sql"
_MIGRATION_018 = Path(__file__).resolve().parents[2] / "supabase/migrations/018_vendor_tracks_inventory.sql"


def _seed_site_pnl_sb() -> FakeSupabase:
    return FakeSupabase(
        {
            "people": [
                {
                    "id": "p-owner",
                    "full_name": "Shreyansh",
                    "email": "owner@example.com",
                    "person_type": "operator",
                    "can_login_prod": True,
                    "can_login_munim": True,
                    "can_login_attendance": True,
                    "is_active": True,
                },
                {
                    "id": "p-prod",
                    "full_name": "Ansh",
                    "email": "prod@example.com",
                    "person_type": "operator",
                    "can_login_prod": True,
                    "can_login_munim": False,
                    "can_login_attendance": False,
                    "is_active": True,
                },
                {
                    "id": "p-worker",
                    "full_name": "Lalit Ji",
                    "person_type": "salaried_karigar",
                    "is_active": True,
                },
            ],
            "payment_accounts": [
                {
                    "id": "acc-cash",
                    "code": "cash_galla",
                    "display_name": "Cash Galla",
                    "account_kind": "cash_galla",
                    "aliases": ["cash"],
                    "is_active": True,
                },
                {
                    "id": "acc-axis",
                    "code": "axis",
                    "display_name": "Axis Bank",
                    "account_kind": "bank",
                    "aliases": ["axis"],
                    "is_active": True,
                },
            ],
            "vendors": [
                {
                    "id": "v-ramesh",
                    "canonical_name": "Ramesh Painter",
                    "vendor_kind": "contractor",
                    "specialty": "Painting & Polishing",
                    "aliases": ["Ramesh"],
                    "is_active": True,
                },
                {
                    "id": "v-glass",
                    "canonical_name": "Mahalaxmi Glass",
                    "vendor_kind": "supplier",
                    "specialty": "Custom Glass",
                    "aliases": [],
                    "is_active": True,
                },
            ],
            "projects": [
                {
                    "id": "prj-sharma",
                    "project_code": "PRJ-104",
                    "customer_name": "Vikas Sharma",
                    "site_area_landmark": "Jaipur",
                    "project_type": "customer",
                    "status": "active",
                    "pipeline_stage": "execution",
                    "payment_stage": "advance_in",
                    "quoted_total": 1000000.0,
                    "paid_cache_inr": 400000.0,
                    "cost_cache_inr": 0.0,
                    "zoho_bills_cache": 0.0,
                    "zoho_invoiced_cache": 0.0,
                },
                {
                    "id": "prj-mehta",
                    "project_code": "PRJ-108",
                    "customer_name": "Anil Mehta",
                    "site_area_landmark": "Ajmer",
                    "project_type": "customer",
                    "status": "completed",
                    "pipeline_stage": "completed",
                    "payment_stage": "payment_complete",
                    "quoted_total": 500000.0,
                    "paid_cache_inr": 500000.0,
                    "cost_cache_inr": 0.0,
                    "zoho_bills_cache": 0.0,
                    "zoho_invoiced_cache": 0.0,
                },
            ],
            "project_items": [],
            "inventory_movements": [
                {
                    "id": "im-1",
                    "project_id": "prj-sharma",
                    "movement_type": "customer_attribution",
                    "material_label": "18mm HDHMR Ply",
                    "qty_delta": -10.0,
                    "unit": "sheets",
                    "total_inr": 18000.0,
                    "zoho_txn_id": "z-inv-1",
                    "zoho_reference_number": "INV-MANAGED-1",
                    "is_undone": False,
                    "created_at": "2026-11-10T10:00:00Z",
                }
            ],
            "labor_allocations": [
                {
                    "id": "la-1",
                    "person_id": "p-worker",
                    "project_id": "prj-sharma",
                    "allocation_date": "2026-11-15",
                    "days": 4.0,
                    "extra_hours": 0.0,
                    "total_inr": 6000.0,
                    "zoho_reference_number": "LAB-1",
                    "is_undone": False,
                }
            ],
            "expense_allocations": [],
        }
    )


def test_migration_017_security_and_hygiene():
    sql = _MIGRATION_017.read_text(encoding="utf-8")
    sql_no_comments = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    assert "CREATE TABLE IF NOT EXISTS public.expense_allocations" in sql_no_comments
    assert "ENABLE ROW LEVEL SECURITY" in sql_no_comments
    assert "SECURITY DEFINER" not in sql_no_comments.upper()
    assert "CREATE TYPE" not in sql_no_comments.upper()
    assert "WITH (security_invoker = true)" in sql_no_comments
    assert "p.can_login_munim = TRUE" in sql_no_comments
    assert "FOR UPDATE TO authenticated" in sql_no_comments
    assert "USING (" in sql_no_comments and "WITH CHECK (" in sql_no_comments
    assert "expense_allocations_project_overhead_check" in sql_no_comments
    assert "zoho_reference_number TEXT UNIQUE" in sql_no_comments
    assert "deal_margin_inr" in sql_no_comments and "cash_position_inr" in sql_no_comments


@pytest.mark.asyncio
async def test_vendor_payment_does_not_bump_cost_cache():
    sb = _seed_site_pnl_sb()
    with patch.object(
        zoho,
        "push_management_entry_to_zoho",
        new=AsyncMock(return_value={"ok": True, "stubbed": True, "zoho_type": "vendor_payment", "zoho_id": "vp-1"}),
    ):
        res = await step_executors.execute_munim_financial_step(
            sb,
            goal_id="g-vp-1",
            step_index=0,
            entry_kind="vendor_payment",
            amount_inr=25000.0,
            payment_account_id="acc-axis",
            party_name="Ramesh Painter",
            project_id="prj-sharma",
        )
    assert res["ok"] is True
    assert sb.store["projects"][0]["cost_cache_inr"] == 0.0
    assert sb.store["expense_allocations"] == []


@pytest.mark.asyncio
async def test_upfront_multi_site_split_and_undo():
    sb = _seed_site_pnl_sb()
    slots = {
        "operation_kind": "expense",
        "amount_inr": 4000.0,
        "site_splits": [
            {"customer_name": "Vikas Sharma", "amount_inr": 2500.0},
            {"customer_name": "Anil Mehta", "amount_inr": 1500.0},
        ],
    }
    site_expense_ai.resolve_site_splits_slot(
        sb,
        slots,
        lambda db, h: "prj-sharma" if "sharma" in (h or "").lower() else ("prj-mehta" if "mehta" in (h or "").lower() else None),
    )
    assert len(slots["site_splits"]) == 2
    assert slots["project_id"] is None
    confirm_txt = site_expense_ai.format_site_splits_confirm_block(sb, slots)
    assert "PRJ-104" in confirm_txt and "PRJ-108" in confirm_txt

    with patch.object(
        zoho,
        "push_management_entry_to_zoho",
        new=AsyncMock(
            return_value={
                "ok": True,
                "stubbed": True,
                "zoho_type": "expense",
                "zoho_id": "exp-split-1",
                "cost_bucket": "transport",
            }
        ),
    ):
        exec_res = await step_executors.execute_munim_financial_step(
            sb,
            goal_id="g-split-1",
            step_index=0,
            entry_kind="expense",
            amount_inr=4000.0,
            payment_account_id="acc-cash",
            party_name="Tempo Bhada",
            expense_category="transport_freight",
            site_splits=slots["site_splits"],
        )
    assert exec_res["ok"] is True
    assert len(sb.store["expense_allocations"]) == 2
    assert sb.store["projects"][0]["cost_cache_inr"] == 2500.0
    assert sb.store["projects"][1]["cost_cache_inr"] == 1500.0
    assert len(exec_res["project_undo_snapshots"]) == 2

    # Same-day undo reverts BOTH sites + marks allocation rows undone
    fake_goal = {"steps": [{"operation": "expense", "result": exec_res}]}
    with patch.object(zoho, "delete_zoho_financial_entry", new=AsyncMock(return_value={"ok": True})):
        reverted, errs = await financial_amendments.undo_zoho_steps_and_project_snapshots(sb, fake_goal)
    assert not errs
    assert sb.store["projects"][0]["cost_cache_inr"] == 0.0
    assert sb.store["projects"][1]["cost_cache_inr"] == 0.0
    assert all(r["is_undone"] is True for r in sb.store["expense_allocations"])
    assert any("allocation" in x.lower() for x in reverted)


def test_equal_split_resolution():
    sb = _seed_site_pnl_sb()
    slots = {
        "operation_kind": "expense",
        "amount_inr": 1000.0,
        "site_splits": [
            {"project_id": "prj-sharma", "split_equally": True},
            {"project_id": "prj-mehta", "split_equally": True},
            {"project_id": "prj-sharma", "split_equally": True},
        ],
    }
    site_expense_ai.resolve_site_splits_slot(sb, slots, lambda db, h: h)
    amts = [s["amount_inr"] for s in slots["site_splits"]]
    assert sum(amts) == 1000.0
    assert amts == [333.33, 333.33, 333.34]


@pytest.mark.asyncio
async def test_running_vendor_pool_allocate_cap_overhead_and_void():
    sb = _seed_site_pnl_sb()
    fake_txns = {
        "expense": [
            {"id": "e1", "date": "2026-11-01", "entry_type": "expense", "amount_inr": 10000.0, "account_name": "Axis Bank", "category_or_offset": "Subcontractor", "party_name": "Ramesh Painter", "description": "Painter advance"},
            {"id": "e2", "date": "2026-11-12", "entry_type": "expense", "amount_inr": 15000.0, "account_name": "Axis Bank", "category_or_offset": "Subcontractor", "party_name": "Ramesh", "description": "Running payout"},
            {"id": "e3", "date": "2026-11-20", "entry_type": "expense", "amount_inr": 2500.0, "account_name": "Cash Galla", "category_or_offset": "Transportation Expense", "party_name": "Tempo Bhada", "description": "Tempo delivery"},
            {"id": "e-inv", "date": "2026-11-10", "entry_type": "expense", "amount_inr": 18000.0, "account_name": "Axis Bank", "category_or_offset": "Materials", "party_name": "RP Wood", "description": "Ply load", "reference_number": "INV-MANAGED-1"},
            {"id": "e-sal", "date": "2026-11-25", "entry_type": "expense", "amount_inr": 20000.0, "account_name": "Axis Bank", "category_or_offset": "Salaries and Employee Wages", "party_name": "Lalit Ji", "description": "Monthly salary"},
            {"id": "e-rent", "date": "2026-11-05", "entry_type": "expense", "amount_inr": 30000.0, "account_name": "Axis Bank", "category_or_offset": "Rent Expense", "party_name": "Landlord", "description": "Godown rent"},
        ],
        "bill": [],
    }

    async def _fake_passbook(_sb, *, entry_type="", **_kw):
        return {"transactions": list(fake_txns.get(entry_type, []))}

    with patch.object(zoho, "query_ledger_passbook", side_effect=_fake_passbook):
        state = await step_executors.compute_assign_expenses_state(sb, date_from="2026-04-01", date_to="2026-12-21")
        assert len(state["running_vendors"]) == 1
        ramesh = state["running_vendors"][0]
        assert ramesh["vendor_id"] == "v-ramesh"
        assert ramesh["paid_fy_inr"] == 25000.0
        assert ramesh["unallocated_inr"] == 25000.0
        assert len(state["other_unassigned"]) == 1
        assert state["other_unassigned"][0]["id"] == "e3"
        assert state["unassigned_total_inr"] == 27500.0
        assert state["unallocated_overhead_fy_inr"] == 30000.0

        # Exceeding cap fails cleanly
        over = await step_executors.execute_site_expense_allocation_batch(
            sb,
            mode="vendor_pool",
            vendor_key="vid:v-ramesh",
            lines=[{"project_id": "prj-sharma", "amount_inr": 30000.0, "cost_bucket": "subcontractor"}],
            idempotency_key="idem-over-1",
        )
        assert over["ok"] is False and "only" in over["error"].lower()

        # Partial allocation leaves ₹10,000 in Ramesh's pool
        with patch.object(
            zoho,
            "post_site_expense_reclass_journal_to_zoho",
            new=AsyncMock(return_value={"ok": True, "stubbed": False, "zoho_id": "jrn-1"}),
        ):
            ok_alloc = await step_executors.execute_site_expense_allocation_batch(
                sb,
                mode="vendor_pool",
                vendor_key="vid:v-ramesh",
                lines=[
                    {"project_id": "prj-sharma", "amount_inr": 10000.0, "cost_bucket": "subcontractor"},
                    {"project_id": "prj-mehta", "amount_inr": 5000.0, "cost_bucket": "subcontractor"},
                ],
                idempotency_key="idem-ok-1",
                actor_person_id="p-owner",
            )
        assert ok_alloc["ok"] is True
        assert sb.store["projects"][0]["cost_cache_inr"] == 10000.0
        assert sb.store["projects"][1]["cost_cache_inr"] == 5000.0

        state_after = await step_executors.compute_assign_expenses_state(sb, date_from="2026-04-01", date_to="2026-12-21")
        assert state_after["running_vendors"][0]["unallocated_inr"] == 10000.0

        # Dismiss one-off Tempo as overhead
        oh_res = await step_executors.dismiss_expense_as_overhead(
            sb,
            mode="single_expense",
            zoho_source_type="expense",
            zoho_source_id="e3",
            party_name="Tempo Bhada",
            amount_inr=2500.0,
            idempotency_key="idem-oh-1",
        )
        assert oh_res["ok"] is True
        state_after_oh = await step_executors.compute_assign_expenses_state(sb, date_from="2026-04-01", date_to="2026-12-21")
        assert state_after_oh["other_unassigned"] == []
        assert state_after_oh["unallocated_overhead_fy_inr"] == 32500.0

        # Verify 5-bucket P&L overview
        pnl = step_executors.compute_site_pnl_overview(sb, status_filter="active")
        sharma = pnl["sites"][0]
        assert sharma["materials_inr"] == 18000.0
        assert sharma["labor_inr"] == 6000.0
        assert sharma["subcontractor_inr"] == 10000.0
        assert sharma["total_cost_inr"] == 34000.0
        assert sharma["deal_margin_inr"] == 966000.0

        # Void returns ₹15,000 straight back to Ramesh's pool & deletes Zoho journal
        with patch.object(zoho, "delete_zoho_financial_entry", new=AsyncMock(return_value={"ok": True})) as mock_del:
            void_res = await step_executors.void_site_expense_allocation(sb, batch_id_or_id=ok_alloc["batch_id"])
        assert void_res["ok"] is True
        mock_del.assert_awaited_once_with(zoho_id="jrn-1", zoho_type="journal")
        assert sb.store["projects"][0]["cost_cache_inr"] == 0.0
        state_final = await step_executors.compute_assign_expenses_state(sb, date_from="2026-04-01", date_to="2026-12-21")
        assert state_final["running_vendors"][0]["unallocated_inr"] == 25000.0


def test_passbook_site_badges_annotation():
    sb = _seed_site_pnl_sb()
    rows = [
        {"id": "e-r", "date": "2026-11-01", "entry_type": "expense", "amount_inr": 10000.0, "category_or_offset": "Subcontractor", "party_name": "Ramesh", "description": "advance"},
        {"id": "e-t", "date": "2026-11-02", "entry_type": "expense", "amount_inr": 2500.0, "category_or_offset": "Transportation Expense", "party_name": "Tempo Bhada", "description": ""},
        {"id": "e-i", "date": "2026-11-10", "entry_type": "expense", "amount_inr": 18000.0, "category_or_offset": "Materials", "party_name": "RP Wood", "reference_number": "INV-MANAGED-1", "description": ""},
        {"id": "e-s", "date": "2026-11-25", "entry_type": "expense", "amount_inr": 20000.0, "category_or_offset": "Salaries and Employee Wages", "party_name": "Lalit Ji", "description": ""},
    ]
    out = step_executors.annotate_passbook_rows_with_site_badges(sb, rows)
    assert out[0]["site_badge"]["status"] == "pool"
    assert out[0]["site_badge"]["can_assign"] is True
    assert out[1]["site_badge"]["status"] == "unassigned"
    assert out[2]["site_badge"]["status"] == "inventory_managed"
    assert out[2]["site_badge"]["can_assign"] is False
    assert "site_badge" not in out[3]


def test_site_pnl_endpoints_enforce_munim_rbac():
    sb = _seed_site_pnl_sb()
    client = TestClient(app)

    def _override_prod_user():
        return CurrentUser(identifier="prod@example.com", display_name="Ansh", auth_type="supabase")

    app.dependency_overrides[get_current_user] = _override_prod_user
    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            for path in (
                "/api/munim/site-pnl",
                "/api/munim/site-pnl/orders/prj-sharma",
                "/api/munim/site-expenses/assign-queue",
            ):
                resp = client.get(path)
                assert resp.status_code == 403, f"Expected 403 on {path}, got {resp.status_code}"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_zoho_reclass_journal_debit_tagged_credit_untagged(monkeypatch):
    monkeypatch.setenv("ZOHO_ORG_ID", "org-1")
    monkeypatch.setenv("ZOHO_CLIENT_ID", "cid-1")
    monkeypatch.setenv("ZOHO_CLIENT_SECRET", "csec-1")
    monkeypatch.setenv("ZOHO_REFRESH_TOKEN", "rtok-1")
    zoho.get_settings.cache_clear()

    sb = _seed_site_pnl_sb()
    sb.store["projects"][0]["zoho_tag_id"] = "tag-1"
    sb.store["projects"][0]["zoho_tag_option_id"] = "opt-sharma"

    posted_bodies = []

    async def _fake_zoho_req(_client, method, path, params=None, json_body=None):
        if method == "GET" and path == "/journals":
            return SimpleNamespace(is_success=True, status_code=200, json=lambda: {"journals": []}, text="")
        if method == "GET" and path == "/chartofaccounts":
            return SimpleNamespace(
                is_success=True,
                status_code=200,
                json=lambda: {
                    "chartofaccounts": [
                        {"account_id": "a-sub", "account_name": "Subcontractor", "account_type": "cost_of_goods_sold", "is_active": True},
                        {"account_id": "a-tr", "account_name": "Transportation Expense", "account_type": "expense", "is_active": True},
                    ]
                },
                text="",
            )
        if method == "POST" and path == "/chartofaccounts":
            return SimpleNamespace(
                is_success=True,
                status_code=201,
                json=lambda: {"chart_of_account": {"account_id": "a-sfreight", "account_name": json_body["account_name"], "account_type": "cost_of_goods_sold"}},
                text="",
            )
        if method == "POST" and path == "/journals":
            posted_bodies.append(json_body)
            return SimpleNamespace(is_success=True, status_code=201, json=lambda: {"journal": {"journal_id": "j-new-1"}}, text="")
        return SimpleNamespace(is_success=False, status_code=404, json=lambda: {}, text="not found")

    with patch.object(zoho, "_zoho_request", side_effect=_fake_zoho_req):
        res = await zoho.post_site_expense_reclass_journal_to_zoho(
            sb,
            allocations=[{"project_id": "prj-sharma", "amount_inr": 2500.0, "cost_bucket": "transport"}],
            source_account_name="Transportation Expense",
            party_name="Tempo Bhada",
            reference_number="EXP-TEST-1",
            journal_date="2026-12-01",
        )
    assert res["ok"] is True and res["zoho_id"] == "j-new-1"
    assert len(posted_bodies) == 1
    lines = posted_bodies[0]["line_items"]
    assert len(lines) == 2
    debit, credit = lines[0], lines[1]
    assert debit["debit_or_credit"] == "debit"
    assert debit["account_id"] == "a-sfreight"
    assert debit["tags"] == [{"tag_id": "tag-1", "tag_option_id": "opt-sharma"}]
    assert credit["debit_or_credit"] == "credit"
    assert credit["account_id"] == "a-tr"
    assert "tags" not in credit
    assert "PRJ-" not in credit["description"]


def test_migration_018_security_and_hygiene():
    sql = _MIGRATION_018.read_text(encoding="utf-8")
    sql_no_comments = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    assert "ADD COLUMN IF NOT EXISTS tracks_inventory BOOLEAN NOT NULL DEFAULT FALSE" in sql_no_comments
    assert "idx_vendors_tracks_inventory" in sql_no_comments
    assert "SECURITY DEFINER" not in sql_no_comments.upper()
    assert "DO $$" not in sql_no_comments
    assert "CREATE TYPE" not in sql_no_comments.upper()
    assert "inventory_movements" in sql_no_comments and "agent_goals" in sql_no_comments


@pytest.mark.asyncio
async def test_passbook_vendor_payment_banktxn_does_not_leak_to_expense(monkeypatch):
    monkeypatch.setenv("ZOHO_ORG_ID", "org-1")
    monkeypatch.setenv("ZOHO_CLIENT_ID", "cid-1")
    monkeypatch.setenv("ZOHO_CLIENT_SECRET", "csec-1")
    monkeypatch.setenv("ZOHO_REFRESH_TOKEN", "rtok-1")
    zoho.get_settings.cache_clear()

    sb = _seed_site_pnl_sb()

    async def _fake_req(_client, method, path, params=None, json_body=None):
        if path == "/banktransactions":
            return SimpleNamespace(
                is_success=True,
                status_code=200,
                json=lambda: {
                    "banktransactions": [
                        {
                            "transaction_id": "bt-vp-1",
                            "date": "2026-12-05",
                            "transaction_type": "vendor_payment",
                            "transaction_type_formatted": "Vendor Payment",
                            "debit_or_credit": "credit",
                            "amount": 42980.0,
                            "account_name": "RGB",
                            "payee": "Veenashree Foam Furnishing Pvt Ltd",
                            "reference_number": "CLEANUP-DEC18-VEENA",
                        },
                        {
                            "transaction_id": "bt-exp-1",
                            "date": "2026-12-06",
                            "transaction_type": "expense",
                            "transaction_type_formatted": "Expense",
                            "debit_or_credit": "credit",
                            "amount": 1000.0,
                            "account_name": "Cash Galla",
                            "payee": "Devilal Ji",
                            "offset_account_name": "Transportation Expense",
                        },
                    ],
                    "page_context": {"has_more_page": False},
                },
                text="",
            )
        return SimpleNamespace(is_success=True, status_code=200, json=lambda: {"expenses": [], "page_context": {"has_more_page": False}}, text="")

    with patch.object(zoho, "_zoho_request", side_effect=_fake_req):
        res_exp = await zoho.query_ledger_passbook(
            sb, limit=100, entry_type="expense", date_from="2026-04-01", date_to="2026-12-21", force_refresh=True, include_pending=False
        )
    ids = [tx["id"] for tx in res_exp["transactions"]]
    assert "bt-vp-1" not in ids
    assert "bt-exp-1" in ids


@pytest.mark.asyncio
async def test_tracks_inventory_exclusion_sofa_regex_and_transport_split():
    sb = _seed_site_pnl_sb()
    sb.store["vendors"].append(
        {
            "id": "v-veena",
            "canonical_name": "Veenashree Foam Furnishing Pvt Ltd",
            "vendor_kind": "supplier",
            "specialty": "Sleepwell / High-Density Sofa & Mattress Foam",
            "aliases": ["Veenashree Foam"],
            "tracks_inventory": True,
            "is_active": True,
        }
    )
    sb.store["vendors"].append(
        {
            "id": "v-raja",
            "canonical_name": "Raja Ram Raut",
            "vendor_kind": "supplier",
            "specialty": "",
            "aliases": [],
            "tracks_inventory": False,
            "is_active": True,
        }
    )
    sb.store["vendors"].append(
        {
            "id": "v-vrl",
            "canonical_name": "VRL Logistics Ltd",
            "vendor_kind": "supplier",
            "specialty": "",
            "aliases": [],
            "tracks_inventory": False,
            "is_active": True,
        }
    )
    fake_txns = {
        "expense": [
            {"id": "e-veena-1", "date": "2026-11-12", "entry_type": "expense", "amount_inr": 42980.0, "category_or_offset": "Materials", "party_name": "Veenashree Foam", "description": "Foam purchase"},
            {"id": "e-veena-tag", "date": "2026-11-13", "entry_type": "expense", "amount_inr": 3000.0, "category_or_offset": "Materials", "party_name": "Veenashree Foam", "description": "[PRJ-104] custom order"},
            {"id": "e-raja", "date": "2026-12-05", "entry_type": "expense", "amount_inr": 3031.0, "category_or_offset": "Transportation Expense", "party_name": "Raja Ram Raut", "description": "Arvind ji ticket"},
            {"id": "e-dev", "date": "2026-12-16", "entry_type": "expense", "amount_inr": 1000.0, "category_or_offset": "Transportation Expense", "party_name": "Devilal Ji", "description": "old fuel expenses"},
            {"id": "e-vrl", "date": "2026-11-28", "entry_type": "expense", "amount_inr": 460.0, "category_or_offset": "Transportation Expense", "party_name": "VRL Logistics Ltd", "description": "Freight"},
            {"id": "e-ramesh", "date": "2026-11-01", "entry_type": "expense", "amount_inr": 10000.0, "category_or_offset": "Subcontractor", "party_name": "Ramesh Painter", "description": "Advance"},
        ],
        "bill": [],
    }

    async def _fake_passbook(_sb, *, entry_type="", **_kw):
        return {"transactions": list(fake_txns.get(entry_type, []))}

    with patch.object(zoho, "query_ledger_passbook", side_effect=_fake_passbook):
        state = await step_executors.compute_assign_expenses_state(sb, date_from="2026-04-01", date_to="2026-12-21")

    open_rv = [v["vendor_name"] for v in state["running_vendors"] if v["unallocated_inr"] > 0.01]
    assert open_rv == ["Ramesh Painter"]
    veena_settled = [v for v in state["running_vendors"] if v["vendor_id"] == "v-veena"]
    assert len(veena_settled) == 1 and veena_settled[0]["unallocated_inr"] == 0.0
    assert veena_settled[0]["paid_fy_inr"] == 3000.0
    assert [e["vendor_name"] for e in state["excluded_inventory_vendors"]] == ["Veenashree Foam Furnishing Pvt Ltd"]
    assert state["excluded_inventory_vendors"][0]["total_fy_inr"] == 42980.0
    other_parties = {x["party_name"] for x in state["other_unassigned"]}
    assert other_parties == {"Raja Ram Raut", "Devilal Ji", "VRL Logistics Ltd"}
    assert state["unassigned_total_inr"] == 14491.0

    # Passbook badges: sofa specialty maps to materials (not subcontractor), inventory_vendor & transport use single_expense
    badge_rows = step_executors.annotate_passbook_rows_with_site_badges(
        sb,
        [
            {"id": "e-veena-1", "date": "2026-11-12", "entry_type": "expense", "amount_inr": 42980.0, "category_or_offset": "Materials", "party_name": "Veenashree Foam", "description": "Foam"},
            {"id": "e-raja", "date": "2026-12-05", "entry_type": "expense", "amount_inr": 3031.0, "category_or_offset": "Transportation Expense", "party_name": "Raja Ram Raut", "description": "ticket"},
        ],
    )
    assert badge_rows[0]["site_badge"]["status"] == "inventory_vendor"
    assert badge_rows[0]["site_badge"]["default_bucket"] == "materials"
    assert badge_rows[0]["site_badge"]["can_assign"] is True
    assert badge_rows[0]["site_badge"]["mode"] == "single_expense"
    assert badge_rows[1]["site_badge"]["status"] == "unassigned"
    assert badge_rows[1]["site_badge"]["mode"] == "single_expense"


def test_mark_vendor_tracks_inventory_by_id_and_alias():
    sb = _seed_site_pnl_sb()
    sb.store["vendors"].append(
        {
            "id": "v-amba",
            "canonical_name": "Amba Laminate Pvt Ltd",
            "vendor_kind": "supplier",
            "specialty": "Laminates",
            "aliases": ["Amba Laminate", "Amba Laminates"],
            "tracks_inventory": False,
            "is_active": True,
        }
    )
    assert step_executors.mark_vendor_tracks_inventory(sb, vendor_id="v-glass") == "v-glass"
    assert next(v for v in sb.store["vendors"] if v["id"] == "v-glass")["tracks_inventory"] is True

    assert step_executors.mark_vendor_tracks_inventory(sb, supplier_name="Amba Laminate Private Limited") == "v-amba"
    assert next(v for v in sb.store["vendors"] if v["id"] == "v-amba")["tracks_inventory"] is True


@pytest.mark.asyncio
async def test_backfill_zoho_tagged_expenses_extracts_party_and_vendor_id():
    sb = _seed_site_pnl_sb()
    exp_docs = [
        {
            "expense_id": "ze-1",
            "date": "2026-12-12",
            "vendor_name": "",
            "account_name": "Subcontractor",
            "total": 4500.0,
            "description": "[Shreyansh] [PRJ-104] Ramesh Painter — site touchup",
            "tags": [{"tag_option_name": "PRJ-104 - Vikas Sharma"}],
        }
    ]
    cnt = await zoho.backfill_zoho_tagged_expenses_to_supabase(
        sb,
        client=None,
        projects=sb.store["projects"],
        exp_docs=exp_docs,
        bill_docs=[],
        cf_name="cf_project_code",
    )
    assert cnt == 1
    row = sb.store["expense_allocations"][0]
    assert row["party_name"] == "Ramesh Painter"
    assert row["vendor_id"] == "v-ramesh"
