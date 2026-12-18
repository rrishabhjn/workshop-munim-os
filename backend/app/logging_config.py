"""Cloud Run-native structured JSON logging and per-request ContextVar correlation."""

from __future__ import annotations

from contextvars import ContextVar, Token
from datetime import datetime, timezone
import json
import logging
import os
import re
import sys
import uuid

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_TRACE_ID_RE = re.compile(r"^[A-Za-z0-9]{1,64}$")
_BOT_TOKEN_URL_RE = re.compile(r"bot\d+:[A-Za-z0-9_-]+")


def redact_sensitive_tokens(text: str) -> str:
    """Redact Telegram Bot API token segments from log strings."""
    return _BOT_TOKEN_URL_RE.sub("bot<REDACTED>", text)

_REQUEST_META_CTX: ContextVar[dict[str, str] | None] = ContextVar(
    "request_meta", default=None
)


def sanitize_request_id(raw: str | None) -> str:
    """Validate incoming X-Request-ID header or mint a compact 12-char hex correlation ID."""
    val = (raw or "").strip()
    if val and _REQUEST_ID_RE.match(val):
        return val
    return uuid.uuid4().hex[:12]


def parse_cloud_trace_id(header_val: str | None) -> str:
    """Extract Cloud Trace TRACE_ID from X-Cloud-Trace-Context (`TRACE_ID/SPAN_ID;o=TRACE_TRUE`)."""
    raw = (header_val or "").strip()
    if not raw:
        return ""
    trace_part = raw.split("/", 1)[0].strip()
    return trace_part if _TRACE_ID_RE.match(trace_part) else ""


def bind_request_context(
    request_id: str, trace_id: str = ""
) -> tuple[Token[dict[str, str] | None], dict[str, str]]:
    """Bind a fresh mutable correlation dict for the active HTTP request lifecycle."""
    meta = {
        "request_id": request_id,
        "trace_id": trace_id,
        "actor": "",
    }
    token = _REQUEST_META_CTX.set(meta)
    return token, meta


def reset_request_context(token: Token[dict[str, str] | None]) -> None:
    """Restore previous ContextVar state after request completion."""
    _REQUEST_META_CTX.reset(token)


def get_request_meta() -> dict[str, str]:
    """Return a copy of the active request correlation fields, if bound."""
    meta = _REQUEST_META_CTX.get()
    return dict(meta) if meta else {}


def set_log_actor(actor: str | None) -> None:
    """Attach authenticated actor identifier to the active request log context."""
    meta = _REQUEST_META_CTX.get()
    if meta is not None and actor:
        clean = str(actor).strip().lower()
        if clean:
            meta["actor"] = clean[:120]


class CloudRunJsonFormatter(logging.Formatter):
    """Format log records as single-line Cloud Run JSON with correlation fields."""

    def __init__(self, *, gcp_project_id: str = "") -> None:
        super().__init__()
        self.gcp_project_id = (gcp_project_id or "").strip()

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        payload: dict[str, object] = {
            "severity": record.levelname,
            "message": redact_sensitive_tokens(record.getMessage()),
            "logger": record.name,
            "timestamp": ts,
        }

        meta = _REQUEST_META_CTX.get() or {}
        request_id = getattr(record, "request_id", None) or meta.get("request_id")
        actor = getattr(record, "actor", None) or meta.get("actor")
        trace_id = getattr(record, "trace_id", None) or meta.get("trace_id")

        if request_id:
            payload["request_id"] = str(request_id)
        if actor:
            payload["actor"] = str(actor)
        if trace_id:
            if self.gcp_project_id:
                payload["logging.googleapis.com/trace"] = (
                    f"projects/{self.gcp_project_id}/traces/{trace_id}"
                )
            else:
                payload["trace_id"] = str(trace_id)

        for key in ("method", "path", "status_code", "duration_ms"):
            val = getattr(record, key, None)
            if val is not None:
                payload[key] = val

        if record.exc_info:
            payload["exception"] = redact_sensitive_tokens(
                self.formatException(record.exc_info)
            )

        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(*, app_env: str, gcp_project_id: str = "") -> None:
    """Configure root stdout JSON logging outside pytest runs."""
    _ = app_env
    if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(CloudRunJsonFormatter(gcp_project_id=gcp_project_id))

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    # Suppress duplicate unstructured Uvicorn access lines and httpx URL logs (contain Telegram token).
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
