"""Authenticated WebSocket channels.

Protocol: the client connects and must send ``{"type": "auth", "token": ...}``
within five seconds. Tokens therefore never appear in a URL or a proxy log.
Because access tokens are short-lived, the client re-sends ``auth`` with its
new token after each refresh; a socket whose token has lapsed is closed.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.util import iso, utcnow
from app.db import session_factory
from app.models import Examination, ExaminationSession
from app.security.deps import principal_from_token
from app.security.permissions import Cap, resolve_exam_access
from app.security.tokens import decode_access_token
from app.services import monitoring, sessions
from app.services.realtime import Subscriber, hub, monitor_topic, session_topic

router = APIRouter()
log = logging.getLogger("securec.ws")

AUTH_TIMEOUT_SECONDS = 5
TOKEN_GRACE_SECONDS = 60
CLOSE_UNAUTHENTICATED = 4401
CLOSE_FORBIDDEN = 4403


def _origin_allowed(websocket: WebSocket) -> bool:
    origin = websocket.headers.get("origin")
    if not origin:
        return True  # non-browser client
    return origin in get_settings().origin_list


def _authorise_session(token: str, session_id: uuid.UUID) -> dict[str, Any]:
    with session_factory()() as db:
        principal = principal_from_token(db, token)
        session = db.get(ExaminationSession, session_id)
        if session is None or session.user_id != principal.id:
            raise ApiError(404, "NOT_FOUND", "Session was not found")
        exam = db.get(Examination, session.exam_id)
        assert exam is not None
        return {"type": "ready", **sessions.clock_view(exam, session)}


def _authorise_monitor(token: str, exam_id: uuid.UUID) -> tuple[dict[str, Any], str | None]:
    with session_factory()() as db:
        principal = principal_from_token(db, token)
        exam = db.get(Examination, exam_id)
        if exam is None:
            raise ApiError(404, "NOT_FOUND", "Examination was not found")
        access = resolve_exam_access(db, principal, exam)
        if not access.can(Cap.MONITOR):
            raise ApiError(403, "FORBIDDEN", "You are not permitted to monitor this examination")
        snapshot = {
            "type": "snapshot",
            "exam_status": exam.status,
            "items": monitoring.session_rows(db, exam_id, group_id=access.group_id),
            **monitoring.overview(db, exam_id, access.group_id),
        }
        return snapshot, str(access.group_id) if access.group_id else None


async def _first_auth(websocket: WebSocket) -> str | None:
    try:
        message = await asyncio.wait_for(websocket.receive_json(), AUTH_TIMEOUT_SECONDS)
    except Exception:
        return None
    if not isinstance(message, dict) or message.get("type") != "auth" or not isinstance(message.get("token"), str):
        return None
    return message["token"]


async def _serve(websocket: WebSocket, topic: str, subscriber: Subscriber, token: str) -> None:
    """Keep the socket open, answering pings and accepting refreshed tokens."""
    expires = float(decode_access_token(token)["exp"])
    hub.subscribe(topic, subscriber)
    try:
        while True:
            remaining = expires + TOKEN_GRACE_SECONDS - time.time()
            if remaining <= 0:
                await websocket.close(CLOSE_UNAUTHENTICATED, "token expired")
                return
            try:
                message = await asyncio.wait_for(websocket.receive_json(), timeout=min(remaining, 30))
            except TimeoutError:
                continue
            if not isinstance(message, dict):
                continue
            if message.get("type") == "ping":
                await websocket.send_json({"type": "pong", "server_time": iso(utcnow())})
            elif message.get("type") == "auth" and isinstance(message.get("token"), str):
                try:
                    expires = float(decode_access_token(message["token"])["exp"])
                except ApiError:
                    await websocket.close(CLOSE_UNAUTHENTICATED, "invalid token")
                    return
    except WebSocketDisconnect:
        return
    except Exception as exc:  # a broken socket must never take the server down
        log.debug("websocket closed on %s: %r", topic, exc)
    finally:
        hub.unsubscribe(topic, subscriber)


@router.websocket("/ws/session/{session_id}")
async def session_socket(websocket: WebSocket, session_id: uuid.UUID) -> None:
    if not _origin_allowed(websocket):
        await websocket.close(CLOSE_FORBIDDEN)
        return
    await websocket.accept()
    token = await _first_auth(websocket)
    if token is None:
        await websocket.close(CLOSE_UNAUTHENTICATED, "authentication required")
        return
    try:
        ready = await run_in_threadpool(_authorise_session, token, session_id)
    except ApiError as exc:
        await websocket.close(CLOSE_FORBIDDEN if exc.status_code in (403, 404) else CLOSE_UNAUTHENTICATED, exc.code)
        return
    await websocket.send_json(ready)
    await _serve(websocket, session_topic(session_id), Subscriber(websocket), token)


@router.websocket("/ws/monitor/{exam_id}")
async def monitor_socket(websocket: WebSocket, exam_id: uuid.UUID) -> None:
    if not _origin_allowed(websocket):
        await websocket.close(CLOSE_FORBIDDEN)
        return
    await websocket.accept()
    token = await _first_auth(websocket)
    if token is None:
        await websocket.close(CLOSE_UNAUTHENTICATED, "authentication required")
        return
    try:
        snapshot, group_id = await run_in_threadpool(_authorise_monitor, token, exam_id)
    except ApiError as exc:
        await websocket.close(CLOSE_FORBIDDEN if exc.status_code in (403, 404) else CLOSE_UNAUTHENTICATED, exc.code)
        return
    await websocket.send_json(snapshot)
    await _serve(websocket, monitor_topic(exam_id), Subscriber(websocket, group_id), token)
