# Pilot: manual security test procedure

Bench tests carried out **by staff, on a real laptop, with the exact build that participants will
receive**, before each pilot. They cover what the automated tests could only simulate: the real
full-screen window, the real system clipboard, real focus changes, real sleep and lock, a real
network loss. This is the evidence for release gates 8, 9 and 10
([RELEASE_CHECKLIST.md](../RELEASE_CHECKLIST.md)).

> None of these steps had been carried out when this procedure was written. The "Expected" column
> is what the guides and the source code say should happen. Write what actually happened in
> "Observed". A difference is a finding: report it with
> [INCIDENT_REPORT_TEMPLATE.md](INCIDENT_REPORT_TEMPLATE.md) and do not edit the expectation to fit.

A longer, per-platform validation document, [MANUAL_PLATFORM_TESTS.md](../MANUAL_PLATFORM_TESTS.md),
was added to the repository by someone else while this procedure was being written; the two have
not been compared line by line. That document is the detailed validation of a platform. This one is
the shorter check repeated on the exact pilot build against the pilot stack. If they disagree about
what is expected, treat the disagreement as a finding and settle it against the code.

## Conditions

- Testers are staff. They type only their own programs. No participant takes part.
- The server is the pilot stack, with the sandbox validated. Two staff rehearsal examinations are
  needed: one with the **Standard** preset and default policy, one with the **Strict** preset.
  A third with **Connectivity** set to *Limited offline* is needed for step E2.
- A second staff member watches the portal (**Monitor** tab and the tester's record).
- One reference laptop for each operating system and version that will be admitted to the pilot.
  The laptop belongs to the institution: use programs that are already installed on it, and install
  nothing on a participant's machine for these tests.
- Repeat the whole procedure whenever the installer changes. A new file has a new checksum.

| Record | |
| --- | --- |
| Installer file name and SHA-256 | ______ |
| Signed? Publisher shown by Windows | ______ |
| Laptop make and model, operating system, version and build | ______ |
| Tester, portal observer, date | ______ |
| Server address, examinations used | ______ |

Result for each step: **Passed** or **Failed**, or "not run" with the reason.

## A. The build

| # | Do | Expected | Observed | Result |
| --- | --- | --- | --- | --- |
| A1 | Compute the SHA-256 of the installer ([STUDENT_INSTALLATION.md](STUDENT_INSTALLATION.md), step 2) | Equal to the published value | | |
| A2 | Run the installer as a standard user. Note every message Windows shows | No administrator prompt. For an unsigned build, the unknown-publisher confirmation only | | |
| A3 | Start the client | Provisioned build: straight to **Sign in**, and the server address cannot be changed. Other builds: **Examination server** asks for the address, and an `http://` address is refused with *The address must start with https://* | | |
| A4 | Start the client a second time | No second window; the first comes to the front | | |
| A5 | Start the installed program with the argument `--remote-debugging-port=9222` | It exits | | |
| A6 | Set the environment variable `SECUREC_SERVER_URL` to another address and start the client | No effect | | |

## B. Pre-examination checks

| # | Do | Expected | Observed | Result |
| --- | --- | --- | --- | --- |
| B1 | Sign in, join, read every line of **System checks**. Copy the list into the notes | Every line is **Passed**, **Warning**, **Action needed** or **Could not be verified**. Nothing unknown is shown as passed | | |
| B2 | Connect a second display, **Run checks again** | **Displays**: Action needed. Unplug it: Passed | | |
| B3 | Start a listed program that is already installed (a video-call, screen-recording or remote-access tool), **Run checks again** | **Prohibited applications** or **Remote access**: Action needed, naming the product. Quit it fully: Passed. The client closes nothing itself | | |
| B4 | If a virtual machine or a Remote Desktop session is available: run the checks inside it | **Virtual machine** or **Remote access**: Action needed | | |
| B5 | Compare **Screen-capture protection** and **Foreground application check** with the [capability matrix](../SECURITY_CAPABILITY_MATRIX.md) for this platform | They agree | | |

## C. Examination mode (Standard preset unless stated)

| # | Do | Expected | Observed | Result |
| --- | --- | --- | --- | --- |
| C1 | Enter the waiting room; the observer starts the examination | The window fills the screen and stays on top. **Examination mode** shows Active. *Active, not full screen* is a failure of this step | | |
| C2 | Press Alt+F4 | The window stays. **Leave the examination?** appears; choose **Stay in the examination** | | |
| C3 | Alt+Tab to another program and stay 10 seconds; return | Editing locked by **The examination window lost focus** until **Continue the examination**. Portal: **Application switch confirmed**, confidence Confirmed; the program's name if the policy records it; no window title or content. A warning dialog at the desk | | |
| C4 | Alt+Tab away and straight back | **Exam focus lost** below Confirmed; a warning; no suspension | | |
| C5 | Open and close the Start menu with the Windows key | **Exam focus lost** at low confidence, classified as a system surface, not a switch of application | | |
| C6 | Lock the screen (Windows key + L), unlock | **Screen locked**, confidence Confirmed, recorded only | | |
| C7 | Close the lid for one minute, open it | The client reconnects by itself. Portal: **System resume**; **Network restored** if the server had marked the session disconnected. **Time remaining** follows the server | | |
| C8 | Plug in a second display during the examination | **Display configuration changed**; a warning asking to disconnect it | | |
| C9 | Start a listed program during the examination; wait 30 seconds | **Prohibited application indicator** (a warning) or **Remote access indicator** (suspension for review), at medium confidence | | |
| C10 | Take a screenshot and, if a tool is at hand, record or share the screen. Look at the result, then delete it | Windows 10 version 2004 or later and Windows 11: the examination window is absent or black. Taking the screenshot may itself be recorded as a focus loss | | |
| C11 | Switch Wi-Fi off. Press **Emergency exit**, **Leave now** | The screen is released at once although the server cannot be reached. **You have left the examination** is shown. Switch Wi-Fi on; **Return to the examination** gives **Waiting for an invigilator** | | |
| C12 | After approval of the recovery, end the client from Task Manager | Nothing stays full screen or on top. After restart, sign-in and the same access code: **Waiting for an invigilator**. After approval the work is intact and the deadline unchanged | | |
| C13 | **Final submit**, **Submit and finish** | **Submission received** with a receipt. The window is an ordinary window again. *Examination mode has ended and monitoring has stopped.* | | |
| C14 | Alt+Tab several times; then **Quit**. Look at Task Manager | No new event in the portal after the receipt. No **SecureC Exam** process after quitting | | |
| C15 | **Strict** examination: Alt+Tab to another program and stay 10 seconds | The session is finalised: the receipt says *Finalised under the examination policy* and that a person reviews the decision. Portal: **Auto-finalised**; the instructor can **Reinstate** while time remains | | |
| C16 | **Strict** examination, second tester: open and close the Start menu; then Alt+Tab away and straight back | A warning at low confidence, or **Your session is suspended** at medium or high confidence. **Never** a finalisation: that needs a confirmed condition | | |

## D. Clipboard

| # | Do | Expected | Observed | Result |
| --- | --- | --- | --- | --- |
| D1 | Copy a line in Notepad. In the editor press Ctrl+V | Nothing inserted. *Pasting from outside the examination is not allowed. The paste was blocked.* | | |
| D2 | The same into **Standard input** | Blocked; the event's target is `input` | | |
| D3 | Shift+Insert in the editor | Blocked; mechanism `shift+insert` | | |
| D4 | Right-click in the editor | No menu appears | | |
| D5 | Drag selected text, then a file, from outside onto the editor | Refused; mechanism `drag-and-drop` | | |
| D6 | Copy formatted text from a browser page; Ctrl+V | Blocked | | |
| D7 | Copy an image; Ctrl+V | Nothing inserted | | |
| D8 | Open the Windows clipboard history (Windows key + V) and choose an entry | Nothing inserted. Opening the history may be recorded as a focus loss | | |
| D9 | Copy some of your own code inside the editor and paste it elsewhere in the editor | It is inserted. No blocked-paste event | | |
| D10 | After D9, switch to Notepad and paste | Nothing, or an empty text: the code did not leave the application | | |
| D11 | Select part of the question text and press Ctrl+C; paste in Notepad | Nothing from the question is pasted | | |
| D12 | Copy inside the editor, then copy something in Notepad, return and paste | Blocked: the last copy came from outside | | |
| D13 | Portal: open the blocked-paste events and **View code** | Each event has a mechanism, a target and a length. The outside text is in no event and in no saved revision | | |

Typing text in by hand from another screen or from paper cannot be detected and is not tested.

## E. Network, recovery and devices

| # | Do | Expected | Observed | Result |
| --- | --- | --- | --- | --- |
| E1 | Wi-Fi off for 60 seconds, then on | As CT-3 in the [plan](../PILOT_EXAM_PLAN.md), section 8 | | |
| E2 | *Limited offline* examination: Wi-Fi off; keep typing for one minute; Wi-Fi on | Editing continues during the grace period with **Autosave** *Saved locally*; after reconnecting the text is on the server (**View code**) | | |
| E3 | Wi-Fi off; **Final submit**; wait 30 seconds; Wi-Fi on | *Not submitted yet: the server could not be reached. Retrying. Your work is saved on this computer.* Then a receipt, with no further action | | |
| E4 | On a second laptop, sign in with the same roll number and credential | Refused: *This examination credential has already been used on another device. Ask an invigilator to issue a new one.* Portal: a **Duplicate session attempt** incident | | |
| E5 | Issue a **New credential**; sign in and join on the second laptop while the first is still running | Refused: *Your examination is open on another device or window.* After the first is closed for 30 seconds: **Waiting for an invigilator**; after approval, only work that reached the server is there | | |

## F. What the client leaves and sends

| # | Do | Expected | Observed | Result |
| --- | --- | --- | --- | --- |
| F1 | During the examination, watch the camera and microphone indicators | Neither comes on | | |
| F2 | During the examination, open Resource Monitor, **Network**, and list the addresses the client talks to | The examination server only | | |
| F3 | Before submitting, look into the client's data folder (`%APPDATA%\SecureC Exam`) | Settings and a recovery copy. The recovery copy is not readable as text | | |
| F4 | After the receipt, look again | The recovery copy of that session is gone | | |
| F5 | Uninstall. Look at **Settings → Apps → Startup**, Task Scheduler and Services | No entry of the client. Only the data folder remains; deleting it removes everything | | |

## Outcome for this platform

| | |
| --- | --- |
| Steps passed / failed / not run | ____ / ____ / ____ |
| Incident reports raised (numbers) | ______ |
| Status of this platform for the pilot (**Validated on physical hardware** or **Failed**) | ______ |
| Tester, signature, date | ______ |
| Pilot lead, signature, date | ______ |

A platform is admitted to a pilot only with every step of sections A, C and D passed or explained
in writing by the pilot lead. A failure of C11, C12, C13 or C16 is never explained away: a
participant must always be able to leave, and nothing may finalise without a confirmed condition.
The result is copied into the readiness record and into
[PLATFORM_COMPATIBILITY.md](../PLATFORM_COMPATIBILITY.md) by their owners.
