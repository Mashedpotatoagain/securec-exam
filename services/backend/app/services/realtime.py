"""Real-time fan-out to WebSocket clients.

REST handlers run in worker threads; WebSockets live on the event loop. The hub
bridges the two: :meth:`Hub.publish` and :meth:`Hub.mark_dirty` may be called
from any thread.

With Redis configured, messages travel through a pub/sub channel so every API
process delivers to its own sockets. Without Redis, delivery is in-process only.

Redis is a convenience here, never a dependency of saving or submitting. Its
calls have short time-outs; after one fails, messages are delivered to this
process's own sockets and Redis is left alone for a few seconds, so a Redis
server that is down or not answering cannot hold request threads. The listener
subscribes again by itself when the connection is lost: a Redis restart must not
need a restart of the application.

Monitoring updates are coalesced: a changed session is marked dirty and a
one-second ticker sends a single batch per examination.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from fastapi import WebSocket

log = logging.getLogger("securec.realtime")

CHANNEL = "securec:realtime"
# A publish runs in a request thread or in the one-second monitoring tick.
PUBLISH_TIMEOUT_SECONDS = 1.0
# After a failed publish, deliver locally for this long before trying Redis again.
RETRY_AFTER_FAILURE_SECONDS = 5.0
# The listener waits this long, doubling up to the maximum, before subscribing again.
RESUBSCRIBE_MIN_SECONDS = 0.5
RESUBSCRIBE_MAX_SECONDS = 5.0
# An idle subscription is checked this often, so a server that vanished is noticed.
LISTENER_HEALTH_CHECK_SECONDS = 10


def monitor_topic(exam_id: uuid.UUID | str) -> str:
    return f"monitor:{exam_id}"


def session_topic(session_id: uuid.UUID | str) -> str:
    return f"session:{session_id}"


@dataclass(eq=False)
class Subscriber:
    socket: WebSocket
    group_id: str | None = None  # restrict monitoring messages to one group


class Hub:
    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: dict[str, set[Subscriber]] = defaultdict(set)
        self._dirty: dict[str, set[str]] = defaultdict(set)
        self._dirty_lock = threading.Lock()
        self._redis_sync = None
        self._listener: asyncio.Task[None] | None = None
        self._listening = False  # the subscription is confirmed by Redis
        self._unavailable_until = 0.0

    @property
    def listening(self) -> bool:
        """Whether this process currently receives what other processes publish."""
        return self._listening

    # ----- lifecycle -------------------------------------------------------

    async def start(self, redis_url: str | None, clients: tuple[Any, Any] | None = None) -> None:
        """Attach to the running event loop and, with Redis, start listening.

        ``clients`` is ``(synchronous client, asynchronous client)`` and exists
        so tests can supply an in-memory Redis.
        """
        self._loop = asyncio.get_running_loop()
        if clients is not None:
            self._redis_sync = clients[0]
            self._listener = asyncio.create_task(self._listen(clients[1]))
        elif redis_url:
            import redis
            import redis.asyncio as aioredis

            self._redis_sync = redis.Redis.from_url(
                redis_url, socket_timeout=PUBLISH_TIMEOUT_SECONDS, socket_connect_timeout=PUBLISH_TIMEOUT_SECONDS
            )
            # No read time-out: waiting for the next message is the normal state.
            listener = aioredis.from_url(
                redis_url, socket_connect_timeout=2.0, health_check_interval=LISTENER_HEALTH_CHECK_SECONDS
            )
            self._listener = asyncio.create_task(self._listen(listener))

    async def stop(self) -> None:
        if self._listener:
            self._listener.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._listener
        self._listener = None
        self._listening = False
        self._unavailable_until = 0.0
        self._redis_sync = None
        self._loop = None
        self._subscribers.clear()

    async def _listen(self, client) -> None:  # type: ignore[no-untyped-def]
        """Receive from Redis for as long as the process runs.

        When the connection is lost (Redis restarted, a network fault) the
        subscription is made again. It used to end there, silently: after a
        Redis restart every process went on publishing to a channel nobody was
        listening to, and no dashboard or student received anything until the
        application itself was restarted.
        """
        delay = RESUBSCRIBE_MIN_SECONDS
        reported = False
        try:
            while True:
                pubsub = client.pubsub()
                try:
                    await pubsub.subscribe(CHANNEL)
                    async for raw in pubsub.listen():
                        kind = raw.get("type")
                        if kind == "subscribe":
                            self._listening = True
                            delay = RESUBSCRIBE_MIN_SECONDS
                            if reported:
                                log.warning("realtime: connected to Redis again; live updates from other processes resume")
                                reported = False
                            continue
                        if kind != "message":
                            continue
                        try:
                            envelope = json.loads(raw["data"])
                            await self._deliver(envelope["topic"], envelope["message"])
                        except Exception:
                            log.exception("failed to deliver realtime message")
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if not reported:
                        log.error(
                            "realtime: lost the connection to Redis (%s); delivering within this process only "
                            "and trying again", type(exc).__name__,
                        )
                        reported = True
                finally:
                    self._listening = False
                    with contextlib.suppress(Exception):
                        await pubsub.aclose()
                await asyncio.sleep(delay)
                delay = min(delay * 2, RESUBSCRIBE_MAX_SECONDS)
        finally:
            self._listening = False
            with contextlib.suppress(Exception):
                await client.aclose()

    # ----- subscriptions (event loop only) ---------------------------------

    def subscribe(self, topic: str, subscriber: Subscriber) -> None:
        self._subscribers[topic].add(subscriber)

    def unsubscribe(self, topic: str, subscriber: Subscriber) -> None:
        subscribers = self._subscribers.get(topic)
        if subscribers:
            subscribers.discard(subscriber)
            if not subscribers:
                self._subscribers.pop(topic, None)

    def subscriber_count(self, topic: str) -> int:
        return len(self._subscribers.get(topic, ()))

    # ----- publishing (any thread) -----------------------------------------

    def publish(self, topic: str, message: dict[str, Any]) -> None:
        if self._redis_sync is not None and time.monotonic() >= self._unavailable_until:
            try:
                self._redis_sync.publish(CHANNEL, json.dumps({"topic": topic, "message": message}))
                if self._listening:
                    return  # this process's own sockets are served by its listener
                # Published for the other processes, but this one is not subscribed just now:
                # its own sockets are served directly below.
            except Exception as exc:
                self._unavailable_until = time.monotonic() + RETRY_AFTER_FAILURE_SECONDS
                log.error("realtime: cannot publish to Redis (%s); delivering within this process only", type(exc).__name__)
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(self._deliver(topic, message), loop)
        except RuntimeError:
            pass

    def mark_dirty(self, exam_id: uuid.UUID | str, session_id: uuid.UUID | str) -> None:
        with self._dirty_lock:
            self._dirty[str(exam_id)].add(str(session_id))

    def take_dirty(self) -> dict[str, set[str]]:
        with self._dirty_lock:
            dirty, self._dirty = self._dirty, defaultdict(set)
        return dirty

    # ----- delivery (event loop only) --------------------------------------

    async def _deliver(self, topic: str, message: dict[str, Any]) -> None:
        subscribers = list(self._subscribers.get(topic, ()))
        if not subscribers:
            return
        for subscriber in subscribers:
            payload = _filter_for(subscriber, message)
            if payload is None:
                continue
            try:
                await subscriber.socket.send_json(payload)
            except Exception:
                self.unsubscribe(topic, subscriber)


def _filter_for(subscriber: Subscriber, message: dict[str, Any]) -> dict[str, Any] | None:
    """Apply a group restriction to a monitoring message.

    A message about a student carries ``group_id`` (possibly ``None`` for a
    student in no group). A group-limited subscriber receives it only when the
    group matches exactly; an ungrouped student's data is not theirs to see.
    Messages without a ``group_id`` key concern the examination as a whole
    (for example its status) and go to everyone.

    Counters are published once for the whole examination (``group_id`` is
    ``None``) and once per group; each subscriber gets the one for its scope.
    """
    if message.get("type") == "overview":
        return message if message.get("group_id") == subscriber.group_id else None
    if subscriber.group_id is None:
        return message
    if "items" in message and isinstance(message["items"], list):
        items = [i for i in message["items"] if i.get("group_id") == subscriber.group_id]
        if not items:
            return None
        return {**message, "items": items}
    if "group_id" in message and message["group_id"] != subscriber.group_id:
        return None
    return message


hub = Hub()
