"""Do the security tests fail when the guard they protect is removed?

For each entry this script removes one guard from the backend source, runs the
test that is supposed to protect it, and expects that test to FAIL. The source
file is restored afterwards, whatever happens.

    .venv/Scripts/python.exe tests/security/mutation_check.py      (Windows)
    .venv/bin/python tests/security/mutation_check.py              (elsewhere)

Exit status 0 means every mutation was caught. A "MISSED" line means a test
passed although its guard was gone: that test is not protecting anything.

Run it only on a clean working tree, and never while the tests are running in
another terminal: it edits source files in place for a few seconds each.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2] / "services" / "backend"

# (what the guard does, file, text to find, replacement, test that must then fail)
MUTATIONS = [
    (
        "hidden test cases are filtered out of the student's paper",
        "app/services/sessions.py",
        "                    if case.kind == TestCaseKind.SAMPLE.value\n",
        "",
        "tests/test_security.py::test_hidden_test_cases_never_reach_a_student",
    ),
    (
        "a session is visible only to its owner",
        "app/services/sessions.py",
        "    if session is None or session.user_id != user_id:\n        raise not_found(\"Session\")\n    return session\n\n\ndef lock_owned_session",
        "    if session is None:\n        raise not_found(\"Session\")\n    return session\n\n\ndef lock_owned_session",
        "tests/test_security.py::test_one_student_cannot_reach_another_students_session",
    ),
    (
        "automatic finalisation requires a confirmed condition",
        "app/services/policy.py",
        "        if confidence == Confidence.CONFIRMED:\n            return Decision(AF, AF)\n",
        "        if True:\n            return Decision(AF, AF)\n",
        "tests/test_policy.py::test_strict_policy_suspends_ambiguous_focus_loss_instead_of_finalizing",
    ),
    (
        "revisions sent after finalisation are quarantined",
        "app/services/revisions.py",
        "    quarantine = state in _QUARANTINE_STATES\n",
        "    quarantine = False\n    if state not in _ACCEPT_STATES:\n        state = SessionState.EXAM_ACTIVE\n",
        "tests/test_exam_flow.py::test_end_to_end_examination",
    ),
    (
        "a second application instance is refused while the first is alive",
        "app/services/sessions.py",
        "        if other_alive:\n",
        "        if False:\n",
        "tests/test_security.py::test_second_instance_is_refused_while_the_first_is_alive",
    ),
    (
        "questions are withheld until the session has started",
        "app/services/sessions.py",
        "    if S(session.state) not in STARTED_STATES:\n        raise forbidden(\"PAPER_NOT_AVAILABLE\"",
        "    if False:\n        raise forbidden(\"PAPER_NOT_AVAILABLE\"",
        "tests/test_exam_flow.py::test_end_to_end_examination",
    ),
    (
        "export paths are sanitised",
        "app/services/exports.py",
        "            group = \"Group_\" + safe_filename(submission.group_name, \"Ungrouped\")\n"
        "            student = safe_filename(submission.roll_number, str(submission.user_id))\n",
        "            group = \"Group_\" + submission.group_name\n            student = submission.roll_number\n",
        "tests/test_roster_and_exports.py::test_export_paths_cannot_escape_the_archive",
    ),
    (
        "the worker API requires the worker token",
        "app/api/internal.py",
        "    if scheme.lower() != \"bearer\" or not secrets.compare_digest(token.strip().encode(), expected.encode()):\n",
        "    if False:\n",
        "tests/test_security.py::test_internal_worker_api_requires_the_worker_token",
    ),
    (
        "group-limited staff receive only their group's messages",
        "app/services/realtime.py",
        "    if \"group_id\" in message and message[\"group_id\"] != subscriber.group_id:\n        return None\n",
        "",
        "tests/test_group_scope.py::test_group_limited_socket_gets_group_counters_and_no_ungrouped_alerts",
    ),
    (
        "a final submission cannot be repeated with another key",
        "app/services/submissions.py",
        "    if state in TERMINAL_STATES:\n        existing = current_submission(db, session.id)\n",
        "    if False:\n        existing = current_submission(db, session.id)\n",
        "tests/test_security.py::test_submission_replay_returns_the_same_receipt",
    ),
    (
        "authentication releases the database before the endpoint runs",
        "app/security/deps.py",
        "    db.commit()\n    settings = get_settings()\n",
        "    settings = get_settings()\n",
        "tests/test_load_findings.py::test_authentication_releases_the_database_before_the_endpoint_runs",
    ),
    (
        "production gives jobs only to an isolating worker that passed its self-test",
        "app/services/jobs.py",
        "        if record.sandbox != \"isolate\":\n",
        "        if False:\n",
        "tests/test_jobs.py::test_production_gives_jobs_only_to_an_isolating_worker_that_passed",
    ),
    # Found during the production-readiness cycle.
    (
        "live updates are received again after the connection to Redis is lost",
        "app/services/realtime.py",
        "                await asyncio.sleep(delay)\n                delay = min(delay * 2, RESUBSCRIBE_MAX_SECONDS)\n",
        "                return\n",
        "tests/test_redis_paths.py::test_the_listener_subscribes_again_after_the_connection_is_lost",
    ),
    (
        "a publish that cannot reach Redis is delivered to this process's own sockets",
        "app/services/realtime.py",
        "                self._unavailable_until = time.monotonic() + RETRY_AFTER_FAILURE_SECONDS\n",
        "                return\n",
        "tests/test_redis_paths.py::test_a_publish_that_cannot_reach_redis_is_delivered_here_and_redis_is_left_alone_for_a_while",
    ),
    (
        "work held while a session awaited recovery counts once the session accepts changes",
        "app/services/revisions.py",
        "            elif existing.quarantined and not quarantine:\n",
        "            elif False:\n",
        "tests/test_readiness_findings.py::test_work_recovered_while_awaiting_recovery_is_in_the_submission_once_recovery_is_authorised",
    ),
    (
        "a preflight pass does not carry over to another launch",
        "app/services/sessions.py",
        "    if relaunched and S(session.state) in PRE_EXAM_STATES:\n",
        "    if False:\n",
        "tests/test_readiness_findings.py::test_a_preflight_pass_does_not_carry_over_to_another_launch_before_the_start",
    ),
    (
        "a database failure is answered as temporary (503), not as a broken request",
        "app/core/errors.py",
        "DATABASE_UNAVAILABLE",
        "INTERNAL_ERROR_X",
        "tests/test_readiness_findings.py::test_a_database_failure_is_answered_as_temporary_not_as_a_broken_request",
    ),
    (
        "a renewed token presented again with another retry key is a copied token",
        "app/services/auth.py",
        "    if not hmac.compare_digest(key_hash, record.rotation_key_hash):\n        return None\n",
        "",
        "tests/test_auth.py::test_a_renewed_token_presented_again_is_still_a_copied_token_unless_it_is_that_repeat",
    ),
    (
        "a renewal is not a repeat once its replacement has been used",
        "app/services/auth.py",
        "    if replacement is None or replacement.revoked_at is not None:\n        return None\n",
        "    if replacement is None:\n        return None\n",
        "tests/test_auth.py::test_a_renewed_token_presented_again_is_still_a_copied_token_unless_it_is_that_repeat",
    ),
    (
        "a renewal pair that never arrived is withdrawn when the renewal is repeated",
        "app/services/auth.py",
        "        undelivered.revoked_at = now\n",
        "        pass\n",
        "tests/test_auth.py::test_a_renewal_whose_answer_was_lost_can_be_repeated_by_the_same_client",
    ),
]


def main() -> int:
    missed: list[str] = []
    for name, relative, old, new, test in MUTATIONS:
        path = BACKEND / relative
        # Bytes in, the same bytes back: reading and writing as text would
        # rewrite the file's line endings on Windows and leave it modified.
        raw = path.read_bytes()
        original = raw.decode("utf-8")
        if "\r\n" in original:
            old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
        if old not in original:
            print(f"STALE  {name}: the guard text was not found in {relative}; update this script")
            missed.append(name)
            continue
        try:
            path.write_bytes(original.replace(old, new, 1).encode("utf-8"))
            run = subprocess.run(
                [sys.executable, "-m", "pytest", test, "-x", "-q", "-p", "no:cacheprovider", "-W", "ignore::DeprecationWarning"],
                cwd=BACKEND, capture_output=True, text=True,
            )
        finally:
            path.write_bytes(raw)
        caught = run.returncode != 0
        print(f"{'CAUGHT' if caught else 'MISSED'} {name}")
        if not caught:
            missed.append(name)
    print(f"\n{len(MUTATIONS) - len(missed)}/{len(MUTATIONS)} mutations caught")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
