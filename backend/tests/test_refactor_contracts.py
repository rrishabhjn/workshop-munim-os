"""Architectural guardrail contracts for refactored backend packages and pruned Wave-0 code."""

from __future__ import annotations

import ast
from pathlib import Path
import re

from app.main import app
from app.routers import domains
from app.services import agent_core, gemini_router, step_executors, zoho

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_fastapi_route_inventory_and_wave0_removal():
    """Verify every active v1 endpoint exists and removed Wave-0 routes stay absent."""
    paths = set(app.openapi()["paths"].keys())

    expected_active = {
        "/health",
        "/api/me",
        "/api/public-config",
        "/api/archive",
        "/api/media/signed-url",
        "/api/media/content",
        "/api/attendance/month",
        "/api/attendance/upload",
        "/api/attendance/uploads/{upload_id}",
        "/api/attendance/uploads/{upload_id}/commit",
        "/api/attendance/cell",
        "/api/attendance/mark-today",
        "/api/attendance/workers",
        "/api/munim/site-labor",
        "/api/munim/site-labor/tag-days",
        "/api/munim/site-labor/post",
        "/api/munim/site-labor/{allocation_id}/void",
        "/api/munim/attendance-lock",
        "/api/production/overview",
        "/api/production/orders",
        "/api/production/orders/{project_id}",
        "/api/production/orders/{project_id}/pipeline",
        "/api/production/orders/{project_id}/material",
        "/api/production/orders/{project_id}/items",
        "/api/production/items/{item_id}",
        "/api/production/items/{item_id}/materials",
        "/api/production/orders/{project_id}/materials",
        "/api/production/materials/{material_id}",
        "/api/production/orders/{project_id}/materials/bulk-status",
        "/api/production/undo",
        "/api/production/orders/{project_id}/timeline",
        "/api/inventory/overview",
        "/api/inventory/items",
        "/api/inventory/items/{sku_id}",
        "/api/inventory/load",
        "/api/inventory/attribute",
        "/api/inventory/count-adjust",
        "/api/inventory/movements/{movement_id}/enter-rate",
        "/api/inventory/movements/{movement_id}/undo",
        "/api/munim/overview",
        "/api/munim/ledger",
        "/api/munim/sync-zoho",
        "/api/munim/people",
        "/api/munim/people/{person_id}",
        "/api/munim/vendors",
        "/api/munim/vendors/{vendor_id}",
        "/api/munim/customers",
        "/api/munim/customers/{customer_id}",
        "/api/agent/needs-info",
        "/api/agent/turn",
        "/api/agent/goals/{goal_id}/confirm",
        "/api/agent/goals/{goal_id}/choice",
        "/api/agent/goals/{goal_id}/undo",
        "/api/agent/goals/{goal_id}/park",
        "/api/agent/goals/{goal_id}/discard",
        "/api/agent/goals/{goal_id}/edit",
        "/api/agent/goals/{goal_id}/reply",
        "/telegram/webhook",
        "/tasks/telegram-worker",
        "/tasks/goal-retry",
        "/cron/morning-brief",
        "/cron/nightly-sync",
        "/cron/sweep-telegram-buffer",
    }
    missing = expected_active - paths
    assert not missing, f"Missing expected active routes: {sorted(missing)}"

    removed_wave0 = {
        "/api/cash-ledger",
        "/api/followups",
        "/api/entities",
        "/api/stages",
    }
    resurfaced = removed_wave0 & paths
    assert not resurfaced, f"Wave-0 routes should remain deleted: {sorted(resurfaced)}"


def test_facade_reexports_and_mock_patch_targets():
    """Verify subpackage facades preserve every public & `mock.patch`-targeted attribute."""
    # Batch OCR script contract
    for attr in ("extract_supplier_bill", "SupplierBillExtraction", "BillLineItem"):
        assert hasattr(gemini_router, attr), f"gemini_router missing {attr}"

    # Pruned dead Wave-0 symbols & deleted monolithic/JSX files stay gone
    assert not hasattr(zoho, "sync_cash_entry_to_zoho")
    deleted_paths = [
        REPO_ROOT / "backend" / "app" / "routers" / "dashboard.py",
        REPO_ROOT / "backend" / "app" / "routers" / "domains.py",
        REPO_ROOT / "backend" / "app" / "services" / "agent_core.py",
        REPO_ROOT / "backend" / "app" / "services" / "step_executors.py",
        REPO_ROOT / "backend" / "app" / "services" / "zoho.py",
        REPO_ROOT / "frontend" / "src" / "components" / "BackOffice.jsx",
        REPO_ROOT / "frontend" / "src" / "components" / "KanbanBoard.jsx",
        REPO_ROOT / "frontend" / "src" / "components" / "ProjectDetail.jsx",
        REPO_ROOT / "frontend" / "src" / "components" / "ProjectsBoard.jsx",
        REPO_ROOT / "frontend" / "src" / "components" / "PurchaseList.jsx",
    ]
    for p in deleted_paths:
        assert not p.exists(), f"Dead/legacy file still present on disk: {p}"

    # Patch & public contracts across facades
    for attr in (
        "get_settings",
        "_get_interactions_client",
        "_run_single_step",
        "confirm_and_execute_goal",
        "run_agent_turn",
        "apply_slot_patch_and_resume",
        "edit_open_goal_slots",
        "undo_completed_goal",
        "park_goal_for_clerk",
        "discard_goal",
        "AgentTurnEnvelope",
        "GoalIntentItem",
        "DisambiguationChoice",
        "ErrorRepairProposal",
        "_inline_json_schema",
        "_process_goal_intent_item",
        "_build_compact_grounding",
        "_build_system_instruction",
    ):
        assert hasattr(agent_core, attr), f"agent_core facade missing {attr}"

    for attr in (
        "get_settings",
        "_get_access_token",
        "_zoho_request",
        "_token_cache",
        "check_duplicate_bill",
        "search_zoho_contacts",
        "create_zoho_contact",
        "_upsert_entity_alias",
        "resolve_or_create_contact",
        "create_draft_bill",
        "sync_existing_zoho_contact",
        "ensure_project_zoho_bridge",
        "push_management_entry_to_zoho",
        "push_inventory_journal_to_zoho",
        "push_mixed_inventory_load_to_zoho",
        "build_fifo_vendor_bill_allocations",
        "sync_owner_pulse_snapshot",
        "sync_project_financial_caches",
    ):
        assert hasattr(zoho, attr), f"zoho facade missing {attr}"

    for attr in (
        "enrich_whos_doing_what_rows",
        "create_customer_and_lead",
        "update_order_metadata",
        "transition_project_pipeline",
        "transition_material_track",
        "upsert_or_transition_item",
        "add_item_materials_batch",
        "update_item_materials_rows",
        "delete_item_material_row",
        "undo_stage_events",
        "update_person_record",
        "update_vendor_record",
        "create_standalone_customer",
        "update_customer_record",
        "get_inventory_overview_data",
        "upsert_inventory_item",
        "execute_inventory_load",
        "execute_customer_stock_attribution",
        "execute_inventory_count_adjust",
        "complete_rate_pending_movement",
        "undo_inventory_movement",
    ):
        assert hasattr(step_executors, attr), f"step_executors facade missing {attr}"

    for attr in ("router", "get_supabase_admin", "agent_core", "step_executors", "storage", "zoho"):
        assert hasattr(domains, attr), f"domains facade missing {attr}"


def test_python_module_line_count_guardrails():
    """Keep refactored modules & test suites small (<900 lines; <950 ceiling repo-wide)."""
    strict_dirs = [
        REPO_ROOT / "backend" / "tests",
        REPO_ROOT / "backend" / "app" / "routers",
        REPO_ROOT / "backend" / "app" / "services" / "agent_core",
        REPO_ROOT / "backend" / "app" / "services" / "step_executors",
        REPO_ROOT / "backend" / "app" / "services" / "zoho",
    ]
    for folder in strict_dirs:
        for py_file in folder.rglob("*.py"):
            line_count = len(py_file.read_text(encoding="utf-8").splitlines())
            assert line_count < 900, f"{py_file} grew to {line_count} lines (>=900)"

    for folder in (REPO_ROOT / "backend" / "app", REPO_ROOT / "backend" / "tests"):
        for py_file in folder.rglob("*.py"):
            line_count = len(py_file.read_text(encoding="utf-8").splitlines())
            assert line_count < 950, f"{py_file} grew to {line_count} lines (>=950)"


def test_engineering_design_docs_and_rule_budgets():
    """Verify engineering design docs exist, stay linked in rules, and obey Antigravity's 24 KB rule limit."""
    agents_path = REPO_ROOT / "AGENTS.md"
    gemini_path = REPO_ROOT / "GEMINI.md"
    design_path = REPO_ROOT / "docs" / "ENGINEERING_DESIGN.md"
    contrib_path = REPO_ROOT / "CONTRIBUTING.md"

    for p in (agents_path, gemini_path, design_path, contrib_path):
        assert p.exists(), f"Missing required engineering design file: {p}"

    agents_bytes = agents_path.read_bytes()
    gemini_bytes = gemini_path.read_bytes()
    assert len(agents_bytes) < 24_000, f"AGENTS.md exceeds 24 KB Antigravity rule cap: {len(agents_bytes)}B"
    assert len(gemini_bytes) < 24_000, f"GEMINI.md exceeds 24 KB Antigravity rule cap: {len(gemini_bytes)}B"

    agents_text = agents_bytes.decode("utf-8")
    assert "docs/ENGINEERING_DESIGN.md" in agents_text
    assert "CONTRIBUTING.md" in agents_text
    assert "docs/ENGINEERING_DESIGN.md" in gemini_bytes.decode("utf-8")


def test_frontend_uses_toast_host_not_browser_alert():
    """Enforce global ToastHost feedback instead of blocking browser alert() calls."""
    src_dir = REPO_ROOT / "frontend" / "src"
    alert_re = re.compile(r"(?<![.\w])(?:window\.)?alert\s*\(")
    violations: list[str] = []

    for ext in ("*.js", "*.jsx"):
        for path in sorted(src_dir.rglob(ext)):
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                stripped = line.strip()
                if stripped.startswith("//") or stripped.startswith("/*") or stripped.startswith("*"):
                    continue
                if alert_re.search(line):
                    violations.append(f"{path.relative_to(src_dir)}:{lineno}: {stripped}")

    assert violations == [], "Blocking browser alert() calls found:\n" + "\n".join(violations)


def test_no_pure_sync_async_def_routes():
    """Ensure routes without `await` use plain `def` so sync PostgREST I/O never blocks the event loop."""
    routers_dir = REPO_ROOT / "backend" / "app" / "routers"
    violations: list[str] = []

    for path in sorted(routers_dir.rglob("*.py")):
        if path.name in ("__init__.py", "common.py"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            is_route = any(
                isinstance(d, ast.Call)
                and isinstance(d.func, ast.Attribute)
                and d.func.attr in ("get", "post", "put", "patch", "delete")
                for d in node.decorator_list
            )
            if not is_route:
                continue
            has_await = any(
                isinstance(n, (ast.Await, ast.AsyncFor, ast.AsyncWith))
                for n in ast.walk(node)
            )
            if not has_await:
                violations.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno} ({node.name})")

    auth_path = REPO_ROOT / "backend" / "app" / "auth.py"
    auth_tree = ast.parse(auth_path.read_text(encoding="utf-8"))
    for node in auth_tree.body:
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "get_current_user":
            has_await = any(
                isinstance(n, (ast.Await, ast.AsyncFor, ast.AsyncWith))
                for n in ast.walk(node)
            )
            if not has_await:
                violations.append("backend/app/auth.py (get_current_user)")

    assert violations == [], "Pure-sync handlers declared as `async def`:\n" + "\n".join(violations)


def test_frontend_jsx_line_count_guardrails():
    """Keep all React JSX portal/component modules decomposed under 850 lines."""
    frontend_src = REPO_ROOT / "frontend" / "src"
    oversized = []
    for path in sorted(frontend_src.rglob("*.jsx")):
        line_count = len(path.read_text(encoding="utf-8").splitlines())
        if line_count >= 850:
            oversized.append(f"{path.relative_to(REPO_ROOT)}: {line_count} lines")
    assert oversized == [], "Frontend JSX modules >= 850 lines:\n" + "\n".join(oversized)
