"""Policy decisions, enforcement, incident review and recovery."""

from __future__ import annotations

import itertools

import pytest

from app.enums import TERMINAL_STATES, ActorType, Confidence, EnforcementAction, EventCategory, Role, SessionState
from app.services import policy, state_machine
from tests.helpers import HELLO, World, sha

A = EnforcementAction
C = Confidence
E = EventCategory


# ----- the decision function ------------------------------------------------


@pytest.mark.parametrize("confidence", [C.LOW, C.MEDIUM, C.HIGH])
def test_auto_finalize_requires_a_confirmed_condition(confidence: Confidence) -> None:
    rules = {E.APPLICATION_SWITCH_CONFIRMED.value: A.AUTO_FINALIZE.value}
    decision = policy.decide(rules, E.APPLICATION_SWITCH_CONFIRMED, confidence, 0, 2)
    assert decision.policy_action == A.AUTO_FINALIZE
    assert decision.applied_action == A.SUSPEND_PENDING_REVIEW and not decision.finalizes


def test_confirmed_condition_is_finalized_only_when_policy_says_so() -> None:
    strict = {k.value: v.value for k, v in policy.PRESETS["STRICT"].items()}
    assert policy.decide(strict, E.APPLICATION_SWITCH_CONFIRMED, C.CONFIRMED, 0, 2).finalizes
    for preset in ("MONITOR", "STANDARD"):
        rules = {k.value: v.value for k, v in policy.PRESETS[preset].items()}
        assert not policy.decide(rules, E.APPLICATION_SWITCH_CONFIRMED, C.CONFIRMED, 0, 2).finalizes


def test_no_preset_finalizes_on_anything_but_a_confirmed_application_switch() -> None:
    for preset, category, confidence in itertools.product(policy.PRESETS, EventCategory, Confidence):
        rules = {k.value: v.value for k, v in policy.PRESETS[preset].items()}
        decision = policy.decide(rules, category, confidence, 99, 2)
        if decision.finalizes:
            assert (preset, category, confidence) == ("STRICT", E.APPLICATION_SWITCH_CONFIRMED, C.CONFIRMED)


def test_advisory_indicators_never_suspend_or_finalize() -> None:
    harsh = {c.value: A.AUTO_FINALIZE.value for c in EventCategory}
    for category, confidence in itertools.product(policy.ADVISORY_ONLY, Confidence):
        decision = policy.decide(harsh, category, confidence, 99, 0)
        assert decision.applied_action == A.MONITOR_ONLY


def test_warn_then_suspend_counts_prior_warnings() -> None:
    rules = {E.EXTERNAL_PASTE_BLOCKED.value: A.WARN_SUSPEND.value}
    assert policy.decide(rules, E.EXTERNAL_PASTE_BLOCKED, C.HIGH, 0, 2).applied_action == A.WARN_SUSPEND
    assert policy.decide(rules, E.EXTERNAL_PASTE_BLOCKED, C.HIGH, 1, 2).applied_action == A.WARN_SUSPEND
    assert policy.decide(rules, E.EXTERNAL_PASTE_BLOCKED, C.HIGH, 2, 2).applied_action == A.SUSPEND_PENDING_REVIEW
    # Low confidence never escalates to suspension.
    assert policy.decide(rules, E.EXTERNAL_PASTE_BLOCKED, C.LOW, 5, 2).applied_action == A.WARN_SUSPEND


def test_low_confidence_suspension_is_downgraded_to_a_warning() -> None:
    rules = {E.EXAM_FOCUS_LOST.value: A.SUSPEND_PENDING_REVIEW.value}
    assert policy.decide(rules, E.EXAM_FOCUS_LOST, C.LOW, 0, 2).applied_action == A.WARN_CONTINUE
    assert policy.decide(rules, E.EXAM_FOCUS_LOST, C.MEDIUM, 0, 2).suspends


def test_unconfigured_category_is_only_monitored() -> None:
    assert policy.decide({}, E.SCREEN_LOCKED, C.CONFIRMED, 0, 2).applied_action == A.MONITOR_ONLY


def test_limits_are_capped_and_validated() -> None:
    built = policy.build_default_policy()
    built.limits = {"cpu_time_ms": 999_999, "memory_kb": 64_000, "bogus": 5}
    limits = policy.effective_limits(built)
    assert limits["cpu_time_ms"] == policy.LIMIT_CEILINGS["cpu_time_ms"] and limits["memory_kb"] == 64_000
    assert "bogus" not in limits and limits["wall_time_ms"] == 5000
    assert policy.validate_limits({"cpu_time_ms": 0}) and policy.validate_limits({"nope": 1})
    assert policy.validate_limits({"cpu_time_ms": 3000}) == []


# ----- the state machine ----------------------------------------------------


def test_terminal_states_have_no_student_or_system_exit() -> None:
    for (source, target), actors in state_machine.TRANSITIONS.items():
        if source in TERMINAL_STATES:
            assert target == SessionState.EXAM_ACTIVE and actors == frozenset({ActorType.STAFF}), (source, target)


def test_students_cannot_leave_suspension_or_recovery_unaided() -> None:
    S = SessionState
    for source in (S.EXAM_SUSPENDED, S.RECOVERY_PENDING):
        assert not state_machine.can_transition(source, S.EXAM_ACTIVE, ActorType.STUDENT)
    assert not state_machine.can_transition(S.WAITING_ROOM, S.EXAM_ACTIVE, ActorType.STUDENT)
    assert not state_machine.can_transition(S.PREFLIGHT_FAILED, S.WAITING_ROOM, ActorType.STUDENT)
    assert not state_machine.can_transition(S.PREFLIGHT_PENDING, S.EXAM_ACTIVE, ActorType.STUDENT)


def test_every_non_terminal_state_can_be_cancelled_and_nothing_else_is_implicit() -> None:
    for state in SessionState:
        cancellable = state_machine.can_transition(state, SessionState.EXAM_CANCELLED, ActorType.STAFF)
        assert cancellable == (state not in TERMINAL_STATES)
    assert not state_machine.can_transition(SessionState.REGISTERED, SessionState.EXAM_ACTIVE, ActorType.SYSTEM)


# ----- enforcement through the API -----------------------------------------


def _strict(world: World) -> None:
    assert world.instructor.put(f"/exams/{world.exam_id}/policy", {"preset": "STRICT"}).status_code == 200


def test_blocked_paste_is_logged_and_warned(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    response = student.post(
        f"/sessions/{student.session_id}/events",
        {"events": [{"client_event_id": "paste-event-0001", "category": "EXTERNAL_PASTE_BLOCKED",
                     "occurred_at": "2026-01-01T00:00:00Z", "confidence": "CONFIRMED",
                     "detection_source": "editor:paste-event", "question_id": question,
                     "details": {"mechanism": "ctrl+v", "blocked": True, "length": 412}}]},
    )
    result = response.json()["data"]["results"][0]
    assert result["action"] == "WARN_CONTINUE" and "blocked" in result["message"].lower()
    assert student.state() == "EXAM_ACTIVE"

    detail = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]
    event = next(e for e in detail["events"] if e["category"] == "EXTERNAL_PASTE_BLOCKED")
    assert event["session_id"] == student.session_id and event["question_id"] == question
    assert event["detection_source"] == "editor:paste-event" and event["origin"] == "CLIENT"
    assert event["details"] == {"mechanism": "ctrl+v", "blocked": True, "length": 412}
    assert event["enforcement_action"] == "WARN_CONTINUE" and event["severity"] == "MEDIUM"
    assert detail["session"]["paste_block_count"] == 1 and detail["session"]["open_incident_count"] == 1


def test_event_retries_are_idempotent(world: World) -> None:
    student = world.active_student()
    body = {"events": [{"client_event_id": "retry-event-0001", "category": "EXTERNAL_PASTE_BLOCKED",
                        "occurred_at": "2026-01-01T00:00:00Z", "confidence": "CONFIRMED",
                        "detection_source": "editor", "details": {}}]}
    first = student.post(f"/sessions/{student.session_id}/events", body).json()["data"]["results"][0]
    second = student.post(f"/sessions/{student.session_id}/events", body).json()["data"]["results"][0]
    assert first["duplicate"] is False and second["duplicate"] is True and second["event_id"] == first["event_id"]
    detail = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]
    assert detail["session"]["paste_block_count"] == 1


def test_repeated_events_group_into_one_incident(world: World) -> None:
    student = world.active_student()
    for _ in range(3):
        student.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
    incidents = world.instructor.get(f"/exams/{world.exam_id}/incidents").json()["data"]
    assert len(incidents) == 1 and incidents[0]["event_count"] == 3
    assert incidents[0]["roll_number"] == "CS001" and incidents[0]["status"] == "OPEN"


def test_standard_policy_warns_then_suspends_on_confirmed_switches(world: World) -> None:
    student = world.active_student()
    actions = [
        student.event("APPLICATION_SWITCH_CONFIRMED", "CONFIRMED", classification="other_application")
        .json()["data"]["results"][0]["action"]
        for _ in range(3)
    ]
    assert actions == ["WARN_SUSPEND", "WARN_SUSPEND", "SUSPEND_PENDING_REVIEW"]
    assert student.state() == "EXAM_SUSPENDED"


def test_strict_policy_finalizes_a_confirmed_switch_with_the_latest_saved_code(world: World) -> None:
    student = world.active_student()
    _strict(world)
    question = world.paper(student)[0]["id"]
    student.save(question, HELLO)
    outcome = student.event("APPLICATION_SWITCH_CONFIRMED", "CONFIRMED", classification="other_application").json()["data"]
    assert outcome["state"] == "AUTO_FINALIZED" and outcome["results"][0]["action"] == "AUTO_FINALIZE"
    assert "finalised" in outcome["reason"].lower()

    receipt = student.get(f"/sessions/{student.session_id}/receipt").json()["data"]
    assert receipt["submission_type"] == "POLICY_FINALIZED" and receipt["questions"][0]["sha256"] == sha(HELLO)
    assert "Application switch confirmed" in receipt["finalization_reason"]

    # The student cannot restart, keep editing, or submit something else.
    assert student.save(question, "int main(void){return 2;}\n").json()["data"]["acks"][0]["status"] == "QUARANTINED"
    assert student.submit({question: "x"}).json()["data"]["submission_id"] == receipt["submission_id"]
    assert world.join(student).json()["data"]["state"] == "AUTO_FINALIZED"
    assert student.post("/compile", {"session_id": student.session_id, "question_id": question,
                                     "source": HELLO, "revision_no": 50}).status_code == 409

    detail = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]
    assert "EXAM_AUTO_FINALIZED" in [e["category"] for e in detail["events"]]
    assert detail["timeline"][-1]["to"] == "AUTO_FINALIZED" and detail["timeline"][-1]["actor"] == "SYSTEM"
    assert detail["submissions"][0]["type"] == "POLICY_FINALIZED"


def test_strict_policy_suspends_ambiguous_focus_loss_instead_of_finalizing(world: World) -> None:
    student = world.active_student()
    _strict(world)
    # The same category reported without confirmation must not finalise.
    unsure = student.event("APPLICATION_SWITCH_CONFIRMED", "MEDIUM", classification="unknown").json()["data"]
    assert unsure["state"] == "EXAM_SUSPENDED" and unsure["results"][0]["action"] == "SUSPEND_PENDING_REVIEW"
    detail = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]
    event = next(e for e in detail["events"] if e["category"] == "APPLICATION_SWITCH_CONFIRMED")
    assert event["policy_action"] == "AUTO_FINALIZE" and event["enforcement_action"] == "SUSPEND_PENDING_REVIEW"
    assert "not confirmed" in event["details"]["decision_note"]


def test_suspended_student_cannot_resume_alone_and_staff_can_review(world: World) -> None:
    student = world.active_student()
    _strict(world)
    question = world.paper(student)[0]["id"]
    student.event("EXAM_FOCUS_LOST", "MEDIUM", classification="unknown")
    assert student.state() == "EXAM_SUSPENDED"

    # Nothing the student can call lifts the suspension.
    assert student.post(f"/sessions/{student.session_id}/enter-waiting-room").status_code == 409
    assert world.join(student).json()["data"]["state"] == "EXAM_SUSPENDED"
    assert student.heartbeat().json()["data"]["state"] == "EXAM_SUSPENDED"
    assert student.submit({question: HELLO}).status_code == 409
    assert student.save(question, HELLO).json()["data"]["acks"][0]["status"] == "QUARANTINED"

    # An invigilator reviews it as a false positive and resumes the session.
    invigilator = world.make_staff("inv@college.edu", "Ines", [Role.INVIGILATOR])
    world.instructor.post(f"/exams/{world.exam_id}/staff", {"user_id": invigilator.id, "duty": "INVIGILATOR"})
    incident = invigilator.get(f"/exams/{world.exam_id}/incidents?open_only=true").json()["data"][0]
    too_short = invigilator.post(f"/incidents/{incident['id']}/reviews", {"decision": "FALSE_POSITIVE", "notes": "no"})
    assert too_short.status_code == 400
    reviewed = invigilator.post(
        f"/incidents/{incident['id']}/reviews",
        {"decision": "FALSE_POSITIVE", "notes": "Operating-system update dialog; observed in person."},
    )
    assert reviewed.status_code == 201 and reviewed.json()["data"]["status"] == "DISMISSED"
    assert invigilator.post(f"/sessions/{student.session_id}/resume", {"reason": "false positive"}).status_code == 200
    assert student.state() == "EXAM_ACTIVE"
    assert student.save(question, HELLO).json()["data"]["acks"][0]["status"] == "STORED"

    full = invigilator.get(f"/incidents/{incident['id']}").json()["data"]
    assert full["reviews"][0]["decision"] == "FALSE_POSITIVE" and full["reviews"][0]["reviewer"] == "Ines"
    assert world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]["session"]["open_incident_count"] == 0


def test_instructor_can_reinstate_an_auto_finalized_session(world: World) -> None:
    student = world.active_student()
    _strict(world)
    question = world.paper(student)[0]["id"]
    student.save(question, HELLO)
    student.event("APPLICATION_SWITCH_CONFIRMED", "CONFIRMED")
    original = student.get(f"/sessions/{student.session_id}/receipt").json()["data"]

    invigilator = world.make_staff("inv@college.edu", "Ines", [Role.INVIGILATOR])
    world.instructor.post(f"/exams/{world.exam_id}/staff", {"user_id": invigilator.id, "duty": "INVIGILATOR", "can_finalize": True})
    assert invigilator.post(f"/sessions/{student.session_id}/reinstate", {"reason": "mistake"}).status_code == 403

    reopened = world.instructor.post(f"/sessions/{student.session_id}/reinstate", {"reason": "Projector driver popup, verified"})
    assert reopened.status_code == 200 and student.state() == "EXAM_ACTIVE"

    improved = HELLO + "/* more */\n"
    final = student.submit({question: improved}).json()["data"]
    assert final["submission_id"] != original["submission_id"] and final["supersedes_id"] == original["submission_id"]
    # Both records are retained; only the later one is current.
    history = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]["submissions"]
    assert [(s["type"], s["is_current"]) for s in history] == [("MANUAL", True), ("POLICY_FINALIZED", False)]


def test_events_outside_an_active_session_are_recorded_but_not_enforced(world: World) -> None:
    world.ready_exam()
    world.instructor.put(f"/exams/{world.exam_id}/policy", {"preset": "STRICT"})
    waiting = world.enter("CS001")
    outcome = waiting.event("APPLICATION_SWITCH_CONFIRMED", "CONFIRMED").json()["data"]
    assert outcome["state"] == "WAITING_ROOM" and outcome["results"][0]["action"] == "NONE"


def test_emergency_exit_preserves_work_and_needs_authorisation_to_return(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    student.save(question, HELLO)
    left = student.post(f"/sessions/{student.session_id}/emergency-exit", {"reason": "felt unwell"})
    assert left.json()["data"]["state"] == "RECOVERY_PENDING"
    assert world.join(student).json()["data"]["state"] == "RECOVERY_PENDING"
    assert student.get(f"/sessions/{student.session_id}/revisions/latest").json()["data"][0]["source"] == HELLO

    approved = world.instructor.post(f"/sessions/{student.session_id}/approve-recovery", {"reason": "returned"})
    assert approved.status_code == 200 and student.state() == "EXAM_ACTIVE"
    events = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]["events"]
    assert "EMERGENCY_EXIT" in [e["category"] for e in events]


def test_student_can_see_and_contest_their_incidents(world: World) -> None:
    student = world.active_student()
    student.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
    mine = student.get(f"/sessions/{student.session_id}/incidents").json()["data"]
    assert len(mine) == 1 and mine[0]["category"] == "EXTERNAL_PASTE_BLOCKED"
    contested = student.post(
        f"/sessions/{student.session_id}/incidents/{mine[0]['id']}/contest",
        {"statement": "I pressed Ctrl+V by habit; nothing was inserted."},
    )
    assert contested.status_code == 200 and contested.json()["data"]["status"] == "UNDER_REVIEW"
    full = world.instructor.get(f"/incidents/{mine[0]['id']}").json()["data"]
    assert full["reviews"][0]["decision"] == "CONTESTED_BY_STUDENT"
    # Staff cannot file a contest in the student's name.
    forged = world.instructor.post(f"/incidents/{mine[0]['id']}/reviews", {"decision": "CONTESTED_BY_STUDENT", "notes": "x"})
    assert forged.status_code == 400


def test_policy_update_validation(world: World) -> None:
    world.create_exam()
    path = f"/exams/{world.exam_id}/policy"
    bad_action = world.instructor.put(path, {"enforcement": {"EXTERNAL_PASTE_BLOCKED": "EXECUTE"}})
    advisory = world.instructor.put(path, {"enforcement": {"UNUSUAL_CODE_INSERTION": "AUTO_FINALIZE"}})
    server_only = world.instructor.put(path, {"enforcement": {"HEARTBEAT_MISSING": "AUTO_FINALIZE"}})
    limits = world.instructor.put(path, {"limits": {"memory_kb": 99_999_999}})
    thresholds = world.instructor.put(path, {"heartbeat_warning_s": 60, "heartbeat_disconnect_s": 30})
    for response in (bad_action, advisory, server_only, limits, thresholds):
        assert response.status_code == 422 and response.json()["error"]["code"] == "POLICY_INVALID"
    ok = world.instructor.put(path, {"enforcement": {"EXTERNAL_PASTE_BLOCKED": "SUSPEND_PENDING_REVIEW"}, "max_displays": 2})
    assert ok.status_code == 200 and ok.json()["data"]["preset"] == "CUSTOM" and ok.json()["data"]["max_displays"] == 2


def test_audit_rows_and_reviews_are_append_only(world: World, db) -> None:
    from app.models import AppendOnlyViolation, AuditLog, SecurityEvent

    student = world.active_student()
    student.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
    row = db.query(AuditLog).first()
    row.action = "tampered"
    with pytest.raises(AppendOnlyViolation):
        db.flush()
    db.rollback()
    with pytest.raises(AppendOnlyViolation):
        db.delete(db.query(AuditLog).first())
        db.flush()
    db.rollback()
    event = db.query(SecurityEvent).first()
    event.severity = "INFORMATIONAL"
    with pytest.raises(AppendOnlyViolation):
        db.flush()
    db.rollback()
