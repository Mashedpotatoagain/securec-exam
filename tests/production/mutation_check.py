"""Do the PostgreSQL concurrency tests have teeth?

Each entry removes one concurrency fix from the backend, runs the test that is
supposed to notice, and restores the file. A fix whose removal goes unnoticed
is reported as MISSED. This is the PostgreSQL counterpart of
``tests/security/mutation_check.py``: these defects cannot occur on SQLite, so
the ordinary mutation check cannot cover them.

    $env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url)
    .venv\\Scripts\\python.exe tests/production/mutation_check.py

Source files are edited in place for the duration of one test each and are
always restored, byte for byte.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "services" / "backend"
TESTS = "tests/production/test_concurrency.py"

# (what is removed, file, text to find, replacement, test that must then fail)
MUTATIONS: list[tuple[str, str, str, str, str]] = [
    (
        "a locked row is read again after the wait (populate_existing)",
        "app/db.py",
        "return statement.with_for_update(key_share=True, skip_locked=skip_locked).execution_options(populate_existing=True)",
        "return statement.with_for_update(key_share=True, skip_locked=skip_locked)",
        "test_a_finalisation_that_waited_behind_another_does_not_finalise_again",
    ),
    (
        "row locks do not block inserts that refer to the row (FOR NO KEY UPDATE)",
        "app/db.py",
        "return statement.with_for_update(key_share=True, skip_locked=skip_locked)",
        "return statement.with_for_update(skip_locked=skip_locked)",
        "test_submission_racing_staff_finalisation_and_the_end_of_the_examination",
    ),
    (
        "a student's joins queue on the registration row",
        "app/services/sessions.py",
        "    db.scalar(locked(select(ExaminationCandidate.id).where(ExaminationCandidate.id == candidate.id)))\n",
        "",
        "test_simultaneous_first_joins_create_exactly_one_session",
    ),
    (
        "a compile takes the session lock, like a save",
        "app/api/v1/sessions.py",
        "    session = sessions.lock_owned_session(db, body.session_id, principal.id)\n    exam = sessions.get_exam(db, session.exam_id)\n    return jobs.create_interactive_job(",
        "    session = sessions.get_owned_session(db, body.session_id, principal.id)\n    exam = sessions.get_exam(db, session.exam_id)\n    return jobs.create_interactive_job(",
        "test_saving_and_running_the_same_revision_at_once",
    ),
]


def main() -> int:
    if not os.environ.get("SECUREC_TEST_DATABASE_URL", "").startswith("postgresql"):
        print("SECUREC_TEST_DATABASE_URL must name a PostgreSQL test database.")
        return 2
    missed: list[str] = []
    for name, relative, old, new, test in MUTATIONS:
        path = BACKEND / relative
        raw = path.read_bytes()
        original = raw.decode("utf-8")
        if "\r\n" in original:
            old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
        if old not in original:
            print(f"STALE  {name}: the text was not found in {relative}; update this script")
            missed.append(name)
            continue
        try:
            path.write_bytes(original.replace(old, new, 1).encode("utf-8"))
            run = subprocess.run(
                [sys.executable, "-m", "pytest", TESTS, "--rootdir", "tests/production", "-p", "no:cacheprovider", "-q", "-x",
                 "--tb=no", "-k", test],
                cwd=REPO, capture_output=True, text=True,
            )
        finally:
            path.write_bytes(raw)
        caught = run.returncode != 0
        tail = run.stdout.strip().splitlines()[-1] if run.stdout.strip() else ""
        print(f"{'CAUGHT' if caught else 'MISSED'} {name}   [{tail}]", flush=True)
        if not caught:
            missed.append(name)
    print(f"\n{len(MUTATIONS) - len(missed)}/{len(MUTATIONS)} mutations caught")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
