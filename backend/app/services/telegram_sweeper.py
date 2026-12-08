"""Zero-idle-cost stale telegram_inbox_buffer sweeper for orphaned Cloud Tasks updates."""

from __future__ import annotations

import logging
from typing import Any, Callable

from fastapi import BackgroundTasks, HTTPException, status

from app.config import Settings
from app.services import db_atomic

logger = logging.getLogger(__name__)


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
