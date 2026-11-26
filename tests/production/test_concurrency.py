"""What happens when requests for the same student arrive at the same instant.

Every test here runs three times: against 1, 2 and 4 API processes sharing one
PostgreSQL database, with requests spread over the processes in turn. SQLite
serialises all transactions, so none of these races can occur in the ordinary
backend suite; PostgreSQL lets them happen.

The rule for every test: no response may be a server error, and what the
database holds afterwards must be what a single careful client would have
produced.
"""

from __future__ import annotations

import random
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from harness import SOURCE, Cluster, SimulatedWorker, Student, enter_all, ok, prepare_exam, sha, start_exam, together
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

pytestmark = pytest.mark.usefixtures("server_errors")

TERMINAL = {"SUBMITTED", "AUTO_SUBMITTED", "AUTO_FINALIZED"}


def no_server_errors(responses: list[httpx.Response]) -> None:
    bad = [f"{r.request.method} {r.request.url.path} -> {r.status_code} {r.text[:200]}" for r in responses if r.status_code >= 500]
    assert not bad, f"{len(bad)} server error(s), for example: {bad[:3]}"


def codes(responses: list[httpx.Response]) -> list[int]:
    return sorted(r.status_code for r in responses)


# ----- entering ---------------------------------------------------------------------


def test_simultaneous_first_joins_create_exactly_one_session(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=6)
    students = [Student(cluster, setup, roll) for roll in sorted(setup["credentials"])]
    for student in students:
        ok(student.sign_in())

    owners = [student for student in students for _ in range(8)]
    responses = together([
        (lambda s=s: s.api.post("/sessions/join", headers=s.headers, json=s.join_body())) for s in owners
    ])

    no_server_errors(responses)
    assert set(codes(responses)) == {200}, codes(responses)
    seen: dict[str, set[str]] = {}
    for student, response in zip(owners, responses, strict=True):
        seen.setdefault(student.roll, set()).add(response.json()["data"]["session_id"])
    assert all(len(ids) == 1 for ids in seen.values()), seen
    rows = cluster.sql(
        "select user_id, count(*) from examination_sessions where exam_id = cast(:e as uuid) group by user_id", e=setup["exam_id"]
    )
    assert len(rows) == 6 and all(count == 1 for _, count in rows), rows


def test_one_credential_presented_by_two_devices_at_once_is_bound_to_one(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=4)
    for roll, credential in sorted(setup["credentials"].items()):
        devices = [secrets.token_hex(12), secrets.token_hex(12)]
        order = [devices[i % 2] for i in range(6)]
        responses = together([
            (lambda d=d, r=roll, c=credential: cluster.api.post("/auth/student/credential-login", json={
                "identifier": r, "credential": c, "client_instance_id": d})) for d in order
        ])
        no_server_errors(responses)
        winners = {device for device, r in zip(order, responses, strict=True) if r.status_code == 200}
        refused = [r for device, r in zip(order, responses, strict=True) if device not in winners]
        assert len(winners) == 1, codes(responses)
        assert len(refused) == 3 and all(r.status_code == 403 and r.json()["error"]["code"] == "CREDENTIAL_ALREADY_USED" for r in refused)
        bound = cluster.scalar(
            "select c.credential_bound_instance from examination_candidates c join student_profiles p on p.user_id = c.user_id "
            "where p.roll_number = :r and c.exam_id = cast(:e as uuid)", r=roll, e=setup["exam_id"],
        )
        assert bound in winners


def test_a_second_instance_cannot_take_over_a_session_in_use(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=3)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)
    for student in students:
        ok(student.heartbeat())

    for student in students:
        other = secrets.token_hex(12)
        responses = together([
            (lambda s=student, o=other: s.api.post(
                "/sessions/join", headers=s.headers, json=s.join_body(instance=o, launch=secrets.token_hex(12))))
            for _ in range(6)
        ])
        no_server_errors(responses)
        assert set(codes(responses)) == {409}, codes(responses)
        assert {r.json()["error"]["code"] for r in responses} == {"SESSION_ACTIVE_ELSEWHERE"}
        rows = cluster.sql(
            "select client_instance_id, state from examination_sessions where id = cast(:i as uuid)", i=student.session_id
        )
        assert rows == [(student.instance, "EXAM_ACTIVE")]
        assert student.heartbeat().status_code == 200


def test_starting_the_examination_from_several_places_at_once_starts_it_once(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=6)
    students = enter_all(cluster, setup)

    responses = together([
        (lambda: cluster.api.post(f"/exams/{setup['exam_id']}/start", headers=setup["staff"])) for _ in range(4)
    ])

    no_server_errors(responses)
    assert codes(responses) == [200, 409, 409, 409], codes(responses)
    started = cluster.sql(
        "select t.session_id, count(*) from session_state_transitions t join examination_sessions s on s.id = t.session_id "
        "where s.exam_id = cast(:e as uuid) and t.to_state = 'EXAM_ACTIVE' group by t.session_id", e=setup["exam_id"],
    )
    assert len(started) == 6 and all(count == 1 for _, count in started), started
    deadlines = cluster.sql(
        "select distinct deadline_at from examination_sessions where exam_id = cast(:e as uuid)", e=setup["exam_id"]
    )
    assert len(deadlines) == 1 and deadlines[0][0] is not None
    for student in students:
        assert student.state() == "EXAM_ACTIVE"


def test_a_start_that_waited_behind_another_does_not_start_the_examination_again(cluster: Cluster) -> None:
    """Two starts queue for the examination's row lock; the second must be refused.

    A second start would move every deadline. (Removing ``populate_existing``
    from the lock helper does not break this particular path, because nothing
    keeps the first-read examination object alive; the finalisation test below
    is the one that depends on it.)
    """
    setup = prepare_exam(cluster, students=3)
    enter_all(cluster, setup)
    exam = {"e": setup["exam_id"]}

    with cluster.engine.connect() as connection, ThreadPoolExecutor(max_workers=2) as pool:
        transaction = connection.begin()
        connection.execute(text("select id from examinations where id = cast(:e as uuid) for update"), exam)
        pending = [
            pool.submit(lambda i=i: cluster.api.post(f"/exams/{setup['exam_id']}/start", headers=setup["staff"], process=i))
            for i in range(2)
        ]
        time.sleep(2.0)
        assert not any(p.done() for p in pending), "a start did not wait for the examination's row lock"
        transaction.commit()
        responses = [p.result(timeout=30) for p in pending]

    no_server_errors(responses)
    assert codes(responses) == [200, 409], codes(responses)
    started = cluster.sql(
        "select t.session_id, count(*) from session_state_transitions t join examination_sessions s on s.id = t.session_id "
        "where s.exam_id = cast(:e as uuid) and t.to_state = 'EXAM_ACTIVE' group by t.session_id", **exam,
    )
    assert len(started) == 3 and all(count == 1 for _, count in started), started
    assert cluster.scalar("select count(*) from audit_logs where action = 'exam.start' and exam_id = cast(:e as uuid)", **exam) == 1


# ----- saving -----------------------------------------------------------------------


def test_concurrent_saves_keep_every_acknowledged_revision(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=6)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)

    plan: list[tuple[Student, str, int, str]] = []
    for student in students:
        question = student.questions[0]
        numbers = list(range(1, 31))
        random.Random(student.roll).shuffle(numbers)  # out of order, as retries after an outage arrive
        numbers += [7, 7, 19]  # and some sent more than once
        for number in numbers:
            plan.append((student, question, number, SOURCE + f"/* {student.roll} revision {number} */\n"))
    random.Random(1).shuffle(plan)

    with ThreadPoolExecutor(max_workers=48) as pool:
        responses = list(pool.map(lambda item: item[0].save(item[1], item[2], item[3]), plan))

    no_server_errors(responses)
    acknowledged: dict[tuple[str, str, int], str] = {}
    for (student, question, number, source), response in zip(plan, responses, strict=True):
        assert response.status_code == 200, response.text
        ack = response.json()["data"]["acks"][0]
        assert ack["status"] in ("STORED", "DUPLICATE"), ack
        acknowledged[(student.session_id, question, number)] = sha(source)
    stored = {
        (str(session_id), str(question_id), number): digest
        for session_id, question_id, number, digest in cluster.sql(
            "select r.session_id, r.question_id, r.revision_no, r.sha256 from code_revisions r "
            "join examination_sessions s on s.id = r.session_id where s.exam_id = cast(:e as uuid)", e=setup["exam_id"],
        )
    }
    assert stored == acknowledged
    for student in students:
        latest = {r["question_id"]: r for r in ok(student.api.get(f"/sessions/{student.session_id}/revisions/latest", headers=student.headers))}
        newest = latest[student.questions[0]]
        assert newest["revision_no"] == 30
        assert newest["sha256"] == sha(SOURCE + f"/* {student.roll} revision 30 */\n")


def test_saving_and_running_the_same_revision_at_once(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=4)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)
    worker = SimulatedWorker(cluster, f"sim-present-{secrets.token_hex(3)}")
    worker.heartbeat()

    for student in students:
        question = student.questions[0]
        source = SOURCE + f"/* {student.roll} */\n"
        request_id = secrets.token_hex(12)
        def save(s: Student = student, q: str = question, text_: str = source) -> httpx.Response:
            return s.save(q, 1, text_)

        def run(s: Student = student, q: str = question, text_: str = source, key: str = request_id) -> httpx.Response:
            return s.run(q, 1, text_, key)

        responses = together([save, run, run, run])
        no_server_errors(responses)
        assert responses[0].status_code == 200
        assert responses[0].json()["data"]["acks"][0]["status"] in ("STORED", "DUPLICATE")
        runs = responses[1:]
        assert set(codes(runs)) == {202}, [r.text[:200] for r in runs]
        assert len({r.json()["data"]["job_id"] for r in runs}) == 1
        assert cluster.scalar("select count(*) from compilation_jobs where client_request_id = :r", r=request_id) == 1
        assert cluster.scalar(
            "select count(*) from code_revisions where session_id = cast(:s as uuid) and question_id = cast(:q as uuid) and revision_no = 1",
            s=student.session_id, q=question,
        ) == 1
    worker.close()


def test_the_same_event_reported_several_times_at_once_is_recorded_once(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=3)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)

    for student in students:
        event = {
            "client_event_id": secrets.token_hex(12), "category": "UNUSUAL_CODE_INSERTION",
            "occurred_at": datetime.now(UTC).isoformat(), "confidence": "LOW", "detection_source": "harness",
            "details": {"inserted_chars": 500},
        }
        responses = together([
            (lambda s=student, e=event: s.api.post(f"/sessions/{s.session_id}/events", headers=s.headers, json={"events": [e]}))
            for _ in range(6)
        ])
        no_server_errors(responses)
        assert set(codes(responses)) == {200}, codes(responses)
        assert cluster.scalar(
            "select count(*) from security_events where client_event_id = :c", c=event["client_event_id"]
        ) == 1


# ----- finalising -------------------------------------------------------------------


def _submission_rows(cluster: Cluster, exam_id: str) -> dict[str, list[tuple[Any, ...]]]:
    rows: dict[str, list[tuple[Any, ...]]] = {}
    for session_id, receipt, kind, current in cluster.sql(
        "select session_id, receipt_code, submission_type, is_current from submissions where exam_id = cast(:e as uuid)", e=exam_id
    ):
        rows.setdefault(str(session_id), []).append((receipt, kind, current))
    return rows


def test_simultaneous_final_submissions_produce_one_submission(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=6)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)
    final_source = SOURCE + "/* final */\n"
    for student in students:
        ok(student.save(student.questions[0], 1, SOURCE))

    owners: list[Student] = []
    calls = []
    for student in students:
        key = secrets.token_hex(16)
        final = [{"question_id": q, "revision_no": 2, "source": final_source, "sha256": sha(final_source)} for q in student.questions]
        # A double click (the same key three times) and a second window (two other keys).
        for chosen in (key, key, key, secrets.token_hex(16), secrets.token_hex(16)):
            owners.append(student)
            calls.append(lambda s=student, k=chosen, f=final: s.submit(f, k))
    responses = together(calls)

    no_server_errors(responses)
    assert set(codes(responses)) == {200}, [r.text[:200] for r in responses if r.status_code != 200][:3]
    receipts: dict[str, set[str]] = {}
    for student, response in zip(owners, responses, strict=True):
        receipts.setdefault(student.session_id, set()).add(response.json()["data"]["receipt_code"])
    assert all(len(found) == 1 for found in receipts.values()), receipts
    held = _submission_rows(cluster, setup["exam_id"])
    assert set(held) == {s.session_id for s in students}
    for session_id, rows in held.items():
        assert len(rows) == 1 and rows[0][2] is True, rows
        assert {rows[0][0]} == receipts[session_id]
    files = cluster.sql(
        "select f.sha256 from submission_files f join submissions s on s.id = f.submission_id where s.exam_id = cast(:e as uuid)",
        e=setup["exam_id"],
    )
    assert len(files) == 12 and {digest for (digest,) in files} == {sha(final_source)}
    assert {s.state() for s in students} == {"SUBMITTED"}


def test_submission_racing_staff_finalisation_and_the_end_of_the_examination(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=8)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)
    for student in students:
        ok(student.save(student.questions[0], 1, SOURCE + f"/* {student.roll} */\n"))

    calls = []
    for student in students:
        calls.append(lambda s=student: s.submit())
        calls.append(lambda s=student: cluster.api.post(
            f"/sessions/{s.session_id}/finalize", headers=setup["staff"], json={"reason": "race test"}))
    calls.append(lambda: cluster.api.post(f"/exams/{setup['exam_id']}/end", headers=setup["staff"], json={"reason": "race test"}))
    responses = together(calls)

    no_server_errors(responses)
    held = _submission_rows(cluster, setup["exam_id"])
    assert set(held) == {s.session_id for s in students}
    for index, student in enumerate(students):
        rows = held[student.session_id]
        assert len(rows) == 1 and rows[0][2] is True, rows  # one submission, never a second that supersedes it
        submitted = responses[index * 2]
        assert submitted.status_code == 200, submitted.text
        assert submitted.json()["data"]["receipt_code"] == rows[0][0]  # the student holds the receipt of what was kept
        assert student.state() in TERMINAL
    assert responses[-1].status_code == 200, responses[-1].text
    assert cluster.scalar("select status from examinations where id = cast(:e as uuid)", e=setup["exam_id"]) in ("ENDED", "COMPLETED", "CLOSED")


def test_a_finalisation_that_waited_behind_another_does_not_finalise_again(cluster: Cluster) -> None:
    """Both requests read the session as "in progress", then queue for its row lock.

    The second must look again once it holds the lock. Acting on what it read
    before the wait, it would write a second submission that supersedes the
    first.
    """
    setup = prepare_exam(cluster, students=1)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)
    student = students[0]
    ok(student.save(student.questions[0], 1, SOURCE))
    session = {"s": student.session_id}

    with cluster.engine.connect() as connection, ThreadPoolExecutor(max_workers=2) as pool:
        transaction = connection.begin()
        connection.execute(text("select id from examination_sessions where id = cast(:s as uuid) for update"), session)
        pending = [
            pool.submit(lambda i=i: cluster.api.post(
                f"/sessions/{student.session_id}/finalize", headers=setup["staff"], json={"reason": "lock test"}, process=i))
            for i in range(2)
        ]
        time.sleep(2.0)
        assert not any(p.done() for p in pending), "a finalisation did not wait for the session's row lock"
        transaction.commit()
        responses = [p.result(timeout=30) for p in pending]

    no_server_errors(responses)
    assert codes(responses) == [200, 409], codes(responses)
    assert cluster.scalar("select count(*) from submissions where session_id = cast(:s as uuid)", **session) == 1
    assert student.state() == "AUTO_FINALIZED"


def test_the_deadline_sweeper_racing_manual_submission(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=10)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)
    for student in students:
        ok(student.save(student.questions[0], 1, SOURCE + f"/* {student.roll} */\n"))

    # The shortest examination is one minute, so the deadline is brought forward
    # in the database; everything after that is the real code path. The sweeper
    # (a separate process) acts once the deadline plus the grace period has
    # passed, and students submit around that same instant.
    grace = 5
    with cluster.engine.begin() as connection:
        connection.execute(
            text("update examination_sessions set deadline_at = now() + interval '3 seconds' where exam_id = cast(:e as uuid)"),
            {"e": setup["exam_id"]},
        )
    began = time.monotonic()
    rng = random.Random(7)

    def submit_near_the_edge(student: Student, offset: float) -> httpx.Response:
        time.sleep(max(0.0, 3 + grace + offset - (time.monotonic() - began)))
        return student.submit()

    offsets = [rng.uniform(-0.8, 1.2) for _ in students]
    with ThreadPoolExecutor(max_workers=len(students)) as pool:
        responses = list(pool.map(submit_near_the_edge, students, offsets))

    no_server_errors(responses)
    waited = time.monotonic() + 20
    while time.monotonic() < waited and {s.state() for s in students} - TERMINAL:
        time.sleep(0.5)
    held = _submission_rows(cluster, setup["exam_id"])
    assert set(held) == {s.session_id for s in students}
    for student, response in zip(students, responses, strict=True):
        rows = held[student.session_id]
        assert len(rows) == 1 and rows[0][2] is True, rows
        assert rows[0][1] in ("MANUAL", "AUTO_DEADLINE")
        assert response.status_code == 200, response.text
        assert response.json()["data"]["receipt_code"] == rows[0][0]
        ended = cluster.scalar(
            "select count(*) from session_state_transitions where session_id = cast(:s as uuid) "
            "and to_state in ('SUBMITTED', 'AUTO_SUBMITTED', 'AUTO_FINALIZED')", s=student.session_id,
        )
        assert ended == 1


# ----- the job queue ----------------------------------------------------------------


def test_each_queued_job_goes_to_exactly_one_worker(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=12)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)
    tag = secrets.token_hex(3)
    workers = [SimulatedWorker(cluster, f"sim-{tag}-{i}", listener=i) for i in range(6)]
    for worker in workers:
        worker.heartbeat()
    for student in students:
        assert student.run(student.questions[0], 1, SOURCE).status_code == 202
    mine = {str(job_id) for (job_id,) in cluster.sql(
        "select id from compilation_jobs where exam_id = cast(:e as uuid)", e=setup["exam_id"])}
    assert len(mine) == 12

    def drain(worker: SimulatedWorker) -> list[dict[str, Any]]:
        taken, idle = [], 0
        while idle < 4:
            job = worker.claim(0)
            if job is None:
                idle += 1
                time.sleep(0.05)
            else:
                idle = 0
                taken.append(job)
        return taken

    taken = together([(lambda w=w: drain(w)) for w in workers])

    claimed = [job["job_id"] for jobs in taken for job in jobs]
    assert len(claimed) == len(set(claimed)), "a job was handed to two workers"
    assert mine <= set(claimed)
    for worker, jobs in zip(workers, taken, strict=True):
        other = next(w for w in workers if w is not worker)
        for job in jobs:
            assert other.answer(job) is False  # not the claimant
            assert worker.answer(job) is True
            assert worker.answer(job) is False  # already answered
    rows = cluster.sql(
        "select status, attempts from compilation_jobs where exam_id = cast(:e as uuid)", e=setup["exam_id"])
    assert {status for status, _ in rows} == {"COMPLETED"} and {attempts for _, attempts in rows} == {1}, rows
    for worker in workers:
        worker.close()


# ----- the database itself ----------------------------------------------------------


def test_a_request_waits_for_a_row_lock_and_then_succeeds(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=1)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)
    student = students[0]

    with cluster.engine.connect() as connection, ThreadPoolExecutor(max_workers=1) as pool:
        transaction = connection.begin()
        connection.execute(
            text("select id from examination_sessions where id = cast(:i as uuid) for update"), {"i": student.session_id})
        began = time.monotonic()
        pending = pool.submit(lambda: student.save(student.questions[0], 1, SOURCE))
        time.sleep(1.5)
        assert not pending.done(), "the save did not wait for the row lock"
        transaction.commit()
        response = pending.result(timeout=30)

    assert time.monotonic() - began >= 1.5
    assert response.status_code == 200 and response.json()["data"]["acks"][0]["status"] == "STORED"


def _copy_row(cluster: Cluster, table: str, where: str, overrides: dict[str, str], **params: Any) -> None:
    """Insert a copy of one existing row with a new primary key. Must be refused by a constraint."""
    described = cluster.sql(
        "select column_name, data_type from information_schema.columns where table_schema = 'public' and table_name = :t "
        "order by ordinal_position", t=table)
    # A uuid key gets a new value; a numbered key is left to the database.
    columns = [name for name, kind in described if name != "id" or kind == "uuid"]
    values = ["gen_random_uuid()" if name == "id" else overrides.get(name, name) for name in columns]
    statement = f"insert into {table} ({', '.join(columns)}) select {', '.join(values)} from {table} where {where} limit 1"
    with cluster.engine.begin() as connection:
        connection.execute(text(statement), params)


def test_the_migrated_schema_refuses_duplicates_and_changes_to_evidence(cluster: Cluster) -> None:
    setup = prepare_exam(cluster, students=2)
    students = enter_all(cluster, setup)
    start_exam(cluster, setup, students)
    student = students[0]
    ok(student.save(student.questions[0], 1, SOURCE))
    ok(student.api.post(f"/sessions/{student.session_id}/events", headers=student.headers, json={"events": [{
        "client_event_id": secrets.token_hex(12), "category": "UNUSUAL_CODE_INSERTION", "occurred_at": datetime.now(UTC).isoformat(),
        "confidence": "LOW", "detection_source": "harness", "details": {"inserted_chars": 500}}]}))
    ok(student.submit())
    session = {"s": student.session_id}
    random_code = "upper(substr(md5(random()::text), 1, 12))"

    with pytest.raises(IntegrityError, match="uq_examination_sessions_exam_id"):
        _copy_row(cluster, "examination_sessions", "id = cast(:s as uuid)", {"public_code": random_code}, **session)
    with pytest.raises(IntegrityError, match="uq_code_revisions_session_id"):
        _copy_row(cluster, "code_revisions", "session_id = cast(:s as uuid)", {}, **session)
    with pytest.raises(IntegrityError, match="uq_submissions_current_per_session"):
        _copy_row(cluster, "submissions", "session_id = cast(:s as uuid)",
                  {"receipt_code": random_code, "idempotency_key": "null"}, **session)
    with pytest.raises(IntegrityError, match="uq_security_events_session_id"):
        _copy_row(cluster, "security_events", "session_id = cast(:s as uuid)", {}, **session)

    for statement in (
        "update audit_logs set action = 'tampered'",
        "delete from audit_logs",
        "update security_events set category = 'TAMPERED' where session_id = cast(:s as uuid)",
        "update incident_reviews set note = 'tampered'",
    ):
        if statement.startswith("update incident_reviews") and cluster.scalar("select count(*) from incident_reviews") == 0:
            continue
        with pytest.raises(DBAPIError, match="append-only"), cluster.engine.begin() as connection:
            connection.execute(text(statement), session if ":s" in statement else {})
