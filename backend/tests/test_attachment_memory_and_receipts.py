"""Regression tests for captionless Munim payment receipts, attachment-hold ordering/expiry/reply safety, 6-account buttons, and nudge filtering."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.config import Settings
from app.services import (
    agent_core,
    attachment_memory,
    goal_intelligence,
    storage,
    telegram_sweeper,
)
from app.services.agent_core import formatting
from tests.conftest import seed_goal_intelligence_sb


def _six_accounts() -> list[dict]:
    return [
        {"id": "acc-cash", "code": "cash_galla", "display_name": "Cash", "account_kind": "cash_galla", "aliases": ["cash", "galla"], "is_active": True, "sort_order": 1},
        {"id": "acc-axis", "code": "axis", "display_name": "Axis Bank", "account_kind": "bank", "aliases": ["axis"], "is_active": True, "sort_order": 2},
        {"id": "acc-rgb", "code": "rgb", "display_name": "RGB", "account_kind": "bank", "aliases": ["rgb"], "is_active": True, "sort_order": 3},
        {"id": "acc-ccrgb", "code": "ccrgb", "display_name": "CCRGB", "account_kind": "od_cc", "aliases": ["ccrgb", "cc rgb"], "is_active": True, "sort_order": 4},
        {"id": "acc-rohit", "code": "float_rohit", "display_name": "Rohit Wallet", "account_kind": "supervisor_float", "aliases": ["rohit"], "is_active": True, "sort_order": 5},
        {"id": "acc-kamlesh", "code": "float_kamlesh", "display_name": "Kamlesh Wallet", "account_kind": "supervisor_float", "aliases": ["kamlesh"], "is_active": True, "sort_order": 6},
    ]


def test_should_hold_captionless_upload_matrix():
    assert attachment_memory.should_hold_captionless_upload(
        text=None, has_audio=False, media_kinds=["payment_receipt"], domain_scope="munim"
    ) is False
    assert attachment_memory.should_hold_captionless_upload(
        text="", has_audio=False, media_kinds=["supplier_bill"], domain_scope="munim"
    ) is False
    assert attachment_memory.should_hold_captionless_upload(
        text=None, has_audio=False, media_kinds=["design_or_site_photo"], domain_scope="munim"
    ) is True
    assert attachment_memory.should_hold_captionless_upload(
        text=None, has_audio=False, media_kinds=["sizing_sheet"], domain_scope="munim"
    ) is True

    assert attachment_memory.should_hold_captionless_upload(
        text=None, has_audio=False, media_kinds=["sizing_sheet"], domain_scope="production"
    ) is True
    assert attachment_memory.should_hold_captionless_upload(
        text=None, has_audio=False, media_kinds=["design_or_site_photo"], domain_scope="production"
    ) is True
    assert attachment_memory.should_hold_captionless_upload(
        text=None, has_audio=False, media_kinds=["payment_receipt"], domain_scope="production"
    ) is True

    assert attachment_memory.should_hold_captionless_upload(
        text=None, has_audio=False, media_kinds=["design_or_site_photo"], domain_scope="inventory_opening"
    ) is False


@pytest.mark.asyncio
async def test_captionless_munim_payment_receipt_calls_gemini_and_shows_six_accounts():
    storage._LOCAL_MEM_BLOBS.clear()
    sb = seed_goal_intelligence_sb()
    sb.store["payment_accounts"] = _six_accounts()
    sb.store["vendors"] = [
        {"id": "v-abh", "canonical_name": "Abhinandan Associates", "vendor_kind": "supplier", "aliases": ["abhinandan"], "is_active": True}
    ]
    pdf_bytes = b"%PDF-1.4\nTransaction Success Report Amount 242557 ABHIANDAN"

    t1 = SimpleNamespace(
        id="int_rcpt_1",
        steps=[
            SimpleNamespace(
                type="function_call",
                id="fc1",
                name="stage_financial_entry",
                arguments={
                    "entry_kind": "expense",
                    "amount_inr": 242557,
                    "party_name": "Abhinandan Associates",
                    "notes": "Bill Payment RMGB UTR",
                    "allow_missing_clarification": True,
                    "clarification_question": "Abhinandan ko kis account se payment kiya?",
                },
            )
        ],
        output_text=None,
    )
    t2 = SimpleNamespace(id="int_rcpt_2", steps=[], output_text="")
    fake_c = MagicMock()
    fake_c.interactions.create.side_effect = [t1, t2]

    with (
        patch("app.services.agent_core.get_settings", return_value=Settings(gemini_api_key="test-key")),
        patch("app.services.agent_core._get_interactions_client", return_value=fake_c),
        patch(
            "app.services.decisions_triage.triage_media_upload",
            return_value=SimpleNamespace(media_kind="payment_receipt", ocr_difficulty=0.1, recommended_thinking="low", confidence=0.95),
        ),
    ):
        out = await agent_core.run_agent_turn(
            sb,
            owner_person_id="p-shreyansh",
            actor_label="Shreyansh",
            source_channel="telegram",
            domain_scope="munim",
            text=None,
            media_files=[(pdf_bytes, "application/pdf")],
            telegram_chat_id=-1004481937487,
        )

    assert fake_c.interactions.create.call_count >= 1
    first_blocks = fake_c.interactions.create.call_args_list[0].kwargs["input"]
    assert any(b.get("type") == "document" and b.get("mime_type") == "application/pdf" for b in first_blocks)

    assert len(out["goals"]) == 1
    g_out = out["goals"][0]
    assert g_out["status"] == "gathering_info"
    assert g_out["missing_slots"] == ["payment_account_code"]
    assert g_out["collected_slots"]["amount_inr"] == 242557.0
    assert not g_out["collected_slots"].get("is_attachment_hold")

    kb = telegram_sweeper.build_goal_keyboard(g_out)
    assert kb is not None
    rows = kb["inline_keyboard"]
    assert [len(r) for r in rows] == [2, 2, 2, 1]
    labels = [b["text"] for r in rows[:3] for b in r]
    assert any("CCRGB" in lbl for lbl in labels)
    assert len(labels) == 6
    assert rows[3][0]["text"] == "❌ Discard"

    # Freight payment account also renders 5 accounts + Already Logged in 3x2 rows
    frt_choices = formatting._build_default_missing_slot_choices(sb, "freight_payment_account_code", "inventory_load")
    assert len(frt_choices) == 6
    assert frt_choices[-1]["choice_id"] == "frt_already_logged"
    frt_rows = telegram_sweeper.build_choice_rows("g-frt", frt_choices)
    assert [len(r) for r in frt_rows] == [2, 2, 2]


def test_resolve_recent_unclaimed_attachments_orders_by_updated_at():
    storage._LOCAL_MEM_BLOBS.clear()
    sb = seed_goal_intelligence_sb()
    now_utc = datetime.now(timezone.utc)
    hold_path = "projects/inbox/recent_hold.pdf"
    storage._LOCAL_MEM_BLOBS[hold_path] = b"%PDF-1.4\nHOLD"

    sb.store["agent_goals"].append({
        "id": "hold-dec22",
        "owner_person_id": "p-shreyansh",
        "telegram_chat_id": -1004481937487,
        "telegram_bot_msg_id": 737,
        "domain_scope": "munim",
        "status": "gathering_info",
        "summary_title": "📎 Uploaded Attachment (Awaiting Instructions)",
        "collected_slots": {
            "is_attachment_hold": True,
            "uploaded_gcs_paths": [hold_path],
            "uploaded_mimes": ["application/pdf"],
        },
        "created_at": (now_utc - timedelta(days=4)).isoformat(),
        "updated_at": (now_utc - timedelta(minutes=2)).isoformat(),
    })
    for i in range(35):
        ts = (now_utc - timedelta(hours=i + 1)).isoformat()
        sb.store["agent_goals"].append({
            "id": f"newer-{i}",
            "owner_person_id": "p-shreyansh",
            "telegram_chat_id": -1004481937487,
            "domain_scope": "munim",
            "status": "completed",
            "summary_title": f"Goal {i}",
            "collected_slots": {},
            "created_at": ts,
            "updated_at": ts,
        })

    files, paths, retired = attachment_memory.resolve_recent_unclaimed_attachments(
        sb,
        text="PAYMENT MADE TO ABHINANDAN VIA CC RGB",
        owner_person_id="p-shreyansh",
        telegram_chat_id=-1004481937487,
        domain_scope="munim",
    )
    assert files == [(b"%PDF-1.4\nHOLD", "application/pdf")]
    assert paths == [hold_path]
    assert retired == [737]
    hold_after = next(g for g in sb.store["agent_goals"] if g["id"] == "hold-dec22")
    assert hold_after["status"] == "discarded"


def test_save_captionless_attachment_hold_expires_stale_and_merges_fresh():
    sb = seed_goal_intelligence_sb()
    now_utc = datetime.now(timezone.utc)
    sb.store["agent_goals"].append({
        "id": "hold-stale",
        "owner_person_id": "p-shreyansh",
        "telegram_chat_id": -1004481937487,
        "telegram_bot_msg_id": 700,
        "domain_scope": "munim",
        "status": "gathering_info",
        "summary_title": "📎 Uploaded Attachment (Awaiting Instructions)",
        "collected_slots": {
            "is_attachment_hold": True,
            "uploaded_gcs_paths": ["projects/inbox/old.pdf"],
            "uploaded_mimes": ["application/pdf"],
        },
        "created_at": (now_utc - timedelta(days=4)).isoformat(),
        "updated_at": (now_utc - timedelta(minutes=20)).isoformat(),
    })

    # Stale hold >15m is discarded and NOT merged into the new upload
    out1 = attachment_memory.save_captionless_attachment_hold(
        sb,
        owner_person_id="p-shreyansh",
        source_channel="telegram",
        domain_scope="munim",
        telegram_chat_id=-1004481937487,
        ui_context=None,
        uploaded_gcs_paths=["projects/inbox/new.pdf"],
        uploaded_mimes=["application/pdf"],
    )
    stale_row = next(g for g in sb.store["agent_goals"] if g["id"] == "hold-stale")
    assert stale_row["status"] == "discarded"
    assert out1["retired_bot_msg_ids"] == [700]
    assert out1["goals"][0]["superseded_bot_msg_id"] == 700
    fresh_id = out1["goals"][0]["goal_id"]
    assert fresh_id != "hold-stale"
    assert out1["goals"][0]["collected_slots"]["uploaded_gcs_paths"] == ["projects/inbox/new.pdf"]
    assert out1["goals"][0]["collected_slots"]["uploaded_mimes"] == ["application/pdf"]

    # Second bare upload within 15m merges cleanly onto the fresh hold with aligned mimes
    sb.table("agent_goals").update({"telegram_bot_msg_id": 701}).eq("id", fresh_id).execute()
    out2 = attachment_memory.save_captionless_attachment_hold(
        sb,
        owner_person_id="p-shreyansh",
        source_channel="telegram",
        domain_scope="munim",
        telegram_chat_id=-1004481937487,
        ui_context=None,
        uploaded_gcs_paths=["projects/inbox/second.webp"],
        uploaded_mimes=["image/webp"],
    )
    assert out2["goals"][0]["goal_id"] == fresh_id
    assert out2["goals"][0]["superseded_bot_msg_id"] == 701
    assert out2["goals"][0]["collected_slots"]["uploaded_gcs_paths"] == [
        "projects/inbox/new.pdf",
        "projects/inbox/second.webp",
    ]
    assert out2["goals"][0]["collected_slots"]["uploaded_mimes"] == [
        "application/pdf",
        "image/webp",
    ]


@pytest.mark.parametrize(
    "reply_to_mid,expect_claimed",
    [
        (713, False),  # Explicit reply to a DIFFERENT bot goal must NOT steal/discard the hold
        (737, True),   # Reply to the hold card itself claims it
        (732, True),   # Reply to user's own uploaded PDF message claims it
        (None, True),  # Un-replied follow-up text claims it
    ],
)
def test_resolve_recent_unclaimed_attachments_reply_safety(reply_to_mid, expect_claimed):
    storage._LOCAL_MEM_BLOBS.clear()
    sb = seed_goal_intelligence_sb()
    now_utc = datetime.now(timezone.utc)
    h_path = "projects/inbox/h.pdf"
    storage._LOCAL_MEM_BLOBS[h_path] = b"%PDF-1.4\nH"

    sb.store["agent_goals"].extend([
        {
            "id": "hold-1",
            "owner_person_id": "p-shreyansh",
            "telegram_chat_id": -1004481937487,
            "telegram_bot_msg_id": 737,
            "domain_scope": "munim",
            "status": "gathering_info",
            "collected_slots": {
                "is_attachment_hold": True,
                "uploaded_gcs_paths": [h_path],
                "uploaded_mimes": ["application/pdf"],
            },
            "created_at": (now_utc - timedelta(minutes=2)).isoformat(),
            "updated_at": (now_utc - timedelta(minutes=2)).isoformat(),
        },
        {
            "id": "other-1",
            "owner_person_id": "p-shreyansh",
            "telegram_chat_id": -1004481937487,
            "telegram_bot_msg_id": 713,
            "domain_scope": "munim",
            "status": "gathering_info",
            "collected_slots": {"operation_kind": "inventory_load"},
            "created_at": (now_utc - timedelta(minutes=3)).isoformat(),
            "updated_at": (now_utc - timedelta(minutes=3)).isoformat(),
        },
    ])

    files, paths, retired = attachment_memory.resolve_recent_unclaimed_attachments(
        sb,
        text="2600 cash",
        owner_person_id="p-shreyansh",
        telegram_chat_id=-1004481937487,
        domain_scope="munim",
        reply_to_bot_msg_id=reply_to_mid,
    )
    hold_after = next(g for g in sb.store["agent_goals"] if g["id"] == "hold-1")
    if expect_claimed:
        assert files == [(b"%PDF-1.4\nH", "application/pdf")]
        assert paths == [h_path]
        assert retired == [737]
        assert hold_after["status"] == "discarded"
    else:
        assert files == [] and paths == [] and retired == []
        assert hold_after["status"] == "gathering_info"


def test_side_quest_parked_goal_nudge_ignores_attachment_holds():
    sb = seed_goal_intelligence_sb()
    now_utc = datetime.now(timezone.utc)
    sb.store["agent_goals"].append({
        "id": "hold-only",
        "owner_person_id": "p-shreyansh",
        "status": "gathering_info",
        "summary_title": "📎 Uploaded Attachment (Awaiting Instructions)",
        "pending_prompt": attachment_memory.CAPTIONLESS_HOLD_PROMPT,
        "collected_slots": {"is_attachment_hold": True, "uploaded_gcs_paths": ["projects/inbox/x.pdf"]},
        "updated_at": now_utc.isoformat(),
    })
    assert goal_intelligence.build_side_quest_parked_goal_nudge(
        sb, owner_person_id="p-shreyansh", touched_goal_ids=set()
    ) is None

    sb.store["agent_goals"].append({
        "id": "real-parked",
        "owner_person_id": "p-shreyansh",
        "status": "gathering_info",
        "summary_title": "Expense: Abhinandan",
        "pending_prompt": "Abhinandan ko kitna payment kiya?",
        "collected_slots": {"operation_kind": "vendor_payment"},
        "updated_at": (now_utc - timedelta(minutes=5)).isoformat(),
    })
    nudge = goal_intelligence.build_side_quest_parked_goal_nudge(
        sb, owner_person_id="p-shreyansh", touched_goal_ids=set()
    )
    assert nudge is not None and nudge["goal_id"] == "real-parked"
