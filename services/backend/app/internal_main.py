"""Private application for execution workers.

Run this on an interface reachable only from the worker network, for example::

    uvicorn app.internal_main:app --host 10.0.0.5 --port 8100

It serves nothing but ``/internal/v1/worker/*`` and a liveness probe, and it
accepts only the worker token.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.api import internal
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.middleware import BodyLimitMiddleware, RequestContextMiddleware, configure_logging
from app.services.realtime import hub


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Connect the realtime hub so "your job has finished" reaches the student.

    This process has no WebSocket clients of its own. With Redis configured it
    publishes to the channel the public API processes listen on. Without Redis
    the message goes nowhere and the student application's polling picks the
    result up instead.
    """
    await hub.start(get_settings().redis_url)
    try:
        yield
    finally:
        await hub.stop()


def create_internal_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="SecureC Exam internal API", version=__version__, docs_url=None, redoc_url=None, openapi_url=None,
        lifespan=lifespan,
    )
    install_error_handlers(app)
    app.include_router(internal.router)

    @app.get("/internal/health", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}

    # Results carry program output for every test case, so allow more than the public limit.
    app.add_middleware(BodyLimitMiddleware, default_limit=8 * 1024 * 1024, upload_limit=8 * 1024 * 1024)
    app.add_middleware(RequestContextMiddleware)
    return app


app = create_internal_app()
