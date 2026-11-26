"""Security regression tests: isolation, replay, tampering and input limits."""

from __future__ import annotations

import io
import json

from app.enums import Role
from tests.helpers import API, HELLO, WORKER_TOKEN, World, new_uuid, sha, token_id

# ----- object-level authorisation -------------------------------------------


def test_one_student_cannot_reach_another_students_session(world: World) -> None:
    world.ready_exam()
    alice = world.active_student("CS001")
    bob = world.enter("CS002")
    question = world.paper(alice)[0]["id"]
    alice.save(question, HELLO)
    target = alice.session_id

    attempts = [
        bob.get(f"/sessions/{target}"),
        bob.get(f"/sessions/{target}/paper"),
        bob.get(f"/sessions/{target}/revisions/latest"),
        bob.get(f"/sessions/{target}/receipt"),
        bob.get(f"/sessions/{target}/incidents"),
        bob.post(f"/sessions/{target}/heartbeat", {}),
        bob.post(f"/sessions/{target}/revisions",
                 {"items": [{"question_id": question, "revision_no": 99, "source": "x", "sha256": sha("x")}]}),
        bob.post(f"/sessions/{target}/submit", {"idempotency_key": "k" * 20, "final_sources": []}),
        bob.post(f"/sessions/{target}/emergency-exit", {}),
        bob.post("/compile", {"session_id": target, "question_id": question, "source": HELLO, "revision_no": 1}),
    ]
    for response in attempts:
        assert response.status_code == 404, response.text
        assert response.json()["error"]["code"] == "NOT_FOUND"
    # A session that does not exist is indistinguishable from someone else's.
    assert bob.get(f"/sessions/{new_uuid()}").status_code == 404
    # Nothing of Bob's leaked into Alice's work.
    latest = alice.get(f"/sessions/{target}/revisions/latest").json()["data"]
    assert [r["source"] for r in latest] == [HELLO]


def test_student_cannot_read_another_students_job(world: World) -> None:
    world.ready_exam()
    alice = world.active_student("CS001")
    bob = world.enter("CS002")
    world.worker_alive()
    question = world.paper(alice)[0]["id"]
    job_id = alice.post(
        "/compile", {"session_id": alice.session_id, "question_id": question, "source": HELLO, "revision_no": 1}
    ).json()["data"]["job_id"]
    assert bob.get(f"/jobs/{job_id}").status_code == 404
    assert bob.post(f"/jobs/{job_id}/cancel").status_code == 404


def test_hidden_test_cases_never_reach_a_student(world: World) -> None:
    student = world.active_student()
    world.worker_alive()
    paper_text = student.get(f"/sessions/{student.session_id}/paper").text
    assert "40 2" not in paper_text and '"42' not in paper_text and "HIDDEN" not in paper_text

    question = world.paper(student)[0]["id"]
    job_id = student.post(
        "/run", {"session_id": student.session_id, "question_id": question, "source": HELLO,
                 "revision_no": 1, "mode": "SAMPLES"},
    ).json()["data"]["job_id"]
    claimed = world.worker_claim()
    assert [run["stdin"] for run in claimed["runs"]] == ["1 2\n"]
    assert "expected" not in json.dumps(claimed)  # workers never hold expected output
    world.worker_finish(claimed, outputs={"1 2\n": "3\n"})
    assert "40 2" not in student.get(f"/jobs/{job_id}").text

    # The evaluation job that runs hidden cases is invisible to the student.
    student.submit({question: HELLO})
    evaluation = world.worker_claim()
    assert evaluation["kind"] == "EVALUATE" and len(evaluation["runs"]) == 2
    world.worker_finish(evaluation, outputs={})
    assert student.get(f"/jobs/{evaluation['job_id']}").status_code == 404
    assert student.get(f"/questions/{question}").status_code == 403
    assert student.get(f"/exams/{world.exam_id}/questions").status_code == 403


def test_teaching_assistant_sees_submissions_but_not_monitoring_or_hidden_cases(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    student.submit({question: HELLO})
    ta = world.make_staff("ta@college.edu", "Tara TA", [Role.TEACHING_ASSISTANT])
    assert ta.get(f"/exams/{world.exam_id}").status_code == 404  # not assigned yet
    world.instructor.post(f"/exams/{world.exam_id}/staff", {"user_id": ta.id, "duty": "TEACHING_ASSISTANT"})

    assert ta.get(f"/exams/{world.exam_id}/submissions").status_code == 200
    assert ta.get(f"/exports/exams/{world.exam_id}/zip").status_code == 200
    questions = ta.get(f"/exams/{world.exam_id}/questions").json()["data"]
    assert all(case["kind"] == "SAMPLE" for q in questions for case in q["test_cases"])
    exam = ta.get(f"/exams/{world.exam_id}").json()["data"]
    assert "access_code" not in exam and "policy" not in exam

    for path in (
        f"/exams/{world.exam_id}/monitor", f"/exams/{world.exam_id}/overview", f"/exams/{world.exam_id}/incidents",
        f"/sessions/{student.session_id}/detail", f"/sessions/{student.session_id}/code",
        f"/exports/exams/{world.exam_id}/incidents.csv", f"/exams/{world.exam_id}/audit",
    ):
        assert ta.get(path).status_code == 403, path
    assert ta.post(f"/sessions/{student.session_id}/suspend", {"reason": "because"}).status_code == 403
    assert ta.post(f"/exams/{world.exam_id}/start").status_code == 403


def test_invigilator_is_limited_to_the_assigned_group(world: World) -> None:
    world.ready_exam()
    in_a = world.active_student("CS001")
    in_b = world.enter("CS003")
    groups = {g["name"]: g["id"] for g in world.instructor.get(f"/exams/{world.exam_id}/groups").json()["data"]}
    invigilator = world.make_staff("inv@college.edu", "Ines", [Role.INVIGILATOR])
    world.instructor.post(
        f"/exams/{world.exam_id}/staff", {"user_id": invigilator.id, "duty": "INVIGILATOR", "group_id": groups["A"]}
    )
    rows = invigilator.get(f"/exams/{world.exam_id}/monitor").json()["data"]
    assert {r["roll_number"] for r in rows} == {"CS001"}
    assert invigilator.get(f"/sessions/{in_a.session_id}/detail").status_code == 200
    outside = invigilator.get(f"/sessions/{in_b.session_id}/detail")
    assert outside.status_code == 403 and outside.json()["error"]["code"] == "OUTSIDE_ASSIGNED_GROUP"
    assert invigilator.post(f"/sessions/{in_b.session_id}/suspend", {"reason": "not mine"}).status_code == 403
    # Invigilators neither manage the examination nor export submissions.
    assert invigilator.post(f"/exams/{world.exam_id}/end", {}).status_code == 403
    assert invigilator.get(f"/exports/exams/{world.exam_id}/zip").status_code == 403
    assert invigilator.post(f"/sessions/{in_a.session_id}/finalize", {"reason": "no right"}).status_code == 403


def test_instructor_of_another_course_cannot_see_the_examination(world: World) -> None:
    world.ready_exam()
    outsider = world.make_staff("other@college.edu", "Olga Other", [Role.INSTRUCTOR])
    assert outsider.get(f"/exams/{world.exam_id}").status_code == 404
    assert outsider.get("/exams").json()["data"] == []
    assert outsider.post(f"/exams/{world.exam_id}/start").status_code == 404
    refused = outsider.post("/exams", {"course_id": world.course_id, "name": "Hijack"})
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "NOT_COURSE_INSTRUCTOR"


def test_staff_code_inspection_is_audited(world: World) -> None:
    student = world.active_student()
    student.save(world.paper(student)[0]["id"], HELLO)
    assert world.instructor.get(f"/sessions/{student.session_id}/code").status_code == 200
    actions = [row["action"] for row in world.instructor.get(f"/exams/{world.exam_id}/audit").json()["data"]]
    assert "session.code_viewed" in actions


# ----- identity, access codes, sessions -------------------------------------


def test_wrong_access_code_and_unregistered_student_look_the_same(world: World) -> None:
    world.ready_exam()
    student = world.student("CS001")
    wrong = world.join(student, expect=403, access_code="ZZZZZZ")
    assert wrong.json()["error"]["code"] == "ACCESS_CODE_INVALID"

    # A second examination the student is not registered for.
    first_exam = world.exam_id
    world.create_exam(name="Other")
    world.add_question()
    world.instructor.post(f"/exams/{world.exam_id}/publish")
    not_rostered = world.join(student, expect=403)
    assert not_rostered.json()["error"] == {**wrong.json()["error"], "request_id": not_rostered.json()["error"]["request_id"]}
    world.exam_id = first_exam


def test_expired_access_code_blocks_new_entries_only(world: World, db) -> None:
    from datetime import timedelta

    from app.core.util import utcnow
    from app.models import Examination

    world.ready_exam()
    already_in = world.enter("CS001")
    exam = db.query(Examination).one()
    exam.access_code_expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    newcomer = world.student("CS002")
    assert world.join(newcomer, expect=403).json()["error"]["code"] == "ACCESS_CODE_EXPIRED"
    assert world.join(already_in).status_code == 200  # a crash must not lock a student out


def test_student_identity_comes_from_the_roster_not_the_client(world: World) -> None:
    world.ready_exam()
    student = world.student("CS001")
    body = {"access_code": world.access_code(), "client_instance_id": student.instance_id,
            "client_launch_id": student.launch_id, "platform": "windows", "app_version": "0.1.0",
            "roll_number": "CS999", "name": "Mallory", "user_id": new_uuid(), "group": "B"}
    joined = student.post("/sessions/join", body).json()["data"]
    assert joined["student"]["roll_number"] == "CS001" and joined["student"]["group"] == "A"
    assert student.patch(f"/users/{student.id}", {"full_name": "Mallory"}).status_code == 403


def test_second_instance_is_refused_while_the_first_is_alive(world: World) -> None:
    student = world.active_student()
    student.heartbeat()
    twin = world.student("CS001", instance_id=student.instance_id)  # same credential binding
    twin.instance_id = token_id()
    refused = world.join(twin, expect=409)
    assert refused.json()["error"]["code"] == "SESSION_ACTIVE_ELSEWHERE"
    assert student.state() == "EXAM_ACTIVE"
    detail = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]
    assert "DUPLICATE_SESSION_ATTEMPT" in [e["category"] for e in detail["events"]]
    # A heartbeat claiming another instance is refused as well.
    assert student.post(f"/sessions/{student.session_id}/heartbeat", {"client_instance_id": token_id()}).status_code == 409


def test_old_client_version_is_refused(world: World) -> None:
    world.ready_exam(min_client_version="2.0.0")
    student = world.student("CS001")
    refused = world.join(student, expect=426)
    assert refused.json()["error"]["code"] == "CLIENT_VERSION_REJECTED"
    assert refused.json()["error"]["details"] == {"required": "2.0.0", "current": "0.1.0"}


# ----- replay and tampering -------------------------------------------------


def test_submission_replay_returns_the_same_receipt(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    key = "replay-key-0123456789"
    first = student.submit({question: HELLO}, key=key).json()
    again = student.submit({question: "int main(void){return 9;}\n"}, key=key).json()
    assert first["meta"]["newly_finalized"] is True and again["meta"]["newly_finalized"] is False
    assert again["data"]["submission_id"] == first["data"]["submission_id"]
    assert again["data"]["questions"][0]["sha256"] == sha(HELLO)
    # A different key cannot create a second submission either.
    third = student.submit({question: "int main(void){return 7;}\n"}).json()
    assert third["data"]["submission_id"] == first["data"]["submission_id"]
    assert len(world.instructor.get(f"/exams/{world.exam_id}/submissions?include_superseded=true").json()["data"]) == 2


def test_another_students_idempotency_key_cannot_be_reused(world: World) -> None:
    world.ready_exam()
    alice = world.active_student("CS001")
    bob = world.enter("CS002")
    key = "shared-key-0123456789"
    assert alice.submit(key=key).status_code == 200
    stolen = bob.submit(key=key)
    assert stolen.status_code == 403 and stolen.json()["error"]["code"] == "IDEMPOTENCY_KEY_MISMATCH"


def test_revision_checksum_and_assignment_are_verified(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    bad = student.post(
        f"/sessions/{student.session_id}/revisions",
        {"items": [{"question_id": question, "revision_no": 1, "source": HELLO, "sha256": "0" * 64}]},
    ).json()["data"]["acks"][0]
    assert bad["status"] == "REJECTED" and bad["reason"] == "CHECKSUM_MISMATCH"
    foreign = student.post(
        f"/sessions/{student.session_id}/revisions",
        {"items": [{"question_id": new_uuid(), "revision_no": 1, "source": HELLO, "sha256": sha(HELLO)}]},
    ).json()["data"]["acks"][0]
    assert foreign["status"] == "REJECTED" and foreign["reason"] == "QUESTION_NOT_ASSIGNED"


def test_revision_resend_is_idempotent_and_conflicts_are_reported(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    item = {"question_id": question, "revision_no": 1, "source": HELLO, "sha256": sha(HELLO)}
    path = f"/sessions/{student.session_id}/revisions"
    assert student.post(path, {"items": [item]}).json()["data"]["acks"][0]["status"] == "STORED"
    assert student.post(path, {"items": [item]}).json()["data"]["acks"][0]["status"] == "DUPLICATE"
    clash = student.post(path, {"items": [{**item, "source": "x", "sha256": sha("x")}]}).json()["data"]["acks"][0]
    assert clash["status"] == "REJECTED" and clash["reason"] == "REVISION_CONFLICT" and clash["latest_revision_no"] == 1
    same = student.post(path, {"items": [{**item, "revision_no": 2}]}).json()["data"]["acks"][0]
    assert same["status"] == "UNCHANGED"


def test_source_size_limit_is_enforced(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    big = "/*" + "a" * (100 * 1024) + "*/"
    ack = student.save(question, big).json()["data"]["acks"][0]
    assert ack["status"] == "REJECTED" and ack["reason"] == "SOURCE_TOO_LARGE"


def test_client_cannot_report_server_only_event_categories(world: World) -> None:
    student = world.active_student()
    for category in ("EXAM_AUTO_FINALIZED", "SESSION_SUSPENDED", "DUPLICATE_SESSION_ATTEMPT", "HEARTBEAT_MISSING"):
        response = student.event(category)
        assert response.status_code == 422 and response.json()["error"]["code"] == "CATEGORY_NOT_REPORTABLE"


def test_students_cannot_change_deadline_or_questions(world: World) -> None:
    student = world.active_student()
    before = student.get(f"/sessions/{student.session_id}").json()["data"]["deadline_at"]
    assert student.post(f"/exams/{world.exam_id}/extensions", {"user_id": student.id, "minutes": 60, "reason": "please"}).status_code == 403
    assert student.patch(f"/exams/{world.exam_id}", {"duration_minutes": 600}).status_code == 403
    assert student.put(f"/exams/{world.exam_id}/assignments/{student.id}", {"question_ids": [new_uuid()]}).status_code == 403
    student.heartbeat(client_time="2031-01-01T00:00:00Z")  # a wildly wrong clock changes nothing
    assert student.get(f"/sessions/{student.session_id}").json()["data"]["deadline_at"] == before


# ----- input limits and transport -------------------------------------------


def test_oversized_request_bodies_are_rejected(world: World) -> None:
    student = world.active_student()
    huge = {"items": [{"question_id": new_uuid(), "revision_no": 1, "source": "x" * 250_000, "sha256": "0" * 64}] * 6}
    response = student.post(f"/sessions/{student.session_id}/revisions", huge)
    assert response.status_code == 413 and response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_roster_upload_rejects_other_file_types_and_oversized_files(world: World) -> None:
    world.create_exam()
    for name, payload in (("roster.exe", b"MZ\x90\x00"), ("roster.txt", b"roll_number,name,email\n")):
        response = world.instructor.post(
            f"/exams/{world.exam_id}/roster/preview", files={"file": (name, io.BytesIO(payload), "application/octet-stream")}
        )
        assert response.status_code == 415, name
    disguised = world.instructor.post(
        f"/exams/{world.exam_id}/roster/preview", files={"file": ("roster.xlsx", io.BytesIO(b"not a workbook"), "x/y")}
    )
    assert disguised.status_code == 422 and disguised.json()["error"]["code"] == "ROSTER_UNREADABLE"
    too_big = world.instructor.post(
        f"/exams/{world.exam_id}/roster/preview",
        files={"file": ("roster.csv", io.BytesIO(b"a" * (6 * 1024 * 1024)), "text/csv")},
    )
    assert too_big.status_code == 413


def test_sql_metacharacters_in_search_are_harmless(world: World) -> None:
    world.active_student()
    for needle in ("' OR 1=1 --", "%'; DROP TABLE users; --", '"; SELECT pg_sleep(5); --'):
        assert world.instructor.get(f"/exams/{world.exam_id}/monitor", params={"q": needle}).json()["data"] == []
        assert world.admin.get("/users", params={"q": needle}).status_code == 200
    assert world.admin.get("/users").json()["meta"]["total"] >= 2


def test_internal_worker_api_requires_the_worker_token(world: World) -> None:
    world.active_student()
    body = {"worker_id": "worker-x", "wait_seconds": 0}
    assert world.client.post("/internal/v1/worker/claim", json=body).status_code == 401
    wrong = world.client.post("/internal/v1/worker/claim", json=body, headers={"Authorization": "Bearer nope"})
    assert wrong.status_code == 401
    # A staff or student access token is not a worker token.
    assert world.client.post("/internal/v1/worker/claim", json=body, headers=world.admin.headers).status_code == 401
    ok = world.client.post("/internal/v1/worker/claim", json=body, headers={"Authorization": f"Bearer {WORKER_TOKEN}"})
    assert ok.status_code == 200


def test_security_headers_and_cors(world: World) -> None:
    response = world.client.get(f"{API}/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert response.headers["x-request-id"]

    allowed = world.client.options(
        f"{API}/auth/login", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"}
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
    denied = world.client.options(
        f"{API}/auth/login", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"}
    )
    assert "access-control-allow-origin" not in denied.headers


def test_errors_use_the_standard_envelope(world: World) -> None:
    missing = world.client.get(f"{API}/no-such-endpoint")
    assert missing.status_code == 404 and set(missing.json()["error"]) == {"code", "message", "details", "request_id"}
    invalid = world.client.post(f"{API}/auth/login", json={"email": "x"})
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "VALIDATION_ERROR"
    assert invalid.json()["error"]["details"][0]["field"] in ("email", "password")
