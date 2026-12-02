"""Tests for Wave-1 backend & container hardening: async/sync, JSON logging, upload limits, and Docker/CORS."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from app.auth import CurrentUser, get_current_user
from app.logging_config import (
    CloudRunJsonFormatter,
    bind_request_context,
    get_request_meta,
    reset_request_context,
    set_log_actor,
)
from app.main import app
from app.services.parallel_reads import run_parallel
from tests.conftest import seed_goal_intelligence_sb

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_cloud_run_json_logging_and_parallel_context_propagation():
    formatter = CloudRunJsonFormatter(gcp_project_id="workshop-munim-os-514807")
    token, _ = bind_request_context("req-abc-123", "trace999deadbeef")
    try:
        # Simulate worker threads inside run_parallel setting actor & reading request_id/trace
        def _bind_in_worker():
            set_log_actor("Shreyansh@Workshop.Test")
            return get_request_meta()

        out = run_parallel(
            {
                "set": _bind_in_worker,
                "read": get_request_meta,
            }
        )
        assert out["set"]["request_id"] == "req-abc-123"
        assert get_request_meta()["actor"] == "shreyansh@workshop.test"

        record = logging.LogRecord(
            name="workshop_munim.http",
            level=logging.ERROR,
            pathname=__file__,
            lineno=42,
            msg="http_request",
            args=(),
            exc_info=None,
        )
        record.method = "POST"
        record.path = "/api/production/orders"
        record.status_code = 500
        record.duration_ms = 18.4
        try:
            raise ValueError("boom trace")
        except ValueError as err:
            record.exc_info = (type(err), err, err.__traceback__)

        parsed = json.loads(formatter.format(record))
        assert parsed["severity"] == "ERROR"
        assert parsed["message"] == "http_request"
        assert parsed["request_id"] == "req-abc-123"
        assert parsed["actor"] == "shreyansh@workshop.test"
        assert parsed["logging.googleapis.com/trace"] == (
            "projects/workshop-munim-os-514807/traces/trace999deadbeef"
        )
        assert parsed["method"] == "POST"
        assert parsed["path"] == "/api/production/orders"
        assert parsed["status_code"] == 500
        assert parsed["duration_ms"] == 18.4
        assert "ValueError: boom trace" in parsed["exception"]
    finally:
        reset_request_context(token)


@pytest.mark.asyncio
async def test_request_id_echo_and_global_500_json_handler():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r1 = await client.get("/health")
        assert r1.status_code == 200
        assert len(r1.headers.get("x-request-id", "")) == 12

        r2 = await client.get("/health", headers={"X-Request-ID": "trace-custom_01"})
        assert r2.status_code == 200
        assert r2.headers.get("x-request-id") == "trace-custom_01"

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="munim@workshop.test", auth_type="supabase", display_name="Shreyansh"
    )
    try:
        with patch(
            "app.routers.domains.get_supabase_admin",
            side_effect=RuntimeError("simulated database outage"),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                base_url="http://test",
            ) as client:
                r500 = await client.get("/api/me", headers={"X-Request-ID": "err-ref-77"})
        assert r500.status_code == 500
        assert r500.headers.get("x-request-id") == "err-ref-77"
        assert r500.json() == {
            "detail": "Internal server error (ref: err-ref-77)",
            "request_id": "err-ref-77",
        }
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_upload_size_and_file_count_caps_enforced():
    sb = seed_goal_intelligence_sb()
    sb.store["people"][0].update(
        {
            "email": "munim@workshop.test",
            "can_login_prod": True,
            "can_login_munim": True,
            "can_login_attendance": True,
        }
    )
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        identifier="munim@workshop.test", auth_type="supabase", display_name="Shreyansh"
    )
    over_5mb_img = b"\xff\xd8\xff" + b"a" * (5 * 1024 * 1024 + 64)
    small_img = b"\xff\xd8\xff" + b"a" * 64
    ok_6mb_pdf = b"%PDF-1.4\n" + b"b" * (6 * 1024 * 1024)
    over_10mb_pdf = b"%PDF-1.4\n" + b"b" * (10 * 1024 * 1024 + 64)
    over_5mb_audio = b"webm" + b"c" * (5 * 1024 * 1024 + 64)

    try:
        with (
            patch("app.routers.domains.get_supabase_admin", return_value=sb),
            patch("app.routers.domains.storage.upload_bytes", return_value="orders/prj-ambure/ok.pdf"),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                r_item = await client.post(
                    "/api/production/items/item-kitchen/photo",
                    files={"file": ("big.jpg", over_5mb_img, "image/jpeg")},
                )
                assert r_item.status_code == 413

                r_att_img = await client.post(
                    "/api/production/orders/prj-ambure/attachments",
                    files={"file": ("big.jpg", over_5mb_img, "image/jpeg")},
                )
                assert r_att_img.status_code == 413

                r_att_pdf_ok = await client.post(
                    "/api/production/orders/prj-ambure/attachments",
                    files={"file": ("boq.pdf", ok_6mb_pdf, "application/pdf")},
                )
                assert r_att_pdf_ok.status_code == 200, r_att_pdf_ok.text

                r_att_pdf_big = await client.post(
                    "/api/production/orders/prj-ambure/attachments",
                    files={"file": ("huge.pdf", over_10mb_pdf, "application/pdf")},
                )
                assert r_att_pdf_big.status_code == 413

                r_att_count = await client.post(
                    "/api/attendance/upload",
                    data={"month": "2026-12"},
                    files=[("files", (f"p{i}.jpg", small_img, "image/jpeg")) for i in range(5)],
                )
                assert r_att_count.status_code == 400

                r_att_file_big = await client.post(
                    "/api/attendance/upload",
                    data={"month": "2026-12"},
                    files=[("files", ("big.jpg", over_5mb_img, "image/jpeg"))],
                )
                assert r_att_file_big.status_code == 413

                r_agent_audio = await client.post(
                    "/api/agent/turn",
                    data={"domain_scope": "production"},
                    files={"audio": ("voice.webm", over_5mb_audio, "audio/webm")},
                )
                assert r_agent_audio.status_code == 413

                r_agent_img = await client.post(
                    "/api/agent/turn",
                    data={"domain_scope": "production"},
                    files={"attachment": ("slip.jpg", over_5mb_img, "image/jpeg")},
                )
                assert r_agent_img.status_code == 413
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_dockerfile_and_cors_hardening_contracts():
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "RUN npm ci" in dockerfile
    assert "RUN npm install" not in dockerfile
    assert "USER appuser" in dockerfile
    assert "--timeout-graceful-shutdown 15" in dockerfile

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        preflight = await client.options(
            "/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "PATCH",
                "Access-Control-Request-Headers": "Authorization,X-Request-ID",
            },
        )
        cors_get = await client.get(
            "/health",
            headers={"Origin": "http://localhost:5173"},
        )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"
    allow_methods = preflight.headers.get("access-control-allow-methods", "")
    allow_headers = preflight.headers.get("access-control-allow-headers", "")
    assert "PATCH" in allow_methods and "*" not in allow_methods
    assert "X-Request-ID" in allow_headers and "*" not in allow_headers
    assert cors_get.status_code == 200
    assert cors_get.headers.get("access-control-expose-headers") == "X-Request-ID"
