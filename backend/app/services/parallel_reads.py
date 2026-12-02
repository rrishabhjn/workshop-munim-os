"""Thread-pool helper for executing independent synchronous Supabase/PostgREST reads concurrently."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import contextvars
import threading
from typing import Any, Callable

_EXECUTOR = ThreadPoolExecutor(max_workers=12, thread_name_prefix="wm-db")


def run_parallel(tasks: dict[str, Callable[[], Any]]) -> dict[str, Any]:
    """Execute zero-arg callables concurrently and return a keyed result dict."""
    if not tasks:
        return {}
    if len(tasks) == 1:
        key, fn = next(iter(tasks.items()))
        return {key: fn()}
    if threading.current_thread().name.startswith("wm-db"):
        return {key: fn() for key, fn in tasks.items()}
    futures = {
        key: _EXECUTOR.submit(contextvars.copy_context().run, fn)
        for key, fn in tasks.items()
    }
    return {key: fut.result() for key, fut in futures.items()}
