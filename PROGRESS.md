# Progress and Acceptance Status

Release 0.1.0. Last updated: 2026-11-26.

**The system is not examination-ready.** Of the 24 minimum acceptance scenarios
in the table below:

| Status | Count | Scenarios |
| --- | ---: | --- |
| Tested (automated tests passed on the development machine) | 17 | 1, 2, 3, 4, 6, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 22 |
| Done (a documentation deliverable, not a test) | 1 | 23 |
| Tested in part | 4 | 5, 7, 8, 21 |
| Not met | 2 | 20, 24 |

The two unmet scenarios are the execution sandbox, which has never run, and the
supervised pilot, which has not taken place. (An earlier version of this page
said "19 met, 3 in part"; that did not match the table and was wrong.)

Status words used here:

- **Tested**: implemented and exercised by an automated test that passed on the
  development machine (Windows 11, SQLite, development runner).
- **Tested in part**: as above, with the stated gap.
- **Written, not run**: implemented, never executed. The reason is given.
- **Not done**.

Evidence is named so it can be checked: a test file, an end-to-end scenario, or
a document. Counts and commands are in `docs/TESTING_REPORT.md`.

## 1. Minimum acceptance scenarios

| # | Scenario | Status | Evidence and gaps |
| --- | --- | --- | --- |
| 1 | An instructor creates an examination and imports a student roster | Tested | Server: `test_exam_flow.py`, `test_roster_and_exports.py` (CSV and XLSX). Portal end-to-end: "a new examination: details, questions, test cases, roster upload, credentials, lifecycle" |
| 2 | A student authenticates and joins an examination | Tested | Desktop end-to-end (examination credential, access code). Single sign-on is tested against a fake identity provider only, never a real one |
| 3 | The student completes the preflight workflow | Tested | Desktop end-to-end with the real Windows probes. For that run the checks that depend on the developer's machine were made advisory |
| 4 | The student receives the correct question set | Tested | Server: all five question modes in `test_roster_and_exports.py`. Desktop end-to-end: the practice paper |
| 5 | The student writes, compiles and executes C programs | Tested in part | Desktop end-to-end and `tests/integration` with a real worker. **The worker used the development runner (no isolation) and `zig cc`, not GCC in the sandbox** |
| 6 | Standard input works correctly | Tested | Desktop end-to-end (custom input); worker tests |
| 7 | External paste attempts are blocked and logged | Tested in part | Unit tests; desktop end-to-end with a paste event carrying its own data. **A paste from another real application through the system clipboard has not been tried** |
| 8 | Focus events are handled according to the configured policy | Tested in part | Server: `test_policy.py`. Desktop end-to-end: editing locks, the event is classified and the policy applied. **A real switch of application under real full-screen mode has not been tried** |
| 9 | Code is preserved before suspension or finalisation | Tested | `test_policy.py` (finalised with the latest saved code; emergency exit preserves work), `test_deadline.py`, client autosave unit tests |
| 10 | Invigilators receive real-time student status updates | Tested | Server: `test_monitoring.py`, `test_group_scope.py`. Portal end-to-end: "live monitoring: students join, alerts and assistance arrive, staff act on a session" |
| 11 | Confirmed policy violations trigger the appropriate enforcement action | Tested | `test_policy.py`; guarded by the mutation check |
| 12 | False-positive or ambiguous events can be reviewed | Tested | Server tests; portal end-to-end "incidents: filter, open, read the events and record a review"; the student's objection in the desktop end-to-end |
| 13 | Network disconnection does not destroy student code | Tested | Desktop end-to-end "work survives a network outage and a crash"; client unit tests |
| 14 | Application restart does not reset examination time | Tested | Desktop end-to-end (deadline identical after crash recovery); `test_deadline.py` |
| 15 | Duplicate examination sessions are rejected | Tested | `test_security.py`; database constraint; mutation check |
| 16 | Final submission produces a server-confirmed receipt | Tested | Desktop end-to-end; `test_exam_flow.py` |
| 17 | The deadline automatically finalises eligible sessions | Tested | `test_deadline.py`, including a race against a manual submission. Simulated time, not a real-time wait |
| 18 | Staff can view and download all authorised submissions | Tested | Server tests; portal end-to-end "submissions: table, code view, marks, downloads and exports" |
| 19 | Bulk CSV, XLSX and ZIP exports function correctly | Tested | `test_exam_flow.py`, `test_roster_and_exports.py`; portal end-to-end downloads |
| 20 | Student programs cannot access the execution host or other students' information | **Not met** | The `isolate` sandbox and its break-out self-test are **written, not run**: no Linux host was available. Nothing here is evidence of isolation |
| 21 | Examination restrictions are released after completion | Tested in part | Desktop end-to-end asserts the released state after submission and emergency exit, with examination mode as a dry run. **Release of the real full-screen window has not been observed** |
| 22 | No monitoring continues after the authorised session | Tested | Desktop end-to-end: no further events reach the server after finalisation; observers are removed when examination mode ends |
| 23 | Platform-specific limitations are accurately documented | Done | `docs/SECURITY_CAPABILITY_MATRIX.md`, `docs/PLATFORM_COMPATIBILITY.md`, `docs/KNOWN_LIMITATIONS.md`. macOS and Linux statements describe the design; they are marked as not run |
| 24 | A supervised pilot examination has been successfully conducted | **Not met** | Not done. Needs real students, invigilators and a deployed server |

## 2. Deliverables

| # | Deliverable | Status | Where |
| --- | --- | --- | --- |
| 1 | Source-code repository | Generated. A local Git repository; the baseline is tagged `v0.1.0`. No remote: it has not been published anywhere | this folder |
| 2 | Student desktop application | Generated. Run on Windows 11 only | `apps/student-desktop` |
| 3 | Instructor and invigilator portal | Generated and tested | `apps/admin-web` |
| 4 | Backend examination server | Generated and tested on SQLite. PostgreSQL and Redis: written, not run | `services/backend` |
| 5 | Secure C execution service | Generated. **The sandbox is written, not run.** Tested only with the non-isolating development runner | `services/execution-worker` |
| 6 | Database schemas and migrations | Generated. The migration is applied and checked on SQLite; its PostgreSQL parts have not run | `services/backend/migrations`, `docs/DATABASE_SCHEMA.md` |
| 7 | Windows installer | **Built**, unsigned, without an icon; not installed. The packaged application starts | `apps/student-desktop/release/SecureC-Exam-Setup-0.1.0-x64.exe` (not kept in version control) |
| 8 | macOS installer | **Not generated.** Needs a Mac and an Apple developer identity. Configuration is written | `apps/student-desktop/electron-builder.yml` |
| 9 | Linux installer packages | **Not generated.** Needs a Linux build host. Configuration is written | same |
| 10 | Deployment configuration | Written, not run (no Docker on the development machine) | `docker-compose.yml`, `infrastructure/` |
| 11 | Administrative setup scripts | The server command line is tested. The PowerShell set-up scripts are written; the commands they contain were run individually, the scripts as a whole were not, except `run-all-tests.ps1` (see the testing report) | `services/backend/app/cli.py`, `scripts/` |
| 12 | Demonstration examination | Generated and tested (reference solutions pass every test case) | `sample-data/`, `python -m app.cli seed-demo` |
| 13 | Automated test suite | Generated; see the testing report for results | `services/*/tests`, `apps/*/tests`, `tests/` |
| 14 | Security review report | Generated. A self-review, not an independent one | `SECURITY_REVIEW.md` |
| 15 | Platform compatibility report | Generated | `docs/PLATFORM_COMPATIBILITY.md` |
| 16 | Load-testing report | Generated. Measured on SQLite with simulated workers; the production configuration was not measured | `docs/PERFORMANCE_REPORT.md` |
| 17 | Student user manual | Generated | `docs/STUDENT_GUIDE.md` |
| 18 | Instructor user manual | Generated | `docs/INSTRUCTOR_GUIDE.md` |
| 19 | Invigilator user manual | Generated | `docs/INVIGILATOR_GUIDE.md` |
| 20 | Examination-day operational checklist | Generated | `docs/EXAM_DAY_CHECKLIST.md` |
| 21 | Known limitations and unresolved external requirements | Generated | `KNOWN_LIMITATIONS.md`, `docs/KNOWN_LIMITATIONS.md` |

## 3. Phases

| Phase | Status |
| --- | --- |
| 0 Planning and threat modelling | Done |
| 1 Backend foundation | Tested on SQLite |
| 2 Student IDE | Tested on Windows 11 |
| 3 C execution service | Queue, worker and runner logic tested; **sandbox written, not run** |
| 4 Examination security | Logic tested; Windows behaviour tested end-to-end with the two limits noted above; macOS and Linux written, not run |
| 5 Invigilator dashboard | Tested |
| 6 Submission management | Tested |
| 7 Reliability and security hardening | Tested on SQLite; see `SECURITY_REVIEW.md` |
| 8 Packaging | Windows installer built; macOS and Linux not built; nothing signed |
| 9 Final testing and deployment | Tests and load test run on the development machine; deployment written, not run; pilot not done |

## 4. Unresolved external requirements

Things only the project owner or the institution can provide:

1. **A Linux host** (a virtual machine with cgroup v2) to run and verify the
   execution sandbox.
2. **PostgreSQL and Redis**, to run the production data path. A local
   PostgreSQL for development can be started with
   `scripts/setup/dev-postgres.ps1`; this was not done during development
   because it needed the owner's approval.
3. **A container host**, to build the images and bring up the deployment.
4. **Mac and Linux machines**, to build and check those clients.
5. **Code-signing identities**: a Windows code-signing certificate, and an Apple
   developer identity for signing and notarisation.
6. **The institution's identity provider** details, to configure and test single
   sign-on.
7. **A server address and TLS certificate**.
8. **A decision on a licence.** None has been chosen; `LICENSE` reserves all
   rights until the owner decides.
9. **A reviewed privacy notice** (`docs/PRIVACY_POLICY_TEMPLATE.md` is a
   template, not legal advice) and the institution's retention periods.
10. **An independent security review**, and **a supervised pilot**.
