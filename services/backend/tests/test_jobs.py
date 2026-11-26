"""The compile and run queue: quotas, backpressure, recovery and outcomes."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from app.core.config import get_settings
from app.core.util import utcnow
from app.db import session_factory
from app.models import CompilationJob, WorkerHeartbeat
from app.services import jobs
from tests.helpers import HELLO, World


def _compile(student, question: str, source: str = HELLO, **extra):
    return student.post(
        "/compile",
        {"session_id": student.session_id, "question_id": question, "source": source,
         "revision_no": student.next_revision(question), **extra},
    )


def test_outputs_match_modes() -> None:
    assert jobs.outputs_match("3\n", "3\n", "EXACT")
    assert not jobs.outputs_match("3", "3\n", "EXACT")
    assert jobs.outputs_match("3  \r\n\n\n", "3\n", "WHITESPACE_NORMALIZED")
    assert jobs.outputs_match("a b\nc", "a b\nc\n", "WHITESPACE_NORMALIZED")
    assert not jobs.outputs_match("a  b\n", "a b\n", "WHITESPACE_NORMALIZED")  # interior spacing still matters
    assert not jobs.outputs_match("3\n4\n", "3\n", "WHITESPACE_NORMALIZED")


def test_compile_saves_the_source_before_queueing(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    # No worker is connected: the request fails, but the code is already saved.
    refused = _compile(student, question)
    assert refused.status_code == 503 and refused.json()["error"]["code"] == "EXECUTION_UNAVAILABLE"
    assert "retry-after" in refused.headers
    saved = student.get(f"/sessions/{student.session_id}/revisions/latest").json()["data"]
    assert saved[0]["source"] == HELLO


def test_compile_error_is_reported_with_diagnostics(world: World) -> None:
    student = world.active_student()
    world.worker_alive()
    question = world.paper(student)[0]["id"]
    job_id = _compile(student, question, "int main(void){ return }\n").json()["data"]["job_id"]
    claimed = world.worker_claim()
    assert claimed["kind"] == "COMPILE" and claimed["runs"] == []
    world.worker_finish(claimed, compile_outcome="ERROR", diagnostics="main.c:1:24: error: expected expression before '}' token")
    view = student.get(f"/jobs/{job_id}").json()["data"]
    assert view["status"] == "COMPLETED" and view["compile"]["outcome"] == "ERROR"
    assert "expected expression" in view["compile"]["diagnostics"] and view["results"] == []
    row = world.instructor.get(f"/exams/{world.exam_id}/monitor").json()["data"][0]
    assert (row["compile_count"], row["compile_error_count"], row["run_success_count"]) == (1, 1, 0)


@pytest.mark.parametrize(
    "outcome",
    ["RUNTIME_ERROR", "SEGMENTATION_FAULT", "TIME_LIMIT_EXCEEDED", "MEMORY_LIMIT_EXCEEDED", "OUTPUT_LIMIT_EXCEEDED"],
)
def test_run_outcomes_are_distinguished(world: World, outcome: str) -> None:
    student = world.active_student()
    world.worker_alive()
    question = world.paper(student)[0]["id"]
    job_id = student.post(
        "/run", {"session_id": student.session_id, "question_id": question, "source": HELLO,
                 "revision_no": 1, "stdin": "5\n"},
    ).json()["data"]["job_id"]
    claimed = world.worker_claim()
    assert claimed["runs"] == [{"run_id": "custom", "stdin": "5\n"}]
    world.worker_finish(claimed, run_outcome=outcome)
    result = student.get(f"/jobs/{job_id}").json()["data"]["results"][0]
    assert result["outcome"] == outcome and "passed" not in result


def test_one_job_in_flight_per_student(world: World) -> None:
    world.ready_exam()
    alice, bob = world.active_student("CS001"), world.enter("CS002")
    world.worker_alive()
    question = world.paper(alice)[0]["id"]
    first = _compile(alice, question)
    assert first.status_code == 202
    second = _compile(alice, question)
    assert second.status_code == 409 and second.json()["error"]["code"] == "JOB_IN_PROGRESS"
    assert second.json()["error"]["details"]["job_id"] == first.json()["data"]["job_id"]
    # Another student is unaffected, and jobs are served oldest first.
    assert _compile(bob, world.paper(bob)[0]["id"]).status_code == 202
    assert world.worker_claim()["job_id"] == first.json()["data"]["job_id"]


def test_client_request_id_makes_compile_idempotent(world: World) -> None:
    student = world.active_student()
    world.worker_alive()
    question = world.paper(student)[0]["id"]
    body = {"session_id": student.session_id, "question_id": question, "source": HELLO,
            "revision_no": 1, "client_request_id": "request-0123456789"}
    first, second = student.post("/compile", body), student.post("/compile", body)
    assert first.status_code == second.status_code == 202
    assert first.json()["data"]["job_id"] == second.json()["data"]["job_id"]


def test_compile_rate_limit_is_per_student_and_configurable(world: World) -> None:
    world.ready_exam()
    world.instructor.put(f"/exams/{world.exam_id}/policy", {"compile_rate_per_minute": 2})
    alice, bob = world.active_student("CS001"), world.enter("CS002")
    question = world.paper(alice)[0]["id"]
    codes = []
    for _ in range(3):
        world.worker_alive()
        response = _compile(alice, question)
        codes.append(response.status_code)
        world.drain_worker()
    assert codes == [202, 202, 429]
    assert _compile(bob, world.paper(bob)[0]["id"]).status_code == 202


def test_queue_backpressure_refuses_compiles_but_not_saves_or_submission(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.ready_exam()
    alice, bob = world.active_student("CS001"), world.enter("CS002")
    world.worker_alive()
    monkeypatch.setattr(get_settings(), "queue_max_depth", 1)
    assert _compile(alice, world.paper(alice)[0]["id"]).status_code == 202
    question = world.paper(bob)[0]["id"]
    busy = _compile(bob, question)
    assert busy.status_code == 503 and busy.json()["error"]["code"] == "EXECUTION_BUSY"
    # Saving and submitting never touch the queue.
    assert bob.save(question, HELLO).json()["data"]["acks"][0]["status"] in ("STORED", "UNCHANGED")
    assert bob.submit().status_code == 200


def test_interactive_jobs_run_before_post_submission_evaluation(world: World) -> None:
    world.ready_exam()
    alice, bob = world.active_student("CS001"), world.enter("CS002")
    world.worker_alive()
    alice_question = world.paper(alice)[0]["id"]
    alice.submit({alice_question: HELLO})  # queues an evaluation job first
    interactive = _compile(bob, world.paper(bob)[0]["id"]).json()["data"]["job_id"]
    assert world.worker_claim()["job_id"] == interactive
    assert world.worker_claim()["kind"] == "EVALUATE"


def test_cancel_queued_and_running_jobs(world: World) -> None:
    student = world.active_student()
    world.worker_alive()
    question = world.paper(student)[0]["id"]
    queued = _compile(student, question).json()["data"]["job_id"]
    assert student.post(f"/jobs/{queued}/cancel").json()["data"]["status"] == "CANCELLED"
    assert world.worker_claim() is None

    running = _compile(student, question).json()["data"]["job_id"]
    claimed = world.worker_claim()
    assert student.post(f"/jobs/{running}/cancel").json()["data"]["status"] == "RUNNING"
    polled = world.client.get(f"/internal/v1/worker/jobs/{running}/cancelled", headers=world.worker_headers)
    assert polled.json()["data"]["cancelled"] is True
    world.worker_finish(claimed)
    assert student.get(f"/jobs/{running}").json()["data"]["status"] == "CANCELLED"


def test_result_from_the_wrong_worker_is_ignored(world: World) -> None:
    student = world.active_student()
    world.worker_alive("worker-1")
    world.worker_alive("worker-2")
    question = world.paper(student)[0]["id"]
    job_id = _compile(student, question).json()["data"]["job_id"]
    claimed = world.worker_claim("worker-1")
    assert world.worker_finish(claimed, worker_id="worker-2") is False
    assert student.get(f"/jobs/{job_id}").json()["data"]["status"] == "RUNNING"
    assert world.worker_finish(claimed, worker_id="worker-1") is True
    assert world.worker_finish(claimed, worker_id="worker-1") is False  # a result is accepted once


def test_worker_crash_requeues_then_fails_the_job(world: World) -> None:
    student = world.active_student()
    world.worker_alive()
    question = world.paper(student)[0]["id"]
    job_id = _compile(student, question).json()["data"]["job_id"]

    def age_claim() -> None:
        with session_factory()() as db:
            job = db.get(CompilationJob, uuid.UUID(job_id))
            job.claimed_at = utcnow() - timedelta(minutes=10)
            db.commit()

    for expected in ({"requeued": 1, "failed": 0}, {"requeued": 0, "failed": 1}):
        assert world.worker_claim() is not None  # claimed, then the worker dies
        age_claim()
        with session_factory()() as db:
            assert jobs.reap(db) == expected
    view = student.get(f"/jobs/{job_id}").json()["data"]
    assert view["status"] == "FAILED" and view["compile"]["outcome"] == "UNAVAILABLE"
    assert "stopped responding" in view["error"]
    # The student can try again; nothing blocks the next request.
    assert _compile(student, question).status_code == 202


def test_jobs_fail_cleanly_when_every_worker_disappears(world: World) -> None:
    student = world.active_student()
    world.worker_alive()
    question = world.paper(student)[0]["id"]
    job_id = _compile(student, question).json()["data"]["job_id"]
    with session_factory()() as db:
        db.query(WorkerHeartbeat).update({WorkerHeartbeat.last_seen_at: utcnow() - timedelta(minutes=10)})
        db.query(CompilationJob).update({CompilationJob.created_at: utcnow() - timedelta(minutes=10)})
        db.commit()
        assert jobs.reap(db) == {"requeued": 0, "failed": 1}
    assert student.get(f"/jobs/{job_id}").json()["data"]["error"] == "No execution worker is available"


def test_worker_that_failed_its_self_test_is_not_counted(world: World) -> None:
    student = world.active_student()
    world.worker_alive("worker-bad", selftest=False)
    question = world.paper(student)[0]["id"]
    assert _compile(student, question).json()["error"]["code"] == "EXECUTION_UNAVAILABLE"
    ready = world.client.get("/api/v1/health/ready").json()["data"]
    assert ready["ready"] is True and ready["checks"]["execution_workers"] == "none-connected"


def test_oversized_stdin_is_rejected(world: World) -> None:
    student = world.active_student()
    world.worker_alive()
    question = world.paper(student)[0]["id"]
    response = student.post(
        "/run", {"session_id": student.session_id, "question_id": question, "source": HELLO,
                 "revision_no": 1, "stdin": "9" * 70_000},
    )
    assert response.status_code == 413 and response.json()["error"]["code"] == "STDIN_TOO_LARGE"


def test_question_limits_override_policy_limits_within_ceilings(world: World) -> None:
    world.create_exam()
    world.add_question("Slow one", limits={"cpu_time_ms": 4000})
    refused = world.instructor.post(f"/exams/{world.exam_id}/questions", {"title": "Bad", "limits": {"cpu_time_ms": 999999}})
    assert refused.status_code == 422
    world.import_roster()
    world.instructor.post(f"/exams/{world.exam_id}/publish")
    student = world.active_student()
    world.worker_alive()
    _compile(student, world.paper(student)[0]["id"])
    limits = world.worker_claim()["limits"]
    assert limits["cpu_time_ms"] == 4000 and limits["memory_kb"] == 131072 and limits["compile_timeout_ms"] == 10000


def test_a_worker_that_failed_its_self_test_is_given_no_jobs(world: World) -> None:
    student = world.active_student()
    world.worker_alive("worker-good")
    question = world.paper(student)[0]["id"]
    assert _compile(student, question).status_code == 202

    world.worker_alive("worker-bad", selftest=False)
    refused = world.client.post(
        "/internal/v1/worker/claim", headers=world.worker_headers, json={"worker_id": "worker-bad", "wait_seconds": 0}
    )
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "WORKER_NOT_ACCEPTED"
    # The job is still there for a worker that passed.
    assert world.worker_claim("worker-good") is not None


@pytest.mark.parametrize(
    ("sandbox", "selftest", "reported", "accepted"),
    [
        ("isolate", True, True, True),
        ("isolate", False, True, False),
        ("dev-unsafe", True, True, False),  # no isolation: never in production, whatever it claims
        ("", True, False, False),  # never reported anything
    ],
)
def test_production_gives_jobs_only_to_an_isolating_worker_that_passed(
    world: World, monkeypatch: pytest.MonkeyPatch, sandbox: str, selftest: bool, reported: bool, accepted: bool
) -> None:
    if reported:
        response = world.client.post(
            "/internal/v1/worker/heartbeat", headers=world.worker_headers,
            json={"worker_id": "worker-x", "sandbox": sandbox, "selftest_passed": selftest, "info": {}},
        )
        assert response.status_code == 200
    monkeypatch.setattr(get_settings(), "env", "production")
    with session_factory()() as db:
        refusal = jobs.worker_refusal(db, "worker-x")
    assert (refusal is None) is accepted, refusal

    monkeypatch.setattr(get_settings(), "env", "development")
    with session_factory()() as db:
        # Outside production the development runner is usable, but a failed self-test still is not.
        assert (jobs.worker_refusal(db, "worker-x") is None) is (selftest or not reported)
