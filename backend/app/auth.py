import base64
import hashlib
import hmac
import json
import threading
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl

from fastapi import Depends, Header, HTTPException, status

from app.config import Settings, get_settings
from app.db import get_supabase_admin
from app.logging_config import set_log_actor


@dataclass(frozen=True)
class CurrentUser:
    auth_type: str  # "telegram" | "supabase"
    identifier: str  # telegram_user_id or email
    display_name: str


def verify_telegram_init_data(
    init_data: str,
    bot_token: str,
    allowed_ids: set[int],
    max_age_seconds: int = 86400,
) -> CurrentUser:
    """Verify Telegram Mini App initData HMAC-SHA256 signature and user allowlist."""
    if not bot_token:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Telegram bot token is not configured.",
        )

    parsed = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = parsed.pop("hash", None)
    if not received_hash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Telegram initData hash.",
        )

    auth_date_raw = parsed.get("auth_date", "0")
    try:
        auth_date = int(auth_date_raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Telegram auth_date.",
        ) from exc

    if time.time() - auth_date > max_age_seconds:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Telegram session expired. Please reopen Mini App.",
        )

    data_check_string = "\n".join(
        f"{k}={v}" for k, v in sorted(parsed.items())
    )
    secret_key = hmac.new(
        b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256
    ).digest()
    expected_hash = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(expected_hash, received_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Telegram initData signature.",
        )

    try:
        user_obj = json.loads(parsed.get("user", "{}"))
        telegram_user_id = int(user_obj["id"])
    except (ValueError, KeyError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Telegram user payload.",
        ) from exc

    if allowed_ids and telegram_user_id not in allowed_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Telegram user is not allowlisted.",
        )

    name = " ".join(
        part
        for part in [user_obj.get("first_name"), user_obj.get("last_name")]
        if part
    ) or str(telegram_user_id)

    return CurrentUser(
        auth_type="telegram",
        identifier=str(telegram_user_id),
        display_name=name,
    )


_BEARER_CACHE_LOCK = threading.Lock()
_BEARER_CACHE: dict[str, tuple[float, CurrentUser]] = {}
_BEARER_CACHE_TTL_SEC = 3600.0
_BEARER_CACHE_MAX_ENTRIES = 256


def clear_auth_cache() -> None:
    """Clear the verified Bearer token cache (intended for tests)."""
    with _BEARER_CACHE_LOCK:
        _BEARER_CACHE.clear()


def _jwt_exp_epoch(token: str) -> float | None:
    """Decode unverified JWT payload `exp` purely to bound local cache TTL."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        seg = parts[1]
        seg += "=" * (-len(seg) % 4)
        payload = json.loads(base64.urlsafe_b64decode(seg.encode("ascii")).decode("utf-8"))
        exp = payload.get("exp")
        return float(exp) if isinstance(exp, (int, float)) else None
    except Exception:
        return None


def verify_supabase_bearer_token(
    token: str, settings: Settings
) -> CurrentUser:
    """Verify Supabase Auth JWT and check allowlisted email (cached up to JWT expiry / 1h on success)."""
    cache_key = hashlib.sha256(
        f"{token}|{','.join(sorted(settings.allowed_email_set))}".encode("utf-8")
    ).hexdigest()
    now = time.time()
    with _BEARER_CACHE_LOCK:
        cached = _BEARER_CACHE.get(cache_key)
        if cached and now < cached[0]:
            return cached[1]

    sb = get_supabase_admin()
    try:
        user_resp = sb.auth.get_user(token)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Supabase session.",
        ) from exc

    user = getattr(user_resp, "user", None)
    email = (getattr(user, "email", None) or "").strip().lower()
    if not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user has no email.",
        )

    if settings.allowed_email_set and email not in settings.allowed_email_set:
        # Also check app_users table in case allowlist is managed dynamically
        res = (
            sb.table("app_users")
            .select("id, full_name")
            .eq("is_active", True)
            .ilike("email", email)
            .limit(1)
            .execute()
        )
        if not res.data:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Email is not allowlisted for Workshop Munim OS.",
            )

    display_name = (
        (getattr(user, "user_metadata", None) or {}).get("full_name")
        or email
    )
    current_user = CurrentUser(
        auth_type="supabase",
        identifier=email,
        display_name=display_name,
    )

    now_after = time.time()
    jwt_exp = _jwt_exp_epoch(token)
    ttl = (
        min(_BEARER_CACHE_TTL_SEC, jwt_exp - now_after - 5.0)
        if jwt_exp is not None
        else _BEARER_CACHE_TTL_SEC
    )
    if ttl > 0:
        with _BEARER_CACHE_LOCK:
            if len(_BEARER_CACHE) >= _BEARER_CACHE_MAX_ENTRIES:
                expired_keys = [k for k, (exp_ts, _) in _BEARER_CACHE.items() if now_after >= exp_ts]
                for k in expired_keys:
                    _BEARER_CACHE.pop(k, None)
                while len(_BEARER_CACHE) >= _BEARER_CACHE_MAX_ENTRIES:
                    _BEARER_CACHE.pop(next(iter(_BEARER_CACHE)), None)
            _BEARER_CACHE[cache_key] = (now_after + ttl, current_user)

    return current_user


def get_current_user(
    x_telegram_init_data: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> CurrentUser:
    """Authenticate either Telegram Mini App initData or Supabase Bearer JWT."""
    if x_telegram_init_data:
        current_user = verify_telegram_init_data(
            init_data=x_telegram_init_data,
            bot_token=settings.telegram_bot_token,
            allowed_ids=settings.allowed_telegram_id_set,
        )
        set_log_actor(current_user.identifier)
        return current_user

    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        current_user = verify_supabase_bearer_token(token, settings)
        set_log_actor(current_user.identifier)
        return current_user

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required (Telegram initData or Bearer token).",
    )
