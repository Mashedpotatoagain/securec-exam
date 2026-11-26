# Pilot report (template)

Copy this file for each pilot (for example `PILOT_A_REPORT_<date>.md`) and fill in the copy. Keep
the copy with the institution's examination records, not in a public place.

> **This template contains no results.** Every result field below is empty on purpose. A field is
> filled in only from something a person observed or measured during that pilot, with the place the
> evidence is kept. Do not fill in a field from memory of a different pilot, from a test run, or
> from what was expected.

Plan: [PILOT_EXAM_PLAN.md](../PILOT_EXAM_PLAN.md). Section numbers of the plan are given as "plan 8".

## 1. The pilot

| | |
| --- | --- |
| Pilot (A, B or C) | |
| Date; planned start; actual start; time of the last deadline | |
| Examination name; duration; policy preset | |
| Server: revision deployed; address | |
| Worker host or hosts; sandbox reported; self-test at the start; self-test at the end | |
| Client build: file name; SHA-256; signed or unsigned | |
| Roster file; identities registered; participants present; participants who started | |
| Pilot lead; instructor; system administrator; invigilators; observer | |
| Settings changed from the plan, and why | |

## 2. Hard preconditions (plan 1)

| # | Precondition | Confirmed by | When | Evidence kept at |
| --- | --- | --- | --- | --- |
| 1 | Sandbox validation passed on this worker host | | | |
| 2 | No development runner; every worker `isolate` with a passed self-test | | | |
| 3 | Server in production configuration (`check-config` output) | | | |
| 4 | Participants told in writing that the pilot is not graded | | | |
| 5 | Synthetic identities only; seat sheet held by: | | | |
| 6 | Institution approval of participant information, privacy notice, retention | | | |
| 7 | Nobody was asked to weaken their laptop | | | |

## 3. Entry criteria (plan 4)

State of each gate on the day, copied from the readiness record (`PRODUCTION_READINESS.md`), using
its status words.

| Gate | Required for this pilot | State on the day | Reference |
| --- | --- | --- | --- |
| 1 Functional tests | | | |
| 2 PostgreSQL and Redis tests | | | |
| 3 Multiprocess session and deadline handling | | | |
| 4 Sandbox initialisation, compilation, execution | | | |
| 5 Sandbox security tests | | | |
| 6 No fallback to unrestricted execution | | | |
| 7 Production deployment exercised | | | |
| 8 Clipboard protection on real hardware | | | |
| 9 Examination-mode behaviour on real hardware | | | |
| 10 Student platforms | | | |
| 11 Capacity | | | |
| 12 Backup and restoration | | | |
| 13 Independent security review | | | |
| 14 Institution policies | | | |
| 15 Supervised pilot (previous pilot's result) | | | |

Entry criteria that were not met, and who accepted that in writing: ______

## 4. Participation and platforms

| | Number |
| --- | --- |
| Invited | |
| Installed before the day and reached **Sign in** | |
| Present | |
| Used their own laptop | |
| Used an institution machine, and why | |
| Passed every mandatory check without a waiver | |
| Waivers granted (check, reason) | |
| Checks shown as *Could not be verified* (which) | |
| Started | |

| Operating system and version (from the **Platform** column) | Participants | Problems specific to it |
| --- | --- | --- |
| | | |
| | | |
| | | |

## 5. Measures and acceptance targets (plan 9)

Targets confirmed for this pilot by: ______ on: ______

| # | Measure | Target A | Target B | Target C | Result | Met? | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| M1 | Installed, verified the checksum and reached sign-in without staff help | recorded | at least 90% | at least 95% | | | |
| M2 | Passed every mandatory check without a waiver | recorded | at least 90% | at least 95% | | | |
| M3 | Present participants in the waiting room at the planned start | 100% or delay recorded | same | same | | | |
| M4 | Time from **Start** until every paper is open | recorded | 30 s or less | 30 s or less | | | |
| M5 | Participants unable to leave examination mode | 0 | 0 | 0 | | | |
| M6 | Work shown as Saved and missing afterwards | 0 | 0 | 0 | | | |
| M7 | Started participants with exactly one current finalised submission | 100% | 100% | 100% | | | |
| M8 | Receipts that match the server's record | 100% of those noted | same | same | | | |
| M9 | Controlled tests whose observed response equals the expected one | every difference explained | and fixed and re-tested | same | | | |
| M10 | Suspensions or finalisations by policy with no cause observed | 0 | 0 | 0 | | | |
| M11 | Alerts with no cause observed, per participant | recorded | recorded | limit set after B: ____ | | | |
| M12 | Compile or run requests refused because no worker was available | 0 | 0 | 0 | | | |
| M13 | Time from **Run** to result, 95th percentile | recorded | 10 s or less | 15 s or less | | | |
| M14 | Server errors (HTTP 5xx) during the examination | 0 | 0 | 0 | | | |
| M15 | Sessions that showed **Not saved** or ended with unsynced revisions | 0 | 0 | 0 | | | |
| M16 | Hidden test data visible to a participant | 0 | 0 | 0 | | | |
| M17 | Workers showing `isolate` and a passed self-test at start and end | all | all | all | | | |
| M18 | Feedback forms returned | recorded | at least 80% | at least 80% | | | |

## 6. Controlled tests (plan 8)

One row for each designated participant who ran the test. "As expected?" is yes or no; for no, give
the incident report number. The expected response is the one in plan 8 on the day of the pilot; do
not restate it here from memory.

### CT-1 External paste

Expected in short: nothing inserted; the participant is told the paste was blocked and warned; the
portal shows **External paste blocked**, Confirmed, with a length and no text.

| Seat | Roll number | Platform | Time | Observed at the desk | Observed in the portal (confidence, action, length) | As expected? | Report no. |
| --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | |
| | | | | | | | |

### CT-2a Application switch, brief

Expected in short: editing locked until the participant continues; **Exam focus lost** below
Confirmed; a warning; no suspension.

| Seat | Roll number | Platform | Time | Observed at the desk | Observed in the portal (category, confidence, action) | As expected? | Report no. |
| --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | |
| | | | | | | | |

### CT-2b Application switch, sustained

Expected in short: **Application switch confirmed**, Confirmed; a warning; the program's name and
nothing about its content.

| Seat | Roll number | Platform | Time | Observed at the desk (including what was visible while away) | Observed in the portal (category, confidence, action, details) | As expected? | Report no. |
| --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | |
| | | | | | | | |

### CT-2c Application switch, repeated (Pilots B and C)

Expected in short: suspension on the third confirmed switch; the invigilator resumes; the clock
kept running.

| Seat | Roll number | Platform | Time suspended | Time resumed | Observed at the desk | Observed in the portal | As expected? | Report no. |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | |

### CT-3 Network interruption

Expected in short: Reconnecting, then Offline, and editing locked; the portal shows Unstable, then
Disconnected; reconnects by itself; nothing lost; no time given back; no warning.

| Seat | Roll number | Platform | Off at | On at | Seconds until Offline was shown | Seconds until Connected again | Observed in the portal | Deadline before / after | As expected? | Report no. |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | | | |
| | | | | | | | | | | |

### CT-4a Close attempt

Expected in short: the window does not close; the leave dialog appears; staying continues the
examination.

| Seat | Roll number | Platform | Time | Observed at the desk | Observed in the portal | As expected? | Report no. |
| --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | |
| | | | | | | | |

### CT-4b Emergency exit

Expected in short: the screen is released at once; the session is **Awaiting recovery**; an
**Emergency exit** alert, Confirmed; the clock keeps running.

| Seat | Roll number | Platform | Time | Seconds until the screen was released | Observed at the desk | Observed in the portal | As expected? | Report no. |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | |
| | | | | | | | | |

### CT-4c Killed client

Expected in short: nothing stays locked; after restart and sign-in the session waits for an
invigilator; **Application crashed** is recorded for information.

| Seat | Roll number | Platform | Time killed | Time back at "Waiting for an invigilator" | Observed at the desk | Observed in the portal | As expected? | Report no. |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | |
| | | | | | | | | |

### CT-5 Authorised recovery

Expected in short: after **Approve recovery** the participant continues in full screen with the
same code and the same deadline; the approval is in the timeline and the audit trail.

| Seat | Roll number | After test | Approved by | Minutes waited | Code intact? | Deadline before / after | Full screen again? | As expected? | Report no. |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | | |
| | | | | | | | | | |

### CT-6a Final submission by hand

Expected in short: **Submission received** with a receipt; the screen released; no event after the
receipt; the portal shows **Submitted by student**.

| Seat | Roll number | Platform | Time | Receipt code noted | Screen released? | Event after the receipt? | Observed in the portal | As expected? | Report no. |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | | |
| | | | | | | | | | |

### CT-6b Time runs out while connected

Expected in short: a receipt without the participant pressing anything. Record exactly how the
receipt and the portal describe the submission (see the note in plan 8).

| Seat | Roll number | Platform | Panel shown at zero | Wording on the receipt | Wording in the portal | Seconds from zero to receipt | As expected? | Report no. |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | |
| | | | | | | | | |

### CT-6c Time runs out while disconnected (Pilots B and C)

Expected in short: the server finalises about five seconds after the deadline with the work it
held; after reconnecting the participant sees a receipt marked as automatic.

| Seat | Roll number | Platform | Off at | Deadline | On at | Wording on the receipt | Wording in the portal | As expected? | Report no. |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | | |

### Other checks

| Check | Who | Observed | As expected? | Report no. |
| --- | --- | --- | --- | --- |
| Extra time: longer **Time remaining** and a later end (B, C) | | | | |
| Reference answer: samples pass; 7/7 tests after the end | | | | |
| **Run sample tests** lists sample cases only | | | | |
| Change of device with a new credential (C) | | | | |
| An invigilator limited to another group does not see, and cannot act on, the participant (C) | | | | |
| Worker stopped for three minutes (B) | | | | |

## 7. Monitoring

| Category | Incidents | Caused by a controlled test | Cause observed in the room | No cause observed |
| --- | --- | --- | --- | --- |
| Exam focus lost | | | | |
| Application switch confirmed | | | | |
| External paste blocked | | | | |
| Unusual code insertion | | | | |
| Remote access indicator | | | | |
| Virtualization indicator | | | | |
| Prohibited application indicator | | | | |
| Display configuration changed | | | | |
| Screen locked, system sleep | | | | |
| Emergency exit | | | | |
| Duplicate session attempt | | | | |
| Other | | | | |

Suspensions by policy: ____  by staff: ____  Finalisations by policy: ____  by staff: ____

Objections recorded by participants under **Session records**: ____

Assistance requests: ____  Median minutes to respond: ____

## 8. Server, worker and data

| | Value | Source |
| --- | --- | --- |
| API processes; worker slots | | |
| Peak processor and memory use of the server | | |
| Peak database connections | | |
| HTTP 5xx responses during the examination | | |
| Compile and run jobs; refused as unavailable; refused as busy | | |
| Time from request to result: median, 95th percentile | | |
| Database size before and after | | |
| Backup before the pilot: file, checksum verified | | |
| Backup after the pilot: file, checksum verified | | |
| Outages: start, end, cause | | |

## 9. Submission verification

Copied from the completed [SUBMISSION_VERIFICATION_PROCEDURE.md](SUBMISSION_VERIFICATION_PROCEDURE.md).

| Question | Answer | Report no. |
| --- | --- | --- |
| Every participant who started has exactly one finalised submission | | |
| Every receipt matches | | |
| The submitted code is what participants last saw, in every case checked | | |
| Every export opens and its checksums agree | | |

## 10. Feedback

Forms returned: ____ of ____

| Question | Result |
| --- | --- |
| Verified the checksum before installing (yes / no / did not understand) | |
| Asked to switch off a protection or use an administrator password | |
| Locked, warned or suspended without having done anything (number; what they were doing) | |
| Lost work | |
| Felt unable to get out of the full-screen window | |
| Saw the receipt and had the screen back at once | |
| Comfort with using it in a real examination, median of 1 to 5 | |
| "The pilot as a whole", median of 1 to 5 | |

The three things participants most want fixed: ______

## 11. Incident reports

| No. | Severity | Kind | Summary | Owner | Open or closed | Re-tested on |
| --- | --- | --- | --- | --- | --- | --- |
| | | | | | | |
| | | | | | | |
| | | | | | | |

## 12. Stop conditions (plan 10)

| Stop condition | Occurred? | Report no. |
| --- | --- | --- |
| A participant could not leave examination mode | | |
| A worker was not `isolate` with a passed self-test, or a program reached outside the sandbox | | |
| Someone saw another participant's work, or hidden test data | | |
| Work shown as Saved was lost | | |
| The client sent content it must not send | | |
| A session was finalised by policy without a confirmed condition | | |

## 13. Exit criteria and decision (plan 10)

| # | Exit criterion | Met? | Note |
| --- | --- | --- | --- |
| 1 | No stop condition occurred | | |
| 2 | Submission verification complete; M7 and M8 met | | |
| 3 | Every controlled test matched, or its difference has an agreed explanation and an owner | | |
| 4 | Every incident report of severity 1 or 2 is closed | | |
| 5 | The targets that apply are met, or a miss is accepted in writing (never M5, M6, M7, M10, M16, M17) | | |
| 6 | This report is complete and signed | | |

Result of this pilot (**Passed** or **Failed**): ______

Decision (go to the next pilot / repeat this pilot / no-go): ______

Conditions attached to the decision: ______

| | Name | Signature | Date |
| --- | --- | --- | --- |
| Pilot lead | | | |
| Instructor | | | |
| System administrator | | | |
| Institution contact (received) | | | |

Seat sheet destroyed on: ______ by: ______

## 14. Evidence for the release gates (plan 11)

| Gate | Evidence from this pilot | Section of this report | Entered in the readiness record by, on |
| --- | --- | --- | --- |
| 3 Multiprocess session and deadline handling | | | |
| 4, 5, 6 Sandbox | | | |
| 7 Production deployment exercised | | | |
| 8 Clipboard protection | | | |
| 9 Examination-mode behaviour | | | |
| 10 Student platforms | | | |
| 11 Capacity | | | |
| 12 Backup and restoration | | | |
| 14 Institution policies | | | |
| 15 Supervised pilot | | | |

## 15. Attachments

- [ ] Completed invigilator checklists
- [ ] Controlled-test cards
- [ ] Incident reports
- [ ] Completed submission verification procedure
- [ ] Feedback forms
- [ ] Manual security test procedure for each admitted platform, on this build
- [ ] `check-config` output and the **System status** page at the start and at the end
- [ ] Server and worker logs for the pilot period (location: ______)
