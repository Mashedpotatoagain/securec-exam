# Student guide

How to take a C programming examination with SecureC Exam on your own laptop: what you will see,
what the application does on your computer, and what to do when something goes wrong.

> **Status of this build.** The student application has been run on Windows 11 only. On macOS and
> Linux the code exists but has **not yet been verified** on a real machine. The full-screen
> examination window, screen-capture protection and the real system clipboard were **not
> exercised by the automated tests** and still need a manual check. See `docs/TESTING_REPORT.md`,
> `docs/PLATFORM_COMPATIBILITY.md`, `docs/SECURITY_CAPABILITY_MATRIX.md` and
> `docs/KNOWN_LIMITATIONS.md`. Expect a supervised practice examination before any graded one.

## Contents

1. [Before the examination day](#1-before-the-examination-day)
2. [Starting the application](#2-starting-the-application)
3. [Signing in](#3-signing-in)
4. [Joining with the access code](#4-joining-with-the-access-code)
5. [System checks](#5-system-checks)
6. [The examination and monitoring notice](#6-the-examination-and-monitoring-notice)
7. [What the application does, and does not do, on your laptop](#7-what-the-application-does-and-does-not-do-on-your-laptop)
8. [The waiting room](#8-the-waiting-room)
9. [The examination screen](#9-the-examination-screen)
10. [Compiling and running your code](#10-compiling-and-running-your-code)
11. [Autosave](#11-autosave)
12. [Copy and paste](#12-copy-and-paste)
13. [If you switch away from the examination window](#13-if-you-switch-away-from-the-examination-window)
14. [When typing is suspended](#14-when-typing-is-suspended)
15. [Losing the network](#15-losing-the-network)
16. [If the application or the laptop crashes](#16-if-the-application-or-the-laptop-crashes)
17. [Asking for help](#17-asking-for-help)
18. [Emergency exit](#18-emergency-exit)
19. [Time: pauses, extensions and the last minutes](#19-time-pauses-extensions-and-the-last-minutes)
20. [Submitting and your receipt](#20-submitting-and-your-receipt)
21. [After the examination](#21-after-the-examination)
22. [Accessibility](#22-accessibility)

## 1. Before the examination day

- **Install the application** only from the installer your institution gives you. The Windows
  installer is configured to install for your user account without administrator rights.
- **Supported systems** (as coded): Windows 10 version 2004 or later and Windows 11; macOS 12 or
  later; Linux (Ubuntu, Debian, Fedora). Only Windows 11 has been verified so far. On an
  unsupported system the application says so; ask about the supervised laboratory option.
- **Take the practice examination** if one is offered. It uses the same screens and checks, and
  it finds problems with your laptop while there is time to fix them.
- **On the day**, bring your charger, connect to the examination network, and close video-call,
  screen-sharing, screen-recording and remote-access applications (Zoom, Teams, Discord, AnyDesk,
  TeamViewer, OBS and similar). Disconnect any second monitor unless you have an approved
  accommodation. Keep at least 200 MB of disk space free.
- Do not run the application inside a virtual machine or over Remote Desktop.

## 2. Starting the application

Only one copy of the application can run at a time; starting it again brings the existing window
to the front. If the installer already contains the server address, you go straight to sign-in.
Otherwise you see **Examination server**: type the address your institution gave you into **Server address** (for example
`https://exam.example.edu`) and press **Connect**. The address is checked before anything is sent
to it. If it is refused you are told why, for example "The address must start with https://",
"That address is not a SecureC Exam server." or "The server could not be reached. Check the
address and your network connection."

## 3. Signing in

The **Sign in** screen offers one or both of these, depending on your institution:

- **Sign in with (your institution's provider).** Your web browser opens for the institutional
  sign-in and you return to the application afterwards. If that does not complete in time you
  see "Sign-in timed out. Try again."
- **An examination credential.** Enter your **Roll number or institutional email** and the
  **Examination credential**, the one-time code from the invigilator (like `ABCD-EFGH-JKLM`).

The credential is tied to the first laptop that uses it. On a second device you see "This
examination credential has already been used on another device. Ask an invigilator to issue a new
one." A wrong entry gives "Incorrect identifier or examination credential"; after several wrong
attempts in a minute you must wait. The application is for students only; staff use the portal.

## 4. Joining with the access code

**Join an examination** shows your name, roll number and email as they appear on the examination
roster. You cannot change them here. **If they are wrong, tell an invigilator now.** Then type
the **Examination access code** that is announced in the room and press **Join**.

| Message | What it means |
|---|---|
| "That access code is not valid for any examination you are registered for." | The code is mistyped, or you are not on the roster for that examination. |
| "This examination is not open for entry." | The examination has not been published yet, or has been cancelled. |
| "This access code has expired. Ask an invigilator." | The code's validity has passed. Students who had already joined can still return. |
| "SecureC Exam (version) or later is required. You have (version)." | Install the current version from your institution. |
| "Your examination is open on another device or window. Close it there first, or ask an invigilator." | Your session is still active somewhere else. |
| "Too many attempts. Wait a minute and try again." | You tried to join too often in one minute. |

## 5. System checks

After joining, the **System checks** screen runs automatically. Each check shows a result:

| Label | Meaning |
|---|---|
| **Passed** | The check was carried out and nothing was found. |
| **Warning** | Something was found, but this check is advisory for this examination. You can continue. |
| **Action needed** | A mandatory check failed. You cannot continue until it is fixed or the instructor records an exception for you. Tell an invigilator; an invigilator cannot record one alone. |
| **Could not be verified** | The application could not determine the answer on your system. It is shown as such and is never counted as passed. |
| **Exception granted** | An invigilator has recorded a documented exception for you for this check. |

Each check is also tagged **Mandatory** or **Advisory**. Your instructor decides which checks are
mandatory; the list below gives the defaults.

| Check | What it looks at | Default |
|---|---|---|
| Application version | You have at least the version the examination requires. | Mandatory |
| Signed in | You are signed in. | Mandatory |
| Eligibility | You are on the roster. | Mandatory |
| Examination availability | The examination is open for entry. | Mandatory |
| No other active session | Your examination is not open elsewhere. | Mandatory |
| Autosave service | The server can store your work. | Mandatory |
| Compiler service | A compile-and-run worker is connected. | Advisory |
| Operating system | Your operating system version is supported. | Mandatory |
| Server connection | The application can reach the server, and how long the answer took. | Mandatory |
| Clock | How far your clock is from the server's. More than two minutes is flagged. The server's clock is the one that counts. | Mandatory |
| Examination window | A display is available for the full-screen examination window. Full-screen mode itself is applied and confirmed when the examination starts, not during this check. | Mandatory |
| Focus monitoring | The application is told when its window loses focus. Which application took focus is a separate check (the next one). | Mandatory |
| Foreground application check | Whether the application can tell *what* took focus, so that a system dialog is not mistaken for another program. | Advisory |
| Paste protection | A test paste and a test drop into a hidden field were both blocked. | Mandatory |
| Screen-capture protection | Whether the window can be hidden from screen capture on your system. | Advisory |
| Virtual machine | Whether the system identifies itself as virtual hardware. | Mandatory |
| Remote access | Whether this is a Remote Desktop session, and whether a listed remote-access tool is running. | Mandatory |
| Prohibited applications | Whether a listed screen-sharing or screen-recording application is running. | Mandatory |
| Displays | How many displays are connected, against the number permitted (normally one). | Mandatory |
| Local recovery storage | The application can write its local safety copy of your work, and whether it is encrypted. | Mandatory |
| Free disk space | At least 200 MB free. | Advisory |
| Accessibility settings | Font scaling, themes and keyboard operation are available. | Advisory |

- **Run checks again** after you have fixed something: closed the listed application, unplugged
  the extra display, set the date and time to automatic, joined the examination network.
- **Continue** is enabled only when every mandatory check has passed or has an exception.
- **Request assistance** shows "Raise your hand and show this screen to an invigilator. They can
  grant a documented exception if one applies." It does not send a message; raise your hand.

## 6. The examination and monitoring notice

Before you can enter, the application shows the **Examination and monitoring notice**: what is
recorded, what is not, who can see it, what happens if something is flagged, and how to leave.
Read it, tick **I have read this notice and the examination rules.** and press **Enter waiting
room**. Monitoring starts when you enter the examination and stops when your session ends. Where
your institution has set them, the notice also shows its support contact, its procedure for
contesting a flag, and the address of its privacy notice (the application cannot open web pages).

## 7. What the application does, and does not do, on your laptop

Three words are used carefully here. **Prevented**: the application stops it from happening
inside its own window. **Detected**: the application notices it and reports it, but does not
stop it. **Not supported**: the application cannot do it on that system, and says so.

### What it does

| Area | What happens | Kind |
|---|---|---|
| Pasting from outside | Paste and drag-and-drop into the editor and the input box are cancelled before the editor sees them. | Prevented (inside the application). Verified with simulated paste events and a built-in self-test; the real system clipboard has not yet been verified by automated tests. |
| Copying out | When you copy inside the examination, other applications receive an empty text, not your code. Text in the question cannot be copied. | Prevented (inside the application) |
| Leaving the window | Operating-system shortcuts remain available. Leaving the examination window is noticed and classified. | Detected, not prevented |
| Full-screen window | The window is put into full-screen mode, on top, while the examination is active. The application then checks that the window really entered that mode; if it cannot confirm it, Examination mode shows "Active, not full screen". | A restriction on the application's own window. Not yet verified on a real screen. |
| Screen capture of the window | On Windows 10 version 2004 or later the application asks the operating system to leave the window out of screenshots and recordings made through it. On macOS the window is marked as not shareable, and whether that has any effect cannot be checked. On Linux this is not available. A camera, a capture device or a virtual-machine host is outside the application's reach on every system. | Partly prevented on Windows (not yet observed on a real screen); cannot be verified on macOS; not supported on Linux |
| Virtual machine | The hardware manufacturer, model and BIOS vendor and version are read locally to recognise virtual hardware. The serial number is not read. | Detected |
| Remote Desktop and remote-access tools | The session type is read, and running programs are compared with a fixed list. | Detected |
| Screen-sharing and recording tools | Running programs are compared with a fixed list, at the checks and about every 20 seconds during the examination. | Detected |
| Extra displays | The number of connected displays is counted. | Detected |
| Large edits | A single edit that inserts a lot of text at once is noted for a reviewer. It proves nothing and never suspends or ends your examination by itself. | Detected (advisory) |

### What is recorded and sent to the server

- Your identity from the roster; your operating system and its version; the application version;
  a random identifier of this installation.
- The code you write, saved every few seconds, and the results of compiling and running it.
- Whether the application is connected, which question is open, and how long the editor has been
  in use or idle.
- Each loss of focus: when, for how long, and what kind of thing took focus (a system dialog, an
  assistive tool, another application). If the examination's policy says so, the **name of the
  program** that took focus is recorded. Window titles and contents are never read.
- Each blocked paste or drop: the fact, the time, how it was attempted (for example Ctrl+V) and
  the **length** of the text. The text itself is not kept or sent.
- Matches against the prohibited list (for example "Zoom"), the result of the virtual-machine
  check, and the number of displays.
- The result and short description of every system check.

### What it does not do

- It does not log keystrokes, take screenshots, record the screen, or use the camera or the
  microphone.
- It does not read, search or upload your files, your browser history, your messages, or other
  applications' windows.
- It does not read the clipboard at any time other than the moment of a paste into the
  examination, and then only to count the length of a paste it has blocked.
- It does not send the list of programs on your computer anywhere. The list is read on your
  laptop, compared with the prohibited list, and discarded; only matches are reported.
- It does not close or interfere with your other applications (it asks you to close them),
  install services or drivers, or change any operating-system setting while it runs. One
  exception concerns installing, not running: the Linux package, like other packaged desktop
  applications there, adds a launcher link and an AppArmor profile for itself, and removes them
  when it is uninstalled. (The Linux package has not been built or tested yet.)
- Nothing runs after you leave the examination. The detectors exist only in examination mode.

### What stays on your laptop

The application keeps a small data folder of its own (on Windows normally under `%APPDATA%`):

- its settings: a random installation identifier and the server address;
- a safety copy of your answers for the current examination, encrypted with your operating
  system's key store where one is available (the Local recovery storage check says when it is
  not). It is deleted once the server confirms your submission. A copy left by a session that
  ended another way is kept in case staff authorise a recovery, and is removed automatically
  when the application is next started after it has been untouched for 30 days.

Uninstalling the application and deleting that folder removes everything.

## 8. The waiting room

The **Waiting room** shows the examination name, its duration, your name, roll number, group and
your session code, with "You are checked in. The examination will open here when the instructor
starts it." Keep the window open; the examination screen opens by itself when it starts.

- If you arrive after the start and late entry is closed, you see "The examination has started.
  Entry is closed for late arrivals; an invigilator must admit you." Raise your hand.
- If the network drops you see "Connection lost. Reconnecting. Stay on this screen."

## 9. The examination screen

**Top bar.** Your institution, the examination, your name, roll number, group and session code,
then four status indicators: **Time remaining** (the server's clock; "Paused" during a pause),
**Connection** (Connected, Reconnecting, Offline), **Autosave** ([section 11](#11-autosave)) and
**Examination mode** (Active; "Active, not full screen" if the application could not confirm that
its window entered full-screen mode; or Not active). Each shows a symbol as well as a colour.
**A−** and **A+** change the text size; the list beside them switches between Light, Dark and
High contrast. **Emergency exit** is at the right ([section 18](#18-emergency-exit)).

**Left side.** The questions with their marks and progress (Not started, In progress, Marked as
submitted), and the open question's text, formats, constraints, limits and samples. **Use as
input** copies a sample's input into the Standard input box.

**Right side.** The toolbar (Save, Compile, Run, Run sample tests, Stop execution, Submit
question if your examination allows it, Session records, Request assistance, Final submit), the
code editor, the **Standard input** box and the results. Your name, roll number and session code
appear faintly behind the editor.

## 10. Compiling and running your code

Your program is compiled and run on the examination server's workers, never on your laptop.

- **Compile**: compiles the open question's code and shows the compiler messages.
- **Run**: compiles, then runs the program with whatever is in **Standard input**, and shows the
  program output, any error output, the exit code, and the CPU time and memory used.
- **Run sample tests**: runs the program against the samples in the question and shows, for each,
  the input, the expected output, your output and Passed or Wrong output.
- **Stop execution**: cancels a compile or run that is waiting or running.

Your code is saved on the server before every compile or run. Results you may see: Compiled successfully; Compiled with warnings; Compilation error;
Compilation timed out; Ran successfully; Runtime error; Segmentation fault; Time limit exceeded;
Memory limit exceeded; Output limit exceeded; Execution cancelled; "The output was cut off at the
limit."

| Message | What to do |
|---|---|
| "Waiting in the queue (position N)" | Wait. Many students are compiling at once. |
| "You are compiling too often. Wait a moment and try again." | There is a limit per minute (12 by default). |
| "A compile or run is already in progress." | Wait for it or press Stop execution. |
| "The compile service is not available right now. Your code has been saved." | Keep writing. Tell an invigilator. |
| "The compile service is busy. Your code has been saved; try again shortly." | Try again in a few seconds. |
| "The compile service did not answer in time. Your code is saved; try again." | Try again; tell an invigilator if it repeats. |
| "Compiling needs a connection to the examination server. Your code is saved on this computer." | The network is down. See [section 15](#15-losing-the-network). |

**Sample tests and hidden tests.** The samples in the question are for you: you see their inputs
and expected outputs and can run them as often as the limit allows. Your final answers are also
run against **hidden tests** after you submit. Hidden inputs and expected outputs are never sent
to your laptop, and their results are not shown in the application. Passing every sample does not
guarantee passing every hidden test, so think about edge cases.

**Submit question** (when available) only marks a question as finished for your own tracking and
for the invigilator's view. You can **Reopen question** and keep changing it until the final
submission.

## 11. Autosave

Your work is saved automatically on your laptop (about every two seconds after a change) and on
the server (about every five). It counts as saved only when the server has acknowledged it.
**Save** does both immediately.

| Autosave shows | Meaning |
|---|---|
| **Saved** | The server holds everything you have typed. |
| **Saving** | A change is being written. |
| **Sending** | Saved on this computer; being sent to the server. |
| **Saved locally** | The connection is down. Your work is on this computer and will be sent when the connection returns. |
| **Held** | The session is not accepting changes at the moment (for example it is suspended). Your work is saved on this computer. |
| **Not saved** | The last save was not accepted. Hover over the indicator for the reason and tell an invigilator. |

## 12. Copy and paste

- You can copy, cut and paste **inside** the examination: between parts of your code, between
  questions, and between the editor and the Standard input box. (Your instructor can turn this
  off.)
- Anything copied **outside** the examination cannot be pasted in. This covers Ctrl+V or Cmd+V,
  Shift+Insert, middle-click paste on Linux, the paste event from a menu, and drag-and-drop. You
  see "Pasting from outside the examination is not allowed. The paste was blocked." and the
  attempt is reported with its length, not its content.
- Code copied inside the examination is not placed on the system clipboard as text, so you cannot
  paste it into another program. The right-click menu is turned off.
- Depending on the policy, a blocked paste may only be recorded, may show you a warning, or
  after repeated warnings may suspend your session for an invigilator to review.

## 13. If you switch away from the examination window

The application does not stop you from leaving its window. It notices when the window loses
focus, saves your work at once, and works out what happened: the screen was locked or the laptop
went to sleep; a system dialog or an assistive tool took focus; another application took focus
briefly; or another application took focus and stayed in front.

A **confirmed switch to another application** is reported only when another program is in front
and either you visibly chose to switch (for example with the task switcher) or it stayed in front
for at least five seconds. Everything else is reported as a loss of focus with lower confidence.
On Linux with Wayland the system does not let any application see what has focus, so every loss
is reported as "unknown" for a person to review. While the window is not in front, typing is
suspended and you see "The examination window lost focus"; press **Continue the examination**.

What happens next depends on the policy your instructor chose. **Monitor**: it is recorded.
**Standard**: you get a warning, and repeated confirmed switches suspend your session for review.
**Strict**: a loss of focus suspends your session for review, and a *confirmed* switch to another
application can finalise your examination with the work saved so far. A warning is a dialog
titled **Examination notice**; press **I understand** to continue.

An examination is finalised automatically only for a confirmed condition; anything less certain
is suspended for a person to review. A flag is not a finding of misconduct, and every such
decision is reviewed by a person.

**Contesting a flag.** **Session records**, in the toolbar and on the final screen, opens
**Records for your session**: each incident recorded against your session, what was done about it
("Recorded only", "You were warned", "Your session was suspended for review", "Your examination
was finalised") and where its review stands. **Record an objection** stores your statement (5 to
2000 characters; it cannot be edited afterwards) with the incident for the person who reviews it.
It does not undo a warning, a suspension or a finalisation; only staff can. You can also tell
the invigilator or use your institution's procedure. See `docs/TESTING_REPORT.md` for how far
this screen has been verified.

## 14. When typing is suspended

The editor is locked, never cleared, whenever the examination cannot continue for the moment.

| Title on screen | What it means | What to do |
|---|---|---|
| The examination window lost focus | The window is not in front. | Press Continue the examination. |
| Your session is suspended | "An invigilator has been notified and will review it. Your work is saved." | Raise your hand if you need help. |
| Waiting for an invigilator | Your session needs an invigilator's authorisation (after an emergency exit, a restart, or a change of device). | Raise your hand. |
| The examination is paused | The clock is stopped. | Wait for the invigilator to resume. |
| Connection lost | The server cannot be reached. Your work is saved on this computer. | See the next section. |
| This examination is open elsewhere | Your session is active in another window or on another device. | Ask an invigilator. |
| Time is up | Your work is being submitted. | Wait. |
| Submitting your examination | "Please wait. Do not close the application." | Wait. |

## 15. Losing the network

- **Connection** changes to Reconnecting, then Offline. The application keeps retrying by itself.
- Your work continues to be saved on your laptop; **Autosave** shows Saved locally. When the
  connection returns, everything saved locally is sent automatically.
- By default editing stops while you are offline ("Connection lost"). Some examinations allow
  editing to continue for a limited time (two minutes by default). Compiling and running need
  the server.
- The examination clock is the server's and does not stop because you are offline. Tell an
  invigilator about any long interruption so that they can consider an extension.
- If time runs out while you are offline, the server finalises the work it already holds. Later
  work is kept on your laptop, and staff can add it through an authorised recovery.

## 16. If the application or the laptop crashes

Start the application again (restart the laptop first if you must), sign in, and enter the same
access code. Your work is restored from the server and from the copy on your laptop; work that
had not yet reached the server is taken from the laptop.

- If only the examination page failed, the screen is released at once and you see "The
  application restarted after a problem. Sign in again: your saved work is on this computer and
  on the server." The window is also released if the page stops responding or the application
  exits, so a fault should not leave you locked in a full-screen window.
- If the whole application restarted during the examination, the session normally shows
  **Waiting for an invigilator** until an invigilator authorises you (your instructor can allow
  an automatic return on the same laptop). The restart is recorded; it is not misconduct.
- If you must change laptops, an invigilator issues a new credential and authorises the session.
  Only work that reached the server is available on the new laptop.

## 17. Asking for help

Press **Request assistance**, describe the technical problem and press **Send to invigilator**.
You see "An invigilator has been notified." This is not for questions about the answers. If you
have asked several times in a few minutes, raise your hand instead. Messages from staff appear
at the bottom of the screen ("Announcement: ..." or "Invigilator: ..."). A formal warning is a
dialog titled **Message from the invigilator** that you must acknowledge.

## 18. Emergency exit

**Emergency exit** is always visible. Use it only if you must stop (you are unwell, there is an
emergency, or the laptop is failing).

- The dialog asks "Leave the examination?". You may give a reason. **Leave now** confirms;
  **Stay in the examination** cancels. Closing the window opens the same dialog.
- Your work is saved and the examination window is released, even if the server cannot be
  reached. This is normally immediate; if the server does not answer, the application waits a
  few seconds for it (up to about ten) before releasing the window anyway. The exit is recorded
  and an invigilator is alerted.
- **The clock keeps running.**
- To continue, press **Return to the examination**; an invigilator must then authorise you.
  Until then you see "Waiting for an invigilator".

## 19. Time: pauses, extensions and the last minutes

- If the instructor pauses the examination, the clock stops and typing is suspended for everyone.
  If you are given extra time, you see "Your examination time has been updated."
- The Time remaining indicator changes appearance for the last five minutes. Screen readers
  announce 10, 5 and 1 minutes remaining.
- When time is up the application submits your work automatically. The server accepts last edits
  that arrive within a few seconds of the deadline; otherwise it finalises what it already holds.

## 20. Submitting and your receipt

Press **Final submit**. The dialog **Submit the examination?** lists every question as "answer
written" or "no answer written"; after the final submission you cannot change your answers. Press
**Submit and finish**, or **Keep working** to go back.

**Your examination counts as submitted only when you see "Submission received".** Until then the
application keeps trying and says so: "Not submitted yet: the server could not be reached.
Retrying. Your work is saved on this computer." Do not close the application while it is trying.

The receipt shows the receipt code and submission identifier; the examination, your name and
roll number; the server's time of submission; how it was submitted (Submitted by you; Submitted
automatically when time ended; Finalised under the examination policy; Finalised by examination
staff; Recovered by examination staff); and, for each question, Submitted or Empty, its size and
the start of its SHA-256 checksum.

Write down or photograph the receipt code. If your examination was finalised other than by you,
the receipt gives the reason and says that the decision is reviewed by a person; to contest it,
open **Session records** below the receipt.

## 21. After the examination

- The screen confirms "Examination mode has ended and monitoring has stopped. You can close the
  application." Press **Quit**. Nothing keeps running; you may uninstall the application.
- Marks and hidden-test results are not shown in the application. Records are kept for the
  periods your institution has set (see its privacy notice), monitoring records for less time.
- If you believe a flag or a decision was wrong, record an objection under **Session records**
  before you quit, or tell the invigilator or use your institution's procedure.

## 22. Accessibility

- Text size (A− and A+) and Light, Dark and High contrast themes; the system high-contrast
  setting is honoured. The application is designed for full keyboard operation. An assistive
  tool that takes focus is recorded as such, with low confidence, not as a switch of application.
- If you have an approved accommodation (extra time, a second display, a particular tool), tell
  the invigilator before the checks, so an exception or an extension can be recorded.
- Screen-reader operation of the editor has not been formally tested in this build; see
  `docs/KNOWN_LIMITATIONS.md`.
