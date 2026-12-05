"""Tests for vendor invoice & media attachment linking across Munim AP, Ledger, Needs Info, and Stock Ledger."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.config import Settings
from app.main import app
from app.services import agent_core, inventory_ai, media_links, step_executors, storage, zoho
from app.services.agent_core.financial_amendments import detect_implicit_same_day_amendment
from app.services.agent_core.schemas import AgentTurnEnvelope, GoalIntentItem
from tests.conftest import FakeSupabase


def _zoho_settings() -> Settings:
    return Settings(
        _env_file=None,
        zoho_org_id="org-media-test",
        zoho_client_id="cid",
        zoho_client_secret="csec",
        zoho_refresh_token="rtok",
    )


def test_media_links_index_resolution_and_amendment_inheritance():
    p1 = media_links.build_inbox_gcs_path("supplier_bills", "pdf", 0, now_ts=1764900000)
    p2 = media_links.build_inbox_gcs_path("supplier_bills", "pdf", 0, now_ts=1764900000)
    assert p1.startswith("supplier_bills/1764900000_") and p1.endswith("_0.pdf")
    assert p1 != p2

    assert media_links.extract_goal_hex16_from_ref("MUNIM-AABBCCDDEEFF0011-S0") == "AABBCCDDEEFF0011"
    assert media_links.extract_goal_hex16_from_ref("MUNIM-AABBCCDDEEFF0011-S0-L2") == "AABBCCDDEEFF0011"
    assert media_links.extract_goal_hex16_from_ref("RANDOM-123") is None

    goals = [
        # Undone parent that originally received the PDF
        {
            "id": "11111111-1111-1111-1111-111111111111",
            "goal_type": "financial_txn",
            "status": "undone",
            "collected_slots": {"uploaded_gcs_paths": ["supplier_bills/orig_bill.pdf"]},
            "steps": [
                {
                    "operation": "expense",
                    "result": {
                        "ok": True,
                        "zoho_id": "exp-old",
                        "zoho_type": "expense",
                        "reference_number": "MUNIM-1111111111111111-S0",
                    },
                }
            ],
        },
        # Completed amendment goal that didn't re-upload a file
        {
            "id": "22222222-2222-2222-2222-222222222222",
            "goal_type": "financial_txn",
            "status": "completed",
            "collected_slots": {"amends_goal_id": "11111111-1111-1111-1111-111111111111"},
            "steps": [
                {
                    "operation": "expense",
                    "result": {
                        "ok": True,
                        "zoho_id": "exp-new",
                        "zoho_type": "expense",
                        "reference_number": "MUNIM-2222222222222222-S1",
                    },
                }
            ],
        },
    ]

    idx = media_links.build_goal_attachment_index(goals)
    assert media_links.resolve_attachments_for_zoho_doc(
        idx, zoho_id="exp-new", zoho_type="expense"
    ) == ["supplier_bills/orig_bill.pdf"]
    assert media_links.resolve_attachments_for_zoho_doc(
        idx, reference_number="MUNIM-2222222222222222-S1"
    ) == ["supplier_bills/orig_bill.pdf"]
    # Hex fallback even with line suffix
    assert media_links.resolve_attachments_for_zoho_doc(
        idx, reference_number="MUNIM-2222222222222222-S0-L1"
    ) == ["supplier_bills/orig_bill.pdf"]


@pytest.mark.asyncio
async def test_inventory_load_persists_paths_and_overview_retro_links():
    goal_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    hex16 = goal_id.replace("-", "")[:16].upper()
    sb = FakeSupabase(
        {
            "material_categories": [
                {"code": "ply_wood", "label": "Ply / Wood", "sort_order": 1},
            ],
            "inventory_items": [
                {
                    "id": "sku-1",
                    "name": "18mm HDHMR Board",
                    "category": "ply_wood",
                    "unit": "sheets",
                    "aliases": [],
                    "on_hand_qty": 0.0,
                    "min_stock_qty": 2.0,
                    "avg_unit_cost_inr": 0.0,
                    "last_purchase_rate_inr": 0.0,
                    "is_active": True,
                }
            ],
            "projects": [
                {
                    "id": "prj-1",
                    "project_code": "PRJ-101",
                    "customer_name": "Arjun Ji",
                    "project_type": "customer",
                    "status": "active",
                    "pipeline_stage": "execution",
                }
            ],
            "project_items": [],
            "item_materials": [],
            "vendors": [
                {
                    "id": "v-1",
                    "canonical_name": "Patel Plywood",
                    "vendor_kind": "supplier",
                    "is_active": True,
                }
            ],
            "payment_accounts": [
                {
                    "id": "pa-1",
                    "code": "cash_galla",
                    "display_name": "Cash Galla",
                    "account_kind": "cash_galla",
                    "is_active": True,
                }
            ],
            "inventory_movements": [
                # Legacy movement before metadata.uploaded_gcs_paths existed
                {
                    "id": "mv-retro-1",
                    "batch_id": "batch-retro-1",
                    "inventory_item_id": "sku-1",
                    "movement_type": "stock_load",
                    "qty_delta": 5.0,
                    "unit": "sheets",
                    "unit_rate_inr": 1500.0,
                    "total_inr": 7500.0,
                    "settlement_mode": "opening_balance",
                    "vendor_id": None,
                    "invoice_no": "OLD-INV-9",
                    "material_label": "18mm HDHMR Board",
                    "category": "ply_wood",
                    "zoho_sync_status": "opening_pending",
                    "zoho_txn_type": None,
                    "zoho_txn_id": None,
                    "zoho_reference_number": None,
                    "is_undone": False,
                    "metadata": {"source_ref": f"MUNIM-{hex16}-S0"},
                    "created_at": "2026-12-01T10:00:00Z",
                }
            ],
            "agent_goals": [
                {
                    "id": goal_id,
                    "goal_type": "inventory_load",
                    "status": "completed",
                    "collected_slots": {
                        "uploaded_gcs_paths": ["supplier_bills/retro_opening.pdf"]
                    },
                    "steps": [
                        {
                            "operation": "inventory_load",
                            "result": {
                                "ok": True,
                                "batch_id": "batch-retro-1",
                                "reference_number": f"MUNIM-{hex16}-S0",
                            },
                        }
                    ],
                    "created_at": "2026-12-01T10:00:00Z",
                }
            ],
        }
    )

    # New load through inventory_ai.run_inventory_goal_step stores paths on both stock & direct order lines
    new_goal_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    res = await inventory_ai.run_inventory_goal_step(
        sb,
        goal_id=new_goal_id,
        step_index=0,
        op="inventory_load",
        slots={
            "settlement_mode": "rate_pending",
            "party_name": "Patel Plywood",
            "invoice_no": "NEW-INV-22",
            "uploaded_gcs_paths": [
                "supplier_bills/new_challan.pdf",
                "supplier_bills/new_challan_p2.webp",
            ],
            "inventory_lines_json": (
                '[{"destination":"stock","material_name":"18mm HDHMR Board","quantity":4,"unit":"sheets"},'
                '{"destination":"order","project_id":"prj-1","material_name":"Custom Handle","quantity":2,"unit":"pcs"}]'
            ),
        },
        actor_person_id="p-1",
        source_channel="telegram",
    )
    assert res["ok"] is True
    for mv in res["movements"]:
        assert mv["metadata"]["uploaded_gcs_paths"] == [
            "supplier_bills/new_challan.pdf",
            "supplier_bills/new_challan_p2.webp",
        ]
        assert mv["metadata"]["source_ref"] == res["reference_number"]

    overview = step_executors.get_inventory_overview_data(sb)
    by_inv = {m.get("invoice_no"): m for m in overview["movements"]}
    assert by_inv["OLD-INV-9"]["attachment_paths"] == ["supplier_bills/retro_opening.pdf"]
    assert by_inv["NEW-INV-22"]["attachment_paths"] == [
        "supplier_bills/new_challan.pdf",
        "supplier_bills/new_challan_p2.webp",
    ]


@pytest.mark.asyncio
async def test_munim_ap_and_ledger_attach_retroactive_pdfs():
    g_bill_id = "cccccccc-1111-2222-3333-444444444444"
    g_inv_id = "dddddddd-1111-2222-3333-444444444444"
    g_pend_id = "eeeeeeee-1111-2222-3333-444444444444"
    g_exp_id = "ffffffff-1111-2222-3333-444444444444"
    inv_ref = f"MUNIM-{g_inv_id.replace('-', '')[:16].upper()}-S0"
    exp_ref = f"MUNIM-{g_exp_id.replace('-', '')[:16].upper()}-S0"

    sb = FakeSupabase(
        {
            "people": [
                {
                    "id": "p-owner",
                    "full_name": "Rishabh",
                    "person_type": "operator",
                    "email": "owner@workshop.test",
                    "can_login_prod": True,
                    "can_login_munim": True,
                    "can_login_attendance": True,
                    "is_active": True,
                }
            ],
            "vendors": [
                {
                    "id": "v-rp",
                    "canonical_name": "R P Wood",
                    "vendor_kind": "supplier",
                    "zoho_contact_id": "zv-rp",
                    "aliases": [],
                    "is_active": True,
                }
            ],
            "customers": [],
            "payment_accounts": [
                {
                    "id": "pa-axis",
                    "code": "axis",
                    "display_name": "Axis Bank",
                    "account_kind": "bank",
                    "zoho_account_id": "za-axis",
                    "aliases": ["axis"],
                    "is_active": True,
                    "sort_order": 1,
                }
            ],
            "projects": [],
            "project_items": [],
            "agent_goals": [
                {
                    "id": g_bill_id,
                    "goal_type": "supplier_bill",
                    "status": "completed",
                    "summary_title": "R P Wood Bill",
                    "collected_slots": {
                        "operation_kind": "supplier_draft_bill",
                        "party_name": "R P Wood",
                        "uploaded_gcs_paths": ["supplier_bills/rp_wood_bill.pdf"],
                    },
                    "steps": [
                        {
                            "operation": "supplier_draft_bill",
                            "result": {
                                "ok": True,
                                "zoho_id": "zb-1",
                                "zoho_type": "bill",
                                "reference_number": "MUNIM-REF-BILL-1",
                            },
                        }
                    ],
                    "created_at": "2026-12-02T09:00:00Z",
                },
                {
                    "id": g_inv_id,
                    "goal_type": "inventory_load",
                    "status": "completed",
                    "summary_title": "R P Wood Gate-In",
                    "collected_slots": {
                        "operation_kind": "inventory_load",
                        "uploaded_gcs_paths": ["supplier_bills/gate_in_udhaar.pdf"],
                    },
                    "steps": [
                        {
                            "operation": "inventory_load",
                            "result": {
                                "ok": True,
                                "zoho_id": "zb-2",
                                "zoho_type": "bill_open",
                                "reference_number": inv_ref,
                            },
                        }
                    ],
                    "created_at": "2026-12-03T09:00:00Z",
                },
                {
                    "id": g_exp_id,
                    "goal_type": "financial_txn",
                    "status": "completed",
                    "summary_title": "Fevicol Cash Expense",
                    "collected_slots": {
                        "operation_kind": "expense",
                        "party_name": "Shree Hardware",
                        "uploaded_gcs_paths": ["supplier_bills/fevicol_receipt.webp"],
                    },
                    "steps": [
                        {
                            "operation": "expense",
                            "result": {
                                "ok": True,
                                "zoho_id": "ze-1",
                                "zoho_type": "expense",
                                "reference_number": exp_ref,
                            },
                        }
                    ],
                    "created_at": "2026-12-04T09:00:00Z",
                },
                {
                    "id": g_pend_id,
                    "goal_type": "supplier_bill",
                    "status": "awaiting_confirmation",
                    "summary_title": "Pending Plywood Bill",
                    "pending_prompt": "Confirm bill?",
                    "collected_slots": {
                        "operation_kind": "supplier_draft_bill",
                        "party_name": "Pending Timber",
                        "amount_inr": 12500.0,
                        "uploaded_gcs_paths": ["supplier_bills/pending_bill.pdf"],
                    },
                    "steps": [],
                    "created_at": "2026-12-05T09:00:00Z",
                },
            ],
        }
    )

    async def fake_req(_client, _method: str, path: str, **_kw):
        if path == "/bills":
            return httpx.Response(
                200,
                json={
                    "bills": [
                        {
                            "bill_id": "zb-1",
                            "bill_number": "RP-101",
                            "vendor_id": "zv-rp",
                            "vendor_name": "R P Wood",
                            "date": "2026-12-02",
                            "due_date": "2026-12-12",
                            "total": 25000.0,
                            "balance": 25000.0,
                            "status": "open",
                            "reference_number": "MUNIM-REF-BILL-1",
                        },
                        {
                            "bill_id": "zb-2",
                            "bill_number": "RP-102",
                            "vendor_id": "zv-rp",
                            "vendor_name": "R P Wood",
                            "date": "2026-12-03",
                            "due_date": "2026-12-15",
                            "total": 18000.0,
                            "balance": 18000.0,
                            "status": "open",
                            "reference_number": inv_ref,
                        },
                    ]
                },
            )
        if path == "/expenses":
            return httpx.Response(
                200,
                json={
                    "expenses": [
                        {
                            "expense_id": "ze-1",
                            "date": "2026-12-04",
                            "total": 900.0,
                            "paid_through_account_name": "Axis Bank",
                            "paid_through_account_id": "za-axis",
                            "account_name": "Raw Materials",
                            "vendor_name": "Shree Hardware",
                            "reference_number": exp_ref,
                            "status": "non-billable",
                        }
                    ]
                },
            )
        return httpx.Response(200, json={path.lstrip("/"): []})

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="owner@workshop.test", auth_type="supabase", display_name="Rishabh"
    )
    try:
        with (
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
            patch("app.services.zoho.get_settings", return_value=_zoho_settings()),
            patch("app.services.zoho._zoho_request", side_effect=fake_req),
            patch("app.services.zoho.ensure_fresh_owner_pulse", AsyncMock(return_value=None)),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                ov = await client.get("/api/munim/overview")
                assert ov.status_code == 200
                ap = ov.json()["accounts_payable"]
                ap_bills = {b["bill_id"]: b for b in ap["bills"]}
                assert ap_bills["zb-1"]["attachment_paths"] == ["supplier_bills/rp_wood_bill.pdf"]
                assert ap_bills["zb-2"]["attachment_paths"] == ["supplier_bills/gate_in_udhaar.pdf"]

                led = await client.get("/api/munim/ledger")
                assert led.status_code == 200
                led_body = led.json()
                tx_by_id = {t["id"]: t for t in led_body["transactions"]}
                assert tx_by_id["zb-1"]["attachment_paths"] == ["supplier_bills/rp_wood_bill.pdf"]
                assert tx_by_id["zb-2"]["attachment_paths"] == ["supplier_bills/gate_in_udhaar.pdf"]
                assert tx_by_id["ze-1"]["attachment_paths"] == ["supplier_bills/fevicol_receipt.webp"]
                assert len(led_body["pending_matches"]) == 1
                assert led_body["pending_matches"][0]["attachment_paths"] == [
                    "supplier_bills/pending_bill.pdf"
                ]
    finally:
        app.dependency_overrides.clear()


def test_same_day_amendment_inherits_uploaded_gcs_paths():
    now_utc = datetime.now(timezone.utc)
    prior_id = "77777777-8888-9999-0000-111111111111"
    sb = FakeSupabase(
        {
            "agent_goals": [
                {
                    "id": prior_id,
                    "status": "completed",
                    "goal_type": "financial_txn",
                    "summary_title": "Expense Patel Plywood",
                    "collected_slots": {
                        "operation_kind": "expense",
                        "party_name": "Patel Plywood",
                        "amount_inr": 4500.0,
                        "payment_account_code": "cash_galla",
                        "uploaded_gcs_paths": ["supplier_bills/patel_cash_bill.pdf"],
                    },
                    "steps": [{"operation": "expense", "result": {"ok": True, "zoho_id": "ze-99"}}],
                    "resolved_at": (now_utc - timedelta(minutes=10)).isoformat(),
                    "updated_at": (now_utc - timedelta(minutes=10)).isoformat(),
                }
            ]
        }
    )
    merged, prior = detect_implicit_same_day_amendment(
        sb,
        op="expense",
        slots={"party_name": "Patel Plywood", "amount_inr": 4800.0},
        user_text="Actually Patel Plywood bill was 4800",
        heard_transcript=None,
    )
    assert prior is not None
    assert merged["amends_goal_id"] == prior_id
    assert merged["uploaded_gcs_paths"] == ["supplier_bills/patel_cash_bill.pdf"]


@pytest.mark.asyncio
async def test_media_content_endpoint_rbac_validation_and_signed_url_adc():
    sb = FakeSupabase(
        {
            "people": [
                {
                    "id": "p-munim",
                    "full_name": "Rishabh",
                    "person_type": "operator",
                    "email": "munim@workshop.test",
                    "can_login_prod": True,
                    "can_login_munim": True,
                    "can_login_attendance": True,
                    "is_active": True,
                },
                {
                    "id": "p-prod",
                    "full_name": "Ansh",
                    "person_type": "operator",
                    "email": "prod@workshop.test",
                    "can_login_prod": True,
                    "can_login_munim": False,
                    "can_login_attendance": False,
                    "is_active": True,
                },
                {
                    "id": "p-att",
                    "full_name": "Sunita",
                    "person_type": "operator",
                    "email": "att@workshop.test",
                    "can_login_prod": False,
                    "can_login_munim": False,
                    "can_login_attendance": True,
                    "is_active": True,
                },
            ]
        }
    )

    storage._LOCAL_MEM_BLOBS.clear()
    storage._remember_local_blob("supplier_bills/inv.pdf", b"%PDF-1.4\nfake-pdf")
    storage._remember_local_blob("attendance_registers/2026-12/reg.webp", b"RIFF1234WEBP")

    def _as(email: str, name: str):
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            identifier=email, auth_type="supabase", display_name=name
        )

    try:
        with patch("app.routers.domains.get_supabase_admin", return_value=sb):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                _as("munim@workshop.test", "Rishabh")
                r_pdf = await client.get("/api/media/content?path=supplier_bills/inv.pdf")
                assert r_pdf.status_code == 200
                assert r_pdf.headers["content-type"].startswith("application/pdf")
                assert r_pdf.headers["content-disposition"] == 'inline; filename="inv.pdf"'
                assert r_pdf.headers["x-content-type-options"] == "nosniff"
                assert r_pdf.content == b"%PDF-1.4\nfake-pdf"

                assert (await client.get("/api/media/content?path=../secret.pdf")).status_code == 400
                assert (await client.get("/api/media/content?path=/etc/passwd")).status_code == 400
                assert (await client.get("/api/media/content?path=supplier_bills/missing.pdf")).status_code == 404

                # Production/Inventory non-Munim user can view vendor bills
                _as("prod@workshop.test", "Ansh")
                r_prod = await client.get("/api/media/content?path=supplier_bills/inv.pdf")
                assert r_prod.status_code == 200

                # Attendance-only clerk is restricted strictly to attendance_registers/*
                _as("att@workshop.test", "Sunita")
                assert (
                    await client.get("/api/media/content?path=attendance_registers/2026-12/reg.webp")
                ).status_code == 200
                assert (
                    await client.get("/api/media/content?path=supplier_bills/inv.pdf")
                ).status_code == 403
    finally:
        app.dependency_overrides.clear()
        storage._LOCAL_MEM_BLOBS.clear()

    # Verify Compute Engine ADC path passes service_account_email + access_token to generate_signed_url
    mock_blob = MagicMock()
    mock_blob.generate_signed_url.return_value = "https://signed.adc.example.com/inv.pdf"
    mock_bucket = MagicMock()
    mock_bucket.blob.return_value = mock_blob
    adc_creds = SimpleNamespace(
        service_account_email="runner@proj.iam.gserviceaccount.com",
        valid=True,
        token="adc-tok-123",
    )
    mock_client = SimpleNamespace(_credentials=adc_creds, bucket=lambda _name: mock_bucket)

    with (
        patch.object(storage, "_get_gcs_client", return_value=mock_client),
        patch.object(storage, "get_settings", return_value=Settings(_env_file=None, gcs_storage_bucket="test-bucket")),
    ):
        url = storage.generate_signed_url("supplier_bills/inv.pdf", expiration_minutes=15)
    assert url == "https://signed.adc.example.com/inv.pdf"
    assert mock_blob.generate_signed_url.call_args.kwargs["service_account_email"] == "runner@proj.iam.gserviceaccount.com"
    assert mock_blob.generate_signed_url.call_args.kwargs["access_token"] == "adc-tok-123"


@pytest.mark.asyncio
async def test_movement_attachment_index_resolves_movement_only_bills():
    sb = FakeSupabase(
        {
            "people": [],
            "vendors": [],
            "customers": [],
            "payment_accounts": [],
            "agent_goals": [],
            "inventory_movements": [
                {
                    "id": "mv-656",
                    "batch_id": "16a5b486-fdbe-48fe-9521-fd4b7090e87c",
                    "zoho_txn_type": "bill",
                    "zoho_txn_id": "3564379000000216020",
                    "zoho_reference_number": "MUNIM-16A5B486FDBE48FE-S0",
                    "is_undone": False,
                    "metadata": {
                        "source_ref": "MUNIM-16A5B486FDBE48FE-S0",
                        "uploaded_gcs_paths": ["supplier_bills/1795681980_0.webp"],
                    },
                    "created_at": "2026-12-03T12:00:00Z",
                },
                {
                    "id": "mv-undone",
                    "batch_id": "16a5b486-fdbe-48fe-9521-fd4b7090e87c",
                    "zoho_txn_type": "bill",
                    "zoho_txn_id": "3564379000000216020",
                    "zoho_reference_number": "MUNIM-16A5B486FDBE48FE-S0",
                    "is_undone": True,
                    "metadata": {"uploaded_gcs_paths": ["supplier_bills/stale_undone.webp"]},
                    "created_at": "2026-12-03T13:00:00Z",
                },
            ],
        }
    )

    idx = media_links.load_goal_attachment_index(sb)
    assert media_links.resolve_attachments_for_zoho_doc(
        idx,
        zoho_id="3564379000000216020",
        zoho_type="bill",
        reference_number="MUNIM-16A5B486FDBE48FE-S0",
    ) == ["supplier_bills/1795681980_0.webp"]

    async def fake_req(_client, _method: str, path: str, **_kw):
        if path == "/bills":
            return httpx.Response(
                200,
                json={
                    "bills": [
                        {
                            "bill_id": "3564379000000216020",
                            "bill_number": "656",
                            "vendor_name": "Ganesh Steel Industries",
                            "reference_number": "MUNIM-16A5B486FDBE48FE-S0",
                            "date": "2026-12-03",
                            "total": 8500.0,
                            "balance": 8500.0,
                            "status": "open",
                        }
                    ],
                    "page_context": {"has_more_page": False},
                },
            )
        return httpx.Response(200, json={path.lstrip("/"): []})

    with (
        patch("app.services.zoho.get_settings", return_value=_zoho_settings()),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
    ):
        ap = await zoho.get_open_payables_summary(sb, force_refresh=True)
        assert ap["bills"][0]["attachment_paths"] == ["supplier_bills/1795681980_0.webp"]

        ledger = await zoho.query_ledger_passbook(sb, limit=50, force_refresh=True)
        assert ledger["transactions"][0]["attachment_paths"] == ["supplier_bills/1795681980_0.webp"]


@pytest.mark.asyncio
async def test_followup_reply_merges_uploaded_gcs_paths():
    now_utc = datetime.now(timezone.utc)
    chat_id = 918273645
    sb = FakeSupabase(
        {
            "people": [
                {
                    "id": "p-rishabh",
                    "full_name": "Rishabh",
                    "person_type": "owner",
                    "role": "owner",
                    "can_login_munim": True,
                    "is_active": True,
                }
            ],
            "vendors": [],
            "customers": [],
            "payment_accounts": [
                {
                    "id": "pa-axis",
                    "code": "axis",
                    "display_name": "Axis Bank",
                    "account_kind": "bank",
                    "zoho_account_id": "za-axis",
                    "aliases": ["axis"],
                    "is_active": True,
                    "sort_order": 1,
                }
            ],
            "projects": [],
            "project_items": [],
            "agent_goals": [
                {
                    "id": "goal-merge-1",
                    "goal_type": "financial_txn",
                    "domain_scope": "munim",
                    "status": "needs_info",
                    "owner_person_id": "p-rishabh",
                    "source_channel": "telegram",
                    "telegram_chat_id": chat_id,
                    "telegram_bot_msg_id": 88,
                    "summary_title": "Expense Dharmendra Didel ₹600",
                    "missing_slots": ["payment_account_code"],
                    "pending_prompt": "Kis account se payment hua?",
                    "collected_slots": {
                        "operation_kind": "expense",
                        "party_name": "Dharmendra Didel",
                        "amount_inr": 600,
                        "uploaded_gcs_paths": ["supplier_bills/bill_1.webp"],
                    },
                    "steps": [],
                    "updated_at": (now_utc - timedelta(minutes=5)).isoformat(),
                    "created_at": (now_utc - timedelta(minutes=5)).isoformat(),
                }
            ],
        }
    )

    env = AgentTurnEnvelope(
        intent_category="goal_actions",
        goal_items=[
            GoalIntentItem(
                target_open_goal_id="goal-merge-1",
                operation_kind="expense",
                summary_title="Expense Dharmendra Didel ₹600",
                party_name="Dharmendra Didel",
                amount_inr=600,
                payment_account_code="axis",
            )
        ],
    ).model_dump_json()

    fake_client = MagicMock()
    fake_client.interactions.create.return_value = SimpleNamespace(
        id="int_merge_1", steps=[], output_text=env
    )

    with (
        patch("app.services.agent_core.get_settings", return_value=Settings(gemini_api_key="test-key")),
        patch("app.services.agent_core._get_interactions_client", return_value=fake_client),
    ):
        out = await agent_core.run_agent_turn(
            sb,
            owner_person_id="p-rishabh",
            actor_label="Rishabh",
            source_channel="telegram",
            domain_scope="munim",
            text="Axis bank se",
            media_files=[(b"%PDF-1.4\npayment_receipt", "application/pdf")],
            telegram_chat_id=chat_id,
            reply_to_bot_msg_id=88,
        )

    assert out["goals"][0]["goal_id"] == "goal-merge-1"
    merged_paths = out["goals"][0]["collected_slots"]["uploaded_gcs_paths"]
    assert merged_paths[0] == "supplier_bills/bill_1.webp"
    assert len(merged_paths) == 2
    assert merged_paths[1].endswith("_0.pdf")


def test_storage_upload_stays_offline_without_bucket():
    storage._LOCAL_MEM_BLOBS.clear()
    with patch.object(storage, "_get_gcs_client", side_effect=AssertionError("Should not touch GCS")):
        path = storage.upload_bytes(
            "projects/inbox/offline_test.pdf", b"%PDF-1.4\ntest", "application/pdf"
        )
    assert path == "projects/inbox/offline_test.pdf"
    assert storage._LOCAL_MEM_BLOBS[path] == b"%PDF-1.4\ntest"
    storage._LOCAL_MEM_BLOBS.clear()
