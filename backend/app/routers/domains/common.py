"""Shared helpers and Pydantic request schemas for `app.routers.domains`."""

from __future__ import annotations

import sys
import threading
import time
from typing import Any
import uuid

from fastapi import HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.auth import CurrentUser
from app.services.parallel_reads import run_parallel


def _pkg() -> Any:
    """Resolve the facade package dynamically so `unittest.mock.patch` seams stay live."""
    return sys.modules[__package__]


_ACTOR_CACHE_LOCK = threading.Lock()
_ACTOR_FLAGS_CACHE: dict[tuple[int, str, str], tuple[float, tuple[str | None, str, bool, bool, bool]]] = {}
_ACTOR_FLAGS_TTL_SEC = 30.0

_LOOKUPS_CACHE_LOCK = threading.Lock()
_LOOKUPS_CACHE: dict[int, tuple[float, dict[str, list[dict[str, Any]]]]] = {}
_LOOKUPS_TTL_SEC = 300.0

MAX_IMAGE_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_AUDIO_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_PDF_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_ATTENDANCE_UPLOAD_FILES = 4


async def read_upload_limited(
    upload: UploadFile,
    *,
    max_bytes: int,
    label: str = "File",
) -> bytes:
    """Read an UploadFile in 256 KB chunks, aborting early with HTTP 413 if over max_bytes."""
    chunks: list[bytes] = []
    total = 0
    chunk_size = 256 * 1024
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            mb = max_bytes / (1024 * 1024)
            limit_str = f"{mb:g}"
            raise HTTPException(
                status_code=413,
                detail=f"{label} exceeds the {limit_str} MB upload limit.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def invalidate_actor_flags_cache() -> None:
    """Clear short-TTL actor-flags cache after roster/permission mutations."""
    with _ACTOR_CACHE_LOCK:
        _ACTOR_FLAGS_CACHE.clear()


def clear_domain_caches() -> None:
    """Clear all domain router in-memory caches (intended for tests)."""
    invalidate_actor_flags_cache()
    with _LOOKUPS_CACHE_LOCK:
        _LOOKUPS_CACHE.clear()


def get_cached_production_lookups(sb: Any) -> dict[str, list[dict[str, Any]]]:
    """Load the 5 static lookup tables in parallel with a 5-min TTL cache (bypassed on FakeSupabase)."""
    use_cache = not hasattr(sb, "store")
    sb_key = id(sb)
    now = time.time()
    if use_cache:
        with _LOOKUPS_CACHE_LOCK:
            cached = _LOOKUPS_CACHE.get(sb_key)
            if cached and now < cached[0]:
                return cached[1]

    lookups = run_parallel(
        {
            "pipeline_stages": lambda: (
                sb.table("project_pipeline_stages").select("*").order("sort_order").execute().data or []
            ),
            "material_stages": lambda: (
                sb.table("material_track_stages").select("*").order("sort_order").execute().data or []
            ),
            "payment_stages": lambda: (
                sb.table("payment_track_stages").select("*").order("sort_order").execute().data or []
            ),
            "item_stages": lambda: (
                sb.table("workshop_stages").select("*").order("sort_order").execute().data or []
            ),
            "material_categories": lambda: (
                sb.table("material_categories").select("*").order("sort_order").execute().data or []
            ),
        }
    )
    if use_cache:
        with _LOOKUPS_CACHE_LOCK:
            _LOOKUPS_CACHE[sb_key] = (time.time() + _LOOKUPS_TTL_SEC, lookups)
    return lookups


def _resolve_actor_flags(
    sb: Any, user: CurrentUser
) -> tuple[str | None, str, bool, bool, bool]:
    """Map authenticated CurrentUser to (people.id, full_name, can_prod, can_munim, can_attendance)."""
    use_cache = not hasattr(sb, "store")
    cache_key = (id(sb), user.auth_type, user.identifier.strip().lower())
    now = time.time()
    if use_cache:
        with _ACTOR_CACHE_LOCK:
            cached = _ACTOR_FLAGS_CACHE.get(cache_key)
            if cached and now < cached[0]:
                return cached[1]

    select_cols = "id,full_name,can_login_prod,can_login_munim,can_login_attendance"
    rows: list[dict[str, Any]] = []
    if user.auth_type == "telegram" and user.identifier.isdigit():
        rows = (
            sb.table("people")
            .select(select_cols)
            .eq("telegram_user_id", int(user.identifier))
            .eq("is_active", True)
            .limit(1)
            .execute()
            .data
            or []
        )
    else:
        rows = (
            sb.table("people")
            .select(select_cols)
            .ilike("email", user.identifier)
            .eq("is_active", True)
            .limit(1)
            .execute()
            .data
            or []
        )
    if rows:
        row = rows[0]
        can_munim = row.get("can_login_munim") is not False
        can_prod = (row.get("can_login_prod") is not False) or can_munim
        can_attendance = bool(row.get("can_login_attendance") is True or can_munim)
        result: tuple[str | None, str, bool, bool, bool] = (
            str(row["id"]),
            str(row["full_name"]),
            can_prod,
            can_munim,
            can_attendance,
        )
    else:
        result = (None, user.display_name, False, False, False)

    if use_cache:
        with _ACTOR_CACHE_LOCK:
            _ACTOR_FLAGS_CACHE[cache_key] = (time.time() + _ACTOR_FLAGS_TTL_SEC, result)
    return result


def _resolve_actor_access(sb: Any, user: CurrentUser) -> tuple[str | None, str, bool]:
    """Map authenticated CurrentUser to (people.id, full_name, can_login_munim)."""
    actor_id, actor_name, _, can_munim, _ = _resolve_actor_flags(sb, user)
    return actor_id, actor_name, can_munim


def _filter_needs_info_rows(
    rows: list[dict[str, Any]], *, can_munim: bool
) -> list[dict[str, Any]]:
    """Hide Munim finance clarifications/errors from Production-only operators."""
    if can_munim:
        return rows
    return [r for r in rows if r.get("domain_scope") != "munim"]


def _enforce_goal_munim_rbac(
    sb: Any, user: CurrentUser, goal_id: str
) -> tuple[str | None, str, bool]:
    """Block attendance-only clerks completely and Production-only operators from Munim finance goals."""
    actor_id, actor_name, can_munim = _require_prod_access(sb, user)
    if not can_munim:
        rows = (
            sb.table("agent_goals")
            .select("domain_scope")
            .eq("id", goal_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if rows and rows[0].get("domain_scope") == "munim":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Munim finance access required for this goal.",
            )
    return actor_id, actor_name, can_munim


def _resolve_actor_person(sb: Any, user: CurrentUser) -> tuple[str | None, str]:
    """Map authenticated CurrentUser (email or telegram_user_id) to canonical people.id."""
    actor_id, actor_name, _ = _resolve_actor_access(sb, user)
    return actor_id, actor_name


def _require_prod_access(sb: Any, user: CurrentUser) -> tuple[str | None, str, bool]:
    """Reject attendance-only clerks or operators with Production access disabled."""
    actor_id, actor_name, can_prod, can_munim, _ = _resolve_actor_flags(sb, user)
    if not can_prod and not can_munim:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Production portal access is disabled for your account.",
        )
    return actor_id, actor_name, can_munim


def _require_attendance_access(sb: Any, user: CurrentUser) -> tuple[str | None, str, bool]:
    """Allow attendance clerks (can_login_attendance=True) or Munim/Owner accounts."""
    actor_id, actor_name, _, can_munim, can_attendance = _resolve_actor_flags(sb, user)
    if not can_attendance and not can_munim:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Attendance portal access is disabled for your account.",
        )
    return actor_id, actor_name, can_munim


def _require_munim_access(sb: Any, user: CurrentUser) -> tuple[str | None, str]:
    """Reject operators whose people.can_login_munim flag is explicitly False."""
    actor_id, actor_name, can_munim = _resolve_actor_access(sb, user)
    if not can_munim:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Munim finance portal access is disabled for your account.",
        )
    return actor_id, actor_name


def _validate_goal_id_or_400(sb: Any, goal_id: str) -> str:
    if hasattr(sb, "store"):
        return goal_id
    try:
        return str(uuid.UUID(str(goal_id).strip()))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid goal ID.") from exc


# ---------------------------------------------------------------------------
# Request Payloads
# ---------------------------------------------------------------------------
class OrderCreateRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    area_landmark: str = Field(min_length=1, max_length=120)
    rough_scope: str = Field(min_length=1, max_length=500)
    phone: str | None = None
    quoted_total: float = 0.0
    promised_delivery_date: str | None = None
    existing_customer_id: str | None = None


class OrderPatchRequest(BaseModel):
    customer_name: str | None = None
    site_area_landmark: str | None = None
    rough_scope: str | None = None
    phone: str | None = None
    quoted_total: float | None = None
    paid_cache_inr: float | None = None
    promised_delivery_date: str | None = None
    boq_scope_changed: bool | None = None
    boq_scope_note: str | None = None
    payment_stage: str | None = None


class PipelineMoveRequest(BaseModel):
    to_stage: str
    estimator_ids: list[str] | None = None
    sizing_mistri_id: str | None = None
    boq_scope_changed: bool | None = None
    boq_scope_note: str | None = None
    note: str | None = None


class MaterialMoveRequest(BaseModel):
    to_stage: str
    material_owner_id: str | None = None
    note: str | None = None


class FlatItemUpsertRequest(BaseModel):
    item_name: str | None = None
    to_stage: str = "in_shop"
    production_mistri_id: str | None = None
    assembly_mistri_id: str | None = None
    qc_passed_by_id: str | None = None
    dimensions: str | None = None
    specs_notes: str | None = None
    quantity: float | None = Field(default=None, gt=0)
    unit_price_inr: float | None = Field(default=None, ge=0)
    clear_unit_price: bool = False


class UndoEventsRequest(BaseModel):
    event_ids: list[str]


class ItemMaterialCreateRequest(BaseModel):
    material_name: str = Field(min_length=1, max_length=200)
    quantity: float = Field(default=1.0, gt=0)
    unit: str = Field(default="pcs", max_length=40)
    category: str | None = None
    status: str = "needed"
    notes: str | None = None


class ItemMaterialPatchRequest(BaseModel):
    material_name: str | None = None
    quantity: float | None = Field(default=None, gt=0)
    unit: str | None = None
    category: str | None = None
    status: str | None = None
    notes: str | None = None


class BulkMaterialStatusRequest(BaseModel):
    material_ids: list[str] = Field(min_length=1)
    status: str


class PersonCreateRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    hindi_name: str | None = None
    person_type: str = "salaried_karigar"
    role_tags: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    payout_aliases: list[str] = Field(default_factory=list)
    email: str | None = None
    telegram_user_id: int | None = None
    phone: str | None = None
    monthly_salary_inr: float | None = Field(default=None, ge=0)
    can_login_prod: bool | None = None
    can_login_munim: bool | None = None
    can_login_attendance: bool | None = None
    track_attendance: bool | None = None
    is_default_purchase: bool = False
    is_default_qc: bool = False


class PersonPatchRequest(BaseModel):
    full_name: str | None = None
    hindi_name: str | None = None
    person_type: str | None = None
    role_tags: list[str] | None = None
    aliases: list[str] | None = None
    payout_aliases: list[str] | None = None
    email: str | None = None
    phone: str | None = None
    monthly_salary_inr: float | None = Field(default=None, ge=0)
    can_login_prod: bool | None = None
    can_login_munim: bool | None = None
    can_login_attendance: bool | None = None
    track_attendance: bool | None = None
    is_active: bool | None = None


class VendorCreateRequest(BaseModel):
    canonical_name: str = Field(min_length=1, max_length=140)
    vendor_kind: str = "supplier"
    specialty: str | None = None
    phone: str | None = None
    gstin: str | None = None
    aliases: list[str] = Field(default_factory=list)
    notes: str | None = None
    tracks_inventory: bool = False
    default_bill_split_pct: int = Field(default=100, ge=1, le=100)


class VendorPatchRequest(BaseModel):
    canonical_name: str | None = None
    vendor_kind: str | None = None
    specialty: str | None = None
    phone: str | None = None
    gstin: str | None = None
    aliases: list[str] | None = None
    notes: str | None = None
    tracks_inventory: bool | None = None
    default_bill_split_pct: int | None = Field(default=None, ge=1, le=100)
    is_active: bool | None = None


class CustomerCreateRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=140)
    area_landmark: str | None = None
    phone: str | None = None
    aliases: list[str] = Field(default_factory=list)
    notes: str | None = None


class CustomerPatchRequest(BaseModel):
    full_name: str | None = None
    area_landmark: str | None = None
    phone: str | None = None
    aliases: list[str] | None = None
    notes: str | None = None
    is_active: bool | None = None


class GoalChoiceRequest(BaseModel):
    slot_patch: dict[str, Any] = Field(default_factory=dict)


class GoalEditRequest(BaseModel):
    slot_patch: dict[str, Any] = Field(default_factory=dict)
    correction_note: str | None = None


class GoalReplyRequest(BaseModel):
    text: str = Field(min_length=1)
