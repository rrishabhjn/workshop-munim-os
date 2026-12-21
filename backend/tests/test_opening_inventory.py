"""Tests for supplier-free, payment-free Opening Inventory staging, adjustments, Telegram group & Zoho push."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.config import Settings
from app.main import app
from app.routers import telegram as telegram_router
from app.services import (
    action_tools,
    agent_core,
    attachment_memory,
    draft_cart,
    inventory_ai,
    step_executors,
    zoho,
)
from app.services.zoho import inventory_ledger
from conftest import FakeSupabase

REPO_ROOT = Path(__file__).resolve().parents[2]


def _seed_opening_sb() -> FakeSupabase:
    return FakeSupabase(
        {
            "material_categories": [
                {"code": "ply_wood", "label": "Ply / Wood", "sort_order": 1},
                {"code": "laminate", "label": "Laminate / Sunmica", "sort_order": 2},
                {"code": "hardware", "label": "Hardware", "sort_order": 3},
                {"code": "foam_fabric", "label": "Foam / Fabric", "sort_order": 4},
                {"code": "polish", "label": "Polish / Adhesive", "sort_order": 5},
            ],
            "people": [
                {
                    "id": "p-shr",
                    "full_name": "Shreyansh",
                    "person_type": "operator",
                    "email": "shr@example.com",
                    "can_login_munim": True,
                    "telegram_user_id": 1001,
                    "is_active": True,
                },
                {
                    "id": "p-clerk",
                    "full_name": "Ramesh Clerk",
                    "person_type": "operator",
                    "email": "clerk@example.com",
                    "can_login_munim": False,
                    "telegram_user_id": 1002,
                    "is_active": True,
                },
            ],
            "vendors": [
                {
                    "id": "v-patel",
                    "canonical_name": "Patel Plywood",
                    "vendor_kind": "supplier",
                    "aliases": ["Patel"],
                    "zoho_contact_id": "zv-patel",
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
                    "zoho_account_id": "za-axis",
                    "is_active": True,
                }
            ],
            "projects": [
                {
                    "id": "prj-1",
                    "project_code": "PRJ-101",
                    "cf_project_code": "PRJ-101",
                    "customer_name": "Ambure Ji",
                    "status": "active",
                    "project_type": "customer",
                }
            ],
            "project_items": [
                {"id": "it-1", "project_id": "prj-1", "item_name": "Kitchen", "stage": "in_shop"},
            ],
            "item_materials": [],
            "inventory_items": [],
            "inventory_movements": [],
            "historical_archive": [],
            "stage_events": [],
            "agent_goals": [],
            "entity_dictionary": [],
            "telegram_inbox_buffer": [],
        }
    )


def test_migration_014_contract():
    sql = (REPO_ROOT / "supabase" / "migrations" / "014_inventory_opening_balance.sql").read_text(encoding="utf-8")
    sql_nc = "\n".join(ln for ln in sql.splitlines() if not ln.lstrip().startswith("--"))
    assert "'inventory_opening'" in sql_nc
    assert "'opening_balance'" in sql_nc
    assert "'opening_pending'" in sql_nc
    assert "idx_inv_movements_opening_pending" in sql_nc
    assert "CREATE TYPE" not in sql_nc.upper()
    assert "ENUM" not in sql_nc.upper()
    assert "SECURITY DEFINER" not in sql_nc.upper()


@pytest.mark.asyncio
async def test_opening_load_isolated_from_zoho_vendors_and_orders():
    sb = _seed_opening_sb()
    vendors_before = [dict(v) for v in sb.store["vendors"]]
    fake_settings = Settings(zoho_client_id="c", zoho_client_secret="s", zoho_refresh_token="r", zoho_org_id="o")

    def forbid_zoho(*_a, **_kw):
        raise AssertionError("Zoho must not be called during opening_balance staging")

    with (
        patch("app.services.zoho.get_settings", return_value=fake_settings),
        patch("app.services.zoho._zoho_request", side_effect=forbid_zoho),
    ):
        res = await step_executors.execute_inventory_load(
            sb,
            settlement_mode="opening_balance",
            vendor_name="Patel Plywood",
            invoice_no="INV-SEP-01",
            txn_date="2025-09-14",
            reference_number="OPEN-REF-1",
            actor_person_id="p-clerk",
            source_channel="telegram",
            lines=[
                {
                    "destination": "order",
                    "project_id": "prj-1",
                    "material_name": "18mm BWR Ply",
                    "quantity": 3,
                    "unit": "sheets",
                    "unit_rate_inr": 333.33,
                    "total_inr": 1000.0,
                }
            ],
        )

    assert res["ok"] is True
    assert res["zoho_sync_status"] == "opening_pending"
    assert [{k: v for k, v in row.items() if k != "tracks_inventory"} for row in sb.store["vendors"]] == vendors_before
    assert sb.store["vendors"][0].get("tracks_inventory") is True
    assert len(sb.store["inventory_items"]) == 1
    sku = sb.store["inventory_items"][0]
    assert sku["on_hand_qty"] == 3.0
    assert sku["avg_unit_cost_inr"] == 333.33

    mov = res["movements"][0]
    assert mov["vendor_id"] is None
    assert mov["payment_account_id"] is None
    assert mov.get("project_id") is None
    assert mov["movement_type"] == "stock_load"
    assert mov["settlement_mode"] == "opening_balance"
    assert mov["zoho_sync_status"] == "opening_pending"
    assert mov["total_inr"] == 1000.0
    assert mov["metadata"]["opening_supplier_name"] == "Patel Plywood"
    assert mov["metadata"]["opening_invoice_date"] == "2025-09-14"
    assert "Patel Plywood" in str(mov["notes"])

    # Reference idempotency: repeating the same source_ref must not double-add stock
    with patch("app.services.zoho._zoho_request", side_effect=forbid_zoho):
        retry = await step_executors.execute_inventory_load(
            sb,
            settlement_mode="opening_balance",
            vendor_name="Patel Plywood",
            invoice_no="INV-SEP-01",
            txn_date="2025-09-14",
            reference_number="OPEN-REF-1",
            lines=[
                {
                    "destination": "stock",
                    "material_name": "18mm BWR Ply",
                    "quantity": 3,
                    "unit": "sheets",
                    "unit_rate_inr": 333.33,
                    "total_inr": 1000.0,
                }
            ],
        )
    assert retry["ok"] is True and retry["deduped"] is True
    assert sb.store["inventory_items"][0]["on_hand_qty"] == 3.0


@pytest.mark.asyncio
async def test_duplicate_opening_invoice_guard_override_and_undo_clear():
    sb = _seed_opening_sb()
    first = await step_executors.execute_inventory_load(
        sb,
        settlement_mode="opening_balance",
        vendor_name="Shree Ganesh Traders",
        invoice_no="INV-SEP-01",
        txn_date="2025-09-15",
        reference_number="DUP-REF-1",
        lines=[{"destination": "stock", "material_name": "Fevicol SH", "quantity": 5, "unit": "kg", "unit_rate_inr": 300}],
    )
    assert first["ok"] is True

    dup = await step_executors.execute_inventory_load(
        sb,
        settlement_mode="opening_balance",
        vendor_name="Shree Ganesh Traders",
        invoice_no="inv/sep/01",
        txn_date="2025-09-15",
        reference_number="DUP-REF-2",
        lines=[{"destination": "stock", "material_name": "Fevicol SH", "quantity": 5, "unit": "kg", "unit_rate_inr": 300}],
    )
    assert dup["ok"] is False
    assert dup["error"]["code"] == "DUPLICATE_OPENING_INVOICE"

    # Distinct invoice number from same supplier succeeds
    distinct = await step_executors.execute_inventory_load(
        sb,
        settlement_mode="opening_balance",
        vendor_name="Shree Ganesh Traders",
        invoice_no="INV-SEP-02",
        reference_number="DUP-REF-3",
        lines=[{"destination": "stock", "material_name": "Fevicol SH", "quantity": 2, "unit": "kg", "unit_rate_inr": 300}],
    )
    assert distinct["ok"] is True

    # Explicit override succeeds
    override = await step_executors.execute_inventory_load(
        sb,
        settlement_mode="opening_balance",
        vendor_name="Shree Ganesh Traders",
        invoice_no="INV-SEP-01",
        reference_number="DUP-REF-4",
        allow_duplicate_invoice=True,
        lines=[{"destination": "stock", "material_name": "Fevicol SH", "quantity": 1, "unit": "kg", "unit_rate_inr": 300}],
    )
    assert override["ok"] is True

    # Undoing both batches for INV-SEP-01 clears duplicate check
    assert (await step_executors.undo_inventory_movement(sb, first["movements"][0]["id"]))["ok"] is True
    assert (await step_executors.undo_inventory_movement(sb, override["movements"][0]["id"]))["ok"] is True

    reloaded = await step_executors.execute_inventory_load(
        sb,
        settlement_mode="opening_balance",
        vendor_name="Shree Ganesh Traders",
        invoice_no="INV-SEP-01",
        reference_number="DUP-REF-5",
        lines=[{"destination": "stock", "material_name": "Fevicol SH", "quantity": 5, "unit": "kg", "unit_rate_inr": 300}],
    )
    assert reloaded["ok"] is True


@pytest.mark.asyncio
async def test_opening_count_adjust_and_multiday_safe_undo():
    sb = _seed_opening_sb()

    def forbid_zoho(*_a, **_kw):
        raise AssertionError("Zoho must not be called on opening count adjust or pending undo")

    with patch("app.services.zoho._zoho_request", side_effect=forbid_zoho):
        b1 = await step_executors.execute_inventory_load(
            sb,
            settlement_mode="opening_balance",
            invoice_no="SEP-1",
            reference_number="OPEN-B1",
            lines=[{"destination": "stock", "material_name": "12mm MDF", "quantity": 10, "unit": "sheets", "unit_rate_inr": 1000}],
        )
        sb.table("inventory_movements").update({"created_at": "2025-09-10T00:00:00+00:00"}).eq("id", b1["movements"][0]["id"]).execute()

        b2 = await step_executors.execute_inventory_load(
            sb,
            settlement_mode="opening_balance",
            invoice_no="OCT-1",
            reference_number="OPEN-B2",
            lines=[{"destination": "stock", "material_name": "12mm MDF", "quantity": 10, "unit": "sheets", "unit_rate_inr": 1200}],
        )
        sb.table("inventory_movements").update({"created_at": "2025-10-10T00:00:00+00:00"}).eq("id", b2["movements"][0]["id"]).execute()

        sku = sb.store["inventory_items"][0]
        assert sku["on_hand_qty"] == 20.0
        assert sku["avg_unit_cost_inr"] == 1100.0

        adj = await step_executors.execute_inventory_count_adjust(
            sb,
            inventory_item_id=sku["id"],
            actual_qty=15,
            adjust_mode="opening_balance",
            notes="5 sheets already consumed in Sept-Nov",
            reference_number="OPEN-ADJ-1",
        )
        assert adj["ok"] is True
        assert adj["edited_in_place"] is True
        assert adj["new_on_hand_qty"] == 15.0
        assert [m for m in sb.store["inventory_movements"] if m["movement_type"] == "count_adjust" and not m["is_undone"]] == []
        b1_row = next(m for m in sb.store["inventory_movements"] if m["id"] == b1["movements"][0]["id"])
        assert b1_row["qty_delta"] == 5.0
        assert b1_row["total_inr"] == 5000.0
        assert b1_row["metadata"]["original_invoice_qty"] == 10.0
        assert sb.store["inventory_items"][0]["avg_unit_cost_inr"] == 1133.33

        summary = step_executors.compute_opening_pending_summary(sb)
        assert summary["gross_loaded_inr"] == 17000.0
        assert summary["adjustments_inr"] == 0.0
        assert summary["net_opening_value_inr"] == 17000.0

        # Multi-day undo of OLDER Bill 1 (created_at 30+ days before Bill 2) -> Bill 2's 10 @ 1200 stays intact!
        undo_b1 = await step_executors.undo_inventory_movement(sb, b1["movements"][0]["id"], actor_person_id="p-shr")
        assert undo_b1["ok"] is True
        sku_after = sb.store["inventory_items"][0]
        assert sku_after["on_hand_qty"] == 10.0
        assert sku_after["avg_unit_cost_inr"] == 1200.0


@pytest.mark.asyncio
async def test_consolidated_zoho_push_rbac_delta_zero_negative_and_locked_undo():
    sb = _seed_opening_sb()
    b1 = await step_executors.execute_inventory_load(
        sb,
        settlement_mode="opening_balance",
        vendor_name="Surya Timbers",
        invoice_no="SEP-100",
        txn_date="2025-09-20",
        reference_number="PUSH-B1",
        lines=[{"destination": "stock", "material_name": "19mm Blockboard", "quantity": 10, "unit": "sheets", "unit_rate_inr": 1500}],
    )
    sku_id = b1["movements"][0]["inventory_item_id"]
    adj = await step_executors.execute_inventory_count_adjust(
        sb,
        inventory_item_id=sku_id,
        actual_qty=8,
        adjust_mode="opening_balance",
        reference_number="PUSH-ADJ1",
    )
    assert b1["ok"] and adj["ok"]  # Net = 15,000 - 3,000 = 12,000

    posted_journals: list[dict] = []

    async def fake_zoho_req(client, method, path, *, params=None, json_body=None):
        if method == "GET" and path == "/journals":
            return httpx.Response(200, json={"journals": []})
        if method == "GET" and path == "/chartofaccounts":
            return httpx.Response(
                200,
                json={
                    "chartofaccounts": [
                        # System-locked account appears FIRST to prove non-system preference
                        {"account_id": "coa-op-sys", "account_name": "Opening Balance Offset", "account_type": "equity", "is_system_account": True, "is_active": True},
                        {"account_id": "coa-wi", "account_name": "Workshop Inventory", "account_type": "other_current_asset", "is_system_account": False, "is_active": True},
                        {"account_id": "coa-op-user", "account_name": "Opening Balance Offset", "account_type": "equity", "is_system_account": False, "is_active": True},
                        {"account_id": "coa-cogs", "account_name": "Materials", "account_type": "cost_of_goods_sold", "is_system_account": False, "is_active": True},
                    ]
                },
            )
        if method == "POST" and path == "/journals":
            posted_journals.append(dict(json_body or {}))
            return httpx.Response(201, json={"journal": {"journal_id": f"zj-open-{len(posted_journals)}"}})
        raise AssertionError(f"Unexpected Zoho call: {method} {path}")

    fake_settings = Settings(zoho_client_id="cid", zoho_client_secret="sec", zoho_refresh_token="rtok", zoho_org_id="org1")
    zoho._COA_CACHE.clear()

    # Production clerk -> 403 on post-zoho; overview exposes opening_balance & me.can_login_munim
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        auth_type="google", identifier="clerk@example.com", display_name="Ramesh Clerk"
    )
    try:
        with (
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
            patch("app.services.zoho.get_settings", return_value=fake_settings),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                ov = await client.get("/api/inventory/overview")
                assert ov.status_code == 200
                ov_data = ov.json()
                assert ov_data["me"]["can_login_munim"] is False
                assert ov_data["opening_balance"]["net_opening_value_inr"] == 12000.0
                assert ov_data["opening_balance"]["movement_count"] == 1

                forbidden = await client.post("/api/inventory/opening/post-zoho", json={"journal_date": "2025-11-30"})
                assert forbidden.status_code == 403

        # Munim user -> 200 single consolidated Zoho journal on selected journal_date
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            auth_type="google", identifier="shr@example.com", display_name="Shreyansh"
        )
        with (
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
            patch("app.services.zoho.get_settings", return_value=fake_settings),
            patch("app.services.zoho._zoho_request", side_effect=fake_zoho_req),
            patch("app.services.zoho.best_effort_sync_after_mutation", new=AsyncMock(return_value={})),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                ov_m = await client.get("/api/inventory/overview")
                assert ov_m.status_code == 200 and ov_m.json()["me"]["can_login_munim"] is True

                push1 = await client.post("/api/inventory/opening/post-zoho", json={"journal_date": "2025-11-30"})
                assert push1.status_code == 200
                p1_data = push1.json()
                assert p1_data["amount_inr"] == 12000.0
                assert p1_data["zoho_id"] == "zj-open-1"
                assert p1_data["zoho_sync_status"] == "synced"

                assert len(posted_journals) == 1
                j1 = posted_journals[0]
                assert j1["journal_date"] == "2025-11-30"
                assert j1["line_items"][0]["account_id"] == "coa-wi" and j1["line_items"][0]["debit_or_credit"] == "debit"
                assert j1["line_items"][1]["account_id"] == "coa-op-user" and j1["line_items"][1]["debit_or_credit"] == "credit"
                assert j1["line_items"][0]["amount"] == 12000.0 and j1["line_items"][1]["amount"] == 12000.0

                refs = [m["zoho_reference_number"] for m in sb.store["inventory_movements"]]
                assert len(set(refs)) == 1 and all(r.startswith("INV-OPEN-") for r in refs)
                assert all(m["zoho_sync_status"] == "synced" for m in sb.store["inventory_movements"])

                # Undoing a posted opening movement is blocked
                bad_undo = await client.post(f"/api/inventory/movements/{b1['movements'][0]['id']}/undo")
                assert bad_undo.status_code == 400
                assert "consolidated Zoho Opening Balance journal" in bad_undo.text

                # Late-arriving Bill 3 -> posts ONLY the delta (₹4,500)
                late = await step_executors.execute_inventory_load(
                    sb,
                    settlement_mode="opening_balance",
                    invoice_no="NOV-200",
                    txn_date="2025-11-18",
                    reference_number="PUSH-B2",
                    lines=[{"destination": "stock", "material_name": "Hinges 0-Crank", "quantity": 50, "unit": "pcs", "unit_rate_inr": 90}],
                )
                assert late["ok"] is True
                push2 = await client.post("/api/inventory/opening/post-zoho", json={"journal_date": "2025-12-01"})
                assert push2.status_code == 200 and push2.json()["amount_inr"] == 4500.0
                assert len(posted_journals) == 2
                assert posted_journals[1]["line_items"][0]["amount"] == 4500.0

        # Count -> 0 cleans up pending opening line & hides unused SKU; ₹0.00-rate opening clears cleanly with zero Zoho calls
        sb_zero = _seed_opening_sb()
        z_load = await step_executors.execute_inventory_load(
            sb_zero,
            settlement_mode="opening_balance",
            reference_number="Z-01",
            lines=[{"destination": "stock", "material_name": "Zero Test Ply", "quantity": 5, "unit": "sheets", "unit_rate_inr": 500}],
        )
        z_adj = await step_executors.execute_inventory_count_adjust(
            sb_zero, inventory_item_id=z_load["movements"][0]["inventory_item_id"], actual_qty=0, adjust_mode="opening_balance", reference_number="Z-02"
        )
        assert z_adj["ok"] is True and z_adj["sku_deactivated"] is True
        assert sb_zero.store["inventory_items"][0]["is_active"] is False
        assert sb_zero.store["inventory_movements"][0]["is_undone"] is True

        z_zero_rate = await step_executors.execute_inventory_load(
            sb_zero,
            settlement_mode="opening_balance",
            reference_number="Z-03",
            lines=[{"destination": "stock", "material_name": "Free Sample Ply", "quantity": 2, "unit": "sheets", "unit_rate_inr": 0}],
        )
        assert z_zero_rate["ok"] is True
        with (
            patch("app.services.zoho.get_settings", return_value=fake_settings),
            patch("app.services.zoho._zoho_request", side_effect=AssertionError("Zero net must not call Zoho")),
        ):
            zero_push = await step_executors.post_opening_balance_to_zoho(sb_zero, journal_date="2025-12-01")
        assert zero_push["ok"] is True and zero_push["zoho_sync_status"] == "not_applicable"
        zero_row = next(m for m in sb_zero.store["inventory_movements"] if m["id"] == z_zero_rate["movements"][0]["id"])
        assert zero_row["zoho_sync_status"] == "not_applicable"

        # Negative net pending balance -> Dr. Opening Balance Offset / Cr. Workshop Inventory (never COGS)
        sb_neg = _seed_opening_sb()
        neg_sku = step_executors.upsert_inventory_item(
            sb_neg, name="Pre-Posted Laminate", category="laminate", unit="sheets", avg_unit_cost_inr=1000.0
        )["item"]
        sb_neg.table("inventory_items").update({"on_hand_qty": 10.0}).eq("id", neg_sku["id"]).execute()
        await step_executors.execute_inventory_count_adjust(
            sb_neg, inventory_item_id=neg_sku["id"], actual_qty=7, adjust_mode="opening_balance", reference_number="NEG-1"
        )
        zoho._COA_CACHE.clear()
        with (
            patch("app.services.zoho.get_settings", return_value=fake_settings),
            patch("app.services.zoho._zoho_request", side_effect=fake_zoho_req),
            patch("app.services.zoho.best_effort_sync_after_mutation", new=AsyncMock(return_value={})),
        ):
            neg_push = await step_executors.post_opening_balance_to_zoho(sb_neg, journal_date="2025-12-01")
        assert neg_push["ok"] is True and neg_push["amount_inr"] == -3000.0
        j_neg = posted_journals[-1]
        assert j_neg["line_items"][0]["account_id"] == "coa-op-user" and j_neg["line_items"][0]["debit_or_credit"] == "debit"
        assert j_neg["line_items"][1]["account_id"] == "coa-wi" and j_neg["line_items"][1]["debit_or_credit"] == "credit"
        assert inventory_ledger._pick_opening_or_variance_account(
            [
                {"account_id": "sys", "account_name": "Opening Balance Offset", "account_type": "equity", "is_system_account": True, "is_active": True},
                {"account_id": "usr", "account_name": "Opening Balance Offset", "account_type": "equity", "is_system_account": False, "is_active": True},
            ]
        )["account_id"] == "usr"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_telegram_opening_channel_batching_cart_guardrails_and_edit():
    sb = _seed_opening_sb()
    settings = Settings(telegram_inventory_chat_id="-100777888999", telegram_munim_chat_id="-100111", telegram_production_chat_id="-100222")

    assert telegram_router._resolve_domain_channel(-100777888999, settings) == "inventory_opening"
    assert attachment_memory.should_hold_captionless_upload(
        text="", has_audio=False, media_kinds=["pdf"], domain_scope="inventory_opening"
    ) is False

    # Media partitioning: 2 PDFs split into 2 batches; 2 photos stay grouped together
    pdf1, pdf2 = (b"%PDF-1.4 A", "application/pdf"), (b"%PDF-1.4 B", "application/pdf")
    img1, img2 = (b"\xff\xd8\xffA", "image/jpeg"), (b"\xff\xd8\xffB", "image/jpeg")
    batches = inventory_ai.partition_opening_media_batches([pdf1, pdf2, img1, img2])
    assert batches == [[pdf1], [pdf2], [img1, img2]]

    # Full burst dispatch in inventory_opening sends one run_agent_turn per PDF
    claimed = [
        {
            "id": "buf-1",
            "domain_channel": "inventory_opening",
            "message_id": 101,
            "media_group_id": "mg-1",
            "text_content": "",
            "raw_payload": {"message": {"message_id": 101, "from": {"id": 1001, "first_name": "Shreyansh"}, "chat": {"id": -100777888999, "type": "supergroup"}, "document": {"file_id": "doc-1", "mime_type": "application/pdf", "file_name": "sep1.pdf"}}},
        },
        {
            "id": "buf-2",
            "domain_channel": "inventory_opening",
            "message_id": 102,
            "media_group_id": "mg-1",
            "text_content": "",
            "raw_payload": {"message": {"message_id": 102, "from": {"id": 1001, "first_name": "Shreyansh"}, "chat": {"id": -100777888999, "type": "supergroup"}, "document": {"file_id": "doc-2", "mime_type": "application/pdf", "file_name": "oct1.pdf"}}},
        },
    ]
    sb.store["telegram_inbox_buffer"].extend(claimed)
    turn_calls: list[dict] = []

    async def fake_turn(_sb, **kwargs):
        turn_calls.append(kwargs)
        return {"goals": [], "reply_text": "Processed"}

    with (
        patch("app.routers.telegram.telegram_api.download_file_bytes", new=AsyncMock(side_effect=[(b"%PDF-1.4 A", "a.pdf"), (b"%PDF-1.4 B", "b.pdf")])),
        patch("app.routers.telegram.agent_core.run_agent_turn", new=AsyncMock(side_effect=fake_turn)),
        patch("app.routers.telegram.telegram_api.send_message", new=AsyncMock(return_value={"result": {"message_id": 999}})),
    ):
        await telegram_router._process_claimed_telegram_burst(
            sb, claimed, chat_id=-100777888999, user_id=1001, settings=settings
        )
    assert len(turn_calls) == 2
    assert all(c["domain_scope"] == "inventory_opening" and len(c["media_files"]) == 1 for c in turn_calls)

    # Disallowed tools and attribute are blocked in inventory_opening; cue works in munim too
    blk_fin = await action_tools.execute_action_tool(
        sb, "stage_financial_entry", {"entry_kind": "vendor_payment", "amount_inr": 5000, "party_name": "Patel Plywood"},
        cart=draft_cart.TurnDraftCart(), acc_code_to_id={"axis": "acc-axis"}, ui_context=None, user_text="", heard_transcript=None, domain_scope="inventory_opening",
    )
    assert json.loads(blk_fin)["ok"] is False

    blk_attr = await action_tools.execute_action_tool(
        sb, "stage_inventory_action", {"action_kind": "attribute", "material_name": "Ply", "project_id": "prj-1", "quantity": 1},
        cart=draft_cart.TurnDraftCart(), acc_code_to_id={"axis": "acc-axis"}, ui_context=None, user_text="", heard_transcript=None, domain_scope="inventory_opening",
    )
    assert json.loads(blk_attr)["ok"] is False

    # TurnDraftCart keeps 2 distinct opening invoices separate & never calls zoho.match_existing_payee
    cart = draft_cart.TurnDraftCart()
    with patch("app.services.zoho.match_existing_payee", side_effect=AssertionError("No payee lookup in opening mode")):
        r1 = json.loads(
            await action_tools.execute_action_tool(
                sb,
                "stage_inventory_action",
                {
                    "action_kind": "load",
                    "settlement_mode": "paid_now",
                    "payment_account_code": "axis",
                    "party_name": "Patel Plywood",
                    "invoice_no": "BILL-A",
                    "project_id": "prj-1",
                    "lines": [{"destination": "order", "project_id": "prj-1", "material_name": "18mm Ply", "quantity": 5, "unit": "sheets", "unit_rate_inr": 1500}],
                },
                cart=cart,
                acc_code_to_id={"axis": "acc-axis"},
                ui_context=None,
                user_text="",
                heard_transcript=None,
                domain_scope="inventory_opening",
            )
        )
        r2 = json.loads(
            await action_tools.execute_action_tool(
                sb,
                "stage_inventory_action",
                {
                    "action_kind": "load",
                    "settlement_mode": "vendor_udhaar",
                    "party_name": "Navkar Traders",
                    "invoice_no": "BILL-B",
                    "lines": [{"destination": "stock", "material_name": "Walnut Laminate", "quantity": 10, "unit": "sheets", "unit_rate_inr": 900}],
                },
                cart=cart,
                acc_code_to_id={"axis": "acc-axis"},
                ui_context=None,
                user_text="opening stock inventory only without vendor",
                heard_transcript=None,
                domain_scope="munim",
            )
        )
    assert r1["ok"] and r2["ok"] and len(cart.items()) == 2
    it1, it2 = cart.items()
    assert it1.settlement_mode == "opening_balance" and it1.payment_account_code is None
    assert json.loads(it1.inventory_lines_json)[0]["destination"] == "stock"
    assert it2.settlement_mode == "opening_balance" and it2.vendor_id is None

    # 10-line Confirm card renders all lines (no 6-line cap) + POSSIBLE DUPLICATE INVOICE warning
    ten_lines = [
        {"destination": "stock", "material_name": f"Material {i}", "quantity": i, "unit": "pcs", "unit_rate_inr": 100.0}
        for i in range(1, 11)
    ]
    slots_10 = {
        "operation_kind": "inventory_load",
        "settlement_mode": "opening_balance",
        "party_name": "Mega Ply",
        "invoice_no": "M-10",
        "txn_date": "2025-10-05",
        "inventory_lines_json": json.dumps(ten_lines),
        "duplicate_warning": {"invoice_no": "M-10", "supplier_name": "Mega Ply", "total_inr": 5500.0, "source": "inventory_movements"},
    }
    card_10 = inventory_ai.format_inventory_confirmation_summary(sb, "inventory_load", slots_10)
    assert "POSSIBLE DUPLICATE INVOICE" in card_10
    for i in range(1, 11):
        assert f"Material {i}" in card_10

    # Reply-to-edit via resolve_open_goal updates line quantities cleanly on open Confirm card
    sb.store["agent_goals"].append(
        {
            "id": "goal-open-1",
            "domain_scope": "inventory_opening",
            "status": "awaiting_confirmation",
            "collected_slots": {
                "operation_kind": "inventory_load",
                "settlement_mode": "opening_balance",
                "party_name": "Mega Ply",
                "invoice_no": "M-10",
                "inventory_lines_json": json.dumps([{"destination": "stock", "material_name": "Material 1", "quantity": 10, "unit": "pcs", "unit_rate_inr": 100}]),
            },
        }
    )
    edit_cart = draft_cart.TurnDraftCart()
    edit_res = json.loads(
        await action_tools.execute_action_tool(
            sb,
            "resolve_open_goal",
            {
                "goal_id": "goal-open-1",
                "inventory_lines": [{"destination": "order", "project_id": "prj-1", "material_name": "Material 1", "quantity": 6, "unit": "pcs", "unit_rate_inr": 100}],
            },
            cart=edit_cart,
            acc_code_to_id={"axis": "acc-axis"},
            ui_context=None,
            user_text="change Material 1 qty to 6",
            heard_transcript=None,
            domain_scope="inventory_opening",
        )
    )
    assert edit_res["ok"] is True
    edited_item = edit_cart.items()[0]
    assert edited_item.target_open_goal_id == "goal-open-1"
    assert edited_item.settlement_mode == "opening_balance"
    edited_lines = json.loads(edited_item.inventory_lines_json)
    assert edited_lines[0]["quantity"] == 6 and edited_lines[0]["destination"] == "stock"
