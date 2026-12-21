"""Munim-Only REST Endpoints for Per-Site P&L & Expense Attribution (Vendor Pools + Splits)."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth import CurrentUser, get_current_user
from .common import _pkg, _require_munim_access

router = APIRouter()


class SiteExpenseLineInput(BaseModel):
    project_id: str = Field(min_length=1)
    amount_inr: float = Field(gt=0)
    cost_bucket: Literal["materials", "subcontractor", "transport", "site_other"] | None = None
    notes: str | None = None


class SiteExpenseAllocateRequest(BaseModel):
    mode: Literal["vendor_pool", "single_expense"]
    vendor_key: str | None = None
    vendor_id: str | None = None
    party_name: str = ""
    zoho_source_type: str | None = None
    zoho_source_id: str | None = None
    source_account_name: str | None = None
    default_cost_bucket: Literal["materials", "subcontractor", "transport", "site_other"] = "subcontractor"
    allocation_date: str | None = None
    lines: list[SiteExpenseLineInput] = Field(default_factory=list)
    overhead_amount_inr: float = Field(default=0.0, ge=0)
    notes: str = ""
    idempotency_key: str | None = None


class SiteExpenseDismissRequest(BaseModel):
    mode: Literal["vendor_pool", "single_expense"] = "single_expense"
    vendor_key: str | None = None
    vendor_id: str | None = None
    party_name: str = ""
    zoho_source_type: str | None = None
    zoho_source_id: str | None = None
    amount_inr: float = Field(gt=0)
    allocation_date: str | None = None
    notes: str = ""
    idempotency_key: str | None = None


@router.get("/munim/site-pnl")
async def get_munim_site_pnl(
    status: str = Query(default="all"),
    force: bool = Query(default=False),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Return Munim-only 5-bucket Per-Site P&L summary + FY unassigned & overhead KPIs."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    await asyncio.to_thread(_require_munim_access, sb, user)
    pnl_data, assign_state = await asyncio.gather(
        asyncio.to_thread(pkg.step_executors.compute_site_pnl_overview, sb, status_filter=status),
        pkg.step_executors.compute_assign_expenses_state(sb, force_refresh=force),
    )
    return {
        "summary": {
            **pnl_data["summary"],
            "unassigned_total_inr": assign_state["unassigned_total_inr"],
            "unallocated_overhead_fy_inr": assign_state["unallocated_overhead_fy_inr"],
            "fy_start": assign_state["fy_start"],
        },
        "sites": pnl_data["sites"],
        "assign_summary": {
            "unassigned_total_inr": assign_state["unassigned_total_inr"],
            "unallocated_overhead_fy_inr": assign_state["unallocated_overhead_fy_inr"],
            "running_vendor_count": sum(
                1 for v in assign_state["running_vendors"] if float(v.get("unallocated_inr") or 0) > 0.01
            ),
            "other_unassigned_count": len(assign_state["other_unassigned"]),
        },
        "orders": assign_state["orders"],
    }


@router.get("/munim/site-pnl/orders/{project_id}")
async def get_munim_order_pnl(
    project_id: str,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Return Munim-only 5-bucket P&L + itemized cost lines for a single customer order."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    await asyncio.to_thread(_require_munim_access, sb, user)
    pnl_data = await asyncio.to_thread(
        pkg.step_executors.compute_site_pnl_overview, sb, status_filter="all", project_id=project_id
    )
    sites = pnl_data.get("sites") or []
    if not sites:
        raise HTTPException(status_code=404, detail="Customer order not found.")
    return sites[0]


@router.get("/munim/site-expenses/assign-queue")
async def get_munim_assign_expenses_queue(
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    force: bool = Query(default=False),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Return Running Vendor pools, unnamed unassigned expenses, and recent assignments (FY default)."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    await asyncio.to_thread(_require_munim_access, sb, user)
    return await pkg.step_executors.compute_assign_expenses_state(
        sb, date_from=date_from, date_to=date_to, force_refresh=force
    )


@router.post("/munim/site-expenses/allocate")
async def allocate_munim_site_expenses(
    body: SiteExpenseAllocateRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Assign a Running Vendor Pool or one-off expense to customer site(s) (+ optional overhead)."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _ = await asyncio.to_thread(_require_munim_access, sb, user)
    res = await pkg.step_executors.execute_site_expense_allocation_batch(
        sb,
        mode=body.mode,
        vendor_key=body.vendor_key,
        vendor_id=body.vendor_id,
        party_name=body.party_name,
        zoho_source_type=body.zoho_source_type,
        zoho_source_id=body.zoho_source_id,
        source_account_name=body.source_account_name,
        default_cost_bucket=body.default_cost_bucket,
        allocation_date=body.allocation_date,
        lines=[ln.model_dump() for ln in body.lines],
        overhead_amount_inr=body.overhead_amount_inr,
        notes=body.notes,
        idempotency_key=body.idempotency_key,
        actor_person_id=actor_id,
        source_channel="web",
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=str(res.get("error") or "Allocation failed."))
    return res


@router.post("/munim/site-expenses/dismiss-overhead")
async def dismiss_munim_expense_overhead(
    body: SiteExpenseDismissRequest,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Mark an unassigned expense or pool remainder as Workshop Overhead (zero Zoho API calls)."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _ = await asyncio.to_thread(_require_munim_access, sb, user)
    res = await pkg.step_executors.dismiss_expense_as_overhead(
        sb,
        mode=body.mode,
        vendor_key=body.vendor_key,
        vendor_id=body.vendor_id,
        party_name=body.party_name,
        zoho_source_type=body.zoho_source_type,
        zoho_source_id=body.zoho_source_id,
        amount_inr=body.amount_inr,
        allocation_date=body.allocation_date,
        notes=body.notes,
        idempotency_key=body.idempotency_key,
        actor_person_id=actor_id,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=str(res.get("error") or "Overhead dismissal failed."))
    return res


@router.post("/munim/site-expenses/{batch_id}/void")
async def void_munim_site_expense_batch(
    batch_id: str,
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Void a retroactive expense allocation batch (deletes Zoho Journal & returns ₹ to pool)."""
    pkg = _pkg()
    sb = pkg.get_supabase_admin()
    actor_id, _ = await asyncio.to_thread(_require_munim_access, sb, user)
    res = await pkg.step_executors.void_site_expense_allocation(
        sb, batch_id_or_id=batch_id, actor_person_id=actor_id
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=str(res.get("error") or "Void failed."))
    return res
