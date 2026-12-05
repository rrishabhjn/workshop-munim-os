"""Tests for furniture item quantity/pricing, effective order receivables, and order inventory valuation."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.main import app
from app.routers import cron
from app.services import action_tools, agent_core, agent_tools, step_executors
from app.services.agent_core import GoalIntentItem
from app.services.goal_primitives import is_high_sensitivity_master_mutation
from conftest import FakeSupabase

REPO_ROOT = Path(__file__).resolve().parents[2]


def _seed_pricing_sb() -> FakeSupabase:
    return FakeSupabase(
        {
            "material_categories": [
                {"code": "ply_wood", "label": "Ply / Wood", "sort_order": 1},
                {"code": "laminate", "label": "Laminate / Sunmica", "sort_order": 2},
                {"code": "hardware", "label": "Hardware", "sort_order": 3},
                {"code": "foam_fabric", "label": "Foam / Fabric", "sort_order": 4},
                {"code": "polish", "label": "Polish / Adhesive", "sort_order": 5},
            ],
            "project_pipeline_stages": [
                {"code": "lead", "label": "Lead", "sort_order": 1},
                {"code": "execution", "label": "Execution", "sort_order": 6},
            ],
            "material_track_stages": [
                {"code": "not_started", "label": "Not Started", "sort_order": 1},
                {"code": "check_stock", "label": "Check Stock", "sort_order": 2},
            ],
            "payment_track_stages": [
                {"code": "advance_pending", "label": "Advance Pending", "sort_order": 1},
                {"code": "advance_in", "label": "Advance In", "sort_order": 2},
                {"code": "partial_paid", "label": "Partial / Pre-Dispatch", "sort_order": 3},
                {"code": "payment_complete", "label": "Payment Complete", "sort_order": 4},
            ],
            "workshop_stages": [
                {"code": "in_shop", "label": "In Shop", "sort_order": 1},
                {"code": "packed_ready", "label": "Packed / Ready", "sort_order": 2},
                {"code": "at_site", "label": "At Site", "sort_order": 3},
                {"code": "qc_done", "label": "QC Done", "sort_order": 4},
            ],
            "people": [
                {
                    "id": "p-shr",
                    "full_name": "Shreyansh",
                    "person_type": "operator",
                    "email": "shr@example.com",
                    "can_login_prod": True,
                    "can_login_munim": True,
                    "is_default_qc": True,
                    "is_active": True,
                },
                {
                    "id": "p-lala",
                    "full_name": "Lala Ji",
                    "person_type": "salaried_karigar",
                    "is_active": True,
                },
            ],
            "vendors": [
                {
                    "id": "v-rp",
                    "canonical_name": "RP Wood",
                    "vendor_kind": "supplier",
                    "is_active": True,
                }
            ],
            "payment_accounts": [
                {
                    "id": "acc-axis",
                    "code": "axis",
                    "display_name": "Axis Bank",
                    "account_kind": "bank",
                    "aliases": ["axis"],
                    "is_active": True,
                    "sort_order": 1,
                }
            ],
            "customers": [
                {"id": "c-sharma", "full_name": "Sharma Ji", "area_landmark": "Jaipur", "is_active": True},
            ],
            "projects": [
                {
                    "id": "prj-a",
                    "project_code": "PRJ-201",
                    "customer_id": "c-sharma",
                    "customer_name": "Sharma Ji (Order A)",
                    "site_area_landmark": "Jaipur",
                    "rough_scope": "Master Bed + Side Tables + Wardrobe",
                    "project_type": "customer",
                    "status": "active",
                    "pipeline_stage": "execution",
                    "material_stage": "check_stock",
                    "payment_stage": "advance_pending",
                    "quoted_total": 0.0,
                    "paid_cache_inr": 0.0,
                    "updated_at": "2026-12-05T10:00:00Z",
                },
                {
                    "id": "prj-b",
                    "project_code": "PRJ-202",
                    "customer_id": "c-sharma",
                    "customer_name": "Sharma Ji (Order B)",
                    "site_area_landmark": "Ajmer",
                    "rough_scope": "Dining Table",
                    "project_type": "customer",
                    "status": "active",
                    "pipeline_stage": "execution",
                    "material_stage": "check_stock",
                    "payment_stage": "advance_pending",
                    "quoted_total": 0.0,
                    "paid_cache_inr": 0.0,
                    "updated_at": "2026-12-05T09:00:00Z",
                },
            ],
            "project_items": [],
            "item_materials": [],
            "inventory_items": [],
            "inventory_movements": [],
            "stage_events": [],
            "agent_goals": [],
            "workshop_memory": [],
            "v_whos_doing_what": [],
            "v_needs_info_queue": [],
            "v_project_pnl": [],
        }
    )


def test_migration_015_security_and_view_contract():
    sql_path = REPO_ROOT / "supabase" / "migrations" / "015_item_pricing_and_effective_receivables.sql"
    assert sql_path.exists()
    sql = sql_path.read_text(encoding="utf-8")
    non_comment = "\n".join(
        line for line in sql.splitlines() if not line.strip().startswith("--")
    ).lower()
    assert "security definer" not in non_comment
    assert "create type " not in non_comment
    assert "with (security_invoker = true)" in non_comment
    assert "add column if not exists quantity numeric(10,2)" in non_comment
    assert "add column if not exists unit_price_inr numeric(12,2)" in non_comment
    assert "effective_order_total" in non_comment
    assert "order_total_source" in non_comment
    assert "items_total_inr" in non_comment

    select_tail = sql.split("FROM effective_totals et")[0].split("SELECT")[-1]
    assert select_tail.index("et.zoho_tag_option_id") < select_tail.index("et.items_total_inr")
    assert select_tail.index("et.items_total_inr") < select_tail.index("et.effective_order_total,")
    assert select_tail.index("et.effective_order_total,") < select_tail.index("et.order_total_source")


@pytest.mark.asyncio
async def test_item_quantity_pricing_crud_and_undo():
    sb = _seed_pricing_sb()
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="shr@example.com", auth_type="supabase", display_name="Shreyansh"
    )
    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                # Negative unit price is rejected
                bad = await client.post(
                    "/api/production/orders/prj-a/items",
                    json={"item_name": "Bed", "unit_price_inr": -100},
                )
                assert bad.status_code == 422

                # Default qty=1 & unpriced item
                r1 = await client.post(
                    "/api/production/orders/prj-a/items",
                    json={"item_name": "Wardrobe"},
                )
                assert r1.status_code == 200
                wardrobe_id = r1.json()["item_id"]

                # Multi-unit priced item (6 chairs @ 8500 = 51000)
                r2 = await client.post(
                    "/api/production/orders/prj-a/items",
                    json={"item_name": "Dining Chairs", "quantity": 6, "unit_price_inr": 8500},
                )
                assert r2.status_code == 200
                chairs_id = r2.json()["item_id"]

                # Complimentary ₹0 item
                r3 = await client.post(
                    "/api/production/orders/prj-a/items",
                    json={"item_name": "Complimentary Stool", "quantity": 1, "unit_price_inr": 0},
                )
                assert r3.status_code == 200

                ov = (await client.get("/api/production/overview")).json()
                ord_a = next(o for o in ov["orders"] if o["id"] == "prj-a")
                by_name = {it["item_name"]: it for it in ord_a["items"]}
                assert by_name["Wardrobe"]["quantity"] == 1.0
                assert by_name["Wardrobe"]["unit_price_inr"] is None
                assert by_name["Wardrobe"]["line_total_inr"] is None
                assert by_name["Dining Chairs"]["quantity"] == 6.0
                assert by_name["Dining Chairs"]["unit_price_inr"] == 8500.0
                assert by_name["Dining Chairs"]["line_total_inr"] == 51000.0
                assert by_name["Complimentary Stool"]["unit_price_inr"] == 0.0
                assert by_name["Complimentary Stool"]["line_total_inr"] == 0.0

                # Update Wardrobe price & qty, then Undo -> restores unit_price_inr=None
                upd = await client.patch(
                    f"/api/production/items/{wardrobe_id}",
                    json={"to_stage": "in_shop", "quantity": 2, "unit_price_inr": 45000},
                )
                assert upd.status_code == 200
                undo_ids = upd.json()["undo_event_ids"]
                w_row = next(r for r in sb.store["project_items"] if r["id"] == wardrobe_id)
                assert w_row["unit_price_inr"] == 45000.0
                assert w_row["quantity"] == 2.0

                un = await client.post("/api/production/undo", json={"event_ids": undo_ids})
                assert un.status_code == 200
                w_row_after = next(r for r in sb.store["project_items"] if r["id"] == wardrobe_id)
                assert w_row_after["unit_price_inr"] is None
                assert w_row_after["quantity"] == 1.0

                # Clear chairs price via clear_unit_price=True
                clr = await client.patch(
                    f"/api/production/items/{chairs_id}",
                    json={"to_stage": "in_shop", "clear_unit_price": True},
                )
                assert clr.status_code == 200
                c_row = next(r for r in sb.store["project_items"] if r["id"] == chairs_id)
                assert c_row["unit_price_inr"] is None
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_receivable_fallback_isolation_and_payment_guard():
    sb = _seed_pricing_sb()
    sb.store["project_items"] = [
        {"id": "it-bed", "project_id": "prj-a", "item_name": "Master Bed", "stage": "in_shop", "quantity": 1, "unit_price_inr": 60000.0},
        {"id": "it-side", "project_id": "prj-a", "item_name": "Side Table", "stage": "in_shop", "quantity": 2, "unit_price_inr": 5000.0},
        {"id": "it-ward", "project_id": "prj-a", "item_name": "Wardrobe", "stage": "in_shop", "quantity": 1, "unit_price_inr": None},
        {"id": "it-din", "project_id": "prj-b", "item_name": "Dining Table", "stage": "in_shop", "quantity": 1, "unit_price_inr": 90000.0},
    ]

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="shr@example.com", auth_type="supabase", display_name="Shreyansh"
    )
    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                ov = (await client.get("/api/production/overview")).json()
                ord_a = next(o for o in ov["orders"] if o["id"] == "prj-a")
                ord_b = next(o for o in ov["orders"] if o["id"] == "prj-b")

                # Order A ignores unpriced Wardrobe & does NOT pull from Order B (same customer)
                assert ord_a["items_total_inr"] == 70000.0
                assert ord_a["effective_order_total"] == 70000.0
                assert ord_a["order_total_source"] == "items_sum"
                assert ord_a["priced_items_count"] == 2
                assert ord_a["total_items_count"] == 3
                assert ord_a["is_items_pricing_partial"] is True
                assert ord_a["can_auto_complete_payment"] is False

                assert ord_b["items_total_inr"] == 90000.0
                assert ord_b["effective_order_total"] == 90000.0
                assert ord_b["is_items_pricing_partial"] is False
                assert ord_b["can_auto_complete_payment"] is True

        # Payment stage guard: ₹70k paid on partially priced Order A MUST NOT auto-mark payment_complete
        res_pay = await step_executors.execute_munim_financial_step(
            sb,
            goal_id="g-pay-1",
            step_index=0,
            entry_kind="customer_receipt",
            amount_inr=70000.0,
            payment_account_id="acc-axis",
            party_name="Sharma Ji",
            project_id="prj-a",
        )
        assert res_pay["ok"] is True
        prj_a = next(p for p in sb.store["projects"] if p["id"] == "prj-a")
        assert prj_a["payment_stage"] == "advance_in"

        # Price the remaining Wardrobe at ₹30k (all 3/3 items priced -> total ₹1,00,000), pay ₹30k -> payment_complete!
        sb.table("project_items").update({"unit_price_inr": 30000.0}).eq("id", "it-ward").execute()
        res_pay2 = await step_executors.execute_munim_financial_step(
            sb,
            goal_id="g-pay-2",
            step_index=0,
            entry_kind="customer_receipt",
            amount_inr=30000.0,
            payment_account_id="acc-axis",
            party_name="Sharma Ji",
            project_id="prj-a",
        )
        assert res_pay2["ok"] is True
        assert prj_a["payment_stage"] == "payment_complete"

        # Setting quoted_total > 0 overrides items_total_inr & computes diff
        step_executors.update_order_metadata(sb, project_id="prj-a", quoted_total=95000.0)
        summary = step_executors.summarize_order_pricing(prj_a["quoted_total"], [it for it in sb.store["project_items"] if it["project_id"] == "prj-a"])
        assert summary["effective_order_total"] == 95000.0
        assert summary["order_total_source"] == "quoted"
        assert summary["items_vs_quoted_diff_inr"] == 5000.0

        # Overpayment clamps balance_pending >= 0
        pnl_row = step_executors.enrich_pnl_row_with_item_fallback(
            {"project_id": "prj-a", "quoted_total": 95000.0, "total_revenue": 120000.0},
            items=[],
        )
        assert pnl_row["balance_pending"] == 0.0
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_munim_morning_brief_and_agent_grounding_publish_fallback():
    sb = _seed_pricing_sb()
    sb.store["project_items"] = [
        {"id": "it-1", "project_id": "prj-a", "item_name": "Bed", "stage": "in_shop", "quantity": 1, "unit_price_inr": 50000.0},
        {"id": "it-2", "project_id": "prj-a", "item_name": "Chairs", "stage": "in_shop", "quantity": 2, "unit_price_inr": 10000.0},
    ]
    sb.store["projects"][0]["paid_cache_inr"] = 20000.0
    sb.store["v_project_pnl"] = [
        {
            "project_id": "prj-a",
            "project_code": "PRJ-201",
            "customer_name": "Sharma Ji (Order A)",
            "status": "active",
            "project_type": "customer",
            "quoted_total": 0.0,
            "total_revenue": 20000.0,
            "total_cost": 5000.0,
            "net_profit": 15000.0,
            "balance_pending": 0.0,
            "promised_delivery_date": "2026-12-20",
        }
    ]

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="shr@example.com", auth_type="supabase", display_name="Shreyansh"
    )
    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                mun = await client.get("/api/munim/overview")
                assert mun.status_code == 200
                pnl_a = mun.json()["project_pnl"][0]
                assert pnl_a["effective_order_total"] == 70000.0
                assert pnl_a["order_total_source"] == "items_sum"
                assert pnl_a["balance_pending"] == 50000.0

        _, _, _, _, _, brief_pnl = cron._collect_morning_brief_snapshot(sb, date(2026, 12, 5))
        assert len(brief_pnl) == 1
        assert brief_pnl[0]["balance_pending"] == 50000.0

        ground_json, _ = agent_core._build_compact_grounding(
            sb,
            owner_person_id="p-shr",
            domain_scope="munim",
            ui_context=None,
        )
        ctx = json.loads(ground_json)
        idx_a = next(o for o in ctx["active_orders_index"] if o["project_id"] == "prj-a")
        assert idx_a["effective_order_total"] == 70000.0
        assert idx_a["order_total_source"] == "items_sum"
        assert idx_a["balance_pending_inr"] == 50000.0

        srch = agent_tools._tool_search_projects_and_items(sb, query="Sharma")
        s_a = next(o for o in srch["projects"] if o["id"] == "prj-a")
        assert s_a["effective_order_total"] == 70000.0
        assert s_a["balance_pending_inr"] == 50000.0

        pulse_pnl = await agent_tools._tool_query_workshop_pulse(sb, "project_pnl", "Sharma")
        assert pulse_pnl["project_pnl"][0]["balance_pending"] == 50000.0
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_ai_item_upsert_price_confirm_gate_and_initial_items():
    sb = _seed_pricing_sb()

    # 1. Without unit_price_inr -> auto-commits with Undo
    item_no_price = GoalIntentItem(
        operation_kind="item_upsert_or_move",
        summary_title="Add 2 Side Tables",
        project_id="prj-a",
        item_name="Side Tables",
        quantity=2,
        to_stage="in_shop",
    )
    r_auto = await agent_core._process_goal_intent_item(
        sb,
        item=item_no_price,
        acc_code_to_id={"axis": "acc-axis"},
        owner_person_id="p-shr",
        actor_label="Shreyansh",
        source_channel="web_command_bar",
        domain_scope="production",
        thinking_level="low",
        heard_transcript=None,
        uploaded_gcs_paths=[],
        ui_context={},
        telegram_chat_id=None,
    )
    assert r_auto["status"] == "completed"
    assert r_auto["undo_available"] is True

    # 2. With unit_price_inr -> pauses in awaiting_confirmation with Before->After card
    translated = action_tools._build_candidates_from_tool(
        sb,
        name="upsert_order_items",
        args={
            "project_id": "prj-a",
            "items": [
                {"item_name": "Side Tables", "quantity": 2, "unit_price_inr": 6500},
            ],
        },
        user_text="2 Side Tables @ 6500 add karo",
        heard_transcript=None,
    )
    assert len(translated) == 1
    assert translated[0].unit_price_inr == 6500.0
    assert translated[0].quantity == 2.0

    r_gate = await agent_core._process_goal_intent_item(
        sb,
        item=translated[0],
        acc_code_to_id={"axis": "acc-axis"},
        owner_person_id="p-shr",
        actor_label="Shreyansh",
        source_channel="web_command_bar",
        domain_scope="production",
        thinking_level="low",
        heard_transcript=None,
        uploaded_gcs_paths=[],
        ui_context={},
        telegram_chat_id=None,
    )
    assert r_gate["status"] == "awaiting_confirmation"
    assert "₹6,500" in r_gate["prompt"]
    assert "₹13,000" in r_gate["prompt"]

    r_done = await agent_core.confirm_and_execute_goal(
        sb,
        goal_id=r_gate["goal_id"],
        actor_person_id="p-shr",
        actor_label="Shreyansh",
        source_channel="web_command_bar",
    )
    assert r_done["status"] == "completed"
    saved_it = next(r for r in sb.store["project_items"] if r["item_name"] == "Side Tables")
    assert saved_it["quantity"] == 2.0
    assert saved_it["unit_price_inr"] == 6500.0

    # 3. update_order_details with priced initial_items_json is also confirm-gated
    assert is_high_sensitivity_master_mutation(
        "update_order_details",
        {"initial_items_json": json.dumps([{"item_name": "Bench", "unit_price_inr": 15000}])},
        {"quoted_total": 0},
    ) is True


@pytest.mark.asyncio
async def test_order_inventory_prices_totals_and_no_120_truncation():
    sb = _seed_pricing_sb()
    sb.store["inventory_items"] = [
        {
            "id": "sku-ply",
            "name": "18mm HDHMR",
            "category": "ply_wood",
            "unit": "sheets",
            "aliases": [],
            "on_hand_qty": 10.0,
            "min_stock_qty": 2.0,
            "avg_unit_cost_inr": 1500.0,
            "last_purchase_rate_inr": 1500.0,
            "is_active": True,
        },
        {
            "id": "sku-fev",
            "name": "Fevicol SH",
            "category": "polish",
            "unit": "kg",
            "aliases": [],
            "on_hand_qty": 0.0,
            "min_stock_qty": 0.0,
            "avg_unit_cost_inr": 200.0,
            "last_purchase_rate_inr": 200.0,
            "is_active": True,
        },
    ]
    sb.store["project_items"] = [
        {"id": "it-bed", "project_id": "prj-a", "item_name": "Master Bed", "stage": "in_shop"},
    ]
    sb.store["item_materials"] = [
        {
            "id": "mat-ply",
            "project_id": "prj-a",
            "item_id": "it-bed",
            "category": "ply_wood",
            "material_name": "18mm HDHMR",
            "quantity": 6.0,
            "unit": "sheets",
            "status": "in_shop",
            "inventory_item_id": "sku-ply",
        },
        {
            "id": "mat-hinge",
            "project_id": "prj-a",
            "item_id": "it-bed",
            "category": "hardware",
            "material_name": "Ebco Hinges",
            "quantity": 10.0,
            "unit": "pcs",
            "status": "in_shop",
        },
        {
            "id": "mat-fev",
            "project_id": "prj-a",
            "item_id": None,
            "category": "polish",
            "material_name": "Fevicol SH",
            "quantity": 2.0,
            "unit": "kg",
            "status": "needed",
        },
    ]

    now_iso = datetime.now(timezone.utc).isoformat()
    movs = [
        # Target order movements (older timestamps so they sit past index 120 in desc order!)
        {
            "id": "mv-ply-1",
            "batch_id": "b-1",
            "inventory_item_id": "sku-ply",
            "movement_type": "customer_attribution",
            "qty_delta": -4.0,
            "unit": "sheets",
            "unit_rate_inr": 1500.0,
            "total_inr": 6000.0,
            "settlement_mode": "attribution",
            "project_id": "prj-a",
            "item_id": "it-bed",
            "item_material_id": "mat-ply",
            "material_label": "18mm HDHMR",
            "category": "ply_wood",
            "zoho_sync_status": "stubbed",
            "is_undone": False,
            "created_at": "2026-11-01T10:00:00Z",
        },
        {
            "id": "mv-ply-2",
            "batch_id": "b-2",
            "inventory_item_id": None,
            "movement_type": "direct_order_receipt",
            "qty_delta": 2.0,
            "unit": "sheets",
            "unit_rate_inr": 1650.0,
            "total_inr": 3300.0,
            "settlement_mode": "paid_now",
            "payment_account_id": "acc-axis",
            "vendor_id": "v-rp",
            "project_id": "prj-a",
            "item_id": "it-bed",
            "item_material_id": "mat-ply",
            "material_label": "18mm HDHMR",
            "category": "ply_wood",
            "zoho_sync_status": "stubbed",
            "is_undone": False,
            "created_at": "2026-11-01T11:00:00Z",
        },
        {
            "id": "mv-rp",
            "batch_id": "b-3",
            "inventory_item_id": None,
            "movement_type": "direct_order_receipt",
            "qty_delta": 10.0,
            "unit": "pcs",
            "unit_rate_inr": None,
            "total_inr": None,
            "settlement_mode": "rate_pending",
            "project_id": "prj-a",
            "item_id": "it-bed",
            "item_material_id": "mat-hinge",
            "material_label": "Ebco Hinges",
            "category": "hardware",
            "zoho_sync_status": "rate_pending",
            "is_undone": False,
            "created_at": "2026-11-01T12:00:00Z",
        },
        {
            "id": "mv-undone",
            "batch_id": "b-4",
            "inventory_item_id": "sku-ply",
            "movement_type": "customer_attribution",
            "qty_delta": -5.0,
            "unit": "sheets",
            "unit_rate_inr": 2000.0,
            "total_inr": 9999.0,
            "settlement_mode": "attribution",
            "project_id": "prj-a",
            "item_id": "it-bed",
            "item_material_id": "mat-ply",
            "material_label": "18mm HDHMR",
            "category": "ply_wood",
            "zoho_sync_status": "stubbed",
            "is_undone": True,
            "created_at": "2026-11-01T13:00:00Z",
        },
        {
            "id": "mv-orphan",
            "batch_id": "b-5",
            "inventory_item_id": None,
            "movement_type": "direct_order_receipt",
            "qty_delta": 1.0,
            "unit": "box",
            "unit_rate_inr": 1200.0,
            "total_inr": 1200.0,
            "settlement_mode": "manual",
            "project_id": "prj-a",
            "item_id": None,
            "item_material_id": "deleted-mat-id",
            "material_label": "Extra Screws Box",
            "category": "hardware",
            "zoho_sync_status": "stubbed",
            "is_undone": False,
            "created_at": "2026-11-01T14:00:00Z",
        },
    ]
    # Add 125 newer stock_load movements so global ledger 120-row limit is exceeded
    for i in range(125):
        movs.append(
            {
                "id": f"mv-filler-{i}",
                "batch_id": f"bf-{i}",
                "inventory_item_id": "sku-ply",
                "movement_type": "stock_load",
                "qty_delta": 1.0,
                "unit": "sheets",
                "unit_rate_inr": 1500.0,
                "total_inr": 1500.0,
                "settlement_mode": "manual",
                "material_label": "18mm HDHMR",
                "category": "ply_wood",
                "zoho_sync_status": "stubbed",
                "is_undone": False,
                "created_at": now_iso,
            }
        )
    sb.store["inventory_movements"] = movs

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="shr@example.com", auth_type="supabase", display_name="Shreyansh"
    )
    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                prod_ov = (await client.get("/api/production/overview")).json()
                ord_a = next(o for o in prod_ov["orders"] if o["id"] == "prj-a")
                prod_sum = ord_a["inventory_summary"]
                assert prod_sum["actual_total_inr"] == 10500.0
                assert prod_sum["rate_pending_count"] == 1
                assert prod_sum["estimated_total_inr"] == 400.0
                assert prod_sum["estimated_lines_count"] == 1
                assert len(prod_sum["unlinked_movements"]) == 1
                assert prod_sum["unlinked_movements"][0]["material_label"] == "Extra Screws Box"

                mats_by_id = {m["id"]: m for m in ord_a["item_materials"]}
                assert mats_by_id["mat-ply"]["actual_cost_inr"] == 9300.0
                assert mats_by_id["mat-ply"]["actual_qty"] == 6.0
                assert mats_by_id["mat-ply"]["effective_unit_rate_inr"] == 1550.0
                assert mats_by_id["mat-hinge"]["price_source"] == "rate_pending"
                assert mats_by_id["mat-fev"]["price_source"] == "estimate"
                assert mats_by_id["mat-fev"]["estimated_cost_inr"] == 400.0

                inv_ov = (await client.get("/api/inventory/overview")).json()
                assert len(inv_ov["movements"]) == 120  # global ledger stays capped
                inv_a = next(o for o in inv_ov["order_inventory"] if o["project_id"] == "prj-a")
                assert inv_a["actual_total_inr"] == 10500.0
                assert inv_a["rate_pending_count"] == 1
                assert inv_a["estimated_total_inr"] == 400.0
                assert len(inv_a["unlinked_movements"]) == 1
    finally:
        app.dependency_overrides.clear()


def test_inventory_overview_scoped_queries_edge_cases():
    # 1. Empty projects/orders should never fail on .in_ queries
    empty_sb = FakeSupabase(
        {
            "material_categories": [{"code": "ply_wood", "label": "Ply / Wood", "sort_order": 1}],
            "inventory_items": [],
            "projects": [],
            "project_items": [],
            "item_materials": [],
            "vendors": [],
            "payment_accounts": [],
            "inventory_movements": [],
        }
    )
    empty_ov = step_executors.get_inventory_overview_data(empty_sb)
    assert empty_ov["order_inventory"] == []
    assert empty_ov["active_orders"] == []

    # 2. Split active vs closed queries + general_stock metadata resolution via extra_projects
    sb = _seed_pricing_sb()
    sb.store["projects"].append(
        {
            "id": "prj-closed",
            "project_code": "PRJ-202",
            "customer_id": "c-sharma",
            "customer_name": "Old Done Order",
            "status": "completed",
            "project_type": "customer",
            "updated_at": "2026-10-01T00:00:00Z",
        }
    )
    sb.store["projects"].append(
        {
            "id": "prj-gen",
            "project_code": "GEN-STOCK",
            "customer_name": "General Workshop Stock",
            "status": "active",
            "project_type": "general_stock",
            "updated_at": "2026-10-01T00:00:00Z",
        }
    )
    sb.store["inventory_movements"] = [
        {
            "id": "mv-act",
            "inventory_item_id": None,
            "movement_type": "direct_order_receipt",
            "qty_delta": 1.0,
            "unit": "pcs",
            "unit_rate_inr": 2500.0,
            "total_inr": 2500.0,
            "project_id": "prj-a",
            "material_label": "Active Veneer",
            "category": "laminate",
            "zoho_sync_status": "stubbed",
            "is_undone": False,
            "created_at": "2026-12-01T10:00:00Z",
        },
        {
            "id": "mv-closed",
            "inventory_item_id": None,
            "movement_type": "direct_order_receipt",
            "qty_delta": 1.0,
            "unit": "pcs",
            "unit_rate_inr": 4000.0,
            "total_inr": 4000.0,
            "project_id": "prj-closed",
            "material_label": "Closed Veneer",
            "category": "laminate",
            "zoho_sync_status": "stubbed",
            "is_undone": False,
            "created_at": "2026-11-01T10:00:00Z",
        },
        {
            "id": "mv-gen",
            "inventory_item_id": None,
            "movement_type": "stock_load",
            "qty_delta": 5.0,
            "unit": "pcs",
            "unit_rate_inr": 100.0,
            "total_inr": 500.0,
            "project_id": "prj-gen",
            "material_label": "Workshop Glue",
            "category": "polish",
            "zoho_sync_status": "stubbed",
            "is_undone": False,
            "created_at": "2026-12-02T10:00:00Z",
        },
    ]
    ov = step_executors.get_inventory_overview_data(sb)
    by_pid = {o["project_id"]: o for o in ov["order_inventory"]}
    assert by_pid["prj-a"]["actual_total_inr"] == 2500.0
    assert by_pid["prj-closed"]["actual_total_inr"] == 4000.0
    assert "prj-gen" not in by_pid
    gen_mov = next(m for m in ov["movements"] if m["id"] == "mv-gen")
    assert gen_mov["project_code"] == "GEN-STOCK"
    assert gen_mov["customer_name"] == "General Workshop Stock"
