"""Shared loop-scoped HTTP pools, cached Gemini clients, and Cloud Tasks auth credentials."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import threading
from typing import Any
import weakref

import google.auth
from google.auth.transport.requests import Request as GoogleAuthRequest
from google import genai
import httpx

_REAL_HTTPX_ASYNC_CLIENT = httpx.AsyncClient
_REAL_HTTPX_POST = httpx.post
_REAL_GOOGLE_AUTH_DEFAULT = google.auth.default

_ASYNC_CLIENTS: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, dict[str, httpx.AsyncClient]
] = weakref.WeakKeyDictionary()
_SYNC_CLIENTS: dict[str, httpx.Client] = {}
_SYNC_CLIENT_LOCK = threading.Lock()

_CT_CREDS_LOCK = threading.Lock()
_CT_CREDS_CACHE: dict[str, Any] = {"creds": None}


def get_async_http_client(pool_name: str, *, default_timeout: float = 15.0) -> httpx.AsyncClient:
    """Return a loop-scoped keep-alive `httpx.AsyncClient` for the given pool name."""
    loop = asyncio.get_running_loop()
    per_loop = _ASYNC_CLIENTS.get(loop)
    if per_loop is None:
        per_loop = {}
        _ASYNC_CLIENTS[loop] = per_loop

    client = per_loop.get(pool_name)
    if client is None or getattr(client, "is_closed", False):
        client = httpx.AsyncClient(
            timeout=default_timeout,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
        per_loop[pool_name] = client
    return client


async def close_loop_async_clients() -> None:
    """Close and clear all pooled `httpx.AsyncClient` instances bound to the current loop."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    per_loop = _ASYNC_CLIENTS.pop(loop, None) or {}
    for client in per_loop.values():
        try:
            if not getattr(client, "is_closed", False):
                await client.aclose()
        except Exception:
            pass


def get_sync_http_client(pool_name: str, *, default_timeout: float = 10.0) -> httpx.Client:
    """Return a thread-safe pooled sync `httpx.Client` for the given pool name."""
    with _SYNC_CLIENT_LOCK:
        client = _SYNC_CLIENTS.get(pool_name)
        if client is None or getattr(client, "is_closed", False):
            client = httpx.Client(
                timeout=default_timeout,
                limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
            )
            _SYNC_CLIENTS[pool_name] = client
        return client


@lru_cache(maxsize=4)
def get_genai_client(api_key: str, *, api_version: str | None = None) -> genai.Client:
    """Return a cached `genai.Client` per (api_key, api_version) pair."""
    if api_version:
        return genai.Client(
            api_key=api_key,
            http_options={"api_version": api_version},
        )
    return genai.Client(api_key=api_key)


def _creds_need_refresh(creds: Any) -> bool:
    token = getattr(creds, "token", None)
    if not token:
        return True
    expiry = getattr(creds, "expiry", None)
    if expiry is None:
        return not bool(getattr(creds, "valid", False))
    if expiry.tzinfo is None:
        exp_utc = expiry.replace(tzinfo=timezone.utc)
        now_utc = datetime.now(timezone.utc)
    else:
        exp_utc = expiry
        now_utc = datetime.now(timezone.utc)
    return now_utc >= (exp_utc - timedelta(seconds=120))


def get_cloud_tasks_access_token() -> str:
    """Return a cached GCP OAuth access token for Cloud Tasks, refreshing when near expiry."""
    # Respect unit test patches on google.auth.default.
    if google.auth.default is not _REAL_GOOGLE_AUTH_DEFAULT:
        creds, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        creds.refresh(GoogleAuthRequest())
        return str(creds.token or "")

    with _CT_CREDS_LOCK:
        creds = _CT_CREDS_CACHE.get("creds")
        if creds is None:
            creds, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            _CT_CREDS_CACHE["creds"] = creds
        if _creds_need_refresh(creds):
            creds.refresh(GoogleAuthRequest())
        return str(creds.token or "")


def clear_all_client_caches() -> None:
    """Clear all pooled HTTP clients, Gemini SDK clients, and Cloud Tasks token cache."""
    get_genai_client.cache_clear()
    with _CT_CREDS_LOCK:
        _CT_CREDS_CACHE["creds"] = None
    _ASYNC_CLIENTS.clear()
    with _SYNC_CLIENT_LOCK:
        clients = list(_SYNC_CLIENTS.values())
        _SYNC_CLIENTS.clear()
    for client in clients:
        try:
            if not getattr(client, "is_closed", False):
                client.close()
        except Exception:
            pass
