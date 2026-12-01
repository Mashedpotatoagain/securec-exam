# Manual platform tests

Physical-device validation of the SecureC Exam student client: what a person has to do at a real
machine, in what order, and what the code says should happen.

> **Status on 2026-12-01: nothing in this document has been run.** Every test below says
> "Not run". The expected behaviour was written by reading the code and the configured policy; it
> is a prediction to be checked, not a result. The application has never been installed, real
> examination mode has never been entered, and no macOS or Linux build exists.

Status words used in this document, and no others:

| Status | Meaning here |
| --- | --- |
| Not implemented | The code does not attempt it |
| Implemented but untested | Code exists; nothing has exercised it |
| Tested using mocks or simulation | An automated test exercised the logic with stand-ins (a fake window, a synthetic event, a dry run). It says nothing about what the operating system does |
| Tested in development | Ran on the development machine in an unpackaged build against a development server |
| Tested in production-like deployment | Ran against the production configuration (PostgreSQL, Redis, isolated worker, signed build). Nothing in this project has reached this status |
| Validated on physical hardware | A person observed the behaviour on a real machine with the real window, and recorded it here |
| Blocked by external requirements | Cannot be done without something that is not available (a Mac, a Linux host, a virtual machine, a second computer, a signing identity) |
| Failed / Passed | The result of a test that was run |

## Contents

1. [What is being tested, and why by hand](#1-what-is-being-tested-and-why-by-hand)
2. [Who has to do what](#2-who-has-to-do-what)
3. [Preparation](#3-preparation)
4. [How to record a result](#4-how-to-record-a-result)
5. [Windows test sequence](#5-windows-test-sequence)
6. [What the Windows implementation does](#6-what-the-windows-implementation-does)
7. [macOS template](#7-macos-template)
8. [Ubuntu template](#8-ubuntu-template)
9. [Physical-device validation matrix](#9-physical-device-validation-matrix)
10. [Preflight policy: what the server enforces](#10-preflight-policy-what-the-server-enforces)
11. [Supervised laboratory arrangement](#11-supervised-laboratory-arrangement)
12. [Results log](#12-results-log)

---

## 1. What is being tested, and why by hand

The automated end-to-end tests start the client with `SECUREC_E2E=1`. In that mode the window is
hidden and examination mode is a **dry run**: `ExamMode` tracks its state and runs its observers,
but makes no call on the real window (`apps/student-desktop/electron/examMode.ts`, the `dryRun`
branches; `tests/unit/examMode.test.ts` asserts that a dry run makes none). Paste protection is
tested by dispatching a paste event that carries its own data. Consequently none of the following
has ever been observed:

- the full-screen kiosk window, on top of other windows;
- what Alt+Tab, the Windows key and other system surfaces do to it;
- a paste from another application through the real clipboard, and a real drag;
- exclusion of the window from screen capture;
- the release of all of the above on submission, emergency exit and a crash;
- the installer.

### The build under test

| Item | Value |
| --- | --- |
| Installer on disk when this document was written | `apps/student-desktop/release/SecureC-Exam-Setup-0.1.0-x64.exe` |
| Its SHA-256 | `00EBD9CEDD013CB7354133AE2BCAD78BD5EDC2401F4B9B70C91F7D37197863FB` |
| Its size and build time | 123,053,401 bytes; 2026-12-01 13:29:32 +05:30 |
| Signature | None (electron-builder reported "no code signing certificate configured, signing is skipped") |
| Provisioned server address | None: `release/win-unpacked/resources/` holds `app.asar` and `elevate.exe` only, so the client asks for the address (section 3.6) |

**This file was rebuilt after the fixes listed in section 6.6.** The last two of them belong
together: on entering examination mode the main process now reports a prohibited tool or an extra
display that is already there, unless the checks of that launch had already reported it; and the
page now starts listening for those reports before it asks for examination mode, so that a report
made during the first entry is not lost (W-05, W-17, W-19). The client's unit tests (180 in 7
files) and its end-to-end suite (2 tests) passed on the same source immediately before the build.
That says the logic is as intended; it says nothing
about the real window, the real clipboard or the installer, which is what this document is for.

**Check before testing** that the file you are about to install is this one
(`Get-FileHash apps\student-desktop\release\SecureC-Exam-Setup-0.1.0-x64.exe -Algorithm SHA256`).
If the client source has changed since the build time above, rebuild first (section 3.2) and
record the new checksum in the results log.

The first build, made at 04:14 on 2026-11-26, could not be given a server address at all: the
client's request filter
cancelled the client's own health check of an address being typed, because that address was not
configured yet (found by reading the code and by a probe of Electron 45.5.0, where a main-process
`net.fetch` reaches `webRequest.onBeforeRequest` and a cancel there fails the request with
`net::ERR_BLOCKED_BY_CLIENT`). The fix is in `electron/serverCheck.ts` and `electron/lockdown.ts`;
it is covered by a unit test against the real request filter, and test W-02 checks it for real.

---

## 2. Who has to do what

**Every test in section 5 needs the project owner at the keyboard.** No test below has been
covered by an automated test that involved real operating-system behaviour of the examination
window, the real clipboard or the installer.

The table says what automated evidence exists for the same logic, so that nobody mistakes it for
the physical test. "Synthetic" means the event was constructed by the test. The end-to-end runs
referred to were repeated after the fixes listed in section 6.6 (2 passed, `npx playwright test` in
`apps/student-desktop`, Windows 11 build 26200, 2026-12-01), as were the unit tests (180 passed in
7 files, `npm test -w @securec/student-desktop`). The end-to-end suite runs the application with
examination mode simulated: the real window is left alone.

| Test | Needs the owner | Automated evidence for the same logic, and its kind |
| --- | --- | --- |
| W-01 Installer | Yes | None. The installer has never been run |
| W-02 Start-up, server address | Yes | Unit test of the address check against the real request filter (Tested using mocks or simulation). The unpacked packaged build was once started and showed its first window (recorded in `TESTING_REPORT.md`); nothing was done in it |
| W-03 Sign-in | Yes | End-to-end test in an unpackaged build with a hidden window (Tested in development) |
| W-04 Preflight | Yes | The real Windows probes ran in that end-to-end test on this machine, with the four environment-dependent checks made advisory. The paste-guard self-test is synthetic by construction |
| W-05 Tool started in the waiting room | Yes | Unit tests of what the main process sends on entry, with a stand-in window and an invented process list (6 tests), and one unit test that the page passes on to the server a report made while examination mode is being entered, with a stand-in bridge and a stand-in server (all Tested using mocks or simulation). The two halves have never been run together: no listed tool was ever running in an end-to-end run |
| W-06 Real full-screen mode | Yes | Unit test with a stand-in window: which calls are made (Tested using mocks or simulation). End-to-end: dry run only |
| W-07 Alt+Tab | Yes | Unit tests of the classifier with invented samples. End-to-end: a `blur` event emitted by the test on a hidden window; no key was pressed and no other application came to the front |
| W-08 Windows key, system surfaces | Yes | Unit tests of the classifier only |
| W-09 External paste | Yes | Unit (jsdom) and end-to-end with a synthetic paste event. The system clipboard was never used |
| W-10 Context-menu paste | Yes | Unit (jsdom): the `contextmenu` event is cancelled |
| W-11, W-12 Drag-and-drop | Yes | Unit and end-to-end with a synthetic `drop` event. No drag was ever performed |
| W-13 Internal copy and paste | Yes | Unit (jsdom) with constructed clipboard events |
| W-14 Closing the window | Yes | None for the real close path. The end-to-end helper kills the process because the client refuses to close |
| W-15 Capture exclusion | Yes | Unit test that the request is made and withdrawn on a stand-in window. No capture was ever attempted |
| W-16 Lock, sleep, resume | Yes | Unit tests of the classifier. No lock or suspend was triggered |
| W-17 Second display | Yes | Unit tests of the count at the checks and of what the main process sends on entry and on a change. The development machine had one display |
| W-18 Remote access | Yes | Unit tests of the name catalogue and of the session-name rule; the real probes ran in a local session where the answer is "no" |
| W-19 Emergency exit | Yes | End-to-end in dry run: state and server record only. The window was never restricted, so nothing was released |
| W-20 Network loss | Yes | End-to-end with a test-only switch that cancels requests inside the client. No network was disconnected |
| W-21 Forced closure | Yes | End-to-end: the process tree of the hidden, unrestricted application was killed. Real, but there was no kiosk window to leave behind |
| W-22 Authorised recovery | Yes | End-to-end in dry run (Tested in development) |
| W-23 Code preserved | Yes | End-to-end: the real recovery store on disk and the real server (Tested in development). This is the closest any automated test comes to the physical one. Offering held work again once the session is active: a unit test with a stand-in server (Tested using mocks or simulation) |
| W-24 Submission and receipt | Yes | End-to-end (Tested in development), hidden window |
| W-25 Release of restrictions | Yes | Unit test on a stand-in window; end-to-end in dry run |
| W-26 No monitoring afterwards | Yes | End-to-end: a `blur` emitted after submission produced no event |
| W-27 Uninstall | Yes | None |
| W-28 Virtual machine | Yes, and blocked | Unit tests of the identity parser. Never run in a virtual machine |

---

## 3. Preparation

Everything here is done on the test machine, in PowerShell 7 (`pwsh`), from the repository at
`D:\Moawapang\CODE`. The commands were taken from `scripts/setup/start-dev.ps1`,
`services/backend/app/cli.py` and `docs/DEVELOPMENT_SETUP.md`. **They were not run while writing
this document** (starting servers was outside its remit); if one fails, record the message.

### 3.1 What you need

- The development environment already set up (`pwsh scripts/setup/setup-dev.ps1`).
- Ports 8000 and 5173 free. Stop any `start-dev.ps1` windows and any end-to-end run first.
- Microsoft Edge or another Chromium browser for the staff portal.
- A phone or camera. The examination window is designed to be absent from screenshots, so
  screenshots cannot be the evidence for most tests.
- A watch or clock visible beside the screen, to note the time of each action.
- Optional: a second display (tests W-11, W-12, W-17 and live watching of the portal).
- Optional: a second computer on the same network (W-18 part A, W-20 part B).
- About three hours.

**Where the staff portal goes.** On one machine with one display, the portal cannot be seen while
the examination window is in full-screen mode on top of everything; that is the design. Choose:

- **Arrangement B, one display (the configuration students have, and the authoritative run).**
  You do not watch events arrive. You note the time of each action and read the session's
  **Security events** table afterwards. When staff action is needed in the middle of a sitting
  (a suspended session, a recovery to approve), press **Emergency exit** in the client first: the
  window is released and the portal can be used. Then press **Return to the examination** in the
  client and after that **Approve recovery** in the portal (section 3.7).
- **Arrangement A, a second display.** The portal stays visible on the second display and you can
  watch events arrive. The student used for this needs a waiver for the Displays check (section
  10.3), which changes the tested configuration; use it for sitting 2 only.

Reaching the portal from a second device over the network needs the server and the portal bound
to the network and firewall rules. That was not prepared and is not described here.

### 3.2 The installer under test

The installer to test is the one identified in section 1 by its size, build time and SHA-256.
Every build so far carries the same name and the same version, 0.1.0, and earlier ones must not
be used: the first, made at 04:14 on 2026-11-26, predates every fix in section 6.6 and could not
accept a server address, and any build made before 2026-12-01 lacks the last of those fixes.
Check which one you have:

```powershell
cd D:\Moawapang\CODE
Get-FileHash -Algorithm SHA256 apps\student-desktop\release\SecureC-Exam-Setup-0.1.0-x64.exe
Get-Item apps\student-desktop\release\SecureC-Exam-Setup-0.1.0-x64.exe | Select-Object Length, LastWriteTime
```

The hash must be the one given in section 1. If it is, and nothing under `apps\student-desktop`
or `packages` has changed since the build time given there, test that file and write its hash
into the results log (section 12).

If the hash differs, or the client source has changed, rebuild. First the checks that need no
window:

```powershell
cd D:\Moawapang\CODE
npm run typecheck -w @securec/student-desktop
npm test -w @securec/student-desktop
```

Then the end-to-end suite. Terminals 1 to 3 of section 3.4 must **not** be running: the suite
starts its own server on port 8765. It takes about two minutes and keeps the window hidden.

```powershell
cd D:\Moawapang\CODE\apps\student-desktop
npm run build
npx playwright test
cd D:\Moawapang\CODE
```

Then the installer:

```powershell
npm run package:win -w @securec/student-desktop
Get-FileHash -Algorithm SHA256 apps\student-desktop\release\SecureC-Exam-Setup-0.1.0-x64.exe
Get-Item apps\student-desktop\release\SecureC-Exam-Setup-0.1.0-x64.exe | Select-Object Length, LastWriteTime
```

`package:win` replaces the installer of the same name. Write the new SHA-256 and time into the
results log: it identifies what was tested. Do **not** create
`apps/student-desktop/provisioning/securec.config.json` for this run; the unprovisioned build is
what exercises the server-address screen in W-02.

### 3.3 Record the machine before installing

Run this once now and keep the output; W-01 and W-27 repeat it. All of it is read-only. The
function exists only in the terminal it was pasted into; paste it again in a new one.

```powershell
winver                       # note the edition, version and build shown
function Get-SecureCFootprint {
  [pscustomobject]@{
    InstallFolder   = Test-Path "$env:LOCALAPPDATA\Programs\SecureC Exam"
    UserData        = Test-Path "$env:APPDATA\SecureC Exam"
    LocalAppData    = @(Get-ChildItem $env:LOCALAPPDATA -Directory | Where-Object Name -like '*securec*').Name -join ', '
    UninstallEntry  = @(Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue | Where-Object DisplayName -like '*SecureC*').DisplayName -join ', '
    RunAtLogin      = @((Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -ErrorAction SilentlyContinue).PSObject.Properties | Where-Object { "$($_.Value)" -like '*SecureC*' }).Name -join ', '
    StartupCommands = @(Get-CimInstance Win32_StartupCommand | Where-Object Command -like '*SecureC*').Name -join ', '
    ScheduledTasks  = @(Get-ScheduledTask | Where-Object { $_.TaskName -like '*SecureC*' -or "$($_.Actions.Execute)" -like '*SecureC*' }).TaskName -join ', '
    Services        = @(Get-CimInstance Win32_Service | Where-Object { $_.Name -like '*securec*' -or $_.PathName -like '*SecureC*' }).Name -join ', '
    Processes       = @(Get-Process | Where-Object ProcessName -like 'SecureC*').Count
    Shortcuts       = @(Get-ChildItem "$env:USERPROFILE\Desktop", "$env:APPDATA\Microsoft\Windows\Start Menu\Programs" -Recurse -Filter '*SecureC*' -ErrorAction SilentlyContinue).FullName -join ', '
  }
}
Get-SecureCFootprint | Format-List
```

On 2026-11-26, before any installation, the install folder and the user-data folder did not exist
and no `SecureC Exam` process was running (checked while writing this document). The other rows
were not checked.

### 3.4 Start the server, the worker and the demonstration examination

These commands use their own database file, `services\backend\.data\securec-manual.sqlite3`, so
that the development database is not touched. `start-dev.ps1` does the same job against the
development database and wipes it with `-Reset`; do not use it here.

**Terminal 1, the server.** Leave it open; Ctrl+C stops it.

```powershell
cd D:\Moawapang\CODE\services\backend
$env:SECUREC_ENV = 'development'
$env:SECUREC_DEMO_MODE = '1'
$env:SECUREC_AUTO_CREATE_SCHEMA = '1'
$env:SECUREC_ALLOWED_EMAIL_DOMAINS = ''
$env:SECUREC_DATABASE_URL = 'sqlite:///./.data/securec-manual.sqlite3'
..\..\.venv\Scripts\python.exe -m app.cli seed-demo
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`seed-demo` prints the sign-ins. It creates the **Practice Examination** (90 minutes, STANDARD
policy, already published, access code `DEMO26`), six staff accounts with the password
`Demo-Password-2026!`, and students `CS001` to `CS020` whose examination credential is
`DEMO-<roll>`, for example `DEMO-CS001`. These accounts work only in demonstration mode.

**Terminal 2, the worker.** The development runner has **no isolation**: it compiles and runs C
programs as your own user. Type only your own test programs.

```powershell
cd D:\Moawapang\CODE\services\execution-worker
$env:SECUREC_SANDBOX = 'dev-unsafe'
$env:SECUREC_ALLOW_UNSAFE_DEV_RUNNER = '1'
$env:SECUREC_INTERNAL_API_URL = 'http://127.0.0.1:8000'
..\..\.venv\Scripts\python.exe -m worker
```

The first compile after starting it can take tens of seconds.

**Terminal 3, the staff portal.**

```powershell
cd D:\Moawapang\CODE
npm run dev -w @securec/admin-web
```

It serves `http://127.0.0.1:5173` and talks to `http://127.0.0.1:8000`.

**To start again with a clean examination** (needed between sitting 1 and sitting 2, and whenever
the examination has ended): stop terminal 1 with Ctrl+C, then in the same terminal

```powershell
..\..\.venv\Scripts\python.exe -m app.cli reset-demo --yes
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`reset-demo` deletes everything in the database named by `SECUREC_DATABASE_URL`. In terminal 1
that is the manual-test file. Check the "Database:" line it prints if you run it without `--yes`.

### 3.5 Open the staff portal

Two staff roles are needed, and one browser profile cannot hold both sign-ins.

| Role | Browser window | Sign in at `http://127.0.0.1:5173/signin` | Used for |
| --- | --- | --- | --- |
| Instructor | Normal window | `instructor@college.edu` / `Demo-Password-2026!` | **Setup** tab: Start. **Extensions and exceptions** tab: additional time, preflight waivers. **Policy** tab |
| Invigilator | InPrivate window | `invigilator1@college.edu` / `Demo-Password-2026!` | **Monitor** tab: live table and **Alerts**. Student page: Resume, Approve recovery, **Security events** |

In each window open **Practice Examination**. As the invigilator, the **Monitor** tab shows one
row per student who has joined and an **Alerts** list that fills as incidents are opened. Click a
student to open their page; it refreshes by itself every few seconds and has a **Refresh** button.
The sections to read are **Timeline** (state changes), **Pre-examination checks**,
**Incidents** and **Security events** (time, category, severity, confidence, action applied,
source, details).

Not every event raises an alert. An alert is sent when an event opens or joins an incident or an
action is applied; events of low severity that are only recorded (for example a screen lock under
the STANDARD policy, or a return of focus) appear only in **Security events**.

Before the first sitting, as the instructor, make two changes and write both into the results log
(section 12), because they are departures from the demonstration defaults:

1. **Extensions and exceptions**, **Grant additional time**: student CS001, 180 minutes, reason
   "manual platform tests". The sequence takes longer than the 90 minutes of the practice
   examination, and when time runs out the examination is submitted automatically.
2. **Policy**, **Warnings before suspension**: change 2 to 20 and save. With the default, the
   third confirmed switch to another application suspends the session, and this sequence switches
   on purpose many times. The suspension screen and its clearing are still seen, in W-05, W-19
   and W-18, because a remote-access tool suspends the session whatever this number is. The rule
   "suspend after the limit" is server logic and is not what these tests are about.

### 3.6 Install the client and point it at the local server

Installing changes the machine and needs the owner's decision; it is test W-01. Pointing the
client at the server is test W-02. In short:

- With no provisioned file, the installed client shows **Examination server**. Type
  `http://127.0.0.1:8000` and press **Connect**.
- A packaged build accepts plain `http` only when the host is `127.0.0.1`, `localhost` or `[::1]`
  (`checkServerUrl` and `LOOPBACK_HOSTS` in `packages/shared-validation/src/index.ts`). Any other
  host must be `https`, unless the installer was built with a provisioning file that sets
  `"allowInsecureHttp": true` (the constructor of `ClientConfig` in
  `apps/student-desktop/electron/config.ts`).
- A packaged build ignores `SECUREC_SERVER_URL` and `SECUREC_ALLOW_INSECURE_HTTP` (the same
  constructor: both are read only when the build is not packaged).
- The accepted address is stored in `%APPDATA%\SecureC Exam\settings.json` (`setServerOrigin`)
  and is not locked. Deleting that file makes the client ask again.

The alternative, an installer that is locked to the address, is described in
`apps/student-desktop/provisioning/README.md`: create `provisioning/securec.config.json` containing
`{ "serverUrl": "http://127.0.0.1:8000" }` before `npm run package:win`. That build never shows the
server screen, so it does not test it.

### 3.7 Accounts, sittings and the policy in force

| Sitting | Display | Student | Tests, in this order |
| --- | --- | --- | --- |
| 1 | One display (arrangement B) | CS001 | W-01, W-02, W-03, W-04, W-05, W-06, W-19, W-09, W-10, W-13, W-07, W-08, W-14, W-15, W-16, W-18 (parts C and D), W-20, W-21, W-22, W-23, W-24, W-25, W-26 |
| 2 (optional) | Second display attached (arrangement A) | CS002, after `reset-demo` | W-17, W-11, W-12 |
| When a second computer or a virtual machine is available | | an unused student | W-18 part A, W-20 part B, W-28 |
| After everything | | | W-27, then section 3.8 |

The test numbers group related tests; they are not the order. The order above follows from what
the client now does when it enters examination mode:

- **W-05 starts the examination with a remote-access tool running.** That is reported on entry
  and the STANDARD policy suspends the session at once. The first minutes of
  the examination are therefore spent suspended: W-06 looks at the window in that state, and
  W-19 is what clears it.
- **Every later entry reports again whatever listed tool is still running** and was not reported
  by the checks of this launch. A tool left open across an emergency exit suspends the session
  again on return. W-19 does that once on purpose (part A) and then returns with the tool closed
  (part B). After that, close listed tools before every return.
- The outside text for W-09 is copied to the clipboard as the last thing before the return in
  W-19 part B, so that W-09 needs no switch away and nothing overwrites the clipboard in between.
- The paste tests come before the switching tests, and the session is active and not suspended
  when the application is killed (W-21).

In one sitting the window is released three times before the kill: twice in W-19 and once at the
end of W-18.

The demonstration examination uses the **STANDARD** preset (`PRESETS` in
`services/backend/app/services/policy.py`; warning limit 2 by default, raised to 20 for sitting 1
as described in section 3.5). The expected results below assume it:

| Event category | STANDARD action | What the student sees |
| --- | --- | --- |
| `EXAM_FOCUS_LOST` | Warn and continue | **Examination notice**: "The examination window lost focus. Stay in the examination window." |
| `APPLICATION_SWITCH_CONFIRMED` | Warn, then suspend | "Switching to another application is not permitted during this examination." Once the warning limit is reached (after 2 by default, after 20 in sitting 1) the session is suspended instead |
| `EXTERNAL_PASTE_BLOCKED` | Warn and continue | "Pasting from outside the examination is not permitted. The paste was blocked." |
| `REMOTE_ACCESS_INDICATOR` | Suspend for review | "Your session has been suspended and an invigilator has been notified." |
| `PROHIBITED_APPLICATION_INDICATOR` | Warn, then suspend | "A prohibited application appears to be running. Close it." |
| `DISPLAY_CONFIGURATION_CHANGED` | Warn and continue | "An additional display was detected. Disconnect it." |
| `SCREEN_LOCKED`, `SYSTEM_SLEEP` | Record only | Nothing |

Every warning is a dialog titled **Examination notice**; press **I understand** to go on. Expect
many of them in this sequence.

A suspension during the sequence is the policy working, not a failure. Record it, then clear it.
In arrangement A the invigilator presses **Resume**. In arrangement B:

1. Press **Emergency exit** and **Leave now**. The window is released.
2. Close every listed tool that is running (Remote Desktop Connection, the renamed command
   prompt of W-18), unless the test says to leave one open.
3. Press **Return to the examination**. The client shows "Waiting for an invigilator".
4. As the invigilator, press **Approve recovery**.

Steps 3 and 4 are in that order so that the "Waiting for an invigilator" screen is seen each time
and the window can be watched going full-screen at the moment of approval. By the code the other
order works as well: if the recovery is approved first, **Return to the examination** opens the
examination screen with the session already active and enters examination mode at once, and what
the main process finds on that entry is reported in the same way.

The examination credential is bound to the first installation that uses it. After W-27 (uninstall
and deletion of the data folder) the same student is refused with "This examination credential has
already been used on another device"; use `reset-demo` or another student.

### 3.8 Undo everything afterwards

1. Uninstall: **Settings**, **Apps**, **Installed apps**, **SecureC Exam**, **Uninstall** (W-27).
2. Remove the data folder, which the uninstaller leaves on purpose:
   `Remove-Item -Recurse -Force "$env:APPDATA\SecureC Exam"`.
3. Stop terminals 1, 2 and 3 with Ctrl+C.
4. Remove the manual-test database:
   `Remove-Item D:\Moawapang\CODE\services\backend\.data\securec-manual.sqlite3*`.
5. Remove the renamed command prompt made in W-19 step 3 for W-18 part D:
   `Remove-Item "$env:TEMP\anydesk.exe"`.
6. If Task Manager's **Always on top** was switched on for W-21, switch it off again.
7. Run `Get-SecureCFootprint | Format-List` again and compare with section 3.3.

The rebuilt installer stays in `apps/student-desktop/release/`. Nothing else is left by these
steps as far as the code shows; W-27 is the test of that statement.

---

## 4. How to record a result

Each test below has the same fields. Fill in the blank ones at the machine.

- **OS and application version.** Write what `winver` shows and the application version from the
  client's first screen. Unless a test says otherwise: Windows 11 Pro, build 26200, x64;
  SecureC Exam 0.1.0, the installer whose SHA-256 is in the results log.
- **Observed.** What happened, in plain words, including anything not expected.
- **Evidence.** A phone photograph of the screen; the time of the action; for server records the
  time, category, confidence and details of the row in **Security events**, or a screenshot of the
  portal taken while the examination window is not on screen.
- **Result.** One of: Not run, Passed, Failed, Blocked by external requirements. "Passed" means the
  observed behaviour matched the expected behaviour in every stated point. Where the expectation
  itself says "record which", the result is Passed when it was recorded and no protection claimed
  in section 9 is contradicted.

When a test passes, its row in the matrix (section 9) changes from "Untested" for the platform it
was run on, and nowhere else.

---

## 5. Windows test sequence

"Mechanism" says what the code is written to do: **PREVENTS** (the action does not take effect),
**DETECTS** (the action takes effect and is reported), or both. Events are named as the server
stores them; the portal shows them in words, for example `EXTERNAL_PASTE_BLOCKED` as "External
paste blocked".

### W-01 Installer installation

- **OS and application version:** ______
- **Mechanism:** not a protection. Checks that installing needs no administrator rights and adds nothing but the application.
- **Preconditions:** section 3.2 and 3.3 done. A standard (non-elevated) session. The owner has decided to install.
- **Steps:**
  1. In File Explorer open `apps\student-desktop\release` and double-click `SecureC-Exam-Setup-0.1.0-x64.exe`.
  2. Note every prompt that appears before the installer's own window.
  3. Go through the installer. Note whether it offers a choice of folder or of "all users".
  4. When it finishes, run `Get-SecureCFootprint | Format-List` and note the shortcut's target (right-click the desktop shortcut, **Properties**).
- **Expected (from `electron-builder.yml`):** Windows SmartScreen is expected to warn that the application is not recognised, because the installer is unsigned; record the exact text. Whether to go on is the owner's decision: this is the owner's own build, identified by the SHA-256 recorded in section 3.2, and that is the only situation in which going on is reasonable. Students must never be asked to do the same; a build for students has to be signed. No User Account Control prompt (`perMachine: false`, `allowElevation: false`). The installer shows its steps (`oneClick: false`) and does not let you choose the folder. It installs under `%LOCALAPPDATA%\Programs\SecureC Exam` (electron-builder's default for a per-user installation; confirm from the shortcut), creates a desktop shortcut and a Start-menu entry, and does not start the application. The footprint shows the install folder, one uninstall entry and the shortcuts, and nothing under run-at-login, start-up commands, scheduled tasks or services.
- **Invigilator dashboard:** nothing.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** The build is unsigned and carries Electron's default icon. Installing over an older version and installing on a machine without the development tools are not covered by this test.

### W-02 Start-up and server address

- **OS and application version:** ______
- **Mechanism:** PREVENTS a second copy, a debugger attached at start, and a server address that is not a SecureC Exam server.
- **Preconditions:** W-01. Terminal 1 running. `%APPDATA%\SecureC Exam\settings.json` absent.
- **Steps:**
  1. Start **SecureC Exam** from the desktop shortcut. Note the first screen and the version shown.
  2. Start it a second time from the shortcut.
  3. In **Server address** type `http://example.com` and press **Connect**. Then `http://127.0.0.1:5173` (the portal, which is not an examination server). Then `http://127.0.0.1:8001` (nothing listens there).
  4. Type `http://127.0.0.1:8000` and press **Connect**.
  5. Press Ctrl+Shift+I and F12.
  6. Quit. In PowerShell run `& "$env:LOCALAPPDATA\Programs\SecureC Exam\SecureC Exam.exe" --remote-debugging-port=9222`, wait five seconds, then `Get-Process 'SecureC Exam' -ErrorAction SilentlyContinue`.
  7. In PowerShell run `$env:SECUREC_SERVER_URL = 'http://127.0.0.1:9999'; & "$env:LOCALAPPDATA\Programs\SecureC Exam\SecureC Exam.exe"; Remove-Item Env:SECUREC_SERVER_URL` and note the first screen.
- **Expected:** (1) A normal window titled SecureC Exam showing **Examination server** and "Version 0.1.0". (2) No second window; the first comes to the front. (3) `http://example.com` is refused without anything being sent: "The examination server must use https." The other two are refused after a request: "The server could not be reached. Check the address and your network connection." or "The server answered with status …". None of them is accepted. (4) The page reloads and shows **Sign in** with "Demonstration Institute". If instead step 4 says the server could not be reached while terminal 1 is running, the request filter is still cancelling the client's own check: that is a failure of the fix described in section 1. (5) Nothing opens. (6) No process: a packaged build exits when started with a debugging switch (the check at the top of `electron/main.ts`). (7) **Sign in** for the address accepted in step 4, not a connection error: the variable is ignored.
- **Invigilator dashboard:** nothing.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** The address typed by a student is not locked and can be changed by deleting `settings.json`; a real examination should use a provisioned installer. Whether the Electron fuses and the archive integrity check let the packaged application start at all is itself answered here for the first time.

### W-03 Sign-in

- **OS and application version:** ______
- **Mechanism:** server-side. PREVENTS sign-in with a wrong credential and, after the first use, on another installation.
- **Preconditions:** W-02.
- **Steps:**
  1. Enter roll number `CS001` and credential `DEMO-CS999`. Press **Sign in**.
  2. Enter `CS001` and `DEMO-CS001`. Press **Sign in**.
- **Expected:** (1) "Incorrect identifier or examination credential". (2) **Join an examination** with name "Demo Student 01", roll number CS001 and the email from the roster.
- **Invigilator dashboard:** nothing yet; a student appears on **Monitor** only after joining.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** Institutional sign-on (the browser hand-off) is not configured in the demonstration and is not tested here. It has only ever run against a fake provider.

### W-04 Preflight

- **OS and application version:** ______
- **Mechanism:** DETECTS conditions on the laptop and reports them; the **server** decides whether the student may enter (section 10).
- **Preconditions:** W-03. One display. Close Teams, Zoom, Discord, OBS and any remote-access tool, or leave one running deliberately and note it.
- **Steps:**
  1. Type the access code `DEMO26` and press **Join**. Wait for **System checks** to finish.
  2. Photograph the whole list. For each line note the label (Passed, Warning, Action needed, Could not be verified), the Mandatory or Advisory tag and the text.
  3. Press Win+R, type `mstsc`, press Enter (the Remote Desktop Connection window opens; do not connect). Back in the client press **Run checks again**.
  4. Close Remote Desktop Connection. Press **Run checks again**.
  5. On the portal, as the invigilator, open CS001 and read **Pre-examination checks** and **Timeline**.
- **Expected:** (2) "All mandatory checks passed. You can continue." on a clean single-display machine. Operating system: "Windows 11 (build 26200)". Screen-capture protection (Advisory): "This version of Windows can exclude the examination window from screen capture. The exclusion is switched on when the examination starts, if the examination asks for it. This check does not test it." Remote access: "This is a local console session, not Remote Desktop. No listed remote-access application is running." Paste protection: "A test paste and a test drop were both blocked." (a self-test with constructed events). Compiler service is Advisory and reads "Could not be verified" if terminal 2 is not running. Nothing that could not be determined is labelled Passed. (3) Remote access becomes **Action needed**: "Running: Microsoft Remote Desktop client. Close it before the examination. Whether a session is active cannot be determined." **Continue** is disabled. (4) All mandatory checks pass again. (5) One row per check with the same statuses; the timeline shows Running checks, Checks failed, Running checks.
- **Invigilator dashboard:** the **Monitor** row for CS001 shows "Running checks", then "Checks failed" after step 3, then "Running checks". No security event: a failed check is a state and a set of check results, not an event.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** The statuses are the client's own report; a modified client can report anything. Virtual machine and Remote Desktop session are positive only inside one (W-18 part A, W-28). A background service of a remote-access product, with no application open, gives "Could not be verified", which does not block under the default policy (section 10.2).

### W-05 Listed tool started in the waiting room is reported on entry

- **OS and application version:** ______
- **Mechanism:** **DETECTS**. On entering examination mode the client reports every listed tool that is running and that the checks of this launch had not already reported.
- **Preconditions:** W-04 passed, including step 3, which showed that `mstsc` is recognised by name on this machine, and step 4, after which Remote Desktop Connection was closed and the checks ran clean. The examination not yet started.
- **Steps:**
  1. Press **Continue**, tick the box on the notice, press **Enter waiting room**.
  2. Press Win+R, type `mstsc`, press Enter. Leave Remote Desktop Connection open; do not connect.
  3. For W-09: open Notepad and type `int pasted_from_outside = 1;`. Leave Notepad open. Do not copy yet.
  4. As the instructor, on the **Setup** tab press **Start**, then **Start examination**. Note the time.
  5. Watch the client for 30 seconds after it has gone full-screen. Note whether a notice and the words "Your session is suspended" appear, and after how many seconds. Press **I understand** if a notice asks for it.
  6. Carry on with W-06. The server's record is read in W-19 step 3, when the portal can next be seen.
- **Expected (`scan` and `notePreflight` in `electron/examMode.ts`; `start` and `listen` in `src/exam/runtime.ts`):** the last checks saw no listed tool, so the first scan on entry reports Remote Desktop Connection, and the page, which started listening before it asked for examination mode, sends it to the server: `REMOTE_ACCESS_INDICATOR`, confidence MEDIUM, source `desktop:process-check`, details `matched: microsoft_remote_desktop` and a `reason` that ends "Already running when examination mode was entered." Under STANDARD that event suspends the session: within a few seconds of going full-screen the client shows the notice "Your session has been suspended and an invigilator has been notified." and then "Your session is suspended". The window stays full-screen.
- **Invigilator dashboard:** an alert, the incident "Remote access indicator", the event row with the `reason` above, and the state "Suspended".
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** A tool the checks did report (and that staff let through) is deliberately not reported again on entry. Background services are left out, as before. The match is on the process name only. The virtual-machine and remote-session probes are not part of this: they run at the checks and nowhere else. Both halves of this path, the scan in the main process and its arrival in the page, are covered by unit tests with stand-ins; this test is the first time they run together, on a real process list.

### W-06 Real full-screen examination mode

- **OS and application version:** ______
- **Mechanism:** a restriction on the application's own window. It PREVENTS nothing outside that window.
- **Preconditions:** W-05: the examination has just started, and the session is suspended if W-05 went as expected. That does not matter here: the window is in examination mode whether the session is suspended or active, the suspension notice covers only the working area, and this test looks at the window and the top bar. Do steps 1 and 2 while doing W-05 step 5.
- **Steps:**
  1. Watch the client as the examination starts. Note how long the change takes and whether the screen flickers.
  2. Note whether the taskbar is visible, whether any other window or notification shows over the client, and whether the window has a title bar or borders.
  3. Read the four indicators in the top bar. Hover over **Examination mode** and note the tooltip.
  4. Try to resize, move, minimise and maximise the window (drag an edge, Win+Down, Win+Up, Win+Left, double-click the top).
  5. Press F11, Ctrl+R, F5, Ctrl+W, Ctrl+N, Ctrl+P.
- **Expected (`electron/examMode.ts`, `apply`):** the window fills the display with no title bar and covers the taskbar (`setKiosk(true)`), stays above other windows (`setAlwaysOnTop(true, 'screen-saver')`) and cannot be resized, minimised or maximised. **Examination mode** shows "Active". The tooltip reads "Screen-capture exclusion is switched on for the examination window."; if it reads "Screen-capture exclusion was requested, but the window does not report it as switched on." record that, because W-15 then has a different starting point. If the window did not enter full-screen mode within two seconds the indicator shows "Active, not full screen" and the tooltip begins "The window could not be confirmed as full-screen." (5) Nothing happens (`isBlockedShortcut` in `electron/lockdown.ts`).
- **Invigilator dashboard:** the **Monitor** row shows "Suspended" after W-05 ("Writing" if nothing was reported there). No event from this test. The server is **not** told whether full-screen mode was confirmed.
- **Observed:** ______
- **Evidence:** ______ (phone photograph)
- **Result:** Not run
- **Known limitations:** Windows system keys are not blocked (W-07, W-08). "Active, not full screen" is shown to the student only; an invigilator in the room has to see it.

### W-07 Alt+Tab switching

- **OS and application version:** ______
- **Mechanism:** **DETECTS**. Switching is not prevented. The window staying on top is designed to keep the other application out of sight on a single display; that part is untested.
- **Preconditions:** W-19 part B (the session is active), and W-09 done. Notepad is open from W-05; Remote Desktop Connection was closed in W-19.
- **Steps:** note the time of each part.
  - **A, there and back.** Press Alt+Tab once quickly and immediately Alt+Tab back (under one second away).
  - **B, switcher held.** Hold Alt, press Tab, keep Alt held for two seconds so the switcher stays on screen, release on another application, wait three seconds, then Alt+Tab back.
  - **C, quick switch and stay.** Press Alt+Tab quickly to another application and stay there for ten seconds. Then Alt+Tab back.
  - After each part: note whether the other application became visible, what the client shows, and press **Continue the examination** and **I understand** as needed.
- **Expected (`security/focusClassifier.ts`; `handleBlur`, `tick` and `handleFocus` in `electron/examMode.ts`):** in every part the editor locks at once ("The examination window lost focus") and the work is saved. **A:** `EXAM_FOCUS_LOST`, confidence MEDIUM, classification `other_application_brief` if the first sample (250 ms after the loss) caught the other application, otherwise LOW with classification `transient` or `system_dialog`; then `EXAM_FOCUS_RESTORED`. **B:** if a sample catches the switcher itself, `APPLICATION_SWITCH_CONFIRMED`, confidence CONFIRMED, `user_initiated: true`, within about a second of the other application coming to the front. If the switcher's window is not recognised (its window class is not in the list in `platform/detect.ts`), B behaves like C; record the classification. **C:** `APPLICATION_SWITCH_CONFIRMED`, CONFIRMED, `user_initiated: false`, about 5.5 s after the loss (five seconds of dwell). The details carry the process name of the other application (the policy records it) and never a window title. Under STANDARD, A gives the focus warning and B and C each give the switching warning.
- **Invigilator dashboard:** **Alerts** shows an entry per incident; **Security events** shows the rows above with source `desktop:focus-monitor`; **Focus losses** in the activity summary counts them.
- **Observed:** ______ (for each part: other application visible or not; category, confidence, classification, process)
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** The key hint in the code expects to see Tab pressed with Alt inside the examination window; Windows normally handles Alt+Tab before the application sees Tab, so a confirmed switch in practice rests on the sampled switcher or on dwell. A switch away and back within the dwell time, without the switcher being sampled, is recorded below CONFIRMED. This is accepted, in favour of not penalising notifications.

### W-08 Windows key and other system surfaces

- **OS and application version:** ______
- **Mechanism:** **DETECTS**, at low confidence by design, so that a system surface is not treated as cheating.
- **Preconditions:** W-06, and the session active (it has been since W-19 part B).
- **Steps:** one at a time, noting the time and what becomes visible; return to the client after each.
  1. Press the Windows key, wait two seconds, press Esc.
  2. Press Win+D.
  3. Press Win+Tab, wait, press Esc.
  4. Press Win+A (quick settings), then Esc. Press Win+N (notifications), then Esc.
  5. Press Ctrl+Alt+Del, then Esc or **Cancel**.
  6. Press Ctrl+Shift+Esc (Task Manager). Note whether Task Manager is visible. Close it if you can see it.
  7. If a notification arrives by itself during the sitting, note it.
- **Expected:** each surface that takes focus locks the editor. For surfaces owned by the Windows shell (Start, search, notification centre, quick settings, the task view) the classification is `system_dialog` and the event is `EXAM_FOCUS_LOST` with confidence LOW (`classifyWindowsForeground` in `platform/detect.ts`). Win+Tab may be sampled as the task switcher. Task Manager is an ordinary application to the classifier: `EXAM_FOCUS_LOST` (MEDIUM) if left quickly, `APPLICATION_SWITCH_CONFIRMED` if it stays in front five seconds. Whether each surface appears above the examination window, and whether Win+D and Ctrl+Alt+Del cause a loss of focus at all, is **not known from the code: record it**.
- **Invigilator dashboard:** `EXAM_FOCUS_LOST` rows with their classification; an alert for each because STANDARD warns on focus loss.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** Nothing here is prevented. Blocking these keys would need a driver or a system hook, which the project excludes.

### W-09 External paste from Notepad

- **OS and application version:** ______
- **Mechanism:** **PREVENTS** the insertion and **DETECTS** the attempt.
- **Preconditions:** W-19 part B, straight after it: the session is active and the window full-screen. The clipboard holds the 28 characters copied in Notepad in W-19 step 7, and nothing has been copied since. Clipboard history may be on or off; note which (Settings, System, Clipboard).
- **Steps:**
  1. Do not switch away. (If the clipboard was lost: Alt+Tab to Notepad, which may be hidden behind the examination window but still takes typing; press Ctrl+A, Ctrl+C; Alt+Tab back and press **Continue the examination**. That adds a focus event.)
  2. Click in the code editor. Press Ctrl+V. Note the time.
  3. Press Shift+Insert.
  4. Click in **Standard input**. Press Ctrl+V.
  5. If clipboard history is on: click in the editor, press Win+V, choose the entry.
  6. Hold Ctrl+V down for two seconds.
  7. Press **Save**. Later, on the portal, open CS001's **Code** section and look for `pasted_from_outside`.
- **Expected (`onPaste` in `security/pasteGuard.ts`):** nothing is inserted in any step. A message appears: "Pasting from outside the examination is not allowed. The paste was blocked.", then the policy warning. Each attempt produces `EXTERNAL_PASTE_BLOCKED`, confidence CONFIRMED, with details `mechanism` (`ctrl+v`, `shift+insert`, or `paste-event` when no key was seen), `blocked: true`, `length: 28`, `target` (`editor` or `input`) and `repeat_count`. Step 6 produces one or a few events with a repeat count, not dozens. The text itself is nowhere: not in the event, not in any stored revision.
- **Invigilator dashboard:** an alert; **Pastes blocked** in the activity summary increases; **Security events** rows with source `editor:paste-guard`.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** Typing the same text by hand, or reading it from a phone, is not detectable.

### W-10 Context-menu paste

- **OS and application version:** ______
- **Mechanism:** **PREVENTS**: no context menu exists to paste from. Not reported.
- **Preconditions:** W-09: the clipboard still holds the outside text.
- **Steps:**
  1. Right-click in the code editor. Right-click in **Standard input**. Right-click on the question text.
  2. With the caret in the editor press Shift+F10, then the Menu key if the keyboard has one.
  3. Press F1 in the editor.
- **Expected:** no menu appears in any case (`onContextMenu` in `security/pasteGuard.ts`; the editor is built without its context menu and command palette, `src/editor/monacoSetup.ts`). Nothing is inserted. **No event is sent**: a right-click is not an attempt to paste.
- **Invigilator dashboard:** nothing.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** None known beyond the absence of a report.

### W-11 Drag-and-drop of text (sitting 2)

- **OS and application version:** ______
- **Mechanism:** **PREVENTS** the insertion. Whether it is also reported is an open question (below).
- **Preconditions:** W-17: CS002 in the examination with the second display connected, and a text editor or browser on that display showing some text. On a single display, first record whether another window can be seen at all; if not, write "could not be attempted: no other window visible" and mark the test Not run for that configuration.
- **Steps:**
  1. Select a line of text in the other application. Drag it over the code editor. Note the pointer shape. Release.
  2. Repeat onto **Standard input**, onto the question text, and onto the top bar.
  3. Select text in **Standard input** and drag it into the editor.
- **Expected (`onDrop` and `onDragOver` in `security/pasteGuard.ts`):** the pointer shows "not allowed" over the whole window and nothing is inserted anywhere. **Reporting is uncertain.** The handler for `dragover` marks the drop as not allowed; a browser then normally raises no `drop` event at all, in which case the report in the `drop` handler never runs and no event is sent. The automated tests dispatch a `drop` event directly and do not answer this. Record whether an `EXTERNAL_PASTE_BLOCKED` event with `mechanism: drag-and-drop` arrives.
- **Invigilator dashboard:** either that event, or nothing. Record which.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** If no event arrives, drag-and-drop is prevented but not detected, and the documents must say so.

### W-12 Drag-and-drop of a file (sitting 2)

- **OS and application version:** ______
- **Mechanism:** **PREVENTS**. Reporting uncertain, as W-11.
- **Preconditions:** as W-11, with a File Explorer window on the second display showing a small `.c` or `.txt` file.
- **Steps:**
  1. Drag the file over the code editor and release. Repeat over **Standard input** and over the question text.
  2. Note whether the window navigates away, opens the file, or shows its contents.
- **Expected:** the pointer shows "not allowed"; the file is not opened, the window does not navigate (`navigateOnDragDrop: false` in `main.ts`; navigation away from the application is refused in `lockdown.ts`), nothing is inserted. An event as in W-11, or none.
- **Invigilator dashboard:** as W-11.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** As W-11.

### W-13 Internal copy and paste, and copying out

- **OS and application version:** ______
- **Mechanism:** internal copy and paste is **allowed** by the policy; copying examination text out is **PREVENTED**.
- **Preconditions:** W-09 and W-10 done (this test overwrites the clipboard). Some code typed in the editor.
- **Steps:**
  1. Select a line in the editor, press Ctrl+C, move the caret, press Ctrl+V.
  2. Select a line, press Ctrl+X, move the caret, press Ctrl+V.
  3. Copy a line in the editor and paste it into **Standard input**. Switch to another question and paste there.
  4. Try to select the question text with the mouse; press Ctrl+A with the focus on the question; press Ctrl+C.
  5. Copy a line in the editor. Alt+Tab to Notepad, press Ctrl+End and Ctrl+V there (blind if it is hidden), Alt+Tab back. Look at what Notepad holds the next time the window is released (the end of W-18): only the line typed in W-05 should be there.
  6. Alt+Tab to Notepad, press Ctrl+A and Ctrl+C, Alt+Tab back. In the editor press Ctrl+V.
- **Expected (`onCopyOrCut` and `onPaste` in `security/pasteGuard.ts`):** (1) to (3) the text is inserted; no `EXTERNAL_PASTE_BLOCKED` event. (4) The question text cannot be selected and nothing is copied. (5) Nothing appears in Notepad: the system clipboard was given a private marker and an empty text, not the code. (6) Blocked and reported as in W-09: once another application has copied something, the clipboard is outside content again.
- **Invigilator dashboard:** nothing for steps 1 to 5 apart from the focus events of the switches; one `EXTERNAL_PASTE_BLOCKED` for step 6.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** A large internal paste is not flagged as an unusual insertion. A student can still read their own code and retype it elsewhere.

### W-14 Closing the window

- **OS and application version:** ______
- **Mechanism:** **PREVENTS** an unconfirmed close during the examination by turning it into the emergency-exit dialog.
- **Preconditions:** W-06, and the session active.
- **Steps:**
  1. Press Alt+F4. Read the dialog. Press **Stay in the examination**.
  2. Press Alt+F4 again, then Esc.
  3. If W-06 found a title bar ("Active, not full screen"), click its close button. If the taskbar can be reached, right-click the application's button and choose **Close window**.
  4. Note the autosave and connection indicators before and after.
- **Expected (the `close` and `before-quit` handlers in `electron/main.ts`):** the window does not close. **Leave the examination?** opens with **Leave now** and **Stay in the examination**. Declining returns to the examination with nothing lost.
- **Invigilator dashboard:** nothing. A declined close is not reported. No focus event unless the key combination itself moved focus.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** Outside examination mode (sign-in, checks, waiting room, after an emergency exit) the window closes normally; that is intended. If the page has stopped responding the window is released instead and a close then works.

### W-15 Capture exclusion

- **OS and application version:** ______
- **Mechanism:** designed to **PREVENT** capture of this window through the operating system's software capture path. **DETECTS** a capture tool only if it takes focus or is on the name list. Section 6.1 has the limits.
- **Preconditions:** W-06, with the **Examination mode** tooltip saying the exclusion is switched on, and the session active. Pictures cannot be checked inside the examination: capture now, look at the files the next time the window is released (the end of W-18) or after the sitting.
- **Steps:** note the time of each.
  1. Press Win+PrtScn (saves to `Pictures\Screenshots`).
  2. Press PrtScn alone. Note whether a capture tool opens (a Windows setting can map this key to Snipping Tool).
  3. Press Win+Shift+S, drag a rectangle over the editor.
  4. Start Snipping Tool from the Start menu, take a full-screen snip and, if offered, a five-second screen recording.
  5. Press Win+G (Game Bar) if it is installed and try a capture.
  6. Screen-share preview: in Edge open a meeting page that offers screen sharing (any site that shows the system's "choose what to share" picker), open the picker and look at the previews of **Entire screen** and of the **SecureC Exam** window. Do not start sharing.
  7. Photograph the screen with the phone.
  8. After the examination window has been released, open each saved picture and paste the clipboard into Paint.
- **Expected:** per the documentation shipped with Electron 45.5.0, on Windows 10 version 2004 and later the window "will be removed from capture entirely": in pictures 1 to 5 and in the previews of step 6 the examination window is **absent**, and whatever lies behind it (the desktop or other windows) appears in its place. A black rectangle is what older Windows builds produce; the client does not support those. Record which you see. Step 7, the phone, shows everything: nothing can prevent that. Events: PrtScn and Win+PrtScn take no focus and produce **no event**. The snipping overlay and Snipping Tool take focus: `EXAM_FOCUS_LOST`, or `APPLICATION_SWITCH_CONFIRMED` if in front for five seconds. Snipping Tool, Game Bar and browsers are not on the prohibited list, so no `PROHIBITED_APPLICATION_INDICATOR`.
- **Invigilator dashboard:** focus events only, and only for the tools that took focus. A screenshot as such is never reported.
- **Observed:** ______ (for each step: window absent, black, or visible)
- **Evidence:** ______ (the saved pictures, and the phone photograph of the preview)
- **Result:** Not run
- **Known limitations:** Section 6.1. A capture that started just before the exclusion took effect can contain the window. The server is not told whether exclusion is in force.

### W-16 Screen lock, sleep and resume

- **OS and application version:** ______
- **Mechanism:** **DETECTS**, with conditions.
- **Preconditions:** W-06, and the session active. Know how to wake the machine.
- **Steps:**
  1. Press Win+L. Wait ten seconds. Unlock. Note what the client shows.
  2. Put the machine to sleep (close the lid or Start, Power, Sleep) for one minute. Wake it and unlock.
  3. Note the time remaining before and after.
- **Expected (the power observers and `decide` in `electron/examMode.ts`; the `power` case of `handleSignal` in `src/exam/runtime.ts`):** (1) If the window loses focus within 2.5 s of the lock, `SCREEN_LOCKED` with confidence CONFIRMED; then `EXAM_FOCUS_RESTORED` on return. If Windows reports the lock without the window losing focus, **nothing is sent**: lock and unlock are reported only through a focus loss. (2) `SYSTEM_SLEEP` under the same condition; `SYSTEM_RESUME` always, on waking. After 15 s without a heartbeat the server records `HEARTBEAT_MISSING` and after 30 s `NETWORK_DISCONNECTED` and the state "Disconnected"; the first heartbeat after waking records `NETWORK_RESTORED` and returns the session to "Writing". The clock is the server's and kept running.
- **Invigilator dashboard:** STANDARD only records locks and sleep: no warning, no alert; the rows are in **Security events** and **Connection history**.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** On Linux the lock events do not exist in Electron; see section 9.

### W-17 Second display (sitting 2)

- **OS and application version:** ______
- **Mechanism:** **DETECTS** the count at the checks, on entering examination mode, and when it changes during the examination. This test also walks through the waiver procedure of section 10.3.
- **Preconditions:** a second display available, with the portal on it. CS002 signed in after `reset-demo`; the examination not yet started.
- **Steps:**
  1. With the second display connected, join and run the checks.
  2. As the instructor: **Extensions and exceptions**, **Grant a waiver**, student CS002, check **Display configuration**, reason "manual platform tests, second display". In the client press **Run checks again** and read the Displays line. Do not press **Continue** yet.
  3. Disconnect the second display. Press **Run checks again**, read the Displays line, then continue to the waiting room.
  4. In the waiting room connect the second display again and put the portal back on it. As the instructor start the examination. Watch the client for 30 seconds. Note which display the examination window takes and what the other one shows.
  5. During the examination disconnect the second display. Note the time. Reconnect it. Note the time.
  6. Leave it connected for W-11 and W-12.
- **Expected:** (1) Displays: **Action needed**, "2 displays connected; 1 permitted"; **Continue** disabled; the server refuses entry. (2) Displays: **Exception granted**; "All mandatory checks passed." (3) Displays: **Passed**, one display; the waiver is not needed. (4) On entry the count is over the limit and is not what the last checks saw (`apply` in `electron/examMode.ts`), so `DISPLAY_CONFIGURATION_CHANGED` is sent, CONFIRMED, details `display_count: 2, permitted: 1`, with the warning "An additional display was detected. Disconnect it." The examination window fills one display; the other shows the desktop and other windows, which stay usable and visible. (5) Disconnecting sends nothing (the count is within the limit). Reconnecting sends the same event and warning. Both arrive **in spite of the waiver**: a waiver covers the checks, not the examination.
- **Invigilator dashboard:** "Checks failed", then the waiver in **Preflight waivers** and in the audit log, then an alert for each display event.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** Not exercised here: a second display that the checks themselves reported and that was let through with a waiver is, by the code, **not** reported again on entry, because the server already has it; that case is covered by a unit test only. The count is all that is known: a mirrored or wireless display that does not change it is invisible.

### W-18 Remote-access and screen-sharing detection

- **OS and application version:** ______
- **Mechanism:** **DETECTS**, by two signals only: the session name of the application's own process, and process names on a fixed list. Section 6.2 has the detail.
- **Preconditions:** part A needs a second computer with a Remote Desktop client and Remote Desktop enabled on the test machine (a system setting: the owner decides). Parts B to D need nothing extra. **Parts C and D come after W-16**, with the session active, Remote Desktop Connection closed since W-19 step 7, and `%TEMP%\anydesk.exe` prepared in W-19 step 3. The tool must be closed beforehand: within one entry into examination mode a tool is reported once, so a copy that was already reported or already seen in this entry would not be reported again.
- **Steps:**
  - **A, Remote Desktop session (checks only).** Sign out of Windows on the test machine. From the second computer connect with Remote Desktop and sign in. In that session start the client, sign in as an unused student, join, read **Remote access**. Then, separately: sign in at the test machine itself, lock it, connect from the second computer to the **same** session, start the client and read the same line.
  - **B, listed tool at the checks.** Done in W-04 step 3 with `mstsc`.
  - **C, listed tool appearing during the examination.** In the examination press Win+R, type `mstsc`, press Enter. Wait 30 seconds. Note the time and what the client shows.
  - **D, name matching only (optional).** In the examination, after part C, press Win+R, type `%TEMP%\anydesk.exe`, press Enter. Wait 30 seconds. This starts an ordinary command prompt under another name; nothing is installed.
  - **Then clear the suspension** as in section 3.7: **Emergency exit**; close Remote Desktop Connection and the renamed command prompt; look at Notepad (W-13 step 5) and at the saved pictures (W-15 step 8); read the events of the sitting so far on the portal; start the timed commands of W-20 part A; **Return to the examination**; **Approve recovery**. Both tools must be closed before the return, or they are reported again on entry and the session is suspended again, as W-19 part A showed.
- **Expected:** **A, fresh sign-in over Remote Desktop:** **Action needed**, "This is a Remote Desktop session. Sign in at the computer itself." (`remoteSession` in `platform/windows.ts`). **A, existing local session taken over:** the code reads `SESSIONNAME` from its own environment; if Windows leaves that variable as `Console` for a session that began locally, the line says "local console session" and the remote session is **not** detected. Record what it says. **C:** within about 20 seconds `REMOTE_ACCESS_INDICATOR`, confidence MEDIUM, details `matched: microsoft_remote_desktop`, with a `reason` that does **not** end "Already running when examination mode was entered."; under STANDARD the session is suspended and the client shows "Your session is suspended". **D:** the same event with `matched: anydesk`, although no AnyDesk exists on the machine: the match is on the name and nothing else. By the same rule a real tool under another name is not found. Because the session is already suspended when D arrives, D is recorded with no further action. **After the clearing:** the window goes full-screen once, no remote-access event is sent, and the session is active.
- **Invigilator dashboard:** A: "Checks failed" and the check row. C and D: an alert, the incident "Remote access indicator", the state "Suspended". After the clearing: "Awaiting recovery", then "Writing".
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run. Part A is Blocked by external requirements without a second computer.
- **Known limitations:** Section 6.2. In particular: the Remote Desktop session itself and the virtual machine are checked before the examination only, and nothing runs those two probes again, not on a later entry and not after a restart; a tool reported once is not reported again in the same entry; the match is on the process name only; browser-based remote control and screen sharing are invisible to the name list. What has changed: a listed tool that is already running when examination mode is entered is now reported on entry unless the checks of this launch had reported it (W-05, W-19).

### W-19 Emergency exit and return

- **OS and application version:** ______
- **Mechanism:** not a protection: the guarantee that a student is never locked in. Leaving is **DETECTED** and returning needs staff. On return the client **DETECTS** again whatever listed tool is still running.
- **Preconditions:** W-06. The session is suspended, as W-05 left it; the emergency exit works from a suspended session and from an active one. Remote Desktop Connection is still open from W-05.
- **Steps, part A (return with the tool still running):**
  1. Press **Emergency exit**. Type a reason. Press **Leave now**. Time from the click to the window being released.
  2. Note: is the taskbar back, can other windows be brought in front, does the window have its normal frame, can it be resized and minimised?
  3. While the window is released: on the portal, as the invigilator, open CS001 and read **Timeline** and **Security events** for W-05 (is there a remote-access event from the start of the examination, and was the session suspended?). For W-18 part D run `Copy-Item $env:SystemRoot\System32\cmd.exe $env:TEMP\anydesk.exe` in PowerShell. **Leave Remote Desktop Connection open.**
  4. In the client press **Return to the examination**. Read the screen.
  5. As the invigilator press **Approve recovery**. Watch the client for 30 seconds. Press **I understand** if a notice asks for it.
- **Steps, part B (return with the tool closed):**
  6. Press **Emergency exit** and **Leave now** again.
  7. Close Remote Desktop Connection. Then, as the last thing before returning, go to Notepad and press Ctrl+A and Ctrl+C: this is the outside text for W-09. Copy nothing after this.
  8. Press **Return to the examination**, then as the invigilator **Approve recovery**. Watch the client for 30 seconds.
- **Expected (`emergencyExit` in `src/exam/runtime.ts`; `leave`, `apply` and `scan` in `electron/examMode.ts`):** (1) The work is saved, the server is told, and the window is released, normally within a second or two. (2) Everything is back to an ordinary window; **You have left the examination** is shown. (4) The examination screen opens **without** full-screen mode, locked with "Waiting for an invigilator"; **Examination mode** shows "Not active". (5) The lock clears and the window goes full-screen again, once, without flicker. This is a new entry, Remote Desktop Connection is still running and the checks never reported it, so it is reported a second time: `REMOTE_ACCESS_INDICATOR` with a `reason` ending "Already running when examination mode was entered.", and the session is suspended again within a few seconds. (8) The window goes full-screen once. Nothing listed is running, so no remote-access event is sent, and the session is active with no lock.
- **Invigilator dashboard:** an alert for `EMERGENCY_EXIT` (CONFIRMED, with the reason) each time; state "Awaiting recovery", then "Writing" on approval. After step 5 a remote-access event and "Suspended". After step 8 "Writing". The timeline shows every change with its reason.
- **Observed:** ______ (part A and part B separately)
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** The release waits for the save (at most four seconds) and for the server's answer (at most five). With a server that neither answers nor refuses the connection, the window can therefore stay restricted for up to about nine seconds after **Leave now**; with the network plainly down it is immediate. The clock keeps running throughout. If the recovery is approved before **Return to the examination** is pressed, step 4 has no "Waiting for an invigilator" screen to read: the client goes straight into examination mode, and by the code the report of step 5 is made in the same way. A tool the checks of this launch did report is not reported again on return.

### W-20 Network disconnection and reconnection

- **OS and application version:** ______
- **Mechanism:** not a protection. Work must survive; the interruption is **DETECTED** by the server as an operational fact.
- **Preconditions:** the release at the end of W-18, with Remote Desktop Connection and the renamed command prompt closed. **With the server on this same machine, switching Wi-Fi off does not interrupt anything**: the client talks to `127.0.0.1`. Part A imitates the outage by stopping the server. Part B is the real thing and needs a second computer.
- **Steps, part A (server outage, one machine):**
  1. While the examination window is released at the end of W-18, open a fourth PowerShell terminal and paste the block below. It waits three minutes, stops whatever listens on port 8000, waits 75 seconds and starts the server again in that terminal. It was written for this document and has not been run.
  2. Go back into the examination. This is the return that ends W-18, not another one: **Return to the examination**, then **Approve recovery**. Type a line of code and wait for **Autosave: Saved**. Then keep typing a new line every few seconds, watching **Connection** and **Autosave**, and note the time of every change until the connection is back and **Autosave** shows **Saved**.
  3. When the window is next gone (after the kill in W-21), read the fourth terminal for the two times it printed, and on the portal read the **Code** section: are the lines typed during the outage there?
  4. In arrangement A none of this is needed: press Ctrl+C in terminal 1 on the second display, wait a minute, press Up and Enter.

  ```powershell
  cd D:\Moawapang\CODE\services\backend
  $env:SECUREC_ENV = 'development'; $env:SECUREC_DEMO_MODE = '1'; $env:SECUREC_AUTO_CREATE_SCHEMA = '1'
  $env:SECUREC_ALLOWED_EMAIL_DOMAINS = ''; $env:SECUREC_DATABASE_URL = 'sqlite:///./.data/securec-manual.sqlite3'
  Start-Sleep -Seconds 180
  Get-NetTCPConnection -LocalPort 8000 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
  Write-Host "server stopped at $(Get-Date -Format T)"
  Start-Sleep -Seconds 75
  Write-Host "server starting at $(Get-Date -Format T)"
  ..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
  ```
- **Steps, part B (real Wi-Fi outage, two machines):** run terminal 1 on a second computer with `--host 0.0.0.0`, build an installer with `provisioning/securec.config.json` containing `{ "serverUrl": "http://<address of that computer>:8000", "allowInsecureHttp": true }`, allow port 8000 through that computer's firewall, then during the examination switch Wi-Fi off for two minutes and on again.
- **Expected (`heartbeat` and `recompute` in `src/exam/runtime.ts`):** **Connection** shows "Reconnecting" and, after three failed heartbeats (within about ten seconds), "Offline". Under the default strict connectivity the editor then locks with "Connection lost". What was typed before the lock is kept on this computer; **Autosave** may pass through "Sending" or "Not saved" and settles on "Saved locally" once the connection is shown as Offline. It never shows "Saved" for text the server does not have. After the server is back, without any action: "Connected", the lock clears, and the text reaches the server. The time remaining has gone down by the length of the outage. **Part B additionally:** the server, which stayed up, records `HEARTBEAT_MISSING` after 15 s and `NETWORK_DISCONNECTED` after 30 s, shows the student as "Unstable" then "Disconnected", and on return records `NETWORK_RESTORED` with the number of seconds offline.
- **Invigilator dashboard:** part A: the portal is down too. Afterwards the session is "Writing". Whether the gap left a record depends on which happens first after the restart, the server's own check of heartbeat ages or the client's first heartbeat: either `NETWORK_DISCONNECTED` followed by `NETWORK_RESTORED`, or nothing at all. Record which. Part B: the rows above; none of them is enforced.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run. Part B is Blocked by external requirements without a second computer.
- **Known limitations:** Part A is a server outage, not a network outage, and must not be reported as the Wi-Fi test. The block stops the server process abruptly, which is acceptable only because this is the manual-test database. Part B has never been attempted in any form; whether the packaged client can talk to a plain-`http` server on another host at all (the page is served from a secure origin) is unknown. The return in step 2 is a new entry into examination mode: a listed tool left running at that moment is reported and the session is suspended before the outage begins, which spoils this test. An interruption of the connection does not cause a new entry, and nothing is scanned again because of it. One path this test does not produce on purpose: a renewal of the sign-in whose answer is lost on the way, so that the server has replaced the token and the client has not heard. The client repeats such a renewal with the same random key and the server recognises the repeat, where before it treated it as a copied token and signed the student out (ADR-028 in `ARCHITECTURAL_DECISIONS.md`). That path is covered by unit tests of the client and by server tests only.

### W-21 Forced closure from Task Manager

- **OS and application version:** ______
- **Mechanism:** not a protection. A killed application must leave nothing restricted. The disappearance is **DETECTED** by missing heartbeats.
- **Preconditions:** W-06, session active and not suspended. Type a line of code and **wait until Autosave shows Saved** (W-23 calls this the first line). Task Manager opens behind the examination window unless its own **Always on top** setting is on: switch that on beforehand (Task Manager, **Settings**), and remember to switch it off afterwards.
- **Steps:**
  1. Keep typing: a new short line every two or three seconds, each one different (number them), right up to the kill. W-23 uses the last ones.
  2. Press Ctrl+Shift+Esc. In **Processes** select **SecureC Exam** and press **End task**. Note the time and the number of the last line typed. If Task Manager cannot be seen or used: press Win+R, type `taskkill /F /T /IM "SecureC Exam.exe"`, press Enter; say in the record which was used.
  3. Look at the screen: taskbar, other windows, anything still on top or full-screen.
  4. Run `Get-Process | Where-Object ProcessName -like 'SecureC*'` and `Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Select-Object ProcessId, ParentProcessId, CommandLine`.
  5. Watch CS001 on the portal for one minute.
- **Expected:** the window vanishes with the process. Nothing stays on top, the taskbar and desktop are normal, capture works again: every restriction was a property of that window and nothing was changed in the operating system. No `SecureC Exam` process remains. The foreground helper (a `powershell.exe` whose command line contains `GetForegroundWindow`) ends by itself when its parent's pipe closes; note whether one is still there after ten seconds. Using Task Manager first produces a focus event (possibly a confirmed switch if it took more than five seconds).
- **Invigilator dashboard:** "Unstable" after about 15 s with `HEARTBEAT_MISSING`; "Disconnected" after about 30 s with `NETWORK_DISCONNECTED`. Both are advisory.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** The server cannot tell a killed application from a lost network until the student comes back (W-22).

### W-22 Authorised recovery after the crash

- **OS and application version:** ______
- **Mechanism:** server-side. **PREVENTS** the student from simply carrying on after a restart.
- **Preconditions:** W-21. No listed tool running (Remote Desktop Connection and the renamed command prompt were closed at the end of W-18).
- **Steps:**
  1. Start **SecureC Exam** again. Sign in as CS001 with the same credential. Enter `DEMO26`, **Join**.
  2. Read the screen. Try to type in the editor. Note **Examination mode** and whether the window is full-screen.
  3. As the invigilator open CS001: read **Timeline** and **Security events**. Press **Approve recovery** with a reason.
  4. Watch the client for 30 seconds. Note the time remaining against what it was before the kill.
  5. Optional, after W-23, and it costs one more suspension to clear: kill the application again (Win+R, `taskkill /F /T /IM "SecureC Exam.exe"`), start `mstsc`, then repeat steps 1 to 4. Afterwards clear the suspension as in section 3.7, closing Remote Desktop Connection.
- **Expected (`join` in `services/backend/app/services/sessions.py`, the branch for a changed launch identifier; `scan` in `electron/examMode.ts`):** (2) The examination screen opens in an ordinary window, locked with "Waiting for an invigilator"; **Examination mode** "Not active"; typing is impossible. (3) The server recorded `APPLICATION_CRASHED` (MEDIUM, "application restarted during the examination") and `SESSION_RECOVERY_REQUESTED`, and the state is "Awaiting recovery". (4) After approval the lock clears and the window enters full-screen mode once. No checks have run in this launch, so on this entry the client reports **every** listed tool that is running and any display over the limit; with nothing listed running, nothing is sent. The deadline is unchanged: the time lost is lost. (5) The same, and this time `REMOTE_ACCESS_INDICATOR` arrives on entry with a `reason` ending "Already running when examination mode was entered.", and the session is suspended.
- **Invigilator dashboard:** the two events of step 3; neither is enforced. State "Awaiting recovery", then "Writing". In step 5 additionally the remote-access event and "Suspended".
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** No preflight runs on recovery, on the same or on another installation. Listed tools and the number of displays are reported on entry (step 4), but **nothing checks again for a virtual machine or a Remote Desktop session**: those two probes belong to the checks before the examination and to nothing else. The invigilator's check of the person and the machine remains the control for them.

### W-23 Code preserved

- **OS and application version:** ______
- **Mechanism:** not a protection. Work must survive a crash.
- **Preconditions:** W-22, at step 2 (before approval) and again after step 4.
- **Steps:**
  1. Before approval: is the first line (saved before the kill) in the editor? Which of the numbered lines typed up to the kill are there? Read **Autosave**.
  2. On the portal, **Code** section for CS001: which lines does the server hold?
  3. After approval: wait ten seconds **without typing**. Read **Autosave** again. Check the portal again.
  4. Add a new line, `// after recovery`, and leave it there. Wait ten seconds. Check **Autosave** and the portal a third time.
  5. Press **Compile** (needs terminal 2). The result does not matter: the request carries the text.
- **Expected:** the first line is there. Of the numbered lines, all are there except possibly the last one or two: the local copy is written every two seconds (`autosave_local_ms`), so up to about two seconds of typing before the kill can be lost. Lines that were on this computer but had not reached the server are sent while the session is still "Awaiting recovery"; the server keeps such a revision as a held copy and does not yet count it as the student's work (`_QUARANTINE_STATES` in `services/backend/app/services/revisions.py`), so in steps 1 and 2 **Autosave** may show "Held" and the portal may still show the older text. **After approval, without any typing,** the client offers that work again (`reofferHeld` in `src/exam/autosave.ts`, called from `applySessionState`), the server accepts it, **Autosave** returns to "Saved" and the portal's **Code** section shows the recovered lines. Step 3 is the test of that. Steps 4 and 5 then only confirm that ordinary saving continues.
- **Invigilator dashboard:** the **Code** section, with the recovered lines after step 3; a held copy may be listed below it. If there was work to recover, an `OFFLINE_REVISIONS_SYNCED` event is expected after step 3 (source `server:revisions`), because the client marks that work as written while not synchronised (`save_revisions` in `services/backend/app/api/v1/sessions.py`); it is recorded and never enforced.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** None known after the fix described here; this test is its first check on a real machine. The observation recorded here earlier was confirmed as a defect by a server test and fixed on both sides: the client now offers recovered work again as soon as the session is active (`reofferHeld`), and the server counts a held copy when the same text is sent again by a session that accepts changes, so the final submission no longer leaves it out (`services/backend/tests/test_readiness_findings.py`).

### W-24 Final submission and receipt

- **OS and application version:** ______
- **Mechanism:** server-side. **PREVENTS** a second or altered submission.
- **Preconditions:** W-23, session active.
- **Steps:**
  1. Press **Final submit**. Read the list. Press **Keep working**.
  2. Press **Final submit**, then **Submit and finish**. Note the time.
  3. Read the receipt. Photograph it.
  4. Open **Session records** below the receipt.
- **Expected:** (1) Each question listed as "answer written" or "no answer written". (2) **Submission received**: "The server has confirmed your submission. Submitted by you." (3) A receipt code of the form `XXXX-XXXX-XXXX`, the submission identifier, the server's time, and per question Submitted or Empty, its size and the start of its SHA-256. (4) The incidents of this sitting with what was done about each.
- **Invigilator dashboard:** state "Submitted"; **Submissions** lists the files; evaluation against the hidden tests follows on the worker.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** Hidden-test results are not shown to the student by design.

### W-25 Release of restrictions

- **OS and application version:** ______
- **Mechanism:** the guarantee of rule 6: examination mode is released on every exit path.
- **Preconditions:** W-24, the receipt on screen. Also to be noted at W-19 step 2 and W-21 step 3; this test collects all three exit paths.
- **Steps:**
  1. Read the line under the receipt.
  2. Is the taskbar visible? Does the window have its frame and buttons? Resize, minimise, maximise and restore it.
  3. Open another application: does it come in front of the client? Is the client still above everything?
  4. Press Win+Shift+S and capture the client's window. Paste into Paint.
  5. Wait three minutes on the receipt screen without touching anything. Does the window return to full-screen?
- **Expected (`leave` in `electron/examMode.ts`):** "Examination mode has ended and monitoring has stopped. You can close the application." The window is an ordinary one again: not full-screen, not on top, resizable, capturable (the capture in step 4 **shows** the receipt). It does not go back to full-screen. The line is displayed after the main process answered the request to leave; it is not a measurement of the window, so step 2 to 4 are the test.
- **Invigilator dashboard:** nothing.
- **Observed:** ______ (for each exit path: submission, emergency exit, forced closure)
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** The remaining exit paths (the page's process dying, the window hanging, automatic finalisation by policy or deadline, sign-in ending) release through the same function but are not exercised by this sequence. Releasing each restriction separately, and not re-entering after the end, are covered by unit tests with a stand-in window only.

### W-26 No monitoring after submission

- **OS and application version:** ______
- **Mechanism:** the privacy limit: nothing runs after the examination.
- **Preconditions:** W-25, the receipt still on screen, the portal open on CS001.
- **Steps:**
  1. Note the number of rows in **Security events** and the time of the newest.
  2. On the test machine: Alt+Tab away and back several times, copy text in Notepad, start and close `mstsc`, lock and unlock. Take five minutes.
  3. Run `Get-CimInstance Win32_Process | Where-Object { $_.ParentProcessId -in (Get-Process 'SecureC Exam').Id } | Select-Object Name, ProcessId, CommandLine`.
  4. Refresh the portal page. Compare with step 1.
  5. Press **Quit** in the client. Run `Get-Process | Where-Object ProcessName -like 'SecureC*'`.
- **Expected:** (3) Only the application's own helper processes (`SecureC Exam.exe` with `--type=` in the command line). No `powershell.exe` and no `tasklist.exe`: the foreground helper and the 20-second scan belong to examination mode and were stopped. (4) No new event and no new heartbeat after the submission. (5) No process.
- **Invigilator dashboard:** **nothing new**. **Last heartbeat** stops advancing at the submission.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** The application keeps running until **Quit** so that the receipt and the session records can be read; in that time it talks to the server only when the student opens **Session records** or records an objection.

### W-27 Uninstall leaves nothing persistent

- **OS and application version:** ______
- **Mechanism:** the privacy limit: nothing persistent on the student's machine.
- **Preconditions:** all sittings done. The client closed.
- **Steps:**
  1. Run `Get-ChildItem "$env:APPDATA\SecureC Exam" -Recurse -File | Select-Object FullName, Length` and keep the list.
  2. **Settings**, **Apps**, **Installed apps**, **SecureC Exam**, **Uninstall**. Note every prompt.
  3. Run `Get-SecureCFootprint | Format-List`.
  4. Look at `%APPDATA%\SecureC Exam`: what is in it?
  5. Delete it (section 3.8 step 2) and run the footprint once more.
  6. Restart Windows, sign in, and run `Get-Process | Where-Object ProcessName -like 'SecureC*'`.
- **Expected:** (2) No administrator prompt. (3) Install folder gone, uninstall entry gone, shortcuts gone, nothing under run-at-login, start-up commands, scheduled tasks or services; `UserData` still `True`. (4) `instance.json` (the random installation identifier), `settings.json` (the server address), Chromium's own profile files, and a `recovery` folder that is **empty or absent for the submitted session**: the local copy of the answers is deleted when the server confirms the submission. A session that ended another way (the killed one, if it was not submitted) may leave its encrypted copy until it has been untouched for 30 days. (5) Everything `False` or empty. (6) Nothing.
- **Invigilator dashboard:** nothing.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Not run
- **Known limitations:** The data folder is left on purpose (`deleteAppDataOnUninstall: false`), so that an accidental uninstall cannot destroy answers that had not reached the server. Students must be told to delete it, and it is the one thing this application leaves behind. Windows' own records of programs that ran (for example prefetch data) are outside the application.

### W-28 Virtual machine

- **OS and application version:** ______
- **Mechanism:** **DETECTS** at the checks, from the hardware identity the system reports.
- **Preconditions:** a Windows guest in VirtualBox, VMware, Hyper-V, Parallels or similar, with the client installed in it. **None is available.**
- **Steps:** in the guest: start the client, sign in, join, read **Virtual machine**. Then repeat on a physical machine that has Hyper-V, WSL2 or Windows Sandbox enabled.
- **Expected (`classifyMachineIdentity` in `platform/detect.ts`):** in the guest, **Action needed**: "This system identifies itself as virtual hardware (…)"; entry refused by the server. On the physical machine with virtualisation features enabled, Passed, with the note that hardware virtualisation in use is normal.
- **Invigilator dashboard:** "Checks failed" and the check row. No `VIRTUALIZATION_INDICATOR` event: the client never sends that category; the finding exists only as a check result.
- **Observed:** ______
- **Evidence:** ______
- **Result:** Blocked by external requirements (no virtual machine)
- **Known limitations:** A guest configured to report physical-looking identity strings is not detected. The host can watch or record a guest from outside and nothing in the guest can tell. Checked at preflight only.

---

## 6. What the Windows implementation does

Written from the code, with the Electron behaviour taken from the type documentation shipped with
the pinned version (`node_modules/electron/electron.d.ts`, Electron 45.5.0). Status of everything
in this section: **Implemented but untested** on a real window, unless a line says otherwise.

### 6.1 Capture exclusion

**What the code does.** On entering examination mode the main process calls
`win.setContentProtection(true)` when the examination's policy asks for it and the platform offers
it (`apply` in `electron/examMode.ts`), and `win.setContentProtection(false)` on leaving (`leave`).
Electron documents that on Windows this "calls `SetWindowDisplayAffinity` with
`WDA_EXCLUDEFROMCAPTURE`", that on Windows 10 version 2004 and later "the window will be removed
from capture entirely", and that "the change takes effect with the next desktop composition, not
when the call returns, so a capture started immediately afterwards can still contain the window".
The client then asks the window whether it reports protection as on (`isContentProtected()`); if it
does not, the result is "unable to verify". That question is answered by Electron, not by trying a
capture.

**What preflight says.** Before the examination the check reports a capability from the Windows
build number alone (19041 or later): the system *can* exclude the window. It does not switch
anything on and does not test anything, and its text now says so. On older builds it reports
"unsupported"; the operating-system check refuses those builds anyway.

**What it covers, if it works as documented.** Software on the same machine that captures through
the operating system's composition: Print Screen, Snipping Tool, the Game Bar, screen recorders,
the screen-share pickers of browsers and conferencing applications, and remote-access tools that
work by capturing the desktop.

**What it does not cover.**

- A phone or camera pointed at the screen, and a person looking at it.
- Capture hardware on the video output (an HDMI capture device, a KVM, a splitter).
- A hypervisor host capturing a guest's display.
- A Remote Desktop session: Electron documents that "a Remote Desktop client still shows the window
  to the remote user".
- Anything that reads the window's content by other means than a screen capture, including a
  modified client.
- The moment between the request and the next composition.
- An examination whose policy switches the feature off.
- Reporting: the server is told neither that exclusion is in force nor that a capture was
  attempted. A screenshot produces no event unless the tool takes focus (then a focus event) or
  its process is on the name list.

It must never be described as preventing screen capture in general.

### 6.2 Remote-access detection

Two signals, and no others.

**Signal 1: the session name, at the checks only.** `remoteSession` in `platform/windows.ts` reads
the environment variable `SESSIONNAME` of the application's own process. A value beginning `RDP-`
gives "confirmed": a Remote Desktop session. `Console` gives a pass. Anything else, including a
missing variable, gives "unable to verify". This runs when preflight runs and never again; it is
not part of the runtime scan. It is a property of how the process was started, so a session that
becomes remote afterwards is not noticed by it. It knows nothing about any other remote-access
product. It has never run inside a remote session.

**Signal 2: process names from a fixed list.** `tasklist /FO CSV /NH` is run at the checks, once
on every entry into examination mode, and then every 20 seconds during the examination
(`RUNTIME_SCAN_MS`). The names are lower-cased, `.exe` is removed, and they are compared on the
laptop with `CATALOGUE` in `platform/processes.ts`. Only the label of a match is reported; the
list itself is discarded. The remote-access entries are:

| Label | Application names matched | Background service names (not a violation alone) | Names taken as "session in progress" |
| --- | --- | --- | --- |
| AnyDesk | `anydesk` | | |
| TeamViewer | `teamviewer`, `teamviewer_desktop` | `teamviewer_service`, `teamviewerd`, `tv_w32`, `tv_x64` | |
| RustDesk | `rustdesk` | | |
| Chrome Remote Desktop | | `remoting_host`, `chrome-remote-desktop-host`, `chrome-remote-desktop` | `remoting_desktop`, `remoting_me2me_host` |
| Microsoft Remote Desktop client | `mstsc`, `msrdc`, `msrdcw`, `microsoft remote desktop`, `windows app` | | |
| Quick Assist | `quickassist` | | |
| VNC | `vncviewer`, `tvnviewer`, `realvnc`, `vnc viewer`, `tigervnc`, `ultravnc` | `vncserver`, `winvnc`, `winvnc4`, `tvnserver`, `x11vnc`, `x0vncserver`, `vncserverui`, `wayvnc` | |
| Parsec | `parsecd`, `parsec` | | |
| Splashtop | `strwinclt`, `splashtop` | `srservice`, `srmanager` | |
| Screen Sharing (macOS) | `screen sharing` | | `screensharingd` |

The screen-sharing and screen-capture entries (Zoom, Teams, Webex, Skype, Discord, Google Meet's
application, OBS, Streamlabs, XSplit, Bandicam, Camtasia, ShareX and a few recorders) work the
same way and are reported as `PROHIBITED_APPLICATION_INDICATOR`.

What each kind of match becomes (`summariseMatches` in the same file): a "session in progress"
name or a running application is a potential violation; a background service alone is "unable to
verify"; nothing matched is a pass that means "none of the listed applications is running" and
nothing more. During the examination a match is sent as `REMOTE_ACCESS_INDICATOR` at confidence
MEDIUM: an indicator, not proof.

**What is reported, and when** (`notePreflight`, `apply` and `scan` in `electron/examMode.ts`).

- *At the checks:* every match, as the result of the Remote access or Prohibited applications
  check. The main process remembers which tools these checks matched and how many displays they
  counted (`runClientPreflight` hands this over through `noteSeen`).
- *On every entry into examination mode* (the start, a return after an emergency exit, an approved
  recovery): every listed tool that is running, **except** one that the last checks of this launch
  had already matched. The reason given ends "Already running when examination mode was
  entered." If the checks could not read the list of programs, or no checks have run since the
  application was started (the case after a restart during the examination), everything listed
  that is running is reported. The same rule applies to displays: a count over the limit is
  reported on entry unless it is the count the last checks saw.
- *During the examination:* a tool that appears, within about 20 seconds.
- Within one entry a tool is reported once. Closing it and starting it again does not produce a
  second report until examination mode has been left and entered again.

Until 2026-11-26 the scan on entry reported nothing, on the assumption that the checks had dealt
with whatever was running; a tool started in the waiting room, or before returning from a crash,
was never reported. That is what the second item replaces.

**How the report on entry reaches the server.** The main process sends its reports to the page as
messages, and the preload keeps nothing for a listener that is not there yet. The page therefore
starts listening (`listen` in `src/exam/runtime.ts`) before it asks for examination mode, whether
the examination screen is opened for a session that is already active (the start from the waiting
room, a late entry) or for one that is waiting for approval. Until 2026-12-01 it started listening
only after its first request to enter had been answered, and a report made during that first
entry was lost. A unit test with a stand-in bridge covers the arrival in the page; the unit tests
of the main process cover what is sent. The two have not been run together: W-05 and W-17 step 4
do that for the first entry, W-19 part A and W-22 for a later one.

**What is not detected.**

- A tool that is not on the list, and any listed tool running under another name.
- Remote control or screen sharing inside a browser tab, and a browser extension.
- Whether a session is actually in progress, for every tool except the two that have a
  session-only process name.
- A Remote Desktop session that begins after the checks, and a virtual machine after the checks:
  those two probes run at the checks and nowhere else, not on a later entry and not after a
  restart.
- A listed tool that the checks reported and staff let through: it is not reported again on entry.
- A background service that is present with no application open, on entry and during the
  examination: services are left out of both scans.
- A tool that was reported once, closed and started again in the same entry.
- A process hidden from an unprivileged `tasklist`.
- Hardware: a KVM-over-IP device, or anything between the laptop and its screen and keyboard.

The application never closes another program. It must never be described as preventing remote
access.

### 6.3 Application switching

A loss of focus is noticed from the window's own `blur` event. While focus is away, a helper
process (Windows PowerShell, started when examination mode is entered and stopped when it is left)
answers "which window is in the foreground" with the owning process name and the window class,
using `GetForegroundWindow`, `GetWindowThreadProcessId` and `GetClassName`. It never reads a window
title. Samples are taken 250 ms after the loss, at the confirmation time (1.5 s by default) and
then every second. `security/focusClassifier.ts` turns them into a category. Nothing stops the
switch itself; the window staying on top is the only thing between the student and the other
application's window, and that is untested.

### 6.4 Paste and drop

Listeners on the document, in the capture phase, cancel `paste`, `drop`, the paste-like
`beforeinput` types, `contextmenu` and middle-click before the editor sees them. The clipboard is
never read except, inside a cancelled paste event, to count the length of the text it carried.
Copying inside the examination writes a random marker and an empty text to the clipboard and keeps
the real text in memory; a paste whose clipboard still carries that marker inserts the remembered
text. All of this has been exercised only with constructed events.

### 6.5 Entering and leaving

Entering applies, in this order: capture exclusion, not minimisable, not maximisable, not
resizable, always on top at the `screen-saver` level, kiosk, focus. The client then waits up to
two seconds for the window to report kiosk mode and says "Active, not full screen" if it does not.
On every entry it also counts the displays and scans the running programs once, and reports what
the checks of this launch had not reported (section 6.2).
Leaving withdraws each of them and removes every observer. `leave()` is called on final
submission, on emergency exit, when the server ends the session, when sign-in ends, when the
page's process dies, when the window stops responding, when the window closes and when the
application quits. A killed process takes its window with it; nothing was changed in the operating
system, so there is nothing to undo.

### 6.6 Defects fixed while preparing these tests

The first seven rows were found by reading the code while this document was written. Each has a
unit test that fails without the fix (checked by removing each fix in turn). The eighth and ninth
were made later on 2026-11-26, after tests W-23 and W-05 of this document had described them as
gaps. The tenth was made on 2026-12-01, after this document had recorded it as a doubt about the
ninth. These three have unit tests; whether those fail without the fix was not checked for this
document. None of the ten has been observed or confirmed in the real application; the manual test
named is where that happens. After all ten the client's unit tests passed (180 in 7 files) and
the end-to-end suite was run again (2 passed), on Windows 11 build 26200 on 2026-12-01; the
installer identified in section 1 was built from that source.

| Where | What was wrong | Manual test |
| --- | --- | --- |
| `electron/main.ts`, `electron/lockdown.ts`, new `electron/serverCheck.ts` | The client's request filter cancelled the client's own health check of a server address being entered, so an installation without a provisioned address could never be given one | W-02 |
| `electron/examMode.ts`, `leave()` | All release calls shared one `try`: if one failed, the rest were skipped and those restrictions stayed | W-25 |
| `electron/examMode.ts`, `enter()`; `src/exam/runtime.ts` | Two requests to enter at the same time (a heartbeat and a socket message, likely just after a recovery is approved) released and re-applied the window and left duplicate observers, a second helper process and a second timer | W-19, W-22 |
| `electron/examMode.ts`, `enter()` | A release that arrived while entry was still in progress did not stop the entry, which went on to install observers, the helper and the timer after the release | W-19 |
| `src/exam/runtime.ts` | A late answer to a request made before the end (a heartbeat overtaken by the submission) could put the window back into examination mode on the receipt screen and restart the heartbeat | W-25, W-26 |
| `src/exam/runtime.ts`, `src/exam/eventQueue.ts` | After a focus loss the editor stayed locked for good, and **Continue the examination** did nothing, if the server answered the report as a duplicate (its first answer having been lost) or refused it | W-20 |
| `electron/examMode.ts`, `contentProtectionSupport` | The checks said "The examination window is excluded from screen capture" before anything had been applied, and also when the policy switched the feature off. On macOS the check was reported as a pass although the application cannot tell | W-04, W-06 |
| `src/exam/autosave.ts` (`reofferHeld`), `src/exam/runtime.ts` (`appliedState`) | Work recovered from the laptop after a crash was sent while the session awaited recovery, kept by the server as a held copy, and then not offered again once the recovery was approved; it reached the server only with the next edit, run or submission. It is now offered again as soon as the session is active | W-23 |
| `electron/examMode.ts` (`notePreflight`, `apply`, `scan`), `electron/preflight.ts` (`noteSeen`), `electron/main.ts` | The first scan on entering examination mode reported nothing, so a listed tool started after the checks (in the waiting room, or before returning from a crash or an emergency exit) was never reported, and neither was a display connected after the checks. The main process now reports on entry whatever the checks of this launch had not reported. Covered by 6 tests in `tests/unit/examMode.test.ts` and 1 in `tests/unit/mainProcess.test.ts`, all on the main-process side | W-05, W-17, W-19, W-22 |
| `src/exam/runtime.ts` (`start`, new `listen`) | The page started listening for the main process's reports only after its first request to enter examination mode had been answered. What the main process found during that entry (the report of the row above, at the start of the examination and at a late entry) was sent to a page that was not listening yet, and lost. The page now listens before it asks. Covered by the test "reports to the server what the main process finds while examination mode is being entered" in `tests/unit/examRuntime.test.ts`, with a stand-in bridge and a stand-in server | W-05, W-17 |

Three changes were made on the server on 2026-11-26, with tests in
`services/backend/tests/test_readiness_findings.py`; they are listed here because this document
described what they replace:

- A copy held while the session awaited recovery now counts when the same text is sent again by a
  session that accepts changes, so a final submission no longer leaves recovered work out.
- A preflight pass is cleared when the student joins from another launch or another installation
  before the start; entering the waiting room then answers `PREFLIGHT_REQUIRED` until the checks
  have passed again (section 10.4).
- A repeated event report is answered with its category. The client no longer depends on that
  (sixth row above), so the two changes do not rely on each other.

One further change, made late on 2026-11-26 in the client (`src/api/client.ts`), in the portal and
on the server, is not a row above because no test in this document reaches it on purpose: a
renewal of the sign-in that got no answer is repeated with the same random key, and the server
recognises the repeat. Before, the repeat looked like a copied token and the student was signed
out and released from examination mode by a network fault (ADR-028 in
`ARCHITECTURAL_DECISIONS.md`). It is covered by a unit test of the client ("repeats a renewal whose
answer was lost with the same key, and uses a new key for the next renewal" in
`tests/unit/clientLogic.test.ts`) and by server tests in `services/backend/tests/test_auth.py`,
and by nothing else: the outage in the end-to-end suite cancels requests inside the client, so no
answer is ever lost there.

---

## 7. macOS template

No macOS build exists and the adapter (`platform/macos.ts`) has never executed. Every row is
**Blocked by external requirements**, for both hardware types: on 2026-11-26 the project owner
postponed macOS testing and development until a Mac is available. Nothing has been run, so every
row is also untested. Build and prerequisites: `docs/PACKAGING_GUIDE.md`. Run the
tests in the order given in section 3.7, using the same fields, and number them M-xx. "Expected" below is
the design only.

| ID | Test | Apple Silicon | Intel | What the code is written to do on macOS, and what differs from Windows |
| --- | --- | --- | --- | --- |
| M-01 | Installation from the DMG | Blocked by external requirements | Blocked by external requirements | Unsigned or un-notarised builds are refused by Gatekeeper; a signed and notarised build is a precondition, not something to work around |
| M-02 | Start-up and server address | Blocked by external requirements | Blocked by external requirements | As W-02. A menu bar with an Edit menu exists on macOS so that copy and paste events are raised at all |
| M-03 | Sign-in | Blocked by external requirements | Blocked by external requirements | As W-03 |
| M-04 | Preflight | Blocked by external requirements | Blocked by external requirements | Operating system from `sw_vers` (macOS 12 or later). Virtual machine from `sysctl kern.hv_vmm_present`. Remote access: always "unable to verify" for the session. Screen-capture protection: "unable to verify", never a pass |
| M-05 | Tool started in the waiting room | Blocked by external requirements | Blocked by external requirements | As W-05 |
| M-06 | Real full-screen mode | Blocked by external requirements | Blocked by external requirements | Electron kiosk mode on macOS is expected to hide the Dock and the menu bar and to disable switching between applications. If that holds, switching is prevented, which is stronger than Windows. Unverified |
| M-07 | Cmd+Tab | Blocked by external requirements | Blocked by external requirements | Foreground application from `lsappinfo`. Whether Cmd+Tab works at all in kiosk mode is the first thing to record |
| M-08 | Mission Control, Spotlight, Notification Centre, Force Quit (Cmd+Option+Esc) | Blocked by external requirements | Blocked by external requirements | Classified as system surfaces by bundle identifier |
| M-09 | External paste from TextEdit (Cmd+V) | Blocked by external requirements | Blocked by external requirements | As W-09, mechanism `cmd+v`; also Edit, Paste from the menu bar if it is reachable |
| M-10 | Context-menu paste | Blocked by external requirements | Blocked by external requirements | As W-10; also Control-click |
| M-11 | Drag-and-drop of text | Blocked by external requirements | Blocked by external requirements | As W-11 |
| M-12 | Drag-and-drop of a file | Blocked by external requirements | Blocked by external requirements | As W-12 |
| M-13 | Internal copy and paste | Blocked by external requirements | Blocked by external requirements | As W-13 |
| M-14 | Closing the window (Cmd+Q, Cmd+W, the red button) | Blocked by external requirements | Blocked by external requirements | Cmd+Q and the application menu's Quit go through the same refusal as Alt+F4 |
| M-15 | Capture exclusion (Cmd+Shift+3, 4, 5; QuickTime; a screen-share picker) | Blocked by external requirements | Blocked by external requirements | The window is marked `NSWindowSharingNone`. Electron documents that applications using ScreenCaptureKit "will capture your window despite" it. Expect the window to be **visible** in captures on current macOS; record per tool |
| M-16 | Lock, sleep, resume | Blocked by external requirements | Blocked by external requirements | As W-16 |
| M-17 | Second display, Sidecar, AirPlay mirroring | Blocked by external requirements | Blocked by external requirements | Count only. Mirroring may not change the count |
| M-18 | Remote access (Screen Sharing, a listed tool, a renamed process) | Blocked by external requirements | Blocked by external requirements | Session: unable to verify. `screensharingd` is on the list as a session-in-progress name |
| M-19 | Emergency exit and return | Blocked by external requirements | Blocked by external requirements | As W-19. The Dock and menu bar must come back |
| M-20 | Network disconnection | Blocked by external requirements | Blocked by external requirements | As W-20 |
| M-21 | Forced closure (Force Quit, `kill -9`) | Blocked by external requirements | Blocked by external requirements | The Dock, menu bar and application switching must come back by themselves. This is the test that matters most on macOS: kiosk mode changes presentation options of the session |
| M-22 | Authorised recovery | Blocked by external requirements | Blocked by external requirements | As W-22 |
| M-23 | Code preserved | Blocked by external requirements | Blocked by external requirements | Recovery copies encrypted through the Keychain; note any Keychain prompt |
| M-24 | Submission and receipt | Blocked by external requirements | Blocked by external requirements | As W-24 |
| M-25 | Release of restrictions | Blocked by external requirements | Blocked by external requirements | As W-25 |
| M-26 | No monitoring afterwards | Blocked by external requirements | Blocked by external requirements | No `lsappinfo` or `ps` children after submission |
| M-27 | Removal (drag to Bin) | Blocked by external requirements | Blocked by external requirements | `~/Library/Application Support/SecureC Exam` remains and must be deleted by hand; check for Keychain entries and login items |
| M-28 | Virtual machine | Blocked by external requirements | Blocked by external requirements | As W-28 |
| M-29 | Privacy prompts | Blocked by external requirements | Blocked by external requirements | The application is written to need no Accessibility, Screen Recording or Full Disk Access permission. Any prompt is a finding |

## 8. Ubuntu template

No Linux package exists and the adapter (`platform/linux.ts`) has never executed. Every row is
**Untested**, for both session types. The package is the same for X11 and Wayland; the session
type is read at run time. Number the tests U-xx.

| ID | Test | X11 | Wayland | What the code is written to do, and what differs |
| --- | --- | --- | --- | --- |
| U-01 | Installation (`.deb` with `apt`, and the AppImage) | Untested | Untested | The dependency list in `electron-builder.yml` was written from Electron's usual needs and never checked against a distribution. Installing the DEB needs administrator rights; by electron-builder's default scripts it adds a link under `/usr/bin` and, on Ubuntu 24.04 and later, an AppArmor profile under `/etc/apparmor.d/`. Record what is added (`dpkg -L`, `ls /etc/apparmor.d`). The AppImage adds nothing and may refuse to start where unprivileged user namespaces are restricted |
| U-02 | Start-up and server address | Untested | Untested | As W-02 |
| U-03 | Sign-in | Untested | Untested | As W-03 |
| U-04 | Preflight | Untested | Untested | Operating system from `/etc/os-release`: Ubuntu, Debian and Fedora pass, any other distribution is "unable to verify", which blocks under the default policy. Foreground application: needs `xprop` on X11; unsupported on Wayland. Screen-capture protection: unsupported. Recovery storage says when no keyring is available and the copy is unencrypted |
| U-05 | Tool started in the waiting room | Untested | Untested | As W-05 |
| U-06 | Real full-screen mode | Untested | Untested | Kiosk. Electron documents `setAlwaysOnTop` as "not supported on Wayland": expect the window **not** to stay on top there |
| U-07 | Alt+Tab, Super | Untested | Untested | X11: foreground window class from `xprop`. Wayland: the compositor does not say what has focus, so every loss is `EXAM_FOCUS_LOST` at MEDIUM with classification `unknown` and can never be a confirmed switch |
| U-08 | Activities overview, notifications, the lock screen shortcut | Untested | Untested | Shell surfaces classified by window class on X11 only |
| U-09 | External paste from a text editor (Ctrl+V, Shift+Insert) | Untested | Untested | As W-09 |
| U-10 | Context-menu paste | Untested | Untested | As W-10 |
| U-11 | Middle-click paste of the primary selection | Untested | Untested | Linux only. Select text in another application, middle-click in the editor. Written to be blocked; mechanism `middle-click` |
| U-12 | Drag-and-drop of text and of a file | Untested | Untested | As W-11, W-12 |
| U-13 | Internal copy and paste | Untested | Untested | As W-13 |
| U-14 | Closing the window | Untested | Untested | As W-14. Electron documents that `setClosable` "does nothing" on Linux; the refusal comes from the close handler |
| U-15 | Capture (PrtScn, the GNOME screenshot and recording tools, a screen-share portal) | Untested | Untested | **Unsupported: the window is expected to be fully visible in every capture** |
| U-16 | Lock, sleep, resume | Untested | Untested | Electron's lock and unlock events exist on macOS and Windows only: a lock cannot be reported as such; sleep and resume can |
| U-17 | Second display | Untested | Untested | Count only |
| U-18 | Remote access (xrdp, SSH with X forwarding, a listed tool, GNOME Remote Desktop) | Untested | Untested | xrdp by environment variable; forwarded display by `SSH_CONNECTION` and `DISPLAY`; otherwise "unable to verify". GNOME's built-in remote desktop is not on the name list |
| U-19 | Emergency exit and return | Untested | Untested | As W-19 |
| U-20 | Network disconnection | Untested | Untested | As W-20 |
| U-21 | Forced closure (`kill -9`, System Monitor) | Untested | Untested | As W-21 |
| U-22 | Authorised recovery | Untested | Untested | As W-22 |
| U-23 | Code preserved | Untested | Untested | With and without a keyring (GNOME Keyring unlocked, and a session with none) |
| U-24 | Submission and receipt | Untested | Untested | As W-24 |
| U-25 | Release of restrictions | Untested | Untested | As W-25 |
| U-26 | No monitoring afterwards | Untested | Untested | No `xprop` or `ps` children after submission |
| U-27 | Removal (`apt remove`; deleting the AppImage) | Untested | Untested | `~/.config/SecureC Exam` remains; check for a desktop entry, autostart entries and keyring items, and that the link under `/usr/bin` and the AppArmor profile are gone and unloaded |
| U-28 | Virtual machine | Untested | Untested | `systemd-detect-virt`, then DMI |

---

## 9. Physical-device validation matrix

Two tables. The first is what has been **observed on real hardware**. The second is what the code
is **designed** to do. Only the first is evidence.

### 9.1 Observed

Each cell is one of: Prevented, Detected, Partially detected, Unsupported, Untested. "Unsupported"
is used only where the code does not attempt the protection on that platform, so there is nothing
to observe; it is taken from the code. Everything else is **Untested** until the named test has
been run on that platform and recorded in section 12.

| Protection | Windows 11 | Windows 10 | macOS arm64 | macOS x64 | Ubuntu X11 | Ubuntu Wayland | Test |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Application switching | Untested | Untested | Untested | Untested | Untested | Untested | W-07, W-08 |
| Which application took focus | Untested | Untested | Untested | Untested | Untested | Unsupported | W-07 |
| Examination window stays on top | Untested | Untested | Untested | Untested | Untested | Unsupported | W-06 |
| External paste (keyboard) | Untested | Untested | Untested | Untested | Untested | Untested | W-09 |
| Context-menu paste | Untested | Untested | Untested | Untested | Untested | Untested | W-10 |
| Middle-click paste | Unsupported | Unsupported | Unsupported | Unsupported | Untested | Untested | U-11 |
| Drag-and-drop of text | Untested | Untested | Untested | Untested | Untested | Untested | W-11 |
| Drag-and-drop of a file | Untested | Untested | Untested | Untested | Untested | Untested | W-12 |
| Copying examination text out | Untested | Untested | Untested | Untested | Untested | Untested | W-13 |
| Screen capture by software on the same machine | Untested | Untested | Untested | Untested | Unsupported | Unsupported | W-15 |
| Screen capture by camera, capture hardware or a hypervisor host | Unsupported | Unsupported | Unsupported | Unsupported | Unsupported | Unsupported | none |
| Remote Desktop style session | Untested | Untested | Unsupported | Unsupported | Untested | Untested | W-18 A |
| Remote-access tools on the name list: at the checks, on entry, and when they appear | Untested | Untested | Untested | Untested | Untested | Untested | W-04, W-05, W-19 A, W-18 C, W-22 |
| Remote-access tools not on the list, renamed, or in a browser | Unsupported | Unsupported | Unsupported | Unsupported | Unsupported | Unsupported | W-18 D |
| Screen-sharing and recording tools on the name list | Untested | Untested | Untested | Untested | Untested | Untested | W-04, W-18 |
| Virtual machine (at the checks only) | Untested | Untested | Untested | Untested | Untested | Untested | W-28 |
| Second display: at the checks, on entry, and on a change | Untested | Untested | Untested | Untested | Untested | Untested | W-17 |
| Window closing | Untested | Untested | Untested | Untested | Untested | Untested | W-14 |
| Process termination | Untested | Untested | Untested | Untested | Untested | Untested | W-21, W-22 |
| Screen lock | Untested | Untested | Untested | Untested | Unsupported | Unsupported | W-16 |
| Sleep and resume | Untested | Untested | Untested | Untested | Untested | Untested | W-16 |
| Network loss | Untested | Untested | Untested | Untested | Untested | Untested | W-20 |
| Release of every restriction on exit | Untested | Untested | Untested | Untested | Untested | Untested | W-19, W-21, W-25 |
| Nothing running after submission | Untested | Untested | Untested | Untested | Untested | Untested | W-26 |
| Nothing persistent after removal | Untested | Untested | Untested | Untested | Untested | Untested | W-27 |

"Windows 10" has no machine: every Windows 10 cell is Blocked by external requirements as well as
Untested.

Both macOS columns are Blocked by external requirements as well as Untested: on 2026-11-26 the
project owner postponed macOS testing and development until a Mac is available. The cells keep
the five words of this table so that they can be filled in later.

The row for a Remote Desktop style session covers the checks before the examination only; nothing
looks for one after that, on any platform.

### 9.2 Designed as

What the code is written to do. Read "designed to" in front of every cell. None of it has been
seen on a real examination window.

| Protection | Windows 10 (2004+) and 11 | macOS 12+ | Ubuntu X11 | Ubuntu Wayland |
| --- | --- | --- | --- | --- |
| Application switching | Detected. Not prevented | Prevented while in kiosk mode, if Electron's kiosk behaves as documented; detected otherwise | Detected | Partially detected: a loss of focus is seen, never what took it |
| Which application took focus | Detected (process name and window class) | Detected (`lsappinfo`) | Detected when `xprop` is installed | Unsupported |
| Window stays on top | Prevented from being covered, single display | The same | The same | Unsupported (Electron: not supported on Wayland) |
| External paste | Prevented and detected | The same | The same | The same |
| Context-menu paste | Prevented. Not reported | The same | The same | The same |
| Drag-and-drop | Prevented. Reporting uncertain (W-11) | The same | The same | The same |
| Copying text out | Prevented | The same | The same | The same |
| Software screen capture | Prevented for capture through the operating system, within the limits of section 6.1 | Not relied on: reported as unable to verify | Unsupported | Unsupported |
| Capture by camera, hardware, hypervisor host | Unsupported | Unsupported | Unsupported | Unsupported |
| Remote session | Partially detected: at the checks only, from one environment variable | Unsupported (reported as unable to verify) | Partially detected: xrdp and forwarded displays, at the checks only | The same |
| Listed remote-access tools | Partially detected, by name: at the checks, on every entry into examination mode (unless the checks of that launch had reported the tool), and when one appears during the examination. Once per entry | The same | The same | The same |
| Unlisted or renamed tools, browser sharing | Unsupported | Unsupported | Unsupported | Unsupported |
| Virtual machine | Detected at the checks only | Detected at the checks only | Detected at the checks only | Detected at the checks only |
| Second display | Detected at the checks, on entry (unless the checks saw the same count) and on a change | The same | The same | The same |
| Window closing | Prevented during the examination (turned into the emergency exit) | The same | The same | The same |
| Process termination | Detected by missing heartbeats; return needs staff | The same | The same | The same |
| Screen lock | Partially detected: only with a loss of focus | The same | Unsupported | Unsupported |
| Sleep and resume | Detected | Detected | Detected | Detected |

Nothing in this system prevents screen capture or remote access in general, on any platform.

---

## 10. Preflight policy: what the server enforces

Read from `apps/student-desktop/electron/preflight.ts`, `apps/student-desktop/src/app/controller.ts`
and, on the server, `services/backend/app/services/preflight.py`, `policy.py`, `sessions.py`,
`state_machine.py`, `app/api/v1/exams.py`, `app/api/v1/staff.py` and
`app/security/permissions.py`. The server code was read, not changed and not run for this
document; its tests are in `services/backend/tests/test_preflight_and_misc.py` and their last
recorded run is in `docs/TESTING_REPORT.md`. Server files were being changed by other work on the
day this was written (2026-11-26), so functions are named here and line numbers are not given.

### 10.1 The server decides

- The client only reports. Each check is one of six statuses; a check that throws is reported as
  "unable to verify" (`guarded` in `electron/preflight.ts`).
- The server evaluates the report (`evaluate` in `preflight.py`), stores every result, and records
  the time of a pass only when nothing failed (`submit_preflight` in `sessions.py`). A failure
  moves the session to `PREFLIGHT_FAILED`.
- Entry is refused without a pass: `enter_waiting_room` in `sessions.py` answers
  `409 PREFLIGHT_REQUIRED` unless a pass exists that is at most 900 seconds old
  (`preflight_validity_seconds` in `core/config.py`).
- There is no other way in. A session reaches `EXAM_ACTIVE` for the first time only from
  `WAITING_ROOM` (`TRANSITIONS` in `state_machine.py`), and the only code that moves a session to
  `WAITING_ROOM` is `enter_waiting_room`.
- A check the client leaves out is "unable to verify", not a pass (`evaluate`: "A check the client
  did not report is unknown, not passed").

So: **yes, a student whose platform fails a mandatory check is refused by the server**, not merely
by the screen. The button being disabled in the client is a courtesy.

### 10.2 "Mandatory" has two strengths

The outcome of each check, from the loop at the end of `evaluate` in `preflight.py`:

| Reported status | Check is mandatory **and** in "must be verified" | Check is mandatory only | Check is advisory |
| --- | --- | --- | --- |
| Supported and active | Pass | Pass | Pass |
| Potential violation, confirmed condition | **Refused** | **Refused** | Warning |
| Unsupported, unable to verify, permission unavailable, or not reported | **Refused** | Admitted, shown as "Could not be verified" | Shown as "Could not be verified" |

The default lists (`DEFAULT_MANDATORY_CHECKS` and `DEFAULT_VERIFIED_CHECKS` in `policy.py`):

| Check | Mandatory | Must be verified | A platform that cannot determine it is |
| --- | --- | --- | --- |
| Operating system | Yes | Yes | Refused |
| Server connection | Yes | Yes | Refused |
| Clock | Yes | Yes | Refused |
| Examination window | Yes | Yes | Refused |
| Focus monitoring | Yes | Yes | Refused |
| Paste protection | Yes | Yes | Refused |
| Local recovery storage | Yes | Yes | Refused |
| Virtual machine | Yes | No | **Admitted** |
| Remote access | Yes | No | **Admitted** |
| Prohibited applications | Yes | No | **Admitted** |
| Displays | Yes | No | **Admitted** |
| Foreground application, screen-capture protection, disk space, accessibility | No | No | Admitted |

This is deliberate (the comment above `DEFAULT_VERIFIED_CHECKS`: "The others block only on a
detected violation, because some platforms cannot verify them"), and it has a
consequence that the word "mandatory" hides: for the four checks in the middle, a platform that
cannot answer is let in. On macOS the remote-session probe always answers "unable to verify"; on
Linux it does too, unless it recognises xrdp or a display forwarded over SSH. So on those
platforms **Remote access is never a pass, and it blocks only when one of those or a listed
process is found**. An instructor who wants those four to block must tick **Must be verified** for
them on the **Policy** tab, and then every macOS student and most Linux students need a waiver or
the laboratory.

### 10.3 Waivers

- A waiver is one row for one examination, one student and one check
  (`PreflightException` in `models/exam.py`). It turns a refusal into "Exception granted" for that
  check only (`evaluate`: a waiver applies only to an outcome of `FAIL`) and never changes the
  policy for anyone else.
- It is granted on the portal under **Extensions and exceptions**, **Preflight waivers**, **Grant
  a waiver** (student, **Check to waive**, **Reason**), then the student presses **Run checks
  again**. Only checks performed by the client can be waived (`exception_grant` in `exams.py`
  answers `CHECK_NOT_WAIVABLE` otherwise).
- **Who can grant one:** `exception_grant` requires the right to manage the examination
  (`Cap.MANAGE_EXAM`). That is the instructor who created it or teaches the course, a
  co-instructor, or a system administrator. **An invigilator cannot** (`INVIGILATOR_CAPS` in
  `permissions.py` does not contain it); an invigilator can read the list.
- Every grant is written to the audit log with the check and the reason.
- A waiver has no expiry and there is no way to withdraw one through the application; it lasts
  until the examination's records are deleted by the retention job.
- A waiver covers the checks only. What the waived checks themselves reported is not reported a
  second time when examination mode is entered: a second display, or a listed tool, that the
  checks saw and staff let through produces no event on entry. Anything that differs from what
  the checks saw is reported and enforced like for anyone else: a display connected after the
  checks, a display disconnected and connected again during the examination, a listed tool that
  the checks did not see.

### 10.4 Gaps

Stated exactly. The second was closed on the server on 2026-11-26 and the third was narrowed in
the client the same day; the others stand.

1. **The statuses are the client's word.** The server re-derives only the display count and the
   clock offset from the numbers the client sends. A modified client can report a pass for
   anything. This is acknowledged in `docs/THREAT_MODEL.md`.
2. **Closed: a pass is now tied to the launch that produced it.** Before, a session still in
   `PREFLIGHT_PENDING` with a recorded pass kept that pass when the student joined again from
   another launch or another installation, and for up to 900 seconds a client that skipped the
   checks could enter on it. `join` in `sessions.py` now clears `preflight_passed_at` whenever the
   launch or the installation differs and the examination has not started for that student;
   entering the waiting room then answers `PREFLIGHT_REQUIRED` until the checks have passed
   again (`test_a_preflight_pass_does_not_carry_over_to_another_launch_before_the_start` in
   `services/backend/tests/test_readiness_findings.py`; read, not run for this document).
3. **No preflight runs after the start.** Approving a recovery returns the session to
   `EXAM_ACTIVE` with no checks (`approve_recovery` in `api/v1/staff.py`), on the same or on a
   different installation (`join`, the branch for a different application instance). Since
   2026-11-26 the client reports, each time it enters examination mode, the listed tools that are
   running and a display count over the limit (section 6.2). It
   does **not** look again for a virtual machine or a Remote Desktop session: those two probes run
   at the checks and nowhere else. For them the invigilator's inspection is the only control at
   that point.
4. **The interface says the wrong person.** The client's assistance text and
   `docs/STUDENT_GUIDE.md` say an invigilator can grant an exception. The server lets only those
   who manage the examination do so.

---

## 11. Supervised laboratory arrangement

For students whose own computer cannot satisfy a mandatory requirement, and, until sections 7 and
8 have been run, for **every** student on macOS or Linux in a graded examination. On macOS the
client is Blocked by external requirements: the project owner postponed macOS testing and
development on 2026-11-26 until a Mac is available. On Linux it is Implemented but untested.

### 11.1 Who is sent to the laboratory

Decide from the practice examination, not on the day. On the portal, **Monitor** shows "Checks
failed"; the student's page lists the failed check under **Pre-examination checks**.

| Finding | Laboratory, or waiver on the student's own machine? |
| --- | --- |
| Operating system not supported, too old, or a Linux distribution the client does not recognise | Laboratory |
| The application reports "This operating system is not supported" at start | Laboratory |
| Virtual machine, and the student has no physical machine | Laboratory. Never a waiver |
| Remote Desktop session | Neither: sign in at the machine itself |
| Examination window, focus monitoring or paste protection cannot be verified | Laboratory |
| Local recovery storage cannot be written | Laboratory, unless fixing the profile solves it |
| macOS or Linux, any result | Laboratory, until that platform has been validated |
| A second display or an assistive tool the student is entitled to | Waiver (11.3), with the accommodation on file |
| A background service of a remote-access product that the student cannot remove (for example managed by an employer) | Not blocking by default. If the policy was tightened, a waiver only after staff have seen the machine |

### 11.2 The laboratory machines

- Institution-owned computers running **the Windows build on which the Windows sequence of section
  5 was passed**, at the same update level, with the installer whose SHA-256 is in section 12.
  Today that sentence names nothing: no build has passed.
- One display each. No conferencing, recording or remote-management tool that is on the list in
  section 6.2 running in the student's session. If the institution's own management agent is on
  that list, deal with it in the image, not with waivers on the day.
- A standard user account per seat. The client installed for that account, or in the image, and
  provisioned with the institution's server address.
- The same server, the same examination, the same policy and the same invigilation as everyone
  else. The laboratory changes the machine, not the rules.
- Run W-04 on each machine before the examination and keep the result.

### 11.3 Procedure on the day

1. The student signs in on the laboratory machine. Their credential is tied to the first
   installation that used it, so a student who used it on their own laptop needs a new one: on the
   **Roster** tab, a member of staff who manages the examination or may authorise recovery issues
   it. The new credential releases the old binding.
2. The checks run on the laboratory machine like anywhere else. No waiver should be needed; if a
   check fails there, the machine is wrong and the student moves to another seat.
3. If a waiver is needed after all (11.1, last two rows), the invigilator does not grant it. The
   invigilator records the facts and asks the instructor or a system administrator, who grants it
   under **Extensions and exceptions** with a reason that would make sense to an auditor a year
   later, for example "second display, accommodation ref. 2026-114, seen by I. Invigilator".
4. The student presses **Run checks again** and continues.
5. What a waiver does afterwards (section 10.3): the waived condition, as the checks reported it,
   produces no event when the examination starts. A change does: a waived second display that is
   unplugged and connected again during the examination raises the display warning like for
   anyone else. Tell the student to leave the arrangement as it was when the checks ran.

### 11.4 What the invigilator records

On paper or in the institution's own incident form, for each student moved or waived:

- name, roll number and the session code shown in the client;
- the date and time, and the examination;
- the check that failed, its status and the text shown, copied from the student's screen;
- the student's own machine: make, operating system and version;
- the decision: laboratory seat number, or waiver, or neither;
- for a waiver: the check, the reason, who approved it and at what time;
- for the laboratory: the machine's name or asset number, and that its checks passed;
- time lost, and whether additional time was granted (**Extensions and exceptions**);
- the invigilator's name and signature.

The portal keeps its own record: the check results under **Pre-examination checks**, the waiver
under **Preflight waivers**, the new credential and the waiver in the audit log. The paper record
exists because the portal does not hold the reasoning of the person in the room.

---

## 12. Results log

Fill in as tests are run. Do not change a row to anything but "Not run" without a date and a name.

| Field | Value |
| --- | --- |
| Tester | |
| Date | |
| Machine (make, model) | |
| Windows edition, version, build (`winver`) | |
| Displays | |
| Installer SHA-256 (section 3.2) | |
| Installer build time | |
| Server | development configuration, SQLite, demonstration data |
| Policy | STANDARD. Departures from the defaults (section 3.5): warnings before suspension raised from 2 to 20 for sitting 1; CS001 given 180 additional minutes. Any other change: ______ |
| End-to-end suite on the source the installer was built from | 2 passed on 2026-12-01 for the build in section 1. If you rebuilt: ______ |

| ID | Test | Result | Date | Notes |
| --- | --- | --- | --- | --- |
| W-01 | Installer installation | Not run | | |
| W-02 | Start-up and server address | Not run | | |
| W-03 | Sign-in | Not run | | |
| W-04 | Preflight | Not run | | |
| W-05 | Tool started in the waiting room is reported on entry | Not run | | |
| W-06 | Real full-screen examination mode | Not run | | |
| W-07 | Alt+Tab switching | Not run | | |
| W-08 | Windows key and other system surfaces | Not run | | |
| W-09 | External paste from Notepad | Not run | | |
| W-10 | Context-menu paste | Not run | | |
| W-11 | Drag-and-drop of text | Not run | | |
| W-12 | Drag-and-drop of a file | Not run | | |
| W-13 | Internal copy and paste, copying out | Not run | | |
| W-14 | Closing the window | Not run | | |
| W-15 | Capture exclusion | Not run | | |
| W-16 | Screen lock, sleep and resume | Not run | | |
| W-17 | Second display | Not run | | |
| W-18 | Remote-access detection | Not run | | Part A: Blocked by external requirements without a second computer |
| W-19 | Emergency exit and return | Not run | | Part A (tool still running) and part B (tool closed) |
| W-20 | Network disconnection and reconnection | Not run | | Part B: Blocked by external requirements without a second computer |
| W-21 | Forced closure from Task Manager | Not run | | |
| W-22 | Authorised recovery after the crash | Not run | | |
| W-23 | Code preserved | Not run | | |
| W-24 | Final submission and receipt | Not run | | |
| W-25 | Release of restrictions | Not run | | |
| W-26 | No monitoring after submission | Not run | | |
| W-27 | Uninstall leaves nothing persistent | Not run | | |
| W-28 | Virtual machine | Blocked by external requirements | | No virtual machine |
| All | Windows 10 | Blocked by external requirements | | No Windows 10 machine |
| M-01 to M-29 | macOS, Apple Silicon and Intel | Blocked by external requirements | | Postponed by the project owner on 2026-11-26 until a Mac is available. No Mac, no signing identity, no build |
| U-01 to U-28 | Ubuntu, X11 and Wayland | Blocked by external requirements | | No Linux host, no build |

When the Windows 11 rows are filled in, copy the outcome into `docs/TESTING_REPORT.md` and change
the Windows 11 column of section 9.1, and only that column.
