# Pilot examination plan

Plan for three supervised, **non-graded** pilot examinations of SecureC Exam.

> **Status: no pilot has taken place.** Release 0.1.0 is not ready for a graded examination
> ([KNOWN_LIMITATIONS.md](../KNOWN_LIMITATIONS.md)). This document is a plan. It contains no
> results, and nothing in it may be quoted as evidence that a pilot was run. Results go into a copy
> of [pilot/PILOT_REPORT_TEMPLATE.md](pilot/PILOT_REPORT_TEMPLATE.md), one per pilot, and only real
> participants in a real room can produce them.

**Contents:** [1 Hard preconditions](#1-hard-preconditions) · [2 The three pilots](#2-the-three-pilots) ·
[3 Objectives](#3-objectives) · [4 Entry criteria](#4-entry-criteria) · [5 Roles](#5-roles) ·
[6 Schedule](#6-schedule) · [7 Room set-up](#7-room-set-up) ·
[8 Controlled-test script](#8-controlled-test-script) · [9 What is measured](#9-what-is-measured) ·
[10 Exit criteria and the go/no-go rule](#10-exit-criteria-and-the-gono-go-rule) ·
[11 How results feed the release gates](#11-how-results-feed-the-release-gates) ·
[12 Documents and data](#12-documents-and-data) · [13 What a pilot cannot show](#13-what-a-pilot-cannot-show)

---

## 1. Hard preconditions

These are not targets. If one is not met, the pilot does not run.

1. **The execution sandbox has been validated on the worker host that will serve the pilot.**
   The validation is described in [SANDBOX_VALIDATION.md](SANDBOX_VALIDATION.md) (being written
   separately; it did not exist when this plan was written). Until it has passed on that host, no
   pilot with real students runs, of any size. Students' programs are untrusted code.
2. **A pilot never uses the development runner.** The runner `dev-unsafe` executes programs
   directly on the host with no isolation. On the pilot day the system administrator confirms, on
   the portal page **Administration → System status**, that every worker shows **Sandbox**
   `isolate`, **Self-test** *Passed* and **State** *Connected*, and that the worker log contains
   `self-test: passed (N probes, 0 failed, sandbox=isolate)`. A worker showing `dev-unsafe`, or a
   failed or unreported self-test, stops the pilot before students are admitted.
3. **The pilot server runs the production configuration.** `python -m app.cli check-config`
   prints `Environment: production` and `This configuration is acceptable for production.` That
   implies PostgreSQL, Redis, `https`, real secrets and demonstration mode off. In production the
   server gives jobs only to a worker that reports the `isolate` sandbox and a passed self-test.
   Never run `seed-demo` on the pilot server: it is refused there, and it creates accounts with
   published passwords.
4. **The pilot is not graded.** Nothing a participant writes, and no incident recorded, has any
   academic consequence. Participants are told so in writing before they agree to take part.
5. **Identities in the system are synthetic.** The rosters in `sample-data/pilot/` contain no real
   person. Each participant receives a slip with a synthetic roll number and a one-time examination
   credential. Institutional sign-in is not used. The only link between a person and a synthetic
   identity is the paper seat sheet kept by the invigilator, which is destroyed when the pilot
   report is signed.
6. **The institution has approved the pilot**: the participant information sheet, the privacy
   notice for the pilot, and how long pilot data is kept
   ([RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md), section 6). The application reads information
   from each participant's own laptop (see the [Student guide](STUDENT_GUIDE.md), section 7), so a
   notice is needed even though the roster is synthetic.
7. **Nobody is asked to weaken their laptop.** No participant is told to switch off antivirus,
   SmartScreen, Smart App Control or any other protection, or to run anything as administrator. A
   laptop that cannot install or run the client is replaced by an institution machine
   ([pilot/STUDENT_INSTALLATION.md](pilot/STUDENT_INSTALLATION.md)).

## 2. The three pilots

| | Pilot A | Pilot B | Pilot C |
| --- | --- | --- | --- |
| Participants | 5 to 10 | 20 to 30 | 50 to 100 |
| Duration | 30 minutes | 60 minutes | 90 to 120 minutes |
| Roster | `roster_pilot_a.csv` (10 identities, group A1) | `roster_pilot_b.csv` (30, groups B1 and B2) | `roster_pilot_c.csv` (100, groups C1 to C4) |
| Paper | `pilot_a_exam.json`: 3 questions, 30 marks | `pilot_b_exam.json`: 4 questions, 60 marks | `pilot_c_exam.json`: 6 questions, 100 marks |
| Identities with extra time | none | PB015 and PB030: 10 minutes | PC025, PC050, PC075, PC100: 15 minutes |
| Rooms | one | one room in two blocks, or two rooms | up to four rooms or blocks |
| Invigilators | 2, one with **May authorise recovery** | 2 group-limited + 1 for the whole examination | 4 group-limited + 1 for the whole examination |
| Designated test participants | 2 | 4 (2 in each group) | 8 (2 in each group) |
| Client build | unsigned pilot build | unsigned pilot build | signed build; see section 4 |
| Main question | Does it work at all with real people and laptops? | Do groups, group-limited staff and per-student deadlines work? | Does it hold at the size and length of a real examination? |

The paper for Pilot C is stored with a duration of 120 minutes. For a 90-minute sitting, set the
duration to 90 when creating the examination and leave out the last question (80 marks remain).
Papers are sized so that most participants finish some, not all, of the questions; finishing is not
the point. The data, and how it was checked, is described in section 12.

All three pilots use the settings intended for the first graded examination: policy preset
**Standard**, strict connectivity, one display, resuming after a restart needs approval, **Mock
examination** ticked. A setting is changed only for a recorded reason, because every change makes
the pilots less comparable. Behaviour under the **Strict** preset and under limited offline editing
is exercised on the bench by staff, not on participants
([pilot/MANUAL_SECURITY_TEST_PROCEDURE.md](pilot/MANUAL_SECURITY_TEST_PROCEDURE.md)).

## 3. Objectives

1. Find out whether participants can install the client, pass the pre-examination checks, write,
   compile, run and submit on their own laptops, on the real network, against the deployed server.
2. Observe, for the first time on real hardware and with real people, the behaviour the automated
   tests could only simulate: the full-screen examination window and its release, a paste from
   another application, a switch to another application, a network interruption, a killed client,
   an emergency exit, approval of a recovery, and submission.
3. Find out whether invigilators can run a room from the portal with the written checklists.
4. Confirm that every participant ends with exactly one finalised submission that matches what
   they saw, and that the exports open.
5. Measure what has never been measured: compile turnaround with GCC in the sandbox, server
   behaviour with real clients over a real network, and how often the monitoring raises an alert
   that has no cause in the room.
6. Produce the evidence that release gates 7 to 12, 14 and 15 need (section 11).

## 4. Entry criteria

The fifteen release gates are defined in [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md). The table
says what each pilot needs before it starts. "Passed" means the gate's own evidence exists and is
signed off; this plan does not record any gate as passed.

| Gate | Before Pilot A | Before Pilot B | Before Pilot C |
| --- | --- | --- | --- |
| 1 Functional tests | Passed on the exact revision deployed and packaged | same | same |
| 2 PostgreSQL and Redis tests | Passed | Passed | Passed |
| 3 Multiprocess session and deadline handling | Passed. The deployed stack already runs the API, the scheduler and the worker listener as separate processes | Passed | Passed with the number of API processes planned for Pilot C |
| 4 Sandbox initialisation, compilation, execution | Passed on the pilot worker host | same | Passed on every worker host used |
| 5 Sandbox security tests | Passed on the pilot worker host | same | Passed on every worker host used |
| 6 No fallback to unrestricted execution | Passed | Passed | Passed |
| 7 Production deployment exercised | The pilot stack is deployed from the release revision and the post-install verification in [INSTALLATION.md](INSTALLATION.md), section 8, is complete | same, and every deployment finding of Pilot A is closed | same, and every deployment finding of Pilot B is closed |
| 8 Clipboard protection on real hardware | The manual security test procedure has been completed with the pilot build on at least one reference laptop of every admitted platform | same | same, for every platform admitted to Pilot C |
| 9 Examination-mode behaviour on real hardware | As gate 8. In particular, release of the full-screen window on every exit path has been observed by a person | same | same |
| 10 Student platforms | Only platforms that passed gates 8 and 9 are admitted. Everyone else uses an institution machine, and that alternative is approved | same | Every platform the institution intends to permit is either validated or has an approved alternative |
| 11 Capacity | A load run against the pilot stack at twice the roster size (20 simulated students) with every save and submission acknowledged | 60 simulated students | 200 simulated students, with real workers compiling |
| 12 Backup and restoration | A backup has been taken and its checksum verified | A restore drill has passed on a scratch host ([BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md), section 5) | A restore drill has passed within the last 30 days |
| 13 Independent security review | Not required. No critical finding from any source is open | same | Recommended to have started. No critical finding from any source is open |
| 14 Institution policies | Participant information, pilot privacy notice and pilot retention periods approved | same | same, and the draft examination policy is the set of rules read out in the room |
| 15 Supervised pilot | not applicable | Pilot A met its exit criteria (section 10) | Pilot B met its exit criteria |

Further conditions:

- **Client build.** Pilots A and B may use an unsigned build, with participants told in advance
  what Windows will show and how to verify the checksum. Pilot C uses a signed build. If no signing
  identity exists by then, running Pilot C unsigned needs a written decision by the project owner
  and the institution's IT security contact, recorded in the pilot report. An unsigned build is not
  acceptable for a graded examination.
- **The build is frozen.** The installer handed to participants is built from the revision that
  passed gate 1, its SHA-256 is published with it, and nothing is rebuilt between the manual
  security test and the pilot. The installer that existed when this plan was written predates
  later changes to the client source; see [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md), section 2.
- **Staff are trained.** Every invigilator has completed
  [pilot/INVIGILATOR_CHECKLIST.md](pilot/INVIGILATOR_CHECKLIST.md) once on a staff-only rehearsal
  examination on the pilot stack.

## 5. Roles

| Role | Person | Responsibilities |
| --- | --- | --- |
| Pilot lead | ______ | Owns this plan. Confirms the preconditions and entry criteria in writing. Takes the go/no-go decision. Signs the report |
| Instructor | ______ | Creates the examination, questions, roster, credentials and staff assignments ([pilot/INSTRUCTOR_SETUP.md](pilot/INSTRUCTOR_SETUP.md)). Publishes, starts, pauses. Grants extensions. Reviews incidents. Runs the submission verification |
| System administrator | ______ | Server, worker, backups, logs. Confirms the sandbox status before and after. Runs [pilot/TECHNICAL_RECOVERY_PROCEDURE.md](pilot/TECHNICAL_RECOVERY_PROCEDURE.md) if needed |
| Invigilators | ______ | Supervise their group with the portal and on foot. Approve recoveries. Fill in incident reports |
| Observer | ______ | One per room. Does not help participants. Records times and what the designated test participants see, in the report tables |
| Designated test participants | ______ | Volunteers who run the controlled-test script (section 8) from a printed card. They are briefed beforehand and seated near the invigilator |
| Participants | synthetic roll numbers only | Sit the pilot as they would an examination. Fill in the feedback form |
| Institution contact | ______ | Approves the participant information, privacy notice and retention periods. Receives the report |

One person may hold two roles in Pilot A, except that the observer does nothing else.

## 6. Schedule

Times are relative to the pilot day, **D**. Pilots are at least one week apart. If a fix changes
the client or the server, gates 1, 8 and 9 are repeated on the new build and a new checksum is
published before the next pilot.

| When | What | Who |
| --- | --- | --- |
| D − 21 | Entry criteria reviewed gate by gate. Institution approvals requested. Participants invited with the information sheet and privacy notice | Pilot lead |
| D − 14 | Pilot stack deployed from the release revision. Post-install verification complete. Sandbox validation passed on the worker host | System administrator |
| D − 10 | Pilot installer built, with the server address provisioned. SHA-256 computed. Manual security test procedure completed on the reference laptops with that file | System administrator, pilot lead |
| D − 7 | Installer, checksum and [pilot/STUDENT_INSTALLATION.md](pilot/STUDENT_INSTALLATION.md) published on the institution's channel. Participants install and report the result | Instructor |
| D − 5 | Examination created, questions entered and read back by a second person, roster imported, staff assigned. Staff rehearsal examination run on the pilot stack | Instructor, invigilators |
| D − 2 | Load run at twice the roster size. Backup taken. Restore drill (B and C) | System administrator |
| D − 1 | Credentials issued and slips printed. Examination **published**. Day-before items of [EXAM_DAY_CHECKLIST.md](EXAM_DAY_CHECKLIST.md). Nothing is deployed after this point | Instructor, system administrator |
| D | The pilot (timetable below) | all |
| D + 1 | [pilot/SUBMISSION_VERIFICATION_PROCEDURE.md](pilot/SUBMISSION_VERIFICATION_PROCEDURE.md). Incidents reviewed. Exports, backup and logs stored | Instructor, system administrator |
| D + 3 | Feedback collated. Report drafted from the template | Observer, pilot lead |
| D + 5 | Go/no-go meeting. Decision recorded in the report. Seat sheet destroyed | Pilot lead |

Timetable on the day, relative to the start **S**:

| When | What |
| --- | --- |
| S − 60 | System administrator: sandbox status, `GET /api/v1/health/ready`, a test compile, a backup. Staff briefing. Room checked against section 7 |
| S − 40 | Doors open. Each participant receives a slip; the invigilator writes the seat number beside the synthetic roll number on the seat sheet. Participants join the network and start the client |
| S − 30 | Access code announced. Sign-in, system checks, notice, waiting room |
| S − 10 | Head count against the **Waiting room** counter. Rules read out, including: this is not graded; Emergency exit always works and the clock keeps running; the work counts as submitted only on **Submission received**. Designated test participants confirm they are prepared |
| S | Instructor presses **Start**. Observer notes the time and how long the papers take to open |
| S to end | Controlled tests at the times in section 8. Invigilators work from their checklist |
| end | Each session ends at its own deadline. Sessions with extra time end later |
| end + 5 | Every screen shows a receipt and the window is released. Anyone still locked in is a stop condition (section 10) |
| end + 10 | Feedback forms, about 10 minutes. Participants are shown how to uninstall |
| end + 30 | Staff debrief. Incident reports completed while memories are fresh |

## 7. Room set-up

- **Seats.** Numbered. Groups sit in separate blocks or rooms, so that a group-limited invigilator
  supervises exactly the people they can see in the portal. Designated test participants sit
  together, nearest the invigilator's station, at marked seats.
- **Power** at every seat. **Network**: every laptop reaches the server over HTTPS and WebSocket,
  with no sign-in page in between. Checked with a participant's laptop, not a staff one.
- **Invigilator station** for each group, behind the participants: a laptop with the portal open on
  the **Monitor** tab, a phone number for the system administrator, the printed checklist, blank
  incident report forms.
- **Observer seat** with a view of the designated test participants and a clock that shows seconds.
- **Board or projector** for the access code and announcements. Posted on paper: the network name,
  the server address if the build is not provisioned with it, and the SHA-256 of the installer.
- **Spare institution machines** with the pilot build installed and already checked: 1 for Pilot A,
  2 for Pilot B, 5 for Pilot C. These are also the approved alternative for laptops that cannot run
  the client.
- **Paper**: credential slips, seat sheet, controlled-test cards, incident report forms, feedback
  forms, the participant information sheet.
- **Not in the room**: any staff laptop running a development server or the development runner.

The full tick list is in [pilot/INVIGILATOR_CHECKLIST.md](pilot/INVIGILATOR_CHECKLIST.md).

## 8. Controlled-test script

Designated test participants perform these actions on purpose, at set times, so that the system's
response can be compared with what the guides and the code say it should be. Everything in the
"Expected" columns is **what the documentation and the source code say will happen**. Most of it
has never been observed on a real full-screen window, with a real clipboard or over a real network.
A difference between "expected" and "observed" is a finding, not a participant's mistake.

Rules for the tests:

- The invigilators know who the designated test participants are and at what times they act. Every
  incident a test creates is reviewed afterwards with the decision **No action needed** and the
  note "controlled test" and its number.
- The observer writes down the time, what the participant's screen showed and what the portal
  showed, in the tables of the report. Staff may photograph the staff portal. Nobody photographs a
  participant's screen without that participant's agreement.
- The tests assume the **Standard** preset with its default values: warnings before suspension 2,
  focus loss confirmed after 1500 ms, heartbeat every 5 s, *Unstable* after 15 s and *Disconnected*
  after 30 s without a report, strict connectivity, resuming without approval off.
- The same test is run by one designated participant in each group.

**Preparation, before starting the client.** Open Notepad. Type the marker
`PILOT-PASTE-TEST-ABCDEFGHIJKLM` (30 characters). Select exactly those 30 characters and copy them.
Leave Notepad open. Do not copy anything else until test CT-1 is done: copying inside the
examination replaces what is on the clipboard.

Times are minutes after the start, for Pilot A / B / C. Card X and card Y are given to different
participants.

### CT-1 External paste (card X, at 3 / 5 / 5)

| Step | Expected at the desk | Expected in the portal |
| --- | --- | --- |
| Click in the code editor and press Ctrl+V once | Nothing is inserted. The message *Pasting from outside the examination is not allowed. The paste was blocked.* appears. A dialog **Examination notice** says *Pasting from outside the examination is not permitted. The paste was blocked.*; press **I understand**. Work continues | An alert **External paste blocked**: severity Medium, confidence Confirmed, action taken **Warn and continue**. On the record, **Pastes blocked** is 1. The event's details give the mechanism `ctrl+v`, the target `editor` and the length 30. The pasted text appears nowhere |

Sources: [Student guide](STUDENT_GUIDE.md) section 12; `apps/student-desktop/security/pasteGuard.ts`;
`reportBlockedPaste` in `apps/student-desktop/src/exam/runtime.ts`; the Standard preset in
`services/backend/app/services/policy.py`.

### CT-2 Application switching (card X, at 6 / 10 / 10)

| Step | Expected at the desk | Expected in the portal |
| --- | --- | --- |
| **CT-2a, brief.** Press Alt+Tab to Notepad and come straight back, within one second | Editing is locked by a panel **The examination window lost focus** until **Continue the examination** is pressed. A dialog **Examination notice**: *The examination window lost focus. Stay in the examination window.* | An event **Exam focus lost** with a confidence below Confirmed, action **Warn and continue**. Never a suspension or a finalisation |
| **CT-2b, sustained.** Two minutes later, press Alt+Tab to Notepad, count ten seconds, come back | The same lock panel. A dialog **Examination notice**: *Switching to another application is not permitted during this examination.* | An alert **Application switch confirmed**: severity High, confidence Confirmed, action **Warn, then suspend**. **Focus losses** on the record has increased. The details name the program that took focus and say nothing about its window or content |
| **CT-2c, repeated** (Pilots B and C, one participant). Repeat CT-2b until it has been done three times | On the third confirmed switch: **Your session is suspended**. Editing, compiling and submitting are blocked. The clock keeps running | The session is **Suspended**. The invigilator goes to the desk, reads the events, presses **Resume** and records a review. The participant can edit again at once |

A switch is reported as confirmed only when another program is in front and either the switch was
visibly chosen or the program stayed in front for five seconds; anything else is a focus loss at
lower confidence. If a participant's system checks showed **Foreground application check** as
*Could not be verified*, the client cannot tell what took focus: CT-2b is then expected to produce
**Exam focus lost** at medium confidence with a warning, never a confirmed switch, and CT-2c never
suspends. What the participant can see while focus is elsewhere (the examination window is kept on
top) has not been observed: the observer writes it down.

Sources: [Student guide](STUDENT_GUIDE.md) section 13; `apps/student-desktop/security/focusClassifier.ts`;
`decide` in `services/backend/app/services/policy.py`.

### CT-3 Network interruption (card Y, at 3 / 5 / 5)

| Step | Expected at the desk | Expected in the portal |
| --- | --- | --- |
| Switch Wi-Fi off with the laptop's wireless key, or airplane mode, for 60 seconds | **Connection** shows Reconnecting, then Offline. A panel **Connection lost** locks editing: *Reconnecting to the examination server. Your work is saved on this computer and will be sent when the connection returns.* While the panel is shown, **Save**, **Compile**, **Run** and **Final submit** are disabled; **Emergency exit** stays available | **Connection** shows Unstable after about 15 seconds and Disconnected after about 30. The session is shown as **Disconnected**. **Heartbeat missing** and **Network disconnected** appear under **Security events** on the record, for information. No alert, no warning, no suspension |
| Switch Wi-Fi on again | Within a few seconds, without any action: **Connection** shows Connected, the panel disappears, **Autosave** returns to Saved. **Time remaining** has kept running: no time is given back | **Network restored** on the record, with the number of seconds offline. The session is **Writing** again. The deadline on the record is unchanged |

If the network is switched through a Windows menu, that menu takes focus and a low-confidence
**Exam focus lost** is also expected. Sources: [Student guide](STUDENT_GUIDE.md) section 15;
`heartbeat` in `apps/student-desktop/src/exam/runtime.ts`; `sweep_heartbeats` in
`services/backend/app/services/monitoring.py`.

### CT-4 Application closure (at 12 / 20 / 20)

| Step | Expected at the desk | Expected in the portal |
| --- | --- | --- |
| **CT-4a, close attempt** (card X). Press Alt+F4 | The window does not close. A dialog **Leave the examination?** offers **Leave now** and **Stay in the examination**. Press **Stay in the examination**; the examination continues | Nothing is recorded for the dialog itself |
| **CT-4b, emergency exit** (card X). Press **Emergency exit**, type the reason "controlled test CT-4b", press **Leave now** | The full-screen window is released at once. The screen **You have left the examination** says the work was saved and that an invigilator must authorise a return. Press **Return to the examination**: a panel **Waiting for an invigilator** | An alert **Emergency exit**, confidence Confirmed, and an incident. The session is **Awaiting recovery**. The timeline shows the reason. The clock keeps running |
| **CT-4c, killed client** (card Y, at 9 / 15 / 15). Type the comment `/* CT-4c */`, wait until **Autosave** shows Saved, then end the application from Task Manager (Ctrl+Shift+Esc, **SecureC Exam**, **End task**) | The window disappears; nothing stays locked. Start the client again, sign in with the same roll number and credential, enter the same access code: a panel **Waiting for an invigilator** | The session is **Awaiting recovery** with the reason *Application restarted during the examination*. Under **Security events** on the record: **Application crashed** (for information) and **Session recovery requested**. No alert is raised for these |

Task Manager takes focus before the application ends, so a focus-loss event may be recorded first.
Sources: [Student guide](STUDENT_GUIDE.md) sections 16 and 18; `apps/student-desktop/electron/main.ts`;
`join` in `services/backend/app/services/sessions.py`.

### CT-5 Authorised recovery (follows CT-4b and CT-4c)

| Step | Expected at the desk | Expected in the portal |
| --- | --- | --- |
| The invigilator comes to the desk, checks the slip against **Identity** on the record (roll number, session code, platform), and presses **Approve recovery** | The panel disappears. **Examination mode** shows Active and the window is full screen again. The code is as it was, including the `/* CT-4c */` comment. **Time remaining** continues from the server's clock | The session is **Writing**. The timeline names the invigilator. The deadline is the same as before the test. The audit trail has the approval. The invigilator records a review on the incident |

In Pilot C one further check: an invigilator who is limited to another group does not see this
participant in their **Monitor** table and cannot act on the session. Sources:
[Invigilator guide](INVIGILATOR_GUIDE.md) sections 8 and 10; `approve_recovery` in
`services/backend/app/api/v1/staff.py`.

### CT-6 Final submission

| Step | Expected at the desk | Expected in the portal |
| --- | --- | --- |
| **CT-6a, by hand** (card X, five minutes before the end). Press **Final submit**, read the list of questions, press **Submit and finish** | **Submission received**: *The server has confirmed your submission. Submitted by you.* A receipt with a receipt code, the server's time and, for each question, Submitted or Empty, its size and the start of its SHA-256. *Examination mode has ended and monitoring has stopped. You can close the application.* The window is no longer full screen. Write down the receipt code and the size and checksum of Q1. Then press Alt+Tab once | The session is **Submitted**. **Submissions** shows one row for each question, marked **Submitted by student**. The Alt+Tab after the receipt produces no event |
| **CT-6b, time runs out while connected** (card Y). Do not press **Final submit** | At zero a panel **Time is up** or **Submitting your examination**, for a moment, then **Submission received** | The session is **Submitted**. See the note below |
| **CT-6c, time runs out while disconnected** (Pilots B and C, one participant). Switch Wi-Fi off two minutes before the end and on again two minutes after it | First the panel **Connection lost**. At zero the panel **Submitting your examination** with *Time is up. Waiting for the connection to submit your work. It is saved on this computer.* After reconnecting: **Submission received**, *Submitted automatically when time ended* | About five seconds after the deadline the session is **Auto-submitted** with the work the server held. **Submissions** shows **Auto-submitted at deadline** |

**Note on CT-6b.** As the code stands, a client that is connected when its time runs out sends its
own final submission, and a submission that arrives within five seconds of the deadline is recorded
as the student's: the receipt says *Submitted by you* and the portal says **Submitted by student**,
although nobody pressed the button. **Auto-submitted at deadline** appears only when the server has
to finalise by itself, as in CT-6c. The guides can be read as saying otherwise. Record what is
shown; the wording is a finding to settle before a graded examination. Sources: `tick` and
`submitFinal` in `apps/student-desktop/src/exam/runtime.ts`; `submit_final` in
`services/backend/app/services/submissions.py`; `sweep_deadlines` in
`services/backend/app/services/monitoring.py`.

### Other checks made during the pilot

- **Extra time** (Pilots B and C). The identities listed in section 2 are given to participants who
  agree to stay. Their **Time remaining** is longer by the extra minutes, and their session ends
  that much later than the others.
- **Reference answer.** One staff member sits as the last identity of the roster (PA010, PB029,
  PC099), types the reference solution of question 1 and presses **Run sample tests**: both samples
  pass. After the end, **Submissions** shows 7/7 tests for that file. This is the check that the
  questions were entered correctly and that hidden tests are evaluated on the server.
- **Hidden tests stay hidden.** The observer confirms that the result table of **Run sample tests**
  lists the sample cases only.
- **Change of device** (Pilot C, one participant, with a spare machine). The invigilator issues a
  **New credential** on the **Roster** tab and approves the recovery. Only work that reached the
  server is on the new machine.
- **Worker stopped for three minutes** (Pilot B, at a time agreed with the pilot lead). Anyone who
  compiles sees *The compile service is not available right now. Your code has been saved.*
  Writing, saving and submitting continue. Compiling returns when the worker is back, without
  anyone restarting a client
  ([pilot/TECHNICAL_RECOVERY_PROCEDURE.md](pilot/TECHNICAL_RECOVERY_PROCEDURE.md), section 6).

## 9. What is measured

Targets are the pilot lead's proposal and are confirmed or changed, in writing, before each pilot.
Several have no baseline because nothing comparable has been measured; they are marked provisional.

| # | Measure | How | Pilot A | Pilot B | Pilot C |
| --- | --- | --- | --- | --- | --- |
| M1 | Participants who installed, verified the checksum and reached the sign-in screen without staff help | installation report at D − 7 | recorded | at least 90% | at least 95% |
| M2 | Participants who passed every mandatory check without a waiver | **Pre-examination checks** on each record | recorded | at least 90% | at least 95% |
| M3 | Present participants in the waiting room at the planned start | counters | 100%, or the start is delayed and the delay recorded | same | same |
| M4 | Time from **Start** until every paper is open | observer | recorded | 30 s or less (provisional) | 30 s or less (provisional) |
| M5 | Participants unable to leave examination mode by any exit path | observer, invigilators | 0 | 0 | 0 |
| M6 | Work that was shown as Saved and is missing afterwards | submission verification, feedback | 0 | 0 | 0 |
| M7 | Participants who started and have exactly one current finalised submission | submission verification | 100% | 100% | 100% |
| M8 | Receipts that match the server's record | submission verification | 100% of those noted | same | same |
| M9 | Controlled tests whose observed response equals the expected one | report tables | every difference explained | same, and fixed and re-tested before C | same |
| M10 | Suspensions or finalisations by policy with no cause observed in the room | incident review | 0 | 0 | 0 |
| M11 | Alerts with no cause observed in the room, per participant | incident export | recorded and classified | recorded and classified | limit set by the pilot lead after Pilot B |
| M12 | Compile or run requests refused because no worker was available | server log, feedback | 0 | 0 | 0 |
| M13 | Time from pressing **Run** to seeing the result, 95th percentile | job times on the server, observer samples | recorded | 10 s or less (provisional) | 15 s or less (provisional) |
| M14 | Server errors (HTTP 5xx) during the examination | server log | 0 | 0 | 0 |
| M15 | Sessions that showed **Not saved**, or ended with unsynced revisions | Monitor table | 0 | 0 | 0 |
| M16 | Hidden test input or expected output visible to a participant | observer | 0 | 0 | 0 |
| M17 | Workers showing `isolate` and a passed self-test at the start and at the end | **System status** | all | all | all |
| M18 | Feedback forms returned | count | recorded | at least 80% | at least 80% |

Also recorded without a target: operating systems and versions seen in the **Platform** column,
checks shown as *Could not be verified*, assistance requests, extensions granted, database growth,
and the peak of server processor, memory and database connections.

## 10. Exit criteria and the go/no-go rule

**Stop conditions.** If one occurs during a pilot, the instructor pauses the examination, the pilot
lead decides whether to continue, and the next pilot does not take place until the cause is found,
fixed and re-tested:

- a participant cannot leave examination mode (M5);
- a worker is found to be running anything other than `isolate` with a passed self-test, or there is
  any sign that a participant's program reached the network, the host or another participant's work;
- one participant sees another's code, questions or results, or anyone sees hidden test data (M16);
- work shown as Saved is lost (M6);
- the client is found to send content it must not send (clipboard text, file contents, a list of
  programs);
- a session is finalised by policy without a confirmed condition.

**Exit criteria.** A pilot has met its exit criteria when all of the following are true:

1. No stop condition occurred.
2. The submission verification procedure is complete and M7 and M8 are met.
3. Every controlled test either matched the expected response or its difference has an agreed
   explanation and an owner.
4. Every incident report of severity 1 or 2
   ([pilot/INCIDENT_REPORT_TEMPLATE.md](pilot/INCIDENT_REPORT_TEMPLATE.md)) is closed.
5. The targets in section 9 that apply to this pilot are met, or the pilot lead has recorded why a
   miss is acceptable. A miss on M5, M6, M7, M10, M16 or M17 is never acceptable.
6. The report is complete and signed by the pilot lead, the instructor and the system administrator.

**Go/no-go.** The pilots run in order: A, then B, then C. The pilot lead decides at the meeting on
D + 5, with the instructor and the system administrator, and writes the decision in the report.

- **Go** to the next pilot only if the exit criteria are met and the next pilot's entry criteria
  (section 4) are met.
- **Repeat** the same pilot at the same size if the exit criteria are not met, after the fixes.
- **No-go** for the whole series if a stop condition cannot be explained or fixed.
- Any change to the client or the server between pilots means: functional tests again, the manual
  security test procedure again on the new build, a new checksum, and the sandbox validation again
  if the worker changed.

Meeting the exit criteria of Pilot C does not make the release ready. It supplies the evidence for
gate 15 and part of the evidence for other gates. The remaining gates are decided on their own
evidence.

## 11. How results feed the release gates

| Gate | What the pilots contribute | What they do not replace |
| --- | --- | --- |
| 3 Multiprocess session and deadline handling | Deadlines observed on a multi-process stack, including identities with extra time and recovery after a killed client | The gate's own tests under concurrency |
| 4, 5, 6 Sandbox | M12, M13, M17: real programs compiled and run in the sandbox for the length of an examination | The sandbox validation and its security tests |
| 7 Production deployment exercised | Three examinations run end to end on the deployed stack, with its logs | Upgrade and rollback rehearsal |
| 8 Clipboard protection | CT-1 on every participant platform, with the real system clipboard | The bench procedure, which covers more ways of pasting |
| 9 Examination-mode behaviour | CT-2, CT-4, CT-5, CT-6 and M5 on real laptops | The bench procedure, including the Strict preset |
| 10 Student platforms | The list of operating systems that completed a pilot, from the **Platform** column | Bench validation of each platform |
| 11 Capacity | Server measurements at 10, 30 and up to 100 real clients | A load run at the intended examination size |
| 12 Backup and restoration | Backups taken before and after each pilot; a restore drill using pilot data | Nothing: the drill is the evidence |
| 14 Institution policies | The notice and rules as actually given to participants, and their feedback on them | The institution's approval |
| 15 Supervised pilot | The three signed reports | Nothing |

Gates 1, 2 and 13 take no evidence from a pilot. Results are entered in the readiness record
(`PRODUCTION_READINESS.md`) by its owner, citing the report by pilot and section.

## 12. Documents and data

Procedures and forms, in `docs/pilot/`:

- [INSTRUCTOR_SETUP.md](pilot/INSTRUCTOR_SETUP.md): creating the examination, questions, roster, credentials, staff
- [STUDENT_INSTALLATION.md](pilot/STUDENT_INSTALLATION.md): installing the pilot build and verifying its checksum
- [INVIGILATOR_CHECKLIST.md](pilot/INVIGILATOR_CHECKLIST.md)
- [MANUAL_SECURITY_TEST_PROCEDURE.md](pilot/MANUAL_SECURITY_TEST_PROCEDURE.md): bench tests by staff before each pilot
- [INCIDENT_REPORT_TEMPLATE.md](pilot/INCIDENT_REPORT_TEMPLATE.md)
- [TECHNICAL_RECOVERY_PROCEDURE.md](pilot/TECHNICAL_RECOVERY_PROCEDURE.md)
- [SUBMISSION_VERIFICATION_PROCEDURE.md](pilot/SUBMISSION_VERIFICATION_PROCEDURE.md)
- [STUDENT_FEEDBACK_FORM.md](pilot/STUDENT_FEEDBACK_FORM.md)
- [PILOT_REPORT_TEMPLATE.md](pilot/PILOT_REPORT_TEMPLATE.md)

Synthetic data, in `sample-data/pilot/`:

- `roster_pilot_a.csv`, `roster_pilot_b.csv`, `roster_pilot_c.csv`: synthetic identities in the
  reserved domain `example.edu`, in the format the roster importer accepts.
- `pilot_a_exam.json`, `pilot_b_exam.json`, `pilot_c_exam.json`: papers in the format of
  `sample-data/practice_exam.json`, with sample and hidden test cases. Topics: loops, arrays,
  strings, functions, structures, pointers, linked lists, dynamic memory.
- `reference_solutions/`: one C program for each of the 13 questions.

The data is checked by `scripts/pilot/verify_pilot_data.py`. On 2026-11-26, on the development
machine (Windows 11, `zig cc`, no isolation), it compiled every reference solution and ran it
against every test case: 13 questions, 91 test cases (26 sample, 65 hidden), 91 passed; and the
roster importer accepted all three rosters. That is a check of the data in development. It is not
evidence about GCC, the sandbox or a deployed server. Run it again after any change to the data:

```powershell
.venv\Scripts\python.exe scripts\pilot\verify_pilot_data.py
```

Existing guides this plan relies on: [Instructor guide](INSTRUCTOR_GUIDE.md),
[Invigilator guide](INVIGILATOR_GUIDE.md), [Student guide](STUDENT_GUIDE.md),
[Examination-day checklist](EXAM_DAY_CHECKLIST.md), [Troubleshooting](TROUBLESHOOTING.md),
[Backup and recovery](BACKUP_AND_RECOVERY.md), [Packaging guide](PACKAGING_GUIDE.md),
[Privacy policy template](PRIVACY_POLICY_TEMPLATE.md),
[Security capability matrix](SECURITY_CAPABILITY_MATRIX.md).

## 13. What a pilot cannot show

- That the sandbox contains hostile code. Participants are not attackers. That is what the sandbox
  security tests and the independent review are for.
- Anything about a second device, notes, or a neighbour. The software cannot see them
  ([KNOWN_LIMITATIONS.md](../KNOWN_LIMITATIONS.md)).
- Anything about a deliberately modified client.
- macOS or Linux, unless installers for them have been built, signed and bench-tested first. None
  exists today.
- Behaviour at a size larger than the pilot. Pilot C at 100 participants says nothing about 300.
- How the monitoring behaves with participants who are trying to cheat. A pilot shows the rate of
  alerts among people who are not.
