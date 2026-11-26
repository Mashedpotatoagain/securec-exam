# Platform Compatibility

What each part of SecureC Exam runs on, and **what has actually been run where**.
Nothing in this document is inferred from "it should work": a platform is marked
*verified* only if the software was executed on it during development.

## Summary

| Component | Platform | Status |
| --- | --- | --- |
| Student desktop client | Windows 11 (x64) | **Verified in development mode**: unit tests and two end-to-end scenarios against a real server and worker. Examination mode ran as a dry run with a hidden window; see below |
| Student desktop client | Windows 10 | Not run. Expected to behave as Windows 11 (same code path; capture exclusion needs version 2004 or later) |
| Student desktop client | macOS | **Not run.** Adapter written; only its parsing and classification logic is unit-tested |
| Student desktop client | Linux, X11 session | **Not run.** As macOS |
| Student desktop client | Linux, Wayland session | **Not run.** Reduced capability by design (see below) |
| Windows installer (NSIS, x64) | Windows 11 | **Built.** The packaged application starts from the unpacked build. The installer itself has not been run; install, upgrade and uninstall are untested. Unsigned, no icon |
| macOS (DMG) and Linux (AppImage, DEB) packages | macOS, Linux | **Never built** |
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
| Virtual-machine detection | System manufacturer and model through CIM | Real probe on a physical machine. **Never run inside a virtual machine** |
| Remote-session detection | RDP session type | Real probe in a local session. **Never run inside a remote session** |
| Running-application check | `tasklist`, compared locally with the prohibited list | Yes (real probe) |
| Foreground application | Foreground window's process, sampled only while focus is lost | Real probe; the classification is unit-tested |
| Focus loss, lock overlay, event | Window blur and focus events | Yes (end-to-end) |
| Paste, drop and context-menu blocking | Event interception in the page | Yes (end-to-end, with a synthetic paste event). **Not with the real system clipboard** |
| Full-screen kiosk, always on top | Electron kiosk mode | **Dry run only** |
| Capture exclusion | `setContentProtection` (Windows 10 2004 and later) | **Not exercised** |
| Encrypted local recovery | Windows DPAPI through Electron `safeStorage` | Unit-tested with a stand-in cipher; real storage exercised end-to-end (crash and recovery) |
| Screen lock, sleep, resume | Electron power events | Classification unit-tested. A real lock or suspend was not triggered |
| Single running copy | Electron single-instance lock | Observed, not asserted by a test |

Known and accepted on Windows: Alt+Tab, the Windows key, Ctrl+Alt+Del, Task
Manager and notifications remain available. Switching away is detected and
classified, not prevented.

### macOS

Not executed. What the adapter is written to do:

- Operating system from `sw_vers`; virtual machine from `sysctl kern.hv_vmm_present`
  and the hardware model; foreground application from `lsappinfo`.
- Kiosk mode on macOS hides the Dock and menu bar and disables process switching
  while active, which is stronger than on Windows, **if it behaves as
  documented by Electron. Unverified.**
- Capture exclusion is partial on recent macOS: tools built on ScreenCaptureKit
  may still capture the window.
- Remote-session detection: reported as "unable to verify".
- The application needs no Accessibility, Screen Recording or Full Disk Access
  permission and does not ask for any.

Before use on macOS: build the DMG on a Mac, sign and notarise it, and run the
manual checklist below. Apple's Automatic Assessment Configuration is **not**
used; it needs an entitlement from Apple and a native module.

### Linux

Not executed. What the adapter is written to do:

- Operating system from `/etc/os-release`; virtual machine from
  `systemd-detect-virt` with a DMI fallback; session type from the environment.
- The operating-system check passes on Ubuntu, Debian and Fedora and reports any
  other distribution as "unable to verify". Those three are the *intended*
  targets; the client's message calls them "supported", but **none of them has
  been run**, so treat that wording as a statement of intent until the manual
  checklist below has been completed on each.
- **X11:** foreground application through `xprop` when it is installed; otherwise
  "unable to verify".
- **Wayland:** the compositor does not let an application learn which other
  application has focus. Foreground detection is reported as **unsupported**,
  every focus loss is reported at medium confidence as unidentified, and it can
  therefore never be a confirmed application switch. The student is not asked to
  change their session type.
- Capture exclusion: unsupported on both.
- Window-manager and compositor shortcuts continue to work in kiosk mode.
- Encrypted local recovery depends on a keyring (libsecret or KWallet). Without
  one the application still saves locally and tells the student and the server
  that the copy is not encrypted.

An instructor who needs foreground identification as a mandatory check will
exclude Wayland users unless they grant waivers. The default policy presets do
not make it mandatory.

## Manual verification checklist

For each platform before it is used in a real examination. None of these has
been done.

1. Install the packaged application on a clean machine as a standard user (no
   administrator prompt should appear, apart from the installer's own on
   Windows if a per-machine installation is chosen).
2. Sign in, join a practice examination, and read the preflight results: every
   line should be either a pass or an honest "unable to verify" matching the
   tables above.
3. Start the examination: the window goes full-screen and stays on top.
4. Copy text in another application, switch back, press paste in the editor:
   nothing is inserted, a warning appears, the invigilator sees a blocked-paste
   event with a length and no content.
5. Drag a file onto the editor: refused.
6. Switch to another application for more than five seconds: editing locks, the
   invigilator sees a confirmed switch (Windows, macOS, X11) or an unidentified
   focus loss (Wayland).
7. Trigger a notification or a system dialog: recorded at low confidence, not as
   a switch.
8. Take a screenshot or share the screen: the window is black where capture
   exclusion is supported (Windows; partly macOS).
9. Lock the screen, unlock; suspend, resume.
10. Disconnect the network for a minute, reconnect: work written meanwhile
    reaches the server, marked as offline work.
11. Kill the application: on restart the session is awaiting an invigilator;
    after approval the work is intact and the deadline unchanged.
12. Submit: full-screen ends, the receipt shows a code, and nothing of the
    application keeps running.
13. Uninstall: no service, scheduled task, driver, login item or changed system
    setting remains. The application's own user-data folder is deliberately left
    in place (so an accidental uninstall cannot destroy an unsynchronised copy of
    answers); confirm that it is the only thing left and that deleting it by hand
    removes everything.
14. Repeat steps 2 and 6 inside a virtual machine and inside a remote-desktop
    session, to confirm that they are detected.

Record the results in `docs/TESTING_REPORT.md`.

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
