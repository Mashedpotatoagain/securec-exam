"""The Redis-backed implementations, exercised against an in-memory Redis.

``fakeredis`` implements the Redis commands in process. These tests show that
the code speaks the protocol correctly; they do not replace a run against a
real Redis server, which was not available during development.
"""

from __future__ import annotations

import asyncio
import json

import fakeredis
import pytest

from app.security.ratelimit import InMemoryRateLimiter, RedisRateLimiter
from app.services import realtime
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


# ----- Redis goes away and comes back ----------------------------------------------
#
# Found by the first run against a real Redis server (tests/production/test_redis.py):
# after Redis had been restarted, no process received anything any more. fakeredis
# cannot drop a connection that is waiting for a message, so these use stand-ins that
# fail on purpose; the real thing is tested in tests/production.


class DroppingSubscription:
    """A subscription that delivers its messages and then loses its connection."""

    def __init__(self, script: list) -> None:
        self.script = script
        self.closed = False

    async def subscribe(self, _channel: str) -> None:
        if self.script and self.script[0] == "refuse":
            raise ConnectionError("connection refused")

    async def listen(self):  # type: ignore[no-untyped-def]
        yield {"type": "subscribe", "data": 1}
        for item in self.script:
            if isinstance(item, Exception):
                raise item
            yield {"type": "message", "data": json.dumps(item)}
        await asyncio.Event().wait()  # connected and quiet

    async def aclose(self) -> None:
        self.closed = True


class DroppingRedis:
    def __init__(self, scripts: list[list]) -> None:
        self.subscriptions = [DroppingSubscription(script) for script in scripts]
        self.made = 0

    def pubsub(self) -> DroppingSubscription:
        self.made += 1
        return self.subscriptions[self.made - 1]

    async def aclose(self) -> None:
        return None


class CountingPublisher:
    """The synchronous client: publishing fails while ``down`` is set."""

    def __init__(self) -> None:
        self.down = False
        self.attempts = 0
        self.published: list[str] = []

    def publish(self, _channel: str, data: str) -> None:
        self.attempts += 1
        if self.down:
            raise TimeoutError("timed out")
        self.published.append(data)


def test_the_listener_subscribes_again_after_the_connection_is_lost(monkeypatch) -> None:
    monkeypatch.setattr(realtime, "RESUBSCRIBE_MIN_SECONDS", 0.01)
    monkeypatch.setattr(realtime, "RESUBSCRIBE_MAX_SECONDS", 0.02)
    before = {"topic": "t", "message": {"type": "exam", "status": "ACTIVE"}}
    after = {"topic": "t", "message": {"type": "exam", "status": "PAUSED"}}
    # Connected; the connection drops; Redis refuses twice while it restarts; connected again.
    redis = DroppingRedis([[before, ConnectionError("server closed the connection")], ["refuse"], ["refuse"], [after]])

    async def scenario() -> tuple[list[dict], list[bool]]:
        hub = Hub()
        socket = FakeSocket()
        listening: list[bool] = []
        await hub.start(None, (CountingPublisher(), redis))
        hub.subscribe("t", Subscriber(socket))  # type: ignore[arg-type]
        for _ in range(200):
            listening.append(hub.listening)
            if len(socket.received) == 2:
                break
            await asyncio.sleep(0.005)
        listening.append(hub.listening)
        await hub.stop()
        return socket.received, listening

    received, listening = asyncio.run(scenario())
    assert received == [before["message"], after["message"]]  # what was published after the outage arrives
    assert redis.made == 4 and all(s.closed for s in redis.subscriptions[:3])  # every lost subscription was closed
    assert False in listening[1:-1] and listening[-1] is True  # it knew it was not listening, and that it is again


def test_a_publish_that_cannot_reach_redis_is_delivered_here_and_redis_is_left_alone_for_a_while(monkeypatch) -> None:
    monkeypatch.setattr(realtime, "RETRY_AFTER_FAILURE_SECONDS", 0.2)

    async def scenario() -> tuple[list[dict], list[int], list[str]]:
        hub = Hub()
        publisher = CountingPublisher()
        socket = FakeSocket()
        await hub.start(None, (publisher, DroppingRedis([[]])))
        hub.subscribe("t", Subscriber(socket))  # type: ignore[arg-type]
        await asyncio.sleep(0.02)  # subscribed
        attempts = []
        publisher.down = True
        for number in range(3):  # three publishes during the outage: one attempt on Redis, not three
            await asyncio.to_thread(hub.publish, "t", {"type": "exam", "n": number})
            attempts.append(publisher.attempts)
        await asyncio.sleep(0.25)
        publisher.down = False
        await asyncio.to_thread(hub.publish, "t", {"type": "exam", "n": 3})  # goes through Redis again
        attempts.append(publisher.attempts)
        await asyncio.sleep(0.05)
        await hub.stop()
        return socket.received, attempts, publisher.published

    received, attempts, published = asyncio.run(scenario())
    assert [m["n"] for m in received] == [0, 1, 2]  # delivered to this process's sockets although Redis was down
    assert attempts == [1, 1, 1, 2]
    assert len(published) == 1 and '"n": 3' in published[0]  # and the listener (a stand-in here) would deliver that one


def test_a_process_that_is_not_subscribed_serves_its_own_sockets_itself() -> None:
    """Redis accepts the publish, but this process's subscription is down: its own dashboards must not miss it."""

    async def scenario() -> tuple[list[dict], list[str]]:
        hub = Hub()
        publisher = CountingPublisher()
        socket = FakeSocket()
        await hub.start(None, (publisher, DroppingRedis([["refuse"]] * 50)))
        hub.subscribe("t", Subscriber(socket))  # type: ignore[arg-type]
        await asyncio.sleep(0.02)
        assert hub.listening is False
        await asyncio.to_thread(hub.publish, "t", {"type": "exam", "status": "ACTIVE"})
        await asyncio.sleep(0.05)
        await hub.stop()
        return socket.received, publisher.published

    received, published = asyncio.run(scenario())
    assert received == [{"type": "exam", "status": "ACTIVE"}]
    assert len(published) == 1  # the other processes still get it through Redis
