"""Hardened 3-Channel Telegram Webhook & 2.5s Burst-Debounced AgentCore Worker.

Enforces:
  - Secret-token header verification + allowlisted telegram_user_id check
  - Webhook idempotency via `telegram_webhook_dedup`
  - 2.5s burst batching via `telegram_inbox_buffer` + per-(chat_id, user_id) claim
  - Surgical `gemini-decision-1` relevance check on unaddressed group messages
  - Omnichannel `AgentCore` execution (`[↩️ Undo]` for Production, `[✅ Confirm]` for Munim,
    1-tap disambiguation/repair buttons + `[📥 Let Clerk Fix Later]`)
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import hmac
import json
import logging
from typing import Any
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, status

from app.config import Settings, get_settings
from app.db import get_supabase_admin
from app.services import agent_core, attendance_ocr, db_atomic, decisions_triage, goal_intelligence, inventory_ai, inventory_split_picker, opening_picker, telegram_api, telegram_sweeper, zoho
from app.services.goal_primitives import (
    format_voice_receipt_header,
    merge_buffered_telegram_burst,
    rank_open_goals_for_turn,
    should_ignore_pure_chatter,
)

router = APIRouter(tags=["telegram"])
logger = logging.getLogger(__name__)
_BURST_LOCKS: dict[tuple[int, int], asyncio.Lock] = {}
_STALE_CLAIM_SECONDS = 300
_dispatch_to_cloud_tasks = telegram_sweeper.dispatch_to_cloud_tasks
_detect_supported_media_mime = telegram_sweeper.detect_supported_media_mime
_build_goal_keyboard = telegram_sweeper.build_goal_keyboard


def _get_burst_lock(chat_id: int, user_id: int) -> asyncio.Lock:
    key = (int(chat_id), int(user_id))
    if key not in _BURST_LOCKS:
        if len(_BURST_LOCKS) > 512:
            for k in [k for k, lk in _BURST_LOCKS.items() if not lk.locked()]:
                _BURST_LOCKS.pop(k, None)
        _BURST_LOCKS[key] = asyncio.Lock()
    return _BURST_LOCKS[key]


def _parse_iso_ts(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if not raw or not isinstance(raw, str):
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _verify_webhook_secret(secret_header: str | None, expected: str) -> None:
    if not expected or not hmac.compare_digest(secret_header or "", expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid Telegram webhook secret token.",
        )


def _extract_user_and_chat(update: dict[str, Any]) -> tuple[int | None, int | None]:
    if "callback_query" in update:
        cq = update["callback_query"]
        user_id = cq.get("from", {}).get("id")
        chat_id = cq.get("message", {}).get("chat", {}).get("id")
        return user_id, chat_id
    msg = update.get("message") or update.get("edited_message") or {}
    user_id = msg.get("from", {}).get("id")
    chat_id = msg.get("chat", {}).get("id")
    return user_id, chat_id


def _resolve_domain_channel(chat_id: int | str, settings: Settings) -> str:
    cid = str(chat_id).strip()
    if settings.telegram_attendance_chat_id and cid == settings.telegram_attendance_chat_id.strip():
        return "attendance"
    if settings.effective_inventory_chat_id and cid == settings.effective_inventory_chat_id:
        return "inventory_opening"
    if settings.effective_production_chat_id and cid == settings.effective_production_chat_id:
        return "production"
    if settings.effective_munim_chat_id and cid == settings.effective_munim_chat_id:
        return "munim"
    return "dm"


def _resolve_person_by_telegram(sb: Any, telegram_user_id: int | None, fallback_name: str) -> tuple[str | None, str]:
    if not telegram_user_id:
        return None, fallback_name
    rows = (
        sb.table("people")
        .select("id,full_name")
        .eq("telegram_user_id", telegram_user_id)
        .eq("is_active", True)
        .limit(1)
        .execute()
        .data
        or []
    )
    if rows:
        return str(rows[0]["id"]), str(rows[0]["full_name"])
    return None, fallback_name


async def _send_edited_message_hint(chat_id: int, message_id: int | None) -> None:
    """Reply once with a short hint when a staff member edits a Telegram message."""
    try:
        await telegram_api.send_message(
            chat_id=chat_id,
            text=telegram_sweeper.EDITED_MESSAGE_HINT,
            reply_to_message_id=message_id,
        )
    except Exception as exc:
        logger.warning("Could not send edited_message hint for chat=%s: %s", chat_id, exc)


# ---------------------------------------------------------------------------
# Inline Keyboards & Callback Handlers for AgentCore Goal States
# ---------------------------------------------------------------------------
async def _handle_agent_callback(
    sb: Any, cq: dict[str, Any], *, already_answered: bool = False
) -> dict[str, Any]:
    cq_id = cq["id"]
    data = cq.get("data", "")
    msg = cq.get("message") or {}
    chat_id = msg.get("chat", {}).get("id")
    message_id = msg.get("message_id")
    from_user = cq.get("from") or {}
    actor_id, actor_name = await asyncio.to_thread(
        _resolve_person_by_telegram,
        sb,
        from_user.get("id"),
        from_user.get("first_name") or "Operator",
    )

    parts = data.split(":")
    cmd = parts[0]
    goal_id = parts[1] if len(parts) > 1 else ""

    if cmd in opening_picker.OPENING_PICKER_CALLBACKS:
        return await opening_picker.handle_opening_picker_callback(
            sb, cmd=cmd, parts=parts, chat_id=chat_id, message_id=message_id, cq_id=cq_id, already_answered=already_answered
        )
    if cmd in inventory_split_picker.INVENTORY_SPLIT_CALLBACKS:
        return await inventory_split_picker.handle_inventory_split_callback(
            sb, cmd=cmd, parts=parts, chat_id=chat_id, message_id=message_id, cq_id=cq_id, already_answered=already_answered
        )

    if cmd == "ag_confirm":
        sel_err = opening_picker.validate_opening_selection_before_confirm(sb, goal_id)
        if sel_err:
            if not already_answered:
                await telegram_api.answer_callback_query(cq_id, sel_err[:180])
            else:
                await telegram_api.send_message(chat_id=chat_id, text=f"⚠️ {sel_err}", reply_to_message_id=message_id)
            return {"ok": False, "error": sel_err}
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, "Saving...")
        out = await agent_core.confirm_and_execute_goal(
            sb,
            goal_id=goal_id,
            actor_person_id=actor_id,
            actor_label=actor_name,
            source_channel="telegram",
            defer_balance_sync=True,
        )
        if out.get("already_processed") or out.get("already_closed"):
            if not already_answered:
                await telegram_api.answer_callback_query(cq_id, str(out.get("receipt") or "Already processed.")[:180])
            return {"ok": False, "already_closed": True}
        if out.get("status") == "completed":
            kb = _build_goal_keyboard(out) or {"inline_keyboard": []}
            await telegram_api.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=f"✅ *Saved*\n{out.get('receipt') or ''}",
                reply_markup=kb,
            )
            if out.get("needs_balance_sync"):
                await zoho.best_effort_sync_after_mutation(sb)
            return {"ok": True}

        kb = _build_goal_keyboard(out) or {"inline_keyboard": []}
        await telegram_api.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=out.get("prompt") or "Needs attention.",
            reply_markup=kb,
        )
        return {"ok": True}

    if cmd == "ag_undo":
        undo_async = getattr(agent_core, "undo_completed_goal_async", None)
        res = await undo_async(sb, goal_id=goal_id, actor_person_id=actor_id) if undo_async is not None else agent_core.undo_completed_goal(sb, goal_id=goal_id, actor_person_id=actor_id)
        if not res.get("ok"):
            err_msg = str(res.get("error") or "Undo failed.")
            if not already_answered:
                await telegram_api.answer_callback_query(cq_id, err_msg[:180])
            await telegram_api.send_message(chat_id=chat_id, text=f"⚠️ *Undo nahi ho saka:* {err_msg}", reply_to_message_id=message_id)
            return {"ok": False, "error": err_msg}
        if res.get("already_undone"):
            if not already_answered:
                await telegram_api.answer_callback_query(cq_id, "Already undone.")
            return {"ok": True, "already_undone": True}
        summary = ", ".join(res.get("reverted") or []) or "Reverted."
        await telegram_api.edit_message_text(chat_id=chat_id, message_id=message_id, text=f"↩️ *Undone* — {summary}", reply_markup={"inline_keyboard": []})
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, "Undone!")
        return {"ok": True}

    if cmd == "ag_park":
        park_res = agent_core.park_goal_for_clerk(sb, goal_id)
        if park_res.get("already_closed"):
            if not already_answered:
                await telegram_api.answer_callback_query(cq_id, "This card is no longer active.")
            return {"ok": False, "already_closed": True}
        await telegram_api.edit_message_text(chat_id=chat_id, message_id=message_id, text="📥 *Parked in 'Needs Info' Queue* for Clerk review.", reply_markup={"inline_keyboard": []})
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, "Parked for Clerk")
        return {"ok": True}

    if cmd == "ag_discard":
        disc_res = agent_core.discard_goal(sb, goal_id)
        if disc_res.get("already_closed"):
            if not already_answered:
                await telegram_api.answer_callback_query(cq_id, "This card is no longer active.")
            return {"ok": False, "already_closed": True}
        await telegram_api.edit_message_text(chat_id=chat_id, message_id=message_id, text="❌ *Discarded* — nothing was saved.", reply_markup={"inline_keyboard": []})
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, "Discarded")
        return {"ok": True}

    if cmd == "ag_choice" and len(parts) >= 3:
        if not already_answered:
            await telegram_api.answer_callback_query(cq_id, "Applying...")
        choice_idx = int(parts[2])
        g_rows = sb.table("agent_goals").select("repair_options").eq("id", goal_id).limit(1).execute().data or []
        opts = (g_rows[0].get("repair_options") or []) if g_rows else []
        patch: dict[str, Any] = {}
        if 0 <= choice_idx < len(opts):
            raw_patch = opts[choice_idx].get("slot_patch_json") or "{}"
            try:
                patch = json.loads(raw_patch) if isinstance(raw_patch, str) else dict(raw_patch)
            except json.JSONDecodeError:
                patch = {}
        out = await agent_core.apply_slot_patch_and_resume(
            sb,
            goal_id=goal_id,
            slot_patch=patch,
            actor_person_id=actor_id,
            actor_label=actor_name,
            source_channel="telegram",
            defer_balance_sync=True,
        )
        if out.get("already_closed") or out.get("already_processed"):
            return {"ok": False, "already_closed": True}
        kb = _build_goal_keyboard(out) or {"inline_keyboard": []}
        txt = f"✅ *Saved*\n{out.get('receipt')}" if out.get("status") == "completed" else (out.get("prompt") or "Updated.")
        await telegram_api.edit_message_text(chat_id=chat_id, message_id=message_id, text=txt, reply_markup=kb)
        if out.get("status") == "completed" and out.get("needs_balance_sync"):
            await zoho.best_effort_sync_after_mutation(sb)
        return {"ok": True}

    if not already_answered:
        await telegram_api.answer_callback_query(cq_id, "Action processed.")
    return {"ok": True}


# ---------------------------------------------------------------------------
# 2.5s Debounced Burst Worker
# ---------------------------------------------------------------------------
async def _claim_next_telegram_burst(
    sb: Any,
    chat_id: int,
    user_id: int,
    debounce_s: float,
    *,
    apply_debounce: bool,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Atomically claim the next ready burst for (chat_id, user_id), enforcing 1 active turn at a time."""
    cfg = settings or get_settings()
    async with _get_burst_lock(chat_id, user_id):
        for attempt in range(3):
            now_utc = datetime.now(timezone.utc)
            active_rows = await asyncio.to_thread(
                lambda: (
                    sb.table("telegram_inbox_buffer")
                    .select("*")
                    .eq("chat_id", chat_id)
                    .eq("user_id", user_id)
                    .in_("status", ["buffered", "claimed"])
                    .execute()
                    .data
                    or []
                )
            )
            if not active_rows:
                return []

            stale_cutoff = now_utc - timedelta(seconds=_STALE_CLAIM_SECONDS)
            recovered_ids: set[str] = set()
            for r in active_rows:
                if r.get("status") == "claimed":
                    c_at = _parse_iso_ts(r.get("claimed_at")) or _parse_iso_ts(r.get("created_at"))
                    if c_at and c_at < stale_cutoff:
                        rid = r["id"]
                        await asyncio.to_thread(
                            lambda rid=rid: sb.table("telegram_inbox_buffer").update(
                                {"status": "buffered", "claim_token": None}
                            ).eq("id", rid).eq("status", "claimed").execute()
                        )
                        recovered_ids.add(str(rid))

            still_claimed = any(
                r.get("status") == "claimed" and str(r.get("id")) not in recovered_ids
                for r in active_rows
            )
            if still_claimed:
                return []

            buffered_rows = [
                r
                for r in active_rows
                if r.get("status") == "buffered" or str(r.get("id")) in recovered_ids
            ]
            if not buffered_rows:
                return []

            eff_debounce = telegram_sweeper.select_claimed_burst_debounce_seconds(
                buffered_rows, debounce_s, cfg
            )
            if apply_debounce and eff_debounce > 0 and attempt < 2:
                created_times = [
                    ts
                    for ts in (_parse_iso_ts(r.get("created_at")) for r in buffered_rows)
                    if ts is not None
                ]
                if created_times:
                    latest_ts = max(created_times)
                    remaining = eff_debounce - (now_utc - latest_ts).total_seconds()
                    if 0.05 < remaining <= eff_debounce:
                        await asyncio.sleep(remaining)
                        continue

            claim_token = str(uuid.uuid4())
            target_ids = [r["id"] for r in buffered_rows]
            return await asyncio.to_thread(
                lambda: (
                    sb.table("telegram_inbox_buffer")
                    .update(
                        {
                            "status": "claimed",
                            "claim_token": claim_token,
                            "claimed_at": datetime.now(timezone.utc).isoformat(),
                        }
                    )
                    .eq("chat_id", chat_id)
                    .eq("user_id", user_id)
                    .eq("status", "buffered")
                    .in_("id", target_ids)
                    .execute()
                    .data
                    or []
                )
            )
    return []


async def _process_claimed_telegram_burst(
    sb: Any,
    claimed_rows: list[dict[str, Any]],
    *,
    chat_id: int,
    user_id: int,
    settings: Settings,
) -> None:
    row_ids = [r["id"] for r in claimed_rows]
    domain_channel = claimed_rows[0].get("domain_channel") or _resolve_domain_channel(chat_id, settings)

    if domain_channel == "attendance":
        try:
            await attendance_ocr.handle_telegram_attendance_burst(
                sb,
                claimed_rows=claimed_rows,
                chat_id=chat_id,
                user_id=user_id,
                settings=settings,
            )
        except Exception as exc:
            logger.exception("Attendance telegram burst error: %s", exc)
            sb.table("telegram_inbox_buffer").update(
                {"status": "failed", "processed_at": datetime.now(timezone.utc).isoformat()}
            ).in_("id", row_ids).execute()
        return

    reply_to_on_err: int | None = None
    try:
        merged = merge_buffered_telegram_burst(claimed_rows)
        reply_to_on_err = merged.get("latest_message_id")
        first_raw = claimed_rows[0].get("raw_payload") or {}
        first_msg = first_raw.get("message") or first_raw.get("edited_message") or {}
        is_group = first_msg.get("chat", {}).get("type", "private") != "private"
        is_reply_to_bot = any(
            bool(
                (
                    (r.get("raw_payload") or {}).get("message")
                    or (r.get("raw_payload") or {}).get("edited_message")
                    or {}
                )
                .get("reply_to_message", {})
                .get("from", {})
                .get("is_bot")
            )
            for r in claimed_rows
        )
        has_media = bool(merged["photo_file_ids"] or merged["document_file_ids"])
        has_voice = bool(merged["voice_file_ids"])
        combined_text = merged["combined_text"]

        sender_name = (first_msg.get("from") or {}).get("first_name") or "Operator"
        actor_person_id, actor_label = await asyncio.to_thread(
            _resolve_person_by_telegram, sb, user_id, sender_name
        )
        scope = "munim" if domain_channel == "munim" else ("inventory_opening" if domain_channel == "inventory_opening" else "production")

        raw_open_goals = await asyncio.to_thread(
            lambda: (
                sb.table("agent_goals")
                .select(
                    "id,owner_person_id,telegram_chat_id,telegram_bot_msg_id,domain_scope,"
                    "goal_type,status,summary_title,missing_slots,pending_prompt,updated_at,created_at"
                )
                .in_("status", ["gathering_info", "awaiting_confirmation", "needs_error_fix"])
                .order("updated_at", desc=True)
                .limit(20)
                .execute()
                .data
                or []
            )
        )
        relevant_open_goals = rank_open_goals_for_turn(
            raw_open_goals,
            owner_person_id=actor_person_id,
            telegram_chat_id=chat_id,
            domain_scope=scope,
            reply_to_bot_msg_id=merged["reply_to_message_id"],
            max_goals=4,
        )

        # Rec #1: Deterministic pure-chatter check on allowlisted operator channels (never silently drop replies!)
        if (
            is_group
            and not is_reply_to_bot
            and not has_media
            and not has_voice
            and not ("@" in combined_text or combined_text.startswith("/"))
            and should_ignore_pure_chatter(combined_text, relevant_open_goals)
        ):
            await asyncio.to_thread(
                lambda: sb.table("telegram_inbox_buffer").update(
                    {"status": "ignored", "processed_at": datetime.now(timezone.utc).isoformat()}
                ).in_("id", row_ids).execute()
            )
            return

        if not has_media and not has_voice and combined_text:
            handled_shortcut = False
            if scope == "inventory_opening":
                handled_shortcut = await opening_picker.try_handle_opening_reply_shortcut(
                    sb, chat_id=chat_id, text=combined_text, reply_to_message_id=merged["reply_to_message_id"],
                    latest_message_id=merged["latest_message_id"], open_goals=relevant_open_goals,
                )
            if not handled_shortcut:
                handled_shortcut = await inventory_split_picker.try_handle_inventory_split_freight_reply(
                    sb, chat_id=chat_id, text=combined_text, reply_to_message_id=merged["reply_to_message_id"],
                    latest_message_id=merged["latest_message_id"], open_goals=relevant_open_goals,
                )
            if handled_shortcut:
                await asyncio.to_thread(
                    lambda: sb.table("telegram_inbox_buffer").update(
                        {"status": "processed", "processed_at": datetime.now(timezone.utc).isoformat()}
                    ).in_("id", row_ids).execute()
                )
                return

        doc_items = merged.get("documents") or [{"file_id": dfid} for dfid in merged["document_file_ids"]]
        download_ids = [*merged["voice_file_ids"], *merged["photo_file_ids"], *[d["file_id"] for d in doc_items]]
        downloaded = (
            await asyncio.gather(*(telegram_api.download_file_bytes(fid) for fid in download_ids))
            if download_ids
            else []
        )
        v_end = len(merged["voice_file_ids"])
        p_end = v_end + len(merged["photo_file_ids"])

        voice_clips: list[tuple[bytes, str]] = [
            (v_data, "audio/ogg") for v_data, _ in downloaded[:v_end] if v_data
        ]
        audio_bytes = voice_clips[0][0] if voice_clips else None
        extra_audio_files = voice_clips[1:] or None

        media_files: list[tuple[bytes, str]] = []
        unsupported_docs: list[str] = []
        for b_data, dl_path in downloaded[v_end:p_end]:
            photo_mime = _detect_supported_media_mime(b_data, "image/jpeg", None, dl_path) or "image/jpeg"
            media_files.append((b_data, photo_mime))
        for doc, (b_data, dl_path) in zip(doc_items, downloaded[p_end:]):
            doc_mime = _detect_supported_media_mime(
                b_data, doc.get("mime_type"), doc.get("file_name"), dl_path
            )
            if doc_mime:
                media_files.append((b_data, doc_mime))
            else:
                unsupported_docs.append(str(doc.get("file_name") or doc.get("mime_type") or "file"))

        if unsupported_docs and not media_files and not voice_clips and not combined_text:
            await telegram_api.send_message(
                chat_id=chat_id,
                text=(
                    "⚠️ Ye file format abhi support nahi hai "
                    f"(`{', '.join(unsupported_docs[:2])}`). Kripya *PDF* ya *Photo (JPG/PNG/WEBP)* bhejein, "
                    "ya details text/voice me likhein."
                ),
                reply_to_message_id=merged["latest_message_id"],
            )
            sb.table("telegram_inbox_buffer").update(
                {"status": "processed", "processed_at": datetime.now(timezone.utc).isoformat()}
            ).in_("id", row_ids).execute()
            return

        media_batches: list[list[tuple[bytes, str]] | None] = (
            inventory_ai.partition_opening_media_batches(media_files)
            if (scope == "inventory_opening" and media_files)
            else [media_files or None]
        )
        reply_to = merged["latest_message_id"]

        for batch_idx, batch_media in enumerate(media_batches):
            turn_res = await agent_core.run_agent_turn(
                sb,
                owner_person_id=actor_person_id,
                actor_label=actor_label,
                source_channel="telegram",
                domain_scope=scope,
                text=combined_text or None,
                audio_bytes=audio_bytes if batch_idx == 0 else None,
                audio_mime_type="audio/ogg",
                extra_audio_files=extra_audio_files if batch_idx == 0 else None,
                media_files=batch_media,
                telegram_chat_id=chat_id,
                reply_to_bot_msg_id=merged["reply_to_message_id"],
            )

            heard_hdr = format_voice_receipt_header(turn_res.get("heard_transcript")) if batch_idx == 0 else ""
            if unsupported_docs and batch_idx == 0:
                heard_hdr = f"{heard_hdr}⚠️ _Unsupported file skipped ({', '.join(unsupported_docs[:2])}); only PDF/JPG/PNG supported._\n"

            # Rec #3: Strip inline buttons from superseded / resolved Telegram cards before posting updated cards
            superseded_mids: list[int] = [int(x) for x in (turn_res.get("retired_bot_msg_ids") or []) if x]
            for g_out in turn_res.get("goals") or []:
                if g_out.get("superseded_bot_msg_id"):
                    superseded_mids.append(int(g_out["superseded_bot_msg_id"]))
            for old_mid in dict.fromkeys(superseded_mids):
                try:
                    await telegram_api.edit_message_text(
                        chat_id=chat_id,
                        message_id=old_mid,
                        text="⤵️ _Updated below_",
                        reply_markup={"inline_keyboard": []},
                    )
                except Exception as exc:
                    logger.warning("Could not retire superseded Telegram card msg=%s: %s", old_mid, exc)

            if not turn_res.get("goals"):
                await telegram_api.send_message(
                    chat_id=chat_id,
                    text=f"{heard_hdr}{turn_res.get('reply_text') or 'Done.'}",
                    reply_to_message_id=reply_to,
                )
            else:
                for idx, g_out in enumerate(turn_res["goals"]):
                    prefix = heard_hdr if idx == 0 else ""
                    st = g_out.get("status")
                    if st == "completed":
                        body = f"{prefix}✅ *Updated*\n{g_out.get('receipt') or g_out.get('summary_title')}"
                    elif st == "gathering_info":
                        body = f"{prefix}❓ *{g_out.get('summary_title') or 'Quick Check'}*\n{g_out.get('prompt')}"
                    elif st == "needs_error_fix":
                        body = f"{prefix}{g_out.get('prompt')}"
                    else:
                        body = f"{prefix}{g_out.get('prompt') or g_out.get('summary_title')}"

                    kb = _build_goal_keyboard(g_out)
                    sent = await telegram_api.send_message(
                        chat_id=chat_id,
                        text=body,
                        reply_markup=kb,
                        reply_to_message_id=reply_to if idx == 0 else None,
                    )
                    bot_mid = (sent.get("result") or {}).get("message_id")
                    if bot_mid and g_out.get("goal_id"):
                        gid_upd = g_out["goal_id"]
                        await asyncio.to_thread(
                            lambda gid_upd=gid_upd, bot_mid=bot_mid: sb.table("agent_goals")
                            .update({"telegram_bot_msg_id": bot_mid})
                            .eq("id", gid_upd)
                            .execute()
                        )

        await asyncio.to_thread(
            lambda: sb.table("telegram_inbox_buffer").update(
                {"status": "processed", "processed_at": datetime.now(timezone.utc).isoformat()}
            ).in_("id", row_ids).execute()
        )
    except Exception as exc:
        logger.exception("Error processing debounced Telegram burst for chat=%s user=%s", chat_id, user_id)
        await asyncio.to_thread(
            lambda: sb.table("telegram_inbox_buffer").update(
                {"status": "failed", "processed_at": datetime.now(timezone.utc).isoformat()}
            ).in_("id", row_ids).execute()
        )
        try:
            await telegram_api.send_message(
                chat_id=chat_id,
                text=(
                    f"⚠️ Maaf kijiye, message process karne me error aa gaya (`{type(exc).__name__}`). "
                    "Kripya dobara bhejein ya photo/text clear karke try karein."
                ),
                reply_to_message_id=reply_to_on_err,
            )
        except Exception as send_exc:
            logger.warning("Could not send Telegram failure notice for chat=%s: %s", chat_id, send_exc)


async def process_debounced_burst(
    chat_id: int,
    user_id: int,
    wait_locally: bool = False,
    debounce_override: float | None = None,
) -> None:
    settings = get_settings()
    if debounce_override is not None:
        debounce_s = max(float(debounce_override), 0.0)
    else:
        debounce_s = max(float(settings.telegram_burst_debounce_seconds or 0.0), 0.0)
    if wait_locally and debounce_s > 0:
        await asyncio.sleep(debounce_s)

    sb = get_supabase_admin()
    for _drain_pass in range(5):
        claimed_rows = await _claim_next_telegram_burst(
            sb,
            chat_id,
            user_id,
            debounce_s,
            apply_debounce=(_drain_pass == 0),
            settings=settings,
        )
        if not claimed_rows:
            return
        await _process_claimed_telegram_burst(
            sb, claimed_rows, chat_id=chat_id, user_id=user_id, settings=settings
        )


# ---------------------------------------------------------------------------
# FastAPI Routes
# ---------------------------------------------------------------------------
@router.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    _verify_webhook_secret(x_telegram_bot_api_secret_token, settings.telegram_webhook_secret)
    update: dict[str, Any] = await request.json()
    update_id = update.get("update_id")
    if update_id is None:
        return {"ok": True}

    user_id, chat_id = _extract_user_and_chat(update)
    domain_channel = _resolve_domain_channel(chat_id or 0, settings)

    if domain_channel == "attendance":
        sb = get_supabase_admin()
        ok_att, _ = await asyncio.to_thread(
            attendance_ocr.is_telegram_user_authorized_for_attendance, sb, user_id, settings
        )
        if not ok_att:
            logger.warning("Ignored unauthorized Telegram attendance user_id=%s", user_id)
            return {"ok": True, "ignored": "unauthorized_user"}
    elif not settings.allowed_telegram_id_set or user_id not in settings.allowed_telegram_id_set:
        logger.warning("Ignored unauthorized Telegram user_id=%s", user_id)
        return {"ok": True, "ignored": "unauthorized_user"}
    else:
        sb = get_supabase_admin()

    if "callback_query" in update:
        cq = update["callback_query"]
        try:
            ing = await asyncio.to_thread(
                db_atomic.ingest_telegram_update,
                sb,
                update_id=int(update_id),
                chat_id=int(chat_id or 0),
                user_id=int(user_id) if user_id else None,
                insert_buffer=False,
            )
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Webhook dedup insert failed.") from exc
        if ing.get("deduped"):
            return {"ok": True, "deduped": True}
        if settings.cloud_tasks_enabled:
            await asyncio.to_thread(
                telegram_sweeper.dispatch_task_or_rollback,
                sb,
                update_id=int(update_id),
                payload={"callback_query": cq},
                settings=settings,
                delay_seconds=0.0,
                dispatch_fn=_dispatch_to_cloud_tasks,
            )
            if settings.telegram_bot_token:
                try:
                    await telegram_api.answer_callback_query(str(cq.get("id") or ""), "Working...")
                except Exception:
                    pass
        else:
            background_tasks.add_task(_handle_agent_callback, sb, cq)
        return {"ok": True, "queued": True}

    if "edited_message" in update and "message" not in update:
        edited_msg = update["edited_message"] or {}
        edited_mid = edited_msg.get("message_id")
        if not chat_id or not user_id:
            return {"ok": True}
        try:
            ing_edit = await asyncio.to_thread(
                db_atomic.ingest_telegram_update,
                sb,
                update_id=int(update_id),
                chat_id=int(chat_id),
                user_id=int(user_id),
                insert_buffer=False,
            )
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Webhook dedup insert failed.") from exc
        if ing_edit.get("deduped"):
            return {"ok": True, "deduped": True}
        if settings.cloud_tasks_enabled:
            await asyncio.to_thread(
                telegram_sweeper.dispatch_task_or_rollback,
                sb,
                update_id=int(update_id),
                payload={"edited_message_hint": {"chat_id": int(chat_id), "message_id": edited_mid}},
                settings=settings,
                delay_seconds=0.0,
                dispatch_fn=_dispatch_to_cloud_tasks,
            )
        else:
            background_tasks.add_task(_send_edited_message_hint, int(chat_id), edited_mid)
        return {"ok": True, "ignored": "edited_message"}

    msg = update.get("message") or {}
    if not msg or not chat_id or not user_id:
        return {"ok": True}

    # 1+2. Atomic dedup + smart burst buffer insert (0.8s text/voice vs 2.0s media/album)
    try:
        ing = await asyncio.to_thread(
            db_atomic.ingest_telegram_update,
            sb,
            update_id=int(update_id),
            chat_id=int(chat_id),
            user_id=int(user_id),
            insert_buffer=True,
            domain_channel=domain_channel,
            message_id=msg.get("message_id"),
            reply_to_message_id=(msg.get("reply_to_message") or {}).get("message_id"),
            media_group_id=msg.get("media_group_id"),
            raw_payload=update,
        )
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Webhook dedup insert failed.") from exc
    if ing.get("deduped"):
        return {"ok": True, "deduped": True}

    delay_s = telegram_sweeper.select_burst_debounce_seconds(msg, settings)
    worker_payload = {"chat_id": int(chat_id), "user_id": int(user_id), "debounce_seconds": delay_s}
    if settings.cloud_tasks_enabled:
        await asyncio.to_thread(
            telegram_sweeper.dispatch_task_or_rollback,
            sb,
            update_id=int(update_id),
            payload=worker_payload,
            settings=settings,
            delay_seconds=delay_s,
            dispatch_fn=_dispatch_to_cloud_tasks,
        )
    else:
        background_tasks.add_task(process_debounced_burst, int(chat_id), int(user_id), True, delay_s)

    try:
        await asyncio.to_thread(
            telegram_sweeper.sweep_stale_telegram_buffers,
            sb,
            settings,
            dispatch_fn=_dispatch_to_cloud_tasks,
            local_process_fn=process_debounced_burst,
            background_tasks=background_tasks,
            exclude_pair=(int(chat_id), int(user_id)),
            limit=5,
        )
    except Exception:
        pass
    return {"ok": True, "buffered": True}


@router.post("/tasks/telegram-worker")
async def telegram_worker(
    request: Request,
    x_cron_secret: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if not settings.cron_auth_secret or not hmac.compare_digest(x_cron_secret or "", settings.cron_auth_secret):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid task worker secret.")
    payload: dict[str, Any] = await request.json()
    if isinstance(payload.get("callback_query"), dict):
        return await _handle_agent_callback(
            get_supabase_admin(), payload["callback_query"], already_answered=True
        )
    if isinstance(payload.get("edited_message_hint"), dict):
        hint = payload["edited_message_hint"]
        cid = int(hint.get("chat_id") or 0)
        if cid:
            await _send_edited_message_hint(cid, hint.get("message_id"))
        return {"ok": True}
    chat_id = int(payload.get("chat_id") or 0)
    user_id = int(payload.get("user_id") or 0)
    raw_deb = payload.get("debounce_seconds")
    deb_ov = float(raw_deb) if raw_deb is not None else None
    if chat_id and user_id:
        await process_debounced_burst(chat_id, user_id, wait_locally=False, debounce_override=deb_ov)
    return {"ok": True}


@router.post("/tasks/goal-retry")
async def goal_retry_worker(
    request: Request,
    x_cron_secret: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if not settings.cron_auth_secret or not hmac.compare_digest(x_cron_secret or "", settings.cron_auth_secret):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid task worker secret.")
    payload: dict[str, Any] = await request.json()
    goal_id = str(payload.get("goal_id") or "")
    if not goal_id:
        return {"ok": False, "error": "Missing goal_id"}
    return await goal_intelligence.execute_scheduled_goal_retry(
        get_supabase_admin(),
        goal_id=goal_id,
        actor_person_id=payload.get("actor_person_id"),
        actor_label=str(payload.get("actor_label") or "Auto-Retry"),
    )
