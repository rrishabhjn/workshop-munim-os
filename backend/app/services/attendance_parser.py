"""Deterministic workshop attendance time parser, lunch/extra-minutes math, diffing & summary."""

from __future__ import annotations

import calendar
from datetime import datetime
import re
from typing import Any

from app.services.goal_primitives import IST, format_inr

STANDARD_WORK_MINUTES = 480  # 8 hours net work
STANDARD_LUNCH_MINUTES = 60  # 1 hour lunch
LUNCH_THRESHOLD_MINUTES = 300  # > 5 clock hours deducts 1h lunch by default

_TIME_TOKEN_RE = re.compile(
    r"^\s*(\d{1,2})(?:[:.](\d{1,2}))?\s*(am|pm|a\.m\.|p\.m\.)?\s*$",
    re.IGNORECASE,
)

# Compact Devanagari -> Latin transliteration map for Hindi column headers
_DEV_VOWELS: dict[str, str] = {
    "अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
}
_DEV_MATRAS: dict[str, str] = {
    "ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ं": "n", "ँ": "n", "ः": "h", "्": "", "़": "",
}
_DEV_CONSONANTS: dict[str, str] = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
    "ष": "sh", "स": "s", "ह": "h",
}


def transliterate_devanagari(text: str | None) -> str:
    """Convert Devanagari script to rough Latin characters for fuzzy worker matching."""
    src = (text or "").strip()
    if not src:
        return ""
    out: list[str] = []
    n = len(src)
    for i, ch in enumerate(src):
        if ch in _DEV_VOWELS:
            out.append(_DEV_VOWELS[ch])
        elif ch in _DEV_MATRAS:
            out.append(_DEV_MATRAS[ch])
        elif ch in _DEV_CONSONANTS:
            out.append(_DEV_CONSONANTS[ch])
            nxt = src[i + 1] if i + 1 < n else ""
            if nxt not in _DEV_MATRAS and nxt != " " and nxt != "":
                # Insert implicit schwa 'a' between consonants unless followed by matra/halant/end
                if nxt in _DEV_CONSONANTS or nxt in _DEV_VOWELS:
                    out.append("a")
        else:
            out.append(ch)
    return "".join(out)


def _norm_worker_token(text: str | None) -> str:
    cleaned = re.sub(r"(?:जी|भाई)\s*$", "", (text or "").strip())
    trans = transliterate_devanagari(cleaned).lower()
    trans = re.sub(r"\b(ji|jee|bhaiya|bhai|mr|mrs|shri)\b", " ", trans)
    trans = re.sub(r"[^a-z0-9]+", "", trans)
    if len(trans) > 4:
        trans = re.sub(r"(?:ji|jee)$", "", trans)
    # Collapse common Hinglish vowel/spelling variations
    trans = trans.replace("ee", "i").replace("oo", "u").replace("sh", "s").replace("indra", "endar").replace("endra", "endar").replace("endr", "endar").replace("ndar", "nder")
    return trans


def _person_match_names(p: dict[str, Any]) -> list[str]:
    return [
        str(p.get("full_name") or "").strip(),
        str(p.get("hindi_name") or "").strip(),
        *(str(a).strip() for a in (p.get("aliases") or [])),
    ]


def is_attendance_tracked_person(person: dict[str, Any]) -> bool:
    """Include active people explicitly marked tracked (defaulting salaried karigars ON, operators OFF)."""
    if not person.get("is_active", True):
        return False
    ptype = str(person.get("person_type") or "salaried_karigar")
    if ptype == "contractor_mistri":
        return False
    flag = person.get("track_attendance")
    if flag is not None:
        return bool(flag)
    return ptype == "salaried_karigar"


def match_worker_header(
    header_raw: str | None,
    header_latin: str | None,
    people_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Match a register column header against active people names, Hindi names, and aliases."""
    eligible = [p for p in people_rows if is_attendance_tracked_person(p)]
    candidates_raw = [c.strip() for c in (header_raw or "", header_latin or "") if c and c.strip()]
    if not candidates_raw:
        return {"person_id": None, "matched_name": None, "confidence": 0.0}

    cand_lows = [c.lower() for c in candidates_raw]
    cand_norms = [_norm_worker_token(c) for c in candidates_raw if _norm_worker_token(c)]

    # 1. Exact string match on full_name, hindi_name, or aliases
    for p in eligible:
        for nm in _person_match_names(p):
            if nm and nm.lower() in cand_lows:
                return {"person_id": str(p["id"]), "matched_name": str(p["full_name"]), "confidence": 1.0}

    # 2. Normalized Hinglish/Devanagari exact token match
    exact_norm_hits: list[dict[str, Any]] = []
    for p in eligible:
        p_norms = {_norm_worker_token(nm) for nm in _person_match_names(p) if _norm_worker_token(nm)}
        if p_norms & set(cand_norms):
            exact_norm_hits.append(p)
    if len(exact_norm_hits) == 1:
        p0 = exact_norm_hits[0]
        return {"person_id": str(p0["id"]), "matched_name": str(p0["full_name"]), "confidence": 0.92}

    # 3. Prefix/substring match when unique (>= 4 chars)
    sub_hits: list[dict[str, Any]] = []
    for p in eligible:
        p_norms = [_norm_worker_token(nm) for nm in _person_match_names(p) if len(_norm_worker_token(nm)) >= 4]
        matched = False
        for cn in cand_norms:
            if len(cn) < 4:
                continue
            if any(cn in pn or pn in cn for pn in p_norms):
                matched = True
                break
        if matched:
            sub_hits.append(p)
    if len(sub_hits) == 1:
        p0 = sub_hits[0]
        return {"person_id": str(p0["id"]), "matched_name": str(p0["full_name"]), "confidence": 0.80}

    return {"person_id": None, "matched_name": None, "confidence": 0.0}


def parse_workshop_time_token(raw: str | None) -> tuple[int, int, str | None] | None:
    """Parse a raw time token like '8', '8:40', '07.30', '10 pm', '14:00' into (hour, minute, am_pm)."""
    txt = (raw or "").strip()
    if not txt:
        return None
    m = _TIME_TOKEN_RE.match(txt)
    if not m:
        return None
    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    ampm_raw = (m.group(3) or "").lower().replace(".", "")
    ampm = ampm_raw if ampm_raw in ("am", "pm") else None
    if minute < 0 or minute >= 60:
        return None
    if ampm is not None and not (1 <= hour <= 12):
        return None
    if ampm is None and not (0 <= hour <= 23):
        return None
    return hour, minute, ampm


def _fmt_hhmm(total_minutes: int) -> str:
    h, m = divmod(total_minutes, 60)
    return f"{h:02d}:{m:02d}"


def _parse_hhmm_to_minutes(hhmm: str | None) -> int | None:
    if not hhmm:
        return None
    parts = str(hhmm).strip().split(":")
    if len(parts) < 2:
        return None
    try:
        h = int(parts[0])
        m = int(parts[1])
    except ValueError:
        return None
    if not (0 <= h <= 24 and 0 <= m < 60) or (h == 24 and m > 0):
        return None
    return h * 60 + m


def _resolve_in_minutes(hour: int, minute: int, ampm: str | None) -> int:
    if ampm == "am":
        return (0 if hour == 12 else hour) * 60 + minute
    if ampm == "pm":
        return (12 if hour == 12 else hour + 12) * 60 + minute
    if hour >= 13 or hour == 0:
        return hour * 60 + minute
    if 6 <= hour <= 11:
        return hour * 60 + minute
    if hour == 12:
        return 12 * 60 + minute
    return (hour + 12) * 60 + minute


def _resolve_out_minutes(hour: int, minute: int, ampm: str | None, in_minutes: int) -> int:
    if ampm == "am":
        base = (0 if hour == 12 else hour) * 60 + minute
        if hour == 12 and base <= in_minutes:
            return 24 * 60 + minute
        return base
    if ampm == "pm":
        return (12 if hour == 12 else hour + 12) * 60 + minute
    if hour >= 13:
        return hour * 60 + minute
    if 1 <= hour <= 11:
        pm_min = (hour + 12) * 60 + minute
        if pm_min > in_minutes:
            return pm_min
    if hour == 12:
        noon_min = 12 * 60 + minute
        if noon_min > in_minutes:
            return noon_min
        return 24 * 60 + minute
    return hour * 60 + minute


def resolve_shift_times(
    in_raw: str | None, out_raw: str | None
) -> tuple[str | None, str | None, int | None, bool]:
    """Resolve raw in/out strings into 24h HH:MM strings, gross_minutes, and needs_review."""
    parsed_in = parse_workshop_time_token(in_raw)
    if not parsed_in:
        return None, None, None, True
    in_min = _resolve_in_minutes(*parsed_in)
    start_hhmm = _fmt_hhmm(in_min)

    if not out_raw or not str(out_raw).strip():
        return start_hhmm, None, None, True

    parsed_out = parse_workshop_time_token(out_raw)
    if not parsed_out:
        return start_hhmm, None, None, True

    out_min = _resolve_out_minutes(*parsed_out, in_minutes=in_min)
    if out_min <= in_min or out_min > 24 * 60:
        return start_hhmm, _fmt_hhmm(min(out_min, 23 * 60 + 59)), None, True

    gross = out_min - in_min
    end_hhmm = "23:59" if out_min == 24 * 60 else _fmt_hhmm(out_min)
    needs_review = gross < 120 or gross > 960
    return start_hhmm, end_hhmm, gross, needs_review


def compute_attendance_minutes(
    *,
    status: str,
    start_hhmm: str | None = None,
    end_hhmm: str | None = None,
    explicit_lunch_minutes: int | None = None,
) -> dict[str, Any]:
    """Deterministically compute lunch, worked_minutes, and signed extra_minutes.

    Standard shift: 8h net work (480 min) + 1h lunch (60 min) = 9h clock.
    Shifts <= 5 clock hours (<= 300 min) default to 0 min lunch unless explicitly specified.
    """
    st = (status or "present").strip().lower()
    if st == "absent":
        return {
            "attendance_status": "absent",
            "start_time_local": None,
            "end_time_local": None,
            "lunch_minutes": 0,
            "worked_minutes": 0,
            "extra_minutes": 0,
            "overtime_minutes": 0,
            "needs_review": False,
        }
    if st == "paid_holiday":
        return {
            "attendance_status": "paid_holiday",
            "start_time_local": None,
            "end_time_local": None,
            "lunch_minutes": 0,
            "worked_minutes": STANDARD_WORK_MINUTES,
            "extra_minutes": 0,
            "overtime_minutes": 0,
            "needs_review": False,
        }

    s_min = _parse_hhmm_to_minutes(start_hhmm)
    e_min = _parse_hhmm_to_minutes(end_hhmm)
    if st == "incomplete" or s_min is None or e_min is None or e_min <= s_min:
        return {
            "attendance_status": "incomplete",
            "start_time_local": _fmt_hhmm(s_min) if s_min is not None else None,
            "end_time_local": None,
            "lunch_minutes": 0,
            "worked_minutes": None,
            "extra_minutes": 0,
            "overtime_minutes": 0,
            "needs_review": True,
        }

    gross = e_min - s_min
    default_lunch = STANDARD_LUNCH_MINUTES if gross > LUNCH_THRESHOLD_MINUTES else 0
    lunch = int(explicit_lunch_minutes) if explicit_lunch_minutes is not None else default_lunch
    lunch = max(lunch, 0)
    worked = max(gross - lunch, 0)
    extra = worked - STANDARD_WORK_MINUTES
    return {
        "attendance_status": "present",
        "start_time_local": _fmt_hhmm(s_min),
        "end_time_local": _fmt_hhmm(e_min),
        "lunch_minutes": lunch,
        "worked_minutes": worked,
        "extra_minutes": extra,
        "overtime_minutes": max(extra, 0),
        "needs_review": gross < 120 or gross > 960,
    }


def parse_extracted_cell(cell: dict[str, Any]) -> dict[str, Any]:
    """Convert one raw Gemini OCR cell object into deterministic attendance metrics."""
    raw_text = str(cell.get("raw_text") or "").strip()
    hint = str(cell.get("status_hint") or "").strip().lower()
    in_raw = str(cell.get("in_raw") or "").strip() or None
    out_raw = str(cell.get("out_raw") or "").strip() or None
    lunch_raw = cell.get("explicit_lunch_minutes")
    explicit_lunch = int(lunch_raw) if lunch_raw is not None and str(lunch_raw).strip() != "" else None
    conf = float(cell.get("confidence") if cell.get("confidence") is not None else 0.85)
    note = str(cell.get("note") or "").strip() or None

    raw_low = raw_text.lower()
    if hint == "absent" or (raw_low in ("a", "ab", "absent") and not in_raw):
        calc = compute_attendance_minutes(status="absent")
        return {**calc, "raw_cell_text": raw_text or "A", "confidence": conf, "note": note, "needs_review": conf < 0.70}

    if hint == "paid_holiday":
        calc = compute_attendance_minutes(status="paid_holiday")
        return {**calc, "raw_cell_text": raw_text, "confidence": conf, "note": note, "needs_review": False}

    # Try fallback split of raw_text like "9 to 6" or "9:30 - 8" if in_raw missing
    if not in_raw and raw_text:
        m_range = re.match(r"^\s*([0-9.:]+(?:\s*[ap]m)?)\s*(?:to|-|–)\s*([0-9.:]+(?:\s*[ap]m)?)?\s*$", raw_low)
        if m_range:
            in_raw = m_range.group(1)
            out_raw = m_range.group(2)

    start_hhmm, end_hhmm, _, time_flag = resolve_shift_times(in_raw, out_raw)
    if hint == "incomplete" or (start_hhmm and not end_hhmm):
        calc = compute_attendance_minutes(status="incomplete", start_hhmm=start_hhmm, end_hhmm=None)
        return {
            **calc,
            "raw_cell_text": raw_text,
            "confidence": conf,
            "note": note,
            "needs_review": True,
        }

    if not start_hhmm or not end_hhmm:
        return {
            "attendance_status": "incomplete",
            "start_time_local": None,
            "end_time_local": None,
            "lunch_minutes": 0,
            "worked_minutes": None,
            "extra_minutes": 0,
            "overtime_minutes": 0,
            "raw_cell_text": raw_text,
            "confidence": conf,
            "note": note,
            "needs_review": True,
        }

    calc = compute_attendance_minutes(
        status="present",
        start_hhmm=start_hhmm,
        end_hhmm=end_hhmm,
        explicit_lunch_minutes=explicit_lunch,
    )
    flagged = bool(calc["needs_review"] or time_flag or conf < 0.75 or explicit_lunch is not None or bool(note))
    return {
        **calc,
        "raw_cell_text": raw_text,
        "confidence": conf,
        "note": note,
        "needs_review": flagged,
    }


def _short_time(val: Any) -> str | None:
    if not val:
        return None
    s = str(val).strip()
    return s[:5] if len(s) >= 5 else s


def is_attendance_row_attributed(row: dict[str, Any] | None) -> bool:
    """True if row itself OR any leg in location_splits has been posted to Site Labor COGS."""
    if not row:
        return False
    if row.get("attributed_allocation_id"):
        return True
    for leg in row.get("location_splits") or []:
        if isinstance(leg, dict) and leg.get("allocation_id"):
            return True
    return False


def build_attendance_diff(
    *,
    month: str,
    extracted_columns: list[dict[str, Any]],
    extracted_cells: list[dict[str, Any]],
    existing_rows: list[dict[str, Any]],
    people_rows: list[dict[str, Any]],
    scan_mode: str = "recent_3d",
    reference_day: int | None = None,
) -> dict[str, Any]:
    """Match column headers and diff parsed OCR cells against existing DB rows."""
    year_i, month_i = (int(x) for x in month.split("-"))
    max_days_in_month = calendar.monthrange(year_i, month_i)[1]

    matched_cols: list[dict[str, Any]] = []
    col_by_idx: dict[int, dict[str, Any]] = {}
    for col in extracted_columns:
        cidx = int(col.get("col_index", len(matched_cols)))
        m = match_worker_header(col.get("header_raw"), col.get("header_latin"), people_rows)
        entry = {
            "col_index": cidx,
            "header_raw": str(col.get("header_raw") or ""),
            "header_latin": str(col.get("header_latin") or ""),
            "person_id": m["person_id"],
            "matched_name": m["matched_name"],
            "match_confidence": m["confidence"],
        }
        matched_cols.append(entry)
        col_by_idx[cidx] = entry

    existing_by_key: dict[tuple[str, str], dict[str, Any]] = {
        (str(r["person_id"]), str(r["work_date"])): r
        for r in existing_rows
        if r.get("person_id") and r.get("work_date")
    }
    incomplete_dates: set[str] = {
        str(r["work_date"])
        for r in existing_rows
        if r.get("attendance_status") == "incomplete" and r.get("work_date")
    }

    parsed_days = [
        int(c["day"])
        for c in extracted_cells
        if c.get("day") is not None and 1 <= int(c["day"]) <= max_days_in_month
    ]
    if reference_day is not None:
        anchor_day = min(max(int(reference_day), 1), max_days_in_month)
    elif parsed_days:
        anchor_day = max(parsed_days)
    else:
        anchor_day = datetime.now(IST).day

    recent_dates: set[str] = {
        f"{month}-{d:02d}"
        for d in range(max(1, anchor_day - 2), min(max_days_in_month, anchor_day) + 1)
    }

    new_cells: list[dict[str, Any]] = []
    changed_cells: list[dict[str, Any]] = []
    flagged_cells: list[dict[str, Any]] = []
    skipped_unchanged = 0
    skipped_outside_window = 0
    skipped_locked_attributed = 0

    for raw_cell in extracted_cells:
        day_raw = raw_cell.get("day")
        if day_raw is None:
            continue
        day = int(day_raw)
        if day < 1 or day > max_days_in_month:
            continue
        work_date = f"{month}-{day:02d}"
        cidx = int(raw_cell.get("col_index", -1))
        col_info = col_by_idx.get(cidx)
        if not col_info:
            continue

        parsed = parse_extracted_cell(raw_cell)
        pid = col_info.get("person_id")
        existing = existing_by_key.get((str(pid), work_date)) if pid else None

        in_window = (
            scan_mode == "full_month"
            or work_date in recent_dates
            or work_date in incomplete_dates
        )
        if not in_window:
            skipped_outside_window += 1
            continue

        if is_attendance_row_attributed(existing):
            skipped_locked_attributed += 1
            continue

        # Check if completely blank / unparseable empty cell on paper
        if (
            not parsed.get("raw_cell_text")
            and not parsed.get("start_time_local")
            and parsed.get("attendance_status") not in ("absent", "paid_holiday")
        ):
            continue

        item_payload: dict[str, Any] = {
            "col_index": cidx,
            "header_raw": col_info["header_raw"],
            "header_latin": col_info["header_latin"],
            "person_id": pid,
            "matched_name": col_info["matched_name"],
            "work_date": work_date,
            "day": day,
            "raw_site_note": str(raw_cell.get("raw_site_note") or "").strip() or None,
            **parsed,
        }

        if existing:
            same_status = existing.get("attendance_status") == parsed["attendance_status"]
            same_start = _short_time(existing.get("start_time_local")) == _short_time(parsed.get("start_time_local"))
            same_end = _short_time(existing.get("end_time_local")) == _short_time(parsed.get("end_time_local"))
            same_lunch = int(existing.get("lunch_minutes") or 0) == int(parsed.get("lunch_minutes") or 0)
            if same_status and same_start and same_end and same_lunch:
                skipped_unchanged += 1
                continue
            item_payload["diff_kind"] = "changed"
            item_payload["old"] = {
                "attendance_status": existing.get("attendance_status"),
                "start_time_local": _short_time(existing.get("start_time_local")),
                "end_time_local": _short_time(existing.get("end_time_local")),
                "lunch_minutes": int(existing.get("lunch_minutes") or 0),
                "worked_minutes": existing.get("worked_minutes"),
                "extra_minutes": int(existing.get("extra_minutes") or 0),
                "raw_cell_text": existing.get("raw_cell_text"),
            }
            if parsed["needs_review"]:
                flagged_cells.append(item_payload)
            else:
                changed_cells.append(item_payload)
        else:
            item_payload["diff_kind"] = "flagged" if parsed["needs_review"] else "new"
            if parsed["needs_review"]:
                flagged_cells.append(item_payload)
            else:
                new_cells.append(item_payload)

    return {
        "month": month,
        "scan_mode": scan_mode,
        "anchor_day": anchor_day,
        "columns": matched_cols,
        "unmatched_columns": [c for c in matched_cols if not c.get("person_id")],
        "new_cells": new_cells,
        "changed_cells": changed_cells,
        "flagged_cells": flagged_cells,
        "counts": {
            "new": len(new_cells),
            "changed": len(changed_cells),
            "flagged": len(flagged_cells),
            "skipped_unchanged": skipped_unchanged,
            "skipped_outside_window": skipped_outside_window,
            "skipped_locked_attributed": skipped_locked_attributed,
        },
    }


def format_signed_minutes(minutes: int) -> str:
    sign = "+" if minutes > 0 else ("-" if minutes < 0 else "")
    abs_m = abs(int(minutes))
    hrs, rem = divmod(abs_m, 60)
    if minutes == 0:
        return "0h"
    if rem == 0:
        return f"{sign}{hrs}h"
    if hrs == 0:
        return f"{sign}{rem}m"
    return f"{sign}{hrs}h {rem}m"


def normalize_location_splits(
    raw_splits: list[dict[str, Any]] | None,
    *,
    site_label_by_id: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Sanitize and round multi-location hour split legs for one attendance day."""
    cleaned: list[dict[str, Any]] = []
    label_map = site_label_by_id or {}
    for raw in raw_splits or []:
        if not isinstance(raw, dict):
            continue
        try:
            hrs = round(float(raw.get("hours") or 0), 2)
        except (TypeError, ValueError):
            continue
        if hrs <= 0:
            continue
        pid = str(raw.get("site_project_id") or "").strip() or None
        loc = str(raw.get("site_location") or "").strip()
        if pid and pid in label_map:
            loc = label_map[pid]
        if not loc:
            loc = "site" if pid else "factory"
        cleaned.append(
            {
                "site_location": loc[:120],
                "site_project_id": pid,
                "hours": hrs,
            }
        )
    return cleaned


def compute_worker_monthly_summary(
    people_rows: list[dict[str, Any]],
    attendance_rows: list[dict[str, Any]],
    *,
    month: str,
    include_financials: bool = False,
    allocations: list[dict[str, Any]] | None = None,
    advances_by_pid: dict[str, list[dict[str, Any]]] | None = None,
    include_salaried_nontracked: bool = False,
) -> list[dict[str, Any]]:
    """Aggregate monthly attendance & optional Munim-only wage/advances/COGS totals per worker."""
    adv_map = advances_by_pid or {}
    eligible: list[dict[str, Any]] = []
    for p in people_rows:
        if is_attendance_tracked_person(p):
            eligible.append(p)
            continue
        if include_financials and include_salaried_nontracked:
            if not p.get("is_active", True):
                continue
            if str(p.get("person_type") or "") == "contractor_mistri":
                continue
            pid_str = str(p.get("id") or "")
            if float(p.get("monthly_salary_inr") or 0.0) > 0 or bool(adv_map.get(pid_str)):
                eligible.append(p)

    rows_by_pid: dict[str, list[dict[str, Any]]] = {}
    for r in attendance_rows:
        rows_by_pid.setdefault(str(r.get("person_id")), []).append(r)

    alloc_by_pid: dict[str, list[dict[str, Any]]] = {}
    for a in allocations or []:
        if not a.get("is_undone"):
            alloc_by_pid.setdefault(str(a.get("person_id")), []).append(a)

    summaries: list[dict[str, Any]] = []
    for p in eligible:
        pid = str(p["id"])
        is_tracked = is_attendance_tracked_person(p)
        w_rows = rows_by_pid.get(pid, [])
        days_present = sum(1 for r in w_rows if r.get("attendance_status") == "present")
        paid_holidays = sum(1 for r in w_rows if r.get("attendance_status") == "paid_holiday")
        absent_days = sum(1 for r in w_rows if r.get("attendance_status") == "absent")
        incomplete_days = sum(1 for r in w_rows if r.get("attendance_status") == "incomplete")

        total_worked_minutes = sum(
            int(r.get("worked_minutes") or 0)
            for r in w_rows
            if r.get("attendance_status") in ("present", "paid_holiday")
            and r.get("worked_minutes") is not None
        )
        total_extra_minutes = sum(
            int(r.get("extra_minutes") or 0)
            for r in w_rows
            if r.get("attendance_status") == "present"
        )
        net_effective_days = round(total_worked_minutes / float(STANDARD_WORK_MINUTES), 2)
        extra_label = format_signed_minutes(total_extra_minutes)
        net_hours = round(total_worked_minutes / 60.0, 2)

        wa_att = (
            f"*{p['full_name']}* — Attendance ({month})\n"
            f"• Days Present: *{days_present + paid_holidays}*\n"
            f"• Extra Hours: *{extra_label}*\n"
            f"• Net Effective Days: *{net_effective_days:.2f} days* ({net_hours:.2f} hrs)\n"
            + (f"• Incomplete Out-Time Days: {incomplete_days}\n" if incomplete_days else "")
        ).strip()

        item: dict[str, Any] = {
            "person_id": pid,
            "full_name": p["full_name"],
            "hindi_name": p.get("hindi_name") or None,
            "person_type": p.get("person_type") or "salaried_karigar",
            "role_tags": list(p.get("role_tags") or []),
            "is_attendance_tracked": is_tracked,
            "days_present": days_present,
            "paid_holidays": paid_holidays,
            "absent_days": absent_days,
            "incomplete_days": incomplete_days,
            "total_worked_minutes": total_worked_minutes,
            "total_extra_minutes": total_extra_minutes,
            "extra_hours_label": extra_label,
            "net_hours": net_hours,
            "net_effective_days": net_effective_days,
            "whatsapp_attendance_text": wa_att,
        }

        if include_financials:
            salary = round(float(p.get("monthly_salary_inr") or 0.0), 2)
            hourly_rate = round(salary / 240.0, 2) if salary > 0 else 0.0
            daily_rate = round(salary / 30.0, 2) if salary > 0 else 0.0
            earned_wage = round((total_worked_minutes / 60.0) * (salary / 240.0), 2) if salary > 0 else 0.0

            absent_deduction = (
                round(absent_days * (salary / 30.0), 2) if (is_tracked and salary > 0) else 0.0
            )
            extra_time_pay = (
                round((total_extra_minutes / 60.0) * (salary / 240.0), 2)
                if (is_tracked and salary > 0)
                else 0.0
            )
            gross_payable = (
                round(max(salary - absent_deduction + extra_time_pay, 0.0), 2)
                if salary > 0
                else 0.0
            )
            adv_entries = list(adv_map.get(pid, []))
            advances_paid = round(
                sum(float(a.get("amount_inr") or 0.0) for a in adv_entries),
                2,
            )
            net_payable = round(gross_payable - advances_paid, 2)

            p_allocs = alloc_by_pid.get(pid, [])
            site_cogs = round(sum(float(a.get("total_inr") or 0.0) for a in p_allocs), 2)
            site_days = round(sum(float(a.get("days") or 0.0) for a in p_allocs), 2)
            site_extra_hrs = round(sum(float(a.get("extra_hours") or 0.0) for a in p_allocs), 2)
            remaining_overhead = round(gross_payable - site_cogs, 2)

            fnf_lines = (
                [wa_att] if is_tracked else [f"*{p['full_name']}* — Salary Slip ({month})"]
            )
            fnf_lines.append(
                f"• Monthly Salary: {format_inr(salary)} ({format_inr(hourly_rate)}/hr)"
            )
            if absent_days > 0 and salary > 0:
                fnf_lines.append(
                    f"• Absent ({absent_days}d): -{format_inr(absent_deduction)}"
                )
            if total_extra_minutes != 0 and salary > 0:
                et_sign = "+" if extra_time_pay >= 0 else "-"
                fnf_lines.append(
                    f"• Extra Time ({extra_label}): {et_sign}{format_inr(abs(extra_time_pay))}"
                )
            fnf_lines.append(f"• Gross Payable: {format_inr(gross_payable)}")
            if advances_paid > 0:
                fnf_lines.append(f"• Advances Paid: -{format_inr(advances_paid)}")
            net_prefix = "-" if net_payable < 0 else ""
            fnf_lines.append(
                f"• Net Payable Due: *{net_prefix}{format_inr(abs(net_payable))}*"
            )
            wa_fnf = "\n".join(fnf_lines)

            item.update(
                {
                    "monthly_salary_inr": salary,
                    "hourly_rate_inr": hourly_rate,
                    "daily_rate_inr": daily_rate,
                    "estimated_earned_wage_inr": earned_wage,
                    "absent_deduction_inr": absent_deduction,
                    "extra_time_pay_inr": extra_time_pay,
                    "gross_payable_inr": gross_payable,
                    "advances_paid_inr": advances_paid,
                    "advance_entries": adv_entries,
                    "net_payable_inr": net_payable,
                    "attributed_site_cogs_inr": site_cogs,
                    "attributed_site_days": site_days,
                    "attributed_site_extra_hours": site_extra_hrs,
                    "remaining_factory_overhead_inr": remaining_overhead,
                    "whatsapp_fnf_text": wa_fnf,
                }
            )
        summaries.append(item)
    return summaries


def month_date_bounds(month: str) -> tuple[str, str]:
    """Return half-open ISO date bounds (YYYY-MM-01, next-month YYYY-MM-01) for SQL range filters."""
    year, mon = int(month[:4]), int(month[5:7])
    start = f"{year:04d}-{mon:02d}-01"
    next_year, next_mon = (year + 1, 1) if mon == 12 else (year, mon + 1)
    return start, f"{next_year:04d}-{next_mon:02d}-01"
