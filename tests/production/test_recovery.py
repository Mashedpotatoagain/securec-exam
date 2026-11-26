"""Restarts, persistence, backup and restore, and several schedulers at once.

Each test starts its own processes. The restart and backup tests need to stop
and start PostgreSQL and to run ``pg_dump`` / ``pg_restore``; they use the
development instance under ``.tools`` (see ``scripts/setup/dev-postgres.ps1``)
unless ``SECUREC_TEST_PG_BIN`` and ``SECUREC_TEST_PG_DATA`` say otherwise, and
are skipped when neither is available.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx
import psutil
import pytest
from harness import REPO, SOURCE, Cluster, Student, database_url, enter_all, ok, prepare_exam, sha, start_exam, together
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError


def _pg_bin() -> Path | None:
    configured = os.environ.get("SECUREC_TEST_PG_BIN", "").strip()
    candidate = Path(configured) if configured else REPO / ".tools" / "pgsql" / "bin"
    return candidate if (candidate / ("pg_dump.exe" if os.name == "nt" else "pg_dump")).exists() else None


def _pg_data() -> Path | None:
    configured = os.environ.get("SECUREC_TEST_PG_DATA", "").strip()
    candidate = Path(configured) if configured else REPO / ".tools" / "pgdata"
    return candidate if (candidate / "PG_VERSION").exists() else None


def _tool(name: str) -> str:
    binaries = _pg_bin()
    if binaries is None:
        pytest.skip("Blocked by external requirements: PostgreSQL client programs not found (set SECUREC_TEST_PG_BIN)")
    return str(binaries / (f"{name}.exe" if os.name == "nt" else name))


def _pg_ctl(action: str) -> None:
    data = _pg_data()
    if data is None:
        pytest.skip("Blocked by external requirements: this test stops PostgreSQL and manages only the instance under .tools")
    arguments = [_tool("pg_ctl"), "-D", str(data), "-w"]
    arguments += ["-m", "fast", "stop"] if action == "stop" else ["-l", str(data.parent / "pg-server-log.txt"), "start"]
    # No pipes: on Windows the server would inherit them and the call would never return.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    done = subprocess.run(arguments, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          creationflags=flags, timeout=120)
    assert done.returncode == 0, f"pg_ctl {action} exited with {done.returncode}"


def _connection_env(url: str) -> tuple[dict[str, str], list[str]]:
    parsed = make_url(url)
    env = {**os.environ, "PGPASSWORD": parsed.password or ""}
    return env, ["-h", parsed.host or "127.0.0.1", "-p", str(parsed.port or 5432), "-U", parsed.username or "postgres"]


def _deadlines(cluster: Cluster, exam_id: str) -> dict[str, Any]:
    return {str(session_id): deadline for session_id, deadline in cluster.sql(
        "select id, deadline_at from examination_sessions where exam_id = cast(:e as uuid)", e=exam_id)}


def _latest(student: Student) -> dict[str, tuple[int, str]]:
    rows = ok(student.api.get(f"/sessions/{student.session_id}/revisions/latest", headers=student.headers))
    return {row["question_id"]: (row["revision_no"], row["sha256"]) for row in rows}


# ----- the database restarts under a running examination -----------------------------


def test_the_database_restarting_loses_nothing_and_needs_no_application_restart() -> None:
    cluster = Cluster(database_url(), api_processes=2).start()
    try:
        setup = prepare_exam(cluster, students=6)
        students = enter_all(cluster, setup)
        start_exam(cluster, setup, students)
        first = {s.roll: SOURCE + f"/* {s.roll} before the restart */\n" for s in students}
        second = {s.roll: SOURCE + f"/* {s.roll} after the restart */\n" for s in students}
        for student in students:
            ok(student.save(student.questions[0], 1, first[student.roll]))
        deadlines = _deadlines(cluster, setup["exam_id"])
        processes = cluster.process_ids()
        cluster.engine.dispose()

        _pg_ctl("stop")
        try:
            # The application is alive and says, promptly and in a way a client can act on,
            # that it cannot save right now. (Without a connection time-out each of these
            # requests hung for 130 seconds and the readiness check never answered.)
            assert cluster.api.get("/health").status_code == 200
            began = time.monotonic()
            ready = cluster.api.get("/health/ready")
            assert ready.status_code == 503 and ready.json()["data"]["checks"]["database"] == "unavailable"
            assert time.monotonic() - began < 15, "the readiness check waited too long for a database that is down"
            began = time.monotonic()
            refused = together(
                [(lambda s=s: s.heartbeat()) for s in students]
                + [(lambda s=s: s.save(s.questions[0], 2, second[s.roll])) for s in students]
            )
            assert time.monotonic() - began < 15, "requests waited too long for a database that is down"
            assert {r.status_code for r in refused} == {503}, sorted({r.status_code for r in refused})
            assert {r.json()["error"]["code"] for r in refused} == {"DATABASE_UNAVAILABLE"}
            assert all(r.headers.get("Retry-After") for r in refused)
        finally:
            _pg_ctl("start")

        # The same processes recover by themselves.
        recovered = time.monotonic() + 45
        while time.monotonic() < recovered and any(s.heartbeat().status_code != 200 for s in students):
            time.sleep(1)
        assert all(s.heartbeat().status_code == 200 for s in students)
        assert cluster.process_ids() == processes and all(psutil.pid_exists(pid) for pid in processes.values())

        for student in students:
            question = student.questions[0]
            assert _latest(student)[question] == (1, sha(first[student.roll]))  # what was acknowledged is still there
            retry = student.save(question, 2, second[student.roll])  # the client sends again what was refused
            assert retry.status_code == 200 and retry.json()["data"]["acks"][0]["status"] == "STORED"
            assert _latest(student)[question] == (2, sha(second[student.roll]))
        assert _deadlines(cluster, setup["exam_id"]) == deadlines  # no time was added or lost
        receipts = [ok(s.submit()) for s in students]
        assert all(r["receipt_code"] for r in receipts)
        assert cluster.scalar("select count(*) from submissions where exam_id = cast(:e as uuid)", e=setup["exam_id"]) == 6
    finally:
        cluster.stop()


def test_a_request_stuck_behind_a_row_lock_is_answered_instead_of_hanging() -> None:
    """A lock that is never released must not hold a request (and its worker thread) for ever."""
    cluster = Cluster(database_url(), api_processes=1, extra_env={"SECUREC_DB_LOCK_TIMEOUT_SECONDS": "2"}).start()
    try:
        setup = prepare_exam(cluster, students=1)
        students = enter_all(cluster, setup)
        start_exam(cluster, setup, students)
        student = students[0]

        with cluster.engine.connect() as connection:
            transaction = connection.begin()
            connection.execute(
                text("select id from examination_sessions where id = cast(:i as uuid) for update"), {"i": student.session_id})
            began = time.monotonic()
            blocked = student.save(student.questions[0], 1, SOURCE)
            waited = time.monotonic() - began
            transaction.rollback()

        assert 1.5 <= waited < 10, waited
        assert blocked.status_code == 503 and blocked.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
        assert blocked.headers.get("Retry-After")
        again = student.save(student.questions[0], 1, SOURCE)  # the client's retry, once the lock is gone
        assert again.status_code == 200 and again.json()["data"]["acks"][0]["status"] == "STORED"
    finally:
        cluster.stop()


# ----- the application restarts under a running examination --------------------------


def test_killed_application_processes_come_back_with_sessions_time_and_code_intact() -> None:
    first = Cluster(database_url(), api_processes=2).start()
    second: Cluster | None = None
    try:
        setup = prepare_exam(first, students=6)
        students = enter_all(first, setup)
        start_exam(first, setup, students)
        sources = {s.roll: SOURCE + f"/* {s.roll} */\n" for s in students}
        for student in students:
            ok(student.save(student.questions[0], 1, sources[student.roll]))
            ok(student.heartbeat())
        deadlines = _deadlines(first, setup["exam_id"])

        for name in list(first.process_ids()):
            first.kill(name)  # every process, abruptly: no shutdown code runs
        with pytest.raises(httpx.TransportError):
            students[0].heartbeat()

        second = Cluster(database_url(), api_processes=2).start(reset=False)  # new processes, the same database
        for student in students:
            student.api = second.api
        for student in students:
            beat = student.heartbeat()  # the same token, the same session
            assert beat.status_code == 200, beat.text
            assert student.state() == "EXAM_ACTIVE"
            assert _latest(student)[student.questions[0]] == (1, sha(sources[student.roll]))
        assert _deadlines(second, setup["exam_id"]) == deadlines  # the clock did not restart
        for student in students:
            saved = student.save(student.questions[0], 2, sources[student.roll] + "/* more */\n")
            assert saved.status_code == 200 and saved.json()["data"]["acks"][0]["status"] == "STORED"
            assert ok(student.submit())["receipt_code"]
    finally:
        first.stop()
        if second is not None:
            second.stop()


# ----- backup and restore -------------------------------------------------------------

# infrastructure/backup/backup.sh and restore.sh have never run: they need the
# container host. This test runs the same programs with the same options against
# the local PostgreSQL, in the order the scripts use: dump to a stream, read the
# whole dump back, restore into a scratch database, compare, exchange the names
# in one transaction. If a script changes, change this to match (and the reverse).
PSQL_OPTIONS = ["--no-psqlrc", "--quiet", "--tuples-only", "--no-align", "--set", "ON_ERROR_STOP=1"]


def _fingerprint(url: str) -> dict[str, tuple[int, str]]:
    """Row count and a content hash for every table."""
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            tables = [name for (name,) in connection.execute(text(
                "select table_name from information_schema.tables where table_schema = 'public' and table_type = 'BASE TABLE' order by 1"))]
            return {
                table: tuple(connection.execute(text(  # type: ignore[misc]
                    f"select count(*), md5(coalesce(string_agg(md5(t::text), '' order by md5(t::text)), '')) from {table} t")).one())
                for table in tables
            }
    finally:
        engine.dispose()


def test_a_backup_restores_to_an_identical_working_database(tmp_path: Path) -> None:
    url = database_url()
    env, connection_options = _connection_env(url)
    name = make_url(url).database
    scratch = f"{name}_restore"
    replaced = f"{name}_replaced_{time.strftime('%Y%m%dt%H%M%Sz', time.gmtime())}"
    scratch_url = make_url(url).set(database=scratch).render_as_string(hide_password=False)
    partial, dump = tmp_path / "securec-test.dump.partial", tmp_path / "securec-test.dump"

    def psql(database: str, *commands: str, single_transaction: bool = False) -> str:
        arguments = [_tool("psql"), *connection_options, "--dbname", database, *PSQL_OPTIONS]
        if single_transaction:
            arguments.append("--single-transaction")
        for command in commands:
            arguments += ["--command", command]
        done = subprocess.run(arguments, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    cluster = Cluster(url, api_processes=1).start()
    try:
        setup = prepare_exam(cluster, students=4)
        students = enter_all(cluster, setup)
        start_exam(cluster, setup, students)
        for student in students:
            ok(student.save(student.questions[0], 1, SOURCE + f"/* {student.roll} */\n"))
        receipts = {s.roll: ok(s.submit())["receipt_code"] for s in students[:2]}  # two finished, two still writing
        ok(cluster.api.get(f"/sessions/{students[0].session_id}/code", headers=setup["staff"]))  # an audited action
    finally:
        cluster.stop()  # nothing writes while the copy is compared

    restored: Cluster | None = None
    try:
        # --- backup.sh ---
        with open(partial, "wb") as out:
            done = subprocess.run([_tool("pg_dump"), *connection_options, "--dbname", name, "--format", "custom", "--no-owner"],
                                  env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.PIPE)
        assert done.returncode == 0, done.stderr.decode(errors="replace")
        assert partial.stat().st_size > 10_000
        with open(partial, "rb") as source:  # the whole dump is read back, not just its table of contents
            done = subprocess.run([_tool("pg_restore"), f"--file={os.devnull}"], env=env, stdin=source, capture_output=True)
        assert done.returncode == 0, done.stderr.decode(errors="replace")
        partial.rename(dump)

        # --- restore.sh ---
        assert psql("postgres", f"SELECT count(*) FROM pg_database WHERE datname = '{name}'") == "1"
        assert psql(name, "SELECT to_regclass('public.examinations') IS NOT NULL") == "t"
        # The script refuses at this point unless forced: an examination is running. This is the
        # case that matters most, a restore during an examination, so the test goes on as forced.
        assert psql(name, "SELECT count(*) FROM examinations WHERE status IN ('ACTIVE','PAUSED')") == "1"
        psql("postgres", f"DROP DATABASE IF EXISTS {scratch} WITH (FORCE)")
        psql("postgres", f"CREATE DATABASE {scratch} TEMPLATE template0")
        with open(dump, "rb") as source:
            done = subprocess.run([_tool("pg_restore"), *connection_options, "--dbname", scratch, "--no-owner", "--exit-on-error"],
                                  env=env, stdin=source, capture_output=True)
        assert done.returncode == 0, done.stderr.decode(errors="replace")
        assert psql(scratch, "SELECT version_num FROM alembic_version") != ""

        before, after = _fingerprint(url), _fingerprint(scratch_url)
        assert set(after) == set(before) and len(before) >= 37
        assert after == before  # every table: the same rows with the same content
        assert before["submissions"][0] == 2 and before["code_revisions"][0] >= 4 and before["audit_logs"][0] > 0

        # Exchange the names. Both renames happen or neither does.
        psql(
            "postgres",
            f"SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity "
            f"WHERE datname IN ('{name}', '{scratch}') AND pid <> pg_backend_pid()",
            f"ALTER DATABASE {name} RENAME TO {replaced}",
            f"ALTER DATABASE {scratch} RENAME TO {name}",
            single_transaction=True,
        )
        assert psql("postgres", f"SELECT count(*) FROM pg_database WHERE datname IN ('{name}', '{replaced}', '{scratch}')") == "2"
        assert psql(name, "SELECT count(*) FROM examinations WHERE status = 'ACTIVE'") == "1"

        # What is now the live database is not just data: constraints and the append-only rules came with it.
        live = create_engine(url)
        with pytest.raises(DBAPIError, match="append-only"), live.begin() as connection:
            connection.execute(text("update audit_logs set action = 'tampered'"))
        with live.connect() as connection:
            assert connection.execute(text(
                "select count(*) from pg_indexes where indexname = 'uq_submissions_current_per_session'")).scalar() == 1
        live.dispose()
        assert _fingerprint(url) == before

        # And the application runs on it: staff see the submissions, a student still writing carries on.
        restored = Cluster(url, api_processes=1).start(reset=False)
        listed = restored.api.get(f"/exams/{setup['exam_id']}/submissions", headers=setup["staff"], params={"page_size": 50})
        # The table has one row per submitted file: two students, two questions each.
        assert listed.status_code == 200 and listed.json()["meta"]["total"] == 4
        finished, writing = students[0], students[2]
        for student in (finished, writing):
            student.api = restored.api
        assert ok(finished.api.get(f"/sessions/{finished.session_id}/receipt", headers=finished.headers))["receipt_code"] == receipts[finished.roll]
        assert writing.heartbeat().status_code == 200
        more = writing.save(writing.questions[0], 2, SOURCE + "/* after the restore */\n")
        assert more.status_code == 200 and more.json()["data"]["acks"][0]["status"] == "STORED"
        assert ok(writing.submit())["receipt_code"]
    finally:
        if restored is not None:
            restored.stop()
        for leftover in (replaced, scratch):
            subprocess.run([_tool("psql"), *connection_options, "--dbname", "postgres", *PSQL_OPTIONS,
                            "--command", f"DROP DATABASE IF EXISTS {leftover} WITH (FORCE)"],
                           env=env, stdin=subprocess.DEVNULL, capture_output=True)


# ----- more than one scheduler --------------------------------------------------------


def test_three_schedulers_finalise_each_session_once_at_a_real_deadline() -> None:
    """A one-minute examination runs to its real deadline with three scheduler processes sweeping."""
    cluster = Cluster(database_url(), api_processes=2, schedulers=3).start()
    try:
        setup = prepare_exam(cluster, students=8, duration_minutes=1)
        students = enter_all(cluster, setup)
        start_exam(cluster, setup, students)
        for student in students:
            ok(student.save(student.questions[0], 1, SOURCE + f"/* {student.roll} */\n"))

        waited = time.monotonic() + 100  # one minute, the grace period, and time for the sweep
        states: set[str] = set()
        while time.monotonic() < waited:
            for student in students[:2]:
                student.heartbeat()  # stay connected; nobody submits
            states = {state for (state,) in cluster.sql(
                "select state from examination_sessions where exam_id = cast(:e as uuid)", e=setup["exam_id"])}
            if states == {"AUTO_SUBMITTED"}:
                break
            time.sleep(2)
        assert states == {"AUTO_SUBMITTED"}, states

        exam = {"e": setup["exam_id"]}
        submissions = cluster.sql(
            "select session_id, count(*), bool_and(is_current), min(submission_type) from submissions "
            "where exam_id = cast(:e as uuid) group by session_id", **exam)
        assert len(submissions) == 8
        assert all(count == 1 and current and kind == "AUTO_DEADLINE" for _, count, current, kind in submissions), submissions
        endings = cluster.sql(
            "select t.session_id, count(*) from session_state_transitions t join examination_sessions s on s.id = t.session_id "
            "where s.exam_id = cast(:e as uuid) and t.to_state = 'AUTO_SUBMITTED' group by t.session_id", **exam)
        assert len(endings) == 8 and all(count == 1 for _, count in endings), endings
        # One evaluation job per answered file, not one per scheduler.
        assert cluster.scalar("select count(*) from compilation_jobs where exam_id = cast(:e as uuid) and kind = 'EVALUATE'", **exam) == 8
        for student in students:
            receipt = ok(student.api.get(f"/sessions/{student.session_id}/receipt", headers=student.headers))
            assert receipt["submission_type"] == "AUTO_DEADLINE"
            answered = [q for q in receipt["questions"] if q["answered"]]
            assert [q["sha256"] for q in answered] == [sha(SOURCE + f"/* {student.roll} */\n")]
        # No scheduler failed while the others worked.
        assert cluster.tracebacks() == 0, cluster.logs()[-6000:]
    finally:
        cluster.stop()
