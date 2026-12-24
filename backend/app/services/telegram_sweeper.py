"""Zero-idle-cost stale telegram_inbox_buffer sweeper, Cloud Tasks dispatcher, and burst debounce helpers."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import json
import logging
from typing import Any, Callable

from fastapi import BackgroundTasks, HTTPException, status
import httpx

from app.config import Settings
from app.services import db_atomic, http_clients, inventory_split_picker, opening_picker

logger = logging.getLogger(__name__)

EDITED_MESSAGE_HINT = (
    "ℹ️ Edited messages bot pick up nahi karta — change karne ke liye bot ke card pe "
    "reply karein ya Edit/Discard tap karein."
)


def detect_supported_media_mime(
    data: bytes,
    declared_mime: str | None = None,
    file_name: str | None = None,
    file_path: str | None = None,
) -> str | None:
    """Sniff supported image/PDF formats from magic bytes, MIME, or extension."""
    if data:
        if data[:3] == b"\xff\xd8\xff":
            return "image/jpeg"
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return "image/png"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"
        if data[:16].lstrip().startswith(b"%PDF-"):
            return "application/pdf"

    dm = (declared_mime or "").split(";")[0].strip().lower()
    if dm == "image/jpg":
        dm = "image/jpeg"
    if dm in {"image/jpeg", "image/png", "image/webp", "application/pdf"}:
        return dm

    ref = (file_name or file_path or "").strip().lower()
    if ref.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if ref.endswith(".png"):
        return "image/png"
    if ref.endswith(".webp"):
        return "image/webp"
    if ref.endswith(".pdf"):
        return "application/pdf"
    return None


def build_choice_rows(gid: str, choices: list[dict[str, Any]]) -> list[list[dict[str, str]]]:
    """Format up to 4 AgentCore inline choice buttons into 1- or 2-column rows."""
    rows: list[list[dict[str, str]]] = []
    btns = [
        {
            "text": str(ch.get("label") or f"Option {idx + 1}")[:48],
            "callback_data": f"ag_choice:{gid}:{idx}",
        }
        for idx, ch in enumerate(choices[:4])
    ]
    if len(btns) >= 2 and all(len(b["text"]) <= 22 for b in btns):
        for i in range(0, len(btns), 2):
            rows.append(btns[i : i + 2])
    else:
        for b in btns:
            rows.append([b])
    return rows


def build_goal_keyboard(goal_out: dict[str, Any]) -> dict[str, Any] | None:
    """Build Telegram InlineKeyboardMarkup dict for an AgentCore goal state."""
    gid = str(goal_out.get("goal_id") or "")
    st = goal_out.get("status")
    choices = goal_out.get("choices") or []

    if st == "completed":
        if goal_out.get("undo_available"):
            return {"inline_keyboard": [[{"text": "↩️ Undo", "callback_data": f"ag_undo:{gid}"}]]}
        return None

    if st in ("awaiting_confirmation", "transient_retry_pending"):
        inv_kb = inventory_split_picker.build_inventory_load_keyboard(goal_out)
        if inv_kb is not None:
            return inv_kb
        opening_kb = opening_picker.build_opening_confirm_keyboard(goal_out)
        if opening_kb is not None:
            return opening_kb
        rows = build_choice_rows(gid, choices) if choices else []
        rows.append([
            {"text": "✅ Confirm", "callback_data": f"ag_confirm:{gid}"},
            {"text": "📥 Clerk Later", "callback_data": f"ag_park:{gid}"},
            {"text": "❌ Discard", "callback_data": f"ag_discard:{gid}"},
        ])
        return {"inline_keyboard": rows}

    if st in ("gathering_info", "needs_error_fix"):
        inv_kb = inventory_split_picker.build_inventory_load_keyboard(goal_out)
        if inv_kb is not None:
            return inv_kb
        rows = build_choice_rows(gid, choices)
        bottom_row = []
        if st == "needs_error_fix":
            bottom_row.append({"text": "📥 Let Clerk Fix Later", "callback_data": f"ag_park:{gid}"})
        bottom_row.append({"text": "❌ Discard", "callback_data": f"ag_discard:{gid}"})
        rows.append(bottom_row)
        return {"inline_keyboard": rows}

    return None


def message_has_media(msg: dict[str, Any]) -> bool:
    """Return True when a Telegram message carries a photo, document, or media_group_id."""
    return bool(msg.get("photo") or msg.get("document") or msg.get("media_group_id"))


def select_burst_debounce_seconds(msg: dict[str, Any], settings: Settings) -> float:
    """Choose 0.8s for standalone text/voice and 2.0s for photo/document/album bursts (capped by burst setting)."""
    cap = max(float(settings.telegram_burst_debounce_seconds or 0.0), 0.0)
    if cap <= 0.0:
        return 0.0
    target = (
        settings.telegram_media_debounce_seconds
        if message_has_media(msg)
        else settings.telegram_text_debounce_seconds
    )
    return min(max(float(target), 0.0), cap)


def select_claimed_burst_debounce_seconds(
    buffered_rows: list[dict[str, Any]],
    fallback_debounce_s: float,
    settings: Settings,
) -> float:
    """Upgrade effective burst wait to media debounce if any row in the burst carries media."""
    cap = max(float(settings.telegram_burst_debounce_seconds or 0.0), 0.0)
    if cap <= 0.0 or fallback_debounce_s <= 0.0:
        return 0.0
    has_media = False
    for row in buffered_rows:
        payload = row.get("raw_payload") or row.get("payload") or {}
        msg = payload.get("message") or payload.get("edited_message") or {}
        if row.get("media_group_id") or message_has_media(msg):
            has_media = True
            break
    if has_media:
        media_s = min(max(float(settings.telegram_media_debounce_seconds), 0.0), cap)
        return max(fallback_debounce_s, media_s)
    return min(fallback_debounce_s, cap)


def dispatch_to_cloud_tasks(
    update: dict[str, Any], settings: Settings, delay_seconds: float = 0.0
) -> None:
    """Enqueue an async HTTP task via Cloud Tasks v2 REST API (zero grpcio dependency)."""
    token = http_clients.get_cloud_tasks_access_token()
    api_url = (
        f"https://cloudtasks.googleapis.com/v2/projects/{settings.gcp_project_id}"
        f"/locations/{settings.gcp_region}/queues/{settings.cloud_tasks_queue}/tasks"
    )
    target_url = f"{settings.app_base_url.rstrip('/')}/tasks/telegram-worker"
    body_b64 = base64.b64encode(json.dumps(update).encode("utf-8")).decode("ascii")
    task_obj: dict[str, Any] = {
        "httpRequest": {
            "httpMethod": "POST",
            "url": target_url,
            "headers": {
                "Content-Type": "application/json",
                "X-Cron-Secret": settings.cron_auth_secret,
            },
            "body": body_b64,
        }
    }
    if delay_seconds > 0:
        sched_dt = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
        task_obj["scheduleTime"] = sched_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    headers = {"Authorization": f"Bearer {token}"}
    if httpx.post is not http_clients._REAL_HTTPX_POST:
        resp = httpx.post(api_url, headers=headers, json={"task": task_obj}, timeout=10.0)
    else:
        sync_client = http_clients.get_sync_http_client("cloud_tasks", default_timeout=10.0)
        resp = sync_client.post(api_url, headers=headers, json={"task": task_obj})
    resp.raise_for_status()


def dispatch_task_or_rollback(
    sb: Any,
    *,
    update_id: int,
    payload: dict[str, Any],
    settings: Settings,
    delay_seconds: float,
    dispatch_fn: Callable[..., Any],
) -> None:
    """Dispatch a Cloud Task or atomically erase dedup+buffer so Telegram retries cleanly."""
    try:
        dispatch_fn(payload, settings, delay_seconds=delay_seconds)
    except Exception as exc:
        try:
            db_atomic.rollback_telegram_update(sb, update_id=int(update_id))
        except Exception:
            logger.exception("Failed rolling back Telegram update_id=%s", update_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to dispatch Telegram task.",
        ) from exc


def sweep_stale_telegram_buffers(
    sb: Any,
    settings: Settings,
    *,
    dispatch_fn: Callable[..., Any],
    local_process_fn: Callable[..., Any],
    background_tasks: BackgroundTasks | None = None,
    older_than_seconds: float = 30.0,
    exclude_pair: tuple[int, int] | None = None,
    limit: int = 20,
) -> list[tuple[int, int]]:
    """Opportunistically re-dispatch buffered Telegram bursts older than older_than_seconds."""
    pairs = db_atomic.find_stale_buffered_pairs(
        sb,
        older_than_seconds=older_than_seconds,
        exclude_pair=exclude_pair,
        limit=limit,
    )
    dispatched: list[tuple[int, int]] = []
    for cid, uid in pairs:
        try:
            if settings.cloud_tasks_enabled:
                dispatch_fn({"chat_id": cid, "user_id": uid}, settings, delay_seconds=0.0)
            elif background_tasks is not None:
                background_tasks.add_task(local_process_fn, cid, uid, False)
            else:
                continue
            dispatched.append((cid, uid))
        except Exception as exc:
            logger.warning(
                "Failed to re-dispatch stale Telegram buffer chat=%s user=%s: %s",
                cid,
                uid,
                exc,
            )
    return dispatched


async def sweep_stale_telegram_buffers_async(
    sb: Any,
    settings: Settings,
    *,
    dispatch_fn: Callable[..., Any],
    local_process_fn: Callable[..., Any],
    older_than_seconds: float = 30.0,
    limit: int = 20,
) -> list[tuple[int, int]]:
    """Async sweeper variant for /cron endpoints."""
    pairs = db_atomic.find_stale_buffered_pairs(
        sb, older_than_seconds=older_than_seconds, limit=limit
    )
    dispatched: list[tuple[int, int]] = []
    for cid, uid in pairs:
        try:
            if settings.cloud_tasks_enabled:
                dispatch_fn({"chat_id": cid, "user_id": uid}, settings, delay_seconds=0.0)
            else:
                await local_process_fn(cid, uid, wait_locally=False)
            dispatched.append((cid, uid))
        except Exception as exc:
            logger.warning(
                "Cron failed to sweep stale Telegram buffer chat=%s user=%s: %s",
                cid,
                uid,
                exc,
            )
    return dispatched
