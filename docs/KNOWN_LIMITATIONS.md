# Known Limitations

Everything known to be unverified, incomplete, unsupported or impossible in this
release (0.1.0), in one place. If something is not listed here and not listed as
tested in `docs/TESTING_REPORT.md`, assume it is unverified.

The list is ordered by how much it should worry someone planning a real
examination.

## Contents

1. [Blocking: must be resolved before a graded examination](#1-blocking-must-be-resolved-before-a-graded-examination)
2. [Not verified on the target platforms](#2-not-verified-on-the-target-platforms)
3. [Limits of the approach](#3-limits-of-the-approach-these-will-not-go-away)
4. [Functional gaps](#4-functional-gaps)
5. [Performance](#5-performance)
6. [Operations](#6-operations)
7. [Smaller known issues](#7-smaller-known-issues)

## 1. Blocking: must be resolved before a graded examination

**1.1 The execution sandbox has never run.**
The `isolate` runner (`services/execution-worker/worker/sandbox/isolate.py`) and
its break-out self-test were written without a Linux host to run them on. All
compile and run testing used the development runner, which executes programs
directly on the host with no isolation. Until `python -m worker.selftest` passes
on the real worker virtual machine, do not run code from students who are not
trusted. Expect to fix defects in the `isolate` integration when it first runs;
it is untested code that calls an external tool with many options.

**1.2 The production data path has never run.**
PostgreSQL and Redis were not available. Verified only on SQLite and an
in-process Redis stand-in. Specifically unverified:

- the migration on PostgreSQL (JSONB, the partial unique index, the append-only
  triggers written in PL/pgSQL);
- row locking under real concurrency (`SELECT … FOR UPDATE` on sessions,
  `FOR UPDATE SKIP LOCKED` on the job queue). SQLite serialises all writers, so
  the tests show the logic is right when serialised, not that the locking is
  sufficient when it is not;
- more than one API process (live updates and rate limits shared through Redis).

A local PostgreSQL was downloaded during development but not started, because
the step that unpacks and runs it was blocked pending the project owner's
approval. `scripts/setup/dev-postgres.ps1` does it; then
`SECUREC_TEST_DATABASE_URL` enables the PostgreSQL migration test.

**1.3 No deployment artefact has been built or run.**
The Dockerfiles, both Compose files, the nginx configuration, the backup and
restore scripts and the GitHub workflows were written and never executed. Image
tags and system package names in them are unverified. Treat them as a careful
first draft.

**1.4 No supervised pilot has taken place.**
The system has been exercised by automated tests and simulated clients only. No
group of real students has used it, in a room, with invigilators. Run a practice
examination with real people and real laptops before any graded use.

**1.5 The real examination mode has not been observed.**
End-to-end tests run the client with a hidden window and examination mode as a
dry run, so as not to take over the developer's screen. The real full-screen
kiosk, always-on-top behaviour, capture exclusion and their release have not
been exercised by a test or checked by a person. Likewise paste protection has
been tested with synthetic paste events, not with a real copy in another
application. The checklist is in `docs/PLATFORM_COMPATIBILITY.md`.

**1.6 Installers are unsigned and have not been installed.**
The Windows installer (NSIS, x64) builds, and the packaged application starts
and shows its window when run from the unpacked build folder. The installer
itself has not been run: installing, upgrading and uninstalling on a clean
machine are untested. The macOS and Linux packages have never been built. Nothing
is code-signed or notarised, so Windows SmartScreen and macOS Gatekeeper will
warn or refuse, and the build has no application icon.

## 2. Not verified on the target platforms

- **macOS client:** Blocked by external requirements: on 2026-11-26 the project
  owner postponed macOS testing and development until a Mac is available. Never
  run. Adapter and kiosk behaviour unverified.
- **Linux client (X11 and Wayland):** never run.
- **Windows 10:** never run (Windows 11 only).
- **Virtual-machine detection:** never run inside a virtual machine, on any
  platform. The parsers are unit-tested against recorded identity strings.
- **Remote-session detection:** never run inside a remote session.
- **The report made on entering examination mode** (a listed tool that is
  already running, or a display over the limit, that the checks of the same
  launch had not reported; added on 2026-11-26, and corrected on 2026-12-01 so
  that the page is listening when the report is made at the first entry):
  unit-tested in two halves, what the client's main process sends and that the
  page passes it on to the server. The two have not been run together, and no
  listed tool was ever running in an end-to-end run; manual test W-05 in
  `docs/MANUAL_PLATFORM_TESTS.md` is the first time they are. The
  virtual-machine and remote-session checks are not part of this report: they
  run before the examination and never again.
- **Institutional sign-on:** tested against a fake identity provider written for
  the tests. Never against Keycloak, Microsoft Entra ID, Google Workspace or any
  real provider. Claim names and group mapping may need adjusting.
- **Browsers:** the portal was tested in headless Chromium only.
- **Accessibility:** the portal has automated checks on its real pages in both
  colour schemes (labels and names, heading order, landmarks, table captions and
  header scope, WCAG AA contrast, keyboard reachability and visible focus). They
  are the project's own checks, not a recognised audit tool, and nobody has
  tested with a screen reader. The student client has had **no** accessibility
  testing beyond its dialogs' focus handling. Assistive tools taking focus are
  classified as such and never as a violation, in unit tests only.

## 3. Limits of the approach (these will not go away)

These follow from running without administrator rights on a laptop the student
owns, and from the privacy constraints. They are design boundaries.

- **Switching applications is detected, not prevented** (Windows, Linux). The
  operating system's task switcher, system keys and notifications keep working.
- **A quick switch may be recorded only at low confidence.** A confirmed switch
  needs another application in front plus evidence of intent (the task switcher
  or a switching key was seen) or five seconds of dwell. Alt+Tab away and back
  inside that window, without the switcher being observed, is a low-confidence
  focus loss. This is the price of not punishing notifications and dialogs.
- **On Wayland the foreground application cannot be identified at all**, so no
  focus loss there can ever be confirmed.
- **Screen capture cannot be blocked** on Linux, and only partly on macOS.
- **Process checks are by name.** A renamed remote-access tool is not found.
  A tool that is installed but idle is reported as unverifiable, not as a
  violation.
- **A second device is invisible** to the software. So are notes, a neighbour,
  and a virtual machine *host* watching the guest from outside.
- **A modified client can lie.** It can report clean checks and suppress events.
  It cannot obtain hidden tests, other students' work, more time or a second
  submission, because the server never sends or grants those on the client's
  word.
- **Typed-in code is not detectable.** The insertion and similarity signals are
  advisory.
- **Similarity analysis is token-based** (winnowing over normalised tokens). It
  is defeated by restructuring, and it flags honest solutions to small problems
  that have one natural answer. It supports a human reviewer and nothing more.

## 4. Functional gaps

- **No automatic update** of the desktop client. A new version is distributed
  as a new installer; the server can refuse clients below a minimum version.
- **No offline examination.** The client tolerates interruptions and keeps work
  locally, but starting, compiling, running and submitting need the server.
- **C only**, one source file per question, standard input and output. No
  multi-file projects, headers, makefiles, file input or graphics.
- **No automatic marking scheme beyond pass counts.** Each submission file shows
  how many test cases passed; marks are entered by an evaluator. There is no
  weighting of test cases or partial-credit formula.
- **No question bank across examinations.** Questions belong to one
  examination. A paper file can be loaded into an examination that has not
  started with `python -m app.cli import-questions` (on the server, not in
  the portal); there is no export of an examination's questions and no screen
  for either.
- **No email or other notification.** Credentials are shown once to the
  instructor for printing or distribution by their own means.
- **No in-application chat.** Students raise a request for assistance; staff
  answer once and can send messages. It is not a conversation.
- **One language.** The interface is in English only.
- **Roster import** takes CSV or XLSX with a fixed set of column names, up to
  2,000 students per file. There is no synchronisation with a student
  information system.
- **Accommodations** are limited to extra time per student and per-check
  preflight waivers.
- **A window that fails to go full-screen is shown, not reported.** After asking
  for kiosk mode the client checks that the window entered it and shows "Active,
  not full screen" if it did not. It does not send this to the server; the
  invigilator in the room is expected to see a windowed application.
- **Per-student data deletion has no portal screen.** It is available through
  the administrator API only. Running the retention job has a screen.
- **Extension reasons and announcements to a group or to everyone** are not
  covered by either retention period, and the audit log is never purged. An
  institution with a deletion obligation for those must handle it at the
  database level. See `docs/PRIVACY_POLICY_TEMPLATE.md`.

## 5. Performance

See `docs/PERFORMANCE_REPORT.md` for measurements and method.

- Load was measured on one Windows laptop, with the simulated clients on the
  same machine as the server, **one server process, SQLite and simulated
  execution workers**. It is evidence about the application code, not about a
  deployment.
- **Measured capacity of that configuration: 300 simultaneous students.** At 400
  and 500 it saturated: nothing was lost and no errors occurred, but saves took
  seconds and some requests more than 40 seconds.
- **The 500-student target is not met by one process, and the production
  configuration (PostgreSQL, Redis, several API processes, real workers) has
  never been measured.** Scaling by adding API processes is the design; it has
  not been exercised.
- Real compile throughput is unmeasured. It depends on the number of worker
  slots and on GCC inside the sandbox, neither of which has run.
- Under overload, delayed heartbeats make healthy students appear as
  "connection warning" or "temporarily disconnected". These are advisory and
  clear by themselves, but they are misleading on the monitoring screen.
- There is no priority between requests inside the API: under saturation a
  final submission waits in line with heartbeats (up to 23 seconds in the
  500-student run). It is not lost.
- Only 60 seconds of steady activity were measured per level. Behaviour over
  hours (memory, database growth) is unknown.
- The server keeps every accepted revision. The report gives an upper-bound
  estimate of about 1 MB per student per hour.

## 6. Operations

- **Backup and restore scripts are untested.** Do a restore drill before relying
  on them.
- **No high availability.** One database, one scheduler process. A server
  restart during an examination interrupts clients for its duration; sessions,
  deadlines and saved work are in the database and clients resynchronise, which
  is covered by tests at the application level but not as an operational drill.
- **Metrics** are limited to health endpoints and structured logs. The
  application exposes no metrics endpoint; the optional Prometheus profile only
  probes the health endpoints and scrapes database and Redis exporters, and no
  alert rules are provided.
- **Python dependencies are pinned at the top level only.** There is no lock
  file for transitive dependencies.
- **Secrets** are supplied through environment variables. There is no
  integration with a secrets manager.
- **Rotating the signing secret** signs every user out. There is no key
  rollover.
- **Continuous integration** workflows exist but have never run.
- **The Git repository is local only.** It has no remote and has not been
  published. Keep any remote private: the repository must never hold
  examination submissions or student data.
- **No licence has been chosen.** See `LICENSE`.

## 7. Smaller known issues

- Duplicating a staff browser tab copies its single-use refresh token; whichever
  tab refreshes second is signed out. Intended as the response to token reuse,
  inconvenient in practice.
- On Windows, the development server prints a harmless connection-reset error
  when a WebSocket client disconnects abruptly.
- The live monitoring snapshot contains only students who have joined; the
  portal loads the complete table separately (documented in the API notes).
- `zig cc` (development) words diagnostics differently from GCC (production),
  so sample compiler messages seen in development are not exactly what students
  will see.
- The first compile after starting the development worker takes tens of seconds
  while the compiler builds its cache.
- The demonstration data uses one fixed staff password and predictable student
  credentials. Demonstration mode is refused in production configuration and
  demonstration accounts cannot sign in outside it; never enable it on a
  reachable server.
- Rate limits are per server process when Redis is not configured, and also
  while Redis is unreachable (the limiter falls back so that requests are not
  refused).
- With SQLite (development) every transaction waits its turn in one queue, so a
  development server is slower under load than production will be, and two
  development server processes sharing one database file fall back to SQLite's
  own retry behaviour.
- The audit log has no built-in export or search beyond filtering by action and
  examination.
