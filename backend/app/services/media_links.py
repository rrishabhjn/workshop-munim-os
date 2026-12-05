"""Goal-to-record attachment resolution, path validation, and GCS inbox naming helpers."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any
import uuid

logger = logging.getLogger(__name__)

ATTACHMENT_GOAL_TYPES: tuple[str, ...] = (
    "financial_txn",
    "float_transfer",
    "supplier_bill",
    "inventory_load",
    "salary_advance",
)

_MUNIM_REF_HEX_RE = re.compile(r"^MUNIM-([0-9A-Fa-f]{16})-S\d+(?:-L\d+)?$")

_ZOHO_TYPE_ALIASES: dict[str, str] = {
    "bill_open": "bill",
    "bills": "bill",
    "invoices": "invoice",
    "sales_deposit": "customer_receipt",
    "customer_payment": "customer_receipt",
    "customerpayments": "customer_receipt",
    "transfer_fund": "float_transfer",
    "expenses": "expense",
    "vendorpayments": "vendor_payment",
    "journals": "journal",
}


def _normalize_zoho_type(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    return _ZOHO_TYPE_ALIASES.get(s, s)


def build_inbox_gcs_path(
    folder: str, ext: str, idx: int, now_ts: int | None = None
) -> str:
    """Build a collision-free GCS object path for incoming Telegram/Command-Bar media."""
    ts = int(now_ts if now_ts is not None else datetime.now(timezone.utc).timestamp())
    tok = uuid.uuid4().hex[:6]
    clean_folder = folder.strip("/")
    clean_ext = ext.lstrip(".")
    return f"{clean_folder}/{ts}_{tok}_{idx}.{clean_ext}"


def normalize_gcs_paths(raw: Any) -> list[str]:
    """Normalize a string or sequence of GCS paths into a deduplicated ordered list."""
    if not raw:
        return []
    items = [raw] if isinstance(raw, str) else list(raw) if isinstance(raw, (list, tuple, set)) else []
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        s = str(item or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def extract_goal_hex16_from_ref(ref: str | None) -> str | None:
    """Extract the 16-char uppercase goal ID hex prefix from a `MUNIM-...` reference."""
    if not ref:
        return None
    m = _MUNIM_REF_HEX_RE.match(str(ref).strip())
    return m.group(1).upper() if m else None


def build_goal_attachment_index(goal_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Build lookup maps from Zoho IDs, reference numbers, and batch IDs to uploaded GCS paths."""
    raw_paths_by_gid: dict[str, list[str]] = {}
    amends_parent: dict[str, str] = {}

    for g in goal_rows or []:
        gid = str(g.get("id") or "").strip()
        if not gid:
            continue
        slots = g.get("collected_slots") or {}
        raw_paths_by_gid[gid] = normalize_gcs_paths(slots.get("uploaded_gcs_paths"))
        parent = str(slots.get("amends_goal_id") or slots.get("prior_goal_id") or "").strip()
        if not parent:
            for st in g.get("steps") or []:
                res = st.get("result") or {}
                if isinstance(res, dict) and res.get("voided_goal_id"):
                    parent = str(res["voided_goal_id"]).strip()
                    break
        if parent and parent != gid:
            amends_parent[gid] = parent

    resolved_cache: dict[str, list[str]] = {}

    def _resolve_goal_paths(gid: str) -> list[str]:
        if gid in resolved_cache:
            return resolved_cache[gid]
        cur = gid
        seen: set[str] = set()
        found: list[str] = []
        for _ in range(6):
            if not cur or cur in seen:
                break
            seen.add(cur)
            paths = raw_paths_by_gid.get(cur) or []
            if paths:
                found = paths
                break
            cur = amends_parent.get(cur, "")
        resolved_cache[gid] = found
        return found

    by_goal_id: dict[str, list[str]] = {}
    by_hex16: dict[str, list[str]] = {}
    by_zoho_id: dict[tuple[str, str], list[str]] = {}
    by_zoho_id_any: dict[str, list[str]] = {}
    by_ref: dict[str, list[str]] = {}
    by_batch_id: dict[str, list[str]] = {}

    # Completed/active goals take precedence over undone goals on shared keys.
    ordered_goals = sorted(
        goal_rows or [],
        key=lambda g: 1 if g.get("status") == "undone" else 0,
    )

    for g in ordered_goals:
        gid = str(g.get("id") or "").strip()
        if not gid:
            continue
        paths = _resolve_goal_paths(gid)
        if not paths:
            continue

        by_goal_id[gid] = paths
        hex16 = gid.replace("-", "")[:16].upper()
        if hex16:
            by_hex16.setdefault(hex16, paths)

        for step in g.get("steps") or []:
            res = step.get("result") or {}
            if not isinstance(res, dict):
                continue

            zid = str(res.get("zoho_id") or "").strip()
            if zid:
                ztype = _normalize_zoho_type(res.get("zoho_type") or step.get("operation"))
                if ztype:
                    by_zoho_id.setdefault((ztype, zid), paths)
                by_zoho_id_any.setdefault(zid, paths)

            ref = str(res.get("reference_number") or "").strip().upper()
            if ref:
                by_ref.setdefault(ref, paths)

            bid = str(res.get("batch_id") or "").strip()
            if bid:
                by_batch_id.setdefault(bid, paths)

            movs = res.get("movements") or ([res["movement"]] if res.get("movement") else [])
            for mv in movs:
                if not isinstance(mv, dict):
                    continue
                m_bid = str(mv.get("batch_id") or "").strip()
                if m_bid:
                    by_batch_id.setdefault(m_bid, paths)
                m_ref = str(mv.get("zoho_reference_number") or "").strip().upper()
                if m_ref:
                    by_ref.setdefault(m_ref, paths)

    return {
        "by_goal_id": by_goal_id,
        "by_hex16": by_hex16,
        "by_zoho_id": by_zoho_id,
        "by_zoho_id_any": by_zoho_id_any,
        "by_ref": by_ref,
        "by_batch_id": by_batch_id,
    }


def merge_movement_attachments_into_index(
    index: dict[str, Any], movement_rows: list[dict[str, Any]]
) -> dict[str, Any]:
    """Merge uploaded attachment paths from active `inventory_movements` rows into an index."""
    if not index:
        index = build_goal_attachment_index([])
    by_hex16 = index.setdefault("by_hex16", {})
    by_zoho_id = index.setdefault("by_zoho_id", {})
    by_zoho_id_any = index.setdefault("by_zoho_id_any", {})
    by_ref = index.setdefault("by_ref", {})
    by_batch_id = index.setdefault("by_batch_id", {})

    for mv in movement_rows or []:
        if not isinstance(mv, dict) or mv.get("is_undone"):
            continue
        meta = mv.get("metadata") or {}
        if not isinstance(meta, dict):
            meta = {}
        paths = normalize_gcs_paths(meta.get("uploaded_gcs_paths"))
        if not paths:
            continue

        bid = str(mv.get("batch_id") or "").strip()
        if bid:
            by_batch_id.setdefault(bid, paths)

        zid = str(mv.get("zoho_txn_id") or "").strip()
        if zid:
            ztype = _normalize_zoho_type(mv.get("zoho_txn_type"))
            if ztype:
                by_zoho_id.setdefault((ztype, zid), paths)
            by_zoho_id_any.setdefault(zid, paths)

        for raw_ref in (mv.get("zoho_reference_number"), meta.get("source_ref")):
            ref_up = str(raw_ref or "").strip().upper()
            if ref_up:
                by_ref.setdefault(ref_up, paths)
                hex16 = extract_goal_hex16_from_ref(ref_up)
                if hex16:
                    by_hex16.setdefault(hex16, paths)

    return index


def load_goal_attachment_index(
    sb: Any,
    *,
    goal_types: tuple[str, ...] = ATTACHMENT_GOAL_TYPES,
    limit: int = 1000,
    include_movements: bool = True,
) -> dict[str, Any]:
    """Fetch bounded completed/undone goals (and active movements) and index attachments."""
    if sb is None:
        return build_goal_attachment_index([])
    try:
        rows = (
            sb.table("agent_goals")
            .select("id,goal_type,status,collected_slots,steps,created_at")
            .in_("status", ["completed", "undone"])
            .in_("goal_type", list(goal_types))
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
            .data
            or []
        )
    except Exception as exc:
        logger.warning("Goal attachment index read skipped: %s", exc)
        return build_goal_attachment_index([])
    idx = build_goal_attachment_index(rows)
    if include_movements:
        try:
            mv_rows = (
                sb.table("inventory_movements")
                .select(
                    "batch_id,zoho_txn_type,zoho_txn_id,zoho_reference_number,is_undone,metadata,created_at"
                )
                .neq("is_undone", True)
                .order("created_at", desc=True)
                .limit(limit)
                .execute()
                .data
                or []
            )
            merge_movement_attachments_into_index(idx, mv_rows)
        except Exception as exc:
            logger.warning("Movement attachment index read skipped: %s", exc)
    return idx


def resolve_attachments_for_zoho_doc(
    index: dict[str, Any] | None,
    *,
    zoho_id: str | None = None,
    zoho_type: str | None = None,
    reference_number: str | None = None,
) -> list[str]:
    """Resolve GCS attachment paths for a Zoho bill, expense, payment, or journal."""
    if not index:
        return []
    zid = str(zoho_id or "").strip()
    norm_type = _normalize_zoho_type(zoho_type)
    if zid:
        if norm_type:
            hit = index.get("by_zoho_id", {}).get((norm_type, zid))
            if hit:
                return list(hit)
        hit = index.get("by_zoho_id_any", {}).get(zid)
        if hit:
            return list(hit)

    ref_up = str(reference_number or "").strip().upper()
    if ref_up:
        hit = index.get("by_ref", {}).get(ref_up)
        if hit:
            return list(hit)
        hex16 = extract_goal_hex16_from_ref(ref_up)
        if hex16:
            hit = index.get("by_hex16", {}).get(hex16)
            if hit:
                return list(hit)

    return []


def resolve_attachments_for_movement(
    index: dict[str, Any] | None, mv: dict[str, Any]
) -> list[str]:
    """Resolve GCS attachment paths for an inventory_movements row (direct metadata or goal index)."""
    meta = mv.get("metadata") or {}
    direct = normalize_gcs_paths(meta.get("uploaded_gcs_paths"))
    if direct:
        return direct
    if not index:
        return []

    bid = str(mv.get("batch_id") or "").strip()
    if bid:
        hit = index.get("by_batch_id", {}).get(bid)
        if hit:
            return list(hit)

    hit = resolve_attachments_for_zoho_doc(
        index,
        zoho_id=mv.get("zoho_txn_id"),
        zoho_type=mv.get("zoho_txn_type"),
        reference_number=mv.get("zoho_reference_number"),
    )
    if hit:
        return hit

    source_ref = str(meta.get("source_ref") or "").strip()
    if source_ref:
        return resolve_attachments_for_zoho_doc(index, reference_number=source_ref)

    return []


def attach_paths_to_movement_meta(
    meta: dict[str, Any],
    uploaded_gcs_paths: list[str] | None,
    source_ref: str | None = None,
) -> dict[str, Any]:
    """Persist `source_ref` and `uploaded_gcs_paths` onto an inventory movement metadata dict."""
    if source_ref and not meta.get("source_ref"):
        meta["source_ref"] = source_ref
    clean_paths = normalize_gcs_paths(uploaded_gcs_paths)
    if clean_paths:
        meta["uploaded_gcs_paths"] = clean_paths
    return meta


def infer_media_content_type(path: str, data: bytes | None = None) -> str:
    """Detect media MIME type from magic bytes first, then GCS object extension."""
    if data:
        if data[:16].lstrip().startswith(b"%PDF-"):
            return "application/pdf"
        if data[:3] == b"\xff\xd8\xff":
            return "image/jpeg"
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return "image/png"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"

    low = (path or "").strip().lower()
    if low.endswith(".pdf"):
        return "application/pdf"
    if low.endswith(".webp"):
        return "image/webp"
    if low.endswith(".png"):
        return "image/png"
    if low.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    return "application/octet-stream"


def validate_media_object_path(path: str) -> str:
    """Validate and clean a GCS object path, rejecting traversal or absolute paths."""
    clean = (path or "").strip()
    if not clean or clean.startswith("/") or ".." in clean or "\\" in clean or "\x00" in clean:
        raise ValueError("Invalid object path.")
    return clean
