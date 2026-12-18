"""Offline unit & flow tests for Smart AP matching, entity guards, and lump-sum bill fallback."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.config import Settings
from app.services import agent_core, step_executors, zoho
from app.services.agent_core import smart_ap
from app.services.agent_core.financial_amendments import (
    apply_custodian_and_payee_guards,
    build_financial_guard_choices,
)
from app.services.goal_primitives import select_hydrogen_thinking_level
from tests.conftest import FakeSupabase, seed_phase2_sb


def _zoho_settings() -> Settings:
    return Settings(
        zoho_client_id="cid",
        zoho_client_secret="sec",
        zoho_refresh_token="rtok",
        zoho_org_id="org-1",
    )


@pytest.mark.asyncio
async def test_overdue_bill_allocations_and_near_exact_priority():
    """Verify overdue/partial bills are matched, near-exact single bill beats older FIFO, and no status='open' filter."""
    bills = [
        {"bill_id": "b-old", "bill_number": "OLD-1", "date": "2026-11-01", "status": "overdue", "balance": 5000.0},
        {"bill_id": "b-exact", "bill_number": "EX-2", "date": "2026-12-01", "status": "overdue", "balance": 12750.0},
        {"bill_id": "b-void", "bill_number": "VD-3", "date": "2026-10-01", "status": "void", "balance": 12900.0},
    ]
    allocs = zoho.match_vendor_bills_for_payout(bills, 12900.0)
    assert [(a["bill_id"], a["amount_applied"]) for a in allocs] == [
        ("b-exact", 12750.0),
        ("b-old", 150.0),
    ]
    exact_only = zoho.match_vendor_bills_for_payout(bills, 12750.0)
    assert [(a["bill_id"], a["amount_applied"]) for a in exact_only] == [("b-exact", 12750.0)]

    # Multiple-bill FIFO + partial status
    fifo_allocs = zoho.match_vendor_bills_for_payout(
        [
            {"bill_id": "b2", "date": "2026-12-05", "status": "partially_paid", "balance": 41000.0},
            {"bill_id": "b1", "date": "2026-11-15", "status": "overdue", "balance": 9000.0},
        ],
        50000.0,
    )
    assert [(a["bill_id"], a["amount_applied"]) for a in fifo_allocs] == [
        ("b1", 9000.0),
        ("b2", 41000.0),
    ]

    # build_fifo_vendor_bill_allocations must NOT pass status='open'
    seen_params: list[dict] = []

    async def fake_req(client, method, path, *, params=None, json_body=None):
        seen_params.append(dict(params or {}))
        return httpx.Response(200, json={"bills": bills})

    with patch("app.services.zoho._zoho_request", side_effect=fake_req):
        async with httpx.AsyncClient() as client:
            out = await zoho.build_fifo_vendor_bill_allocations(client, "zv-1", 12900.0)
    assert seen_params == [{"vendor_id": "zv-1", "per_page": 200}]
    assert out == [
        {"bill_id": "b-exact", "amount_applied": 12750.0},
        {"bill_id": "b-old", "amount_applied": 150.0},
    ]


@pytest.mark.asyncio
async def test_smart_ap_auto_switch_and_direct_expense_toggle():
    """Vendor payouts auto-stage as vendor_payment when open Zoho AP bills exist, with Direct Expense toggle."""
    sb = seed_phase2_sb()
    sb.store["vendors"] = [
        {"id": "v-jp", "canonical_name": "JP Minerals", "aliases": [], "zoho_contact_id": "zv-jp", "is_active": True},
        {"id": "v-nobill", "canonical_name": "Local Tea Shop", "aliases": [], "zoho_contact_id": "zv-tea", "is_active": True},
    ]

    async def fake_req(client, method, path, *, params=None, json_body=None):
        if method == "GET" and path == "/contacts":
            return httpx.Response(200, json={"contacts": []})
        if method == "GET" and path == "/bills":
            return httpx.Response(
                200,
                json={
                    "bills": [
                        {
                            "bill_id": "zb-jp",
                            "bill_number": "JPM-88",
                            "vendor_id": "zv-jp",
                            "vendor_name": "JP Minerals",
                            "date": "2026-12-01",
                            "due_date": "2026-12-05",
                            "status": "overdue",
                            "total": 61950.0,
                            "balance": 61950.0,
                        }
                    ],
                    "page_context": {"has_more_page": False},
                },
            )
        raise AssertionError(f"Unexpected Zoho call: {method} {path}")

    with (
        patch("app.services.zoho.get_settings", return_value=_zoho_settings()),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
    ):
        # 1) Vendor WITH open AP bill -> switches expense to vendor_payment
        new_op, new_slots = await apply_custodian_and_payee_guards(
            sb,
            op="expense",
            slots={
                "operation_kind": "expense",
                "vendor_id": "v-jp",
                "zoho_contact_id": "zv-jp",
                "party_name": "JP Minerals",
                "amount_inr": 61950.0,
                "payment_account_id": "acc-rgb",
                "expense_category": "raw_materials",
            },
            user_text="Paid 61950 to JP Minerals from RGB",
            heard_transcript=None,
        )
        assert new_op == "vendor_payment"
        assert new_slots["smart_ap_auto"] is True
        assert new_slots["smart_ap_matched_bills"][0]["bill_id"] == "zb-jp"
        assert new_slots["smart_ap_excess_advance_inr"] == 0.0

        choices = build_financial_guard_choices(new_op, new_slots)
        toggle = next((c for c in choices if c["choice_id"] == "smart_ap_direct_exp"), None)
        assert toggle is not None and toggle["label"] == "🔴 Book as Direct Expense"

        # 2) Applying the Direct Expense toggle via resume keeps op='expense'
        sb.store["agent_goals"] = [
            {
                "id": "g-ap",
                "owner_person_id": "p-shr",
                "domain_scope": "munim",
                "goal_type": "expense",
                "status": "awaiting_confirmation",
                "summary_title": "Expense: JP Minerals",
                "collected_slots": new_slots,
                "missing_slots": [],
                "steps": [],
                "lock_version": 0,
            }
        ]
        import json as _json

        resumed = await agent_core.apply_slot_patch_and_resume(
            sb,
            goal_id="g-ap",
            slot_patch=_json.loads(toggle["slot_patch_json"]),
            actor_person_id="p-shr",
            actor_label="Shreyansh",
        )
        assert resumed["status"] == "awaiting_confirmation"
        saved_slots = sb.store["agent_goals"][0]["collected_slots"]
        assert saved_slots["operation_kind"] == "expense"
        assert saved_slots["force_direct_expense"] is True
        assert saved_slots["expense_category"] == "raw_materials"

        # 3) Vendor WITHOUT open AP bills -> remains expense
        stay_op, stay_slots = await apply_custodian_and_payee_guards(
            sb,
            op="expense",
            slots={
                "operation_kind": "expense",
                "vendor_id": "v-nobill",
                "zoho_contact_id": "zv-tea",
                "party_name": "Local Tea Shop",
                "amount_inr": 250.0,
                "payment_account_id": "acc-cash",
                "expense_category": "tea_snacks",
            },
            user_text="Paid 250 tea shop",
            heard_transcript=None,
        )
        assert stay_op == "expense"
        assert not stay_slots.get("smart_ap_auto")


def test_fuzzy_vendor_match_typo_and_domain_noun_safety():
    """Typo matches canonical vendor at >=0.85, while distinguishing nouns (Plywood vs Enterprises) do not collide."""
    sb = FakeSupabase(
        {
            "vendors": [
                {
                    "id": "v-uni",
                    "canonical_name": "Universal Sharpening",
                    "aliases": [],
                    "specialty": "tools",
                    "zoho_contact_id": "zv-uni",
                    "is_active": True,
                },
                {
                    "id": "v-deepak",
                    "canonical_name": "Deepak Enterprises",
                    "aliases": [],
                    "specialty": "hardware",
                    "zoho_contact_id": "zv-de",
                    "is_active": True,
                },
            ]
        }
    )
    hit = smart_ap.fuzzy_match_vendor(sb, "Universal Sharpining")
    assert hit is not None and hit["id"] == "v-uni"

    slots = {"operation_kind": "expense", "party_name": "Universal Sharpining"}
    assert smart_ap.fuzzy_match_vendor_into_slots(sb, slots) is True
    assert slots["vendor_id"] == "v-uni"
    assert slots["party_name"] == "Universal Sharpening"
    assert "via Universal Sharpining" in slots["notes"]

    # Domain nouns ('Plywood' vs 'Enterprises') must NOT be stripped and must NOT collide
    assert smart_ap.fuzzy_match_vendor(sb, "Deepak Plywood") is None


@pytest.mark.asyncio
async def test_customer_not_vendor_guard_and_allow_vendor_create_false():
    """Known customers like 'Ambure Ji' stay site-tagged even with project_id set and never create Zoho Vendors."""
    sb = FakeSupabase(
        {
            "customers": [
                {
                    "id": "cust-amb",
                    "full_name": "Abhijit Ji",
                    "area_landmark": "Jaipur",
                    "aliases": ["Ambure Ji", "Abhijit Ambure"],
                    "zoho_contact_id": "zc-amb",
                    "is_active": True,
                }
            ],
            "projects": [
                {
                    "id": "prj-oct-1",
                    "project_code": "PRJ-OCT-001",
                    "project_type": "customer",
                    "customer_id": "cust-amb",
                    "customer_name": "Abhijit Ji",
                    "zoho_tag_option_id": "opt-oct",
                    "status": "active",
                }
            ],
            "payment_accounts": [
                {
                    "id": "acc-rgb",
                    "code": "rgb",
                    "display_name": "RGB",
                    "account_kind": "bank",
                    "zoho_account_id": "zb-rgb",
                    "is_active": True,
                }
            ],
            "vendors": [],
            "people": [],
        }
    )

    op_out, guarded = await apply_custodian_and_payee_guards(
        sb,
        op="expense",
        slots={
            "operation_kind": "expense",
            "party_name": "Ambure Ji",
            "project_id": "prj-oct-1",
            "customer_id": "cust-amb",
            "amount_inr": 3000.0,
            "payment_account_id": "acc-rgb",
            "is_new_payee": True,
        },
        user_text="3000 Ambure ji Jaipur expense",
        heard_transcript=None,
    )
    assert op_out == "expense"
    assert guarded["vendor_id"] is None
    assert guarded["is_new_payee"] is False
    assert guarded["matched_customer_as_site"] is True

    posted_paths: list[tuple[str, str, dict]] = []

    async def fake_req(client, method, path, *, params=None, json_body=None):
        posted_paths.append((method, path, dict(json_body or {})))
        if method == "GET" and path == "/expenses":
            return httpx.Response(200, json={"expenses": [], "page_context": {"has_more_page": False}})
        if method == "GET" and path == "/chartofaccounts":
            return httpx.Response(
                200,
                json={"chartofaccounts": [{"account_id": "coa-1", "account_name": "Other Expenses", "account_type": "expense", "is_active": True}]},
            )
        if method == "POST" and path == "/expenses":
            return httpx.Response(200, json={"expense": {"expense_id": "ze-site-1"}})
        raise AssertionError(f"Unexpected Zoho call (must NOT create vendor contact!): {method} {path}")

    with (
        patch("app.services.zoho.get_settings", return_value=_zoho_settings()),
        patch("app.services.zoho._zoho_request", side_effect=fake_req),
    ):
        res = await step_executors.execute_munim_financial_step(
            sb,
            goal_id="g-cust-guard",
            step_index=0,
            entry_kind="expense",
            amount_inr=3000.0,
            payment_account_id="acc-rgb",
            party_name="Ambure Ji",
            project_id="prj-oct-1",
            zoho_contact_id="zc-amb",
            allow_vendor_create=False,
        )
    assert res["ok"] is True
    exp_posts = [b for m, p, b in posted_paths if m == "POST" and p == "/expenses"]
    assert len(exp_posts) == 1
    assert "vendor_id" not in exp_posts[0]
    assert all(p != "/contacts" for _, p, _ in posted_paths)


def test_salaried_karigar_site_expense_override_and_salary_negative():
    """'Prakash ji for Abhijit site expenses' overrides Gemini's salary label; explicit 'salary advance' does not."""
    sb = FakeSupabase(
        {
            "people": [
                {
                    "id": "p-prakash",
                    "full_name": "Prakash Ji",
                    "person_type": "salaried_karigar",
                    "aliases": ["Prakash"],
                    "payout_aliases": [],
                    "is_active": True,
                }
            ]
        }
    )

    overridden = smart_ap.apply_site_expense_override(
        sb,
        op="expense",
        slots={
            "operation_kind": "expense",
            "person_id": "p-prakash",
            "party_name": "Prakash Ji",
            "project_id": "prj-oct-1",
            "project_code": "PRJ-OCT-001",
            "expense_category": "salary_wages",
            "summary_title": "Salary Advance: Prakash Ji",
            "notes": "Abhijit jaipur site expenses",
        },
        user_text="5000 paid prakash ji for Abhijit jaipur site expenses",
        heard_transcript=None,
    )
    assert overridden["person_id"] is None
    assert overridden["party_name"] == ""
    assert overridden["is_generic_expense_label"] is True
    assert overridden["expense_category"] == "other_expense"
    assert "via Prakash Ji" in overridden["notes"]
    assert "Salary" not in overridden["summary_title"]

    kept_salary = smart_ap.apply_site_expense_override(
        sb,
        op="expense",
        slots={
            "operation_kind": "expense",
            "person_id": "p-prakash",
            "party_name": "Prakash Ji",
            "expense_category": "salary_wages",
            "summary_title": "Salary Advance: Prakash Ji",
            "notes": "Oct salary advance",
        },
        user_text="5000 salary advance to prakash ji",
        heard_transcript=None,
    )
    assert kept_salary["person_id"] == "p-prakash"
    assert kept_salary["expense_category"] == "salary_wages"


@pytest.mark.asyncio
async def test_lump_sum_bill_only_fallback_and_ocr_thinking_threshold():
    """Inventory bill morphs cleanly into supplier_draft_bill via 1-tap button; OCR high thinking waits until >=1.8."""
    assert select_hydrogen_thinking_level(ocr_difficulty_score=1.6) == "medium"
    assert select_hydrogen_thinking_level(ocr_difficulty_score=1.8) == "high"

    # Opening balance MUST NOT expose lump-sum supplier bill button
    opening_choices = smart_ap.build_smart_ap_and_bill_choices(
        "inventory_load",
        {
            "settlement_mode": "opening_balance",
            "lines": [{"material_name": "Ply", "quantity": 10, "unit_rate_inr": 1000, "total_inr": 10000}],
        },
    )
    assert opening_choices == []

    sb = seed_phase2_sb()
    sb.store["vendors"] = [
        {"id": "v-shiva", "canonical_name": "Shiva Hardware", "aliases": [], "zoho_contact_id": "zv-shiva", "is_active": True}
    ]
    inv_slots = {
        "operation_kind": "inventory_load",
        "vendor_id": "v-shiva",
        "zoho_contact_id": "zv-shiva",
        "party_name": "Shiva Hardware",
        "bill_number": "INV-409",
        "txn_date": "2026-12-17",
        "settlement_mode": "credit_bill",
        "inventory_lines_json": '[{"material_name":"Hinges","quantity":50,"unit":"pcs","unit_rate_inr":970,"total_inr":48500}]',
        "attachment_paths": ["supplier_bills/demo.webp"],
    }
    choices = build_financial_guard_choices("inventory_load", inv_slots)
    btn = next((c for c in choices if c["choice_id"] == "lump_sum_bill"), None)
    assert btn is not None and btn["label"] == "🧾 Log Lump-Sum Bill Only"

    sb.store["agent_goals"] = [
        {
            "id": "g-inv",
            "owner_person_id": "p-shr",
            "domain_scope": "inventory",
            "goal_type": "inventory_load",
            "status": "awaiting_confirmation",
            "summary_title": "Inventory Load: Shiva Hardware",
            "collected_slots": inv_slots,
            "missing_slots": [],
            "steps": [],
            "lock_version": 0,
        }
    ]
    import json as _json

    with (
        patch("app.services.zoho.get_settings", return_value=Settings()),
        patch("app.services.goal_intelligence.maybe_distill_procedural_memory", return_value=None),
    ):
        res = await agent_core.apply_slot_patch_and_resume(
            sb,
            goal_id="g-inv",
            slot_patch=_json.loads(btn["slot_patch_json"]),
            actor_person_id="p-shr",
            actor_label="Shreyansh",
        )
    assert res["status"] == "awaiting_confirmation"
    g_after = sb.store["agent_goals"][0]
    assert g_after["goal_type"] == "supplier_bill"
    assert g_after["domain_scope"] == "munim"
    assert g_after["collected_slots"]["amount_inr"] == 48500.0
    assert g_after["collected_slots"]["bill_number"] == "INV-409"
    assert g_after["collected_slots"]["attachment_paths"] == ["supplier_bills/demo.webp"]
    assert "Tap Confirm, or reply with a revised total like '52000'" in res["prompt"]
