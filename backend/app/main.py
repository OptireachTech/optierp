"""OptiReach ERP — FastAPI application factory.

Run locally with:  uvicorn app.main:app --reload
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.field_masking import FieldMaskingMiddleware
from app.core.idempotency import IdempotencyReplay, replay_response
from app.core.logging import configure_logging, get_logger, new_trace_id
from app.core.production_guard import enforce as enforce_production_config
from app.core.rate_limit import install_proxy_headers
from app.core.scheduler import shutdown_scheduler, start_scheduler
from app.core.websocket import ws_manager
from app.services.audit import request_ip_var
from app.services.secretarial.approvals import ApprovalRequired

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.debug)
    if settings.scheduler_enabled:
        start_scheduler()
    try:
        await ws_manager.startup()
    except Exception:  # noqa: BLE001 — realtime is optional in local dev
        logger.warning("websocket_redis_unavailable", redis_url=settings.redis_url)
    try:
        from app.services.storage import ensure_bucket

        await ensure_bucket()
    except Exception:  # noqa: BLE001 — never block startup; uploads just fail until it's up
        logger.warning("object_storage_unavailable")
    # A restart is precisely the event that strands a Tally import mid-run: the
    # task executing it died with the old process, and nothing else will ever
    # move it off "Importing". Sweep before serving traffic.
    try:
        from app.services.migration.background import reap_stale_runs

        await reap_stale_runs()
    except Exception:  # noqa: BLE001 — never block startup on housekeeping
        logger.warning("migration_reaper_startup_failed")
    try:
        from app.services.capture.background import reap_stale_captures

        await reap_stale_captures()
    except Exception:  # noqa: BLE001 — never block startup on housekeeping
        logger.warning("capture_reaper_startup_failed")
    logger.info("app_started", environment=settings.environment)
    yield
    await ws_manager.shutdown()
    shutdown_scheduler()


def create_app() -> FastAPI:
    settings = get_settings()
    # Production/staging refuse to start on published defaults (audit M1).
    enforce_production_config(settings)
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Modular ERP API — accounts, stock, buying, selling, CRM, "
        "manufacturing, projects, assets, quality and support.",
        lifespan=lifespan,
    )

    # Innermost: masks personal data in answers for callers not cleared to see it
    # (app/core/field_masking.py). Added first, so every other middleware wraps it.
    app.add_middleware(FieldMaskingMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        """Assign a trace_id and capture the client IP for the audit trail."""
        trace_id = new_trace_id()
        request_ip_var.set(request.client.host if request.client else None)
        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        await _record_delegated_read(request, response)
        return response

    async def _record_delegated_read(request: Request, response) -> None:
        """Plan §2.2.1: a delegated firm reading the client's books is recorded.

        Runs *after* the handler, so a request that was refused or failed never
        appears as a read that happened. One place covers every financial surface,
        which is what stops the next report added from having to remember.

        Reads ``request.state``, **not** the contextvars ``get_tenant_db`` also
        sets. Starlette's ``BaseHTTPMiddleware`` runs ``call_next`` in a separate
        task, so a contextvar set inside the handler reads as ``None`` back here —
        and would make this whole feature quietly do nothing.

        Failures are swallowed: a log this feature writes must never be the reason
        a report the user asked for fails to arrive.
        """
        acting_company_id = getattr(request.state, "acting_company_id", None)
        if acting_company_id is None or request.method != "GET":
            return
        if response.status_code >= 400:
            return
        from app.services.secretarial import access_log

        label = access_log.classify(request.url.path)
        user = getattr(request.state, "current_user", None)
        if label is None or user is None or user.company_id is None:
            return
        try:
            from app.core.database import async_session_factory, set_company_context

            async with async_session_factory() as db:
                await set_company_context(db, user.company_id)
                await access_log.record(
                    db,
                    label=label,
                    user_id=user.id,
                    company_id=user.company_id,
                    acting_company_id=acting_company_id,
                )
                await db.commit()
        except Exception:  # noqa: BLE001 — never fail a response over its own audit row
            logger.warning("delegated_read_log_failed", path=request.url.path)

    @app.exception_handler(IdempotencyReplay)
    async def idempotency_replay_handler(_request: Request, exc: IdempotencyReplay):
        """A retried write whose first attempt already succeeded: hand back that answer."""
        return replay_response(exc)

    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.envelope())

    @app.exception_handler(ApprovalRequired)
    async def approval_required_handler(
        _request: Request, exc: ApprovalRequired
    ) -> JSONResponse:
        """A guarded action that needs a second signature has been *filed*, not
        refused — 202, and the id of the request so the UI can say "submitted for
        approval" and link to it.

        A 4xx here would read as "you may not do this", which is the wrong thing to
        tell someone who may, and who has just done the first half of doing it.
        """
        return JSONResponse(
            status_code=202,
            content={
                "detail": (
                    "Submitted for approval. Someone else at your firm has to approve "
                    "this before it takes effect."
                ),
                "code": "ERR_APPROVAL_REQUIRED",
                "approval_id": str(exc.approval.id),
                "action": exc.approval.action,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc = [str(p) for p in first.get("loc", []) if p != "body"]
        return JSONResponse(
            status_code=422,
            content={
                "detail": first.get("msg", "Validation error"),
                "code": "ERR_VALIDATION",
                "field": ".".join(loc) or None,
            },
        )

    @app.get("/health", tags=["meta"], summary="Liveness probe", description="Returns ok.")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(api_v1_router, prefix=settings.api_v1_prefix)
    # Last, so it is the outermost layer: the trace/audit middleware, every rate limiter
    # and the portal access log must all see the real client, not the proxy (audit H2).
    install_proxy_headers(app, settings.trusted_proxy_ips)
    return app


app = create_app()
