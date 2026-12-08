"""Atomic CAS state transitions, per-step checkpointing, crash persistence, and sync undo for agent_goals."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from app.services import step_executors, zoho

OPEN_GOAL_STATUSES: tuple[str, ...] = (
    "gathering_info",
    "awaiting_confirmation",
    "needs_error_fix",
    "parked_for_clerk",
)


def _parse_utc(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if not raw or not isinstance(raw, str):
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def closed_goal_response(goal_id: str, status: str | None = None) -> dict[str, Any]:
    """Standard non-mutating reply when a stale button tap hits an executing or closed goal."""
    st = str(status or "unknown")
    msg = (
        f"Already {st}."
        if status
        else "This action is already finalized or in progress."
    )
    return {
        "ok": False,
        "already_closed": True,
        "goal_id": goal_id,
        "status": st,
        "prompt": msg,
        "receipt": msg,
    }


def transition_goal_status(
    sb: Any,
    goal_id: str,
    *,
    allowed_from: tuple[str, ...],
    to_status: str,
    patch: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Atomically transition agent_goals.status only if current status is in allowed_from."""
    payload: dict[str, Any] = {
        **(patch or {}),
        "status": to_status,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    rows = (
        sb.table("agent_goals")
        .update(payload)
        .eq("id", goal_id)
        .in_("status", list(allowed_from))
        .execute()
        .data
        or []
    )
    return rows[0] if rows else None


def checkpoint_goal_step(
    sb: Any,
    goal_id: str,
    *,
    steps: list[dict[str, Any]],
    slots: dict[str, Any],
    undo_ids: list[str],
) -> None:
    """Persist per-step execution progress immediately after each successful step."""
    sb.table("agent_goals").update(
        {
            "steps": steps,
            "collected_slots": slots,
            "undo_event_ids": undo_ids,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    ).eq("id", goal_id).eq("status", "executing").execute()


def finalize_completed_goal(
    sb: Any,
    goal_id: str,
    *,
    steps: list[dict[str, Any]],
    slots: dict[str, Any],
    undo_ids: list[str],
    meta_done: dict[str, Any],
    project_uuid: str | None,
    customer_uuid: str | None,
) -> None:
    """Mark an executing agent_goal completed with final steps, slots, undo IDs, and metadata."""
    sb.table("agent_goals").update(
        {
            "status": "completed",
            "steps": steps,
            "collected_slots": slots,
            "undo_event_ids": undo_ids,
            "project_id": project_uuid,
            "customer_id": customer_uuid,
            "metadata": meta_done,
            "resolved_at": datetime.now(timezone.utc).isoformat(),
        }
    ).eq("id", goal_id).execute()


def persist_step_failure_status(
    sb: Any,
    goal_id: str,
    *,
    to_status: str = "needs_error_fix",
    steps: list[dict[str, Any]],
    pending_prompt: str,
    repair_options: list[dict[str, Any]] | None = None,
    slots: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Persist failed step outcome onto agent_goals without leaving the row stuck in executing."""
    patch: dict[str, Any] = {
        "status": to_status,
        "steps": steps,
        "pending_prompt": pending_prompt,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if repair_options is not None:
        patch["repair_options"] = repair_options
    if slots is not None:
        patch["collected_slots"] = slots
    if metadata is not None:
        patch["metadata"] = metadata
    sb.table("agent_goals").update(patch).eq("id", goal_id).execute()


def persist_step_crash(
    sb: Any,
    goal_id: str,
    *,
    op: str,
    step: dict[str, Any],
    steps: list[dict[str, Any]],
    slots: dict[str, Any],
    undo_ids: list[str],
    summary_title: Any,
    exc: Exception,
) -> dict[str, Any]:
    """Move goal out of 'executing' into 'needs_error_fix' if _run_single_step raises unexpectedly."""
    step["status"] = "failed_validation"
    step["error_kind"] = "validation_400"
    step["error_detail"] = {"message": str(exc)[:240]}
    crash_msg = f"⚠️ Unexpected error during `{op}`: {str(exc)[:180]}"
    sb.table("agent_goals").update(
        {
            "status": "needs_error_fix",
            "steps": steps,
            "collected_slots": slots,
            "undo_event_ids": undo_ids,
            "pending_prompt": crash_msg,
            "repair_options": [],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    ).eq("id", goal_id).execute()
    return {
        "goal_id": goal_id,
        "status": "needs_error_fix",
        "summary_title": summary_title,
        "prompt": crash_msg,
        "choices": [],
        "can_park_for_clerk": True,
    }


def claim_goal_for_undo(
    sb: Any, goal_id: str, *, stale_seconds: float = 300.0
) -> tuple[dict[str, Any] | None, str | None]:
    """Atomically claim completed -> undoing (with stale >5min reclaim CAS on updated_at)."""
    claimed = transition_goal_status(
        sb,
        goal_id,
        allowed_from=("completed",),
        to_status="undoing",
    )
    if claimed:
        return claimed, None

    cur = sb.table("agent_goals").select("*").eq("id", goal_id).limit(1).execute().data or []
    if not cur:
        return None, "not_found"

    row = cur[0]
    st = str(row.get("status") or "")
    if st == "undone":
        return None, "already_undone"
    if st == "undoing":
        now_utc = datetime.now(timezone.utc)
        raw_ts = row.get("updated_at")
        ts = _parse_utc(raw_ts)
        if ts and (now_utc - ts).total_seconds() > stale_seconds:
            q = (
                sb.table("agent_goals")
                .update({"status": "undoing", "updated_at": now_utc.isoformat()})
                .eq("id", goal_id)
                .eq("status", "undoing")
            )
            if raw_ts is not None:
                q = q.eq("updated_at", raw_ts)
            reclaimed = q.execute().data or []
            if reclaimed:
                return reclaimed[0], None
        return None, "undo_in_progress"
    return None, f"invalid_status:{st}"


def rollback_goal_undo(sb: Any, goal_id: str) -> None:
    """Restore undoing -> completed if reversal fails cleanly."""
    transition_goal_status(sb, goal_id, allowed_from=("undoing",), to_status="completed")


def finish_goal_undo(sb: Any, goal_id: str) -> None:
    """Finalize undoing -> undone after reversal succeeds."""
    transition_goal_status(sb, goal_id, allowed_from=("undoing",), to_status="undone")


def execute_sync_goal_undo(
    sb: Any, *, goal_id: str, actor_person_id: str | None = None
) -> dict[str, Any]:
    """CAS-locked 1-tap [↩️ Undo] for sync Production stage moves & low-risk Master edits."""
    g, err_code = claim_goal_for_undo(sb, goal_id)
    if not g:
        if err_code == "already_undone":
            return {"ok": True, "already_undone": True, "reverted": []}
        if err_code == "undo_in_progress":
            return {"ok": False, "error": "Undo is already in progress."}
        if err_code == "not_found":
            return {"ok": False, "error": "Goal not found."}
        return {"ok": False, "error": "Goal cannot be undone in its current state."}

    try:
        event_ids = list(g.get("undo_event_ids") or [])
        reverted = step_executors.undo_stage_events(sb, event_ids, actor_person_id=actor_person_id)

        entity_undos = [
            (s.get("result") or {}).get("entity_undo")
            for s in (g.get("steps") or [])
            if (s.get("result") or {}).get("entity_undo")
        ]
        for item in reversed(entity_undos):
            table, rec_id, snap = item.get("table"), item.get("record_id"), item.get("prior_snapshot") or {}
            if table and rec_id and snap:
                sb.table(table).update(snap).eq("id", rec_id).execute()
                for prj_undo in item.get("cascaded_projects_before") or []:
                    if prj_undo.get("id") and prj_undo.get("patch"):
                        sb.table("projects").update(prj_undo["patch"]).eq("id", prj_undo["id"]).execute()
                z_cid = item.get("zoho_contact_id")
                if z_cid and table in ("customers", "vendors"):
                    try:
                        loop = asyncio.get_running_loop()
                        loop.create_task(
                            zoho.sync_existing_zoho_contact(
                                z_cid,
                                name=snap.get("full_name") or snap.get("canonical_name"),
                                phone=snap.get("phone") or "",
                                gstin=snap.get("gstin") if table == "vendors" else None,
                                replace_notes=snap.get("notes") or "",
                            )
                        )
                    except RuntimeError:
                        pass
                reverted.append(f"Reverted {table[:-1] if table.endswith('s') else table} update")
        finish_goal_undo(sb, goal_id)
        return {"ok": True, "reverted": reverted}
    except Exception as exc:
        rollback_goal_undo(sb, goal_id)
        return {"ok": False, "error": f"Undo failed: {exc}"}


def guarded_park_goal(sb: Any, goal_id: str) -> dict[str, Any]:
    """CAS-park an open goal to parked_for_clerk without overwriting completed/executing goals."""
    updated = transition_goal_status(
        sb, goal_id, allowed_from=OPEN_GOAL_STATUSES, to_status="parked_for_clerk"
    )
    if updated:
        return {"ok": True, "goal_id": goal_id, "status": "parked_for_clerk"}
    cur = sb.table("agent_goals").select("status").eq("id", goal_id).limit(1).execute().data or []
    cur_status = cur[0].get("status") if cur else "unknown"
    return {
        "ok": False,
        "already_closed": True,
        "goal_id": goal_id,
        "status": cur_status,
        "error": f"Goal is already {cur_status}.",
    }


def guarded_discard_goal(sb: Any, goal_id: str) -> dict[str, Any]:
    """CAS-discard an open goal without overwriting completed/executing goals."""
    updated = transition_goal_status(
        sb,
        goal_id,
        allowed_from=OPEN_GOAL_STATUSES,
        to_status="discarded",
        patch={"resolved_at": datetime.now(timezone.utc).isoformat()},
    )
    if updated:
        return {"ok": True, "goal_id": goal_id, "status": "discarded"}
    cur = sb.table("agent_goals").select("status").eq("id", goal_id).limit(1).execute().data or []
    cur_status = cur[0].get("status") if cur else "unknown"
    return {
        "ok": False,
        "already_closed": True,
        "goal_id": goal_id,
        "status": cur_status,
        "error": f"Goal is already {cur_status}.",
    }
