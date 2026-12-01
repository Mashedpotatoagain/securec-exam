# Testing Report

Release 0.1.0. Results of the automated tests, what was checked by hand, and,
just as important, what was **not** tested.

Every number here comes from one run of `scripts/testing/run-all-tests.ps1` on
the development machine on 2026-11-26, on the final code. Nothing is copied
from an earlier run or estimated.

## Contents

1. [Summary](#1-summary)
2. [Environment](#2-environment)
3. [Results](#3-results)
4. [What each suite covers](#4-what-each-suite-covers)
5. [Do the security tests have teeth?](#5-do-the-security-tests-have-teeth)
6. [Packaging](#6-packaging)
7. [Dependency audit](#7-dependency-audit)
8. [Not tested](#8-not-tested)
9. [Defects found by testing](#9-defects-found-by-testing)
10. [How to reproduce](#10-how-to-reproduce)

## 1. Summary

| Suite | Tests | Result |
| --- | ---: | --- |
| Server (`services/backend`) | 223 | 222 passed, 1 skipped (needs PostgreSQL) |
| Execution worker (`services/execution-worker`) | 67 | 67 passed |
| Server and worker together (`tests/integration`) | 17 | 17 passed |
| Shared validation (`packages/shared-validation`) | 14 | 14 passed |
| Student client, unit (`apps/student-desktop`) | 137 | 137 passed |
| Admin portal, unit (`apps/admin-web`) | 268 | 268 passed |
| Student client, end-to-end (Electron on Windows 11) | 2 scenarios | 2 passed |
| Admin portal, end-to-end (headless Chromium) | 14 | 14 passed |
| Mutation check of security tests | 12 guards | 12 caught |
| **Total** | **742 tests, 12 mutations** | **741 passed, 1 skipped, 0 failed** |

Static checks: `ruff` on the server and the worker, and the TypeScript compiler
on both clients and the shared packages, report no errors.

**What this result means.** The application logic behaves as specified on one
Windows 11 machine, with SQLite as the database, an in-process stand-in for
Redis, and a worker that compiles with `zig cc` and runs programs **without
isolation**.

**What it does not mean.** It is not evidence about the execution sandbox,
PostgreSQL, Redis, the container deployment, macOS, Linux, the real full-screen
examination mode, or behaviour with real students. Those were not tested;
section 8 lists them.

## 2. Environment

| Item | Value |
| --- | --- |
| Machine | One laptop: 12 cores (20 logical), 16.8 GB memory |
| Operating system | Windows 11 Pro, build 26200, x64 |
| Python | 3.13.5 |
| Node.js / npm | 24.18 / 12.0 |
| Database | SQLite (temporary file per run) |
| Redis | none; `fakeredis` in the tests that exercise the Redis code |
| C compiler | `zig cc` (Clang front end), installed with `pip install ziglang` |
| Sandbox | development runner, **no isolation** |
| Browser | Chromium (Playwright), headless |
| Electron | 45.5 |

Not available: Docker or any container runtime, a Linux kernel (no WSL
distribution), GCC, `isolate`, PostgreSQL, Redis, a Mac, a Linux desktop, a
virtual machine, a second computer, a real identity provider.

## 3. Results

### 3.1 Server: 222 passed, 1 skipped

| File | Tests | Subject |
| --- | ---: | --- |
| `test_auth.py` | 18 | Passwords, tokens, refresh rotation and reuse, credential binding, rate limit |
| `test_oidc.py` | 12 | Single sign-on against a fake provider |
| `test_security.py` | 25 | Access control, hidden data, replay, input limits, headers |
| `test_group_scope.py` | 13 | Staff limited to one group; lifecycle; evaluation; similarity regions |
| `test_policy.py` | 26 | Policy decisions, enforcement, reinstatement, emergency exit |
| `test_deadline.py` | 13 | Deadlines, extensions, pause, the deadline sweep and its races |
| `test_monitoring.py` | 15 | Heartbeats, connection status, live channel |
| `test_jobs.py` | 25 | Compile queue, quotas, back-pressure, worker failure, worker acceptance |
| `test_roster_and_exports.py` | 17 | Roster import (CSV, XLSX), question modes, exports |
| `test_preflight_and_misc.py` | 18 | Preflight evaluation and waivers, similarity analysis, retention and deletion, audit redaction, production configuration checks |
| `test_exam_flow.py` | 4 | A whole examination through the API |
| `test_cli_and_demo.py` | 9 | Command line, demonstration data and its guard |
| `test_redis_paths.py` | 6 | Rate limiter and live-update fan-out against an in-memory Redis |
| `test_load_findings.py` | 9 | Regression tests for defects the load test exposed, including 300 simultaneous requests against 40 worker threads |
| `test_review_findings.py` | 11 | Regression tests for defects the documentation pass exposed; the development database's transaction queue |
| `test_migrations.py` | 2 | Migration matches the models (SQLite: passed). **PostgreSQL: skipped** |

The skipped test applies the migration to PostgreSQL and checks the
database-level append-only triggers. It runs when `SECUREC_TEST_DATABASE_URL`
names a PostgreSQL database. None was available.

### 3.2 Execution worker: 67 passed

| File | Tests | Subject |
| --- | ---: | --- |
| `test_units.py` | 46 | Compile command, diagnostics parsing, `isolate` metadata parsing and result classification, configuration checks, the self-test logic with a fake sandbox, the job loop |
| `test_compile_and_run.py` | 21 | Real compiles and runs through the **development runner**: success, compile errors, warnings, runtime errors, time limit, output limit, standard input |

`test_units.py` exercises the code that builds `isolate` commands and reads its
metadata files, using recorded examples. **`isolate` itself was never executed.**

### 3.3 Server and worker together: 17 passed

The real server application and the real worker loop, joined in process. Six
tests of the compile pipeline, and eleven on the practice examination: its
question bank covers the required topics, each of the five reference solutions
passes every sample and hidden test case, and each question's starter code
compiles without already solving the question.

### 3.4 Clients, unit

- **Shared validation: 14 passed.** Server address rules, version comparison,
  IPC argument schemas.
- **Student client: 137 passed** in 5 files: focus classification (including an
  exhaustive property test), platform parsers and the prohibited-application
  catalogue, the paste guard (jsdom), main-process logic (recovery store,
  request allow-list, IPC sender checks, preflight, sign-in hand-off, kiosk
  confirmation), and client logic (autosave, clock, event queue, API client,
  socket).
- **Admin portal: 268 passed** in 16 files: API client and token handling,
  monitor state reduction, capability gating, tables and CSV, components.

### 3.5 Student client, end-to-end: 2 scenarios passed (1.9 minutes)

The real application, driven by Playwright, against a real server process and a
real worker process (development runner), on Windows 11.

1. **"a student sits the examination from sign-in to a server-confirmed
   receipt"**: sign-in with a credential; access code; preflight with the real
   Windows probes; privacy notice; waiting room, with no questions before the
   start; start; the page has no access to Node.js; `window.open`, a request to
   another host and navigation away are refused; typing; autosave reaching the
   server; compile; run with standard input; sample tests; an outside paste is
   blocked, the student is warned, and the server records its length and not its
   content; a dropped file is refused; focus loss locks editing and is reported
   and classified; **the student opens Session records and records an objection,
   which the reviewer then sees on the incident**; final submission and receipt;
   the hidden tests are then evaluated on the server; nothing more is reported
   after finalisation.
2. **"work survives a network outage and a crash; re-entry and emergency exit
   need authorisation"**: an outage is shown as offline and unsaved work is not
   claimed as saved; after reconnection the work reaches the server; the
   application is killed and restarted; the session waits for an invigilator;
   after approval the work is intact and the deadline is unchanged; emergency
   exit releases the application and again needs approval; submission.

Two deliberate limits of this suite:

- **Examination mode runs as a dry run with a hidden window**, so that the test
  does not take over the developer's screen. The real full-screen kiosk,
  always-on-top behaviour and capture exclusion are not exercised.
- **The system clipboard is not used.** The paste is a synthetic event carrying
  its own data, so the developer's clipboard is neither read nor overwritten.

For this run the instructor account made the checks that depend on the
developer's machine (virtual machine, remote access, prohibited applications,
displays) advisory, so that the test does not fail because of what happens to be
running on it. Their logic is covered by unit tests.

### 3.6 Admin portal, end-to-end: 14 passed (1.2 minutes)

Headless Chromium against a real server with demonstration data. Eleven
functional tests (examination review and live monitor; role restrictions for a
teaching assistant and an invigilator; live alerts and session actions; incident
review; submissions, marks, downloads and exports; reinstatement and recovery
submission; extensions, waivers, policy and audit; creating an examination from
nothing; administration; forced password change) and three accessibility tests
that check every page in the light and dark schemes for labels, heading order,
landmarks, table structure, contrast, keyboard reachability and visible focus.

The accessibility checks are the project's own. They are not a recognised audit
tool and do not replace testing with a screen reader.

## 4. What each suite covers

Mapped to the minimum acceptance scenarios in `PROGRESS.md`, which gives the
status of all 24. In short: 19 are covered by the tests above; 3 are covered
except for the real full-screen mode and the real clipboard; 2 are not covered
(sandbox isolation, and a supervised pilot).

## 5. Do the security tests have teeth?

`tests/security/mutation_check.py` removes one guard from the server source,
runs the test that is supposed to protect it, expects a failure, and restores
the file. Result: **12 of 12 caught.**

| Guard removed | Test that failed, as it should |
| --- | --- |
| Hidden test cases filtered from the student's paper | `test_hidden_test_cases_never_reach_a_student` |
| A session is visible only to its owner | `test_one_student_cannot_reach_another_students_session` |
| Automatic finalisation requires a confirmed condition | `test_strict_policy_suspends_ambiguous_focus_loss_instead_of_finalizing` |
| Revisions sent after finalisation are quarantined | `test_end_to_end_examination` |
| A second running copy is refused while the first is alive | `test_second_instance_is_refused_while_the_first_is_alive` |
| Questions are withheld until the session has started | `test_end_to_end_examination` |
| Export paths are sanitised | `test_export_paths_cannot_escape_the_archive` |
| The worker API requires the worker token | `test_internal_worker_api_requires_the_worker_token` |
| Group-limited staff receive only their group's messages | `test_group_limited_socket_gets_group_counters_and_no_ungrouped_alerts` |
| A final submission cannot be repeated with another key | `test_submission_replay_returns_the_same_receipt` |
| Authentication releases the database before the endpoint runs | `test_authentication_releases_the_database_before_the_endpoint_runs` |
| Production gives jobs only to an isolating worker that passed its self-test | `test_production_gives_jobs_only_to_an_isolating_worker_that_passed` |

Twelve guards is a sample, not coverage. There is no mutation testing of the
clients or the worker.

## 6. Packaging

| Target | Result |
| --- | --- |
| Windows installer (NSIS, x64) | **Built** with electron-builder 26.18: `apps/student-desktop/release/SecureC-Exam-Setup-0.1.0-x64.exe`, 117.3 MB. Electron fuses applied. **Unsigned**, default Electron icon |
| Packaged application start | The unpacked build (`release/win-unpacked/SecureC Exam.exe`) was started: it stayed running, opened a window titled "SecureC Exam", and stored its data under `%APPDATA%\SecureC Exam`. It was then closed and that folder removed. Nothing beyond the first screen was exercised |
| Running the installer | **Not done.** Installing changes the machine persistently and was left for the project owner. Install, upgrade and uninstall are untested |
| macOS (DMG) | **Not built.** Needs a Mac |
| Linux (AppImage, DEB) | **Not built.** Needs a Linux host |
| Code signing, notarisation | Not configured |

Test hooks (hidden window, dry-run examination mode, simulated outage, alternate
data folder) are ignored by packaged builds; this was checked by reading
`electron/main.ts`, where each is conditional on the build not being packaged.

## 7. Dependency audit

Run on 2026-11-26. Details in `SECURITY_REVIEW.md`.

- `pip-audit` on both Python requirement files: no known vulnerabilities.
- `npm audit --omit=dev` (what ships): none.
- `npm audit` (including build tools): 6 of moderate severity, all in
  `electron-builder` and its dependency `minimatch`.

## 8. Not tested

This list is the most important part of the report.

**Never executed**

- The `isolate` sandbox, its limits, and its break-out self-test.
- GCC. All compiles used `zig cc`.
- PostgreSQL: the migration there, JSONB, the partial index, the append-only
  triggers, and row locking under real concurrency.
- A real Redis server; more than one API process.
- Every Dockerfile, both Compose files, nginx, the backup and restore scripts,
  the Prometheus configuration, and both GitHub workflows.
- The macOS and Linux platform adapters, and the application on those systems.
- Windows 10.
- The installer.

**Executed only in a reduced form**

- Examination mode on Windows: dry run. No test and no person has seen the real
  full-screen window, capture exclusion, or their release.
- Paste protection: synthetic events. Not a copy from another application.
- Virtual-machine and remote-session detection: only on a physical machine in a
  local session, where the correct answer is "no". The positive case rests on
  unit tests of the parsers.
- Screen lock, sleep and display changes: classification logic only.
- Single sign-on: a fake provider written for the tests.
- Deadlines: simulated time.
- Load: see `docs/PERFORMANCE_REPORT.md`; SQLite, simulated workers, one machine.

**Not done at all**

- Any test with real students, a real room, or real invigilators.
- Testing with a screen reader or other assistive technology.
- Browsers other than Chromium.
- A long run (hours) of the server or the client; memory growth is unmeasured.
- A restore from backup.
- An independent security review or penetration test.
- Fuzzing.

## 9. Defects found by testing

The tests were not written only to pass. Notable defects they exposed, all fixed
with a regression test:

| Found by | Defect |
| --- | --- |
| Load test | Password and credential hashing inside open database transactions: at 100 simultaneous students, sign-in took up to 10 s; at 200 the examination could not be started |
| Load test | The development database failed with "database is locked" under a burst of sign-ins instead of queueing |
| Load test | **Authentication left a database transaction open while the request waited for a worker thread.** With more simultaneous requests than worker threads (40), every thread ended up waiting for a connection held by a request that was itself waiting for a thread. At 500 students nothing moved until time-outs fired and no submission was confirmed. This would have happened on PostgreSQL too |
| Load test | A final submission was refused (`409`) when the server had marked the session as temporarily disconnected because its heartbeats were delayed by load |
| Portal end-to-end work | Staff limited to a group received other groups' counters and alerts; several lists were not narrowed to the group |
| Client end-to-end work | The application's own request filter blocked its own pages; the preflight screen could appear without the checks having started |
| Documentation pass (reading the code to describe it) | Retention settings ignored; monitoring data left after retention; no way to record the objection the notice promised; a production server would feed a non-isolated worker; a Redis outage would stop all saving; a class behind one address could not sign in |

`SECURITY_REVIEW.md` lists the security-relevant ones with severity.

## 10. How to reproduce

```powershell
pwsh scripts/setup/setup-dev.ps1
pwsh scripts/testing/run-all-tests.ps1
```

`run-all-tests.ps1` runs every suite in this report in sequence and prints a
summary. Individual commands are in `docs/DEVELOPMENT_SETUP.md` and `CONTRIBUTING.md`.

To run the server tests on PostgreSQL, including the test skipped above:

```powershell
$env:SECUREC_TEST_DATABASE_URL = 'postgresql+psycopg://user:password@127.0.0.1:5432/securec_test'
```

The database it names is emptied before every test; use a database created for
this purpose only.

To run the worker's isolation self-test on the real worker host (Linux):

```bash
python -m worker.selftest
```
