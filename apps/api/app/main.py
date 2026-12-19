"""FastAPI application entrypoint for the Contexo API."""

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
import asyncio
import time

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.api.routes.import_jobs import start_worker, stop_worker
from app.services import space_events
from app.services.sync_suggestions import start_background_sync


class RedactQueryStringFromAccessLogs:
    """Remove OAuth callback codes/state from the ASGI scope before server access logging."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        try:
            await self.app(scope, receive, send)
        finally:
            if scope.get("type") == "http":
                scope["query_string"] = b""
                scope["raw_path"] = scope.get("path", "").encode("utf-8")


class ApiResponseMetrics:
    """Log route-level transfer metrics without inspecting or logging response content."""

    def __init__(self, app):
        self.app = app
        self.logger = get_logger(__name__)

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        response_bytes = 0
        status_code = 500
        rows_returned = None
        large_fields = None
        database_work_ms = None

        async def measured_send(message):
            nonlocal response_bytes, status_code, rows_returned, large_fields, database_work_ms
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = {key.lower(): value.decode("latin-1") for key, value in message.get("headers", [])}
                rows_returned = headers.get(b"x-response-rows")
                large_fields = headers.get(b"x-large-content-fields")
                database_work_ms = headers.get(b"x-database-work-ms")
            elif message["type"] == "http.response.body":
                response_bytes += len(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, receive, measured_send)
        finally:
            route = scope.get("route")
            endpoint = getattr(route, "path", scope.get("path", "unknown"))
            self.logger.info(
                "api_response_metrics",
                endpoint=endpoint,
                method=scope.get("method", ""),
                status_code=status_code,
                response_bytes=response_bytes,
                duration_ms=max(0, int((time.perf_counter() - started) * 1000)),
                rows_returned=rows_returned,
                large_content_fields=large_fields,
                database_work_ms=database_work_ms,
            )


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(debug=settings.debug)
    logger = get_logger(__name__)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "api_started",
            environment=settings.environment,
            api_prefix=settings.api_prefix,
        )
        worker_stop = start_worker()
        sync_stop = start_background_sync()
        worker = asyncio.create_task(_extraction_loop())
        event_listener_stop = None
        if settings.extraction_events_database_url:
            event_listener_stop = space_events.start_listener(settings.extraction_events_database_url)
        try:
            yield
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            if event_listener_stop:
                event_listener_stop.set()
            stop_worker(worker_stop)
            sync_stop.set()

    async def _extraction_loop() -> None:
        from app.services.extraction_worker import run_once
        while True:
            try:
                found = await asyncio.to_thread(run_once)
                await asyncio.sleep(0.25 if found else 3)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("extraction_worker_iteration_failed")
                await asyncio.sleep(5)

    app_lifespan = lifespan
    mcp_app = None
    if settings.mcp_enabled:
        from fastmcp.utilities.lifespan import combine_lifespans
        from app.mcp_server import create_mcp_app

        mcp_app = create_mcp_app(settings)
        app_lifespan = combine_lifespans(lifespan,mcp_app.lifespan)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=app_lifespan,
        docs_url="/docs" if settings.debug or settings.environment == "development" else None,
        redoc_url=None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.add_middleware(RedactQueryStringFromAccessLogs)
    app.add_middleware(ApiResponseMetrics)

    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_prefix)
    if mcp_app is not None:
        app.mount("/knowledge",mcp_app)
    return app


app = create_app()
