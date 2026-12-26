"""Tests for Bill/Cash Split Billing, External Freight Landed Costing, Zoho Accounting, Telegram Picker & APIs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.config import Settings
from app.main import app
from app.services import (
    action_tools,
    agent_core,
    draft_cart,
    inventory_ai,
    inventory_pricing,
    inventory_split_picker,
    step_executors,
    telegram_sweeper,
    zoho,
)
from tests.conftest import FakeSupabase, seed_phase2_sb


def _seed_split_sb(*, default_split_pct: int = 50) -> FakeSupabase:
    sb = seed_phase2_sb()
    sb.store["people"] = [
        {
            "id": "p-shr",
            "full_name": "Shreyansh Jain",
            "person_type": "operator",
            "email": "shr@example.com",
            "can_login_prod": True,
            "can_login_munim": True,
            "can_login_attendance": True,
            "is_active": True,
        }
    ]
    sb.store["vendors"] = [
        {
            "id": "v-split",
            "canonical_name": "Kaveri Ply House",
            "vendor_kind": "supplier",
            "zoho_contact_id": "zv-kaveri",
            "aliases": ["kaveri", "kaveri ply"],
            "default_bill_split_pct": default_split_pct,
            "is_active": True,
        },
        {
            "id": "v-full",
            "canonical_name": "Apex Hardware",
            "vendor_kind": "supplier",
            "zoho_contact_id": "zv-apex",
            "aliases": ["apex"],
            "default_bill_split_pct": 100,
            "is_active": True,
        },
    ]
    sb.store["payment_accounts"] = [
        {"id": "acc-cash", "code": "cash_galla", "display_name": "Cash Galla", "account_kind": "cash_galla", "zoho_account_id": "z-cash", "aliases": ["cash", "galla"], "is_active": True, "sort_order": 1},
        {"id": "acc-axis", "code": "axis", "display_name": "Axis Bank", "account_kind": "bank", "zoho_account_id": "z-axis", "aliases": ["axis"], "is_active": True, "sort_order": 2},
        {"id": "acc-rohit", "code": "float_rohit", "display_name": "Rohit Wallet", "account_kind": "supervisor_float", "zoho_account_id": "z-rohit", "aliases": ["rohit", "rohit wallet"], "is_active": True, "sort_order": 3},
    ]
    sb.store["projects"] = [
        {
            "id": "prj-1",
            "project_code": "PRJ-101",
            "customer_name": "Ambure Ji",
            "project_type": "customer",
            "status": "active",
            "zoho_tag_id": "tag-prj",
            "zoho_tag_option_id": "opt-101",
            "cost_cache_inr": 0.0,
        }
    ]
    sb.store["inventory_items"] = []
    sb.store["inventory_movements"] = []
    sb.store["item_materials"] = []
    sb.store["agent_goals"] = []
    return sb


def test_split_and_freight_decimal_math_idempotency_and_excluded_lines():
    # 50/50: ₹100 taxable + ₹18 GST = ₹118 bill + ₹100 cash = ₹218 supplier + ₹20 freight = ₹238 final
    lines_50, sum_50 = inventory_pricing.recalculate_inventory_lines(
        [{"material_name": "Ply", "quantity": 1, "unit": "sheets", "taxable_amount_inr": 100, "gst_amount_inr": 18, "total_inr": 118}],
        bill_split_pct=50,
        external_freight_inr=20,
    )
    assert lines_50[0]["cash_addon_inr"] == 100.0
    assert lines_50[0]["supplier_line_total_inr"] == 218.0
    assert lines_50[0]["external_freight_share_inr"] == 20.0
    assert lines_50[0]["total_inr"] == 238.0
    assert lines_50[0]["unit_rate_inr"] == 238.0
    assert sum_50["billed_total_inr"] == 118.0
    assert sum_50["cash_addon_total_inr"] == 100.0
    assert sum_50["supplier_bill_total_inr"] == 218.0
    assert sum_50["final_landed_total_inr"] == 238.0

    # Idempotent repeated toggle: 50 -> 60 -> 40 -> 100 never compounds markups
    lines_60, sum_60 = inventory_pricing.recalculate_inventory_lines(
        [{"material_name": "Ply", "quantity": 1, "unit": "sheets", "taxable_amount_inr": 120, "gst_amount_inr": 21.60, "total_inr": 141.60}],
        bill_split_pct=60,
    )
    assert lines_60[0]["cash_addon_inr"] == 80.0 and sum_60["supplier_bill_total_inr"] == 221.60

    lines_40, _ = inventory_pricing.recalculate_inventory_lines(lines_60, bill_split_pct=40)
    assert lines_40[0]["cash_addon_inr"] == 180.0  # 120 * 60 / 40 = 180 (not compounded!)

    lines_100, sum_100 = inventory_pricing.recalculate_inventory_lines(lines_40, bill_split_pct=100)
    assert lines_100[0]["cash_addon_inr"] == 0.0 and sum_100["final_landed_total_inr"] == 141.60

    # Explicit cash ₹ + multi-line paisa remainder conservation + excluded line safety
    multi = [
        {"material_name": "A", "quantity": 3, "unit": "pcs", "taxable_amount_inr": 100, "gst_amount_inr": 18, "total_inr": 118},
        {"material_name": "B", "quantity": 3, "unit": "pcs", "taxable_amount_inr": 100, "gst_amount_inr": 18, "total_inr": 118},
        {"material_name": "C", "quantity": 3, "unit": "pcs", "taxable_amount_inr": 100, "gst_amount_inr": 18, "total_inr": 118, "excluded": True},
    ]
    out_m, sum_m = inventory_pricing.recalculate_inventory_lines(multi, cash_addon_inr=100.0, external_freight_inr=10.0)
    assert round(sum(ln["cash_addon_inr"] for ln in out_m), 2) == 100.0
    assert round(sum(ln["external_freight_share_inr"] for ln in out_m), 2) == 10.0
    # Excluded line C does NOT inflate kept lines A+B summary totals!
    assert sum_m["cash_addon_total_inr"] == round(out_m[0]["cash_addon_inr"] + out_m[1]["cash_addon_inr"], 2)
    assert sum_m["external_freight_total_inr"] == round(out_m[0]["external_freight_share_inr"] + out_m[1]["external_freight_share_inr"], 2)
    assert out_m[2]["cash_addon_inr"] > 0 and out_m[2]["external_freight_share_inr"] > 0


def test_parse_split_and_freight_helpers():
    sb = _seed_split_sb()
    assert inventory_pricing.parse_split_spec_from_text("50-50") == {"bill_split_pct": 50, "cash_addon_inr": None}
    assert inventory_pricing.parse_split_spec_from_text("60/40 bill hai") == {"bill_split_pct": 60, "cash_addon_inr": None}
    assert inventory_pricing.parse_split_spec_from_text("full bill") == {"bill_split_pct": 100, "cash_addon_inr": None}
    assert inventory_pricing.parse_split_spec_from_text("+10k cash") == {"bill_split_pct": 100, "cash_addon_inr": 10000.0}

    assert inventory_pricing.parse_freight_reply_from_text(sb, "no freight")["external_freight_inr"] == 0.0
    f_cash = inventory_pricing.parse_freight_reply_from_text(sb, "800 cash")
    assert f_cash is None  # Without allow_bare_amount, bare "800 cash" needs freight keyword or waiting_freight
    f_cash_wait = inventory_pricing.parse_freight_reply_from_text(sb, "800 cash", allow_bare_amount=True)
    assert f_cash_wait["external_freight_inr"] == 800.0 and f_cash_wait["freight_payment_account_code"] == "cash_galla"
    f_rohit = inventory_pricing.parse_freight_reply_from_text(sb, "bhada 1200 rohit wallet")
    assert f_rohit["external_freight_inr"] == 1200.0 and f_rohit["freight_payment_account_code"] == "float_rohit"
    f_al = inventory_pricing.parse_freight_reply_from_text(sb, "800 already logged", allow_bare_amount=True)
    assert f_al["external_freight_inr"] == 800.0 and f_al["freight_mode"] == "already_logged"


@pytest.mark.asyncio
async def test_live_split_bill_and_paid_freight_zoho_undo_and_assign_exclusion():
    """50/50 bill (₹21,800 Open AP) + ₹1,200 Cash Galla freight -> Expense to Workshop Inventory, full ₹23k stock cost, atomic undo & excluded from Assign Expenses."""
    sb = _seed_split_sb()
    zoho_calls: list[tuple[str, str, dict | None]] = []

    async def fake_req(client, method, path, params=None, json_body=None):
        zoho_calls.append((method, path, json_body))
        if method == "GET" and path in ("/bills", "/expenses", "/journals"):
            return httpx.Response(200, json={path.strip("/"): []})
        if method == "GET" and path == "/chartofaccounts":
            return httpx.Response(200, json={"chartofaccounts": [
                {"account_id": "a-inv", "account_name": "Workshop Inventory", "account_type": "other_current_asset", "is_active": True},
                {"account_id": "a-cogs", "account_name": "Raw Materials COGS", "account_type": "cost_of_goods_sold", "is_active": True},
                {"account_id": "a-trp", "account_name": "Transport & Freight", "account_type": "expense", "is_active": True},
            ]})
        if method == "POST" and path == "/bills":
            return httpx.Response(201, json={"bill": {"bill_id": "zb-split-1", "status": "open"}})
        if method == "POST" and path == "/expenses":
            return httpx.Response(201, json={"expense": {"expense_id": "ze-frt-1"}})
        if method == "DELETE" and path in ("/bills/zb-split-1", "/expenses/ze-frt-1"):
            return httpx.Response(200, json={"message": "deleted"})
        raise AssertionError(f"Unexpected Zoho call: {method} {path}")

    fake_settings = Settings(zoho_client_id="c", zoho_client_secret="s", zoho_refresh_token="r", zoho_org_id="o")
    with (
        patch("app.services.zoho.get_settings", return_value=fake_settings),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
        patch("app.services.zoho.check_duplicate_bill", AsyncMock(return_value=None)),
        patch("app.services.zoho.best_effort_sync_after_mutation", AsyncMock()),
    ):
        res = await step_executors.execute_inventory_load(
            sb,
            settlement_mode="vendor_udhaar",
            vendor_id="v-split",
            invoice_no="KAV-501",
            bill_split_pct=50,
            external_freight_inr=1200.0,
            freight_mode="paid_now",
            freight_payment_account_id="acc-cash",
            reference_number="REF-SPLIT-1",
            lines=[
                {"destination": "stock", "material_name": "18mm Ply", "quantity": 10, "unit": "sheets", "taxable_amount_inr": 10000, "gst_amount_inr": 1800, "total_inr": 11800},
            ],
        )
    assert res["ok"] is True
    bill_post = next(b for m, p, b in zoho_calls if m == "POST" and p == "/bills")
    assert bill_post["line_items"][0]["rate"] == 2180.0  # ₹11,800 + ₹10,000 cash = ₹21,800 / 10
    assert "50/50 split" in bill_post["notes"]
    frt_post = next(b for m, p, b in zoho_calls if m == "POST" and p == "/expenses")
    assert frt_post["amount"] == 1200.0
    assert frt_post["reference_number"] == "REF-SPLIT-1-FRT"
    assert frt_post["paid_through_account_id"] == "z-cash"
    assert frt_post["account_id"] == "a-inv"

    sku = sb.store["inventory_items"][0]
    assert sku["on_hand_qty"] == 10.0 and sku["avg_unit_cost_inr"] == 2300.0  # ₹23,000 landed / 10
    mov = sb.store["inventory_movements"][0]
    assert mov["metadata"]["freight_zoho_txn_id"] == "ze-frt-1"
    assert mov["metadata"]["pricing_breakdown"]["cash_addon_inr"] == 10000.0
    assert mov["metadata"]["pricing_breakdown"]["external_freight_inr"] == 1200.0

    # Assign Expenses classification excludes capitalized freight expense
    triage = step_executors.classify_zoho_doc_for_triage(
        {"id": "ze-frt-1", "entry_type": "expense", "reference_number": "REF-SPLIT-1-FRT", "category_or_offset": "Workshop Inventory", "description": "[Inventory Freight] for Kaveri", "amount_inr": 1200.0},
        vendor_by_token={},
        inv_txn_ids={"zb-split-1", "ze-frt-1"},
        inv_refs={"REF-SPLIT-1", "REF-SPLIT-1-FRT"},
        labor_refs=set(),
        allocs_by_doc_id={},
    )
    assert triage["status"] == "inventory_managed" and triage["can_assign"] is False

    # Same-day Undo reverses BOTH Zoho Bill and Freight Expense!
    with (
        patch("app.services.zoho.get_settings", return_value=fake_settings),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
        patch("app.services.zoho.best_effort_sync_after_mutation", AsyncMock()),
    ):
        u_res = await step_executors.undo_inventory_movement(sb, mov["id"], actor_person_id="p-shr")
    assert u_res["ok"] is True
    deleted_paths = {p for m, p, _ in zoho_calls if m == "DELETE"}
    assert deleted_paths == {"/bills/zb-split-1", "/expenses/ze-frt-1"}
    assert sb.store["inventory_items"][0]["on_hand_qty"] == 0.0


@pytest.mark.asyncio
async def test_already_logged_freight_journal_and_rollback_on_freight_failure():
    sb = _seed_split_sb()
    zoho_calls: list[tuple[str, str, dict | None]] = []
    fail_freight = False

    async def fake_req(client, method, path, params=None, json_body=None):
        zoho_calls.append((method, path, json_body))
        if method == "GET" and path in ("/bills", "/journals"):
            return httpx.Response(200, json={path.strip("/"): []})
        if method == "GET" and path == "/chartofaccounts":
            return httpx.Response(200, json={"chartofaccounts": [
                {"account_id": "a-inv", "account_name": "Workshop Inventory", "account_type": "other_current_asset", "is_active": True},
                {"account_id": "a-cogs", "account_name": "Raw Materials COGS", "account_type": "cost_of_goods_sold", "is_active": True},
                {"account_id": "a-trp", "account_name": "Transport & Freight", "account_type": "expense", "is_active": True},
            ]})
        if method == "POST" and path == "/bills":
            return httpx.Response(201, json={"bill": {"bill_id": "zb-10", "status": "open"}})
        if method == "POST" and path == "/journals":
            if fail_freight:
                return httpx.Response(400, json={"message": "Journal rejected"})
            return httpx.Response(201, json={"journal": {"journal_id": "zj-frt-1"}})
        if method == "DELETE" and path == "/bills/zb-10":
            return httpx.Response(200, json={"message": "rolled back"})
        raise AssertionError(f"Unexpected Zoho call: {method} {path}")

    fake_settings = Settings(zoho_client_id="c", zoho_client_secret="s", zoho_refresh_token="r", zoho_org_id="o")
    with (
        patch("app.services.zoho.get_settings", return_value=fake_settings),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
        patch("app.services.zoho.check_duplicate_bill", AsyncMock(return_value=None)),
        patch("app.services.zoho.invalidate_zoho_ledger_cache") as mock_inv_cache,
        patch("app.services.zoho.best_effort_sync_after_mutation", AsyncMock()) as mock_sync,
    ):
        res = await step_executors.execute_inventory_load(
            sb,
            settlement_mode="vendor_udhaar",
            vendor_id="v-full",
            invoice_no="APX-10",
            external_freight_inr=1000.0,
            freight_mode="already_logged",
            reference_number="REF-AL-1",
            lines=[
                {"destination": "stock", "material_name": "Ply", "quantity": 1, "unit": "sheets", "total_inr": 1000},
                {"destination": "order", "project_id": "prj-1", "material_name": "Louver", "quantity": 1, "unit": "pcs", "total_inr": 1000},
            ],
        )
    assert res["ok"] is True
    assert mock_sync.call_count == 0
    assert mock_inv_cache.call_count >= 1
    j_post = next(b for m, p, b in zoho_calls if m == "POST" and p == "/journals")
    assert {ln["account_id"] for ln in j_post["line_items"] if ln["debit_or_credit"] == "debit"} == {"a-inv", "a-cogs"}
    assert any(ln["account_id"] == "a-trp" and ln["debit_or_credit"] == "credit" and ln["amount"] == 1000.0 for ln in j_post["line_items"])

    # Failure in freight rolls back primary Zoho bill cleanly
    fail_freight = True
    zoho_calls.clear()
    with (
        patch("app.services.zoho.get_settings", return_value=fake_settings),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
        patch("app.services.zoho.check_duplicate_bill", AsyncMock(return_value=None)),
    ):
        err_res = await step_executors.execute_inventory_load(
            sb,
            settlement_mode="vendor_udhaar",
            vendor_id="v-full",
            invoice_no="APX-11",
            external_freight_inr=500.0,
            freight_mode="already_logged",
            reference_number="REF-AL-2",
            lines=[{"destination": "stock", "material_name": "Glue", "quantity": 1, "unit": "pcs", "total_inr": 1000}],
        )
    assert err_res["ok"] is False
    assert any(m == "DELETE" and p == "/bills/zb-10" for m, p, _ in zoho_calls)


@pytest.mark.asyncio
async def test_telegram_freight_pause_vendor_default_and_shortcuts():
    sb = _seed_split_sb(default_split_pct=50)
    cart = draft_cart.TurnDraftCart()
    staged = json.loads(
        await action_tools.execute_action_tool(
            sb,
            "stage_inventory_action",
            {
                "action_kind": "load",
                "settlement_mode": "vendor_udhaar",
                "party_name": "Kaveri Ply House",
                "invoice_no": "K-100",
                "lines": [{"destination": "stock", "material_name": "18mm Ply", "quantity": 1, "unit": "sheets", "taxable_amount_inr": 100, "gst_amount_inr": 18, "total_inr": 118}],
            },
            cart=cart,
            acc_code_to_id={"cash_galla": "acc-cash", "axis": "acc-axis", "float_rohit": "acc-rohit"},
            ui_context=None,
            user_text="Kaveri bill",
            heard_transcript=None,
            domain_scope="munim",
        )
    )
    assert staged["ok"] is True and staged["staged"] is True
    g_out = await agent_core._process_goal_intent_item(
        sb,
        item=cart.items()[0],
        acc_code_to_id={"cash_galla": "acc-cash", "axis": "acc-axis", "float_rohit": "acc-rohit"},
        owner_person_id="p-shr",
        actor_label="Shreyansh",
        source_channel="telegram",
        domain_scope="munim",
        thinking_level="low",
        heard_transcript=None,
        uploaded_gcs_paths=[],
        ui_context={},
        telegram_chat_id=-1001,
        user_text="Kaveri bill",
    )
    assert g_out["status"] == "gathering_info"
    assert g_out["missing_slots"] == ["external_freight"]
    assert g_out["collected_slots"]["bill_split_pct"] == 50
    assert g_out["collected_slots"]["split_source"] == "vendor_default"
    kb = telegram_sweeper.build_goal_keyboard(g_out)
    assert any("No Freight" in btn["text"] for row in kb["inline_keyboard"] for btn in row)

    # Zero-LLM reply shortcut "60-40, 800 cash" updates ratio AND freight in one shot -> awaiting_confirmation!
    sb.table("agent_goals").update({"telegram_bot_msg_id": 501}).eq("id", g_out["goal_id"]).execute()
    with (
        patch("app.services.telegram_api.edit_message_text", AsyncMock()) as mock_edit,
        patch("app.services.telegram_api.send_message", AsyncMock(return_value={"result": {"message_id": 502}})) as mock_send,
    ):
        handled = await inventory_split_picker.try_handle_inventory_split_freight_reply(
            sb,
            chat_id=-1001,
            text="60-40, bhada 800 cash",
            reply_to_message_id=501,
            latest_message_id=55,
            open_goals=sb.store["agent_goals"],
        )
    assert handled is True and mock_edit.call_count == 1 and mock_send.call_count == 1
    g_after = sb.store["agent_goals"][0]
    assert g_after["status"] == "awaiting_confirmation"
    assert g_after["collected_slots"]["bill_split_pct"] == 60
    assert g_after["collected_slots"]["external_freight_inr"] == 800.0
    assert g_after["collected_slots"]["freight_payment_account_code"] == "cash_galla"


@pytest.mark.asyncio
async def test_api_vendor_split_crud_and_opening_inventory_split_no_zoho():
    sb = _seed_split_sb(default_split_pct=100)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        auth_type="supabase", identifier="shr@example.com", display_name="Shreyansh"
    )
    try:
        with (
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
            patch("app.services.zoho.push_mixed_inventory_load_to_zoho", side_effect=AssertionError("Opening must not hit Zoho")),
            patch("app.services.zoho.push_inventory_external_freight_to_zoho", side_effect=AssertionError("Opening freight must not hit Zoho")),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                r_patch = await client.patch("/api/munim/vendors/v-full", json={"default_bill_split_pct": 60})
                assert r_patch.status_code == 200
                assert r_patch.json()["vendor"]["default_bill_split_pct"] == 60

                r_open = await client.post(
                    "/api/inventory/load",
                    json={
                        "settlement_mode": "opening_balance",
                        "bill_split_pct": 50,
                        "external_freight_inr": 20,
                        "lines": [{
                            "destination": "stock",
                            "material_name": "Sunmica Sheet",
                            "quantity": 1,
                            "unit": "sheets",
                            "unit_rate_inr": 100,
                            "gst_pct": 18,
                        }],
                    },
                )
                assert r_open.status_code == 200
                ov = await client.get("/api/inventory/overview")
                assert ov.status_code == 200
                mov = ov.json()["movements"][0]
                assert mov["total_inr"] == 238.0
                assert mov["pricing_breakdown"]["cash_addon_inr"] == 100.0
                assert mov["pricing_breakdown"]["external_freight_inr"] == 20.0
                assert any(v["id"] == "v-full" and v["default_bill_split_pct"] == 60 for v in ov.json()["vendors"])
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_inline_split_freight_callbacks_and_opening_picker_back_preserves_buttons():
    from app.services import opening_picker

    sb = _seed_split_sb(default_split_pct=100)
    live_slots = {
        "operation_kind": "inventory_load",
        "settlement_mode": "vendor_udhaar",
        "vendor_id": "v-full",
        "party_name": "Apex Hardware",
        "invoice_no": "APX-99",
        "inventory_lines_json": json.dumps([
            {"destination": "stock", "material_name": "Ply", "quantity": 1, "unit": "sheets", "taxable_amount_inr": 100, "gst_amount_inr": 18, "total_inr": 118},
        ]),
    }
    sb.store["agent_goals"].append({
        "id": "g-live",
        "goal_type": "inventory_load",
        "domain_scope": "munim",
        "status": "gathering_info",
        "missing_slots": ["external_freight"],
        "pending_prompt": "Any freight?",
        "collected_slots": live_slots,
        "steps": [],
    })

    edits: list[dict] = []

    async def _cap_edit(**kw):
        edits.append(kw)
        return {"ok": True}

    with (
        patch("app.services.telegram_api.edit_message_text", side_effect=_cap_edit),
        patch("app.services.telegram_api.answer_callback_query", AsyncMock()),
    ):
        await inventory_split_picker.handle_inventory_split_callback(
            sb, cmd="ag_isplit", parts=["ag_isplit", "g-live"], chat_id=-1, message_id=10, cq_id="cq1"
        )
        assert any("60/40" in btn["text"] for row in edits[-1]["reply_markup"]["inline_keyboard"] for btn in row)

        await inventory_split_picker.handle_inventory_split_callback(
            sb, cmd="ag_iset", parts=["ag_iset", "g-live", "60"], chat_id=-1, message_id=10, cq_id="cq2"
        )
        g_live = next(g for g in sb.store["agent_goals"] if g["id"] == "g-live")
        assert g_live["collected_slots"]["bill_split_pct"] == 60
        assert g_live["status"] == "gathering_info"

        await inventory_split_picker.handle_inventory_split_callback(
            sb, cmd="ag_ifrt_no", parts=["ag_ifrt_no", "g-live"], chat_id=-1, message_id=10, cq_id="cq3"
        )
        g_live = next(g for g in sb.store["agent_goals"] if g["id"] == "g-live")
        assert g_live["status"] == "awaiting_confirmation"
        assert g_live["collected_slots"]["freight_checked"] is True

        await inventory_split_picker.handle_inventory_split_callback(
            sb, cmd="ag_ifrt_ask", parts=["ag_ifrt_ask", "g-live"], chat_id=-1, message_id=10, cq_id="cq4"
        )
        g_live = next(g for g in sb.store["agent_goals"] if g["id"] == "g-live")
        assert g_live["status"] == "gathering_info" and g_live["missing_slots"] == ["external_freight"]

    # Opening Inventory >=2 lines: ag_oback preserves [⚖️ Split] + [🚚 Freight] AND recalculates pricing_summary
    open_slots = {
        "operation_kind": "inventory_load",
        "settlement_mode": "opening_balance",
        "opening_locked": True,
        "bill_split_pct": 50,
        "external_freight_inr": 40.0,
        "freight_mode": "opening_only",
        "inventory_lines_json": json.dumps([
            {"destination": "stock", "material_name": "Item A", "quantity": 1, "unit": "pcs", "taxable_amount_inr": 100, "gst_amount_inr": 18, "total_inr": 118},
            {"destination": "stock", "material_name": "Item B", "quantity": 1, "unit": "pcs", "taxable_amount_inr": 100, "gst_amount_inr": 18, "total_inr": 118, "excluded": True},
        ]),
    }
    sb.store["agent_goals"].append({
        "id": "g-open",
        "goal_type": "inventory_load",
        "domain_scope": "inventory_opening",
        "status": "awaiting_confirmation",
        "missing_slots": [],
        "pending_prompt": "Opening?",
        "collected_slots": open_slots,
        "steps": [],
    })
    edits.clear()
    with (
        patch("app.services.telegram_api.edit_message_text", side_effect=_cap_edit),
        patch("app.services.telegram_api.answer_callback_query", AsyncMock()),
    ):
        await opening_picker.handle_opening_picker_callback(
            sb, cmd="ag_oback", parts=["ag_oback", "g-open"], chat_id=-1, message_id=20, cq_id="cq5"
        )
    kb_labels = [btn["text"] for row in edits[-1]["reply_markup"]["inline_keyboard"] for btn in row]
    assert any("Split: 50/50" in lb for lb in kb_labels)
    assert any("Frt: ₹40" in lb for lb in kb_labels)
    assert any("Pick Lines" in lb for lb in kb_labels)
    g_open = next(g for g in sb.store["agent_goals"] if g["id"] == "g-open")
    # Kept Item A keeps ONLY its own ₹118 + ₹100 cash + ₹20 freight = ₹238 (excluded Item B's ₹20 not shifted!)
    assert g_open["collected_slots"]["pricing_summary"]["final_landed_total_inr"] == 238.0


def _make_inv_goal(gid: str, *, bot_mid: int, age_minutes: int, missing_slots: list[str], status: str = "gathering_info", freight_inr: float | None = None, freight_acc: str | None = None, freight_checked: bool = False) -> dict:
    ts = (datetime.now(timezone.utc) - timedelta(minutes=age_minutes)).isoformat()
    slots: dict = {
        "operation_kind": "inventory_load",
        "settlement_mode": "vendor_udhaar",
        "party_name": "Kaveri Ply House",
        "vendor_id": "v-split",
        "invoice_no": f"INV-{gid}",
        "inventory_lines_json": json.dumps([
            {"destination": "stock", "material_name": "18mm Ply", "quantity": 1, "unit": "sheets", "taxable_amount_inr": 1000, "gst_amount_inr": 180, "total_inr": 1180},
        ]),
        "freight_checked": freight_checked,
    }
    if freight_inr is not None:
        slots["external_freight_inr"] = freight_inr
        slots["freight_mode"] = "paid_now"
    if freight_acc:
        slots["freight_payment_account_code"] = freight_acc
        slots["freight_payment_account_id"] = "acc-cash"
    return {
        "id": gid,
        "goal_type": "inventory_load",
        "domain_scope": "munim",
        "telegram_chat_id": -1001,
        "telegram_bot_msg_id": bot_mid,
        "status": status,
        "missing_slots": list(missing_slots),
        "pending_prompt": "Freight?",
        "collected_slots": slots,
        "steps": [],
        "updated_at": ts,
        "created_at": ts,
    }


@pytest.mark.asyncio
async def test_llm_preflight_and_process_goal_freight_backfill_no_name_error():
    from app.services.agent_core.schemas import GoalIntentItem

    acc_map = {"cash_galla": "acc-cash", "axis": "acc-axis", "float_rohit": "acc-rohit"}

    # 1) "Additional 2600 cash paid for freight" via preflight + _process_goal_intent_item
    sb = _seed_split_sb(default_split_pct=100)
    g1 = _make_inv_goal("g-frt-1", bot_mid=713, age_minutes=2, missing_slots=["external_freight"])
    sb.store["agent_goals"].append(g1)
    item1 = GoalIntentItem(target_open_goal_id="g-frt-1", operation_kind="inventory_load", summary_title="Update freight")
    miss1, slots1 = action_tools.preflight_goal_item_missing_slots(
        sb, item1, acc_code_to_id=acc_map, ui_context=None,
        user_text="Additional 2600 cash paid for freight", heard_transcript=None, telegram_chat_id=-1001,
    )
    assert miss1 == []
    assert slots1["external_freight_inr"] == 2600.0
    assert slots1["freight_payment_account_code"] == "cash_galla"
    assert slots1["freight_payment_account_id"] == "acc-cash"

    g_out1 = await agent_core._process_goal_intent_item(
        sb, item=item1, acc_code_to_id=acc_map, owner_person_id="p-shr", actor_label="Shreyansh",
        source_channel="telegram", domain_scope="munim", thinking_level="low", heard_transcript=None,
        uploaded_gcs_paths=[], ui_context={}, telegram_chat_id=-1001,
        user_text="Additional 2600 cash paid for freight",
    )
    assert g_out1["status"] == "awaiting_confirmation"
    assert g_out1["collected_slots"]["external_freight_inr"] == 2600.0
    assert g_out1["collected_slots"]["freight_payment_account_code"] == "cash_galla"

    # 2) Two-step via preflight: "2600 pickup bhada" -> ["freight_payment_account_code"] -> "cash" / "already logged"
    sb2 = _seed_split_sb(default_split_pct=100)
    g2 = _make_inv_goal("g-frt-2", bot_mid=714, age_minutes=2, missing_slots=["external_freight"])
    sb2.store["agent_goals"].append(g2)
    item2 = GoalIntentItem(target_open_goal_id="g-frt-2", operation_kind="inventory_load", summary_title="Update freight")
    miss2, slots2 = action_tools.preflight_goal_item_missing_slots(
        sb2, item2, acc_code_to_id=acc_map, ui_context=None,
        user_text="2600 pickup bhada", heard_transcript=None, telegram_chat_id=-1001,
    )
    assert miss2 == ["freight_payment_account_code"]
    assert slots2["external_freight_inr"] == 2600.0

    # Persist step-1 state, then reply "cash" and "already logged"
    sb2.table("agent_goals").update({"collected_slots": slots2, "missing_slots": miss2}).eq("id", "g-frt-2").execute()
    miss_cash, slots_cash = action_tools.preflight_goal_item_missing_slots(
        sb2, item2, acc_code_to_id=acc_map, ui_context=None,
        user_text="cash", heard_transcript=None, telegram_chat_id=-1001,
    )
    assert miss_cash == [] and slots_cash["freight_mode"] == "paid_now" and slots_cash["freight_payment_account_code"] == "cash_galla"

    miss_al, slots_al = action_tools.preflight_goal_item_missing_slots(
        sb2, item2, acc_code_to_id=acc_map, ui_context=None,
        user_text="already logged", heard_transcript=None, telegram_chat_id=-1001,
    )
    assert miss_al == [] and slots_al["freight_mode"] == "already_logged"
    assert slots_al["freight_payment_account_code"] is None and slots_al["freight_payment_account_id"] is None


@pytest.mark.asyncio
async def test_shortcut_freshness_targeting_and_two_step_account_reply():
    # Stale card (14h) + fresh card (2m) -> auto-targets fresh card when reply_to_message_id is None
    sb = _seed_split_sb(default_split_pct=100)
    stale = _make_inv_goal("g-stale", bot_mid=704, age_minutes=14 * 60, missing_slots=["external_freight"])
    fresh = _make_inv_goal("g-fresh", bot_mid=713, age_minutes=2, missing_slots=["external_freight"])
    sb.store["agent_goals"].extend([stale, fresh])
    with (
        patch("app.services.telegram_api.edit_message_text", AsyncMock()),
        patch("app.services.telegram_api.send_message", AsyncMock(return_value={"result": {"message_id": 720}})),
    ):
        handled = await inventory_split_picker.try_handle_inventory_split_freight_reply(
            sb, chat_id=-1001, text="2600 pickup bhada", reply_to_message_id=None,
            latest_message_id=715, open_goals=sb.store["agent_goals"],
        )
        assert handled is True
        g_stale = next(g for g in sb.store["agent_goals"] if g["id"] == "g-stale")
        g_fresh = next(g for g in sb.store["agent_goals"] if g["id"] == "g-fresh")
        assert g_stale["missing_slots"] == ["external_freight"]
        assert g_fresh["missing_slots"] == ["freight_payment_account_code"]
        assert g_fresh["collected_slots"]["external_freight_inr"] == 2600.0

        # Step 2 account-only reply ("cash") clears missing account
        handled2 = await inventory_split_picker.try_handle_inventory_split_freight_reply(
            sb, chat_id=-1001, text="cash", reply_to_message_id=None,
            latest_message_id=716, open_goals=sb.store["agent_goals"],
        )
        assert handled2 is True
        g_fresh = next(g for g in sb.store["agent_goals"] if g["id"] == "g-fresh")
        assert g_fresh["status"] == "awaiting_confirmation"
        assert g_fresh["collected_slots"]["freight_payment_account_code"] == "cash_galla"

    # Two fresh cards without Reply -> defers to Gemini (False); with Reply -> updates only replied card
    sb_two = _seed_split_sb(default_split_pct=100)
    f1 = _make_inv_goal("g-f1", bot_mid=801, age_minutes=2, missing_slots=["external_freight"])
    f2 = _make_inv_goal("g-f2", bot_mid=802, age_minutes=2, missing_slots=["external_freight"])
    sb_two.store["agent_goals"].extend([f1, f2])
    with (
        patch("app.services.telegram_api.edit_message_text", AsyncMock()),
        patch("app.services.telegram_api.send_message", AsyncMock(return_value={"result": {"message_id": 810}})),
    ):
        assert await inventory_split_picker.try_handle_inventory_split_freight_reply(
            sb_two, chat_id=-1001, text="2600 cash", reply_to_message_id=None,
            latest_message_id=805, open_goals=sb_two.store["agent_goals"],
        ) is False
        assert await inventory_split_picker.try_handle_inventory_split_freight_reply(
            sb_two, chat_id=-1001, text="2600 cash", reply_to_message_id=802,
            latest_message_id=806, open_goals=sb_two.store["agent_goals"],
        ) is True
    assert next(g for g in sb_two.store["agent_goals"] if g["id"] == "g-f1")["missing_slots"] == ["external_freight"]
    assert next(g for g in sb_two.store["agent_goals"] if g["id"] == "g-f2")["collected_slots"]["external_freight_inr"] == 2600.0


@pytest.mark.asyncio
async def test_shortcut_anti_hijack_and_phrasing_matrix():
    with (
        patch("app.services.telegram_api.edit_message_text", AsyncMock()),
        patch("app.services.telegram_api.send_message", AsyncMock(return_value={"result": {"message_id": 900}})),
    ):
        # Negative cases on step 1 (waiting external_freight) and step 2 (waiting freight_payment_account_code)
        for missing, frt in ((["external_freight"], None), (["freight_payment_account_code"], 2600.0)):
            for bad_txt in ("500 chai cash", "2000 Ramesh advance cash"):
                sb = _seed_split_sb(default_split_pct=100)
                sb.store["agent_goals"].append(_make_inv_goal("g-1", bot_mid=10, age_minutes=2, missing_slots=missing, freight_inr=frt))
                assert await inventory_split_picker.try_handle_inventory_split_freight_reply(
                    sb, chat_id=-1001, text=bad_txt, reply_to_message_id=None,
                    latest_message_id=11, open_goals=sb.store["agent_goals"],
                ) is False, f"Unexpectedly hijacked {bad_txt!r} for missing={missing}"

        # Step-2 "already logged" shortcut works cleanly
        sb_al = _seed_split_sb(default_split_pct=100)
        sb_al.store["agent_goals"].append(_make_inv_goal("g-al", bot_mid=10, age_minutes=2, missing_slots=["freight_payment_account_code"], freight_inr=2600.0))
        assert await inventory_split_picker.try_handle_inventory_split_freight_reply(
            sb_al, chat_id=-1001, text="already logged", reply_to_message_id=None,
            latest_message_id=11, open_goals=sb_al.store["agent_goals"],
        ) is True
        g_al = sb_al.store["agent_goals"][0]
        assert g_al["status"] == "awaiting_confirmation" and g_al["collected_slots"]["freight_mode"] == "already_logged"

        # Positive phrasings matrix without Reply
        for txt, expect_acc in (
            ("2600 cash", "cash_galla"),
            ("2600 pickup bhada", None),
            ("Additional 2600 cash paid for freight", "cash_galla"),
            ("2600 freight cash diya iss bill pe", "cash_galla"),
        ):
            sb_ok = _seed_split_sb(default_split_pct=100)
            sb_ok.store["agent_goals"].append(_make_inv_goal("g-ok", bot_mid=10, age_minutes=2, missing_slots=["external_freight"]))
            assert await inventory_split_picker.try_handle_inventory_split_freight_reply(
                sb_ok, chat_id=-1001, text=txt, reply_to_message_id=None,
                latest_message_id=12, open_goals=sb_ok.store["agent_goals"],
            ) is True, f"Failed to parse {txt!r}"
            g_ok = sb_ok.store["agent_goals"][0]
            assert g_ok["collected_slots"]["external_freight_inr"] == 2600.0
            assert g_ok["collected_slots"].get("freight_payment_account_code") == expect_acc

        # "no" does NOT clear freight when card is already awaiting_confirmation
        sb_conf = _seed_split_sb(default_split_pct=100)
        sb_conf.store["agent_goals"].append(
            _make_inv_goal("g-c", bot_mid=10, age_minutes=2, missing_slots=[], status="awaiting_confirmation", freight_inr=2600.0, freight_acc="cash_galla", freight_checked=True)
        )
        assert await inventory_split_picker.try_handle_inventory_split_freight_reply(
            sb_conf, chat_id=-1001, text="no", reply_to_message_id=None,
            latest_message_id=13, open_goals=sb_conf.store["agent_goals"],
        ) is False
        assert sb_conf.store["agent_goals"][0]["collected_slots"]["external_freight_inr"] == 2600.0
