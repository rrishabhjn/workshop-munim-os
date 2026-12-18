"""Smart AP bill matching, fuzzy vendor dedup, customer-vs-vendor & site-expense guards, and bill fallbacks."""

from __future__ import annotations

from difflib import SequenceMatcher
import json
import re
from typing import Any

from app.services import zoho
from app.services.goal_primitives import normalize_or_infer_expense_category

_CORP_SUFFIX_WORDS = frozenset({"pvt", "private", "ltd", "limited", "llp", "co", "company"})
_HONORIFIC_RE = re.compile(r"\b(?:ji|sir|madam|mam|bhai|bhaiya|customer|site)\b", re.IGNORECASE)
_SALARY_EXPLICIT_RE = re.compile(
    r"\b(?:salary|salaries|tankhwah|tankha|pagar|wages|wage|dihadi|fnf|bonus|salary\s+advance)\b",
    re.IGNORECASE,
)
_SITE_EXPENSE_CUE_RE = re.compile(
    r"\b(?:site\s+expenses?|site\s+kharcha|for\s+.*\bsite\b|food|nashta|khana|tea|chai|"
    r"transport|freight|bhada|fuel|diesel|petrol|auto|tempo|glass|material|hardware|cnc|ply|laminate)\b",
    re.IGNORECASE,
)
_EXPLICIT_SITE_PHRASE_RE = re.compile(
    r"\b(?:site\s+expenses?|site\s+kharcha|for\s+.*\bsite\b)\b",
    re.IGNORECASE,
)


def _norm_vendor_str(raw: str, *, strip_corp: bool = False) -> str:
    toks = re.findall(r"[a-z0-9]+", (raw or "").lower())
    if strip_corp:
        stripped = [t for t in toks if t not in _CORP_SUFFIX_WORDS]
        if stripped:
            toks = stripped
    return " ".join(toks)


def _norm_customer_str(raw: str) -> str:
    no_paren = re.sub(r"\([^)]*\)", " ", (raw or ""))
    no_hon = _HONORIFIC_RE.sub(" ", no_paren)
    return " ".join(re.findall(r"[a-z0-9]+", no_hon.lower()))


def fuzzy_match_vendor(sb: Any, raw_name: str | None) -> dict[str, Any] | None:
    """Fuzzy-match a vendor name typo (e.g. 'Universal Sharpining') at >=0.85 with >=0.03 margin."""
    if sb is None or not raw_name:
        return None
    q_full = _norm_vendor_str(raw_name, strip_corp=False)
    q_corp = _norm_vendor_str(raw_name, strip_corp=True)
    if len(q_full) < 5:
        return None

    try:
        vendors = (
            sb.table("vendors")
            .select("id,canonical_name,aliases,specialty,zoho_contact_id,is_active")
            .eq("is_active", True)
            .execute()
            .data
            or []
        )
    except Exception:
        return None

    scored: list[tuple[float, dict[str, Any]]] = []
    for v in vendors:
        if v.get("is_active") is False:
            continue
        names = [
            str(v.get("canonical_name") or "").strip(),
            *(str(a).strip() for a in (v.get("aliases") or []) if str(a).strip()),
        ]
        best_for_v = 0.0
        for nm in names:
            c_full = _norm_vendor_str(nm, strip_corp=False)
            c_corp = _norm_vendor_str(nm, strip_corp=True)
            if len(c_full) < 5:
                continue
            r1 = SequenceMatcher(None, q_full, c_full).ratio()
            r2 = SequenceMatcher(None, q_corp, c_corp).ratio() if (len(q_corp) >= 5 and len(c_corp) >= 5) else 0.0
            best_for_v = max(best_for_v, r1, r2)
        if best_for_v >= 0.85:
            scored.append((best_for_v, v))

    if not scored:
        return None
    scored.sort(key=lambda pair: pair[0], reverse=True)
    best_score, best_vendor = scored[0]
    if len(scored) >= 2 and (best_score - scored[1][0]) < 0.03:
        return None
    return best_vendor


def fuzzy_match_vendor_into_slots(sb: Any, slots: dict[str, Any]) -> bool:
    """Resolve vendor_id via fuzzy_match_vendor when exact/token vendor matching missed."""
    op = str(slots.get("operation_kind") or "")
    if op not in ("expense", "vendor_payment", "supplier_draft_bill", "inventory_load"):
        return False
    if (
        slots.get("vendor_id")
        or slots.get("person_id")
        or slots.get("matched_customer_as_site")
        or slots.get("is_generic_expense_label")
    ):
        return False
    party = str(slots.get("party_name") or "").strip()
    hit = fuzzy_match_vendor(sb, party)
    if not hit:
        return False
    cname = str(hit.get("canonical_name") or party).strip()
    slots["vendor_id"] = str(hit["id"])
    if hit.get("zoho_contact_id"):
        slots["zoho_contact_id"] = str(hit["zoho_contact_id"])
    slots["party_name"] = cname
    slots["is_new_payee"] = False
    if party.lower() != cname.lower():
        notes = str(slots.get("notes") or "").strip()
        via_txt = f"via {party}"
        if via_txt.lower() not in notes.lower():
            slots["notes"] = f"{via_txt}; {notes}".strip("; ") if notes else via_txt
    return True


def guard_customer_not_vendor(
    sb: Any,
    *,
    op: str,
    slots: dict[str, Any],
) -> dict[str, Any]:
    """Prevent a known customer/alias (e.g. 'Ambure Ji') from becoming a New Vendor even if project_id is set."""
    out = dict(slots)
    if sb is None or op not in ("expense", "supplier_draft_bill", "vendor_payment"):
        return out
    if out.get("vendor_id") or out.get("person_id") or out.get("is_generic_expense_label"):
        return out
    party = str(out.get("party_name") or out.get("full_name") or "").strip()
    q_norm = _norm_customer_str(party)
    if len(q_norm) < 3:
        return out

    try:
        custs = (
            sb.table("customers")
            .select("id,full_name,area_landmark,aliases,zoho_contact_id,is_active")
            .execute()
            .data
            or []
        )
    except Exception:
        return out

    hits: list[dict[str, Any]] = []
    for c in custs:
        if c.get("is_active") is False:
            continue
        names = [str(c.get("full_name") or "").strip(), *(str(a).strip() for a in (c.get("aliases") or []) if str(a).strip())]
        for nm in names:
            nm_low = nm.lower()
            c_norm = _norm_customer_str(nm)
            if nm_low == party.lower() or (c_norm and c_norm == q_norm):
                hits.append(c)
                break

    if len(hits) != 1:
        return out
    mc = hits[0]
    out["vendor_id"] = None
    out["zoho_contact_id"] = mc.get("zoho_contact_id")
    out["is_new_payee"] = False
    out["matched_customer_as_site"] = True
    out["customer_id"] = out.get("customer_id") or mc["id"]
    return out


def apply_site_expense_override(
    sb: Any,
    *,
    op: str,
    slots: dict[str, Any],
    user_text: str | None,
    heard_transcript: str | None,
) -> dict[str, Any]:
    """Reclassify 'paid <karigar> for <site> expenses' from salary_wages into site expense."""
    out = dict(slots)
    if sb is None or op != "expense":
        return out
    if out.get("vendor_id"):
        return out

    party = str(out.get("party_name") or "").strip()
    pid = out.get("person_id")
    if not pid and not party:
        return out

    try:
        people = (
            sb.table("people")
            .select("id,full_name,person_type,aliases,payout_aliases,is_active")
            .eq("is_active", True)
            .execute()
            .data
            or []
        )
    except Exception:
        return out

    matched_person: dict[str, Any] | None = None
    if pid:
        matched_person = next((p for p in people if str(p.get("id")) == str(pid)), None)
    if not matched_person and party:
        p_low = party.lower()
        p_clean = _norm_customer_str(party)
        for p in people:
            names = [
                str(p.get("full_name") or "").strip(),
                *(str(a).strip() for a in (p.get("aliases") or []) if str(a).strip()),
                *(str(pa).strip() for pa in (p.get("payout_aliases") or []) if str(pa).strip()),
            ]
            if any(n.lower() == p_low or (p_clean and _norm_customer_str(n) == p_clean) for n in names if n):
                matched_person = p
                break

    if not matched_person or str(matched_person.get("person_type") or "") != "salaried_karigar":
        return out

    user_cues = " ".join(str(x).strip() for x in (user_text, heard_transcript) if x and str(x).strip())
    notes_cues = str(out.get("notes") or "").strip()
    cues_blob = " ".join(x for x in (user_cues, notes_cues) if x)
    salary_check_txt = user_cues or notes_cues
    if not cues_blob or _SALARY_EXPLICIT_RE.search(salary_check_txt):
        return out

    has_site_context = bool(out.get("project_id") or out.get("customer_id") or _EXPLICIT_SITE_PHRASE_RE.search(cues_blob))
    has_exp_cue = bool(_SITE_EXPENSE_CUE_RE.search(cues_blob))
    if not (has_site_context and has_exp_cue):
        return out

    inferred = normalize_or_infer_expense_category(None, out.get("notes"), user_text, heard_transcript)
    if inferred == "salary_wages":
        inferred = "other_expense"
    out["expense_category"] = inferred
    person_name = str(matched_person.get("full_name") or party).strip()
    notes_txt = str(out.get("notes") or "").strip()
    if person_name and person_name.lower() not in notes_txt.lower():
        out["notes"] = f"via {person_name}; {notes_txt}".strip("; ") if notes_txt else f"via {person_name}"
    raw_title = str(out.get("summary_title") or "").strip()
    if raw_title and (
        _SALARY_EXPLICIT_RE.search(raw_title)
        or (person_name and person_name.lower() in raw_title.lower())
    ):
        pcode = str(out.get("project_code") or "").strip()
        out["summary_title"] = f"Site Expense ({pcode})" if pcode else "Site Expense"
    out["person_id"] = None
    out["party_name"] = ""
    out["zoho_contact_id"] = None
    out["is_new_payee"] = False
    out["is_generic_expense_label"] = True
    return out


async def apply_smart_ap_matching(
    sb: Any,
    *,
    op: str,
    slots: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """Auto-stage vendor payouts as vendor_payment (FIFO/exact clearing) when Zoho open bills exist."""
    out = dict(slots)
    if out.get("force_direct_expense"):
        return op, out
    if op != "expense" and not (op == "vendor_payment" and out.get("smart_ap_auto")):
        return op, out
    if (
        out.get("matched_customer_as_site")
        or out.get("is_generic_expense_label")
        or out.get("person_id")
        or out.get("expense_category") in ("salary_wages", "loan_principal", "loan_interest")
    ):
        return op, out

    party = str(out.get("party_name") or "").strip()
    vendor_id = out.get("vendor_id")
    zoho_cid = str(out.get("zoho_contact_id") or "").strip()
    if not (vendor_id or zoho_cid or party):
        return op, out

    vendor_names_low: set[str] = {party.lower()} if party else set()
    if sb is not None:
        try:
            vendors = (
                sb.table("vendors")
                .select("id,canonical_name,aliases,zoho_contact_id,is_active")
                .eq("is_active", True)
                .execute()
                .data
                or []
            )
        except Exception:
            vendors = []
        v_row = None
        if vendor_id:
            v_row = next((v for v in vendors if str(v.get("id")) == str(vendor_id)), None)
        elif zoho_cid:
            v_row = next((v for v in vendors if str(v.get("zoho_contact_id") or "") == zoho_cid), None)
        elif party:
            p_low = party.lower()
            v_row = next(
                (
                    v
                    for v in vendors
                    if str(v.get("canonical_name") or "").strip().lower() == p_low
                    or any(str(a).strip().lower() == p_low for a in (v.get("aliases") or []))
                ),
                None,
            )
        if v_row:
            if not vendor_id:
                out["vendor_id"] = str(v_row["id"])
            if not zoho_cid and v_row.get("zoho_contact_id"):
                zoho_cid = str(v_row["zoho_contact_id"])
                out["zoho_contact_id"] = zoho_cid
            for nm in [v_row.get("canonical_name"), *(v_row.get("aliases") or [])]:
                s = str(nm or "").strip().lower()
                if s:
                    vendor_names_low.add(s)

    ap_data = await zoho.fetch_zoho_open_bills()
    raw_bills = ap_data.get("raw_bills") or []
    vendor_bills = [
        b
        for b in raw_bills
        if (zoho_cid and str(b.get("vendor_id") or "").strip() == zoho_cid)
        or (str(b.get("vendor_name") or "").strip().lower() in vendor_names_low)
    ]
    if not vendor_bills:
        return op, out

    amt_val = round(float(out.get("amount_inr") or 0), 2)
    allocs = zoho.match_vendor_bills_for_payout(vendor_bills, amt_val) if amt_val > 0 else []
    applied_sum = round(sum(float(a.get("amount_applied") or 0) for a in allocs), 2)
    excess = round(max(amt_val - applied_sum, 0.0), 2) if amt_val > 0 else 0.0

    if op == "expense" and not out.get("smart_ap_prev_expense_category"):
        out["smart_ap_prev_expense_category"] = out.get("expense_category") or "raw_materials"
    out["operation_kind"] = "vendor_payment"
    out["smart_ap_auto"] = True
    out["smart_ap_matched_bills"] = allocs
    out["smart_ap_excess_advance_inr"] = excess
    return "vendor_payment", out


def _extract_inventory_ocr_total(slots: dict[str, Any]) -> float:
    raw = slots.get("inventory_lines_json") or slots.get("lines")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            raw = []
    if not isinstance(raw, list):
        return 0.0
    total = 0.0
    for ln in raw:
        if not isinstance(ln, dict):
            continue
        if ln.get("total_inr") is not None:
            total += float(ln["total_inr"] or 0)
        else:
            total += float(ln.get("quantity") or 0) * float(ln.get("unit_rate_inr") or 0)
    return round(total, 2)


def build_smart_ap_and_bill_choices(op: str, slots: dict[str, Any]) -> list[dict[str, Any]]:
    """Build [Book as Direct Expense] toggle for Smart AP and [Log Lump-Sum Bill Only] for inventory bills."""
    choices: list[dict[str, Any]] = []
    if op == "vendor_payment" and slots.get("smart_ap_auto"):
        prev_cat = str(slots.get("smart_ap_prev_expense_category") or "raw_materials")
        choices.append(
            {
                "choice_id": "smart_ap_direct_exp",
                "label": "🔴 Book as Direct Expense",
                "slot_patch_json": json.dumps(
                    {
                        "operation_kind": "expense",
                        "force_direct_expense": True,
                        "smart_ap_auto": None,
                        "smart_ap_matched_bills": None,
                        "smart_ap_excess_advance_inr": None,
                        "expense_category": prev_cat,
                    },
                    ensure_ascii=False,
                ),
            }
        )
    elif (
        op == "inventory_load"
        and str(slots.get("settlement_mode") or "").lower() != "opening_balance"
        and not slots.get("opening_locked")
    ):
        ocr_total = _extract_inventory_ocr_total(slots)
        if ocr_total > 0:
            choices.append(
                {
                    "choice_id": "lump_sum_bill",
                    "label": "🧾 Log Lump-Sum Bill Only",
                    "slot_patch_json": json.dumps(
                        {
                            "operation_kind": "supplier_draft_bill",
                            "convert_to_lump_sum_bill": True,
                            "amount_inr": ocr_total,
                            "inventory_lines_json": None,
                            "lines": None,
                            "expense_category": "raw_materials",
                        },
                        ensure_ascii=False,
                    ),
                }
            )
    return choices
