"""DisasterIQ API application."""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes import (
    agents,
    analysis,
    auth,
    evaluation,
    geospatial,
    ingestion,
    jobs,
    planning,
    reports,
    scenarios,
    system,
)
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.runtime import STARTED_AT
from app.core.security import decode_token
from app.database.models import Base
from app.database.session import engine
from app.services.rate_limit import limiter

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    Base.metadata.create_all(bind=engine)
    if settings.seed_demo_data:
        from app.demo.seed import seed_if_empty

        try:
            seed_if_empty()
        except Exception:  # seeding must never block startup
            log.exception("Demo seeding failed; starting with an empty database")
    log.info("DisasterIQ API ready (environment=%s)", settings.environment)
    yield
    log.info("DisasterIQ API shutting down")


app = FastAPI(
    title="DisasterIQ API",
    description=(
        "Agentic AI disaster assessment and emergency response intelligence. "
        "Modules: ingestion, computer vision, georeferencing, damage assessment, "
        "geospatial analysis, multi-agent reasoning, risk prioritisation and response planning."
    ),
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    path = request.url.path

    # Static media is access-controlled: a bearer token or ?access_token= is required.
    if path.startswith("/static/"):
        token = request.query_params.get("access_token")
        if not token:
            header = request.headers.get("authorization", "")
            token = header[7:] if header.lower().startswith("bearer ") else None
        if not token or not decode_token(token):
            return JSONResponse({"detail": "Authentication required for media access."}, status_code=401)

    # Coarse global rate limit (per client IP).
    client = request.client.host if request.client else "unknown"
    if not limiter.allow(f"global:{client}", limit=settings.rate_limit_per_minute, window_s=60):
        return JSONResponse({"detail": "Too many requests. Slow down."}, status_code=429)

    started = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.1f}"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(self), camera=(), microphone=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    if path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    errors = [
        {"field": ".".join(str(p) for p in err.get("loc", [])[1:]), "message": err.get("msg", "")}
        for err in exc.errors()
    ]
    return JSONResponse(
        {"detail": "Validation failed.", "errors": errors},
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
    )


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):
    log.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(
        {"detail": "An unexpected server error occurred. The incident was logged with a trace reference."},
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


for router in (
    auth.router,
    scenarios.router,
    ingestion.router,
    jobs.router,
    analysis.router,
    geospatial.router,
    agents.router,
    planning.router,
    reports.router,
    evaluation.router,
    system.router,
):
    app.include_router(router, prefix="/api")

settings.storage_path.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(settings.storage_path)), name="static")


@app.get("/api/health", tags=["system"])
def health():
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
        "uptime_s": round(time.time() - STARTED_AT, 1),
    }


@app.get("/", include_in_schema=False)
def root():
    return {
        "service": settings.app_name,
        "docs": "/api/docs",
        "health": "/api/health",
        "note": "DisasterIQ decision-support API. Simulated exercise data unless stated otherwise.",
    }
