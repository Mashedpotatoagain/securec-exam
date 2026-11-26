# Changelog

All notable changes to SecureC Exam. Dates are in UTC.

## 0.1.0 (2026-11-26): first functional release

Not ready for a graded examination. See `KNOWN_LIMITATIONS.md`.

### Added

**Server**
- Accounts, five roles, courses; sign-in by password (staff), one-time
  examination credential (students) and institutional single sign-on (OpenID
  Connect with PKCE). Rotating refresh tokens with reuse detection.
- Examinations with policy presets (monitor, standard, strict), per-category
  responses, mandatory preflight checks, groups, roster import from CSV,
  question modes (common, sets, per group, random pool, individual), sample and
  hidden test cases.
- Session state machine with fifteen states, server-held deadlines, extensions,
  pause and resume, late admission, emergency exit and staff-approved recovery.
- Autosave with checksummed, numbered revisions; idempotent final submission
  with receipts; quarantine of work arriving after finalisation; technical
  recovery submissions.
- Compile and run queue served to pull-based workers over a private API.
- Security events, incidents, reviews and student objections; policy engine
  that never finalises automatically on an unconfirmed signal.
- Live monitoring over WebSockets, per-group scoping, announcements, messages,
  assistance requests.
- Submissions table, evaluation marks and notes, exports (archive, CSV,
  spreadsheet, incidents), advisory similarity analysis.
- Audit log, retention job with separate periods for monitoring and submission
  data, institution settings.
- Command line: migrate, create-admin, check-config, export-openapi, seed-demo,
  reset-demo.

**Execution worker**
- Fixed-argument GCC invocation (C99, C11, C17), result classification, limits.
- `isolate` sandbox runner with a start-up self-test that gates job intake
  (written, not yet run on Linux).
- Development runner without isolation, for development only.

**Student desktop client (Windows, macOS, Linux)**
- Sandboxed Electron application with a private scheme, request allow-list and
  validated IPC.
- Entry flow: server, sign-in, access code, preflight checks, privacy notice,
  waiting room.
- Examination screen: Monaco editor for C, compile, run with custom input,
  sample tests, question navigation, countdown from server time.
- Examination mode: full-screen always-on-top window, capture exclusion where
  supported, focus-loss classification, display and power events, prohibited
  application check; released unconditionally on submission, exit, crash or
  quit.
- Paste, drop and middle-click protection with an in-memory clipboard for text
  copied inside the editor.
- Encrypted local recovery copy; offline buffering; crash recovery.
- "Session records": the student reads incidents recorded against their session
  and can record an objection.
- Windows installer configuration (NSIS); macOS (DMG) and Linux (AppImage, DEB)
  configurations.

**Admin portal**
- Examination set-up, questions and test cases, roster, policy, staff.
- Live monitor with alerts and session actions; incident review.
- Extensions and waivers; submissions, code view, evaluation, exports;
  similarity; audit.
- Administration: users, courses, settings, system status, audit log, retention.

**Project**
- Practice examination with five questions and reference solutions;
  demonstration data.
- Automated tests for every component, two end-to-end suites, a mutation check
  for security tests, a load-test script.
- Docker, Compose, nginx, backup and continuous-integration files (written, not
  run).
- Documentation set in `docs/`.

### Fixed before release

Defects found by the project's own review, load test and documentation pass,
all with regression tests unless noted. Details in `SECURITY_REVIEW.md`.

- Staff limited to one group could see counters, alerts, lists and
  announcements of other groups, answer their assistance requests, and re-issue
  credentials for their students.
- A production server would hand jobs to a worker without the isolating sandbox.
- Credential hashing ran inside open database transactions, stalling a class
  signing in together.
- Authentication kept a database transaction open while a request waited for a
  worker thread; with more simultaneous requests than worker threads the server
  stalled until time-outs fired.
- A final submission was refused when delayed heartbeats had caused the server
  to mark the session as temporarily disconnected.
- The per-address sign-in limit would have locked out a class behind one
  address.
- A Redis outage failed every authenticated request.
- The administrator's retention settings were ignored, and the monitoring purge
  left messages, assistance requests, waivers and counters behind.
- An examination that had not started could be ended; saving marks erased
  notes; similarity regions paired unrelated lines.
- The client promised an objection mechanism it did not have, claimed kiosk mode
  without checking, read a hardware serial number it did not need, and could
  keep a local copy of answers indefinitely.
- Institution settings (support contact, contest procedure, privacy notice) were
  never shown to students.
- The development database failed with "database is locked" under load instead
  of queueing.

### Known issues

See `docs/KNOWN_LIMITATIONS.md`.
