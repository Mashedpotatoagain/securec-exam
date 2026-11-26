"""What Redis is for: live updates and rate limits shared between API processes.

EVERY TEST HERE IS SKIPPED unless ``SECUREC_TEST_REDIS_URL`` names a real Redis
server. The in-process stand-in (``fakeredis``) used by
``services/backend/tests/test_redis_paths.py`` is not a substitute: it lives
inside one process, which is exactly the case these tests are not about.

They were written on a machine that had no Redis and first ran on 2026-11-26
against Redis 8.12.0 on Ubuntu 24.04 (docs/REDIS_VALIDATION.md). That run
corrected one expectation here (a monitoring row names its session ``id``) and
found one defect in the application: after Redis had been restarted, no process
received live updates until the application was restarted too.

The job queue, the scheduler and deadline handling do not use Redis: they are
in PostgreSQL (see ``test_concurrency.py`` and ``test_recovery.py``).

On a Linux host, ``scripts/setup/dev-linux-services.sh env`` prints every
variable below for the private Redis that script builds:

    SECUREC_TEST_REDIS_URL      redis://:password@127.0.0.1:56379/0

The outage tests also need commands that act on that Redis server:

    SECUREC_TEST_REDIS_STOP     stop it            SECUREC_TEST_REDIS_START    start it
    SECUREC_TEST_REDIS_PAUSE    make it stop answering without closing its port (SIGSTOP)
    SECUREC_TEST_REDIS_RESUME   let it answer again (SIGCONT)
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from harness import SOURCE, Cluster, database_url, enter_all, ok, prepare_exam, requires_redis, start_exam
from sqlalchemy import text
from websockets.sync.client import connect


@pytest.fixture
def cluster() -> Iterator[Cluster]:
    """Three API processes, a scheduler and a worker listener sharing one Redis."""
    url = requires_redis()
    running = Cluster(database_url(), api_processes=3, redis=url, extra_env={"SECUREC_LOGIN_RATE_PER_MINUTE": "5"})
    try:
        running.start()
        yield running
    finally:
        running.stop()


class Dashboard:
    """An invigilator's monitoring socket, attached to one chosen API process."""

    def __init__(self, cluster: Cluster, setup: dict[str, Any], process: int) -> None:
        base = cluster.api_bases[process].replace("http", "ws", 1)
        self.socket = connect(f"{base}/api/v1/ws/monitor/{setup['exam_id']}", max_size=16 * 1024 * 1024)
        self.socket.send(json.dumps({"type": "auth", "token": setup["staff_token"]}))
        self.snapshot = json.loads(self.socket.recv(timeout=10))
        assert self.snapshot["type"] == "snapshot", self.snapshot

    def wait_for(self, wanted: Any, seconds: float = 10) -> dict[str, Any]:
        """The first message for which ``wanted(message)`` is true."""
        deadline = time.monotonic() + seconds
        seen = []
        while time.monotonic() < deadline:
            try:
                message = json.loads(self.socket.recv(timeout=max(0.1, deadline - time.monotonic())))
            except TimeoutError:
                break
            seen.append(message.get("type"))
            if wanted(message):
                return message
        raise AssertionError(f"no matching message within {seconds} s; saw {seen}")

    def close(self) -> None:
        self.socket.close()


def _mentions(session_id: str, state: str | None = None) -> Any:
    def check(message: dict[str, Any]) -> bool:
        if message.get("type") != "sessions":
            return False
        return any(item.get("id") == session_id and (state is None or item.get("state") == state)
                   for item in message.get("items", []))
    return check


def test_a_dashboard_on_one_process_sees_what_another_process_handled(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=3)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)
    dashboard = Dashboard(cluster, setup, process=0)
    try:
        student = students[0]
        # The student's requests go only to process 1 and 2; the dashboard hangs on process 0.
        event = {"client_event_id": secrets.token_hex(12), "category": "UNUSUAL_CODE_INSERTION",
                 "occurred_at": datetime.now(UTC).isoformat(), "confidence": "LOW", "detection_source": "harness",
                 "details": {"inserted_chars": 500}}
        ok(cluster.api.post(f"/sessions/{student.session_id}/events", headers=student.headers, json={"events": [event]}, process=1))
        ok(cluster.api.post(f"/sessions/{student.session_id}/submit", headers=student.headers,
                            json={"idempotency_key": secrets.token_hex(16), "final_sources": []}, process=2))
        dashboard.wait_for(_mentions(student.session_id, "SUBMITTED"))
    finally:
        dashboard.close()


def test_a_dashboard_sees_the_deadline_sweep_done_by_the_scheduler_process(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=2)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)
    for student in students:
        ok(student.save(student.questions[0], 1, SOURCE))
    dashboard = Dashboard(cluster, setup, process=0)
    try:
        with cluster.engine.begin() as connection:
            connection.execute(
                text("update examination_sessions set deadline_at = now() - interval '10 seconds' where exam_id = cast(:e as uuid)"),
                {"e": setup["exam_id"]})
        # The sweep finalises both in one pass and the update is sent as one batch, or as two:
        # either way every session must be seen finalised.
        waiting = {student.session_id for student in students}

        def all_swept(message: dict[str, Any]) -> bool:
            if message.get("type") == "sessions":
                for item in message.get("items", []):
                    if item.get("state") == "AUTO_SUBMITTED":
                        waiting.discard(item.get("id"))
            return not waiting

        dashboard.wait_for(all_swept, seconds=20)
    finally:
        dashboard.close()


def test_sign_in_attempts_are_counted_across_processes(cluster: Cluster) -> None:
    """Five wrong attempts for one roll number are allowed per minute in total, not five per process."""
    setup = prepare_exam(cluster, students=1)
    roll = next(iter(setup["credentials"]))
    codes = [
        cluster.api.post("/auth/student/credential-login", process=attempt % 3, json={
            "identifier": roll, "credential": "AAAA-AAAA-AAAA", "client_instance_id": secrets.token_hex(12)}).status_code
        for attempt in range(12)
    ]
    assert codes.count(401) == 5 and codes.count(429) == 7, codes


def test_redis_going_away_does_not_stop_saving_or_submitting(cluster: Cluster) -> None:
    stop, start = os.environ.get("SECUREC_TEST_REDIS_STOP", ""), os.environ.get("SECUREC_TEST_REDIS_START", "")
    if not stop or not start:
        pytest.skip("Blocked by external requirements: set SECUREC_TEST_REDIS_STOP and SECUREC_TEST_REDIS_START "
                    "to commands that stop and start the Redis server under test")
    setup = prepare_exam(cluster, students=4)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)

    subprocess.run(stop, shell=True, check=True, timeout=60)
    try:
        time.sleep(1)
        ready = cluster.api.get("/health/ready")
        assert ready.status_code == 503 and ready.json()["data"]["checks"]["redis"] == "unavailable"
        for student in students:
            saved = student.save(student.questions[0], 1, SOURCE + f"/* {student.roll} */\n")
            assert saved.status_code == 200 and saved.json()["data"]["acks"][0]["status"] == "STORED"
            assert student.heartbeat().status_code == 200
        assert ok(students[0].submit())["receipt_code"]
    finally:
        subprocess.run(start, shell=True, check=True, timeout=60)

    _live_updates_resume(cluster, setup, students[1])
    assert cluster.tracebacks() == 0


def _live_updates_resume(cluster: Cluster, setup: dict[str, Any], student: Any) -> None:
    """Without anything being restarted, a dashboard on one process again sees what another handled."""
    ready = time.monotonic() + 30
    while time.monotonic() < ready and cluster.api.get("/health/ready").status_code != 200:
        time.sleep(0.5)
    assert cluster.api.get("/health/ready").status_code == 200
    time.sleep(6)  # the longest pause before a lost subscription is made again, and a margin
    dashboard = Dashboard(cluster, setup, process=0)
    try:
        ok(cluster.api.post(f"/sessions/{student.session_id}/submit", headers=student.headers,
                            json={"idempotency_key": secrets.token_hex(16), "final_sources": []}, process=1))
        dashboard.wait_for(_mentions(student.session_id, "SUBMITTED"), seconds=20)
    finally:
        dashboard.close()


def test_a_redis_that_stops_answering_does_not_hold_up_saving_or_submitting(cluster: Cluster) -> None:
    """A server that is down refuses at once. One that accepts the connection and never answers is the harder case."""
    pause, resume = os.environ.get("SECUREC_TEST_REDIS_PAUSE", ""), os.environ.get("SECUREC_TEST_REDIS_RESUME", "")
    if not pause or not resume:
        pytest.skip("Blocked by external requirements: set SECUREC_TEST_REDIS_PAUSE and SECUREC_TEST_REDIS_RESUME "
                    "to commands that suspend and continue the Redis server under test")
    setup = prepare_exam(cluster, students=4)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)

    subprocess.run(pause, shell=True, check=True, timeout=60)
    try:
        slowest = 0.0
        for round_number in (1, 2, 3):
            for student in students:
                began = time.monotonic()
                saved = student.save(student.questions[0], round_number, SOURCE + f"/* {student.roll} {round_number} */\n")
                beat = student.heartbeat()
                slowest = max(slowest, time.monotonic() - began)
                assert saved.status_code == 200 and saved.json()["data"]["acks"][0]["status"] == "STORED"
                assert beat.status_code == 200
        began = time.monotonic()
        assert ok(students[0].submit())["receipt_code"]
        slowest = max(slowest, time.monotonic() - began)
        # Each call on Redis gives up after a second and Redis is then left alone for a few
        # seconds, so no request waits long. Without time-outs these requests never returned.
        assert slowest < 5, f"a request took {slowest:.1f} s while Redis was not answering"
        began = time.monotonic()
        ready = cluster.api.get("/health/ready")
        assert ready.status_code == 503 and ready.json()["data"]["checks"]["redis"] == "unavailable"
        assert time.monotonic() - began < 5
    finally:
        subprocess.run(resume, shell=True, check=True, timeout=60)

    _live_updates_resume(cluster, setup, students[1])
    assert cluster.tracebacks() == 0
