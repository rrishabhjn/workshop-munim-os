"""Strict 4-source duplicate detection & context enrichment for Needs Info cards."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
import json
import logging
import re
from typing import Any

from app.services.goal_primitives import format_inr
from app.services.parallel_reads import run_parallel
from app.services.step_executors.inventory_opening import normalize_invoice_no

logger = logging.getLogger(__name__)

_WINDOW_DAYS = 7
_INFLOW_OPS = frozenset({"customer_receipt", "customer_payment", "invoice", "customer_draft_invoice"})
_OUTFLOW_OPS = frozenset(
    {"expense", "vendor_payment", "supplier_bill", "supplier_draft_bill", "bill", "inventory_load", "salary_advance"}
)
_FIN_OR_INV_GOAL_TYPES = frozenset(
    {"financial_txn", "supplier_bill", "float_transfer", "salary_advance", "inventory_load"}
)
_PROD_GOAL_TYPES = frozenset({"new_lead", "stage_update", "assign_owner"})
_SOURCE_PRIORITY = {
    "completed_goal": 1,
    "zoho_books": 2,
    "inventory_movement": 3,
    "historical_archive": 3,
    "project": 3,
    "open_goal": 4,
}


def _norm_key(raw: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(raw or "").strip().lower())


def _parse_date(raw: Any) -> date | None:
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    txt = str(raw or "").strip()
    if not txt:
        return None
    try:
        if len(txt) >= 10 and txt[4] == "-" and txt[7] == "-":
            return date.fromisoformat(txt[:10])
        return datetime.fromisoformat(txt.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _within_window(d1: date | None, d2: date | None, days: int = _WINDOW_DAYS) -> bool:
    return bool(d1 is not None and d2 is not None and abs((d1 - d2).days) <= days)


def _amounts_equal(a1: float | None, a2: float | None) -> bool:
    return a1 is not None and a2 is not None and abs(float(a1) - float(a2)) < 1.0


def _parse_json_list(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [x for x in parsed if isinstance(x, dict)]
        except json.JSONDecodeError:
            return []
    return []


def _extract_goal_amount(slots: dict[str, Any]) -> float | None:
    raw_amt = slots.get("amount_inr")
    if raw_amt not in (None, ""):
        try:
            val = float(raw_amt)
            if val > 0:
                return round(val, 2)
        except (TypeError, ValueError):
            pass

    inv_lines = _parse_json_list(slots.get("inventory_lines_json"))
    if inv_lines:
        tot = 0.0
        for ln in inv_lines:
            if ln.get("total_inr") not in (None, ""):
                try:
                    tot += float(ln["total_inr"])
                    continue
                except (TypeError, ValueError):
                    pass
            try:
                tot += float(ln.get("quantity") or 0) * float(ln.get("unit_rate_inr") or 0)
            except (TypeError, ValueError):
                pass
        if tot > 0:
            return round(tot, 2)

    bill_lines = _parse_json_list(slots.get("bill_line_items_json"))
    if bill_lines:
        tot = 0.0
        for ln in bill_lines:
            try:
                tot += float(ln.get("amount") or 0)
            except (TypeError, ValueError):
                pass
        if tot > 0:
            return round(tot, 2)
    return None


def _direction_for_op(op: str) -> str:
    if op in _INFLOW_OPS:
        return "inflow"
    if op in _OUTFLOW_OPS:
        return "outflow"
    if op == "float_transfer":
        return "transfer"
    return ""


def _build_indexes(
    people: list[dict[str, Any]],
    vendors: list[dict[str, Any]],
    customers: list[dict[str, Any]],
    payment_accounts: list[dict[str, Any]],
) -> dict[str, Any]:
    people_by_id: dict[str, str] = {}
    party_alias_ids: dict[str, set[str]] = {}

    def _register_entity(prefix: str, row_id: Any, names: list[Any]) -> None:
        if not row_id:
            return
        token = f"{prefix}:{row_id}"
        for nm in names:
            k = _norm_key(nm)
            if k:
                party_alias_ids.setdefault(k, set()).add(token)

    for p in people:
        pid = str(p.get("id") or "")
        if pid:
            people_by_id[pid] = str(p.get("full_name") or "").strip()
        _register_entity("person", pid, [p.get("full_name"), *(p.get("aliases") or [])])

    vendors_by_id: dict[str, str] = {}
    for v in vendors:
        vid = str(v.get("id") or "")
        if vid:
            vendors_by_id[vid] = str(v.get("canonical_name") or "").strip()
        _register_entity("vendor", vid, [v.get("canonical_name"), *(v.get("aliases") or [])])

    for c in customers:
        cid = str(c.get("id") or "")
        _register_entity("customer", cid, [c.get("full_name"), *(c.get("aliases") or [])])

    acc_lookup: dict[str, str] = {}
    for a in payment_accounts:
        aid = str(a.get("id") or "").strip()
        if not aid:
            continue
        acc_lookup[aid] = aid
        for tok in [a.get("code"), a.get("display_name"), *(a.get("aliases") or [])]:
            k = _norm_key(tok)
            if k:
                acc_lookup[k] = aid

    return {
        "people_by_id": people_by_id,
        "vendors_by_id": vendors_by_id,
        "party_alias_ids": party_alias_ids,
        "acc_lookup": acc_lookup,
    }


def _party_signature(
    *,
    names: list[Any],
    vendor_id: Any = None,
    person_id: Any = None,
    customer_id: Any = None,
    party_alias_ids: dict[str, set[str]],
) -> tuple[set[str], set[str], str]:
    ids: set[str] = set()
    keys: set[str] = set()
    display = ""
    if vendor_id:
        ids.add(f"vendor:{vendor_id}")
    if person_id:
        ids.add(f"person:{person_id}")
    if customer_id:
        ids.add(f"customer:{customer_id}")
    for raw in names:
        txt = str(raw or "").strip()
        if txt and not display:
            display = txt
        k = _norm_key(txt)
        if k:
            keys.add(k)
            ids.update(party_alias_ids.get(k, set()))
    return ids, keys, display


def _parties_match(sig1: tuple[set[str], set[str], str], sig2: tuple[set[str], set[str], str]) -> bool:
    return bool((sig1[0] & sig2[0]) or (sig1[1] & sig2[1]))


def _resolve_acc(raw_code_or_name: Any, raw_id: Any, acc_lookup: dict[str, str]) -> str:
    rid = str(raw_id or "").strip()
    if rid and rid in acc_lookup:
        return acc_lookup[rid]
    k = _norm_key(raw_code_or_name)
    if k and k in acc_lookup:
        return acc_lookup[k]
    return rid or k


def _goal_descriptor(row: dict[str, Any], idx: dict[str, Any], *, source: str) -> dict[str, Any]:
    gid = str(row.get("goal_id") or row.get("id") or "")
    slots = row.get("collected_slots") or {}
    meta = row.get("metadata") or {}
    goal_type = str(row.get("goal_type") or "")
    op = str(slots.get("operation_kind") or goal_type or "").strip()
    inv_no = str(slots.get("invoice_no") or "").strip()
    norm_inv = normalize_invoice_no(inv_no)
    amt = _extract_goal_amount(slots)
    eff_date = _parse_date(slots.get("txn_date") or row.get("resolved_at") or row.get("created_at"))
    party_sig = _party_signature(
        names=[slots.get("party_name"), slots.get("full_name"), slots.get("customer_name")],
        vendor_id=slots.get("vendor_id"),
        person_id=slots.get("person_id"),
        customer_id=slots.get("customer_id") or row.get("customer_id"),
        party_alias_ids=idx["party_alias_ids"],
    )
    from_acc = _resolve_acc(slots.get("payment_account_code"), slots.get("payment_account_id"), idx["acc_lookup"])
    to_acc = _resolve_acc(slots.get("to_payment_account_code"), slots.get("to_payment_account_id"), idx["acc_lookup"])
    owner_name = (
        str(row.get("owner_name") or "").strip()
        or idx["people_by_id"].get(str(row.get("owner_person_id") or ""), "")
    )
    approver_name = str(meta.get("approved_by_name") or "").strip()
    if source == "completed_goal":
        matched_by = approver_name or owner_name or None
        matched_by_role = "approved" if approver_name else "triggered"
    else:
        matched_by = owner_name or None
        matched_by_role = "triggered"

    return {
        "id": gid,
        "hex16": gid.replace("-", "")[:16].upper() if gid else "",
        "source": source,
        "source_label": "Approved request" if source == "completed_goal" else "Open in Needs Info",
        "goal_type": goal_type,
        "op": op,
        "direction": _direction_for_op(op),
        "inv_no": inv_no,
        "norm_inv": norm_inv,
        "amount": amt,
        "date": eff_date,
        "date_raw": str(slots.get("txn_date") or row.get("resolved_at") or row.get("created_at") or ""),
        "party_sig": party_sig,
        "from_acc": from_acc,
        "to_acc": to_acc,
        "project_id": str(slots.get("project_id") or row.get("project_id") or ""),
        "area_key": _norm_key(slots.get("area_landmark") or slots.get("site_area_landmark")),
        "to_stage_key": _norm_key(slots.get("to_stage") or slots.get("pipeline_stage") or slots.get("material_stage")),
        "item_key": _norm_key(slots.get("item_name")),
        "summary_title": str(row.get("summary_title") or op or goal_type or "Request"),
        "matched_by": matched_by,
        "matched_by_role": matched_by_role,
    }


def _format_summary(party_display: str, amount: float | None, inv_no: str, fallback: str) -> str:
    parts: list[str] = []
    if party_display:
        parts.append(party_display)
    if amount is not None and amount > 0:
        parts.append(format_inr(amount))
    if inv_no:
        parts.append(f"Inv #{inv_no}")
    return " · ".join(parts) if parts else fallback


def _match_pair(open_d: dict[str, Any], cand: dict[str, Any]) -> dict[str, Any] | None:
    if cand.get("id") and cand["id"] == open_d.get("id"):
        return None

    # Rule A: Exact invoice / bill # (any date)
    inv1, inv2 = open_d.get("norm_inv") or "", cand.get("norm_inv") or ""
    if inv1 and inv2 and inv1 == inv2:
        has_p1 = bool(open_d["party_sig"][0] or open_d["party_sig"][1])
        has_p2 = bool(cand["party_sig"][0] or cand["party_sig"][1])
        if has_p1 and has_p2:
            if not _parties_match(open_d["party_sig"], cand["party_sig"]):
                return None
        elif not (_amounts_equal(open_d.get("amount"), cand.get("amount")) or len(inv1) >= 4):
            return None
        return {
            **cand,
            "_is_inv_match": True,
            "match_reason": f"Same invoice #{open_d.get('inv_no') or cand.get('inv_no')}",
            "summary": _format_summary(
                cand["party_sig"][2] or open_d["party_sig"][2],
                cand.get("amount") or open_d.get("amount"),
                cand.get("inv_no") or open_d.get("inv_no") or "",
                cand.get("summary_title") or open_d.get("summary_title") or "Entry",
            ),
        }

    # Production / entity onboarding rules (Rule D, ±7 days)
    gt = open_d.get("goal_type") or ""
    if gt in _PROD_GOAL_TYPES or open_d.get("op") in ("new_lead", "pipeline_stage_move", "material_stage_move", "item_upsert_or_move"):
        if not _within_window(open_d.get("date"), cand.get("date")):
            return None
        if gt == "new_lead" or open_d.get("op") == "new_lead":
            if cand.get("source") not in ("completed_goal", "open_goal", "project"):
                return None
            if cand.get("source") in ("completed_goal", "open_goal") and cand.get("goal_type") != "new_lead" and cand.get("op") != "new_lead":
                return None
            if not _parties_match(open_d["party_sig"], cand["party_sig"]):
                return None
            if open_d.get("area_key") and cand.get("area_key") and open_d["area_key"] != cand["area_key"]:
                return None
            return {
                **cand,
                "_is_inv_match": False,
                "match_reason": "Same lead within 7d",
                "summary": cand.get("summary_title") or open_d["party_sig"][2] or "Lead",
            }
        # stage_update / assign_owner
        if cand.get("source") not in ("completed_goal", "open_goal"):
            return None
        if cand.get("goal_type") not in ("stage_update", "assign_owner") and cand.get("op") != open_d.get("op"):
            return None
        same_proj = bool(
            (open_d.get("project_id") and cand.get("project_id") and open_d["project_id"] == cand["project_id"])
            or _parties_match(open_d["party_sig"], cand["party_sig"])
        )
        if not same_proj:
            return None
        if (open_d.get("to_stage_key") or cand.get("to_stage_key")) and open_d.get("to_stage_key") != cand.get("to_stage_key"):
            return None
        if (open_d.get("item_key") or cand.get("item_key")) and open_d.get("item_key") != cand.get("item_key"):
            return None
        return {
            **cand,
            "_is_inv_match": False,
            "match_reason": "Same order update within 7d",
            "summary": cand.get("summary_title") or open_d.get("summary_title") or "Stage update",
        }

    if gt == "entity_onboarding":
        if cand.get("source") not in ("completed_goal", "open_goal") or cand.get("goal_type") != "entity_onboarding":
            return None
        if not (_within_window(open_d.get("date"), cand.get("date")) and _parties_match(open_d["party_sig"], cand["party_sig"])):
            return None
        return {
            **cand,
            "_is_inv_match": False,
            "match_reason": "Same person/vendor within 7d",
            "summary": cand["party_sig"][2] or cand.get("summary_title") or "Entity",
        }

    # Rule C: Float transfer (±7 days, exact amount + exact accounts)
    if open_d.get("op") == "float_transfer" or open_d.get("direction") == "transfer":
        if cand.get("direction") != "transfer" and cand.get("op") != "float_transfer":
            return None
        if not (_within_window(open_d.get("date"), cand.get("date")) and _amounts_equal(open_d.get("amount"), cand.get("amount"))):
            return None
        f1, t1 = open_d.get("from_acc") or "", open_d.get("to_acc") or ""
        f2, t2 = cand.get("from_acc") or "", cand.get("to_acc") or ""
        if not (f1 and t1 and f2 and t2):
            return None
        pair_match = (f1 == f2 and t1 == t2) or (cand.get("source") == "zoho_books" and {f1, t1} == {f2, t2})
        if not pair_match:
            return None
        return {
            **cand,
            "_is_inv_match": False,
            "match_reason": f"Same transfer {format_inr(open_d['amount'])} within 7d",
            "summary": _format_summary(cand.get("summary_title") or "Transfer", cand.get("amount"), "", "Float Transfer"),
        }

    # Rule B: Financial / Inventory / Supplier Bill (±7 days, same party + exact amount + compatible direction)
    if not _within_window(open_d.get("date"), cand.get("date")):
        return None
    if not _amounts_equal(open_d.get("amount"), cand.get("amount")):
        return None
    if not _parties_match(open_d["party_sig"], cand["party_sig"]):
        return None
    d1, d2 = open_d.get("direction") or "", cand.get("direction") or ""
    if d1 and d2 and d1 != d2:
        return None
    if d2 == "transfer":
        return None
    return {
        **cand,
        "_is_inv_match": False,
        "match_reason": f"Same party & {format_inr(open_d['amount'])} within 7d",
        "summary": _format_summary(
            cand["party_sig"][2] or open_d["party_sig"][2],
            cand.get("amount"),
            cand.get("inv_no") or "",
            cand.get("summary_title") or "Transaction",
        ),
    }


def _dedupe_and_pick_best(matches: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not matches:
        return None
    completed = [m for m in matches if m["source"] == "completed_goal"]
    deduped: list[dict[str, Any]] = []
    for m in matches:
        if m["source"] in ("zoho_books", "inventory_movement") and completed:
            m_ref = str(m.get("reference_number") or "").upper()
            dup_of_completed = any(
                (c.get("hex16") and f"MUNIM-{c['hex16']}" in m_ref)
                or (m.get("norm_inv") and m["norm_inv"] == c.get("norm_inv"))
                or (
                    _amounts_equal(m.get("amount"), c.get("amount"))
                    and _within_window(m.get("date"), c.get("date"), days=1)
                    and (
                        _parties_match(m["party_sig"], c["party_sig"])
                        or (
                            m.get("op") == "float_transfer"
                            and c.get("op") == "float_transfer"
                            and {m.get("from_acc"), m.get("to_acc")} == {c.get("from_acc"), c.get("to_acc")}
                        )
                    )
                )
                for c in completed
            )
            if dup_of_completed:
                continue
        deduped.append(m)

    if not deduped:
        deduped = matches
    deduped.sort(
        key=lambda m: (
            _SOURCE_PRIORITY.get(m["source"], 9),
            0 if m.get("_is_inv_match") else 1,
            -(m["date"].toordinal() if m.get("date") else 0),
        )
    )
    best = deduped[0]
    return {
        "source": best["source"],
        "source_label": best["source_label"],
        "match_reason": best["match_reason"],
        "summary": best["summary"],
        "matched_date": best.get("date_raw") or "",
        "matched_by": best.get("matched_by"),
        "matched_by_role": best.get("matched_by_role") or "recorded",
        "match_count": len(deduped),
        "matched_id": best.get("id") or "",
    }


def _load_local_candidates_sync(
    sb: Any,
    rows: list[dict[str, Any]],
    *,
    can_munim: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    needs_fin_inv = False
    needs_prod = False
    for r in rows:
        slots = r.get("collected_slots") or {}
        gt = str(r.get("goal_type") or "")
        op = str(slots.get("operation_kind") or gt)
        if (
            gt in _FIN_OR_INV_GOAL_TYPES
            or op in _INFLOW_OPS
            or op in _OUTFLOW_OPS
            or op == "float_transfer"
            or slots.get("invoice_no")
            or slots.get("amount_inr") not in (None, "")
            or slots.get("inventory_lines_json")
            or slots.get("bill_line_items_json")
        ):
            needs_fin_inv = True
        if gt in _PROD_GOAL_TYPES:
            needs_prod = True

    tasks: dict[str, Any] = {
        "people": lambda: sb.table("people").select("id,full_name,aliases").limit(250).execute().data or [],
        "vendors": lambda: sb.table("vendors").select("id,canonical_name,aliases").limit(300).execute().data or [],
        "customers": lambda: sb.table("customers").select("id,full_name,aliases").limit(300).execute().data or [],
        "accounts": lambda: sb.table("payment_accounts").select("id,code,display_name,aliases").limit(50).execute().data or [],
        "completed_goals": lambda: (
            sb.table("agent_goals")
            .select(
                "id,owner_person_id,source_channel,domain_scope,goal_type,status,"
                "summary_title,collected_slots,project_id,customer_id,metadata,created_at,resolved_at,updated_at"
            )
            .eq("status", "completed")
            .order("created_at", desc=True)
            .limit(250)
            .execute()
            .data
            or []
        ),
    }
    if needs_fin_inv:
        tasks["inv_movs"] = lambda: (
            sb.table("inventory_movements")
            .select("id,batch_id,movement_type,total_inr,vendor_id,invoice_no,material_label,actor_person_id,is_undone,metadata,created_at")
            .order("created_at", desc=True)
            .limit(300)
            .execute()
            .data
            or []
        )
        tasks["archive"] = lambda: (
            sb.table("historical_archive")
            .select("id,party_name,invoice_no,amount_inr,doc_date,created_at")
            .order("doc_date", desc=True)
            .limit(200)
            .execute()
            .data
            or []
        )
    if needs_prod:
        tasks["projects"] = lambda: (
            sb.table("projects")
            .select("id,project_code,customer_name,site_area_landmark,pipeline_stage,material_stage,created_at,updated_at")
            .order("created_at", desc=True)
            .limit(150)
            .execute()
            .data
            or []
        )

    wave = {k: fn() for k, fn in tasks.items()} if hasattr(sb, "store") else run_parallel(tasks)
    idx = _build_indexes(wave["people"], wave["vendors"], wave["customers"], wave["accounts"])

    candidates: list[dict[str, Any]] = []
    for g in wave["completed_goals"]:
        if g.get("goal_type") == "query":
            continue
        if not can_munim and g.get("domain_scope") == "munim":
            continue
        candidates.append(_goal_descriptor(g, idx, source="completed_goal"))

    if needs_fin_inv:
        batches: dict[str, list[dict[str, Any]]] = {}
        for m in wave.get("inv_movs") or []:
            if m.get("is_undone"):
                continue
            bid = str(m.get("batch_id") or m.get("id") or "")
            batches.setdefault(bid, []).append(m)
        for bid, b_rows in batches.items():
            first = b_rows[0]
            meta = first.get("metadata") or {}
            sup_name = str(meta.get("opening_supplier_name") or "").strip() or idx["vendors_by_id"].get(
                str(first.get("vendor_id") or ""), ""
            )
            inv_no = str(first.get("invoice_no") or "").strip()
            tot = round(sum(float(x.get("total_inr") or 0) for x in b_rows), 2)
            actor = idx["people_by_id"].get(str(first.get("actor_person_id") or ""), "") or None
            candidates.append(
                {
                    "id": bid,
                    "source": "inventory_movement",
                    "source_label": "Inventory ledger",
                    "op": "inventory_load",
                    "direction": "outflow",
                    "inv_no": inv_no,
                    "norm_inv": normalize_invoice_no(inv_no),
                    "amount": tot if tot > 0 else None,
                    "date": _parse_date(first.get("created_at")),
                    "date_raw": str(first.get("created_at") or ""),
                    "party_sig": _party_signature(
                        names=[sup_name],
                        vendor_id=first.get("vendor_id"),
                        party_alias_ids=idx["party_alias_ids"],
                    ),
                    "summary_title": str(first.get("material_label") or "Inventory batch"),
                    "matched_by": actor,
                    "matched_by_role": "recorded",
                }
            )
        for a in wave.get("archive") or []:
            inv_no = str(a.get("invoice_no") or "").strip()
            amt = float(a["amount_inr"]) if a.get("amount_inr") not in (None, "") else None
            candidates.append(
                {
                    "id": str(a.get("id") or ""),
                    "source": "historical_archive",
                    "source_label": "Archive",
                    "op": "",
                    "direction": "",
                    "inv_no": inv_no,
                    "norm_inv": normalize_invoice_no(inv_no),
                    "amount": round(amt, 2) if amt and amt > 0 else None,
                    "date": _parse_date(a.get("doc_date") or a.get("created_at")),
                    "date_raw": str(a.get("doc_date") or a.get("created_at") or ""),
                    "party_sig": _party_signature(names=[a.get("party_name")], party_alias_ids=idx["party_alias_ids"]),
                    "summary_title": str(a.get("party_name") or "Archive entry"),
                    "matched_by": None,
                    "matched_by_role": "recorded",
                }
            )

    if needs_prod:
        for p in wave.get("projects") or []:
            candidates.append(
                {
                    "id": str(p.get("id") or ""),
                    "source": "project",
                    "source_label": "Existing order",
                    "goal_type": "new_lead",
                    "op": "new_lead",
                    "direction": "",
                    "norm_inv": "",
                    "amount": None,
                    "date": _parse_date(p.get("created_at")),
                    "date_raw": str(p.get("created_at") or ""),
                    "party_sig": _party_signature(names=[p.get("customer_name")], party_alias_ids=idx["party_alias_ids"]),
                    "area_key": _norm_key(p.get("site_area_landmark")),
                    "summary_title": f"{p.get('project_code') or ''} {p.get('customer_name') or ''}".strip(),
                    "matched_by": None,
                    "matched_by_role": "recorded",
                }
            )

    open_descs = [_goal_descriptor(r, idx, source="open_goal") for r in rows]
    return idx, open_descs, candidates


def _zoho_row_to_candidate(z: dict[str, Any], idx: dict[str, Any]) -> dict[str, Any]:
    et = str(z.get("entry_type") or "")
    amt = float(z.get("amount_inr") or 0)
    doc_no = str(z.get("doc_number") or "").strip()
    if not doc_no and et in ("bill", "invoice"):
        m = re.search(r"(?:Bill|Inv)\s*#(\S+)", str(z.get("description") or ""))
        if m:
            doc_no = m.group(1).strip()
    party = str(z.get("party_name") or z.get("customer_name") or "").strip()
    from_acc = _resolve_acc(z.get("account_name"), None, idx["acc_lookup"])
    to_acc = _resolve_acc(z.get("offset_account_name"), None, idx["acc_lookup"])
    return {
        "id": str(z.get("id") or ""),
        "source": "zoho_books",
        "source_label": "Zoho Books",
        "op": et,
        "direction": _direction_for_op(et),
        "inv_no": doc_no,
        "norm_inv": normalize_invoice_no(doc_no),
        "amount": round(amt, 2) if amt > 0 else None,
        "date": _parse_date(z.get("date") or z.get("created_time")),
        "date_raw": str(z.get("date") or z.get("created_time") or ""),
        "party_sig": _party_signature(names=[party], party_alias_ids=idx["party_alias_ids"]),
        "from_acc": from_acc,
        "to_acc": to_acc,
        "reference_number": str(z.get("reference_number") or ""),
        "summary_title": str(z.get("description") or party or et or "Zoho entry"),
        "matched_by": None,
        "matched_by_role": "recorded",
    }


def _apply_matches(
    rows: list[dict[str, Any]],
    open_descs: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    all_cands = [*candidates, *open_descs]
    enriched: list[dict[str, Any]] = []
    for row, open_d in zip(rows, open_descs):
        hits: list[dict[str, Any]] = []
        for cand in all_cands:
            m = _match_pair(open_d, cand)
            if m is not None:
                hits.append(m)
        enriched.append({**row, "possible_duplicate": _dedupe_and_pick_best(hits)})
    return enriched


def enrich_needs_info_rows_local(
    sb: Any, rows: list[dict[str, Any]], *, can_munim: bool = True
) -> list[dict[str, Any]]:
    """Enrich Needs Info rows with strict duplicate hints from local Supabase records."""
    if not rows:
        return []
    _, open_descs, candidates = _load_local_candidates_sync(sb, rows, can_munim=can_munim)
    return _apply_matches(rows, open_descs, candidates)


async def enrich_needs_info_rows(
    sb: Any,
    rows: list[dict[str, Any]],
    *,
    can_munim: bool = True,
    include_zoho: bool = False,
    zoho_module: Any | None = None,
) -> list[dict[str, Any]]:
    """Enrich Needs Info rows with local Supabase duplicate hints plus optional cached Zoho Books check."""
    if not rows:
        return []
    idx, open_descs, candidates = await asyncio.to_thread(
        _load_local_candidates_sync, sb, rows, can_munim=can_munim
    )
    has_fin_or_inv = any(
        d["goal_type"] in _FIN_OR_INV_GOAL_TYPES
        or d["op"] in _INFLOW_OPS
        or d["op"] in _OUTFLOW_OPS
        or d["op"] == "float_transfer"
        or d["norm_inv"]
        or d["amount"] is not None
        for d in open_descs
    )
    if include_zoho and can_munim and has_fin_or_inv and zoho_module is not None:
        try:
            if zoho_module.get_settings().zoho_enabled:
                zoho_rows = await zoho_module.list_recent_ledger_transactions(
                    sb, limit=200, force_refresh=False
                )
                candidates.extend(_zoho_row_to_candidate(zr, idx) for zr in (zoho_rows or []))
        except Exception as exc:
            logger.warning("Needs Info Zoho duplicate check failed (failing open): %s", exc)

    return _apply_matches(rows, open_descs, candidates)
