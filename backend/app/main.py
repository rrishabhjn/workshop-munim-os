from contextlib import asynccontextmanager
import logging
from pathlib import Path
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings, validate_production_security
from app.services import http_clients
from app.logging_config import (
    bind_request_context,
    configure_logging,
    parse_cloud_trace_id,
    reset_request_context,
    sanitize_request_id,
)
from app.routers import cron, domains, telegram

settings = get_settings()
configure_logging(
    app_env=settings.app_env,
    gcp_project_id=settings.gcp_project_id,
)
logger = logging.getLogger("workshop_munim.http")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_production_security(get_settings())
    try:
        yield
    finally:
        await http_clients.close_loop_async_clients()


app = FastAPI(
    title="Workshop Munim OS API",
    version="0.2.0",
    docs_url="/docs" if settings.app_env != "production" else None,
    redoc_url=None,
    lifespan=lifespan,
)


@app.middleware("http")
async def request_observability_middleware(request: Request, call_next):
    """Attach correlation ID / Cloud Trace context, structured access log, and safe 500 JSON ref."""
    req_id = sanitize_request_id(request.headers.get("x-request-id"))
    trace_id = parse_cloud_trace_id(request.headers.get("x-cloud-trace-context"))
    token, _ = bind_request_context(req_id, trace_id)
    request.state.request_id = req_id
    t0 = time.perf_counter()

    try:
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            logger.exception(
                "Unhandled server error",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": 500,
                    "duration_ms": duration_ms,
                },
            )
            return JSONResponse(
                status_code=500,
                content={
                    "detail": f"Internal server error (ref: {req_id})",
                    "request_id": req_id,
                },
                headers={"X-Request-ID": req_id},
            )

        duration_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        response.headers["X-Request-ID"] = req_id
        if not (request.url.path == "/health" and response.status_code < 400):
            level = (
                logging.ERROR
                if response.status_code >= 500
                else (logging.WARNING if response.status_code >= 400 else logging.INFO)
            )
            logger.log(
                level,
                "http_request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )
        return response
    finally:
        reset_request_context(token)


# Register CORSMiddleware AFTER observability middleware so CORS wraps outermost (even on 500s).
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.app_base_url, "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-Telegram-Init-Data",
        "X-Request-ID",
        "X-Cron-Secret",
    ],
    expose_headers=["X-Request-ID"],
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "env": settings.app_env}


@app.get("/api/public-config")
async def public_config() -> dict[str, str]:
    """Return only public Supabase client config so browser OAuth works even if build args are omitted."""
    s = get_settings()
    return {
        "supabase_url": s.supabase_url,
        "supabase_publishable_key": s.supabase_publishable_key,
    }


app.include_router(telegram.router)
app.include_router(domains.router)
app.include_router(cron.router)

# Serve built React PWA / Telegram Mini App (/production, /inventory, /attendance, and /munim deep links)
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if FRONTEND_DIST.exists():
    @app.get("/")
    @app.get("/production")
    @app.get("/production/{rest_of_path:path}")
    @app.get("/inventory")
    @app.get("/inventory/{rest_of_path:path}")
    @app.get("/attendance")
    @app.get("/attendance/{rest_of_path:path}")
    @app.get("/munim")
    @app.get("/munim/{rest_of_path:path}")
    async def spa_domain_routes(rest_of_path: str = "") -> FileResponse:
        _ = rest_of_path
        return FileResponse(
            str(FRONTEND_DIST / "index.html"),
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )

    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
