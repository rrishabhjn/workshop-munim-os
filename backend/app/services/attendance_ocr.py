"""Handwritten Attendance Register OCR (`gemini-4-hydrogen`, high thinking) & Draft Commit."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
from typing import Any, Literal

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.config import get_settings
from app.services import attendance_parser, db_pagination, http_clients, storage
from app.services.goal_primitives import IST, merge_unique_str_list

logger = logging.getLogger(__name__)


class RegisterColumn(BaseModel):
    col_index: int
    header_raw: str = Field(description="Exact column header text as written (Hindi/Devanagari or English)")
    header_latin: str | None = Field(default=None, description="Latin transliteration of the worker name")


class RegisterCell(BaseModel):
    day: int = Field(ge=1, le=31, description="Day of month (row number 1..31)")
    col_index: int = Field(ge=0, description="Zero-based worker column index matching columns[]")
    raw_text: str = Field(default="", description="Exact handwritten cell text e.g. '9 to 6', '8:40 to 7', 'A', '8 to'")
    status_hint: Literal["present", "absent", "incomplete", "paid_holiday"] = "present"
    in_raw: str | None = Field(default=None, description="Start time token e.g. '9', '9:30', '8:40'")
    out_raw: str | None = Field(default=None, description="End time token e.g. '6', '8', '10 pm', or null if missing")
    explicit_lunch_minutes: int | None = Field(
        default=None,
        description="Set ONLY if an explicit lunch override note applies to this cell e.g. 'lunch = 2 hours' -> 120",
    )
    raw_site_note: str | None = Field(default=None, description="Optional non-financial site note if written on cell")
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    note: str | None = Field(default=None, description="Scratch-out, margin note, pink override, or legibility remark")


class RegisterPageExtraction(BaseModel):
    month_label: str | None = Field(default=None, description="Month heading written at top of register e.g. 'November'")
    columns: list[RegisterColumn] = Field(default_factory=list)
    cells: list[RegisterCell] = Field(default_factory=list)


def _get_genai_client() -> genai.Client:
    settings = get_settings()
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")
    return http_clients.get_genai_client(settings.gemini_api_key)


def _load_sanitized_workers(sb: Any) -> list[dict[str, Any]]:
    """Fetch strictly non-financial active tracked worker roster (names, Hindi names & aliases only)."""
    rows = (
        sb.table("people")
        .select("id,full_name,hindi_name,person_type,role_tags,aliases,is_active,track_attendance")
        .eq("is_active", True)
        .order("full_name")
        .execute()
        .data
        or []
    )
    return [
        {
            "id": str(r["id"]),
            "full_name": str(r.get("full_name") or ""),
            "hindi_name": (str(r.get("hindi_name") or "").strip() or None),
            "person_type": str(r.get("person_type") or "salaried_karigar"),
            "role_tags": list(r.get("role_tags") or []),
            "aliases": list(r.get("aliases") or []),
            "is_active": True,
            "track_attendance": True,
        }
        for r in rows
        if attendance_parser.is_attendance_tracked_person(r)
    ]


def extract_single_register_page(
    image_bytes: bytes,
    mime_type: str,
    *,
    worker_hints: list[dict[str, Any]],
    month: str,
) -> RegisterPageExtraction:
    """Transcribe one handwritten monthly register page using Gemini 4 Hydrogen (high thinking)."""
    settings = get_settings()
    client = _get_genai_client()

    roster_lines = [
        {
            "name": w["full_name"],
            **({"hindi_name": w["hindi_name"]} if w.get("hindi_name") else {}),
            "aliases": w.get("aliases") or [],
        }
        for w in worker_hints
    ]
    prompt = (
        "You are transcribing a handwritten Indian workshop monthly attendance register grid.\n"
        "Rows are numbered 1..31 down the left side (day of month). Columns across the top are worker names "
        "(often written in Devanagari/Hindi like 'प्रकाश जी', 'जितेन्द्र जी', 'देवीलाल जी').\n\n"
        "STRICT TRANSCRIPTION RULES (do NOT do arithmetic — transcribe faithfully):\n"
        "1. Output every worker column in order (`col_index` starting at 0) with exact `header_raw` and Latin `header_latin`.\n"
        "2. Transcribe EVERY non-empty cell `(day, col_index)` accurately:\n"
        "   - For `'A'` or `'AB'` -> `status_hint='absent'`, `raw_text='A'`, `in_raw=null`, `out_raw=null`.\n"
        "   - For holiday text spanning across columns like 'दिपावली' with 'A' -> `status_hint='absent'`.\n"
        "   - For complete shifts like `'9 to 6'`, `'8:40 to 7'`, `'9 to 10 pm'`, `'12 to 7'` -> "
        "`status_hint='present'`, set `in_raw` and `out_raw` preserving exact minutes & am/pm.\n"
        "   - For incomplete shifts missing an out-time like `'8 to'` or `'9 to'` -> "
        "`status_hint='incomplete'`, set `in_raw`, `out_raw=null`, and lower `confidence <= 0.70`.\n"
        "   - If a margin note/arrow says e.g. `'lunch = 2 hours'` pointing to a day/cell, set `explicit_lunch_minutes=120` "
        "(and record the remark in `note`).\n"
        "   - If a cell is overwritten, scratched out, or smudged, set `confidence <= 0.70` and explain in `note`.\n"
        "   - Skip completely blank cells.\n\n"
        f"TARGET_MONTH: {month}\n"
        f"KNOWN_WORKER_NAMES_FOR_SPELLING_REFERENCE:\n{json.dumps(roster_lines, ensure_ascii=False)}"
    )

    resp = client.models.generate_content(
        model=settings.gemini_live_model,
        contents=[
            types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
            prompt,
        ],
        config=types.GenerateContentConfig(
            thinking_config=types.ThinkingConfig(thinking_level="high"),
            response_mime_type="application/json",
            response_schema=RegisterPageExtraction,
        ),
    )
    raw_text = getattr(resp, "text", None)
    if not raw_text or not str(raw_text).strip():
        raise RuntimeError("Gemini returned an empty response for register OCR.")
    return RegisterPageExtraction.model_validate_json(str(raw_text))


async def extract_register_pages_with_gemini(
    sb: Any,
    files: list[tuple[bytes, str]],
    *,
    month: str,
    workers_cache: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run Gemini high-thinking OCR across 1+ register pages and merge columns cleanly."""
    workers = workers_cache if workers_cache is not None else _load_sanitized_workers(sb)
    pages = await asyncio.gather(
        *(
            asyncio.to_thread(
                extract_single_register_page,
                f_bytes,
                f_mime,
                worker_hints=workers,
                month=month,
            )
            for f_bytes, f_mime in files
        )
    )

    merged_columns: list[dict[str, Any]] = []
    merged_cells: list[dict[str, Any]] = []
    month_labels: list[str] = []
    col_offset = 0

    for page in pages:
        if page.month_label:
            month_labels.append(page.month_label.strip())
        local_to_global: dict[int, int] = {}
        sorted_cols = sorted(page.columns, key=lambda c: int(c.col_index))
        for pos, col in enumerate(sorted_cols):
            g_idx = col_offset + pos
            local_to_global[int(col.col_index)] = g_idx
            merged_columns.append(
                {
                    "col_index": g_idx,
                    "header_raw": col.header_raw,
                    "header_latin": col.header_latin,
                }
            )
        for cell in page.cells:
            g_idx = local_to_global.get(int(cell.col_index))
            if g_idx is None:
                continue
            dumped = cell.model_dump()
            dumped["col_index"] = g_idx
            merged_cells.append(dumped)
        col_offset += len(sorted_cols)

    return {
        "month_label": month_labels[0] if month_labels else None,
        "columns": merged_columns,
        "cells": merged_cells,
    }


def _load_month_existing_rows(sb: Any, month: str) -> list[dict[str, Any]]:
    prefix = f"{month}-"
    start_date, next_month_start = attendance_parser.month_date_bounds(month)
    rows = db_pagination.fetch_all_rows(
        lambda: (
            sb.table("worker_attendance")
            .select("*")
            .gte("work_date", start_date)
            .lt("work_date", next_month_start)
            .order("work_date")
        )
    )
    return [r for r in rows if str(r.get("work_date") or "").startswith(prefix)]


def _is_month_locked(sb: Any, month: str) -> dict[str, Any] | None:
    rows = (
        sb.table("attendance_month_locks")
        .select("*")
        .eq("attendance_month", month)
        .limit(1)
        .execute()
        .data
        or []
    )
    return rows[0] if rows else None


async def create_attendance_upload_draft(
    sb: Any,
    *,
    files: list[tuple[bytes, str]],
    month: str,
    scan_mode: str = "recent_3d",
    uploaded_by_person_id: str | None = None,
    source_channel: str = "web",
    reference_day: int | None = None,
) -> dict[str, Any]:
    """Upload register photos to GCS, run OCR + diff, and persist an attendance_uploads draft."""
    if not files:
        raise ValueError("At least one register photo is required.")
    mode = "full_month" if scan_mode == "full_month" else "recent_3d"
    now_utc = datetime.now(timezone.utc)
    now_ts = int(now_utc.timestamp())

    gcs_paths: list[str] = []
    for idx, (f_bytes, _) in enumerate(files):
        obj_path = f"attendance_registers/{month}/{now_ts}_{idx}.webp"
        storage._remember_local_blob(obj_path, f_bytes)
        try:
            storage.upload_image_as_webp(obj_path, f_bytes)
        except Exception as exc:
            logger.warning("GCS upload skipped in local/dev mode (%s): %s", obj_path, exc)
        gcs_paths.append(obj_path)

    workers = _load_sanitized_workers(sb)
    parsed_payload = await extract_register_pages_with_gemini(
        sb, files, month=month, workers_cache=workers
    )
    existing_rows = _load_month_existing_rows(sb, month)
    diff = attendance_parser.build_attendance_diff(
        month=month,
        extracted_columns=parsed_payload["columns"],
        extracted_cells=parsed_payload["cells"],
        existing_rows=existing_rows,
        people_rows=workers,
        scan_mode=mode,
        reference_day=reference_day,
    )
    lock_row = _is_month_locked(sb, month)

    now_iso = now_utc.isoformat()
    ins = (
        sb.table("attendance_uploads")
        .insert(
            {
                "attendance_month": month,
                "gcs_paths": gcs_paths,
                "source_channel": source_channel,
                "uploaded_by_person_id": uploaded_by_person_id,
                "scan_mode": mode,
                "status": "draft",
                "parsed_payload": parsed_payload,
                "diff_summary": diff,
                "created_at": now_iso,
                "updated_at": now_iso,
            }
        )
        .execute()
        .data
    )
    upload_row = ins[0]
    return {
        "upload_id": str(upload_row["id"]),
        "month": month,
        "scan_mode": mode,
        "status": upload_row["status"],
        "gcs_paths": gcs_paths,
        "is_locked": bool(lock_row),
        "lock_info": lock_row,
        "workers": workers,
        "diff": diff,
    }


def upsert_worker_attendance_cell(
    sb: Any,
    *,
    person_id: str,
    work_date: str,
    status: str,
    start_time_local: str | None = None,
    end_time_local: str | None = None,
    explicit_lunch_minutes: int | None = None,
    raw_cell_text: str | None = None,
    notes: str | None = None,
    upload_id: str | None = None,
    edited_by_person_id: str | None = None,
    raw_site_note: str | None = None,
    confidence: float | None = None,
    site_location: str | None = None,
    site_project_id: str | None = None,
    location_splits: list[dict[str, Any]] | None = None,
    site_label_by_id: dict[str, str] | None = None,
    existing_row: dict[str, Any] | None = None,
    skip_existing_lookup: bool = False,
) -> dict[str, Any]:
    """Deterministically calculate minutes and upsert one (person_id, work_date) row."""
    if skip_existing_lookup:
        existing = existing_row
    else:
        existing_rows = (
            sb.table("worker_attendance")
            .select("*")
            .eq("person_id", person_id)
            .eq("work_date", work_date)
            .limit(1)
            .execute()
            .data
            or []
        )
        existing = existing_rows[0] if existing_rows else None
    if existing and existing.get("attributed_allocation_id"):
        return {
            "ok": False,
            "skipped_locked_attributed": True,
            "error": f"Attendance on {work_date} is already attributed to Site Labor COGS.",
        }

    calc = attendance_parser.compute_attendance_minutes(
        status=status,
        start_hhmm=start_time_local,
        end_hhmm=end_time_local,
        explicit_lunch_minutes=explicit_lunch_minutes,
    )
    now_iso = datetime.now(timezone.utc).isoformat()
    meta = dict((existing or {}).get("metadata") or {})
    if raw_site_note:
        meta["raw_site_note"] = raw_site_note
    meta["needs_review"] = bool(calc["needs_review"])

    label_map = site_label_by_id or {}
    if calc["attendance_status"] in ("absent", "paid_holiday"):
        resolved_loc = "factory"
        resolved_pid: str | None = None
        resolved_splits: list[dict[str, Any]] = []
    elif location_splits:
        cleaned_splits = attendance_parser.normalize_location_splits(
            location_splits, site_label_by_id=label_map
        )
        if cleaned_splits:
            resolved_splits = cleaned_splits
            resolved_pid = None
            resolved_loc = "Split: " + ", ".join(
                f"{leg['site_location']} {leg['hours']:g}h" for leg in cleaned_splits
            )
        else:
            resolved_splits = []
            resolved_pid = None
            resolved_loc = (site_location or "").strip() or "factory"
    elif site_project_id and str(site_project_id).strip():
        clean_pid = str(site_project_id).strip()
        resolved_pid = clean_pid
        resolved_loc = label_map.get(clean_pid) or (site_location or "").strip() or "site"
        resolved_splits = []
    elif site_location is not None or location_splits is not None:
        resolved_pid = None
        resolved_loc = (site_location or "").strip() or "factory"
        resolved_splits = []
    else:
        resolved_loc = (existing or {}).get("site_location") or "factory"
        resolved_pid = (existing or {}).get("site_project_id") or None
        resolved_splits = list((existing or {}).get("location_splits") or [])

    payload: dict[str, Any] = {
        "person_id": person_id,
        "work_date": work_date,
        "attendance_status": calc["attendance_status"],
        "start_time_local": calc["start_time_local"],
        "end_time_local": calc["end_time_local"],
        "lunch_minutes": calc["lunch_minutes"],
        "worked_minutes": calc["worked_minutes"],
        "extra_minutes": calc["extra_minutes"],
        "overtime_minutes": calc["overtime_minutes"],
        "raw_cell_text": raw_cell_text if raw_cell_text is not None else (existing or {}).get("raw_cell_text"),
        "notes": notes if notes is not None else (existing or {}).get("notes"),
        "site_location": resolved_loc[:120],
        "site_project_id": resolved_pid,
        "location_splits": resolved_splits,
        "metadata": meta,
        "updated_at": now_iso,
    }
    if confidence is not None:
        payload["decision_confidence"] = round(float(confidence), 4)
    if upload_id:
        payload["upload_id"] = upload_id
    if edited_by_person_id:
        payload["edited_by_person_id"] = edited_by_person_id

    if existing:
        res = (
            sb.table("worker_attendance")
            .update(payload)
            .eq("id", existing["id"])
            .execute()
            .data
        )
        return {"ok": True, "action": "updated", "row": res[0]}

    payload["created_at"] = now_iso
    res = sb.table("worker_attendance").insert(payload).execute().data
    return {"ok": True, "action": "inserted", "row": res[0]}


def commit_attendance_upload_draft(
    sb: Any,
    *,
    upload_id: str,
    cells: list[dict[str, Any]],
    column_mappings: list[dict[str, Any]] | None = None,
    actor_person_id: str | None = None,
) -> dict[str, Any]:
    """Commit reviewed register cells & column alias mappings for a draft upload."""
    u_rows = (
        sb.table("attendance_uploads")
        .select("*")
        .eq("id", upload_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not u_rows:
        return {"ok": False, "status_code": 404, "error": "Attendance upload draft not found."}
    upload = u_rows[0]
    month = str(upload.get("attendance_month") or datetime.now(IST).strftime("%Y-%m"))

    if _is_month_locked(sb, month):
        return {
            "ok": False,
            "status_code": 409,
            "error": f"Attendance for {month} is locked by Owner/Munim.",
        }

    # 1. Apply any Hindi/unmatched column -> person_id mappings & persist new aliases
    col_to_person: dict[int, str] = {}
    for mapping in column_mappings or []:
        cidx = mapping.get("col_index")
        pid = str(mapping.get("person_id") or "").strip()
        if cidx is not None and pid:
            col_to_person[int(cidx)] = pid
        alias_to_save = str(mapping.get("save_alias") or "").strip()
        if pid and alias_to_save:
            p_rows = sb.table("people").select("id,full_name,aliases").eq("id", pid).limit(1).execute().data or []
            if p_rows:
                cur_p = p_rows[0]
                if alias_to_save.lower() != str(cur_p.get("full_name") or "").strip().lower():
                    merged_aliases = merge_unique_str_list(cur_p.get("aliases"), [alias_to_save])
                    if merged_aliases != list(cur_p.get("aliases") or []):
                        sb.table("people").update({"aliases": merged_aliases}).eq("id", pid).execute()

    # 2. Upsert each approved cell
    saved_rows: list[dict[str, Any]] = []
    skipped_locked: list[dict[str, Any]] = []
    for cell in cells:
        if cell.get("approved") is False:
            continue
        pid = str(cell.get("person_id") or "").strip()
        if not pid and cell.get("col_index") is not None:
            pid = col_to_person.get(int(cell["col_index"]), "")
        work_date = str(cell.get("work_date") or "").strip()
        if not pid or not work_date.startswith(f"{month}-"):
            continue
        res = upsert_worker_attendance_cell(
            sb,
            person_id=pid,
            work_date=work_date,
            status=str(cell.get("attendance_status") or cell.get("status") or "present"),
            start_time_local=cell.get("start_time_local"),
            end_time_local=cell.get("end_time_local"),
            explicit_lunch_minutes=cell.get("lunch_minutes"),
            raw_cell_text=cell.get("raw_cell_text"),
            notes=cell.get("note") or cell.get("notes"),
            upload_id=upload_id,
            edited_by_person_id=actor_person_id,
            raw_site_note=cell.get("raw_site_note"),
            confidence=cell.get("confidence"),
        )
        if res.get("ok"):
            saved_rows.append(res["row"])
        elif res.get("skipped_locked_attributed"):
            skipped_locked.append({"person_id": pid, "work_date": work_date})

    now_iso = datetime.now(timezone.utc).isoformat()
    sb.table("attendance_uploads").update(
        {"status": "committed", "committed_at": now_iso, "updated_at": now_iso}
    ).eq("id", upload_id).execute()

    return {
        "ok": True,
        "upload_id": upload_id,
        "month": month,
        "saved_count": len(saved_rows),
        "skipped_locked_count": len(skipped_locked),
        "rows": saved_rows,
    }


def is_telegram_user_authorized_for_attendance(
    sb: Any, user_id: int | None, settings: Any
) -> tuple[bool, str | None]:
    """Authorize a Telegram sender on the Attendance channel via people flags or allowlist."""
    if not user_id:
        return False, None
    rows = (
        sb.table("people")
        .select("id,can_login_attendance,can_login_munim,is_active")
        .eq("telegram_user_id", int(user_id))
        .limit(1)
        .execute()
        .data
        or []
    )
    if rows:
        r = rows[0]
        if r.get("is_active") is False:
            return False, None
        if r.get("can_login_attendance") is True or r.get("can_login_munim") is True:
            return True, str(r["id"])
        return False, None
    if settings.allowed_telegram_id_set and int(user_id) in settings.allowed_telegram_id_set:
        return True, None
    return False, None


async def handle_telegram_attendance_burst(
    sb: Any,
    *,
    claimed_rows: list[dict[str, Any]],
    chat_id: int,
    user_id: int,
    settings: Any,
) -> dict[str, Any]:
    """Minimal Telegram attendance photo intake -> OCR draft + Web review deep-link button."""
    from app.services import telegram_api
    from app.services.goal_primitives import merge_buffered_telegram_burst

    row_ids = [r["id"] for r in claimed_rows]
    ok_auth, actor_person_id = is_telegram_user_authorized_for_attendance(sb, user_id, settings)
    if not ok_auth:
        sb.table("telegram_inbox_buffer").update(
            {"status": "ignored", "processed_at": datetime.now(timezone.utc).isoformat()}
        ).in_("id", row_ids).execute()
        return {"ok": False, "ignored": "unauthorized"}

    merged = merge_buffered_telegram_burst(claimed_rows)
    reply_msg_id = merged.get("latest_message_id")
    base_url = str(getattr(settings, "app_base_url", "") or "").rstrip("/")

    img_files: list[tuple[bytes, str]] = []
    for fid in merged.get("photo_file_ids") or []:
        b_data, _ = await telegram_api.download_file_bytes(fid)
        if b_data:
            img_files.append((b_data, "image/jpeg"))
    for doc in merged.get("documents") or []:
        mime_hint = str(doc.get("mime_type") or "").lower()
        b_data, dl_path = await telegram_api.download_file_bytes(doc["file_id"])
        if not b_data:
            continue
        is_img = (
            mime_hint.startswith("image/")
            or b_data.startswith(b"\xff\xd8")
            or b_data.startswith(b"\x89PNG")
            or str(dl_path or "").lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
        )
        if is_img:
            img_files.append((b_data, mime_hint if mime_hint.startswith("image/") else "image/jpeg"))

    if not img_files:
        markup = (
            {"inline_keyboard": [[{"text": "🌐 Open Attendance Portal", "url": f"{base_url}/attendance"}]]}
            if base_url
            else None
        )
        await telegram_api.send_message(
            chat_id=chat_id,
            text=(
                "📋 Attendance register upload karne ke liye kripya register ki clear *photo* bhejein, "
                "ya web portal (`/attendance`) par review/mark karein."
            ),
            reply_markup=markup,
            reply_to_message_id=reply_msg_id,
        )
        sb.table("telegram_inbox_buffer").update(
            {"status": "processed", "processed_at": datetime.now(timezone.utc).isoformat()}
        ).in_("id", row_ids).execute()
        return {"ok": True, "kind": "guidance"}

    ym = datetime.now(IST).strftime("%Y-%m")
    draft = await create_attendance_upload_draft(
        sb,
        files=img_files,
        month=ym,
        scan_mode="recent_3d",
        uploaded_by_person_id=actor_person_id,
        source_channel="telegram",
    )
    counts = (draft.get("diff") or {}).get("counts") or {}
    unmatched = len((draft.get("diff") or {}).get("unmatched_columns") or [])
    unmatched_line = f"\n• Unmatched columns: *{unmatched}*" if unmatched else ""
    summary_text = (
        f"📸 *Register Draft Ready ({ym})*\n"
        f"• New: *{counts.get('new', 0)}* · Changed: *{counts.get('changed', 0)}* · Needs Review: *{counts.get('flagged', 0)}*"
        f"{unmatched_line}\n"
        "Review aur save karne ke liye web portal kholein:"
    )
    markup = (
        {
            "inline_keyboard": [
                [{"text": "🌐 Review & Save on Web", "url": f"{base_url}/attendance?upload={draft['upload_id']}"}]
            ]
        }
        if base_url
        else None
    )
    await telegram_api.send_message(
        chat_id=chat_id,
        text=summary_text,
        reply_markup=markup,
        reply_to_message_id=reply_msg_id,
    )
    sb.table("telegram_inbox_buffer").update(
        {"status": "processed", "processed_at": datetime.now(timezone.utc).isoformat()}
    ).in_("id", row_ids).execute()
    return {"ok": True, "upload_id": draft["upload_id"], "counts": counts}
