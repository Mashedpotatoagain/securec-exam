"""Health and time endpoints. Unauthenticated; they reveal nothing sensitive."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import __version__
from app.core.config import get_settings
from app.core.util import iso, ok, utcnow
from app.db import get_db
from app.services import preflight

router = APIRouter(prefix="/health", tags=["health"])


@router.get("", summary="Liveness and service identity")
def health():
    settings = get_settings()
    return ok(
        {
            "service": "securec-exam",
            "status": "ok",
            "version": __version__,
            "institution": settings.institution_name,
            "min_client_version": settings.min_client_version,
            "server_time": iso(utcnow()),
        }
    )


@router.get("/time", summary="Server time, for client clock-offset measurement")
def server_time():
    return ok({"server_time": iso(utcnow())})


@router.get("/ready", summary="Readiness: database, cache and execution workers")
def ready(db: Session = Depends(get_db)):
    settings = get_settings()
    checks: dict[str, str] = {}
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "unavailable"
    if settings.redis_url:
        try:
            import redis

            redis.Redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2).ping()
            checks["redis"] = "ok"
        except Exception:
            checks["redis"] = "unavailable"
    else:
        checks["redis"] = "not-configured"
    workers = 0
    if checks["database"] == "ok":
        try:
            workers = preflight.live_worker_count(db)
            checks["execution_workers"] = "ok" if workers else "none-connected"
        except Exception:
            checks["execution_workers"] = "unknown"
    else:
        # The worker list is in the database. Asking again would only wait for
        # a second connection time-out before saying what is already known.
        checks["execution_workers"] = "unknown"
    # Saving and submitting work without workers, so only the database (and
    # Redis when configured) decide readiness.
    healthy = checks["database"] == "ok" and checks["redis"] in ("ok", "not-configured")
    body = ok({"ready": healthy, "checks": checks, "workers": workers, "server_time": iso(utcnow())})
    return JSONResponse(body, status_code=200 if healthy else 503)
