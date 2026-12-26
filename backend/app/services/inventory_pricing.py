"""Deterministic Bill/Cash split markup & external freight landed-cost engine (Decimal, paisa-exact)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Any

from app.services.goal_primitives import format_inr

SPLIT_PRESETS: tuple[int, ...] = (100, 60, 50, 40)
_TWO_PLACES = Decimal("0.01")
_FOUR_PLACES = Decimal("0.0001")
_ZERO = Decimal("0.00")


def _d(val: Any) -> Decimal:
    if val in (None, "", False):
        return _ZERO
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError, TypeError):
        return _ZERO


def _q2(val: Any) -> Decimal:
    return _d(val).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _q4(val: Any) -> Decimal:
    return _d(val).quantize(_FOUR_PLACES, rounding=ROUND_HALF_UP)


def normalize_bill_split_pct(val: Any, default: int = 100) -> int:
    """Clamp/validate integer bill split percentage in [1..100]."""
    if val in (None, ""):
        return default
    try:
        pct = int(round(float(val)))
    except (ValueError, TypeError):
        return default
    return pct if 1 <= pct <= 100 else default


def format_split_label(
    bill_split_pct: int | None = None,
    cash_addon_inr: float | None = None,
) -> str:
    """Compact human label: '100% Bill', '50/50', '60/40', or '+₹10,000 Cash'."""
    if cash_addon_inr is not None and float(cash_addon_inr) > 0:
        return f"+{format_inr(float(cash_addon_inr))} Cash"
    pct = normalize_bill_split_pct(bill_split_pct, default=100)
    if pct >= 100:
        return "100% Bill"
    return f"{pct}/{100 - pct}"


def allocate_paisa_proportionally(
    total_inr: Decimal | float | int,
    weights: list[Decimal | float | int],
) -> list[Decimal]:
    """Allocate total_inr across len(weights) buckets using exact paisa largest-remainder rounding."""
    n = len(weights)
    if n == 0:
        return []
    target = _q2(total_inr)
    if target == _ZERO:
        return [_ZERO] * n

    w_decs = [max(_d(w), _ZERO) for w in weights]
    w_sum = sum(w_decs, _ZERO)
    if w_sum <= _ZERO:
        w_decs = [Decimal("1")] * n
        w_sum = Decimal(n)

    target_paisa = int((target * 100).to_integral_value(rounding=ROUND_HALF_UP))
    floors: list[int] = []
    remainders: list[tuple[Decimal, int]] = []
    for idx, w in enumerate(w_decs):
        exact = (Decimal(target_paisa) * w) / w_sum
        fl = int(exact)
        floors.append(fl)
        remainders.append((exact - Decimal(fl), idx))

    leftover = target_paisa - sum(floors)
    if leftover != 0:
        remainders.sort(key=lambda pair: (pair[0], -pair[1]), reverse=True)
        for step in range(abs(leftover)):
            target_idx = remainders[step % n][1]
            floors[target_idx] += 1 if leftover > 0 else -1

    return [(Decimal(p) / Decimal(100)).quantize(_TWO_PLACES) for p in floors]


def _extract_raw_line_basis(ln: dict[str, Any]) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Extract idempotent (qty, raw_taxable, raw_gst, raw_billed_landed) without compounding prior markups."""
    qty = max(_d(ln.get("quantity")), _ZERO)
    if ln.get("raw_billed_landed_inr") is not None:
        raw_billed = _q2(ln.get("raw_billed_landed_inr"))
        raw_gst = _q2(ln.get("raw_gst_inr")) if ln.get("raw_gst_inr") is not None else _ZERO
        if ln.get("raw_taxable_inr") is not None:
            raw_taxable = _q2(ln.get("raw_taxable_inr"))
        else:
            raw_taxable = max(raw_billed - raw_gst, _ZERO)
        return qty, raw_taxable, raw_gst, raw_billed

    has_taxable = ln.get("taxable_amount_inr") not in (None, "")
    has_gst_amt = ln.get("gst_amount_inr") not in (None, "")
    has_gst_pct = ln.get("gst_pct") not in (None, "") and _d(ln.get("gst_pct")) > _ZERO
    has_billed = ln.get("billed_landed_inr") not in (None, "")
    has_total = ln.get("total_inr") not in (None, "")
    has_rate = ln.get("unit_rate_inr") not in (None, "")

    if has_taxable:
        raw_taxable = _q2(ln["taxable_amount_inr"])
        if has_billed:
            raw_billed = _q2(ln["billed_landed_inr"])
        elif has_total:
            raw_billed = _q2(ln["total_inr"])
        elif has_gst_amt:
            raw_billed = _q2(raw_taxable + _q2(ln["gst_amount_inr"]))
        elif has_gst_pct:
            raw_billed = _q2(raw_taxable + _q2(raw_taxable * _d(ln["gst_pct"]) / Decimal("100")))
        else:
            raw_billed = raw_taxable
        raw_gst = _q2(ln["gst_amount_inr"]) if has_gst_amt else max(raw_billed - raw_taxable, _ZERO)
        return qty, raw_taxable, raw_gst, raw_billed

    if has_gst_pct and has_rate and not has_billed and not has_total:
        raw_taxable = _q2(qty * _d(ln["unit_rate_inr"]))
        raw_gst = _q2(raw_taxable * _d(ln["gst_pct"]) / Decimal("100"))
        raw_billed = _q2(raw_taxable + raw_gst)
        return qty, raw_taxable, raw_gst, raw_billed

    if has_billed:
        raw_billed = _q2(ln["billed_landed_inr"])
    elif has_total:
        raw_billed = _q2(ln["total_inr"])
    elif has_rate:
        raw_billed = _q2(qty * _d(ln["unit_rate_inr"]))
    else:
        raw_billed = _ZERO

    if has_gst_amt:
        raw_gst = _q2(ln["gst_amount_inr"])
    elif has_gst_pct:
        divisor = Decimal("1") + (_d(ln["gst_pct"]) / Decimal("100"))
        raw_taxable = (raw_billed / divisor).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
        raw_gst = max(raw_billed - raw_taxable, _ZERO)
        return qty, raw_taxable, raw_gst, raw_billed
    else:
        raw_gst = _ZERO

    raw_taxable = max(raw_billed - raw_gst, _ZERO)
    return qty, raw_taxable, raw_gst, raw_billed


def _compute_precise_unit_rate(total: Decimal, qty: Decimal) -> float:
    """Return 2dp unit rate if exact, else 4dp so Zoho quantity * rate stays paisa-accurate."""
    if qty <= _ZERO:
        return 0.0
    r2 = (total / qty).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
    if _q2(qty * r2) == total:
        return float(r2)
    return float((total / qty).quantize(_FOUR_PLACES, rounding=ROUND_HALF_UP))


def recalculate_inventory_lines(
    lines: list[dict[str, Any]],
    *,
    bill_split_pct: int | None = None,
    cash_addon_inr: float | None = None,
    external_freight_inr: float | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Apply split markup (on pre-GST taxable) + external freight across ALL lines (idempotent)."""
    eff_pct = normalize_bill_split_pct(bill_split_pct, default=100)
    use_cash_override = cash_addon_inr is not None and _q2(cash_addon_inr) > _ZERO
    eff_cash_override = _q2(cash_addon_inr) if use_cash_override else None
    eff_freight = max(_q2(external_freight_inr or 0), _ZERO)

    bases = [_extract_raw_line_basis(ln) for ln in lines]
    taxables = [b[1] for b in bases]
    gsts = [b[2] for b in bases]
    billeds = [b[3] for b in bases]

    if use_cash_override and eff_cash_override is not None:
        cash_weights = taxables if sum(taxables, _ZERO) > _ZERO else billeds
        cash_addons = allocate_paisa_proportionally(eff_cash_override, cash_weights)
    elif eff_pct < 100:
        bill_d = Decimal(eff_pct)
        cash_d = Decimal(100 - eff_pct)
        cash_addons = [
            ((tx * cash_d) / bill_d).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
            for tx in taxables
        ]
    else:
        cash_addons = [_ZERO] * len(lines)

    supplier_totals = [_q2(b + c) for b, c in zip(billeds, cash_addons)]
    freight_shares = (
        allocate_paisa_proportionally(eff_freight, supplier_totals)
        if eff_freight > _ZERO
        else [_ZERO] * len(lines)
    )

    updated: list[dict[str, Any]] = []
    sum_taxable = _ZERO
    sum_gst = _ZERO
    sum_billed = _ZERO
    sum_cash = _ZERO
    sum_supplier = _ZERO
    sum_freight = _ZERO
    sum_final = _ZERO

    for idx, ln in enumerate(lines):
        qty, raw_tx, raw_gst, raw_billed = bases[idx]
        cash_i = cash_addons[idx]
        sup_i = supplier_totals[idx]
        frt_i = freight_shares[idx]
        fin_i = _q2(sup_i + frt_i)

        final_rate = _q2(fin_i / qty) if qty > _ZERO else _ZERO
        sup_rate = _compute_precise_unit_rate(sup_i, qty)

        out_ln = {
            **ln,
            "raw_taxable_inr": float(raw_tx),
            "raw_gst_inr": float(raw_gst),
            "raw_billed_landed_inr": float(raw_billed),
            "cash_addon_inr": float(cash_i),
            "supplier_line_total_inr": float(sup_i),
            "supplier_unit_rate_inr": sup_rate,
            "external_freight_share_inr": float(frt_i),
            "total_inr": float(fin_i),
            "unit_rate_inr": float(final_rate),
        }
        updated.append(out_ln)

        if not ln.get("excluded"):
            sum_taxable += raw_tx
            sum_gst += raw_gst
            sum_billed += raw_billed
            sum_cash += cash_i
            sum_supplier += sup_i
            sum_freight += frt_i
            sum_final += fin_i

    has_split = bool(use_cash_override or eff_pct < 100 or sum_cash > _ZERO)
    summary = {
        "bill_split_pct": eff_pct,
        "cash_addon_override_inr": float(eff_cash_override) if eff_cash_override is not None else None,
        "taxable_total_inr": float(_q2(sum_taxable)),
        "gst_total_inr": float(_q2(sum_gst)),
        "billed_total_inr": float(_q2(sum_billed)),
        "cash_addon_total_inr": float(_q2(sum_cash)),
        "supplier_bill_total_inr": float(_q2(sum_supplier)),
        "external_freight_total_inr": float(_q2(sum_freight)),
        "external_freight_input_inr": float(eff_freight),
        "final_landed_total_inr": float(_q2(sum_final)),
        "has_split": has_split,
        "has_external_freight": bool(eff_freight > _ZERO or sum_freight > _ZERO),
        "split_label": format_split_label(eff_pct, float(eff_cash_override) if eff_cash_override is not None else None),
    }
    return updated, summary


def build_split_summary_note(summary: dict[str, Any]) -> str:
    """Build compact Zoho note stamping billed + cash breakdown when split billing is active."""
    if not summary.get("has_split"):
        return ""
    lbl = summary.get("split_label") or format_split_label(
        summary.get("bill_split_pct"), summary.get("cash_addon_override_inr")
    )
    billed = format_inr(float(summary.get("billed_total_inr") or 0))
    cash = format_inr(float(summary.get("cash_addon_total_inr") or 0))
    return f"[{lbl} split: Bill {billed} + Cash {cash}]"


def build_movement_pricing_breakdown(
    line: dict[str, Any],
    *,
    bill_split_pct: int | None = None,
    cash_addon_override_inr: float | None = None,
    freight_mode: str | None = None,
    freight_account_name: str | None = None,
    freight_zoho_id: str | None = None,
    freight_zoho_type: str | None = None,
    freight_zoho_ref: str | None = None,
) -> dict[str, Any] | None:
    """Return compact audit dict for inventory_movements.metadata when split/freight/GST is active."""
    cash_i = float(_q2(line.get("cash_addon_inr") or 0))
    frt_i = float(_q2(line.get("external_freight_share_inr") or 0))
    gst_i = float(_q2(line.get("raw_gst_inr") or 0))
    pct = normalize_bill_split_pct(bill_split_pct, default=100)
    if cash_i <= 0 and frt_i <= 0 and pct >= 100 and gst_i <= 0:
        return None
    out: dict[str, Any] = {
        "bill_split_pct": pct,
        "split_label": format_split_label(pct, cash_addon_override_inr),
        "billed_taxable_inr": float(_q2(line.get("raw_taxable_inr") or 0)),
        "billed_gst_inr": gst_i,
        "billed_landed_inr": float(_q2(line.get("raw_billed_landed_inr") or line.get("total_inr") or 0)),
        "cash_addon_inr": cash_i,
        "supplier_bill_inr": float(_q2(line.get("supplier_line_total_inr") or line.get("total_inr") or 0)),
        "external_freight_inr": frt_i,
    }
    if frt_i > 0 and freight_mode:
        out["freight_mode"] = freight_mode
    if freight_account_name:
        out["freight_account_name"] = freight_account_name
    if freight_zoho_id:
        out["freight_zoho_txn_id"] = freight_zoho_id
    if freight_zoho_type:
        out["freight_zoho_txn_type"] = freight_zoho_type
    if freight_zoho_ref:
        out["freight_zoho_reference_number"] = freight_zoho_ref
    return out


def lookup_vendor_default_split_pct(
    sb: Any,
    *,
    vendor_id: str | None = None,
    vendor_name: str | None = None,
) -> int:
    """Read-only Supabase lookup for vendor default_bill_split_pct (zero Zoho calls, zero vendor creation)."""
    if sb is None:
        return 100
    try:
        if vendor_id:
            rows = (
                sb.table("vendors")
                .select("default_bill_split_pct")
                .eq("id", str(vendor_id))
                .limit(1)
                .execute()
                .data
                or []
            )
            if rows:
                return normalize_bill_split_pct(rows[0].get("default_bill_split_pct"), default=100)

        clean_name = str(vendor_name or "").strip()
        if not clean_name:
            return 100
        all_vendors = (
            sb.table("vendors")
            .select("id,canonical_name,aliases,default_bill_split_pct,is_active")
            .eq("is_active", True)
            .execute()
            .data
            or []
        )
        low = clean_name.lower()
        for v in all_vendors:
            names = [
                str(v.get("canonical_name") or "").strip().lower(),
                *(str(a).strip().lower() for a in (v.get("aliases") or []) if str(a).strip()),
            ]
            if any(nm == low for nm in names if nm):
                return normalize_bill_split_pct(v.get("default_bill_split_pct"), default=100)
        from app.services.agent_core.smart_ap import fuzzy_match_vendor

        hit = fuzzy_match_vendor(sb, clean_name)
        if hit:
            hit_id = str(hit.get("id") or "")
            for v in all_vendors:
                if str(v.get("id") or "") == hit_id:
                    return normalize_bill_split_pct(v.get("default_bill_split_pct"), default=100)
    except Exception:
        return 100
    return 100


_FULL_BILL_RE = re.compile(
    r"\b(?:full\s+bill|no\s+split|100\s*%|100\s*[-/]\s*0|pakka\s+only|bill\s+only)\b",
    re.IGNORECASE,
)
_CASH_ADDON_RE = re.compile(
    r"(?:\+\s*(?:₹|rs\.?\s*)?(\d+(?:,\d+)*(?:\.\d+)?)\s*(k|lakh|lac)?\s*cash\b"
    r"|\bcash\s+(?:addon|add-on|extra|markup)\s*(?:of\s*)?(?:₹|rs\.?\s*)?(\d+(?:,\d+)*(?:\.\d+)?)\s*(k|lakh|lac)?\b)",
    re.IGNORECASE,
)
_RATIO_PAIR_RE = re.compile(r"(?<!\d)(\d{1,2})\s*[-/:]\s*(\d{1,2})(?!\d)")
_BILL_PCT_ONLY_RE = re.compile(r"(?<!\d)(\d{1,3})\s*%\s*bill\b", re.IGNORECASE)
_CASH_PCT_ONLY_RE = re.compile(r"(?<!\d)(\d{1,2})\s*%\s*cash\b", re.IGNORECASE)


def _scale_amount(num_raw: str, suffix: str | None) -> float:
    val = float(num_raw.replace(",", ""))
    suf = (suffix or "").lower()
    if suf == "k":
        val *= 1000.0
    elif suf in ("lakh", "lac"):
        val *= 100000.0
    return round(val, 2)


def parse_split_spec_from_text(text: str | None) -> dict[str, Any] | None:
    """Parse bill/cash split cues ('50-50', '60/40', 'full bill', '+10000 cash', '60% bill')."""
    txt = str(text or "").strip()
    if not txt:
        return None
    if _FULL_BILL_RE.search(txt):
        return {"bill_split_pct": 100, "cash_addon_inr": None}
    m_cash = _CASH_ADDON_RE.search(txt)
    if m_cash:
        num = m_cash.group(1) or m_cash.group(3)
        suf = m_cash.group(2) or m_cash.group(4)
        amt = _scale_amount(num, suf)
        if amt > 0:
            return {"bill_split_pct": 100, "cash_addon_inr": amt}
    for m_pair in _RATIO_PAIR_RE.finditer(txt):
        a, b = int(m_pair.group(1)), int(m_pair.group(2))
        if a + b == 100 and 1 <= a <= 99:
            return {"bill_split_pct": a, "cash_addon_inr": None}
    m_bp = _BILL_PCT_ONLY_RE.search(txt)
    if m_bp:
        pct = int(m_bp.group(1))
        if 1 <= pct <= 100:
            return {"bill_split_pct": pct, "cash_addon_inr": None}
    m_cp = _CASH_PCT_ONLY_RE.search(txt)
    if m_cp:
        cp = int(m_cp.group(1))
        if 1 <= cp <= 99:
            return {"bill_split_pct": 100 - cp, "cash_addon_inr": None}
    return None


_EXPLICIT_NO_FREIGHT_RE = re.compile(
    r"^(?:no\s+(?:freight|bhada|bhaada|tempo|cartage)|zero\s+(?:freight|bhada)|"
    r"freight\s*(?:is|=|:)?\s*0|bhada\s*(?:is|=|:)?\s*0)$",
    re.IGNORECASE,
)
_BARE_NO_FREIGHT_RE = re.compile(r"^(?:0|nahi|no|none|skip)$", re.IGNORECASE)
_NO_FREIGHT_INLINE_RE = re.compile(
    r"\b(?:no\s+(?:freight|bhada|bhaada|cartage)|zero\s+(?:freight|bhada)|bina\s+(?:bhada|bhaada|freight))\b",
    re.IGNORECASE,
)
_ALREADY_LOGGED_RE = re.compile(
    r"\b(?:already\s+(?:logged|paid|added|entered|booked)|pehle\s+(?:se\s+)?(?:daal|dal|log|pay)|prior\s+entry)\b",
    re.IGNORECASE,
)
_FREIGHT_KEYWORD_RE = re.compile(
    r"\b(?:freight|bhada|bhaada|tempo|cartage|transport|pickup|delivery\s+charge|loading\s+charge)\b",
    re.IGNORECASE,
)
_FREIGHT_KW_AMT_RE = re.compile(
    r"\b(?:freight|bhada|bhaada|tempo|cartage|delivery|transport)\s*(?:is|=|:|-)?\s*(?:₹|rs\.?\s*)?(\d+(?:,\d+)*(?:\.\d+)?)\s*(k)?",
    re.IGNORECASE,
)
_AMT_FREIGHT_KW_RE = re.compile(
    r"(?:₹|rs\.?\s*)?(\d+(?:,\d+)*(?:\.\d+)?)\s*(k)?\s*(?:pickup\s+)?(?:freight|bhada|bhaada|tempo|cartage)\b",
    re.IGNORECASE,
)
_LEADING_AMT_RE = re.compile(
    r"^\s*(?:₹|rs\.?\s*)?(\d+(?:,\d+)*(?:\.\d+)?)\s*(k)?\b",
    re.IGNORECASE,
)
_STANDALONE_AMT_RE = re.compile(
    r"(?<![\w/-])(?:₹|rs\.?\s*)?(\d+(?:,\d+)*(?:\.\d+)?)\s*(k)?(?![\w/-])",
    re.IGNORECASE,
)
_BENIGN_FILLER_WORDS = frozenset({
    "paid", "by", "via", "from", "in", "se", "me", "mein", "diya", "de",
    "hai", "h", "rs", "inr", "rupees", "rupaye", "only", "just",
    "cash", "wallet", "bank", "galla", "account", "ac", "a/c",
})


def _strip_matched_account_and_fillers(
    text: str,
    acc: dict[str, Any] | None,
    *,
    include_freight_kw: bool = False,
) -> str:
    """Remove already-logged phrases, matched payment account tokens, and benign fillers; return leftover words."""
    rem = str(text or "").lower()
    rem = _ALREADY_LOGGED_RE.sub(" ", rem)
    if include_freight_kw:
        rem = _FREIGHT_KEYWORD_RE.sub(" ", rem)
    if acc:
        keys = [
            str(acc.get("display_name") or "").strip().lower(),
            str(acc.get("code") or "").strip().lower().replace("_", " "),
            *(str(al).strip().lower() for al in (acc.get("aliases") or []) if str(al).strip()),
        ]
        for k in sorted((k for k in keys if k), key=len, reverse=True):
            rem = re.sub(rf"\b{re.escape(k)}\b", " ", rem)
    rem = re.sub(r"\ba/c\b", " ", rem)
    leftover = [tok for tok in re.findall(r"[a-z0-9]+", rem) if tok not in _BENIGN_FILLER_WORDS]
    return " ".join(leftover)


def _match_payment_account_in_text(sb: Any, text: str) -> dict[str, Any] | None:
    if sb is None or not text:
        return None
    low = text.lower()
    accounts = (
        sb.table("payment_accounts")
        .select("id,code,display_name,aliases,is_active")
        .eq("is_active", True)
        .execute()
        .data
        or []
    )
    matches: list[tuple[int, dict[str, Any]]] = []
    for a in accounts:
        keys = [
            str(a.get("display_name") or "").strip().lower(),
            str(a.get("code") or "").strip().lower().replace("_", " "),
            *(str(al).strip().lower() for al in (a.get("aliases") or []) if str(al).strip()),
        ]
        for k in keys:
            if not k or len(k) < 3:
                continue
            if re.search(rf"\b{re.escape(k)}\b", low):
                matches.append((len(k), a))
    if not matches:
        # Common short alias fallback for wallets/cash
        if re.search(r"\bcash\b", low):
            hit = next((a for a in accounts if "cash" in str(a.get("code") or "").lower()), None)
            if hit:
                return hit
        return None
    matches.sort(key=lambda pair: pair[0], reverse=True)
    return matches[0][1]


def parse_freight_account_reply_from_text(
    sb: Any,
    text: str | None,
    *,
    is_opening: bool = False,
    strict_short: bool = False,
) -> dict[str, Any] | None:
    """Parse step-2 payment account or 'already logged' reply when freight amount is already known."""
    if is_opening:
        return None
    txt = str(text or "").strip()
    if not txt:
        return None
    if strict_short and _STANDALONE_AMT_RE.search(txt):
        return None
    if _ALREADY_LOGGED_RE.search(txt):
        if strict_short and _strip_matched_account_and_fillers(txt, None, include_freight_kw=True):
            return None
        return {
            "freight_mode": "already_logged",
            "freight_payment_account_code": None,
            "freight_payment_account_id": None,
            "freight_checked": True,
        }
    acc = _match_payment_account_in_text(sb, txt)
    if acc is None:
        return None
    if strict_short and _strip_matched_account_and_fillers(txt, acc, include_freight_kw=True):
        return None
    return {
        "freight_mode": "paid_now",
        "freight_payment_account_code": str(acc["code"]),
        "freight_payment_account_id": str(acc["id"]),
        "freight_checked": True,
    }


def parse_freight_reply_from_text(
    sb: Any,
    text: str | None,
    *,
    is_opening: bool = False,
    allow_bare_amount: bool = False,
    strict_bare_amount: bool = False,
) -> dict[str, Any] | None:
    """Parse external freight cues ('no freight', '800 cash', '1200 Rohit wallet', '800 already logged')."""
    txt = str(text or "").strip()
    if not txt:
        return None
    # Remove any split pattern first so '60-40' isn't misread as bare amount 60.
    stripped_for_amt = _RATIO_PAIR_RE.sub(" ", txt)
    stripped_for_amt = _CASH_ADDON_RE.sub(" ", stripped_for_amt)
    stripped_for_amt = _BILL_PCT_ONLY_RE.sub(" ", stripped_for_amt)
    stripped_for_amt = _CASH_PCT_ONLY_RE.sub(" ", stripped_for_amt)
    stripped_for_amt = stripped_for_amt.strip(" ,.;:")

    if (
        _EXPLICIT_NO_FREIGHT_RE.match(stripped_for_amt)
        or _NO_FREIGHT_INLINE_RE.search(txt)
        or (allow_bare_amount and _BARE_NO_FREIGHT_RE.match(stripped_for_amt))
    ):
        return {"external_freight_inr": 0.0, "freight_checked": True, "freight_mode": None}

    amt: float | None = None
    matched_bare = False
    bare_remainder = ""
    m1 = _FREIGHT_KW_AMT_RE.search(txt)
    m2 = _AMT_FREIGHT_KW_RE.search(txt)
    if m1:
        amt = _scale_amount(m1.group(1), m1.group(2))
    elif m2:
        amt = _scale_amount(m2.group(1), m2.group(2))
    elif _FREIGHT_KEYWORD_RE.search(stripped_for_amt):
        standalone_hits = list(_STANDALONE_AMT_RE.finditer(stripped_for_amt))
        if len(standalone_hits) == 1:
            amt = _scale_amount(standalone_hits[0].group(1), standalone_hits[0].group(2))
    elif allow_bare_amount:
        m3 = _LEADING_AMT_RE.match(stripped_for_amt)
        if m3:
            amt = _scale_amount(m3.group(1), m3.group(2))
            matched_bare = True
            bare_remainder = stripped_for_amt[m3.end():]

    if amt is None:
        return None
    if amt <= 0:
        return {"external_freight_inr": 0.0, "freight_checked": True, "freight_mode": None}

    if matched_bare and strict_bare_amount:
        acc_check = None if is_opening else _match_payment_account_in_text(sb, txt)
        if _strip_matched_account_and_fillers(bare_remainder, acc_check):
            return None
    else:
        acc_check = None

    if is_opening:
        return {
            "external_freight_inr": amt,
            "freight_checked": True,
            "freight_mode": "opening_only",
        }
    if _ALREADY_LOGGED_RE.search(txt):
        return {
            "external_freight_inr": amt,
            "freight_checked": True,
            "freight_mode": "already_logged",
            "freight_payment_account_code": None,
            "freight_payment_account_id": None,
        }

    acc = acc_check if matched_bare and strict_bare_amount else _match_payment_account_in_text(sb, txt)
    out: dict[str, Any] = {
        "external_freight_inr": amt,
        "freight_checked": True,
        "freight_mode": "paid_now",
    }
    if acc:
        out["freight_payment_account_code"] = str(acc["code"])
        out["freight_payment_account_id"] = str(acc["id"])
    return out


async def push_freight_or_rollback_primary(
    sb: Any,
    *,
    mode: str,
    pricing_summary: dict[str, Any],
    prepared: list[dict[str, Any]],
    zoho_res: dict[str, Any],
    reference_number: str,
    freight_mode: str | None,
    freight_payment_account_id: str | None,
    vendor_name: str,
    invoice_no: str | None,
    txn_date: str | None,
    notes: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None]:
    """Push linked external freight after primary Zoho write; roll back primary if freight fails."""
    from app.services import zoho

    ext_frt = float(pricing_summary.get("external_freight_total_inr") or 0)
    if mode in ("opening_balance", "rate_pending") or ext_frt <= 0:
        return None, None, None
    f_mode = (freight_mode or "paid_now").strip().lower()
    if f_mode not in ("paid_now", "already_logged"):
        f_mode = "paid_now"
    f_acc_name: str | None = None
    if f_mode == "paid_now" and freight_payment_account_id:
        acc_rows = (
            sb.table("payment_accounts")
            .select("display_name")
            .eq("id", freight_payment_account_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if acc_rows:
            f_acc_name = str(acc_rows[0].get("display_name") or "") or None

    frt_res = await zoho.push_inventory_external_freight_to_zoho(
        sb,
        freight_mode=f_mode,
        freight_amount_inr=ext_frt,
        lines=prepared,
        reference_number=reference_number,
        payment_account_id=freight_payment_account_id if f_mode == "paid_now" else None,
        vendor_name=vendor_name,
        invoice_no=invoice_no,
        txn_date=txn_date,
        notes=notes,
    )
    if not frt_res.get("ok"):
        if zoho_res.get("zoho_id") and not zoho_res.get("stubbed") and not zoho_res.get("deduped"):
            await zoho.delete_zoho_financial_entry(
                zoho_id=str(zoho_res["zoho_id"]),
                zoho_type=str(zoho_res.get("zoho_type") or "bill_open"),
            )
        return None, frt_res, f_acc_name
    return frt_res, None, f_acc_name


def attach_pricing_and_freight_meta(
    mov_meta: dict[str, Any],
    line: dict[str, Any],
    *,
    pricing_summary: dict[str, Any],
    freight_mode: str | None,
    freight_account_name: str | None,
    freight_zoho_res: dict[str, Any] | None,
) -> dict[str, Any]:
    """Attach compact pricing_breakdown and top-level freight Zoho IDs onto movement metadata."""
    frt_id = (freight_zoho_res or {}).get("zoho_id")
    frt_type = (freight_zoho_res or {}).get("zoho_type")
    frt_ref = (freight_zoho_res or {}).get("reference_number")
    bd = build_movement_pricing_breakdown(
        line,
        bill_split_pct=pricing_summary.get("bill_split_pct"),
        cash_addon_override_inr=pricing_summary.get("cash_addon_override_inr"),
        freight_mode=freight_mode,
        freight_account_name=freight_account_name,
        freight_zoho_id=frt_id,
        freight_zoho_type=frt_type,
        freight_zoho_ref=frt_ref,
    )
    if bd:
        mov_meta["pricing_breakdown"] = bd
    if frt_id:
        mov_meta["freight_zoho_txn_id"] = frt_id
    if frt_type:
        mov_meta["freight_zoho_txn_type"] = frt_type
    if frt_ref:
        mov_meta["freight_zoho_reference_number"] = frt_ref
    return mov_meta
