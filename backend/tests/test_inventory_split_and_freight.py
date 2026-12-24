"""Tests for Bill/Cash Split Billing, External Freight Landed Costing, Zoho Accounting, Telegram Picker & APIs."""

from __future__ import annotations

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
