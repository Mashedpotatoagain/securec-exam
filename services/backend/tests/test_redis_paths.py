"""The Redis-backed implementations, exercised against an in-memory Redis.

``fakeredis`` implements the Redis commands in process. These tests show that
the code speaks the protocol correctly; they do not replace a run against a
real Redis server, which was not available during development.
"""

from __future__ import annotations

import asyncio

import fakeredis
import pytest

from app.security.ratelimit import InMemoryRateLimiter, RedisRateLimiter
from app.services.realtime import CHANNEL, Hub, Subscriber


class FakeSocket:
    def __init__(self) -> None:
        self.received: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.received.append(payload)


@pytest.mark.parametrize("make", [lambda: InMemoryRateLimiter(), lambda: RedisRateLimiter(fakeredis.FakeRedis())])
def test_rate_limiters_behave_the_same(make) -> None:
    limiter = make()
    results = [limiter.hit("login:id:someone", 3, 60) for _ in range(5)]
    assert [allowed for allowed, _ in results] == [True, True, True, False, False]
    assert all(1 <= retry <= 61 for _, retry in results)
    # Another key has its own budget.
    assert limiter.hit("login:id:other", 3, 60)[0] is True
    limiter.reset()
    assert limiter.hit("login:id:someone", 3, 60)[0] is True


def test_redis_rate_limit_is_shared_between_processes() -> None:
    server = fakeredis.FakeServer()
    first = RedisRateLimiter(fakeredis.FakeRedis(server=server))
    second = RedisRateLimiter(fakeredis.FakeRedis(server=server))  # another API process
    assert first.hit("k", 2, 60)[0] and second.hit("k", 2, 60)[0]
    assert first.hit("k", 2, 60)[0] is False and second.hit("k", 2, 60)[0] is False
    keys = list(fakeredis.FakeRedis(server=server).scan_iter("securec:rl:*"))
    assert len(keys) == 1
    assert 0 < fakeredis.FakeRedis(server=server).ttl(keys[0]) <= 61  # counters expire by themselves


def test_messages_published_in_one_process_reach_sockets_in_another() -> None:
    async def scenario() -> tuple[list[dict], list[dict], list[dict]]:
        server = fakeredis.FakeServer()
        publisher, receiver = Hub(), Hub()  # two API processes sharing one Redis
        await publisher.start(None, (fakeredis.FakeRedis(server=server), fakeredis.FakeAsyncRedis(server=server)))
        await receiver.start(None, (fakeredis.FakeRedis(server=server), fakeredis.FakeAsyncRedis(server=server)))
        everyone, group_a, elsewhere = FakeSocket(), FakeSocket(), FakeSocket()
        receiver.subscribe("monitor:exam-1", Subscriber(everyone))  # type: ignore[arg-type]
        receiver.subscribe("monitor:exam-1", Subscriber(group_a, "A"))  # type: ignore[arg-type]
        receiver.subscribe("monitor:exam-2", Subscriber(elsewhere))  # type: ignore[arg-type]
        await asyncio.sleep(0.2)  # let both listeners subscribe

        # publish() is called from request threads in production.
        await asyncio.to_thread(publisher.publish, "monitor:exam-1", {"type": "alert", "session_id": "s1", "group_id": "A"})
        await asyncio.to_thread(publisher.publish, "monitor:exam-1", {"type": "alert", "session_id": "s2", "group_id": "B"})
        await asyncio.to_thread(publisher.publish, "monitor:exam-1", {"type": "exam", "status": "ACTIVE"})
        for _ in range(50):
            if len(everyone.received) == 3:
                break
            await asyncio.sleep(0.05)
        await publisher.stop()
        await receiver.stop()
        return everyone.received, group_a.received, elsewhere.received

    everyone, group_a, elsewhere = asyncio.run(scenario())
    assert [m.get("session_id", m["type"]) for m in everyone] == ["s1", "s2", "exam"]
    assert [m.get("session_id", m["type"]) for m in group_a] == ["s1", "exam"]  # the group restriction still applies
    assert elsewhere == []


def test_publish_uses_the_shared_channel() -> None:
    async def scenario() -> list[bytes]:
        server = fakeredis.FakeServer()
        hub = Hub()
        observer = fakeredis.FakeRedis(server=server).pubsub()
        observer.subscribe(CHANNEL)
        await hub.start(None, (fakeredis.FakeRedis(server=server), fakeredis.FakeAsyncRedis(server=server)))
        await asyncio.to_thread(hub.publish, "session:abc", {"type": "job", "job_id": "j", "status": "COMPLETED"})
        await asyncio.sleep(0.1)
        await hub.stop()
        return [m["data"] for m in iter(lambda: observer.get_message(timeout=0.2), None) if m["type"] == "message"]

    messages = asyncio.run(scenario())
    assert len(messages) == 1 and b'"topic": "session:abc"' in messages[0]


def test_a_broken_socket_is_dropped_without_affecting_the_others() -> None:
    class Broken(FakeSocket):
        async def send_json(self, payload: dict) -> None:
            raise RuntimeError("connection reset")

    async def scenario() -> tuple[int, list[dict]]:
        hub = Hub()
        await hub.start(None)
        good, bad = FakeSocket(), Broken()
        hub.subscribe("t", Subscriber(bad))  # type: ignore[arg-type]
        hub.subscribe("t", Subscriber(good))  # type: ignore[arg-type]
        hub.publish("t", {"type": "exam", "status": "ACTIVE"})
        await asyncio.sleep(0.1)
        count = hub.subscriber_count("t")
        await hub.stop()
        return count, good.received

    count, received = asyncio.run(scenario())
    assert count == 1 and received == [{"type": "exam", "status": "ACTIVE"}]
