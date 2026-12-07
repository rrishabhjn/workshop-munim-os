"""Tests for selective Opening Inventory line picking, single-line Undo & direct Opening Count editing."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.config import Settings
from app.main import app
from app.routers import telegram as telegram_router
from app.services import agent_core, inventory_ai, opening_picker, step_executors
from conftest import FakeSupabase


def _seed_selective_sb() -> FakeSupabase:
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
                }
            ],
            "vendors": [
                {
                    "id": "v-patel",
                    "canonical_name": "Patel Plywood",
                    "vendor_kind": "supplier",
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
            "projects": [],
            "project_items": [],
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


def _mov(sb: FakeSupabase, mov_id: str) -> dict:
    return next(m for m in sb.store["inventory_movements"] if m["id"] == mov_id)


def _sample_lines(count: int = 3) -> list[dict]:
    return [
        {
            "destination": "stock",
            "material_name": f"Material {i}",
            "quantity": i,
            "unit": "pcs",
            "unit_rate_inr": 100.0 * i,
        }
        for i in range(1, count + 1)
    ]


def _seed_opening_goal(
    sb: FakeSupabase,
    *,
    goal_id: str = "11111111-1111-1111-1111-111111111111",
    lines: list[dict] | None = None,
    bot_msg_id: int = 500,
) -> dict:
    ln = lines if lines is not None else _sample_lines(3)
    slots = {
        "operation_kind": "inventory_load",
        "settlement_mode": "opening_balance",
        "party_name": "Patel Plywood",
        "invoice_no": "INV-101",
        "txn_date": "2025-10-01",
        "inventory_lines_json": json.dumps(ln),
    }
    prompt = inventory_ai.format_inventory_confirmation_summary(sb, "inventory_load", slots)
    row = {
        "id": goal_id,
        "owner_person_id": "p-shr",
        "source_channel": "telegram",
        "domain_scope": "inventory_opening",
        "telegram_chat_id": -100777,
        "telegram_bot_msg_id": bot_msg_id,
        "goal_type": "inventory_load",
        "status": "awaiting_confirmation",
        "summary_title": f"Inventory Load ({len(ln)} lines)",
        "collected_slots": slots,
        "missing_slots": [],
        "pending_prompt": prompt,
        "steps": [
            {
                "step_index": 0,
                "target": "zoho",
                "operation": "inventory_load",
                "payload": slots,
                "status": "pending",
            }
        ],
        "repair_options": [],
        "undo_event_ids": [],
    }
    sb.store["agent_goals"].append(row)
    return row


def test_opening_card_format_and_keyboard_bounds():
    sb = _seed_selective_sb()
    lines = _sample_lines(18)
    lines[1]["excluded"] = True
    slots = {
        "operation_kind": "inventory_load",
        "settlement_mode": "opening_balance",
        "party_name": "Mega Timber",
        "invoice_no": "INV-18",
        "inventory_lines_json": json.dumps(lines),
    }
    card = inventory_ai.format_inventory_confirmation_summary(sb, "inventory_load", slots)
    assert "1. ✅ *Material 1*" in card
    assert "2. ⬜ _Material 2" in card and "(skipped)_" in card
    assert "→ _Workshop Stock_" not in card
    assert "~" not in card
    assert "17/18 selected" in card
    assert 'reply "only 1, 3" / "skip 2, 4"' in card

    gid = "11111111-1111-1111-1111-111111111111"
    kb_closed = opening_picker.build_opening_confirm_keyboard(
        {"goal_id": gid, "status": "awaiting_confirmation", "collected_slots": slots}
    )
    assert kb_closed is not None
    assert kb_closed["inline_keyboard"][0][0]["text"] == "✅ Confirm (17/18)"
    assert kb_closed["inline_keyboard"][0][1]["callback_data"] == f"ag_opick:{gid}:0"

    for p in (0, 1):
        kb_open = opening_picker.build_opening_confirm_keyboard(
            {"goal_id": gid, "status": "awaiting_confirmation", "collected_slots": slots},
            picker_mode=True,
            page=p,
        )
        assert kb_open is not None
        for row in kb_open["inline_keyboard"]:
            for btn in row:
                assert len(btn["callback_data"].encode("utf-8")) <= 64
        if p == 0:
            assert any("16-18 ▶️" == b["text"] for r in kb_open["inline_keyboard"] for b in r)
        else:
            assert any("◀️ 1-15" == b["text"] for r in kb_open["inline_keyboard"] for b in r)


@pytest.mark.asyncio
async def test_opening_picker_callbacks_and_selective_confirm():
    sb = _seed_selective_sb()
    gid = "22222222-2222-2222-2222-222222222222"
    lines = [
        {"destination": "stock", "material_name": "18mm Ply", "quantity": 10, "unit": "sheets", "unit_rate_inr": 1500.0},
        {"destination": "stock", "material_name": "Fevicol SH", "quantity": 5, "unit": "kg", "unit_rate_inr": 300.0},
        {"destination": "stock", "material_name": "Ebco Hinges", "quantity": 20, "unit": "pcs", "unit_rate_inr": 90.0},
    ]
    _seed_opening_goal(sb, goal_id=gid, lines=lines, bot_msg_id=601)

    edits: list[dict] = []
    answers: list[tuple[str, str]] = []

    async def fake_edit(**kw):
        edits.append(kw)
        return {"ok": True}

    async def fake_answer(cq_id, text=""):
        answers.append((cq_id, text))

    with (
        patch("app.routers.telegram.telegram_api.edit_message_text", side_effect=fake_edit),
        patch("app.routers.telegram.telegram_api.answer_callback_query", side_effect=fake_answer),
    ):
        # 1) Open Pick Lines grid
        await telegram_router._handle_agent_callback(
            sb,
            {"id": "cq-1", "data": f"ag_opick:{gid}:0", "from": {"id": 1001, "first_name": "Shreyansh"}, "message": {"message_id": 601, "chat": {"id": -100777}}},
        )
        assert len(edits[-1]["reply_markup"]["inline_keyboard"][0]) == 3

        # 2) Clear All -> Confirm must be blocked with 0 lines
        await telegram_router._handle_agent_callback(
            sb,
            {"id": "cq-2", "data": f"ag_onone:{gid}:0", "from": {"id": 1001, "first_name": "Shreyansh"}, "message": {"message_id": 601, "chat": {"id": -100777}}},
        )
        blocked = await telegram_router._handle_agent_callback(
            sb,
            {"id": "cq-3", "data": f"ag_confirm:{gid}", "from": {"id": 1001, "first_name": "Shreyansh"}, "message": {"message_id": 601, "chat": {"id": -100777}}},
        )
        assert blocked["ok"] is False
        assert "Select at least 1 line" in answers[-1][1]
        assert sb.store["inventory_movements"] == []

        # 3) Select line 1 and line 3, collapse picker, and Confirm -> keeps exact own landed rates
        await telegram_router._handle_agent_callback(
            sb,
            {"id": "cq-4", "data": f"ag_otog:{gid}:0:0", "from": {"id": 1001, "first_name": "Shreyansh"}, "message": {"message_id": 601, "chat": {"id": -100777}}},
        )
        await telegram_router._handle_agent_callback(
            sb,
            {"id": "cq-5", "data": f"ag_otog:{gid}:2:0", "from": {"id": 1001, "first_name": "Shreyansh"}, "message": {"message_id": 601, "chat": {"id": -100777}}},
        )
        await telegram_router._handle_agent_callback(
            sb,
            {"id": "cq-6", "data": f"ag_oback:{gid}", "from": {"id": 1001, "first_name": "Shreyansh"}, "message": {"message_id": 601, "chat": {"id": -100777}}},
        )
        assert edits[-1]["reply_markup"]["inline_keyboard"][0][0]["text"] == "✅ Confirm (2/3)"

        confirmed = await telegram_router._handle_agent_callback(
            sb,
            {"id": "cq-7", "data": f"ag_confirm:{gid}", "from": {"id": 1001, "first_name": "Shreyansh"}, "message": {"message_id": 601, "chat": {"id": -100777}}},
        )
        assert confirmed["ok"] is True

    movs = sb.store["inventory_movements"]
    assert [m["material_label"] for m in movs] == ["18mm Ply", "Ebco Hinges"]
    assert movs[0]["unit_rate_inr"] == 1500.0 and movs[0]["total_inr"] == 15000.0
    assert movs[1]["unit_rate_inr"] == 90.0 and movs[1]["total_inr"] == 1800.0
    assert len(sb.store["inventory_items"]) == 2


@pytest.mark.asyncio
async def test_opening_reply_shortcut_parsing_and_telegram_dispatch():
    parse = opening_picker.parse_opening_line_selection_command
    assert parse("only 1, 3, 5", 6) == ("only", {1, 3, 5})
    assert parse("only 2-4", 6) == ("only", {2, 3, 4})
    assert parse("skip 2, 4", 6) == ("skip", {2, 4})
    assert parse("hatado 2 aur 5", 6) == ("skip", {2, 5})
    assert parse("sirf 1, 3", 6) == ("only", {1, 3})
    assert parse("add back 2", 6) == ("include_add", {2})
    assert parse("all", 6) == ("all", {1, 2, 3, 4, 5, 6})
    assert parse("only 2, 9", 6) == ("out_of_range", {9})
    assert parse("change #2 qty to 4", 6) is None
    assert parse("only 18mm ply", 6) is None
    assert parse("#1 rate 1200", 6) is None

    sb = _seed_selective_sb()
    gid = "33333333-3333-3333-3333-333333333333"
    _seed_opening_goal(sb, goal_id=gid, lines=_sample_lines(4), bot_msg_id=701)
    settings = Settings(telegram_inventory_chat_id="-100777")
    claimed = [
        {
            "id": "buf-1",
            "domain_channel": "inventory_opening",
            "message_id": 702,
            "text_content": "skip 2, 4",
            "raw_payload": {
                "message": {
                    "message_id": 702,
                    "text": "skip 2, 4",
                    "from": {"id": 1001, "first_name": "Shreyansh"},
                    "chat": {"id": -100777, "type": "supergroup"},
                }
            },
        }
    ]
    sb.store["telegram_inbox_buffer"].extend(claimed)

    sent_msgs: list[dict] = []
    retired_msgs: list[dict] = []

    async def fake_send(**kw):
        sent_msgs.append(kw)
        return {"result": {"message_id": 703}}

    async def fake_edit(**kw):
        retired_msgs.append(kw)
        return {"ok": True}

    with (
        patch("app.routers.telegram.telegram_api.send_message", side_effect=fake_send),
        patch("app.routers.telegram.telegram_api.edit_message_text", side_effect=fake_edit),
        patch("app.routers.telegram.agent_core.run_agent_turn", side_effect=AssertionError("Shortcut must bypass Gemini")),
    ):
        await telegram_router._process_claimed_telegram_burst(
            sb, claimed, chat_id=-100777, user_id=1001, settings=settings
        )

    assert retired_msgs and retired_msgs[0]["message_id"] == 701
    assert len(sent_msgs) == 1
    assert "2/4 selected" in sent_msgs[0]["text"]
    assert sb.store["agent_goals"][0]["telegram_bot_msg_id"] == 703
    assert sb.store["telegram_inbox_buffer"][0]["status"] == "processed"

    # Out-of-range sends polite error and returns without calling Gemini
    claimed_oob = [
        {
            "id": "buf-2",
            "domain_channel": "inventory_opening",
            "message_id": 704,
            "text_content": "only 9",
            "raw_payload": {
                "message": {
                    "message_id": 704,
                    "text": "only 9",
                    "from": {"id": 1001, "first_name": "Shreyansh"},
                    "chat": {"id": -100777, "type": "supergroup"},
                }
            },
        }
    ]
    sb.store["telegram_inbox_buffer"].extend(claimed_oob)
    with (
        patch("app.routers.telegram.telegram_api.send_message", side_effect=fake_send),
        patch("app.routers.telegram.agent_core.run_agent_turn", side_effect=AssertionError("OOB must bypass Gemini")),
    ):
        await telegram_router._process_claimed_telegram_burst(
            sb, claimed_oob, chat_id=-100777, user_id=1001, settings=settings
        )
    assert "Valid line numbers are 1–4" in sent_msgs[-1]["text"]


@pytest.mark.asyncio
async def test_single_line_opening_undo_telegram_batch_undo_and_live_batch_undo():
    sb = _seed_selective_sb()
    # Pre-seed one SKU with min_stock_qty > 0 so Undo does NOT deactivate it
    sb.store["inventory_items"].append(
        {
            "id": "sku-min",
            "name": "Kept With Min",
            "category": "ply_wood",
            "unit": "sheets",
            "aliases": [],
            "on_hand_qty": 0.0,
            "min_stock_qty": 2.0,
            "avg_unit_cost_inr": 0.0,
            "last_purchase_rate_inr": 0.0,
            "is_active": True,
        }
    )

    res = await step_executors.execute_inventory_load(
        sb,
        settlement_mode="opening_balance",
        invoice_no="OP-3",
        reference_number="OP-BATCH-3",
        lines=[
            {"destination": "stock", "material_name": "Kept With Min", "quantity": 4, "unit": "sheets", "unit_rate_inr": 1000},
            {"destination": "stock", "material_name": "Drop Line Two", "quantity": 3, "unit": "pcs", "unit_rate_inr": 200},
            {"destination": "stock", "material_name": "Keep Line Three", "quantity": 5, "unit": "kg", "unit_rate_inr": 150},
        ],
    )
    assert res["ok"] is True
    mov1, mov2, mov3 = res["movements"]

    # Default web Undo on opening_pending line 2 reverts ONLY line 2 & hides newly-created Drop Line Two
    u2 = await step_executors.undo_inventory_movement(sb, mov2["id"], actor_person_id="p-shr")
    assert u2["ok"] is True and u2["reverted_count"] == 1
    assert _mov(sb, mov2["id"]).get("is_undone") is True
    assert not _mov(sb, mov1["id"]).get("is_undone") and not _mov(sb, mov3["id"]).get("is_undone")
    drop_sku = next(it for it in sb.store["inventory_items"] if it["name"] == "Drop Line Two")
    assert drop_sku["is_active"] is False

    # Undoing Kept With Min leaves it active because min_stock_qty > 0
    u1 = await step_executors.undo_inventory_movement(sb, mov1["id"], actor_person_id="p-shr")
    assert u1["ok"] is True
    assert sb.store["inventory_items"][0]["is_active"] is True

    # Reload a 2-line opening bill via completed goal; undo line 1 on web, then Telegram [Undo] reverts line 2 multi-day
    goal_res = await step_executors.execute_inventory_load(
        sb,
        settlement_mode="opening_balance",
        invoice_no="OP-TG",
        reference_number="OP-TG-1",
        lines=[
            {"destination": "stock", "material_name": "Item A", "quantity": 2, "unit": "pcs", "unit_rate_inr": 500},
            {"destination": "stock", "material_name": "Item B", "quantity": 3, "unit": "pcs", "unit_rate_inr": 400},
        ],
    )
    g_mov1, g_mov2 = goal_res["movements"]
    sb.table("inventory_movements").update({"created_at": "2025-09-01T00:00:00+00:00"}).eq("id", g_mov1["id"]).execute()
    sb.table("inventory_movements").update({"created_at": "2025-09-01T00:00:00+00:00"}).eq("id", g_mov2["id"]).execute()
    sb.store["agent_goals"].append(
        {
            "id": "goal-tg-done",
            "status": "completed",
            "resolved_at": "2025-09-01T00:00:00+00:00",
            "collected_slots": {"operation_kind": "inventory_load", "settlement_mode": "opening_balance"},
            "steps": [{"operation": "inventory_load", "status": "succeeded", "result": goal_res}],
            "undo_event_ids": [],
        }
    )
    await step_executors.undo_inventory_movement(sb, g_mov1["id"], actor_person_id="p-shr")
    tg_undo = await agent_core.undo_completed_goal_async(sb, goal_id="goal-tg-done", actor_person_id="p-shr")
    assert tg_undo["ok"] is True
    assert _mov(sb, g_mov2["id"]).get("is_undone") is True

    # Live Zoho-synced multi-line bill keeps whole-batch undo and reports batch_active_count / undo_scope in overview
    with (
        patch("app.services.zoho.push_mixed_inventory_load_to_zoho", AsyncMock(return_value={"ok": True, "stubbed": False, "zoho_type": "bill", "zoho_id": "zb-99", "vendor_id": "v-patel"})),
        patch("app.services.zoho.delete_zoho_financial_entry", AsyncMock(return_value={"ok": True})),
        patch("app.services.zoho.best_effort_sync_after_mutation", AsyncMock(return_value={})),
    ):
        live_res = await step_executors.execute_inventory_load(
            sb,
            settlement_mode="vendor_udhaar",
            vendor_id="v-patel",
            invoice_no="LIVE-99",
            reference_number="LIVE-REF-99",
            lines=[
                {"destination": "stock", "material_name": "Live Ply", "quantity": 6, "unit": "sheets", "unit_rate_inr": 1000},
                {"destination": "stock", "material_name": "Live Glue", "quantity": 2, "unit": "kg", "unit_rate_inr": 250},
            ],
        )
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            auth_type="google", identifier="shr@example.com", display_name="Shreyansh"
        )
        try:
            with patch("app.routers.domains.get_supabase_admin", return_value=sb):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    ov = (await client.get("/api/inventory/overview")).json()
                    live_m = next(m for m in ov["movements"] if m["id"] == live_res["movements"][0]["id"])
                    assert live_m["batch_active_count"] == 2
                    assert live_m["undo_scope"] == "batch"
        finally:
            app.dependency_overrides.clear()

        live_undo = await step_executors.undo_inventory_movement(sb, live_res["movements"][0]["id"], actor_person_id="p-shr")
        assert live_undo["ok"] is True and live_undo["reverted_count"] == 2


@pytest.mark.asyncio
async def test_direct_inplace_opening_count_edits_and_legacy_cleanup():
    sb = _seed_selective_sb()
    b1 = await step_executors.execute_inventory_load(
        sb,
        settlement_mode="opening_balance",
        invoice_no="B-1",
        reference_number="ED-1",
        lines=[{"destination": "stock", "material_name": "18mm HDHMR", "quantity": 10, "unit": "sheets", "unit_rate_inr": 1000}],
    )
    sku_id = b1["movements"][0]["inventory_item_id"]

    # 10 -> 4 and 4 -> 14 edit in place without count_adjust rows
    r1 = await step_executors.execute_inventory_count_adjust(
        sb, inventory_item_id=sku_id, actual_qty=4, adjust_mode="opening_balance"
    )
    assert r1["ok"] and r1["edited_in_place"] and r1["new_on_hand_qty"] == 4.0
    m1 = _mov(sb, b1["movements"][0]["id"])
    assert m1["qty_delta"] == 4.0 and m1["metadata"]["original_invoice_qty"] == 10.0

    r2 = await step_executors.execute_inventory_count_adjust(
        sb, inventory_item_id=sku_id, actual_qty=14, adjust_mode="opening_balance"
    )
    assert r2["ok"] and r2["edited_in_place"] and r2["new_on_hand_qty"] == 14.0
    m1 = _mov(sb, b1["movements"][0]["id"])
    assert m1["qty_delta"] == 14.0
    assert m1["metadata"]["original_invoice_qty"] == 10.0  # preserved!

    # Add Bill 2 (10 @ 1200) -> reduce from 24 to 8 (FIFO voids Bill 1 and trims Bill 2 to 8 @ 1200)
    sb.table("inventory_movements").update({"created_at": "2025-09-01T00:00:00+00:00"}).eq("id", b1["movements"][0]["id"]).execute()
    b2 = await step_executors.execute_inventory_load(
        sb,
        settlement_mode="opening_balance",
        invoice_no="B-2",
        reference_number="ED-2",
        lines=[{"destination": "stock", "material_name": "18mm HDHMR", "quantity": 10, "unit": "sheets", "unit_rate_inr": 1200}],
    )
    sb.table("inventory_movements").update({"created_at": "2025-10-01T00:00:00+00:00"}).eq("id", b2["movements"][0]["id"]).execute()

    r3 = await step_executors.execute_inventory_count_adjust(
        sb, inventory_item_id=sku_id, actual_qty=8, adjust_mode="opening_balance"
    )
    assert r3["ok"] and r3["new_on_hand_qty"] == 8.0
    assert _mov(sb, b1["movements"][0]["id"]).get("is_undone") is True
    assert _mov(sb, b2["movements"][0]["id"])["qty_delta"] == 8.0
    sku_row = next(s for s in sb.store["inventory_items"] if s["id"] == sku_id)
    assert sku_row["avg_unit_cost_inr"] == 1200.0

    # Clean up legacy +10 / -10 opening count_adjust pair when submitting actual_qty=0
    sb.store["inventory_items"].append(
        {
            "id": "sku-legacy",
            "name": "Legacy Pair Ply",
            "category": "ply_wood",
            "unit": "sheets",
            "aliases": [],
            "on_hand_qty": 0.0,
            "min_stock_qty": 0.0,
            "avg_unit_cost_inr": 0.0,
            "last_purchase_rate_inr": 0.0,
            "is_active": True,
        }
    )
    sb.store["inventory_movements"].extend(
        [
            {
                "id": "leg-load",
                "batch_id": "b-leg",
                "inventory_item_id": "sku-legacy",
                "movement_type": "stock_load",
                "qty_delta": 10.0,
                "unit": "sheets",
                "unit_rate_inr": 900.0,
                "total_inr": 9000.0,
                "settlement_mode": "opening_balance",
                "zoho_sync_status": "opening_pending",
                "material_label": "Legacy Pair Ply",
                "is_undone": False,
                "metadata": {"undo_snapshot": {"created_sku": True}},
                "created_at": "2025-10-01T00:00:00+00:00",
            },
            {
                "id": "leg-adj",
                "batch_id": "b-leg-adj",
                "inventory_item_id": "sku-legacy",
                "movement_type": "count_adjust",
                "qty_delta": -10.0,
                "unit": "sheets",
                "unit_rate_inr": 900.0,
                "total_inr": 9000.0,
                "settlement_mode": "opening_balance",
                "zoho_sync_status": "opening_pending",
                "material_label": "Legacy Pair Ply",
                "is_undone": False,
                "metadata": {},
                "created_at": "2025-10-02T00:00:00+00:00",
            },
        ]
    )
    r_leg = await step_executors.execute_inventory_count_adjust(
        sb, inventory_item_id="sku-legacy", actual_qty=0, adjust_mode="opening_balance"
    )
    assert r_leg["ok"] and r_leg["sku_deactivated"] is True
    assert all(m["is_undone"] for m in sb.store["inventory_movements"] if m["inventory_item_id"] == "sku-legacy")

    # Pre-posted baseline stock (base_locked > 0) stays protected when target_qty < base_locked
    sb.store["inventory_items"].append(
        {
            "id": "sku-posted",
            "name": "Already Posted Ply",
            "category": "ply_wood",
            "unit": "sheets",
            "aliases": [],
            "on_hand_qty": 10.0,
            "min_stock_qty": 0.0,
            "avg_unit_cost_inr": 1000.0,
            "last_purchase_rate_inr": 1000.0,
            "is_active": True,
        }
    )
    sb.store["inventory_movements"].append(
        {
            "id": "mov-posted",
            "batch_id": "b-posted",
            "inventory_item_id": "sku-posted",
            "movement_type": "stock_load",
            "qty_delta": 10.0,
            "unit": "sheets",
            "unit_rate_inr": 1000.0,
            "total_inr": 10000.0,
            "settlement_mode": "opening_balance",
            "zoho_sync_status": "synced",
            "material_label": "Already Posted Ply",
            "is_undone": False,
            "metadata": {},
            "created_at": "2025-09-01T00:00:00+00:00",
        }
    )
    r_post = await step_executors.execute_inventory_count_adjust(
        sb, inventory_item_id="sku-posted", actual_qty=7, adjust_mode="opening_balance"
    )
    assert r_post["ok"] is True and not r_post.get("edited_in_place")
    assert r_post["movement"]["movement_type"] == "count_adjust"
    assert r_post["movement"]["qty_delta"] == -3.0
    assert _mov(sb, "mov-posted")["qty_delta"] == 10.0

