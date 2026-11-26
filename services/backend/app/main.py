"""Public application: REST API and WebSockets for students and staff."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import internal
from app.api.v1 import admin, auth, exams, health, questions, sessions, staff, submissions, ws
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.middleware import BodyLimitMiddleware, RequestContextMiddleware, configure_logging
from app.db import get_engine, session_scope
from app.models import Base
from app.services import auth as auth_service
from app.services.realtime import hub
from app.services.scheduler import Scheduler

log = logging.getLogger("securec.app")

DESCRIPTION = """
SecureC Exam API.

**Responses.** Success: `{"data": ..., "meta": {...}}`. Failure:
`{"error": {"code", "message", "details", "request_id"}}`.

**Authentication.** `Authorization: Bearer <access token>`. Access tokens last
15 minutes; exchange the refresh token at `/auth/refresh`.

**Authorisation.** Staff rights are scoped to an examination and, for
invigilators and teaching assistants, optionally to one group. Students can
reach only their own session.
"""


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    settings.assert_production_safe()
    if settings.auto_create_schema:
        Base.metadata.create_all(get_engine())
    try:
        with session_scope() as db:
            auth_service.ensure_roles(db)
    except Exception:
        log.exception("could not verify roles; has the database been migrated?")
    await hub.start(settings.redis_url)
    scheduler = Scheduler(run_sweepers=settings.run_scheduler)
    await scheduler.start()
    log.info("securec-exam %s started (%s)", __version__, settings.env)
    try:
        yield
    finally:
        await scheduler.stop()
        await hub.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    docs = settings.docs_enabled
    app = FastAPI(
        title="SecureC Exam",
        version=__version__,
        description=DESCRIPTION,
        lifespan=lifespan,
        docs_url="/api/v1/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json" if docs else None,
    )
    install_error_handlers(app)

    prefix = "/api/v1"
    for module in (auth, admin, exams, questions, sessions, staff, submissions, health):
        app.include_router(module.router, prefix=prefix)
    app.include_router(ws.router, prefix=prefix)
    if settings.serve_internal_api:
        app.include_router(internal.router)

    # Order matters: the last middleware added is the outermost.
    app.add_middleware(BodyLimitMiddleware, default_limit=settings.max_request_bytes, upload_limit=settings.max_upload_bytes)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Content-Disposition", "X-Request-ID", "Retry-After"],
        max_age=600,
    )
    app.add_middleware(RequestContextMiddleware, hsts=settings.is_production)
    return app


app = create_app()
