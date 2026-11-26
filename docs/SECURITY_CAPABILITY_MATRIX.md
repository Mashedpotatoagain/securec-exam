# Security Capability Matrix

This document states, control by control, what SecureC Exam **prevents**, what it
only **detects**, and what it **does not support**, per platform, and what
evidence exists for each statement.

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

## Examination window

| Control | Windows 10/11 | macOS | Linux X11 | Linux Wayland | Evidence |
| --- | --- | --- | --- | --- | --- |
| Full-screen kiosk window, no menu, no resize | Partial: Alt+Tab, the Windows key and Ctrl+Alt+Del still work | Prevents process switching, Dock and menu bar while in kiosk | Partial: window-manager shortcuts still work | Partial: compositor shortcuts still work | Enter/leave logic: Windows e2e in dry run. The check that the window really entered kiosk mode (the client shows "Active, not full screen" otherwise): Unit. Real kiosk on any platform: **manual check pending** |
| Kiosk is always released on submit, emergency exit, crash or quit | Yes | Yes | Yes | Yes | Windows e2e (dry run) asserts the released state after submission and emergency exit. Real release: manual check pending |
| A second window or a second copy of the application | Prevents | Prevents | Prevents | Prevents | Windows e2e (`window.open` refused, one window). Second copy: observed on Windows during test development, not asserted by a test |
| Navigation to external pages, new windows, external protocols | Prevents | Prevents | Prevents | Prevents | Unit; Windows e2e (navigation refused, address unchanged) |
| Requests to hosts other than the examination server (this application only) | Prevents | Prevents | Prevents | Prevents | Unit (allow-list, Content Security Policy); Windows e2e (request to another host refused) |
| Page code cannot reach Node.js or the file system | Prevents | Prevents | Prevents | Prevents | Windows e2e (no `require`, no `process`, fixed bridge surface); Unit (IPC sender and argument validation) |
| Developer tools and test hooks in packaged builds | Prevents | Prevents | Prevents | Prevents | Unit (allowed only in an unpackaged build); code reading of the main process. The packaged Windows build was started but this was not probed in it |
| Exclude the window from screen capture | Prevents on Windows 10 2004 and later | Partial: tools using ScreenCaptureKit on recent macOS may still capture | Unsupported | Unsupported | **Manual check pending** on Windows; Not run on macOS |

The network restriction covers this application's own requests. It does not and
must not restrict the rest of the laptop.

## Focus and application switching

| Control | Windows 10/11 | macOS | Linux X11 | Linux Wayland | Evidence |
| --- | --- | --- | --- | --- | --- |
| Window focus loss and return | Detects | Detects | Detects | Detects | Windows e2e (editing locks, event recorded and classified, session continues after return) |
| Which application took focus | Detects (foreground window process) | Detects (`lsappinfo`) | Detects when `xprop` is installed | Unable to verify | Unit (classification for all three); Windows probe. macOS, Linux: Not run |
| Distinguish system dialogs, notifications and assistive tools from an application switch | Partial: known shell, consent and assistive processes | Partial: known system agents | Partial | Unable to verify | Unit, including an exhaustive property test |
| Screen lock | Detects | Detects | Unable to verify | Unable to verify | Unit (classification). A real lock: manual check pending |
| Sleep and resume | Detects | Detects | Detects | Detects | Unit (classification). A real suspend: manual check pending |

An event is reported as `APPLICATION_SWITCH_CONFIRMED` only when another
application is in the foreground **and** either the task switcher or a switching
key was seen, or it stayed in front for the dwell period (5 s by default).
Everything else is `EXAM_FOCUS_LOST` at a lower confidence, which a strict policy
turns into suspension for human review and never into automatic finalisation.
A person pressing Alt+Tab and returning within the dwell period without the
switcher being observed is therefore recorded at low confidence: this is a
detection gap accepted in favour of not penalising notifications and dialogs.

## Clipboard and external content

| Control | All platforms | Evidence |
| --- | --- | --- |
| Ctrl+V, Cmd+V, Shift+Insert of outside text into the editor or the input box | Prevents | Unit; Windows e2e (blocked, student warned, server records the length only, the text is in no stored revision) |
| Context-menu paste | Prevents (the context menu is disabled) | Unit |
| Drag and drop of files or text | Prevents | Unit; Windows e2e |
| Middle-click selection paste (Linux) | Prevents | Unit only. Linux: Not run |
| Reading the system clipboard | Never done | By construction: the code has no clipboard read. The marker format carries no content |
| Copy and paste inside the editor | Allowed through an in-memory clipboard when the policy permits | Unit |
| Copying question text out of the application | Prevents | Unit |
| A paste from another real application through the real system clipboard | Prevents (by the same handler) | **Manual check pending** on every platform |
| Large or unusual insertions | Detects, advisory only | Unit |
| Typing code in by hand from another device or from paper | Unsupported: not detectable | n/a |

## Environment checks

| Check | Windows 10/11 | macOS | Linux | Evidence |
| --- | --- | --- | --- | --- |
| Running inside a virtual machine | Detects (system manufacturer and model) | Detects (`kern.hv_vmm_present`) | Detects (`systemd-detect-virt`, DMI) | Unit (parsers, common guests, physical machines not flagged); Windows probe on a physical machine only. **No test inside a real virtual machine on any platform** |
| Virtualisation software installed, or hardware virtualisation enabled | Not treated as a finding | Not treated as a finding | Not treated as a finding | Unit; by design |
| Remote desktop session active | Detects RDP sessions | Unable to verify | Detects xrdp sessions by environment | Unit; Windows probe in a local session only. **No test inside a real remote session** |
| Remote-access tool process running (AnyDesk, TeamViewer, RustDesk, VNC, Chrome Remote Desktop host) | Detects process; session state unable to verify | Same | Same | Unit (catalogue, matching, honest summary); Windows probe (process list read) |
| Conferencing or capture tool running (Zoom, Teams, OBS) | Detects process; sharing state unable to verify | Same | Same | Unit; Windows probe |
| Number of displays and changes | Detects | Detects | Detects | Unit; Windows probe (single display) |
| Clock offset from the server | Detects | Detects | Detects | Unit; Windows e2e |

Only names on the configured prohibited list are compared, locally. Matches are
reported by label; the process list as a whole never leaves the laptop. The
application never terminates another program. A technically capable student can
rename a process, so a clean result is not proof of absence.

## Server-side controls (platform independent)

| Control | Type | Evidence |
| --- | --- | --- |
| Single session per student per examination | Prevents | Server test; database unique constraint |
| A second running copy while the first is alive | Prevents | Server test (guarded by a mutation check) |
| Server-held deadline, unaffected by the client clock and by restarts | Prevents | Server test; Windows e2e (deadline unchanged after crash recovery) |
| No question access before the start | Prevents | Server test (mutation check); Windows e2e |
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
