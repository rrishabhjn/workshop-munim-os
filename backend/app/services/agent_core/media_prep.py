"""Parallel media triage and background-overlapped GCS upload preparation for AgentCore turns."""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
import logging
from typing import Any

from app.services import action_tools, decisions_triage, media_links, storage
from app.services.goal_primitives import ThinkingLevel

logger = logging.getLogger(__name__)


async def prepare_media_triage_and_uploads(
    media_files: list[tuple[bytes, str]],
    *,
    text: str | None,
    domain_scope: str,
    thinking_level: ThinkingLevel,
) -> dict[str, Any]:
    """Triage all attachments concurrently via Gemini Decisions API and prepare GCS upload specs."""
    now_ts = int(datetime.now(timezone.utc).timestamp())
    triage_results = await asyncio.gather(
        *(
            asyncio.to_thread(
                decisions_triage.triage_media_upload,
                m_bytes,
                m_mime,
                caption=text or "",
                domain_scope=domain_scope,
            )
            for m_bytes, m_mime in media_files
        )
    )

    next_thinking = thinking_level
    triage_kinds: list[str] = []
    media_triage_notes: list[str] = []
    uploaded_gcs_paths: list[str] = []
    upload_specs: list[tuple[str, str, bytes, str]] = []

    for idx, ((m_bytes, m_mime), triage) in enumerate(zip(media_files, triage_results)):
        if triage.media_kind == "multi_txn_screenshot" and domain_scope != "inventory_opening":
            return {
                "early_reply": {
                    "kind": "direct_reply",
                    "heard_transcript": None,
                    "reply_text": (
                        "⚠️ Is screenshot mein ek se zyada transactions dikh rahe hain — "
                        "kripya ek baar mein ek receipt bhejein ya text/voice mein batayein."
                    ),
                    "goals": [],
                }
            }
        if triage.recommended_thinking == "high":
            next_thinking = "high"
        elif triage.recommended_thinking == "medium" and next_thinking == "low":
            next_thinking = "medium"

        triage_kinds.append(triage.media_kind)
        ext = "pdf" if m_mime == "application/pdf" else "webp"
        folder = "supplier_bills" if triage.media_kind == "supplier_bill" else "projects/inbox"
        obj_path = media_links.build_inbox_gcs_path(folder, ext, idx, now_ts)
        storage._remember_local_blob(obj_path, m_bytes)
        uploaded_gcs_paths.append(obj_path)
        upload_specs.append((obj_path, ext, m_bytes, m_mime))
        media_triage_notes.append(
            f"Attachment #{idx + 1}: classified={triage.media_kind}, ocr_difficulty={triage.ocr_difficulty:.2f}"
        )

    return {
        "thinking_level": next_thinking,
        "triage_kinds": triage_kinds,
        "media_triage_notes": media_triage_notes,
        "uploaded_gcs_paths": uploaded_gcs_paths,
        "upload_specs": upload_specs,
    }


def _upload_one_spec_sync(obj_path: str, ext: str, m_bytes: bytes, m_mime: str) -> None:
    try:
        if ext == "webp":
            storage.upload_image_as_webp(obj_path, m_bytes)
        else:
            storage.upload_bytes(obj_path, m_bytes, content_type=m_mime)
    except Exception as exc:
        logger.warning("GCS upload skipped in local/dev mode: %s", exc)


async def upload_prepared_media_to_gcs(
    upload_specs: list[tuple[str, str, bytes, str]],
) -> None:
    """Upload all prepared attachments to GCS concurrently off the critical pre-Gemini path."""
    if not upload_specs:
        return
    await asyncio.gather(
        *(
            asyncio.to_thread(_upload_one_spec_sync, obj_path, ext, m_bytes, m_mime)
            for obj_path, ext, m_bytes, m_mime in upload_specs
        ),
        return_exceptions=True,
    )


def build_multimodal_input_blocks(
    *,
    text: str | None,
    audio_bytes: bytes | None,
    audio_mime_type: str,
    extra_audio_files: list[tuple[bytes, str]] | None,
    media_files: list[tuple[bytes, str]] | None,
    media_triage_notes: list[str],
    pinned_goal_id: str | None,
    domain_scope: str,
) -> tuple[list[tuple[bytes, str]], list[dict[str, Any]]]:
    """Build Gemini Interactions API multimodal input blocks and collected audio list."""
    all_audio_files: list[tuple[bytes, str]] = []
    if audio_bytes:
        all_audio_files.append((audio_bytes, audio_mime_type))
    for ex_bytes, ex_mime in extra_audio_files or []:
        if ex_bytes:
            all_audio_files.append((ex_bytes, ex_mime or audio_mime_type))

    input_blocks: list[dict[str, Any]] = []
    for a_bytes, a_mime in all_audio_files:
        input_blocks.append(
            {
                "type": "audio",
                "data": base64.b64encode(a_bytes).decode("ascii"),
                "mime_type": a_mime,
            }
        )
    for m_bytes, m_mime in media_files or []:
        block_type = "document" if m_mime == "application/pdf" else "image"
        input_blocks.append(
            {
                "type": block_type,
                "data": base64.b64encode(m_bytes).decode("ascii"),
                "mime_type": m_mime,
            }
        )
    prompt_parts: list[str] = []
    if media_triage_notes:
        prompt_parts.append("\n".join(media_triage_notes))
    if all_audio_files:
        prompt_parts.append(
            "[AUDIO ATTACHED: Always include exact Hinglish heard_transcript in every action tool call.]"
        )
    if pinned_goal_id:
        prompt_parts.append(f"[PINNED OPEN GOAL TO RESOLVE: goal_id={pinned_goal_id}]")
    if text and text.strip():
        prompt_parts.append(text.strip())
    elif not prompt_parts or all_audio_files:
        prompt_parts.append(
            "Opening Inventory upload (stock-only, no payment/vendor): extract all line items with landed unit rates."
            if domain_scope == "inventory_opening"
            else "Process the attached voice/media update accurately."
        )
    input_blocks.append({"type": "text", "text": "\n".join(prompt_parts)})
    return all_audio_files, input_blocks


def build_turn_tools(
    base_tools: list[dict[str, Any]], *, has_audio: bool
) -> list[dict[str, Any]]:
    """Require `heard_transcript` on action tools for audio turns without mutating `base_tools`."""
    if not has_audio:
        return base_tools
    out: list[dict[str, Any]] = []
    for tool in base_tools:
        name = str(tool.get("name") or "")
        if action_tools.is_action_tool(name):
            params = dict(tool.get("parameters") or {})
            req = list(dict.fromkeys([*(params.get("required") or []), "heard_transcript"]))
            params["required"] = req
            out.append({**tool, "parameters": params})
        else:
            out.append(tool)
    return out
