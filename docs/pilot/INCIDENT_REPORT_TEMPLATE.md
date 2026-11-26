# Pilot: incident report

One form for each thing that went wrong, or differed from what the documents say, during a pilot or
a bench test. Fill it in at the time. This is the pilot's own form; it is not the same thing as an
**incident** in the portal, which is a group of monitoring events about one session. If a portal
incident is involved, give its category and time here.

Do not write a participant's name, their code or a credential on this form. Identify people by seat
number and synthetic roll number only.

| | |
| --- | --- |
| Report number | ______ |
| Pilot (A, B, C) or bench test | ______ |
| Date, time and time zone when it happened | ______ |
| Reported by, role | ______ |
| Room, seat number | ______ |
| Synthetic roll number, session code | ______ |
| Laptop: operating system and version; client version | ______ |

## Kind (tick one or more)

- [ ] Installation or checksum
- [ ] Sign-in, credential, access code
- [ ] System checks
- [ ] Examination mode: full screen, release, could not leave
- [ ] Clipboard or paste
- [ ] Focus detection or application switch
- [ ] Network interruption
- [ ] Crash, restart, recovery, change of device
- [ ] Compile, run, sample tests
- [ ] Autosave or missing work
- [ ] Submission or receipt
- [ ] Portal, monitoring, alerts
- [ ] Server, database, worker, sandbox
- [ ] Privacy: something recorded, sent or shown that should not have been
- [ ] Accessibility
- [ ] A procedure or document was wrong or unclear
- [ ] Other: ______

## Severity

| | Meaning | Tick |
| --- | --- | --- |
| 1 | A stop condition of the [plan](../PILOT_EXAM_PLAN.md), section 10. The instructor is told at once | |
| 2 | A participant lost time or work, or the system's response differed from the expected one in a way that matters for fairness, security or privacy. Closed before the next pilot | |
| 3 | It worked with a workaround. Fixed or documented before Pilot C | |
| 4 | An observation: wording, usability, documentation | |

## What happened

In order, as facts. What was done just before:

______

Exact text on the participant's screen (title of the panel or dialog, message):

______

For an error from the server, the `request_id` shown: ______

What the portal showed (session state, connection, alert category, severity, confidence, action
taken):

______

What should have happened, and which document says so (name and section, or controlled test or
bench step number):

______

## What was done at the time

| | |
| --- | --- |
| Action taken, by whom | ______ |
| Time the participant lost (minutes) | ______ |
| Extension granted (minutes), by whom | ______ |
| Recovery approved, resumed, new credential, moved to a spare machine | ______ |
| Was the pilot paused or stopped? | ______ |

## Evidence kept

- [ ] Server log lines around the time (kept by the system administrator; where: ______)
- [ ] Worker log, including its `self-test:` line (where: ______)
- [ ] Output of `GET /api/v1/health/ready` at the time
- [ ] Photograph of the staff portal
- [ ] Photograph of the participant's screen, taken with their agreement and showing no code
- [ ] The laptop was left as it was for the system administrator to look at

Send nothing from this list through a public channel.

## Follow-up (filled in after the pilot)

| | |
| --- | --- |
| Owner | ______ |
| Cause | ______ |
| Fix: what changed, in which revision or document | ______ |
| Re-test: which controlled test or bench step, date, by whom | ______ |
| Result of the re-test | ______ |
| Release gate affected ([RELEASE_CHECKLIST.md](../RELEASE_CHECKLIST.md)) | ______ |
| Closed by, date | ______ |

A report of severity 1 or 2 is closed only after a re-test on the build that will be used next.
