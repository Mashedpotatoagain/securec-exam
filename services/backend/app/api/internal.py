"""Internal API for execution workers (ADR-004).

Authenticated with the worker token only. In production this router is served
by ``app.internal_main`` on a private listener and is not part of the public
application at all.
"""

from __future__ import annotations

import secrets
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import forbidden, unauthorized
from app.core.util import ok
from app.db import get_db, session_factory
from app.services import jobs

router = APIRouter(prefix="/internal/v1/worker", tags=["internal"], include_in_schema=False)

_WORKER_ID = r"^[A-Za-z0-9._:-]{3,80}$"


def require_worker(request: Request) -> None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    expected = get_settings().worker_token
    if scheme.lower() != "bearer" or not secrets.compare_digest(token.strip().encode(), expected.encode()):
        raise unauthorized("WORKER_UNAUTHENTICATED", "A valid worker token is required")


class HeartbeatIn(BaseModel):
    worker_id: str = Field(pattern=_WORKER_ID)
    sandbox: str = Field(max_length=40)
    selftest_passed: bool
    info: dict[str, Any] = Field(default_factory=dict)


class ClaimIn(BaseModel):
    worker_id: str = Field(pattern=_WORKER_ID)
    wait_seconds: float = Field(default=5.0, ge=0, le=15)


class ResultIn(BaseModel):
    worker_id: str = Field(pattern=_WORKER_ID)
    result: dict[str, Any]


@router.post("/heartbeat", dependencies=[Depends(require_worker)])
def heartbeat(body: HeartbeatIn, db: Session = Depends(get_db)):
    jobs.worker_heartbeat(db, body.worker_id, body.sandbox, body.selftest_passed, body.info)
    return ok({"accepted": True})


@router.post("/claim", dependencies=[Depends(require_worker)])
def claim(body: ClaimIn):
    """Long-poll for the next job. Each attempt uses its own short transaction."""
    deadline = time.monotonic() + body.wait_seconds
    factory = session_factory()
    with factory() as db:
        refusal = jobs.worker_refusal(db, body.worker_id)
    if refusal:
        raise forbidden("WORKER_NOT_ACCEPTED", f"No jobs for this worker: {refusal}")
    while True:
        with factory() as db:
            payload = jobs.claim_next(db, body.worker_id)
        if payload is not None or time.monotonic() >= deadline:
            return ok({"job": payload})
        time.sleep(0.2)


@router.get("/jobs/{job_id}/cancelled", dependencies=[Depends(require_worker)])
def cancelled(job_id: uuid.UUID, db: Session = Depends(get_db)):
    return ok({"cancelled": jobs.is_cancelled(db, job_id)})


@router.post("/jobs/{job_id}/result", dependencies=[Depends(require_worker)])
def result(job_id: uuid.UUID, body: ResultIn, db: Session = Depends(get_db)):
    accepted = jobs.complete(db, body.worker_id, job_id, body.result)
    return ok({"accepted": accepted})
