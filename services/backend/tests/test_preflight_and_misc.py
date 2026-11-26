"""Preflight evaluation, similarity analysis, retention and configuration."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from app.core.config import Settings
from app.core.util import utcnow
from app.db import session_factory
from app.models import AuditLog, CodeRevision, Examination, SecurityEvent, SecurityIncident, Submission
from app.services import similarity
from tests.helpers import HELLO, World

# ----- preflight ------------------------------------------------------------


def _check(result: dict, key: str) -> dict:
    return next(c for c in result["checks"] if c["key"] == key)


def test_violation_on_a_mandatory_check_blocks_entry_with_remediation(world: World) -> None:
    world.ready_exam()
    student = world.student("CS001")
    world.join(student)
    result = world.preflight(student, {"remote_access": "POTENTIAL_VIOLATION"}).json()["data"]
    assert result["passed"] is False and result["state"] == "PREFLIGHT_FAILED"
    remote = _check(result, "remote_access")
    assert remote["outcome"] == "FAIL" and remote["mandatory"] is True and "Close the listed" in remote["remediation"]
    assert student.post(f"/sessions/{student.session_id}/enter-waiting-room").status_code == 409

    # Running the checks again after fixing the problem clears the failure.
    again = world.preflight(student).json()["data"]
    assert again["passed"] is True and again["state"] == "PREFLIGHT_PENDING"


def test_unverifiable_status_is_never_reported_as_a_pass(world: World) -> None:
    world.ready_exam()
    student = world.student("CS001")
    world.join(student)
    result = world.preflight(
        student,
        {"foreground_detection": "UNSUPPORTED", "virtual_machine": "UNABLE_TO_VERIFY", "content_protection": "PERMISSION_UNAVAILABLE"},
    ).json()["data"]
    # These are advisory or need no positive verification, so entry is allowed...
    assert result["passed"] is True
    for key in ("foreground_detection", "virtual_machine", "content_protection"):
        check = _check(result, key)
        # ...but each is shown as unverified, with its real status, never as PASS.
        assert check["outcome"] == "UNVERIFIED" and check["status"] != "SUPPORTED_ACTIVE"
    detail_path = f"/sessions/{student.session_id}/detail"
    capabilities = {c["key"]: c for c in world.instructor.get(detail_path).json()["data"]["capabilities"]}
    assert capabilities["virtual_machine"]["passed"] is False and capabilities["virtual_machine"]["status"] == "UNABLE_TO_VERIFY"


def test_checks_that_must_be_verified_block_when_unverified(world: World) -> None:
    world.ready_exam()
    student = world.student("CS001")
    world.join(student)
    result = world.preflight(student, {"paste_guard": "UNABLE_TO_VERIFY"}).json()["data"]
    assert result["passed"] is False and _check(result, "paste_guard")["outcome"] == "FAIL"


def test_a_check_the_client_omits_counts_as_unknown(world: World) -> None:
    world.ready_exam()
    student = world.student("CS001")
    world.join(student)
    result = student.post(f"/sessions/{student.session_id}/preflight", {"checks": []}).json()["data"]
    assert result["passed"] is False
    kiosk = _check(result, "kiosk_mode")
    assert kiosk["status"] == "UNABLE_TO_VERIFY" and kiosk["outcome"] == "FAIL"


def test_server_rederives_display_and_clock_results_from_measurements(world: World) -> None:
    world.ready_exam()
    student = world.student("CS001")
    world.join(student)
    # The client claims everything is fine but reports two displays and a 10-minute clock error.
    result = world.preflight(
        student, data={"display_configuration": {"display_count": 2}, "clock_sync": {"offset_ms": 600_000}}
    ).json()["data"]
    assert result["passed"] is False
    assert _check(result, "display_configuration")["status"] == "POTENTIAL_VIOLATION"
    assert "2 displays connected; 1 permitted" in _check(result, "display_configuration")["detail"]
    assert _check(result, "clock_sync")["outcome"] == "FAIL"


def test_documented_exception_waives_one_check_for_one_student(world: World) -> None:
    world.ready_exam()
    alice, bob = world.student("CS001"), world.student("CS002")
    world.join(alice)
    world.join(bob)
    two_displays = {"display_configuration": {"display_count": 2}}
    assert world.preflight(alice, data=two_displays).json()["data"]["passed"] is False

    granted = world.instructor.post(
        f"/exams/{world.exam_id}/preflight-exceptions",
        {"user_id": alice.id, "check_key": "display_configuration", "reason": "Screen magnifier accommodation, ref. DS-114"},
    )
    assert granted.status_code == 201
    waived = world.preflight(alice, data=two_displays).json()["data"]
    assert waived["passed"] is True and _check(waived, "display_configuration")["outcome"] == "WAIVED"
    # The waiver is personal: the policy is unchanged for everyone else.
    assert world.preflight(bob, data=two_displays).json()["data"]["passed"] is False
    # Server-side checks cannot be waived.
    refused = world.instructor.post(
        f"/exams/{world.exam_id}/preflight-exceptions",
        {"user_id": alice.id, "check_key": "app_version", "reason": "please let them in"},
    )
    assert refused.status_code == 400 and refused.json()["error"]["code"] == "CHECK_NOT_WAIVABLE"


def test_compiler_service_check_reflects_worker_availability(world: World) -> None:
    world.ready_exam()
    student = world.student("CS001")
    world.join(student)
    world.worker_alive()
    compiler = _check(world.preflight(student).json()["data"], "compiler_service")
    assert compiler["status"] == "SUPPORTED_ACTIVE" and compiler["outcome"] == "PASS"


def test_restart_before_the_start_repeats_the_checks(world: World) -> None:
    world.ready_exam()
    student = world.enter("CS001")
    assert student.state() == "WAITING_ROOM"
    student.launch_id = "relaunched-0123456789"
    assert world.join(student).json()["data"]["state"] == "PREFLIGHT_PENDING"
    assert student.post(f"/sessions/{student.session_id}/enter-waiting-room").json()["error"]["code"] == "PREFLIGHT_REQUIRED"


# ----- similarity -----------------------------------------------------------

ORIGINAL = """
#include <stdio.h>
/* count primes below n */
int is_prime(int value) {
    if (value < 2) return 0;
    for (int d = 2; d * d <= value; d++) {
        if (value % d == 0) return 0;
    }
    return 1;
}
int main(void) {
    int n, count = 0;
    scanf("%d", &n);
    for (int i = 0; i < n; i++) {
        if (is_prime(i)) count++;
    }
    printf("%d\\n", count);
    return 0;
}
"""

# The same program with identifiers renamed, comments changed and layout altered.
DISGUISED = """
#include <stdio.h>
// my own work
int check(int x)
{
    if (x < 2)
        return 0;
    for (int k = 2; k * k <= x; k++)
    {
        if (x % k == 0)
            return 0;
    }
    return 1;
}

int main(void)
{
    int limit, total = 0;
    scanf("%d", &limit);
    for (int j = 0; j < limit; j++)
    {
        if (check(j)) total++;
    }
    printf("%d\\n", total);
    return 0;
}
"""

DIFFERENT = """
#include <stdio.h>
#include <string.h>
int main(void) {
    char sieve[100001];
    int n, count = 0;
    scanf("%d", &n);
    memset(sieve, 1, sizeof sieve);
    sieve[0] = sieve[1] = 0;
    for (long p = 2; p < n; p++) {
        if (!sieve[p]) continue;
        count++;
        for (long m = p * p; m < n; m += p) sieve[m] = 0;
    }
    printf("%d\\n", count);
    return 0;
}
"""


def test_tokenizer_ignores_comments_layout_names_and_literals() -> None:
    first = [t.text for t in similarity.tokenize('int total = 10; /* c */ printf("%d", total);')]
    second = [t.text for t in similarity.tokenize('int   x=99;// other\nprintf( "other" ,x) ;')]
    assert first == second == ["int", "ID", "=", "NUM", ";", "printf", "(", "STR", ",", "ID", ")", ";"]
    lines = [t.line for t in similarity.tokenize("int a;\n\n/* two\nlines */\nint b;")]
    assert lines == [1, 1, 1, 5, 5, 5]


def test_renamed_and_reformatted_copy_scores_high_and_independent_work_low() -> None:
    result = similarity.analyse({"a": ORIGINAL, "b": DISGUISED, "c": DIFFERENT}, threshold=0.0)
    scores = {(p["a"], p["b"]): p["score"] for p in result["pairs"]}
    assert scores[("a", "b")] >= 0.9
    assert scores[("a", "c")] < 0.4 and scores[("b", "c")] < 0.4
    top = result["pairs"][0]
    assert (top["a"], top["b"]) == ("a", "b") and top["regions"] and top["regions"][0]["a"][0] >= 1


def test_starter_code_is_not_counted_as_similarity() -> None:
    starter = ORIGINAL  # the whole scaffold was handed out by the instructor
    result = similarity.analyse({"a": ORIGINAL, "b": DISGUISED}, starter_code=starter, threshold=0.0)
    assert result["pairs"] == [] or result["pairs"][0]["score"] < 0.2


def test_short_programs_are_flagged_as_unreliable() -> None:
    tiny = "int main(void){return 0;}"
    result = similarity.analyse({"a": tiny, "b": tiny, "c": ORIGINAL}, threshold=0.0)
    assert result["too_short"] == ["a", "b"]
    assert all(not p["reliable"] for p in result["pairs"] if {p["a"], p["b"]} & {"a", "b"})


def test_similarity_report_through_the_api(world: World) -> None:
    world.ready_exam(questions=1)
    sources = {"CS001": ORIGINAL, "CS002": DISGUISED, "CS003": DIFFERENT}
    question_id = ""
    for index, (roll, source) in enumerate(sources.items()):
        student = world.active_student(roll) if index == 0 else world.enter(roll)
        question_id = world.paper(student)[0]["id"]
        student.submit({question_id: source})
    report = world.instructor.post(f"/exams/{world.exam_id}/similarity", {"question_id": question_id, "threshold": 0.5})
    assert report.status_code == 201, report.text
    data = report.json()["data"]
    assert data["submission_count"] == 3 and data["pair_count"] == 1
    assert {data["pairs"][0]["roll_a"], data["pairs"][0]["roll_b"]} == {"CS001", "CS002"}
    assert "human review only" in data["notes"]
    listed = world.instructor.get(f"/exams/{world.exam_id}/similarity").json()["data"]
    assert listed[0]["id"] == data["id"]
    # Similarity never changes a submission or opens an incident.
    assert world.instructor.get(f"/exams/{world.exam_id}/incidents").json()["data"] == []


# ----- retention and deletion -----------------------------------------------


def _finished_exam_with_data(world: World) -> str:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    student.save(question, HELLO)
    student.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
    student.submit({question: HELLO})
    world.instructor.post(f"/exams/{world.exam_id}/end", {})
    return student.session_id


def _counts() -> dict[str, int]:
    with session_factory()() as db:
        return {
            "events": db.query(SecurityEvent).count(),
            "incidents": db.query(SecurityIncident).count(),
            "submissions": db.query(Submission).count(),
            "revisions": db.query(CodeRevision).count(),
        }


def test_incident_data_and_submission_data_have_separate_retention(world: World) -> None:
    _finished_exam_with_data(world)
    world.instructor.put(f"/exams/{world.exam_id}/policy", {"incident_retention_days": 30, "submission_retention_days": 365})
    assert _counts()["events"] >= 1 and _counts()["submissions"] == 1

    def age_exam(days: int) -> None:
        with session_factory()() as db:
            exam = db.get(Examination, uuid.UUID(world.exam_id))
            exam.actual_end_at = utcnow() - timedelta(days=days)
            db.commit()

    age_exam(10)
    assert world.admin.post("/admin/retention/run").json()["data"]["examinations"] == []
    age_exam(45)  # past the incident period, inside the submission period
    report = world.admin.post("/admin/retention/run").json()["data"]["examinations"]
    assert "incident_data" in report[0] and "submission_data" not in report[0]
    after = _counts()
    assert (after["events"], after["incidents"], after["submissions"]) == (0, 0, 1)
    age_exam(400)
    world.admin.post("/admin/retention/run")
    assert _counts() == {"events": 0, "incidents": 0, "submissions": 0, "revisions": 0}
    with session_factory()() as db:
        assert db.query(AuditLog).filter(AuditLog.action == "retention.purge").count() == 2


def test_administrative_deletion_needs_confirmation_and_a_finished_examination(world: World) -> None:
    student = world.active_student()
    student.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
    body = {"exam_id": world.exam_id, "scope": "incident_data", "reason": "Student data-erasure request 2026-114", "confirm": "DELETE"}
    assert world.instructor.post("/admin/data-deletion", body).status_code == 403
    assert world.admin.post("/admin/data-deletion", body).json()["error"]["code"] == "EXAM_NOT_FINISHED"
    world.instructor.post(f"/exams/{world.exam_id}/end", {})
    assert world.admin.post("/admin/data-deletion", {**body, "confirm": "yes"}).json()["error"]["code"] == "CONFIRMATION_REQUIRED"
    done = world.admin.post("/admin/data-deletion", {**body, "user_id": student.id})
    assert done.status_code == 200 and done.json()["data"]["incident_data"]["security_events"] >= 1
    assert _counts()["events"] == 0 and _counts()["submissions"] == 1
    logged = world.admin.get("/audit-logs", params={"action": "data.deletion"}).json()["data"]
    assert logged[0]["details"]["reason"] == "Student data-erasure request 2026-114"


def test_audit_log_redacts_secrets(world: World) -> None:
    from app.security.deps import Principal
    from app.services import audit

    with session_factory()() as db:
        entry = audit.record(
            db, None, "test.redaction",
            details={"password": "hunter2", "nested": {"refresh_token": "abc", "kept": 1}, "items": [{"credential": "x"}]},
        )
        assert entry.details == {"password": "[redacted]", "nested": {"refresh_token": "[redacted]", "kept": 1},
                                 "items": [{"credential": "[redacted]"}]}
    del Principal


# ----- configuration --------------------------------------------------------


def test_production_refuses_unsafe_configuration() -> None:
    from app.core.config import DEV_SECRET, DEV_WORKER_TOKEN

    # The database is named explicitly: when the suite itself runs on PostgreSQL
    # the environment supplies a PostgreSQL URL, and the SQLite refusal would
    # then (correctly) not be reported.
    unsafe = Settings(
        env="production", _env_file=None, secret_key=DEV_SECRET, worker_token=DEV_WORKER_TOKEN,
        database_url="sqlite:///./unsafe.sqlite3",
    )
    problems = "\n".join(unsafe.production_problems())
    for expected in ("SECRET_KEY", "WORKER_TOKEN", "PostgreSQL", "https", "REDIS_URL", "SERVE_INTERNAL_API"):
        assert expected in problems
    with pytest.raises(RuntimeError, match="Unsafe production configuration"):
        unsafe.assert_production_safe()

    safe = Settings(
        env="production", _env_file=None,
        secret_key="k" * 48, worker_token="w" * 48,
        database_url="postgresql+psycopg://securec:x@db/securec", redis_url="redis://redis:6379/0",
        public_base_url="https://exam.college.edu", admin_web_url="https://exam.college.edu",
        allowed_origins="https://exam.college.edu,app://securec", serve_internal_api=False,
    )
    assert safe.production_problems() == []
    safe.assert_production_safe()
    assert Settings(env="production", _env_file=None, demo_mode=True).production_problems().count("SECUREC_DEMO_MODE must be off") == 1


def test_development_defaults_do_not_trip_the_production_check() -> None:
    Settings(env="development", _env_file=None).assert_production_safe()
