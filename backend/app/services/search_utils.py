"""Shared multi-word, alias-aware, and Hindi/amount-normalized search helpers."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
import re
from typing import Any

from app.services.zoho.contacts import ROLE_STOPWORDS

QUERY_HONORIFICS: frozenset[str] = frozenset(
    {"ji", "sir", "mam", "maam", "madam", "bhaiya", "bhai", "shri", "sri"}
)

SEARCH_EXPANSION_STOPWORDS: frozenset[str] = (
    ROLE_STOPWORDS
    | QUERY_HONORIFICS
    | frozenset(
        {
            "mr",
            "mrs",
            "ms",
            "dr",
            "contractor",
            "vendor",
            "supplier",
            "customer",
            "shop",
            "site",
            "via",
            "paid",
            "for",
            "from",
            "to",
            "bank",
            "cash",
            "wallet",
            "account",
            "payment",
            "advance",
            "salary",
            "bill",
            "invoice",
            "transfer",
            "expense",
            "receipt",
            "opening",
            "balance",
        }
    )
)

_NUM_COMMA_RE = re.compile(r"^[\d,]+(?:\.\d+)?$")
_PURE_NUM_RE = re.compile(r"^\d+(?:\.\d+)?$")
_COMMA_IN_NUM_RE = re.compile(r"(?<=\d),(?=\d)")
_CONSONANT_Y_RE = re.compile(r"^[a-z]{2,}[^aeiou]y$")
_IES_PLURAL_RE = re.compile(r"^[a-z]{3,}ies$")
_S_PLURAL_RE = re.compile(r"^[a-z]{4,}[^s]s$")
_OUTER_PUNCT = " \t\r\n.,;:!?\"'()[]{}"


def _word_variants(term: str) -> set[str]:
    variants = {term}
    if _CONSONANT_Y_RE.match(term):
        variants.add(f"{term[:-1]}ies")
    elif _IES_PLURAL_RE.match(term):
        variants.add(f"{term[:-3]}y")
    elif _S_PLURAL_RE.match(term):
        variants.add(term[:-1])
    return variants


def normalize_query_token(raw: str) -> str:
    """Lowercase a single query token, strip outer punctuation/₹/#, and un-comma numbers."""
    tok = (raw or "").strip(_OUTER_PUNCT).lower()
    tok = tok.lstrip("₹#").strip(_OUTER_PUNCT)
    if not tok:
        return ""
    if _NUM_COMMA_RE.match(tok) and any(ch.isdigit() for ch in tok):
        tok = tok.replace(",", "")
    return tok


def tokenize_query(query: str) -> list[str]:
    """Split a search query into normalized tokens, dropping standalone honorifics on multi-word queries."""
    raw_parts = (query or "").strip().split()
    tokens = [t for p in raw_parts if (t := normalize_query_token(p))]
    if len(tokens) > 1:
        non_honorifics = [t for t in tokens if t not in QUERY_HONORIFICS]
        if non_honorifics:
            return non_honorifics
    return tokens


def _collect_str_list(items: Iterable[Any]) -> list[str]:
    out: list[str] = []
    for item in items:
        if isinstance(item, (list, tuple, set)):
            out.extend(_collect_str_list(item))
        else:
            s = str(item or "").strip().lower()
            if s:
                out.append(s)
    return out


def extract_alias_records(
    people: Sequence[dict[str, Any]] = (),
    vendors: Sequence[dict[str, Any]] = (),
    customers: Sequence[dict[str, Any]] = (),
) -> list[list[str]]:
    """Build deduplicated lowercased alias groups across people (incl. hindi_name), vendors, and customers."""
    records: list[list[str]] = []
    specs: tuple[tuple[Sequence[dict[str, Any]], tuple[str, ...]], ...] = (
        (people, ("full_name", "hindi_name", "aliases", "payout_aliases")),
        (vendors, ("canonical_name", "aliases")),
        (customers, ("full_name", "aliases")),
    )
    for rows, cols in specs:
        for rec in rows or ():
            raw_vals = [rec.get(c) for c in cols]
            vals = _collect_str_list(raw_vals)
            deduped = list(dict.fromkeys(vals))
            if deduped:
                records.append(deduped)
    return records


def _record_matches_term(record: Sequence[str], term: str) -> bool:
    pat = re.compile(rf"(?:^|[\s\-/(]){re.escape(term)}")
    return any(val == term or bool(pat.search(val)) for val in record)


def compile_search_matcher(
    query: str,
    alias_records: Sequence[Sequence[str]] = (),
) -> Callable[[Sequence[Any], float | None], bool]:
    """Compile a multi-word AND + alias/Hindi/amount-aware search predicate."""
    tokens = tokenize_query(query)
    if not tokens:
        return lambda _fields, _amount_inr=None: True

    def _expand_term(term: str) -> set[str]:
        needles: set[str] = _word_variants(term)
        if (
            len(term) < 3
            or term in SEARCH_EXPANSION_STOPWORDS
            or _PURE_NUM_RE.match(term)
        ):
            return needles
        for rec in alias_records:
            if _record_matches_term(rec, term):
                for val in rec:
                    if len(val) >= 2 and val not in SEARCH_EXPANSION_STOPWORDS:
                        needles.add(val)
        return needles

    pq = re.sub(r"\s+", " ", (query or "").strip(_OUTER_PUNCT).lower()).lstrip("₹#").strip()
    phrase_needles: set[str] = set()
    if (
        len(pq) >= 3
        and pq not in SEARCH_EXPANSION_STOPWORDS
        and not _PURE_NUM_RE.match(pq.replace(",", ""))
    ):
        for rec in alias_records:
            if _record_matches_term(rec, pq):
                for val in rec:
                    if len(val) >= 2 and val not in SEARCH_EXPANSION_STOPWORDS:
                        phrase_needles.add(val)

    token_specs: list[tuple[str, Any]] = []
    for tok in tokens:
        if _PURE_NUM_RE.match(tok):
            token_specs.append(
                (
                    "num",
                    (
                        tok,
                        float(tok),
                        "." in tok,
                        re.compile(rf"(?<!\d){re.escape(tok)}(?!\d)"),
                    ),
                )
            )
        else:
            token_specs.append(("text", _expand_term(tok)))

    def _matches(fields: Sequence[Any], amount_inr: float | None = None) -> bool:
        flat = _collect_str_list(fields)
        text_hay = " ".join(flat)
        if phrase_needles and any(n in text_hay for n in phrase_needles):
            return True

        text_hay_nocomma = _COMMA_IN_NUM_RE.sub("", text_hay)
        for kind, spec in token_specs:
            if kind == "num":
                tok, num_val, has_dot, num_re = spec
                amt_hit = False
                if amount_inr is not None:
                    abs_amt = abs(float(amount_inr))
                    if abs(abs_amt - num_val) < 0.01:
                        amt_hit = True
                    elif not has_dot and int(abs_amt) == int(num_val):
                        amt_hit = True
                if not amt_hit and not num_re.search(text_hay_nocomma):
                    return False
            else:
                if not any(n in text_hay for n in spec):
                    return False
        return True

    return _matches
