# Platform Compatibility

What each part of SecureC Exam runs on, and **what has actually been run where**.
Nothing in this document is inferred from "it should work": a platform is marked
*verified* only if the software was executed on it during development.

## Summary

| Component | Platform | Status |
| --- | --- | --- |
| Student desktop client | Windows 11 (x64) | **Tested in development**: unit tests and two end-to-end scenarios against a real server and worker, in an unpackaged build. Examination mode ran as a dry run with a hidden window. **Not validated on physical hardware**: the real full-screen window, capture exclusion, the real clipboard and the installed application have never been observed. The tests that would do so are in `docs/MANUAL_PLATFORM_TESTS.md`; none has been run |
| Student desktop client | Windows 10 | Not run. Written to follow the same code path as Windows 11 (capture exclusion needs version 2004 or later); no Windows 10 machine was available |
| Student desktop client | macOS | **Blocked by external requirements**: on 2026-11-26 the project owner postponed macOS testing and development until a Mac is available. **Not run.** Adapter written; only its parsing and classification logic is unit-tested |
| Student desktop client | Linux, X11 session | **Not run.** As macOS |
| Student desktop client | Linux, Wayland session | **Not run.** Reduced capability by design (see below) |
| Windows installer (NSIS, x64) | Windows 11 | **Built**, from the source on which the client's unit tests (180) and end-to-end suite (2) had just passed. Its size, build time and SHA-256 are in `docs/PACKAGING_GUIDE.md`, section 4.1, and in `docs/MANUAL_PLATFORM_TESTS.md`, section 1; they are not repeated here. **The installer has not been run**; install, upgrade and uninstall are untested, and nothing is recorded about this build having been started. Unsigned, no icon, no provisioned server address. An earlier packaged build was once started from its unpacked folder and showed its first window (`docs/TESTING_REPORT.md`); nothing was done in it. By the code, the first build, made at 04:14 on 2026-11-26, could not accept a server address typed by the student (the client's request filter cancelled its own check of the address). That was fixed in the source before the present build and is unconfirmed in a running application. Every build so far is version 0.1.0 under the same file name: check the hash before testing (`docs/MANUAL_PLATFORM_TESTS.md`, section 3.2) |
| macOS (DMG) and Linux (AppImage, DEB) packages | macOS, Linux | **Never built.** macOS: Blocked by external requirements (postponed by the project owner on 2026-11-26 until a Mac is available) |
| Admin portal | Chromium (headless, Windows) | **Verified** by unit and end-to-end tests |
| Admin portal | Firefox, Safari, Edge | Not run |
| API server | Windows 11, Python 3.13, SQLite | **Verified** by the automated tests (development configuration) |
| API server | Linux, PostgreSQL, Redis | **Not run.** This is the production configuration |
| Execution worker, development runner | Windows 11 | **Verified** (no isolation; development only) |
| Execution worker, `isolate` sandbox | Linux with cgroup v2 | **Not run.** This is the production configuration |
| Container images, Compose files, nginx | Linux | **Not run** |

One development machine was available: Windows 11 Pro (build 26200), x64. There
was no macOS machine, no Linux machine, no virtual machine, no Docker, no
PostgreSQL server and no Redis server.

## Student client

### Windows 10 and 11

Executed on Windows 11 only.

| Capability | Design | Exercised |
| --- | --- | --- |
| Operating-system identification | Reads the build number; distinguishes 10 from 11 | Yes (real probe) |
| Virtual-machine detection | System manufacturer, model and BIOS strings through CIM, at the pre-examination checks only | Real probe on a physical machine. **Never run inside a virtual machine** |
| Remote-session detection | The `SESSIONNAME` environment variable of the client's own process (`RDP-…` means Remote Desktop), at the checks only. No other remote-access product is recognised this way, and a session that turns remote after the process started may not be noticed | Real probe in a local session. **Never run inside a remote session** |
| Running-application check | `tasklist`, compared locally with a fixed list of process names, at the checks, once on every entry into examination mode, and every 20 seconds during the examination. A tool not on the list, or renamed, is not found. On entry, what is running is reported unless the checks of the same launch had already reported it; a tool is reported once per entry (`docs/MANUAL_PLATFORM_TESTS.md`, section 6.2) | The real probe read the process list. The checks that depend on it were made advisory for that run and what it found was not recorded, so the positive case (a listed tool running, and its report) rests on unit tests. The report on entry: unit tests of what the main process sends and, separately, of the page passing it on to the server; never the two together (manual test W-05) |
| Foreground application | Foreground window's process, sampled only while focus is lost | Real probe; the classification is unit-tested. No real switch to another application was made |
| Focus loss, lock overlay, event | Window blur and focus events | End-to-end, with a `blur` event emitted by the test on a hidden window. No key was pressed and no other application came to the front |
| Paste, drop and context-menu blocking | Event interception in the page | End-to-end, with a paste event and a drop event constructed by the test. **Not with the real system clipboard, and no real drag** |
| Full-screen kiosk, always on top | Electron kiosk mode and `setAlwaysOnTop` | **Dry run only** end to end. The calls made on the window are unit-tested against a stand-in window |
| Capture exclusion | `setContentProtection`: on Windows, `SetWindowDisplayAffinity` with `WDA_EXCLUDEFROMCAPTURE` (Windows 10 2004 and later). Covers capture by software through the operating system, not a camera, capture hardware, a hypervisor host or a Remote Desktop client | **Not exercised.** No capture has been attempted |
| Encrypted local recovery | Windows DPAPI through Electron `safeStorage` | Unit-tested with a stand-in cipher; real storage exercised end-to-end (crash and recovery) |
| Screen lock, sleep, resume | Electron power events | Classification unit-tested. A real lock or suspend was not triggered |
| Single running copy | Electron single-instance lock | Observed, not asserted by a test |

Known and accepted on Windows: Alt+Tab, the Windows key, Ctrl+Alt+Del, Task
Manager and notifications remain available. Switching away is detected and
classified, not prevented. Whether the examination window really stays above
other windows, and which system surfaces appear over it, has not been observed.

What the Windows capture exclusion and remote-access detection do and do not
cover is written out in `docs/MANUAL_PLATFORM_TESTS.md`, section 6. Neither is
prevention of screen capture or of remote access in general.

### macOS

Status: **Blocked by external requirements.** On 2026-11-26 the project owner postponed macOS
testing and development until a Mac is available.

Not executed. What the adapter is written to do:

- Operating system from `sw_vers`; virtual machine from `sysctl kern.hv_vmm_present`
  and the hardware model; foreground application from `lsappinfo`.
- Kiosk mode on macOS hides the Dock and menu bar and disables process switching
  while active, which is stronger than on Windows, **if it behaves as
  documented by Electron. Unverified.**
- Capture exclusion is not relied on. The window is marked as not shareable, but
  Electron documents that applications built on ScreenCaptureKit capture it
  anyway, and the application cannot tell. The client therefore reports this
  check as "unable to verify", never as a pass. Expect the window to be visible
  in captures on current macOS.
- Remote-session detection: reported as "unable to verify". Only the name list
  of running processes applies.
- The application needs no Accessibility, Screen Recording or Full Disk Access
  permission and does not ask for any.

Before use on macOS: build the DMG on a Mac, sign and notarise it
(`docs/PACKAGING_GUIDE.md`), and run the macOS tests in
`docs/MANUAL_PLATFORM_TESTS.md`, section 7. Apple's Automatic Assessment
Configuration is **not** used; it needs an entitlement from Apple and a native
module.

### Linux

Not executed. What the adapter is written to do:

- Operating system from `/etc/os-release`; virtual machine from
  `systemd-detect-virt` with a DMI fallback; session type from the environment.
- The operating-system check passes on Ubuntu, Debian and Fedora and reports any
  other distribution as "unable to verify", which refuses entry under the
  default policy (that check must be verified). Those three are the *intended*
  targets; the client's message calls them "supported", but **none of them has
  been run**, so treat that wording as a statement of intent until the manual
  tests have been completed on each.
- **X11:** foreground application through `xprop` when it is installed; otherwise
  "unable to verify".
- **Wayland:** the compositor does not let an application learn which other
  application has focus. Foreground detection is reported as **unsupported**,
  every focus loss is reported at medium confidence as unidentified, and it can
  therefore never be a confirmed application switch. The student is not asked to
  change their session type.
- Capture exclusion: unsupported on both. The window is fully visible to every
  capture tool.
- Window-manager and compositor shortcuts continue to work in kiosk mode.
- Staying on top of other windows: Electron documents `setAlwaysOnTop` as not
  supported on Wayland. Expect other windows to be able to cover the
  examination window there.
- Screen lock: Electron's lock and unlock events exist on Windows and macOS
  only, so a lock cannot be reported as such on Linux. Sleep and resume can.
- Remote sessions: xrdp and SSH-forwarded displays are recognised from
  environment variables at the checks; anything else is "unable to verify".
- X11 and Wayland use the same package; the session type is read at run time.
- Installing the DEB needs administrator rights and, by electron-builder's
  default package scripts, adds a link under `/usr/bin` and, on Ubuntu 24.04 and
  later, an AppArmor profile for the application under `/etc/apparmor.d/`; both
  are removed with the package. "Changes no operating-system setting" is
  therefore not true of the DEB (`docs/PACKAGING_GUIDE.md`, section 4.4). Not
  built, not run.
- Encrypted local recovery depends on a keyring (libsecret or KWallet). Without
  one the application still saves locally and tells the student and the server
  that the copy is not encrypted.

An instructor who needs foreground identification as a mandatory check will
exclude Wayland users unless they grant waivers. The default policy presets do
not make it mandatory.

## Manual verification

For each platform before it is used in a real examination. **None of it has
been done.** The tests are written out step by step, with the expected behaviour
taken from the code, in `docs/MANUAL_PLATFORM_TESTS.md`:

- Windows: tests W-01 to W-28, with preparation commands, the order to run them
  in, and a results log. Every test needs a person at the machine.
- macOS (Apple Silicon and Intel) and Ubuntu (X11 and Wayland): the same list as
  templates. Every Ubuntu row is "Untested"; every macOS row is "Blocked by
  external requirements" (postponed on 2026-11-26 until a Mac is available).
- A validation matrix with one row per protection and one column per platform.
  A cell changes from "Untested" only when the named test has been run on that
  platform.

In outline, the tests install the application as a standard user; read every
preflight line; enter the real full-screen mode; switch away with the system
keys; paste, drag and copy for real; try to capture and to share the screen;
lock and suspend; interrupt the connection; kill the application and recover;
submit; check that every restriction is gone and nothing keeps running; and
uninstall.

Three corrections to what earlier versions of this checklist said, each from
reading the code and Electron's own documentation, none yet observed:

- A screenshot of the examination window on Windows 10 2004 or later is expected
  to show the window **absent**, with whatever is behind it in its place, not a
  black rectangle. Black is what older Windows builds produce.
- With the default strict connectivity, editing stops once the client is
  offline, so there is normally no "offline work" to mark; what was typed before
  the lock is kept on the laptop and sent on reconnection.
- A real drag-and-drop is expected to be refused, but it may not be reported to
  the invigilator at all (`docs/SECURITY_CAPABILITY_MATRIX.md`, clipboard table).

Record results in section 12 of `docs/MANUAL_PLATFORM_TESTS.md` and carry the
outcome into `docs/TESTING_REPORT.md`.

## Admin portal

A single-page web application. Tested in headless Chromium at desktop width.
It uses only standard web platform features (fetch, WebSocket, Web Crypto for
PKCE) and should work in current Firefox, Safari and Edge; this has not been
checked. It is designed for a desktop or laptop screen; small-phone layouts were
not a goal.

## Server

- **Python 3.13** was used. The code uses syntax introduced in Python 3.12, so
  3.12 is the minimum.
- **Database.** SQLite is supported for development and tests only. Production
  requires PostgreSQL (the server refuses to start in production mode on
  SQLite). The migration was generated and applied on SQLite; its
  PostgreSQL-specific parts (JSONB columns, a partial unique index, append-only
  triggers) and the row locking used for the job queue and the session state
  machine (`SELECT … FOR UPDATE`, `SKIP LOCKED`) **have never run on
  PostgreSQL**. A test for this exists and runs when `SECUREC_TEST_DATABASE_URL`
  points at a PostgreSQL database.
- **Redis.** Required in production for rate limits shared between processes and
  for delivering live updates across processes. Exercised only against an
  in-process stand-in (`fakeredis`).
- **Operating system.** Developed on Windows; intended to be deployed on Linux in
  containers. The container images have not been built.

## Execution worker

- **Production:** Linux with cgroup v2, the `isolate` sandbox and GCC, on its own
  virtual machine. Not executed. The first thing to do on the real host is
  `python -m worker.selftest`; the worker also runs it at every start and
  refuses work in production if it fails.
- **Development:** any system with a C compiler. On the development machine
  this was `zig cc` (a Clang front end), installed with `pip install ziglang`.
  The compiler flags and warning parsing are written for GCC, with a small
  adaptation for Clang in the development runner; diagnostics text therefore
  differs slightly from what students will see in production. The development
  runner has **no isolation** and must never run code from students who are not
  trusted.

## Toolchain versions used

| Tool | Version |
| --- | --- |
| Windows | 11 Pro, build 26200 |
| Python | 3.13 |
| SQLAlchemy | 2.1 |
| Node.js package manager | npm 12 (workspaces) |
| TypeScript | 7.0 (native compiler) |
| Vite | 8 |
| Vitest | 5 |
| Playwright | as pinned in the lock file |
| Electron | as pinned in the lock file |
| C compiler (development) | `zig cc` |

Exact versions are in `package-lock.json` and the `requirements*.txt` files.
