"""FastAPI application entrypoint for the Contexo API."""

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
import asyncio

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.api.routes.import_jobs import start_worker, stop_worker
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
        try:
            yield
        finally:
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass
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

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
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

    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_prefix)
    return app


app = create_app()
