"""Wave A (Speed Wins) & Wave B (Robustness Hardening) regression tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.config import Settings, get_settings
from app.main import app
from app.routers import telegram as tg_router
from app.services import agent_core, agent_tools, attendance_ocr, db_pagination, step_executors, telegram_sweeper, zoho
from app.services.agent_core import media_prep
from app.services.goal_primitives import claim_goal_for_execution
from tests.conftest import FakeSupabase, FakeTable


def _prod_settings(**overrides) -> Settings:
    base = dict(
        app_env="production",
        gcp_project_id="proj-1",
        app_base_url="https://munim.example.com",
        telegram_webhook_secret="sec-tg",
        cron_auth_secret="cron-sec",
        allowed_telegram_user_ids="1001",
        telegram_bot_token="bot-tok",
        telegram_burst_debounce_seconds=2.5,
        telegram_text_debounce_seconds=0.8,
        telegram_media_debounce_seconds=2.0,
    )
    base.update(overrides)
    return Settings(**base)


def test_smart_burst_debounce_splits_text_vs_media():
    cfg = _prod_settings()
    text_msg = {"message_id": 1, "text": "500 chai cash"}
    voice_msg = {"message_id": 2, "voice": {"file_id": "v1"}}
    photo_msg = {"message_id": 3, "photo": [{"file_id": "p1"}]}
    doc_msg = {"message_id": 4, "document": {"file_id": "d1"}}
    album_msg = {"message_id": 5, "media_group_id": "mg-1", "text": "caption"}

    assert telegram_sweeper.select_burst_debounce_seconds(text_msg, cfg) == 0.8
    assert telegram_sweeper.select_burst_debounce_seconds(voice_msg, cfg) == 0.8
    assert telegram_sweeper.select_burst_debounce_seconds(photo_msg, cfg) == 2.0
    assert telegram_sweeper.select_burst_debounce_seconds(doc_msg, cfg) == 2.0
    assert telegram_sweeper.select_burst_debounce_seconds(album_msg, cfg) == 2.0

    # Mixed burst starting with text then getting a photo upgrades to 2.0s media wait
    mixed_rows = [
        {"telegram_update_id": 1, "raw_payload": {"message": text_msg}},
        {"telegram_update_id": 2, "raw_payload": {"message": photo_msg}},
    ]
    assert telegram_sweeper.select_claimed_burst_debounce_seconds(mixed_rows, 0.8, cfg) == 2.0
    assert telegram_sweeper.select_claimed_burst_debounce_seconds([mixed_rows[0]], 0.8, cfg) == 0.8

    zero_cfg = _prod_settings(telegram_burst_debounce_seconds=0.0)
    assert telegram_sweeper.select_burst_debounce_seconds(photo_msg, zero_cfg) == 0.0
    assert telegram_sweeper.select_claimed_burst_debounce_seconds(mixed_rows, 0.0, zero_cfg) == 0.0


@pytest.mark.asyncio
async def test_edited_message_dedups_and_sends_hint_without_buffering():
    sb = FakeSupabase(
        {
            "people": [{"id": "p-1", "full_name": "Shreyansh", "telegram_user_id": 1001, "is_active": True}],
            "telegram_webhook_dedup": [],
            "telegram_inbox_buffer": [],
        }
    )
    app.dependency_overrides[get_settings] = lambda: _prod_settings()
    dispatched: list[tuple[dict, float]] = []
    edit_payload = {
        "update_id": 9001,
        "edited_message": {
            "message_id": 55,
            "from": {"id": 1001, "first_name": "Shreyansh"},
            "chat": {"id": -1001, "type": "supergroup"},
            "text": "500 chai cash edited",
        },
    }
    unauth_edit = {
        "update_id": 9002,
        "edited_message": {
            "message_id": 56,
            "from": {"id": 9999, "first_name": "Stranger"},
            "chat": {"id": -1001, "type": "supergroup"},
            "text": "hacker",
        },
    }

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with (
                patch("app.routers.telegram.get_supabase_admin", return_value=sb),
                patch(
                    "app.routers.telegram._dispatch_to_cloud_tasks",
                    side_effect=lambda p, s, delay_seconds=0.0: dispatched.append((p, delay_seconds)),
                ),
            ):
                r1 = await client.post(
                    "/telegram/webhook",
                    headers={"X-Telegram-Bot-Api-Secret-Token": "sec-tg"},
                    json=edit_payload,
                )
                assert r1.status_code == 200 and r1.json() == {"ok": True, "ignored": "edited_message"}
                assert sb.store["telegram_inbox_buffer"] == []
                assert len(dispatched) == 1
                assert dispatched[0][0]["edited_message_hint"] == {"chat_id": -1001, "message_id": 55}

                # Duplicate edited_message update_id is deduped cleanly
                r_dup = await client.post(
                    "/telegram/webhook",
                    headers={"X-Telegram-Bot-Api-Secret-Token": "sec-tg"},
                    json=edit_payload,
                )
                assert r_dup.status_code == 200 and r_dup.json() == {"ok": True, "deduped": True}
                assert len(dispatched) == 1

                # Unauthorized edited_message is silently ignored
                r_unauth = await client.post(
                    "/telegram/webhook",
                    headers={"X-Telegram-Bot-Api-Secret-Token": "sec-tg"},
                    json=unauth_edit,
                )
                assert r_unauth.status_code == 200 and r_unauth.json() == {"ok": True, "ignored": "unauthorized_user"}
                assert len(dispatched) == 1

            # Worker sends the 1-line hint when given edited_message_hint task payload
            send_mock = AsyncMock(return_value={"result": {"message_id": 77}})
            with patch("app.routers.telegram.telegram_api.send_message", send_mock):
                r_w = await client.post(
                    "/tasks/telegram-worker",
                    headers={"X-Cron-Secret": "cron-sec"},
                    json=dispatched[0][0],
                )
            assert r_w.status_code == 200
            assert send_mock.await_count == 1
            assert send_mock.call_args.kwargs["text"] == telegram_sweeper.EDITED_MESSAGE_HINT
            assert send_mock.call_args.kwargs["reply_to_message_id"] == 55
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_telegram_confirm_edits_receipt_before_owner_pulse_sync():
    sb = FakeSupabase(
        {
            "people": [{"id": "p-shr", "full_name": "Shreyansh", "telegram_user_id": 1001, "is_active": True}],
            "agent_goals": [
                {
                    "id": "g-sync-order",
                    "status": "awaiting_confirmation",
                    "domain_scope": "munim",
                    "summary_title": "Expense 500",
                    "collected_slots": {"operation_kind": "expense", "amount_inr": 500, "payment_account_id": "acc-1"},
                    "steps": [{"step_index": 0, "operation": "expense", "status": "pending"}],
                    "undo_event_ids": [],
                    "metadata": {},
                }
            ],
        }
    )
    events: list[str] = []

    async def fake_confirm(*_args, **kwargs):
        assert kwargs.get("defer_balance_sync") is True
        events.append("confirm_done")
        return {
            "goal_id": "g-sync-order",
            "status": "completed",
            "receipt": "Recorded Rs 500",
            "undo_available": True,
            "needs_balance_sync": True,
        }

    async def fake_edit(**_kwargs):
        events.append("telegram_edit")
        return {"ok": True}

    async def fake_pulse(_sb):
        events.append("owner_pulse_sync")

    with (
        patch("app.routers.telegram.agent_core.confirm_and_execute_goal", side_effect=fake_confirm),
        patch("app.routers.telegram.telegram_api.edit_message_text", side_effect=fake_edit),
        patch("app.routers.telegram.zoho.best_effort_sync_after_mutation", side_effect=fake_pulse),
        patch("app.routers.telegram.opening_picker.validate_opening_selection_before_confirm", return_value=None),
    ):
        res = await tg_router._handle_agent_callback(
            sb,
            {
                "id": "cq-1",
                "data": "ag_confirm:g-sync-order",
                "from": {"id": 1001, "first_name": "Shreyansh"},
                "message": {"message_id": 88, "chat": {"id": -1001}},
            },
            already_answered=True,
        )

    assert res == {"ok": True}
    assert events == ["confirm_done", "telegram_edit", "owner_pulse_sync"]


@pytest.mark.asyncio
async def test_parallel_media_prep_and_audio_required_transcript_schema():
    # Global INTERACTION_TOOLS_SCHEMA must stay untouched when building audio tool copy
    orig_reqs = {
        t["name"]: list((t.get("parameters") or {}).get("required") or [])
        for t in agent_tools.INTERACTION_TOOLS_SCHEMA
    }
    audio_tools = media_prep.build_turn_tools(agent_tools.INTERACTION_TOOLS_SCHEMA, has_audio=True)
    for t in audio_tools:
        if t["name"] == "stage_financial_entry":
            assert "heard_transcript" in t["parameters"]["required"]
    for t in agent_tools.INTERACTION_TOOLS_SCHEMA:
        assert list((t.get("parameters") or {}).get("required") or []) == orig_reqs[t["name"]]

    uploaded: list[str] = []

    def fake_triage(*_args, **_kwargs):
        return SimpleNamespace(media_kind="supplier_bill", ocr_difficulty=0.2, recommended_thinking="low", confidence=0.9)

    def fake_upload_img(path, *_args, **_kwargs):
        uploaded.append(path)
        return path

    sb = FakeSupabase(
        {
            "people": [],
            "vendors": [],
            "customers": [],
            "projects": [],
            "payment_accounts": [],
            "agent_goals": [],
            "inventory_items": [],
            "workshop_memory": [],
        }
    )
    fake_client = MagicMock()
    fake_client.interactions.create.return_value = SimpleNamespace(
        id="int-media-1",
        steps=[],
        output_text='{"intent_category":"direct_answer","direct_reply_text":"Checked."}',
    )

    with (
        patch("app.services.decisions_triage.triage_media_upload", side_effect=fake_triage) as tri_mock,
        patch("app.services.storage.upload_image_as_webp", side_effect=fake_upload_img),
        patch("app.services.agent_core.get_settings", return_value=Settings(gemini_api_key="test-key")),
        patch("app.services.agent_core._get_interactions_client", return_value=fake_client),
    ):
        out = await agent_core.run_agent_turn(
            sb,
            owner_person_id="p-1",
            actor_label="Shreyansh",
            source_channel="telegram",
            domain_scope="munim",
            text="Check these 2 bills",
            media_files=[(b"\xff\xd8\xff\xe0img1", "image/jpeg"), (b"\xff\xd8\xff\xe0img2", "image/jpeg")],
        )

    assert out["kind"] == "direct_answer"
    assert tri_mock.call_count == 2
    assert len(uploaded) == 2


@pytest.mark.asyncio
async def test_300s_stale_reclaim_windows_for_telegram_and_goals():
    assert tg_router._STALE_CLAIM_SECONDS == 300
    now_utc = datetime.now(timezone.utc)
    sb = FakeSupabase(
        {
            "telegram_inbox_buffer": [
                {
                    "id": "buf-120",
                    "chat_id": -1001,
                    "user_id": 1001,
                    "status": "claimed",
                    "claimed_at": (now_utc - timedelta(seconds=120)).isoformat(),
                    "created_at": (now_utc - timedelta(seconds=130)).isoformat(),
                },
            ],
            "agent_goals": [
                {
                    "id": "g-120",
                    "status": "executing",
                    "updated_at": (now_utc - timedelta(seconds=120)).isoformat(),
                },
                {
                    "id": "g-360",
                    "status": "executing",
                    "updated_at": (now_utc - timedelta(seconds=360)).isoformat(),
                },
            ],
        }
    )
    # 120s claimed burst must NOT be stolen yet
    assert await tg_router._claim_next_telegram_burst(sb, -1001, 1001, 0.0, apply_debounce=False) == []
    # 360s claimed burst IS reclaimed
    sb.store["telegram_inbox_buffer"][0]["claimed_at"] = (now_utc - timedelta(seconds=360)).isoformat()
    reclaimed_buf = await tg_router._claim_next_telegram_burst(sb, -1001, 1001, 0.0, apply_debounce=False)
    assert len(reclaimed_buf) == 1 and reclaimed_buf[0]["id"] == "buf-120"

    assert claim_goal_for_execution(sb, "g-120") is None
    assert claim_goal_for_execution(sb, "g-360")["id"] == "g-360"


@pytest.mark.asyncio
async def test_pagination_over_1000_rows_and_production_skips_whos_view():
    sb_rows = [{"id": f"r-{i:04d}", "val": i} for i in range(1250)]
    sb_pag = FakeSupabase({"items": sb_rows})
    fetched = db_pagination.fetch_all_rows(
        lambda: sb_pag.table("items").select("*").order("id"), page_size=1000
    )
    assert len(fetched) == 1250 and fetched[-1]["id"] == "r-1249"

    # check_duplicate_opening_invoice finds an invoice sitting past row #1000
    movs_1200 = [
        {
            "id": f"m-{i:04d}",
            "batch_id": f"b-{i:04d}",
            "vendor_id": None,
            "invoice_no": f"INV-{i:04d}",
            "total_inr": 100.0,
            "is_undone": False,
            "metadata": {"opening_supplier_name": "Alpha Ply"},
        }
        for i in range(1200)
    ]
    movs_1200[1150]["invoice_no"] = "RP-9988"
    sb_dup = FakeSupabase({"inventory_movements": movs_1200, "vendors": [], "historical_archive": []})
    dup = step_executors.check_duplicate_opening_invoice(
        sb_dup, invoice_no="RP-9988", supplier_name="Alpha Ply", total_inr=100.0
    )
    assert dup is not None and dup["batch_id"] == "b-1150"

    # _load_month_existing_rows returns >1000 attendance rows
    att_1100 = [
        {"id": f"a-{i:04d}", "person_id": "p-1", "work_date": f"2026-11-{(i % 28) + 1:02d}"}
        for i in range(1100)
    ]
    sb_att = FakeSupabase({"worker_attendance": att_1100})
    loaded_att = attendance_ocr._load_month_existing_rows(sb_att, "2026-11")
    assert len(loaded_att) == 1100

    # execute_site_labor_batch dedups cleanly with reference filter
    alloc_res = await step_executors.execute_site_labor_batch(
        FakeSupabase(
            {
                "projects": [{"id": "prj-1", "project_code": "PRJ-1", "customer_name": "Mehta", "cost_cache_inr": 0.0}],
                "attendance_month_locks": [],
                "labor_allocations": [
                    {
                        "id": "al-1",
                        "batch_id": "batch-existing",
                        "is_undone": False,
                        "total_inr": 1500.0,
                        "zoho_reference_number": "MUNIM-REF123-W0",
                    }
                ],
            }
        ),
        project_id="prj-1",
        allocation_date="2026-12-01",
        lines=[{"person_id": "p-1", "days": 1.0}],
        reference_number="MUNIM-REF123",
    )
    assert alloc_res["ok"] is True and alloc_res["deduped"] is True

    # /api/production/overview paginates >1000 item_materials and NEVER reads v_whos_doing_what
    class _SpySupabase(FakeSupabase):
        def __init__(self, initial):
            super().__init__(initial)
            self.queried_tables: list[str] = []

        def table(self, name: str) -> FakeTable:
            self.queried_tables.append(name)
            return super().table(name)

    spy_sb = _SpySupabase(
        {
            "people": [{"id": "p-1", "full_name": "Shreyansh", "email": "s@example.com", "person_type": "operator", "can_login_prod": True, "can_login_munim": True, "is_active": True}],
            "workshop_stages": [],
            "material_categories": [],
            "project_pipeline_stages": [],
            "material_track_stages": [],
            "payment_track_stages": [],
            "customers": [{"id": "c-1", "full_name": "Mehta", "is_active": True}],
            "projects": [{"id": "prj-1", "project_type": "customer", "project_code": "PRJ-1", "customer_id": "c-1", "customer_name": "Mehta", "pipeline_stage": "execution", "updated_at": "2026-12-01"}],
            "project_items": [{"id": "it-1", "project_id": "prj-1", "item_name": "Bed", "quantity": 1, "created_at": "2026-12-01"}],
            "item_materials": [
                {"id": f"mat-{i:04d}", "project_id": "prj-1", "item_id": "it-1", "material_name": f"Mat {i}", "quantity": 1, "unit": "pcs", "category": "ply_wood", "status": "needed", "created_at": "2026-12-01"}
                for i in range(1150)
            ],
            "inventory_movements": [],
            "inventory_items": [{"id": "sku-1", "name": "18mm Ply", "category": "ply_wood", "unit": "sheets", "aliases": [], "avg_unit_cost_inr": 1000, "on_hand_qty": 5, "is_active": True}],
            "v_needs_info_queue": [],
        }
    )
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        auth_type="supabase", identifier="s@example.com", display_name="Shreyansh"
    )
    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=spy_sb):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                ov = await client.get("/api/production/overview")
                assert ov.status_code == 200
                body = ov.json()
                assert body["whos_doing_what"] == []
                assert len(body["orders"][0]["item_materials"]) == 1150
                assert len(body["inventory_items"]) == 1
                assert "v_whos_doing_what" not in spy_sb.queried_tables
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_zoho_429_backoff_no_partial_passbook_cache_and_decimal_rounding():
    zoho_cfg = Settings(zoho_client_id="c", zoho_client_secret="s", zoho_refresh_token="r", zoho_org_id="o")

    # 1. 429 honors Retry-After and GET retries 503 while POST does NOT retry 503
    req_get = httpx.Request("GET", "https://www.zohoapis.in/books/v3/bills")
    req_post = httpx.Request("POST", "https://www.zohoapis.in/books/v3/expenses")
    mock_client = AsyncMock()
    mock_client.request.side_effect = [
        httpx.Response(429, headers={"Retry-After": "2"}, request=req_get),
        httpx.Response(503, request=req_get),
        httpx.Response(200, json={"code": 0, "bills": []}, request=req_get),
        httpx.Response(503, request=req_post),
    ]
    sleeps: list[float] = []

    async def fake_sleep(sec: float):
        sleeps.append(sec)

    with (
        patch("app.services.zoho.get_settings", return_value=zoho_cfg),
        patch("app.services.zoho._get_access_token", AsyncMock(return_value="tok")),
        patch("app.services.zoho.client.asyncio.sleep", side_effect=fake_sleep),
    ):
        r_ok = await zoho._zoho_request(mock_client, "GET", "/bills")
        r_post = await zoho._zoho_request(mock_client, "POST", "/expenses", json_body={"amount": 10})

    assert r_ok.status_code == 200
    assert sleeps == [2.0, 1.5]
    assert r_post.status_code == 503
    assert mock_client.request.call_count == 4

    # 2. Failed/partial Zoho passbook page must NOT populate _LEDGER_ENDPOINT_CACHE
    zoho._LEDGER_ENDPOINT_CACHE.clear()

    async def fake_passbook_req(_c, _m, path, **_kw):
        if path == "/expenses":
            return httpx.Response(500, json={"message": "Internal"})
        return httpx.Response(200, json={path.lstrip("/"): [], "page_context": {"has_more_page": False}})

    with (
        patch("app.services.zoho.get_settings", return_value=zoho_cfg),
        patch("app.services.zoho._zoho_request", side_effect=fake_passbook_req),
    ):
        pb = await zoho.query_ledger_passbook(None, entry_type="expense")

    assert pb["partial_zoho_error"] is True
    assert not any(ck[1] == "expenses" for ck in zoho._LEDGER_ENDPOINT_CACHE)
    assert any(ck[1] == "banktransactions" for ck in zoho._LEDGER_ENDPOINT_CACHE)

    # 3. Decimal paisa quantization ensures sum(debit lines) == credit line cleanly
    posted_journals: list[dict] = []

    async def fake_journal_post(_c, _ep, payload, **_kw):
        posted_journals.append(payload)
        return httpx.Response(200, json={"journal": {"journal_id": "zj-dec-1"}})

    with (
        patch("app.services.zoho.get_settings", return_value=zoho_cfg),
        patch("app.services.zoho._find_existing_by_reference", AsyncMock(return_value=None)),
        patch(
            "app.services.zoho._get_chart_of_accounts",
            AsyncMock(
                return_value=[
                    {"account_id": "coa-wi", "account_name": "Workshop Inventory", "account_type": "stock", "is_active": True},
                    {"account_id": "coa-rm", "account_name": "Raw Materials", "account_type": "cost_of_goods_sold", "is_active": True},
                    {"account_id": "coa-op", "account_name": "Opening Balance Offset", "account_type": "equity", "is_active": True},
                ]
            ),
        ),
        patch("app.services.zoho._post_zoho_with_order_tag_fallback", side_effect=fake_journal_post),
    ):
        j_res = await zoho.push_mixed_inventory_load_to_zoho(
            None,
            settlement_mode="manual",
            reference_number="REF-DEC-1",
            lines=[
                {"destination": "stock", "material_label": "A", "quantity": 1, "unit": "pcs", "total_inr": 33.334},
                {"destination": "stock", "material_label": "B", "quantity": 1, "unit": "pcs", "total_inr": 33.334},
                {"destination": "stock", "material_label": "C", "quantity": 1, "unit": "pcs", "total_inr": 33.334},
            ],
        )

    assert j_res["ok"] is True
    li = posted_journals[0]["line_items"]
    debits = sum(x["amount"] for x in li if x["debit_or_credit"] == "debit")
    credit = sum(x["amount"] for x in li if x["debit_or_credit"] == "credit")
    assert round(debits, 2) == credit == 99.99


@pytest.mark.asyncio
async def test_web_inventory_idempotency_keys_prevent_double_writes():
    sb = FakeSupabase(
        {
            "people": [{"id": "p-shr", "full_name": "Shreyansh", "email": "shr@example.com", "person_type": "operator", "can_login_prod": True, "is_active": True}],
            "payment_accounts": [{"id": "acc-cash", "code": "cash_galla", "display_name": "Cash Galla", "is_active": True}],
            "vendors": [],
            "customers": [{"id": "c-1", "full_name": "Ambure Ji", "is_active": True}],
            "projects": [{"id": "prj-1", "project_code": "PRJ-1", "customer_id": "c-1", "customer_name": "Ambure Ji", "cost_cache_inr": 0.0, "status": "active", "pipeline_stage": "execution"}],
            "project_items": [],
            "item_materials": [],
            "stage_events": [],
            "inventory_items": [
                {"id": "sku-1", "name": "18mm Ply", "category": "ply_wood", "unit": "sheets", "on_hand_qty": 10.0, "avg_unit_cost_inr": 1000.0, "last_purchase_rate_inr": 1000.0, "is_active": True, "aliases": []}
            ],
            "inventory_movements": [],
        }
    )
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        auth_type="supabase", identifier="shr@example.com", display_name="Shreyansh"
    )
    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                # 1. Duplicate paid_now load via body idempotency_key
                load_body = {
                    "settlement_mode": "paid_now",
                    "payment_account_id": "acc-cash",
                    "idempotency_key": "load-key-111",
                    "lines": [{"destination": "stock", "inventory_item_id": "sku-1", "material_name": "18mm Ply", "quantity": 5, "unit": "sheets", "unit_rate_inr": 1000}],
                }
                r1 = await client.post("/api/inventory/load", json=load_body)
                r2 = await client.post("/api/inventory/load", json=load_body)
                assert r1.status_code == 200 and r2.status_code == 200
                assert r2.json().get("deduped") is True
                assert sb.store["inventory_items"][0]["on_hand_qty"] == 15.0

                # 2. Duplicate rate_pending load (now retains zoho_reference_number for dedup!)
                rp_body = {
                    "settlement_mode": "rate_pending",
                    "idempotency_key": "rp-key-222",
                    "lines": [{"destination": "stock", "inventory_item_id": "sku-1", "material_name": "18mm Ply", "quantity": 3, "unit": "sheets"}],
                }
                rp1 = await client.post("/api/inventory/load", json=rp_body)
                rp2 = await client.post("/api/inventory/load", json=rp_body)
                assert rp1.status_code == 200 and rp2.status_code == 200
                assert rp2.json().get("deduped") is True
                assert sb.store["inventory_items"][0]["on_hand_qty"] == 18.0

                # 3. Duplicate stock attribution via X-Idempotency-Key header
                attr_body = {"inventory_item_id": "sku-1", "project_id": "prj-1", "quantity": 4}
                a1 = await client.post("/api/inventory/attribute", json=attr_body, headers={"X-Idempotency-Key": "attr-hdr-333"})
                a2 = await client.post("/api/inventory/attribute", json=attr_body, headers={"X-Idempotency-Key": "attr-hdr-333"})
                assert a1.status_code == 200 and a2.status_code == 200
                assert a2.json().get("deduped") is True
                assert sb.store["inventory_items"][0]["on_hand_qty"] == 14.0

                # 4. Duplicate count-adjust via body idempotency_key
                cnt_body = {"inventory_item_id": "sku-1", "actual_qty": 12, "idempotency_key": "cnt-key-444"}
                c1 = await client.post("/api/inventory/count-adjust", json=cnt_body)
                c2 = await client.post("/api/inventory/count-adjust", json=cnt_body)
                assert c1.status_code == 200 and c2.status_code == 200
                assert c2.json().get("deduped") is True
                assert len(sb.store["inventory_movements"]) == 4
    finally:
        app.dependency_overrides.clear()
