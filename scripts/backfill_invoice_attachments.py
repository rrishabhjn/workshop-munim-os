"""Idempotent backfill script to repair & link vendor invoice/receipt GCS paths.

Usage:
  backend/.venv/bin/python scripts/backfill_invoice_attachments.py --dry-run
  backend/.venv/bin/python scripts/backfill_invoice_attachments.py --apply
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import pathlib
import re
import sys
from typing import Any

from google.cloud import storage

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config import get_settings  # noqa: E402
from app.db import get_supabase_admin  # noqa: E402
from app.services import media_links  # noqa: E402

# Specific production goals whose follow-up payment photo or twin pakka invoice
# was dropped prior to the turn.py merge fix or re-entry supersession.
GOAL_PATH_REPAIRS: dict[str, list[str]] = {
    # Dharmendra Didel (Expense 3564379000000308001): add follow-up payment receipt photo
    "03457811-98fa-4349-b596-e885319371dd": ["projects/inbox/1796376337_0.webp"],
    # Tempo bhada - Samiksha Ji (Expense 3564379000000240002): attach PhonePe screenshot from discarded twin
    "c6f15d1f-e174-4e71-8f72-7a9958b8d8eb": ["projects/inbox/1796016412_0.webp"],
    # Shri Nimbark Sales (Bill 3564379000000246003): merge pakka GST bill SNS1239 alongside kachi slip
    "1b2448d4-c026-4066-8640-83b79faee6ff": ["supplier_bills/1795861888_0.webp"],
}

_FALLBACK_INVOICE_PATHS: dict[str, list[str]] = {
    "656": ["supplier_bills/1795681980_0.webp"],
    "GST26277285": ["supplier_bills/1795689847_0.webp"],
}


def _norm_invoice_no(raw: Any) -> str:
    return re.sub(r"[^A-Z0-9]+", "", str(raw or "").strip().upper())


def _fetch_all_table_rows(sb: Any, table: str, select: str, *, page_size: int = 1000) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    start = 0
    while True:
        chunk = (
            sb.table(table)
            .select(select)
            .range(start, start + page_size - 1)
            .execute()
            .data
            or []
        )
        rows.extend(chunk)
        if len(chunk) < page_size:
            break
        start += page_size
    return rows


def _list_existing_gcs_blobs(bucket_name: str, project_id: str | None) -> set[str]:
    client = storage.Client(project=project_id or None)
    return {blob.name for blob in client.list_blobs(bucket_name)}


def _build_undone_invoice_fallback_map(goal_rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    candidates: dict[str, set[tuple[str, ...]]] = defaultdict(set)
    for g in goal_rows:
        if g.get("goal_type") not in ("supplier_bill", "inventory_load"):
            continue
        if g.get("status") not in ("undone", "discarded", "superseded"):
            continue
        slots = g.get("collected_slots") or {}
        paths = media_links.normalize_gcs_paths(slots.get("uploaded_gcs_paths"))
        inv_key = _norm_invoice_no(slots.get("invoice_no") or slots.get("bill_number"))
        if paths and inv_key:
            candidates[inv_key].add(tuple(paths))
    resolved: dict[str, list[str]] = {
        k: list(next(iter(v))) for k, v in candidates.items() if len(v) == 1
    }
    for k, v in _FALLBACK_INVOICE_PATHS.items():
        resolved.setdefault(k, list(v))
    return resolved


def run_backfill(*, apply: bool) -> int:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_secret_key:
        print("ERROR: Supabase credentials are missing in environment.", file=sys.stderr)
        return 1
    if not settings.gcs_storage_bucket:
        print("ERROR: GCS_STORAGE_BUCKET is unset.", file=sys.stderr)
        return 1

    sb = get_supabase_admin()
    existing_blobs = _list_existing_gcs_blobs(settings.gcs_storage_bucket, settings.gcp_project_id)
    print(f"GCS bucket '{settings.gcs_storage_bucket}': {len(existing_blobs)} blobs indexed.")

    all_goals = _fetch_all_table_rows(
        sb, "agent_goals", "id,goal_type,status,summary_title,collected_slots,steps,created_at"
    )
    goals_by_id = {str(g.get("id")): g for g in all_goals if g.get("id")}

    # 1) Plan and validate goal attachment repairs
    goal_updates: list[tuple[str, str, dict[str, Any], list[str], list[str]]] = []
    for gid, add_paths in GOAL_PATH_REPAIRS.items():
        g = goals_by_id.get(gid)
        if not g:
            print(f"WARN: target goal {gid} not found in agent_goals; skipping.")
            continue
        for p in add_paths:
            if p not in existing_blobs:
                print(f"ERROR: Missing GCS blob '{p}' for goal {gid}. Aborting.", file=sys.stderr)
                return 2
        slots = dict(g.get("collected_slots") or {})
        before_paths = media_links.normalize_gcs_paths(slots.get("uploaded_gcs_paths"))
        after_paths = media_links.normalize_gcs_paths([*before_paths, *add_paths])
        if after_paths == before_paths:
            continue
        slots["uploaded_gcs_paths"] = after_paths
        # Keep in-memory goal row synchronized so dry-run movement resolution sees repaired paths.
        g["collected_slots"] = slots
        goal_updates.append((gid, str(g.get("summary_title") or gid), slots, before_paths, after_paths))

    # Build goal index using completed/undone goals (with repaired slots simulated in-memory for dry-run)
    index_goals = [g for g in all_goals if g.get("status") in ("completed", "undone")]
    goal_idx = media_links.build_goal_attachment_index(index_goals)
    inv_fallback_map = _build_undone_invoice_fallback_map(all_goals)

    # 2) Plan and validate inventory_movements metadata backfill
    movements = _fetch_all_table_rows(
        sb,
        "inventory_movements",
        "id,batch_id,movement_type,invoice_no,material_label,zoho_txn_type,zoho_txn_id,zoho_reference_number,is_undone,metadata,created_at",
    )
    movement_updates: list[tuple[str, str, dict[str, Any], list[str], list[str], str | None]] = []
    for mv in movements:
        if mv.get("is_undone"):
            continue
        if mv.get("movement_type") not in ("stock_load", "direct_order_receipt"):
            continue

        mid = str(mv["id"])
        meta = dict(mv.get("metadata") or {})
        before_paths = media_links.normalize_gcs_paths(meta.get("uploaded_gcs_paths"))

        resolved = media_links.resolve_attachments_for_movement(goal_idx, mv)
        if not resolved:
            inv_key = _norm_invoice_no(mv.get("invoice_no"))
            if inv_key:
                resolved = list(inv_fallback_map.get(inv_key) or [])

        after_paths = media_links.normalize_gcs_paths([*before_paths, *resolved])
        for p in after_paths:
            if p not in existing_blobs:
                print(f"ERROR: Missing GCS blob '{p}' for movement {mid}. Aborting.", file=sys.stderr)
                return 2

        new_source_ref: str | None = None
        zref = str(mv.get("zoho_reference_number") or "").strip()
        if not meta.get("source_ref") and zref.upper().startswith("MUNIM-"):
            new_source_ref = zref

        paths_changed = after_paths != before_paths
        ref_changed = new_source_ref is not None
        if not paths_changed and not ref_changed:
            continue

        new_meta = dict(meta)
        if paths_changed:
            new_meta["uploaded_gcs_paths"] = after_paths
        if ref_changed and new_source_ref:
            new_meta["source_ref"] = new_source_ref

        label = f"{mv.get('movement_type')} | inv={mv.get('invoice_no') or '-'} | {mv.get('material_label') or mid}"
        movement_updates.append((mid, label, new_meta, before_paths, after_paths, new_source_ref))

    mode = "APPLY" if apply else "DRY-RUN"
    print(f"\n[{mode}] Planned agent_goals updates: {len(goal_updates)}")
    for gid, title, _slots, before_p, after_p in goal_updates:
        print(f"  - goal {gid} ({title}): {before_p} -> {after_p}")

    print(f"\n[{mode}] Planned inventory_movements updates: {len(movement_updates)}")
    for mid, label, _meta, before_p, after_p, sref in movement_updates:
        extra = f", source_ref={sref}" if sref else ""
        print(f"  - mv {mid} [{label}]: {before_p} -> {after_p}{extra}")

    if apply:
        for gid, _title, new_slots, _b, _a in goal_updates:
            sb.table("agent_goals").update({"collected_slots": new_slots}).eq("id", gid).execute()
        for mid, _label, new_meta, _b, _a, _sr in movement_updates:
            sb.table("inventory_movements").update({"metadata": new_meta}).eq("id", mid).execute()
        print(
            f"\nApplied {len(goal_updates)} agent_goals update(s) and "
            f"{len(movement_updates)} inventory_movements update(s)."
        )
    else:
        print("\nDry-run complete (no DB writes performed). Re-run with --apply to commit updates.")

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill and repair vendor invoice GCS attachment links.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--dry-run", action="store_true", help="Preview changes without modifying Supabase (default).")
    group.add_argument("--apply", action="store_true", help="Write verified attachment updates to Supabase.")
    args = parser.parse_args(argv)
    return run_backfill(apply=bool(args.apply))


if __name__ == "__main__":
    raise SystemExit(main())
