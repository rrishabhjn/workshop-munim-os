"""Salary month parsing, fetch windows, quick-pick choices, and note-tag helpers."""

from __future__ import annotations

import calendar
from datetime import datetime
import json
import re
from typing import Any

from app.services.goal_primitives import IST

_YM_RE = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])$")
_EXPLICIT_YM_RE = re.compile(r"\b(20\d{2})-(0[1-9]|1[0-2])\b")

_MONTH_MAP: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_MONTH_NAMES_SHORT = (
    "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)
_MONTH_ALT = "|".join(sorted(_MONTH_MAP.keys(), key=len, reverse=True))
_MONTH_YEAR_RE = re.compile(rf"\b({_MONTH_ALT})[\s'-]+(20\d{{2}}|\d{{2}})\b", re.IGNORECASE)
_BRACKET_TAG_RE = re.compile(rf"\[salary:\s*({_MONTH_ALT})(?:\s+(20\d{{2}}|\d{{2}}))?\]", re.IGNORECASE)
_MAY_CUE_RE = re.compile(
    r"(?:\b(?:for|of)\s+may\b|\bmay\s+(?:salary|salaries|adv|advance|kharchi|tankhwah|tankha|pagar|fnf|month|ka|ki|ke|wages?)\b)",
    re.IGNORECASE,
)
_STANDALONE_MONTH_RE = re.compile(rf"(?<![a-z0-9])({_MONTH_ALT})(?![a-z0-9])", re.IGNORECASE)
_CUR_REPLY_RE = re.compile(r"\b(?:current|this\s+month|is\s+mahin[ae]|isi\s+mahin[ae])\b", re.IGNORECASE)
_PREV_REPLY_RE = re.compile(r"\b(?:previous|prev|last(?:\s+month)?|pichl[ae](?:\s+mahin[ae])?)\b", re.IGNORECASE)


def _anchor_ym(reference_date: str | None = None) -> str:
    ref = str(reference_date or "").strip()
    if len(ref) >= 7 and _YM_RE.match(ref[:7]):
        return ref[:7]
    return datetime.now(IST).strftime("%Y-%m")


def prev_month_ym(ym: str) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    return f"{y - 1:04d}-12" if m == 1 else f"{y:04d}-{m - 1:02d}"


def next_month_ym(ym: str) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    return f"{y + 1:04d}-01" if m == 12 else f"{y:04d}-{m + 1:02d}"


def format_salary_month_label(ym: str) -> str:
    val = str(ym or "").strip()
    if not _YM_RE.match(val):
        return val
    return f"{_MONTH_NAMES_SHORT[int(val[5:7])]} {val[:4]}"


def salary_month_fetch_window(ym: str) -> tuple[str, str]:
    """Fetch mid-previous-month through end-of-next-month so tagged cross-month payouts are captured."""
    prev_ym = prev_month_ym(ym)
    nxt_ym = next_month_ym(ym)
    ny, nm = int(nxt_ym[:4]), int(nxt_ym[5:7])
    last_day = calendar.monthrange(ny, nm)[1]
    return f"{prev_ym}-15", f"{nxt_ym}-{last_day:02d}"


def _nearest_year_for_month(mon: int, ref_ym: str) -> int:
    ry, rm = int(ref_ym[:4]), int(ref_ym[5:7])
    ref_idx = ry * 12 + rm
    best_year = ry
    best_key: tuple[int, int] | None = None
    for cand_y in (ry - 1, ry, ry + 1):
        cand_idx = cand_y * 12 + mon
        diff = abs(cand_idx - ref_idx)
        # Tie-break toward the past (cand_idx <= ref_idx gets 0, future gets 1)
        tie = 0 if cand_idx <= ref_idx else 1
        key = (diff, tie)
        if best_key is None or key < best_key:
            best_key = key
            best_year = cand_y
    return best_year


def _norm_year(raw_y: str) -> int:
    y = int(raw_y)
    return y + 2000 if y < 100 else y


def parse_salary_month_tag(
    text: str | None,
    reference_date: str | None = None,
    *,
    allow_bare_may: bool = False,
) -> str | None:
    """Extract YYYY-MM salary month tag from text, guarding bare English 'may' unless cued."""
    raw = str(text or "").strip()
    if not raw:
        return None
    ref_ym = _anchor_ym(reference_date)

    if _YM_RE.match(raw):
        return raw

    m_ym = _EXPLICIT_YM_RE.search(raw)
    if m_ym:
        return f"{m_ym.group(1)}-{m_ym.group(2)}"

    m_br = _BRACKET_TAG_RE.search(raw)
    if m_br:
        mon = _MONTH_MAP[m_br.group(1).lower()]
        yr = _norm_year(m_br.group(2)) if m_br.group(2) else _nearest_year_for_month(mon, ref_ym)
        return f"{yr:04d}-{mon:02d}"

    m_my = _MONTH_YEAR_RE.search(raw)
    if m_my:
        mon = _MONTH_MAP[m_my.group(1).lower()]
        yr = _norm_year(m_my.group(2))
        return f"{yr:04d}-{mon:02d}"

    for m_tok in _STANDALONE_MONTH_RE.finditer(raw):
        tok = m_tok.group(1).lower()
        if tok == "may" and not allow_bare_may and not _MAY_CUE_RE.search(raw):
            continue
        mon = _MONTH_MAP[tok]
        yr = _nearest_year_for_month(mon, ref_ym)
        return f"{yr:04d}-{mon:02d}"
    return None


def parse_salary_month_reply(
    reply_text: str | None, reference_date: str | None = None
) -> str | None:
    """Resolve user replies like 'current', 'previous month', 'Oct', or '2026-10' to YYYY-MM."""
    raw = str(reply_text or "").strip()
    if not raw:
        return None
    anchor = _anchor_ym(reference_date)
    if _YM_RE.match(raw):
        return raw
    if _PREV_REPLY_RE.search(raw):
        return prev_month_ym(anchor)
    if _CUR_REPLY_RE.search(raw):
        return anchor
    return parse_salary_month_tag(raw, reference_date=anchor, allow_bare_may=True)


def build_salary_month_choices(reference_date: str | None = None) -> list[dict[str, Any]]:
    """Build the 2 quick-pick choices: Current Month and Previous Month."""
    cur_ym = _anchor_ym(reference_date)
    prev_ym = prev_month_ym(cur_ym)
    return [
        {
            "choice_id": f"sal_mo_{cur_ym}",
            "label": f"📅 {format_salary_month_label(cur_ym)} (Current)",
            "slot_patch_json": json.dumps({"salary_month": cur_ym}),
        },
        {
            "choice_id": f"sal_mo_{prev_ym}",
            "label": f"📅 {format_salary_month_label(prev_ym)} (Previous)",
            "slot_patch_json": json.dumps({"salary_month": prev_ym}),
        },
    ]


def resolve_salary_month_slot(
    slots: dict[str, Any],
    *,
    user_text: str | None = None,
    heard_transcript: str | None = None,
) -> None:
    """Populate/normalize slots['salary_month'] for salary_wages expenses only."""
    if slots.get("operation_kind") != "expense" or slots.get("expense_category") != "salary_wages":
        return
    ref = slots.get("txn_date")
    existing = slots.get("salary_month")
    if existing:
        norm = parse_salary_month_reply(str(existing), reference_date=ref)
        if norm:
            slots["salary_month"] = norm
            return
        slots.pop("salary_month", None)
    for src in (user_text, heard_transcript, slots.get("notes"), slots.get("summary_title")):
        parsed = parse_salary_month_tag(src, reference_date=ref)
        if parsed:
            slots["salary_month"] = parsed
            return


def backfill_salary_month_reply(
    slots: dict[str, Any],
    *,
    user_text: str | None = None,
    heard_transcript: str | None = None,
) -> None:
    """Parse short reply ('previous month', 'Oct', 'May') when answering salary_month prompt."""
    ref = slots.get("txn_date")
    for src in (user_text, heard_transcript):
        parsed = parse_salary_month_reply(src, reference_date=ref)
        if parsed:
            slots["salary_month"] = parsed
            return


def ensure_salary_month_note_tag(
    notes: str | None,
    salary_month: str | None,
    txn_date: str | None = None,
) -> str:
    """Stamp '[Salary: Mon YYYY]' into notes when salary_month is set and not already tagged."""
    base = str(notes or "").strip()
    sm = str(salary_month or "").strip()
    if not _YM_RE.match(sm):
        return base
    if parse_salary_month_tag(base, reference_date=txn_date) == sm:
        return base
    tag = f"[Salary: {format_salary_month_label(sm)}]"
    return f"{base} {tag}".strip() if base else tag
