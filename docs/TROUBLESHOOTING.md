# Troubleshooting

Symptom, likely cause, and what to do, grouped by where the problem shows. Messages in quotation
marks are the exact text the software produces.

> Only the Windows student client (Windows 11) and a development server on SQLite were run while
> this build was made. PostgreSQL, Redis, the `isolate` sandbox, the container images, nginx, and
> the macOS and Linux clients were written but **not executed**. Entries about those parts are
> what the code is designed to do, not observed behaviour. See `docs/TESTING_REPORT.md` and
> `docs/KNOWN_LIMITATIONS.md`.

## Contents

1. [Student application](#1-student-application)
2. [Staff portal](#2-staff-portal)
3. [Server](#3-server)
4. [Execution worker](#4-execution-worker)
5. [Installation and development](#5-installation-and-development)
6. [Error codes](#6-error-codes)
7. [What to collect before asking for help](#7-what-to-collect-before-asking-for-help)

---

## 1. Student application

### Starting and connecting

| Symptom | Likely cause | What to do |
|---|---|---|
| Starting the application again only brings the existing window forward | By design: only one instance may run on a machine. | Use the window that is already open. If none is visible, end leftover `SecureC Exam` processes (Task Manager) and start again. |
| "This operating system is not supported. Ask about the supervised laboratory option." | The platform is not Windows, macOS or Linux, or could not be identified. | Use the laboratory option. |
| "The address must start with https://" or "The examination server must use https." | A plain `http://` address was entered. Plain HTTP is accepted only for the local machine, or when the institution's installer explicitly allows it for an isolated LAN. | Enter the `https://` address. |
| "That address is not a SecureC Exam server." | The address answers, but not as this service. | Check for a typing error; ask for the exact address. |
| "The server could not be reached. Check the address and your network connection." | No route to the server, a captive portal, DNS, or the server is down. | Join the examination network; open the address in a browser to test; tell IT. |
| "The server address is set by your institution and cannot be changed." | The installer ships a fixed address. | Nothing to do; it is intentional. |
| A blank window, or the page says "Not found" | The application files are incomplete or damaged. | Reinstall from the institution's installer. |

### Signing in and joining

| Symptom | Likely cause | What to do |
|---|---|---|
| "Incorrect identifier or examination credential" | Wrong roll number or email, mistyped credential, the examination is not published yet, or the credential was replaced by a newer one. | Check the slip. Ask the invigilator to confirm the roster entry or issue a new credential. |
| "This examination credential has already been used on another device. Ask an invigilator to issue a new one." | A credential is bound to the first installation that uses it. Reinstalling the application or deleting its data folder also counts as a new installation. | An invigilator issues a new credential. |
| Sign-in keeps failing with a "too many" message for one student | More than 10 attempts in a minute for that account. | Wait a minute. |
| Many students at once get a "too many" message at sign-in | The separate limit per client address (600 a minute by default) was reached; a whole class behind one address (campus NAT, a laboratory gateway) shares it. | Wait a minute. If your class can exceed it, raise `SECUREC_LOGIN_RATE_PER_ADDRESS_PER_MINUTE`. |
| "Sign-in timed out. Try again." or "Sign-in was not completed." | The institutional sign-in in the browser was not finished, or the browser could not return to the application. | Try again; finish the sign-in in the browser tab that opens. If a firewall blocks local connections on 127.0.0.1, use an examination credential. |
| "Could not open the browser for sign-in." | No default browser, or it could not be started. | Set a default browser, or use an examination credential. |
| "Your institutional email address is not verified" / "Sign in with your institutional account" / an "account not registered" message | The identity provider's answer was not acceptable, or the account is not on any roster. | Use the institutional account; ask staff to check the roster. |
| "This application is for students. Staff use the web portal." | A staff account signed in to the student application. | Use the portal. |
| "That access code is not valid for any examination you are registered for." | Mistyped code, or the student is not on that examination's roster. | Check the code; check the roster. |
| "This examination is not open for entry." | The examination is still a draft, or was cancelled. | The instructor publishes it. |
| "This access code has expired. Ask an invigilator." | The code's expiry has passed. Students who already have a session can still return. | The instructor regenerates the code. |
| "SecureC Exam X or later is required. You have Y." | The client is older than the examination requires. | Install the current version. |
| "Your examination is open on another device or window. Close it there first, or ask an invigilator." | Another installation sent a heartbeat for this session within the last 30 seconds (default). | Close it there and wait 30 seconds, or the invigilator approves a recovery. |

### System checks

| Symptom | Likely cause | What to do |
|---|---|---|
| The checks never start | The server did not answer. | Press **Run checks again**; check the network. |
| Clock: Action needed | The clock is more than two minutes from the server's. | Set date and time to automatic; run again. |
| Virtual machine: Action needed | The system identifies itself as virtual hardware (VirtualBox, VMware, Hyper-V guest, and so on). | Run on the laptop itself. "Hardware virtualisation is in use" on a physical machine (WSL2, Windows security features) is normal and not a finding. |
| Remote access: Action needed | A Remote Desktop session, or a listed remote-access program is running. | Sign in at the machine itself; close the program; run again. |
| Remote access or Prohibited applications: Could not be verified, mentioning a "background service" | A product is installed whose service always runs (TeamViewer, VNC server, Chrome Remote Desktop host). That alone is not a violation. | No action by the student. The invigilator notes it. |
| Prohibited applications: Action needed | Zoom, Teams, Discord, OBS, or another listed application is running, possibly in the system tray. | Quit it completely (tray icon, then Quit); run again. |
| Displays: Action needed | More displays than permitted. | Unplug the extra display, or the instructor records a documented exception (an invigilator cannot record one; they ask the instructor). |
| Local recovery storage: Action needed | The application's data folder cannot be written. | Free disk space; check the user profile is writable; check that security software is not blocking the folder. |
| Local recovery storage passes but says copies are "stored unencrypted" | The operating system's credential storage is not available (typically Linux without a keyring). | Allowed, but tell the student the local copy is readable by other programs on that account. |
| Foreground application check: Could not be verified | The helper that identifies the focused application could not start (Windows PowerShell blocked), or Wayland, which does not allow it. | No action. Focus changes are then reported as "unknown" for a person to review. |
| Screen-capture protection: not supported | Windows older than version 2004, or Linux. | No action; it is advisory by default. |
| Compiler service: Could not be verified | No worker with a passed self-test has reported in the last 30 seconds. In production only a worker reporting the `isolate` sandbox counts. | Students can enter and write. IT checks the workers. |
| Examination window passes, but full screen never appears later | The check establishes only that a display is available. Full-screen mode is applied and confirmed when the examination starts. | See "Active, not full screen" below. |
| Local recovery storage: a copy of an old examination is still on the laptop | A copy is deleted when the server confirms the submission. One left by a session that ended another way is kept for a possible recovery. | It is removed automatically when the application is started after it has been untouched for 30 days. Deleting the application's data folder removes it at once. |
| Paste protection: Action needed, "A test paste was not blocked. Restart the application." | The self-test paste was not cancelled. | Restart the application. If it persists, do not use that installation; report it. |
| **Continue** stays disabled | A mandatory check shows Action needed. | Fix it, or the instructor records a documented exception, then **Run checks again**. |
| "Run the system checks before entering" when pressing Enter waiting room | The passed result is older than 15 minutes. | Run the checks again. |

### During the examination

| Symptom | Likely cause | What to do |
|---|---|---|
| The window will not close | By design during the examination. Closing opens the **Leave the examination?** dialog. | Use **Final submit**, or **Emergency exit** if the student must stop. |
| "The examination window lost focus" | The window is not in front (a notification, a dialog, Alt+Tab). | Press **Continue the examination**. |
| It keeps losing focus without the student doing anything | A background program is taking focus (updaters, chat notifications, on-screen keyboards). | Close the program. The reports are classified as system dialogs or brief losses, not confirmed switches; note it on the incident. |
| "Pasting from outside the examination is not allowed. The paste was blocked." | Something copied outside the application was pasted. | Expected. Copy and paste inside the examination works. |
| Copy and paste inside the examination does not work either | The instructor turned the internal clipboard off, or another program replaced the clipboard between copy and paste. | Copy again immediately before pasting. |
| Connection shows Reconnecting, then Offline; "Connection lost" | Network loss. | Reconnect. Work is saved locally and sent when the connection returns. Compiling is unavailable meanwhile. |
| Autosave shows **Not saved** | The server rejected the latest save. The tooltip shows the reason, for example `SOURCE_TOO_LARGE` (the answer is larger than the limit, 100 KB by default). | Reduce the file; tell an invigilator. |
| Autosave shows **Held** | The session is suspended, waiting for authorisation, or over. The server keeps such saves aside and does not use them. | An invigilator resolves the session state. |
| "Your session is suspended" | Policy enforcement or an invigilator suspended it. | The invigilator reviews and resumes. |
| "Waiting for an invigilator" | Emergency exit, a restart during the examination, or a change of device. | The invigilator approves the recovery. |
| "This examination is open elsewhere" | The session is bound to another installation. | Close the other one; the invigilator approves a recovery. |
| "Your sign-in has ended. Sign in again to continue; your saved work is kept." | The sign-in could not be renewed (long outage, or the account was signed out). | Sign in and join again with the same access code. |
| Compile or Run: "The compile service is not available right now. Your code has been saved." | No worker is available. | IT checks the workers. Students keep writing. |
| "The compile service is busy. Your code has been saved; try again shortly." | The queue is full. | Retry in a few seconds; add workers if it persists. |
| "You are compiling too often. Wait a moment and try again." | Per-student limit (12 per minute by default). | Wait. |
| "The compile service did not answer in time. Your code is saved; try again." | The job did not finish within 90 seconds. | Retry; IT checks worker load. |
| "No questions are assigned to you" | The assignment produced nothing for this student (question mode, set or group mismatch). | Tell the instructor at once; the clock is running. |
| "Not submitted yet: the server could not be reached. Retrying." | Network loss during the final submission. | Keep the application open and reconnect. It retries by itself and is submitted only on "Submission received". |
| Time ran out while offline | The server finalised the work it held at the deadline. | Later local work was kept on the laptop; staff can add it through an authorised recovery. |
| The screen stays full-screen after a problem | Should not happen: the window is released when the page fails, stops responding, or the application exits. | End the application from the operating system (Ctrl+Alt+Del on Windows, Force Quit on macOS). Nothing persists. Report it as a defect. |
| Examination mode shows "Active, not full screen" | After asking for full-screen mode the application checked the window for about two seconds and could not confirm it ("The window could not be confirmed as full-screen."). Another full-screen program, a window manager, or a remote or virtual display can cause this. | The detectors still run. The invigilator looks at the screen. Close other full-screen programs; if it persists, note it on the session. This check has not yet been verified on a real screen. |
| **Session records** says "Nothing has been recorded against your session." | No incident has been opened for the session. | Nothing to do. |
| **Session records**: "The records could not be loaded." or "Your objection could not be recorded. Tell the invigilator." | The server could not be reached, or refused (more than 10 objections in an hour for one session). | Try again when connected, or tell the invigilator, who can record the statement on the incident. |
| **Record objection** stays disabled | The statement is shorter than 5 characters (the maximum is 2000). | Write more. It cannot be edited afterwards; "Add another objection" adds a further statement. |
| A recorded objection did not lift a suspension | An objection is stored with the incident for the reviewer. It does not undo an enforcement action. | Only staff can resume or reinstate a session. |

---

## 2. Staff portal

| Symptom | Likely cause | What to do |
|---|---|---|
| Signed out unexpectedly after duplicating a browser tab | Refresh tokens are single-use. A duplicated tab copies the same token; when both tabs use it, the server treats it as reuse and ends that sign-in ("This session was ended for safety. Please sign in again."). | Sign in again. Open a new tab and navigate to the portal instead of duplicating one. |
| "Incorrect email or password" for an account you just created | Wrong password, or the account is inactive, or it is a demonstration account on a server where demonstration mode is off. | Reset the password as an administrator. |
| Sent to a change-password page after signing in | The account was created with an initial password that must be changed. | Choose a new password. |
| An invigilator sees fewer students, alerts or counters than the instructor | They are assigned to one group and see only that group, including its counters. Students in no group are not theirs to see. | Intended. Assign them without a group to see everyone. |
| "This student is outside your assigned group" / "You are assigned to a different group" (`OUTSIDE_ASSIGNED_GROUP`) | An action on a student of another group, including re-issuing an examination credential. | Ask a colleague assigned to that group, or the instructor. |
| A tab or button is missing | The role does not include that capability. Teaching assistants see submissions and marking, not monitoring or incidents. Extensions need the instructor. | Intended. |
| The monitor shows a "reconnecting" state or stops updating | The WebSocket dropped (proxy timeout, network). | It reconnects by itself and reloads the table. If it never connects, check that the reverse proxy forwards WebSocket upgrades to `/api/v1/ws/`. |
| Students who have not joined are missing from the live snapshot | The live channel carries sessions; the full roster view comes from the table request. | Reload the tab. |
| "Add at least one question before publishing" (`NO_QUESTIONS`) | Publishing an examination with no questions. | Add a question. |
| "Only a draft examination can be published", "Only a published examination can be started", "Only a running examination can be paused", "Only a paused examination can be resumed" (`INVALID_EXAM_STATE`) | The lifecycle step does not apply to the current status. | Reload; someone else may have changed it. |
| "Only a running examination can be ended. Cancel it instead." | **End** on an examination that was never started. | Use **Cancel** with a reason. |
| Roster upload rejected: "The file is not valid text. Save it as UTF-8 CSV.", "The file is not a valid XLSX workbook.", "Upload a .csv or .xlsx file.", "The file contains no rows.", "Fix the reported problems and upload the file again." | The file type, encoding or content is wrong. Nothing is imported unless every row is valid. | Fix the rows listed in the preview and upload again. |
| "An account with this email already exists" (`EMAIL_IN_USE`) | Creating a user whose email is taken. | Edit the existing account. |
| "This question carries N marks" (`MARKS_EXCEED_MAXIMUM`) | Marks awarded exceed the question's marks. | Enter a lower value. |
| Saving marks cleared the notes (older builds) | Fixed: sending marks without notes now leaves the notes unchanged; an explicitly empty note clears them. | Update the server. |
| Hidden-test results missing on a new submission | Evaluation jobs run at low priority after submission. | Wait; check that workers are available. |
| An export downloads nothing or fails with `PAYLOAD_TOO_LARGE` on upload | Upload larger than the configured limit. | Split the file or raise the limit deliberately. |
| `RATE_LIMITED` (HTTP 429) | Too many requests from this account or address in a minute. | Wait for the time in the `Retry-After` header. |

---

## 3. Server

| Symptom | Likely cause | What to do |
|---|---|---|
| The server refuses to start in production and lists reasons | `production_problems()` found unsafe configuration: a default or short `SECUREC_SECRET_KEY` or `SECUREC_WORKER_TOKEN`; a SQLite database; `SECUREC_DEMO_MODE` on; `SECUREC_PUBLIC_BASE_URL` not https; a wildcard or http origin; no `SECUREC_REDIS_URL`; `SECUREC_SERVE_INTERNAL_API` on; `SECUREC_AUTO_CREATE_SCHEMA` on. | Fix each line. Run `python -m app.cli check-config` to see them without starting. This refusal is deliberate; do not work around it. |
| `GET /api/v1/health/ready` returns **503** with a normal `{"data": {...}}` body, not an error envelope | Intended. The body says which check failed (`checks`) and lists `workers`. Load balancers read the status code; people read the body. | Look at `data.checks` and `data.workers`. |
| `/health` is fine but `/health/ready` is not | The database or the cache (Redis) is unreachable. A missing worker does **not** make the server "not ready": saving and submitting work without workers, so the answer stays 200 and the body shows `execution_workers: none-connected`. | Fix the dependency named in the body. While the database is down, other requests are answered `503 DATABASE_UNAVAILABLE` with `Retry-After`; clients keep the student's work and try again. |
| On Windows, the log shows `WinError` messages (for example connection reset) when a WebSocket closes | Noise from the event loop when a client disconnects abruptly. Harmless. | Ignore in development. Production runs on Linux. |
| Tables are missing | Migrations were not applied. In production the schema is never created automatically. | `python -m app.cli migrate`. |
| "database is locked" or slow sign-ins with many simultaneous users in development | SQLite allows one writer at a time. It is for development and tests only. | Use PostgreSQL for anything beyond a small trial (`scripts/setup/dev-postgres.ps1`). |
| Browser requests fail with a CORS error | The portal's origin is not in `SECUREC_ALLOWED_ORIGINS`. | Add the exact origin (scheme, host, port). No wildcard in production. |
| The portal works but live updates do not | The proxy does not forward WebSocket upgrades, or more than one API process runs without Redis (messages reach only the process that produced them). | Fix the proxy; set `SECUREC_REDIS_URL`. |
| Rate limits behave inconsistently between requests | Several API processes without Redis each keep their own counters. | Set `SECUREC_REDIS_URL`. |
| The log says "rate limiter cannot reach Redis (...); counting per process until it returns" | Redis is unreachable. Requests are not failed for that reason: the limiter counts per API process until Redis is back, so limits are looser across processes meanwhile. | Restore Redis. Live updates across several API processes are also affected until then. |
| Retention periods changed in the portal's Settings, but an examination's data was not deleted | The examination's own policy value is used first, then the institution setting, then the server default (365 days for submissions, 180 for monitoring data). Periods count from the end of the examination, and only ended or cancelled examinations are purged. | Check the examination's policy. An administrator can apply retention at once with `POST /api/v1/admin/retention/run`. Audit-log entries are never deleted. |
| Demonstration accounts cannot sign in | Demonstration accounts are blocked unless `SECUREC_DEMO_MODE` is on, and that is refused in production. | Intended. Create real accounts with `python -m app.cli create-admin`. |
| Sessions are not finalised at the deadline | The background scheduler is not running in any API process (`SECUREC_RUN_SCHEDULER` is on by default and may have been turned off everywhere). | Make sure at least one API process runs with it on; see `docs/DEPLOYMENT.md`. |
| An `UPDATE` or `DELETE` on `audit_logs` fails with "rows are append-only" | The append-only guard (application level on every database; a trigger on PostgreSQL). | Intended. Audit entries are not edited. |
| Every response is `INTERNAL_ERROR` | An unhandled exception. | Find the `request_id` from the response in the JSON log. |

---

## 4. Execution worker

| Symptom | Likely cause | What to do |
|---|---|---|
| The worker exits at start with `configuration: ...` lines | `unknown sandbox`; "the dev-unsafe sandbox provides no isolation and cannot run in production"; "the dev-unsafe sandbox requires SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1"; a default or short `SECUREC_WORKER_TOKEN`; `SECUREC_INTERNAL_API_URL` not https in production; `SECUREC_WORKER_CONCURRENCY` outside 1 to 64. | Fix the setting named. |
| `cannot start the sandbox: ...` | `isolate` is not installed at `SECUREC_ISOLATE_PATH`, lacks its privileges, or control groups (cgroup v2) are not available to it. | Install and configure `isolate` on a dedicated Linux VM as described in `docs/DEPLOYMENT.md`. Do not switch to the development runner. |
| `self-test probe <name> FAILED` and `self-test: FAILED` | The sandbox did not contain one of the probes (network, file system, memory, processes, environment), or a functional probe failed. | The worker reports itself unavailable and claims no jobs. Fix the sandbox. **Never** bypass the self-test. |
| The worker runs but the server says no worker is available | The heartbeat is not arriving (`heartbeat failed`), the token differs from the server's, or the self-test did not pass. | Check `SECUREC_INTERNAL_API_URL`, the token, and the self-test line in the log. |
| `claim failed: ... (retrying in N s)` | The internal API is unreachable or refused the token. | Check the private listener (`app.internal_main`) and network rules. The worker retries with backoff. |
| The claim is refused with `WORKER_NOT_ACCEPTED`, "No jobs for this worker: ..." | The server's own check: "this worker reported a failed self-test"; in production also "this worker has not reported its sandbox and self-test" or "sandbox '...' is not accepted in production; only 'isolate' is". | Run the worker with `SECUREC_SANDBOX=isolate` and a passing self-test. Do not point a development worker at a production server. |
| The first compile after starting the development runner takes tens of seconds | With `zig cc` as the development compiler, the first compile fills its cache. | Wait once; later compiles are fast. Not relevant to production (GCC). |
| Compiler warnings are counted oddly with the development runner | `zig cc` is Clang-based; flags are adapted, but diagnostics differ from GCC. | Use GCC on the real worker; results there are authoritative. |
| Jobs stay queued | No worker is claiming, or all slots are busy. | Check worker count and `SECUREC_WORKER_CONCURRENCY`. |
| A job is reported failed after a worker died | The job's lease expired and it was returned to the queue; after repeated failures it is marked failed. | The student runs it again. Investigate the worker. |
| Programs fail with "Time limit exceeded" on a loaded worker | Too many slots for the CPU cores. | Lower concurrency or add workers. |

The development runner (`SECUREC_SANDBOX=dev-unsafe`) executes programs directly on the host with
no isolation. It exists for development on a machine without `isolate`. It must never run student
code from a real examination.

---

## 5. Installation and development

| Symptom | Likely cause | What to do |
|---|---|---|
| `Electron failed to install correctly` or the Electron binary is missing after `npm install` | npm 12 did not run Electron's post-install script. | `node node_modules/electron/install.js` |
| `npm run test:e2e` hangs at the end or the next run cannot start | The application refuses to close while in examination mode, and surviving child processes hold the single-instance lock. | End leftover Electron processes (`taskkill /F /T /IM electron.exe` on Windows) and delete the `securec-e2e-*` folders in the temporary directory. |
| The end-to-end tests do not take over the screen | By design: with `SECUREC_E2E=1` the window is hidden and examination mode is a dry run. | The real full-screen window and capture protection must be checked by hand. |
| Vitest reports `environmentMatchGlobs` is unknown | Removed in Vitest 5. | Put `// @vitest-environment jsdom` at the top of the test file. |
| Type errors after updating TypeScript | The repository uses TypeScript 7 (native compiler). | Use the versions in `package-lock.json`. |
| A long command piped to `Select-Object -Last N` in PowerShell seems to hang | The pipeline buffers until the command ends. | Write the output to a file, then `Get-Content -Tail`. |
| Alembic autogenerate produces `astext_type=Text()` and the migration fails with `NameError` | A known autogenerate quirk for JSON variants. | Change it to `sa.Text()`. |
| `ruff` reports import-order errors in `tests/` at the repository root | The backend's ruff configuration applies to `services/backend`. | Run ruff from `services/backend`. |
| Backend tests are skipped with "requires SECUREC_TEST_DATABASE_URL pointing at PostgreSQL" | The PostgreSQL migration test runs only when that variable is set. | Set it to run that test. |
| "The sample-data directory was not found. Set SECUREC_SAMPLE_DATA_DIR." | The demonstration data is looked for relative to the source tree, which does not exist in a container. | Set `SECUREC_SAMPLE_DATA_DIR` to the folder that holds `practice_exam.json`. |
| `python -m app.cli seed-demo` answers "Demonstration data is available only with SECUREC_DEMO_MODE=1 outside production." | Demonstration data and accounts are refused in production and whenever demonstration mode is off. | Use it in development only, with `SECUREC_DEMO_MODE=1`. |

---

## 6. Error codes

Every error response from the API has this shape:

```json
{"error": {"code": "MACHINE_CODE", "message": "...", "details": {}, "request_id": "..."}}
```

Quote the `request_id` when reporting a problem; it identifies the request in the server log.

| Code | HTTP | Seen by | Meaning |
|---|---|---|---|
| `INVALID_CREDENTIALS` | 401 | everyone | Wrong sign-in details. |
| `ACCOUNT_DISABLED` | 401 | everyone | The account is not active. |
| `TOKEN_INVALID`, `UNAUTHENTICATED` | 401 | everyone | The sign-in has expired; sign in again. |
| `REFRESH_INVALID` | 401 | everyone | The session expired. |
| `REFRESH_REUSED` | 401 | everyone | A single-use refresh token was used twice; that sign-in was ended. |
| `CREDENTIAL_ALREADY_USED` | 403 | students | The examination credential is bound to another installation. |
| `STUDENT_ONLY`, `FORBIDDEN` | 403 | everyone | The role does not allow this. |
| `OUTSIDE_ASSIGNED_GROUP` | 403 | staff | The student belongs to another group. |
| `ACCESS_CODE_INVALID`, `ACCESS_CODE_EXPIRED`, `EXAM_NOT_OPEN` | 403 | students | Joining was refused. |
| `CLIENT_VERSION_REJECTED` | 426 | students | The application is too old. |
| `SESSION_ACTIVE_ELSEWHERE` | 409 | students | The session is live on another installation. |
| `PREFLIGHT_REQUIRED`, `POLICY_NOT_ACKNOWLEDGED`, `ENTRY_NOT_ALLOWED`, `PREFLIGHT_NOT_EXPECTED`, `ACK_NOT_EXPECTED` | 409 | students | A step was attempted out of order. Restart the application and join again. |
| `PAPER_NOT_AVAILABLE` | 403 | students | Questions are available only while the examination is in progress. |
| `NOT_EDITABLE`, `EXAM_PAUSED` | 409 | students | The session or the examination is not active. |
| `JOB_IN_PROGRESS` | 409 | students | A compile or run is already under way. |
| `EXECUTION_UNAVAILABLE`, `EXECUTION_BUSY` | 503 | students | No worker, or the queue is full. The code was saved first. |
| `STDIN_TOO_LARGE` | 413 | students | The standard input exceeds the limit. |
| `SOURCE_TOO_LARGE`, `CHECKSUM_MISMATCH`, `QUESTION_NOT_ASSIGNED`, `REVISION_CONFLICT`, `SESSION_NOT_STARTED`, `QUARANTINE_FULL` | in a save acknowledgement | students | A save was not accepted, with the reason. `REVISION_CONFLICT` is resolved automatically by renumbering. |
| `NOT_SUBMITTABLE`, `SESSION_ENDED`, `FINAL_SOURCE_REJECTED`, `IDEMPOTENCY_KEY_MISMATCH` | 409 / 422 / 403 | students | The final submission was not accepted as sent. Ask an invigilator. |
| `QUESTION_SUBMIT_DISABLED` | 409 | students | Per-question submit is turned off. |
| `INVALID_EXAM_STATE`, `NO_QUESTIONS` | 409 | staff | A lifecycle step does not apply. |
| `ROSTER_UNREADABLE`, `ROSTER_TYPE_UNSUPPORTED`, `ROSTER_EMPTY`, `ROSTER_INVALID`, `ROSTER_COLUMNS_MISSING`, `ROSTER_TOO_LARGE` | 4xx | staff | The roster file was rejected. |
| `DATABASE_UNAVAILABLE` | 503 | anyone | The server could not reach its database, or waited too long for it. Temporary: the request can be sent again (`Retry-After`). |
| `MARKS_EXCEED_MAXIMUM` | 400 | staff | Marks above the question's maximum. |
| `NO_SUBMISSION`, `REVISION_NOT_FOUND` | 409 / 422 | staff | A technical recovery could not be built. |
| `WORKER_UNAUTHENTICATED`, `WORKER_NOT_ACCEPTED` | 401 / 403 | execution workers | The worker token is wrong, or the server will not give this worker jobs (failed self-test; in production, not the `isolate` sandbox). |
| `OIDC_DISABLED`, `OIDC_STATE_INVALID`, `OIDC_EXCHANGE_FAILED`, `ID_TOKEN_INVALID`, `EMAIL_UNVERIFIED`, `DOMAIN_NOT_ALLOWED`, `ACCOUNT_NOT_REGISTERED`, `ACCOUNT_MISMATCH`, `HANDOFF_INVALID` | 403 / 404 | everyone | Institutional sign-in failed at the named step. |
| `RATE_LIMITED` | 429 | everyone | Too many requests; see `Retry-After`. |
| `VALIDATION_ERROR` | 422 | everyone | The request was malformed; `details` lists the fields. |
| `PAYLOAD_TOO_LARGE` | 413 | everyone | The request body exceeds the limit. |
| `NOT_FOUND` | 404 | everyone | No such object, or not yours to see. |
| `INTERNAL_ERROR` | 500 | everyone | A defect. Report the `request_id`. |

---

## 7. What to collect before asking for help

- The exact message on screen and, for an API error, the `request_id`.
- The time (with time zone), the examination, and the student's **session code** (shown in the
  waiting room, on the examination screen and on the receipt).
- The application version (shown on the entry screens) and the operating system version.
- For server problems: the JSON log lines around that time and the output of
  `GET /api/v1/health/ready`.
- For worker problems: the worker's start-up log, including its `self-test:` line.

Do not send a student's code, credentials or personal details through public channels when
reporting a problem.
