"""Tests for month-wise Site Labor payroll, Zoho salary advances matching, and RBAC privacy."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.main import app
from app.services import zoho
from tests.test_attendance_and_site_labor import _seed_attendance_sb


def test_match_salary_advances_to_people_rules():
    sb = _seed_attendance_sb()
    people = sb.store["people"]

    ledger_rows = [
        # Exact full_name match via payee
        {
            "id": "exp-1",
            "date": "2026-11-05",
            "direction": "out",
            "entry_type": "expense",
            "amount_inr": 2000,
            "account_name": "RGB",
            "category_or_offset": "Salaries and Employee Wages",
            "party_name": "Jitendra",
            "description": "Nov kharchi",
            "attachment_paths": ["exp/jitu-1.jpg"],
        },
        # Match via payout_aliases (proxy bank payee for Prakash Ji)
        {
            "id": "vp-1",
            "date": "2026-11-12",
            "direction": "out",
            "entry_type": "vendor_payment",
            "amount_inr": 5000,
            "account_name": "Cash Galla",
            "category_or_offset": "Staff Advance",
            "party_name": "Ruksar Proxy",
            "description": "Family transfer",
            "attachment_paths": ["vp/ruksar-1.jpg"],
        },
        # Match via aliases in description on generic transfer
        {
            "id": "exp-2",
            "date": "2026-11-18",
            "direction": "out",
            "entry_type": "expense",
            "amount_inr": 1500,
            "account_name": "RGB",
            "category_or_offset": "Bank Charges",
            "party_name": "",
            "description": "Prakash Nov salary advance",
            "attachment_paths": [],
        },
        # Non-salary hardware reimbursement -> must NOT be counted as salary advance
        {
            "id": "exp-hw",
            "date": "2026-11-19",
            "direction": "out",
            "entry_type": "expense",
            "amount_inr": 950,
            "account_name": "RGB",
            "category_or_offset": "Hardware",
            "party_name": "Ruksar Proxy",
            "description": "Prakash hinges purchase",
            "attachment_paths": [],
        },
        # Salary category with explicit non-salary reimbursement note -> ignored
        {
            "id": "exp-reimb",
            "date": "2026-11-20",
            "direction": "out",
            "entry_type": "expense",
            "amount_inr": 600,
            "account_name": "RGB",
            "category_or_offset": "Salaries and Employee Wages",
            "party_name": "Prakash",
            "description": "Petrol reimbursement",
            "attachment_paths": [],
        },
        # Money IN refund -> ignored
        {
            "id": "in-1",
            "date": "2026-11-21",
            "direction": "in",
            "entry_type": "expense",
            "amount_inr": 500,
            "account_name": "RGB",
            "category_or_offset": "Salaries and Employee Wages",
            "party_name": "Jitendra",
            "description": "Advance return",
            "attachment_paths": [],
        },
        # Adjacent months -> ignored when month="2026-11"
        {
            "id": "exp-oct",
            "date": "2026-10-31",
            "direction": "out",
            "entry_type": "expense",
            "amount_inr": 4000,
            "account_name": "RGB",
            "category_or_offset": "Salaries and Employee Wages",
            "party_name": "Jitendra",
            "description": "Oct salary",
            "attachment_paths": [],
        },
        {
            "id": "exp-dec",
            "date": "2026-12-01",
            "direction": "out",
            "entry_type": "expense",
            "amount_inr": 4000,
            "account_name": "RGB",
            "category_or_offset": "Salaries and Employee Wages",
            "party_name": "Jitendra",
            "description": "Dec advance",
            "attachment_paths": [],
        },
        # Cross-month tagged payout: paid in Dec, explicitly tagged for Nov -> counts in 2026-11!
        {
            "id": "exp-nov-in-dec",
            "date": "2026-12-05",
            "direction": "out",
            "entry_type": "expense",
            "amount_inr": 6000,
            "account_name": "RGB",
            "category_or_offset": "Salaries and Employee Wages",
            "party_name": "Jitendra",
            "description": "Nov salary [Salary: Nov 2026]",
            "attachment_paths": [],
        },
        # Cross-month tagged payout: paid in Nov, explicitly tagged for Oct -> EXCLUDED from 2026-11!
        {
            "id": "exp-oct-in-nov",
            "date": "2026-11-03",
            "direction": "out",
            "entry_type": "expense",
            "amount_inr": 7000,
            "account_name": "RGB",
            "category_or_offset": "Salaries and Employee Wages",
            "party_name": "Jitendra",
            "description": "Oct salary final",
            "attachment_paths": [],
        },
        # Bare English "may" must NOT misclassify a Nov payout as May
        {
            "id": "exp-bare-may",
            "date": "2026-11-22",
            "direction": "out",
            "entry_type": "expense",
            "amount_inr": 500,
            "account_name": "Cash Galla",
            "category_or_offset": "Salaries and Employee Wages",
            "party_name": "Jitendra",
            "description": "He may need extra cash",
            "attachment_paths": [],
        },
        # Contractor mistri -> excluded from salaried/staff matching
        {
            "id": "exp-contr",
            "date": "2026-11-10",
            "direction": "out",
            "entry_type": "expense",
            "amount_inr": 10000,
            "account_name": "RGB",
            "category_or_offset": "Salaries and Employee Wages",
            "party_name": "Kaleem Thekedar",
            "description": "Contract payout",
            "attachment_paths": [],
        },
    ]

    matched = zoho.match_salary_advances_to_people(ledger_rows, people, month="2026-11")

    assert [r["id"] for r in matched["p-jitendra"]] == ["exp-nov-in-dec", "exp-bare-may", "exp-1"]
    assert matched["p-jitendra"][0]["month_source"] == "tagged"
    assert matched["p-jitendra"][0]["salary_month"] == "2026-11"
    assert matched["p-jitendra"][1]["month_source"] == "date"
    assert matched["p-jitendra"][2]["month_source"] == "tagged"
    assert [r["id"] for r in matched["p-prakash"]] == ["exp-2", "vp-1"]
    assert matched["p-prakash"][1]["attachment_paths"] == ["vp/ruksar-1.jpg"]
    assert "p-contr" not in matched
    assert sum(len(v) for v in matched.values()) == 5

    # Confirm Oct salary paid on Nov 3 lands strictly in 2026-10
    matched_oct = zoho.match_salary_advances_to_people(ledger_rows, people, month="2026-10")
    assert [r["id"] for r in matched_oct["p-jitendra"]] == ["exp-oct-in-nov", "exp-oct"]

    # Confirm Dec↔Jan year rollover: "Dec salary" paid on 2027-01-05 -> 2026-12, NOT 2027-01
    jan_rows = [
        {
            "id": "exp-dec-in-jan",
            "date": "2027-01-05",
            "direction": "out",
            "entry_type": "expense",
            "amount_inr": 12000,
            "account_name": "RGB",
            "category_or_offset": "Salaries and Employee Wages",
            "party_name": "Jitendra",
            "description": "Dec salary",
            "attachment_paths": [],
        },
        {
            "id": "exp-may-salary",
            "date": "2026-06-02",
            "direction": "out",
            "entry_type": "expense",
            "amount_inr": 9000,
            "account_name": "RGB",
            "category_or_offset": "Salaries and Employee Wages",
            "party_name": "Jitendra",
            "description": "May salary",
            "attachment_paths": [],
        },
    ]
    assert [r["id"] for r in zoho.match_salary_advances_to_people(jan_rows, people, month="2026-12")["p-jitendra"]] == ["exp-dec-in-jan"]
    assert "p-jitendra" not in zoho.match_salary_advances_to_people(jan_rows, people, month="2027-01")
    assert [r["id"] for r in zoho.match_salary_advances_to_people(jan_rows, people, month="2026-05")["p-jitendra"]] == ["exp-may-salary"]


@pytest.mark.asyncio
async def test_site_labor_monthly_payroll_and_advances_endpoint():
    sb = _seed_attendance_sb()
    sb.store["worker_attendance"] = [
        # Prakash Ji (24,000/mo -> 800/day, 100/hr): 1 present with +4h extra, 1 absent
        {
            "id": "att-p-1",
            "person_id": "p-prakash",
            "work_date": "2026-11-10",
            "attendance_status": "present",
            "start_time_local": "09:00:00",
            "end_time_local": "22:00:00",
            "lunch_minutes": 60,
            "worked_minutes": 720,
            "extra_minutes": 240,
            "overtime_minutes": 240,
            "site_location": "factory",
            "location_splits": [],
            "metadata": {},
        },
        {
            "id": "att-p-2",
            "person_id": "p-prakash",
            "work_date": "2026-11-11",
            "attendance_status": "absent",
            "start_time_local": None,
            "end_time_local": None,
            "lunch_minutes": 0,
            "worked_minutes": 0,
            "extra_minutes": 0,
            "overtime_minutes": 0,
            "site_location": "factory",
            "location_splits": [],
            "metadata": {},
        },
        # Jitendra (18,000/mo): 1 present standard 8h, 0 extra, 0 absent
        {
            "id": "att-j-1",
            "person_id": "p-jitendra",
            "work_date": "2026-11-10",
            "attendance_status": "present",
            "start_time_local": "09:00:00",
            "end_time_local": "18:00:00",
            "lunch_minutes": 60,
            "worked_minutes": 480,
            "extra_minutes": 0,
            "overtime_minutes": 0,
            "site_location": "factory",
            "location_splits": [],
            "metadata": {},
        },
    ]

    async def fake_passbook(_sb, *, entry_type="", **_kwargs):
        if entry_type == "expense":
            return {
                "transactions": [
                    {
                        "id": "exp-prakash",
                        "date": "2026-11-15",
                        "direction": "out",
                        "entry_type": "expense",
                        "amount_inr": 5000,
                        "account_name": "RGB",
                        "category_or_offset": "Salaries and Employee Wages",
                        "party_name": "Ruksar Proxy",
                        "description": "Prakash Nov advance",
                        "attachment_paths": ["expense/att-1.jpg"],
                    },
                    {
                        "id": "exp-ansh",
                        "date": "2026-11-16",
                        "direction": "out",
                        "entry_type": "expense",
                        "amount_inr": 3000,
                        "account_name": "Cash Galla",
                        "category_or_offset": "Staff Advance",
                        "party_name": "Ansh",
                        "description": "Mid month salary advance",
                        "attachment_paths": [],
                    },
                    {
                        "id": "exp-hw",
                        "date": "2026-11-17",
                        "direction": "out",
                        "entry_type": "expense",
                        "amount_inr": 9999,
                        "account_name": "RGB",
                        "category_or_offset": "Hardware",
                        "party_name": "Ansh",
                        "description": "Screws bill",
                        "attachment_paths": [],
                    },
                ]
            }
        return {
            "transactions": [
                {
                    "id": "vp-jitu",
                    "date": "2026-11-14",
                    "direction": "out",
                    "entry_type": "vendor_payment",
                    "amount_inr": 2000,
                    "account_name": "RGB",
                    "category_or_offset": "Staff Advance",
                    "party_name": "Jitendra",
                    "description": "Advance",
                    "attachment_paths": [],
                }
            ]
        }

    def _as(email: str, name: str):
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            identifier=email, auth_type="supabase", display_name=name
        )

    try:
        with (
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
            patch.object(zoho, "query_ledger_passbook", side_effect=fake_passbook),
            patch.object(zoho, "get_settings", return_value=SimpleNamespace(zoho_enabled=True)),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                _as("munim@workshop.test", "Shreyansh")
                res = await client.get("/api/munim/site-labor?month=2026-11")
                assert res.status_code == 200
                data = res.json()

                assert data["advances_meta"] == {"zoho_enabled": True, "error": None}

                # workers_summary stays strictly attendance-tracked
                ws_ids = {w["person_id"] for w in data["workers_summary"]}
                assert {"p-prakash", "p-jitendra", "p-devilal"}.issubset(ws_ids)
                assert {"p-prod", "p-clerk", "p-munim", "p-contr"}.isdisjoint(ws_ids)

                # payroll_rows includes tracked + active salaried office staff, never $0-no-advance munim or contractor
                pr_by_id = {r["person_id"]: r for r in data["payroll_rows"]}
                assert {"p-prakash", "p-jitendra", "p-devilal", "p-prod", "p-clerk"}.issubset(
                    pr_by_id
                )
                assert "p-munim" not in pr_by_id
                assert "p-contr" not in pr_by_id

                # Prakash payroll formula: 24,000 - 800 (1 absent) + 400 (+4h) = 23,600 gross; -5,000 adv = 18,600 net
                prakash = pr_by_id["p-prakash"]
                assert prakash["monthly_salary_inr"] == 24000.0
                assert prakash["absent_deduction_inr"] == 800.0
                assert prakash["extra_time_pay_inr"] == 400.0
                assert prakash["gross_payable_inr"] == 23600.0
                assert prakash["advances_paid_inr"] == 5000.0
                assert prakash["net_payable_inr"] == 18600.0
                assert len(prakash["advance_entries"]) == 1
                assert prakash["advance_entries"][0]["attachment_paths"] == ["expense/att-1.jpg"]
                assert "Gross Payable" in prakash["whatsapp_fnf_text"]
                assert "Advances Paid" in prakash["whatsapp_fnf_text"]
                assert "Net Payable Due" in prakash["whatsapp_fnf_text"]

                # Non-tracked office operator (Ansh)
                ansh = pr_by_id["p-prod"]
                assert ansh["is_attendance_tracked"] is False
                assert ansh["monthly_salary_inr"] == 20000.0
                assert ansh["gross_payable_inr"] == 20000.0
                assert ansh["advances_paid_inr"] == 3000.0
                assert ansh["net_payable_inr"] == 17000.0

                # Totals equal sums across payroll_rows
                totals = data["payroll_totals"]
                assert totals["total_gross_payable_inr"] == round(
                    sum(r["gross_payable_inr"] for r in data["payroll_rows"]), 2
                )
                assert totals["total_advances_paid_inr"] == 10000.0
                assert totals["total_net_payable_inr"] == round(
                    totals["total_gross_payable_inr"] - 10000.0, 2
                )

                # Attendance clerk endpoint must NEVER leak payroll/advance fields
                _as("clerk@workshop.test", "Sunita Clerk")
                att_res = await client.get("/api/attendance/month?month=2026-11")
                assert att_res.status_code == 200
                for row in att_res.json()["summary"]:
                    for secret_key in (
                        "monthly_salary_inr",
                        "gross_payable_inr",
                        "advances_paid_inr",
                        "advance_entries",
                        "net_payable_inr",
                    ):
                        assert secret_key not in row
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_fetch_monthly_salary_advances_graceful_on_zoho_error():
    sb = _seed_attendance_sb()

    async def broken_passbook(*_args, **_kwargs):
        raise RuntimeError("Zoho timeout")

    def _as(email: str, name: str):
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            identifier=email, auth_type="supabase", display_name=name
        )

    try:
        with (
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
            patch.object(zoho, "query_ledger_passbook", side_effect=broken_passbook),
            patch.object(zoho, "get_settings", return_value=SimpleNamespace(zoho_enabled=True)),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                _as("munim@workshop.test", "Shreyansh")
                res = await client.get("/api/munim/site-labor?month=2026-11")
                assert res.status_code == 200
                data = res.json()
                assert "Zoho timeout" in (data["advances_meta"]["error"] or "")
                assert data["payroll_totals"]["total_advances_paid_inr"] == 0.0
    finally:
        app.dependency_overrides.pop(get_current_user, None)
