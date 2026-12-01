# Security Capability Matrix

This document states, control by control, what SecureC Exam **prevents**, what it
only **detects**, and what it **does not support**, per platform, and what
evidence exists for each statement.

> **Nothing in this document has been observed on a real examination window.** The physical tests
> that would do so are written out in `docs/MANUAL_PLATFORM_TESTS.md`; on 2026-12-01 every one of
> them is "Not run". Until they are run, read every "Prevents" and "Detects" below as "designed
> to".

## How to read it

Platform columns describe what the code is *designed* to do there:

- **Prevents**: the action is blocked.
- **Detects**: the action is noticed and reported; it is not blocked.
- **Partial**: works with the stated gap.
- **Unable to verify**: the platform gives no reliable signal. The client reports
  this status to the server and never reports a pass.
- **Unsupported**: not implemented or not possible on that platform.

The **Evidence** column describes what has actually been exercised. It uses
these terms, and nothing stronger:

| Term | Meaning |
| --- | --- |
| **Unit** | An automated test of the decision logic with simulated inputs. It runs on any operating system and shows the logic is right, not that the operating system behaves as assumed. |
| **Unit (stand-in window)** | A unit test that drives examination mode against a fake window and checks which calls are made and undone. It shows nothing about what a real window then does. |
| **Windows e2e** | Asserted by the end-to-end test of the real desktop application on one Windows 11 machine, against a real server and a real execution worker. The application runs with a hidden window and examination mode in *dry run* (see below). |
| **Windows probe** | The real operating-system probe ran on that Windows 11 machine during the end-to-end preflight. One machine, one configuration. |
| **Server test** | An automated test against the real server application (SQLite). |
| **Not run** | The code exists and has never been executed on that platform. |
| **Manual check pending** | Needs a person at a real machine. Not yet done. |

Two deliberate limits of the automated run must be kept in mind. They are the
reason several rows say "manual check pending" even on Windows:

1. **Examination mode ran as a dry run.** The end-to-end test does not put the
   developer's screen into a real full-screen kiosk or switch on capture
   exclusion. The state machine around it was exercised; the operating-system
   effect was not.
2. **The real system clipboard was not used.** Paste tests dispatch a paste event
   that carries its own data, so they never overwrite or read the developer's
   clipboard.

No macOS or Linux machine was available. Every macOS and Linux statement below is
a design statement backed at most by unit tests of the parsing and classification
logic. See `docs/PLATFORM_COMPATIBILITY.md` and `docs/TESTING_REPORT.md`.

The status of the macOS client is **Blocked by external requirements**: on
2026-11-26 the project owner postponed macOS testing and development until a Mac
is available. The macOS columns below are left as they were written, as design
statements; none of them is evidence.

## Examination window

| Control | Windows 10/11 | macOS | Linux X11 | Linux Wayland | Evidence |
| --- | --- | --- | --- | --- | --- |
| Full-screen kiosk window on top of other windows, no menu, no resize | Partial: Alt+Tab, the Windows key and Ctrl+Alt+Del still work | Designed to prevent process switching and to hide the Dock and menu bar while in kiosk, if Electron's kiosk mode behaves as documented | Partial: window-manager shortcuts still work | Partial: compositor shortcuts still work, and staying on top is unsupported (Electron documents `setAlwaysOnTop` as not supported on Wayland) | Which calls are made on the window: Unit (stand-in window). Enter/leave state: Windows e2e in dry run. The check that the window really entered kiosk mode (the client shows "Active, not full screen" otherwise): Unit. Real kiosk on any platform: **manual check pending** (W-06) |
| Kiosk is released on submit, emergency exit, a dead or hung page, and quit; a killed process takes its window with it | Designed to | Designed to | Designed to | Designed to | Unit (stand-in window): every restriction is withdrawn and every observer removed; one failing release call does not stop the others; an entry overtaken by a release installs nothing more; a late server answer does not re-enter after the end. Windows e2e (dry run) asserts the released state after submission and emergency exit. Real release: manual check pending (W-19, W-21, W-25) |
| A second window or a second copy of the application | Prevents | Prevents | Prevents | Prevents | Windows e2e (`window.open` refused, one window). Second copy: observed on Windows during test development, not asserted by a test |
| Navigation to external pages, new windows, external protocols | Prevents | Prevents | Prevents | Prevents | Unit; Windows e2e (navigation refused, address unchanged) |
| Requests to hosts other than the examination server (this application only) | Prevents, with one exception: while a server address typed by the student is being verified, the main process may ask that address for `/api/v1/health` and nothing else. A page may not use the exception | Same | Same | Same | Unit (allow-list, Content Security Policy, and the exception with its limits); Windows e2e (request to another host refused). Entering an address in an installed build: manual check pending (W-02) |
| Page code cannot reach Node.js or the file system | Prevents | Prevents | Prevents | Prevents | Windows e2e (no `require`, no `process`, fixed bridge surface); Unit (IPC sender and argument validation) |
| Developer tools and test hooks in packaged builds | Prevents | Prevents | Prevents | Prevents | Unit (allowed only in an unpackaged build); code reading of the main process. The packaged Windows build was started but this was not probed in it |
| Exclude the window from screen capture by software on the same machine | Designed to prevent, on Windows 10 2004 and later, for capture through the operating system (`SetWindowDisplayAffinity` with `WDA_EXCLUDEFROMCAPTURE`, through Electron's `setContentProtection`). Never observed | Unable to verify: the window is marked as not shareable, but Electron documents that applications using ScreenCaptureKit capture it anyway. The client reports this check as unverifiable, never as a pass | Unsupported | Unsupported | Unit (stand-in window): the request is made on entry, withdrawn on exit, and reported from what the window says. No capture has ever been attempted: **manual check pending** on Windows (W-15); Not run on macOS |
| Exclude the window from a camera or phone, capture hardware on the video output, a hypervisor host, or a Remote Desktop client | Unsupported | Unsupported | Unsupported | Unsupported | n/a |

The network restriction covers this application's own requests. It does not and
must not restrict the rest of the laptop.

Capture exclusion is a property of one window on one operating system. It is not
screen-capture prevention in general, and nothing in this system is. The server is
not told whether exclusion is in force, and a screenshot is not reported unless
the tool that took it also took focus or is on the name list. What the Windows
implementation covers and does not cover is set out in
`docs/MANUAL_PLATFORM_TESTS.md`, section 6.1.

## Focus and application switching

| Control | Windows 10/11 | macOS | Linux X11 | Linux Wayland | Evidence |
| --- | --- | --- | --- | --- | --- |
| Window focus loss and return | Detects | Detects | Detects | Detects | Windows e2e (editing locks, event recorded and classified, session continues after return) |
| Which application took focus | Detects (foreground window process) | Detects (`lsappinfo`) | Detects when `xprop` is installed | Unable to verify | Unit (classification for all three); Windows probe. macOS, Linux: Not run |
| Distinguish system dialogs, notifications and assistive tools from an application switch | Partial: known shell, consent and assistive processes | Partial: known system agents | Partial | Unable to verify | Unit, including an exhaustive property test |
| Screen lock | Partial: reported only when the window also loses focus within 2.5 s of the lock | Same | Unsupported: Electron has no lock event on Linux | Unsupported | Unit (classification). A real lock: manual check pending (W-16) |
| Sleep and resume | Detects | Detects | Detects | Detects | Unit (classification). A real suspend: manual check pending |

An event is reported as `APPLICATION_SWITCH_CONFIRMED` only when another
application is in the foreground **and** either the task switcher or a switching
key was seen, or it stayed in front for the dwell period (5 s by default).
Everything else is `EXAM_FOCUS_LOST` at a lower confidence, which a strict policy
turns into suspension for human review and never into automatic finalisation.
A person pressing Alt+Tab and returning within the dwell period without the
switcher being observed is therefore recorded below confirmed (medium if a sample
caught the other application, low if none did): this is a detection gap accepted
in favour of not penalising notifications and dialogs.

Two things in this table rest on assumptions about Windows that no test has
checked. The code looks for the Tab key pressed with Alt inside the examination
window as a sign of intent; Windows normally handles Alt+Tab before an
application sees the Tab key, so in practice a confirmed switch is expected to
rest on the sampled task switcher or on dwell. And the task switcher is recognised
by its window class from a fixed list; a class that is not on it is treated as an
ordinary application. Manual tests W-07 and W-08 record what actually happens.

Switching is not prevented on Windows or Linux. The examination window staying on
top is the only thing that keeps another application's window out of sight on a
single display, and that has not been observed either.

## Clipboard and external content

| Control | All platforms | Evidence |
| --- | --- | --- |
| Ctrl+V, Cmd+V, Shift+Insert of outside text into the editor or the input box | Prevents | Unit; Windows e2e (blocked, student warned, server records the length only, the text is in no stored revision). Both with a paste event constructed by the test |
| Context-menu paste | Prevents (the context menu is disabled). Not reported | Unit |
| Drag and drop of files or text | Prevents. Whether a real drag is also reported is unknown: the handler marks the drop as not allowed, and a browser then normally raises no `drop` event, so the report may never be sent | Unit; Windows e2e. Both dispatch a `drop` event directly; no drag has ever been performed. Manual check pending (W-11, W-12) |
| Middle-click selection paste (Linux) | Prevents | Unit only. Linux: Not run |
| Reading the system clipboard | Only inside a paste event the student triggered, and then only to count the length of the text that was blocked. Never otherwise | By construction: the code calls no clipboard interface, and the clipboard-read permission is refused to the page. The marker format carries no content |
| Copy and paste inside the editor | Allowed through an in-memory clipboard when the policy permits | Unit, with constructed events. Manual check pending (W-13) |
| Copying question text out of the application | Prevents | Unit. Manual check pending (W-13) |
| A paste from another real application through the real system clipboard | Designed to prevent (the same handler) | **Manual check pending** on every platform (W-09) |
| Large or unusual insertions | Detects, advisory only | Unit |
| Typing code in by hand from another device or from paper | Unsupported: not detectable | n/a |

## Environment checks

| Check | Windows 10/11 | macOS | Linux | Evidence |
| --- | --- | --- | --- | --- |
| Running inside a virtual machine | Detects at the pre-examination checks only (system manufacturer, model and BIOS strings) | Detects at the checks only (`kern.hv_vmm_present`) | Detects at the checks only (`systemd-detect-virt`, DMI) | Unit (parsers, common guests, physical machines not flagged); Windows probe on a physical machine only. **No test inside a real virtual machine on any platform** (W-28, blocked: none available) |
| Virtualisation software installed, or hardware virtualisation enabled | Not treated as a finding | Not treated as a finding | Not treated as a finding | Unit; by design |
| Remote desktop session active | Partial: at the checks only, from the `SESSIONNAME` environment variable of the application's own process (`RDP-…`). Not looked at again during the examination. A session that becomes remote after the process started may not be noticed | Unable to verify | Partial: xrdp and SSH-forwarded displays by environment variable, at the checks only | Unit; Windows probe in a local session only. **No test inside a real remote session** (W-18 part A) |
| Remote-access tool process running (AnyDesk, TeamViewer, RustDesk, VNC, Chrome Remote Desktop host, Remote Desktop client, Quick Assist, Parsec, Splashtop) | Partial: by process name from a fixed list, at the checks, on every entry into examination mode (unless the checks of that launch had already reported the tool) and every 20 s during the examination; session state unable to verify | Same | Same | Unit (catalogue, matching, honest summary, what the main process sends on entry, and that the page passes it on); Windows probe (process list read). A listed tool actually running, and its report reaching the server: manual check pending (W-04, W-05, W-18, W-19, W-22) |
| Conferencing or capture tool running (Zoom, Teams, OBS and others on the list) | Partial: the same mechanism; sharing state unable to verify | Same | Same | Unit; Windows probe |
| Remote access or screen sharing by a tool that is not on the list, runs under another name, or runs inside a browser | Unsupported | Unsupported | Unsupported | n/a |
| Number of displays and changes | Detects the count at the checks, on every entry into examination mode (a count over the limit, unless it is the count the checks of that launch saw) and a change during the examination | Same | Same | Unit; Windows probe (single display). A second display: manual check pending (W-17) |
| Clock offset from the server | Detects | Detects | Detects | Unit; Windows e2e |

Only names on the configured prohibited list are compared, locally. Matches are
reported by label; the process list as a whole never leaves the laptop. The
application never terminates another program. A technically capable student can
rename a process, so a clean result is not proof of absence.

**What is reported on entering examination mode** (`notePreflight`, `apply` and
`scan` in `electron/examMode.ts`; changed on 2026-11-26). Until that day the first
scan on entry reported nothing, on the assumption that preflight had dealt with
whatever was running, so a listed tool started in the waiting room, or before
returning from a crash or an emergency exit, was never reported, and neither was a
display connected between the checks and the start. The main process now reports,
on every entry, each listed tool that is running and that the last checks of this
launch had not already matched (the reason ends "Already running when examination
mode was entered."), and a display count over the limit that differs from the
count those checks saw. If the checks could not read the list of programs, or no
checks have run in this launch (a restart during the examination), everything
listed that is running is reported. The page starts listening for these reports
before it asks for examination mode (`start` and `listen` in
`src/exam/runtime.ts`; until 2026-12-01 it started listening only after its first
entry had been answered, and a report made during that entry was lost). Evidence:
Unit, in two separate halves: what the main process sends, and that the page
passes on to the server what it is sent while entering. The two have not been run
together, and no listed tool was ever running in an end-to-end run. Manual check
pending (W-05, W-17, W-19, W-22).

Gaps in these checks, read from the code and not closed:

- A tool that was reported once is not reported again in the same entry, even if
  it was closed and started again.
- A tool or a display that the checks themselves reported, and that staff let
  through, is not reported again on entry.
- A background service alone is left out of the scan on entry and during the
  examination.
- The virtual-machine and remote-session probes run at the checks only. Nothing
  runs them again on entry, on recovery or after a restart.

None of this is remote-access prevention, and the system must not be described as
providing it. The list of what the Windows implementation does and does not
detect is in `docs/MANUAL_PLATFORM_TESTS.md`, section 6.2.

## Server-side controls (platform independent)

| Control | Type | Evidence |
| --- | --- | --- |
| Single session per student per examination | Prevents | Server test; database unique constraint |
| A second running copy while the first is alive | Prevents | Server test (guarded by a mutation check) |
| Server-held deadline, unaffected by the client clock and by restarts | Prevents | Server test; Windows e2e (deadline unchanged after crash recovery) |
| No question access before the start | Prevents | Server test (mutation check); Windows e2e |
| Entry without a preflight that the server evaluated and passed within the last 15 minutes | Prevents | Server test (`tests/test_preflight_and_misc.py`); read from `enter_waiting_room` |
| Entry when a mandatory check reports a violation | Prevents, unless a waiver for that student and check has been granted by someone who manages the examination | Server test |
| Entry when a mandatory check could not be determined on the student's platform | Prevents only for checks that are also marked "must be verified". By default virtual machine, remote access, prohibited applications and displays are **admitted** as "could not be verified" | Server test (unverified outcome); read from `evaluate`. See `docs/MANUAL_PLATFORM_TESTS.md`, section 10 |
| Re-checking the environment after the start, or when a recovery is approved | **Partial**, and done by the client, not the server: no preflight runs then, and the server asks for none. The client reports listed tools that are running and a display count over the limit each time it enters examination mode (see "Environment checks"). A virtual machine and a remote session are **not** looked for again | Unit (what the client's main process sends, and that the page passes it on). Manual check pending (W-19, W-22) |
| Hidden test cases never sent to students | Prevents | Server test (mutation check) |
| One student reading another's session, code or results | Prevents | Server test (mutation check) |
| Staff limited to a group seeing another group | Prevents | Server test (mutation check on the live channel) |
| Submission replay and double submission | Prevents | Server test (mutation check); database unique constraints |
| Work sent after finalisation changing the submission | Prevents (stored, quarantined) | Server test (mutation check) |
| Student-initiated exit from a suspended or finalised state | Prevents | Server test |
| Automatic finalisation on an unconfirmed signal | Prevents (downgraded to suspension for review) | Server test (mutation check) |
| Missed heartbeats | Detects | Server test |
| Client version below the minimum | Prevents entry | Server test |
| Compile flood | Prevents (rate limit, one job in flight, back-pressure) | Server test |
| Student code handed to a worker without the isolating sandbox (production) | Prevents | Server test |
| Password guessing against one account | Prevents (10 attempts a minute per account; Argon2id) | Server test |
| Losing saves or submissions because the rate limiter's store is down | Prevents (falls back to a local limiter) | Server test |
| A modified client lying about its own checks | **Unsupported**: client reports are evidence, not proof. See `docs/THREAT_MODEL.md` | n/a |

"Mutation check" means `tests/security/mutation_check.py` removes the guard from
the source and confirms that the named test then fails.

All server tests ran against SQLite. PostgreSQL, which production uses, was not
available; see the testing report for what that leaves unverified (row locking
under real concurrency, and the database-level append-only triggers).

## Execution sandbox (Linux worker)

| Control | Mechanism | Evidence |
| --- | --- | --- |
| No network | Network namespace without interfaces | **Not run**: no Linux host was available |
| No host file system beyond read-only system directories | Mount namespace, per-job box | Not run |
| No access to other jobs | Per-job box and user ID, destroyed after use | Not run |
| CPU time and wall time | `isolate` timers | Not run |
| Memory | cgroup v2 memory limit | Not run |
| Process count | cgroup v2 process limit | Not run |
| Output and file size | File-size limit and capped capture | Not run |
| The start-up self-test gates job intake | In production the worker refuses jobs if any isolation probe fails | Unit (with a fake sandbox). The probes themselves against real `isolate`: Not run |
| Compile, run, time-limit and output classification | Shared runner logic | Tested on Windows with the **development runner, which has no isolation** |

**The sandbox is the least verified part of the system.** Until the `isolate`
runner has passed its self-test on a dedicated Linux virtual machine, the system
must not be used to run code from students who are not trusted. The development
runner executes programs directly on the host and exists only so the rest of the
system can be developed; the server reports it as such and production
configuration refuses it.

## Not implemented

| Capability | Reason |
| --- | --- |
| macOS Automatic Assessment Configuration | Needs the `com.apple.developer.automatic-assessment-configuration` entitlement from Apple and a native module |
| Windows assigned access or a managed kiosk | Needs administrator rights and device management that personal laptops do not have |
| Operating-system-wide shortcut blocking | Would need drivers or hooks that amount to persistent system modification |
| Detecting a second device, a phone, or a person nearby | Out of scope for software on the laptop; this is what invigilators are for |
| Webcam, microphone, screenshots, keylogging, file or browser-history scanning | Excluded on privacy grounds |
