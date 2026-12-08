"""Shared Supabase / PostgREST pagination helpers (avoids silent 1,000-row truncation)."""

from __future__ import annotations

import logging
from typing import Any, Callable

logger = logging.getLogger(__name__)


def fetch_all_rows(
    query_factory: Callable[[], Any],
    *,
    page_size: int = 1000,
    max_pages: int = 50,
) -> list[dict[str, Any]]:
    """Fetch every matching row across PostgREST pages using inclusive `.range(start, end)`."""
    size = max(1, int(page_size or 1000))
    pages = max(1, int(max_pages or 50))
    out: list[dict[str, Any]] = []

    for page_idx in range(pages):
        start = page_idx * size
        end = start + size - 1
        batch = query_factory().range(start, end).execute().data or []
        out.extend(batch)
        if len(batch) < size:
            return out

    logger.warning(
        "fetch_all_rows reached max_pages=%s (page_size=%s, rows=%s); output may be capped.",
        pages,
        size,
        len(out),
    )
    return out
