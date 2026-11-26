"""Heartbeats, connection status, dashboard data and WebSocket channels."""

from __future__ import annotations

import time
import uuid
from datetime import timedelta

import pytest
from starlette.websockets import WebSocketDisconnect

from app.core.util import utcnow
from app.db import session_factory
from app.enums import Role
from app.models import ExaminationSession, SessionHeartbeat
from app.services import monitoring
from tests.helpers import API, HELLO, World


def _age_heartbeat(session_id: str, seconds: int) -> None:
    with session_factory()() as db:
        row = db.get(ExaminationSession, uuid.UUID(session_id))
        row.last_heartbeat_at = utcnow() - timedelta(seconds=seconds)
        db.commit()


def _row(world: World, student) -> dict:
    rows = world.instructor.get(f"/exams/{world.exam_id}/monitor").json()["data"]
    return next(r for r in rows if r["id"] == student.session_id)


def test_heartbeat_returns_the_authoritative_clock(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    beat = student.heartbeat(current_question_id=question, active_edit_ms=4000, idle_ms=1500, unsynced_revisions=2)
    data = beat.json()["data"]
    assert data["state"] == "EXAM_ACTIVE" and data["exam_status"] == "ACTIVE"
    assert data["server_time"].endswith("Z") and data["deadline_at"].endswith("Z")
    row = _row(world, student)
    assert row["connection_status"] == "ONLINE" and row["current_question_id"] == question
    assert row["unsynced_revisions"] == 2


def test_active_editing_time_cannot_exceed_elapsed_time(world: World) -> None:
    student = world.active_student()
    student.heartbeat()
    student.heartbeat(active_edit_ms=600_000)  # claims ten minutes within one heartbeat
    assert _row(world, student)["active_edit_seconds"] <= 3


def test_missed_heartbeats_warn_then_disconnect_then_recover(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    student.save(question, HELLO)
    student.heartbeat()

    _age_heartbeat(student.session_id, 20)
    assert monitoring.sweep_heartbeats() == {"warning": 1, "disconnected": 0}
    assert _row(world, student)["connection_status"] == "WARNING"
    assert student.state() == "EXAM_ACTIVE"

    _age_heartbeat(student.session_id, 45)
    assert monitoring.sweep_heartbeats() == {"warning": 0, "disconnected": 1}
    row = _row(world, student)
    assert row["state"] == "TEMPORARILY_DISCONNECTED" and row["connection_status"] == "DISCONNECTED"
    assert monitoring.sweep_heartbeats() == {"warning": 0, "disconnected": 0}  # idempotent

    # Reconnecting from the same instance resumes the session; nothing was lost.
    assert student.heartbeat().json()["data"]["state"] == "EXAM_ACTIVE"
    assert student.get(f"/sessions/{student.session_id}/revisions/latest").json()["data"][0]["source"] == HELLO
    detail = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]
    categories = [e["category"] for e in detail["events"]]
    assert {"HEARTBEAT_MISSING", "NETWORK_DISCONNECTED", "NETWORK_RESTORED"} <= set(categories)
    # A network interruption is never enforced as a violation.
    network = [e for e in detail["events"] if e["category"].startswith(("NETWORK", "HEARTBEAT"))]
    assert all(e["enforcement_action"] == "NONE" and e["origin"] == "SERVER" for e in network)
    assert detail["session"]["open_incident_count"] == 0
    assert [h["status"] for h in detail["connection_history"]] == ["WARNING", "DISCONNECTED", "ONLINE"]


def test_revisions_buffered_offline_are_stored_as_unverified(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    student.heartbeat()
    _age_heartbeat(student.session_id, 45)
    monitoring.sweep_heartbeats()
    assert student.state() == "TEMPORARILY_DISCONNECTED"

    ack = student.save(question, HELLO, origin="OFFLINE_BUFFERED").json()["data"]["acks"][0]
    assert ack["status"] == "STORED" and ack["verified"] is False
    student.heartbeat()
    receipt = student.submit().json()["data"]
    rows = world.instructor.get(f"/exams/{world.exam_id}/submissions").json()["data"]
    first = next(r for r in rows if r["question"] == "Q1")
    assert first["revision_verified"] is False and receipt["questions"][0]["answered"] is True
    events = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]["events"]
    assert "OFFLINE_REVISIONS_SYNCED" in [e["category"] for e in events]


def test_deadline_passing_while_disconnected_keeps_late_work_for_review(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    student.save(question, HELLO)
    student.heartbeat()
    _age_heartbeat(student.session_id, 45)
    monitoring.sweep_heartbeats()
    assert monitoring.sweep_deadlines(now=utcnow() + timedelta(hours=2)) == 1
    assert student.state() == "AUTO_SUBMITTED"

    # The laptop reconnects later and uploads what it had buffered.
    offline_work = HELLO + "/* written offline */\n"
    ack = student.save(question, offline_work, origin="OFFLINE_BUFFERED").json()["data"]["acks"][0]
    assert ack["status"] == "QUARANTINED"
    original = student.get(f"/sessions/{student.session_id}/receipt").json()["data"]

    # An instructor may accept it through an explicit, audited recovery submission.
    code = world.instructor.get(f"/sessions/{student.session_id}/code?include_quarantined=true").json()["data"]
    held = code["quarantined"][0]
    assert held["origin"] == "LATE_OFFLINE" and held["verified"] is False
    recovered = world.instructor.post(
        f"/sessions/{student.session_id}/recovery-submission",
        {"revision_ids": [held["id"]], "reason": "Campus Wi-Fi outage confirmed by IT"},
    )
    assert recovered.status_code == 200, recovered.text
    data = recovered.json()["data"]
    assert data["submission_type"] == "TECHNICAL_RECOVERY" and data["supersedes_id"] == original["submission_id"]
    history = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]["submissions"]
    # (The automatic submission carries a simulated future timestamp, so compare without order.)
    assert sorted((s["type"], s["is_current"]) for s in history) == [("AUTO_DEADLINE", False), ("TECHNICAL_RECOVERY", True)]
    current = world.instructor.get(f"/exams/{world.exam_id}/submissions").json()["data"]
    viewed = world.instructor.get(f"/submission-files/{current[0]['file_id']}").json()["data"]
    assert viewed["source"] == offline_work and viewed["revision_verified"] is False


def test_heartbeats_are_sampled_not_stored_individually(world: World) -> None:
    student = world.active_student()
    for _ in range(10):
        student.heartbeat()
    with session_factory()() as db:
        stored = db.query(SessionHeartbeat).filter(SessionHeartbeat.session_id == uuid.UUID(student.session_id)).count()
    assert stored <= 2


def test_overview_counts_each_population(world: World) -> None:
    world.ready_exam()
    writing = world.active_student("CS001")
    suspended = world.enter("CS002")
    world.instructor.post(f"/sessions/{suspended.session_id}/suspend", {"reason": "checking"})
    submitted = world.enter("CS003")
    submitted.submit()
    writing.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")

    counts = world.instructor.get(f"/exams/{world.exam_id}/overview").json()["data"]["counts"]
    assert counts["registered"] == 4 and counts["joined"] == 3 and counts["not_joined"] == 1
    assert (counts["writing"], counts["suspended"], counts["submitted"], counts["pending_incidents"]) == (1, 1, 1, 1)


def test_monitor_table_filters_sorts_and_pages(world: World) -> None:
    world.ready_exam()
    world.active_student("CS001")
    world.enter("CS003")
    path = f"/exams/{world.exam_id}/monitor"
    everyone = world.instructor.get(path, params={"include_absent": True}).json()
    assert everyone["meta"]["total"] == 4
    assert {r["state"] for r in everyone["data"]} == {"EXAM_ACTIVE", "NOT_JOINED"}
    assert [r["roll_number"] for r in world.instructor.get(path, params={"q": "three"}).json()["data"]] == ["CS003"]
    groups = {g["name"]: g["id"] for g in world.instructor.get(f"/exams/{world.exam_id}/groups").json()["data"]}
    assert [r["roll_number"] for r in world.instructor.get(path, params={"group_id": groups["B"]}).json()["data"]] == ["CS003"]
    descending = world.instructor.get(path, params={"sort": "roll_number", "order": "desc"}).json()["data"]
    assert [r["roll_number"] for r in descending] == ["CS003", "CS001"]
    page = world.instructor.get(path, params={"page": 2, "page_size": 1}).json()
    assert page["meta"] == {"page": 2, "page_size": 1, "total": 2} and page["data"][0]["roll_number"] == "CS003"
    assert world.instructor.get(path, params={"state": "EXAM_SUSPENDED"}).json()["data"] == []


def test_announcements_and_individual_messages(world: World) -> None:
    world.ready_exam()
    alice, bob = world.active_student("CS001"), world.enter("CS002")
    assert world.instructor.post(f"/exams/{world.exam_id}/announcements", {"body": "Question 2: n is at most 100."}).status_code == 201
    assert world.instructor.post(f"/sessions/{alice.session_id}/message", {"body": "Please face forward.", "warning": True}).status_code == 200
    for_alice = alice.get(f"/sessions/{alice.session_id}/announcements").json()["data"]
    for_bob = bob.get(f"/sessions/{bob.session_id}/announcements").json()["data"]
    assert [(a["kind"], a["body"]) for a in for_alice] == [
        ("ANNOUNCEMENT", "Question 2: n is at most 100."), ("WARNING", "Please face forward."),
    ]
    assert [a["kind"] for a in for_bob] == ["ANNOUNCEMENT"]


def test_assistance_request_reaches_staff_and_can_be_resolved(world: World) -> None:
    student = world.active_student()
    asked = student.post(f"/sessions/{student.session_id}/assistance", {"message": "My keyboard stopped working"})
    assert asked.status_code == 201
    pending = world.instructor.get(f"/exams/{world.exam_id}/assistance", params={"status": "OPEN"}).json()["data"]
    assert pending[0]["roll_number"] == "CS001" and pending[0]["message"] == "My keyboard stopped working"
    done = world.instructor.post(
        f"/exams/{world.exam_id}/assistance/{pending[0]['id']}/respond", {"response": "Replacement provided"}
    )
    assert done.json()["data"]["status"] == "RESOLVED"


# ----- WebSockets -----------------------------------------------------------


def _receive_until(socket, kind: str, attempts: int = 20) -> dict:
    for _ in range(attempts):
        message = socket.receive_json()
        if message.get("type") == kind:
            return message
    raise AssertionError(f"no {kind} message received")


def test_monitor_socket_sends_snapshot_then_live_changes(world: World) -> None:
    world.ready_exam()
    student = world.enter("CS001")
    with world.client.websocket_connect(f"{API}/ws/monitor/{world.exam_id}") as socket:
        socket.send_json({"type": "auth", "token": world.instructor.access_token})
        snapshot = socket.receive_json()
        assert snapshot["type"] == "snapshot" and snapshot["counts"]["waiting_room"] == 1
        assert [i["roll_number"] for i in snapshot["items"]] == ["CS001"]

        world.start()
        assert _receive_until(socket, "exam")["status"] == "ACTIVE"
        student.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
        alert = _receive_until(socket, "alert")
        assert alert["category"] == "EXTERNAL_PASTE_BLOCKED" and alert["session_id"] == student.session_id

        monitoring.flush_dirty()  # the scheduler does this every second in production
        delta = _receive_until(socket, "sessions")
        assert delta["items"][0]["state"] == "EXAM_ACTIVE" and delta["items"][0]["paste_block_count"] == 1
        assert _receive_until(socket, "overview")["counts"]["writing"] == 1

        socket.send_json({"type": "ping"})
        assert _receive_until(socket, "pong")["server_time"]


def test_student_socket_delivers_state_changes_and_announcements(world: World) -> None:
    world.ready_exam()
    student = world.enter("CS001")
    with world.client.websocket_connect(f"{API}/ws/session/{student.session_id}") as socket:
        socket.send_json({"type": "auth", "token": student.access_token})
        assert socket.receive_json()["state"] == "WAITING_ROOM"
        world.start()
        assert _receive_until(socket, "exam_state")["status"] == "ACTIVE"
        world.instructor.post(f"/exams/{world.exam_id}/announcements", {"body": "Ten minutes left"})
        assert _receive_until(socket, "announcement")["body"] == "Ten minutes left"
        world.instructor.post(f"/sessions/{student.session_id}/suspend", {"reason": "Please see the invigilator"})
        changed = _receive_until(socket, "session_state")
        while changed["state"] != "EXAM_SUSPENDED":
            changed = _receive_until(socket, "session_state")
        assert changed["reason"] == "Please see the invigilator"


def _closed_with(world: World, path: str, first_message: dict | None) -> int:
    with pytest.raises(WebSocketDisconnect) as closed:
        with world.client.websocket_connect(path) as socket:
            if first_message is not None:
                socket.send_json(first_message)
            socket.receive_json()
            socket.receive_json()
    return closed.value.code


def test_sockets_require_authentication_and_authorisation(world: World) -> None:
    world.ready_exam()
    alice, bob = world.enter("CS001"), world.enter("CS002")
    monitor = f"{API}/ws/monitor/{world.exam_id}"
    assert _closed_with(world, monitor, {"type": "hello"}) == 4401
    assert _closed_with(world, monitor, {"type": "auth", "token": "garbage"}) == 4401
    # Students cannot open the monitoring channel, nor another student's channel.
    assert _closed_with(world, monitor, {"type": "auth", "token": alice.access_token}) == 4403
    other = f"{API}/ws/session/{alice.session_id}"
    assert _closed_with(world, other, {"type": "auth", "token": bob.access_token}) == 4403
    # A teaching assistant has no monitoring right.
    ta = world.make_staff("ta@college.edu", "Tara", [Role.TEACHING_ASSISTANT])
    world.instructor.post(f"/exams/{world.exam_id}/staff", {"user_id": ta.id, "duty": "TEACHING_ASSISTANT"})
    assert _closed_with(world, monitor, {"type": "auth", "token": ta.access_token}) == 4403


def test_socket_from_a_foreign_origin_is_refused(world: World) -> None:
    world.ready_exam()
    with pytest.raises(WebSocketDisconnect) as closed:
        with world.client.websocket_connect(
            f"{API}/ws/monitor/{world.exam_id}", headers={"Origin": "https://evil.example"}
        ) as socket:
            socket.receive_json()
    assert closed.value.code == 4403


def test_group_limited_invigilator_receives_only_their_group(world: World) -> None:
    world.ready_exam()
    in_a, in_b = world.active_student("CS001"), world.enter("CS003")
    groups = {g["name"]: g["id"] for g in world.instructor.get(f"/exams/{world.exam_id}/groups").json()["data"]}
    invigilator = world.make_staff("inv@college.edu", "Ines", [Role.INVIGILATOR])
    world.instructor.post(
        f"/exams/{world.exam_id}/staff", {"user_id": invigilator.id, "duty": "INVIGILATOR", "group_id": groups["A"]}
    )
    with world.client.websocket_connect(f"{API}/ws/monitor/{world.exam_id}") as socket:
        socket.send_json({"type": "auth", "token": invigilator.access_token})
        snapshot = socket.receive_json()
        assert [i["roll_number"] for i in snapshot["items"]] == ["CS001"] and snapshot["counts"]["registered"] == 2
        in_b.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")  # outside the group: must not arrive
        in_a.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
        time.sleep(0.2)
        alert = _receive_until(socket, "alert")
        assert alert["session_id"] == in_a.session_id
