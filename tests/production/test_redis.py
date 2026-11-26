"""What Redis is for: live updates and rate limits shared between API processes.

EVERY TEST HERE IS SKIPPED unless ``SECUREC_TEST_REDIS_URL`` names a real Redis
server. They were written on a machine that had none and HAVE NOT BEEN RUN;
expect to correct details the first time they run. The in-process stand-in
(``fakeredis``) used by ``services/backend/tests/test_redis_paths.py`` is not a
substitute: it lives inside one process, which is exactly the case these tests
are not about.

The job queue, the scheduler and deadline handling do not use Redis: they are
in PostgreSQL (see ``test_concurrency.py`` and ``test_recovery.py``).

    $env:SECUREC_TEST_REDIS_URL = 'redis://127.0.0.1:6379/15'

The outage test also needs commands that stop and start that Redis server:

    $env:SECUREC_TEST_REDIS_STOP  = 'wsl -u root service redis-server stop'
    $env:SECUREC_TEST_REDIS_START = 'wsl -u root service redis-server start'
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
        return any(item.get("session_id") == session_id and (state is None or item.get("state") == state)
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
        for student in students:
            dashboard.wait_for(_mentions(student.session_id, "AUTO_SUBMITTED"), seconds=20)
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

    # Live updates resume by themselves once Redis is back.
    time.sleep(6)
    dashboard = Dashboard(cluster, setup, process=0)
    try:
        ok(cluster.api.post(f"/sessions/{students[1].session_id}/submit", headers=students[1].headers,
                            json={"idempotency_key": secrets.token_hex(16), "final_sources": []}, process=1))
        dashboard.wait_for(_mentions(students[1].session_id, "SUBMITTED"), seconds=20)
    finally:
        dashboard.close()
    assert cluster.api.get("/health/ready").status_code == 200
