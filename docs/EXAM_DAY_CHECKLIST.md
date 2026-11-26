# Examination day checklist

Time-boxed checklists for the three groups of people who run an examination with SecureC Exam:
the **instructor**, the **invigilators**, and **IT / the administrator**. Print the sections you
need. Tick each line; do not skip a line because "it worked last time".

## Contents

1. [Pilot first](#1-pilot-first)
2. [The week before](#2-the-week-before)
3. [The day before](#3-the-day-before)
4. [60 minutes before](#4-60-minutes-before)
5. [30 minutes before](#5-30-minutes-before)
6. [10 minutes before](#6-10-minutes-before)
7. [During the examination](#7-during-the-examination)
8. [The last 10 minutes](#8-the-last-10-minutes)
9. [After the examination](#9-after-the-examination)
10. [If something goes wrong](#10-if-something-goes-wrong)
11. [Quick reference](#11-quick-reference)

---

## 1. Pilot first

> **A supervised pilot examination has NOT yet been conducted with this build.** Nothing in this
> repository shows the system running with real students in a real room. Do not use it for a
> graded examination until you have run a pilot yourselves and resolved what it finds.

Before any graded use:

- [ ] Run a **practice examination** end to end with a small group (10 to 20 students) on their
      own laptops, on the real network, against the real production deployment, with real
      invigilators using the portal. Use the pilot material in `sample-data/pilot/` and
      `docs/PILOT_EXAM_PLAN.md`: a paper is loaded into an examination with
      `python -m app.cli import-questions --exam <id> --file <paper.json>`. (The demonstration
      data set, `seed-demo`, cannot be used here: it is refused in production.)
- [ ] Include at least one laptop of each operating system your students use. **Only the Windows
      client has been run during development (Windows 11).** The macOS and Linux clients have
      never been executed; treat them as untested until your pilot says otherwise
      (`docs/PLATFORM_COMPATIBILITY.md`).
- [ ] On a real laptop, check by hand the things the automated tests did not exercise: the
      full-screen examination window, screen-capture protection, pasting from the real system
      clipboard, and what a student sees after Alt+Tab (`docs/TESTING_REPORT.md`,
      `docs/KNOWN_LIMITATIONS.md`).
- [ ] Rehearse the failure drills in [section 10](#10-if-something-goes-wrong): unplug a
      student's network, kill the application, use Emergency exit, restart a worker.
- [ ] **Execution worker.** Student code must run only in the `isolate` sandbox, on a dedicated
      Linux virtual machine, with a **passed start-up self-test**. The development runner
      (`dev-unsafe`) has **no isolation** and must never serve an examination. Note that the
      `isolate` sandbox itself has not been executed during development; your pilot is its first
      real run. Read the worker log for `self-test: passed (… sandbox=isolate)`. In production the
      server additionally hands jobs only to a worker that has reported the `isolate` sandbox and
      a passed self-test, and counts only such workers as available; check it yourself all the
      same, because that rule has not been exercised against a real `isolate` worker either.
- [ ] Decide, in writing, who may grant preflight exceptions, extensions, re-entry after an
      emergency exit, and finalisation, and what your procedure is when a student contests a flag.
      Students can record an objection themselves under **Session records** in the application;
      it is stored with the incident, and it does not undo a warning, suspension or finalisation.
- [ ] Publish your privacy notice to students (`docs/PRIVACY_POLICY_TEMPLATE.md` is a starting
      point and needs review by your institution).
- [ ] In the portal's institution Settings, enter the **support contact**, the **contest
      procedure** and the **privacy notice address**. The student application shows them in the
      notice before every examination. It cannot open web pages, so students must read the
      privacy notice in a browser beforehand.

---

## 2. The week before

### Instructor

- [ ] Create the examination in the portal: course, name, duration, scheduled start and end,
      compiler standard (C99, C11 or C17), late-entry rule.
- [ ] Add the questions. For each: statement, input and output format, constraints, marks,
      starter code if any, at least one **sample** test and several **hidden** tests.
- [ ] Solve every question yourself in the practice environment and confirm that your reference
      solution passes all of its tests within the limits (default 2 s CPU time, 128 MB memory).
- [ ] Choose the policy preset and read what it does:
      **Monitor** records only; **Standard** warns and, after repeated confirmed switches,
      suspends for review; **Strict** suspends on a loss of focus and can finalise on a
      *confirmed* switch to another application. Automatic finalisation only ever happens for a
      confirmed condition; anything less certain is suspended for a person to review.
- [ ] Decide which preflight checks are mandatory. The defaults are sensible; removing one
      removes a safeguard for everyone.
- [ ] Decide: internal copy and paste (default on), code completion (default off), per-question
      submit (default on), automatic return after a restart on the same laptop (default off),
      connectivity mode (default strict: no editing while offline), recording the name of the
      application that takes focus (default on), permitted displays (default one).
- [ ] Import the roster (CSV or XLSX with roll number, name, email, group). Fix every reported
      problem; the import is rejected as a whole if any row is wrong.
- [ ] Assign invigilators and teaching assistants, each to a group if you use groups. Decide who
      may authorise recovery and who may finalise.
- [ ] Record approved accommodations: extensions, and any preflight exception (for example a
      second display).
- [ ] Tell students which version to install and where to get it, and schedule the practice
      examination.

### Invigilators

- [ ] Sign in to the portal and change the initial password.
- [ ] Open the practice examination's Monitor tab and learn the table: state, connection, last
      activity, alerts.
- [ ] Practise on a test student: send a message, send a warning, suspend and resume, approve a
      recovery, admit a late student, respond to an assistance request.
- [ ] Read `docs/INVIGILATOR_GUIDE.md`, especially what each alert does and does not prove.

### IT / administrator

- [ ] Production deployment is up: PostgreSQL, Redis, API, the private internal API listener,
      reverse proxy with TLS. `python -m app.cli check-config` reports no problems. (PostgreSQL,
      Redis, the container images and the nginx configuration were written but **not run** during
      development; verify each one.)
- [ ] Demonstration mode is **off** and no demonstration account exists in production.
- [ ] Secrets are random and at least 32 characters (`SECUREC_SECRET_KEY`,
      `SECUREC_WORKER_TOKEN`); none is stored in the repository.
- [ ] The database, Redis and the internal worker API are not reachable from the student network
      or the internet.
- [ ] At least two execution workers are running the `isolate` sandbox on dedicated Linux VMs,
      each with a passed self-test, each showing as available on the portal's System page.
- [ ] Backups run and a restore has been **tested** (`docs/BACKUP_AND_RECOVERY.md`).
- [ ] Retention periods are set in the portal's institution Settings (the examination's own
      policy value is used first, then the institution setting, then the server default of 365
      days for submissions and 180 for monitoring data) and match your published privacy notice.
- [ ] Sign-in limits suit the room: 10 attempts a minute per account, and separately 600 a minute
      per client address by default. A class behind one address (campus NAT, a laboratory
      gateway) shares the second limit; raise `SECUREC_LOGIN_RATE_PER_ADDRESS_PER_MINUTE` if
      your class could exceed it.
- [ ] Capacity: compare your class size with `docs/PERFORMANCE_REPORT.md` and note the
      conditions under which those numbers were measured.
- [ ] The student installer for each platform is built, and if possible signed
      (`docs/PACKAGING_GUIDE.md`). If the installer pre-configures the server address, confirm
      it points at production.
- [ ] The examination network allows HTTPS and WebSocket connections to the server from the room.

---

## 3. The day before

### Instructor

- [ ] Re-read every question as a student would see it. Check marks add up to the maximum.
- [ ] Check the schedule, duration and late-entry rule once more.
- [ ] Check the roster against the latest enrolment; add or remove students.
- [ ] If you use examination credentials, generate them and print them, one slip per student.
      Keep them sealed. A credential is bound to the first laptop that uses it.
- [ ] **Publish** the examination (it needs at least one question). Do not start it.
- [ ] Note the access code but do not share it yet. Regenerate it if it may have leaked.

### Invigilators

- [ ] Know your room and group, the seating plan, and who the instructor and IT contact are.
- [ ] Have a charged laptop or tablet for the portal, and a second way to reach IT (phone).
- [ ] Have the paper procedure ready for a student whose laptop cannot be used.

### IT / administrator

- [ ] `GET /api/v1/health/ready` returns 200 from inside the examination network.
- [ ] Take a database backup and confirm it completed.
- [ ] Check disk space on the database and server hosts; check certificate expiry.
- [ ] Restart nothing after this point unless you have to. Freeze deployments until the
      examination is over.
- [ ] Confirm power and network in the room (enough sockets, Wi-Fi capacity for the class size).

---

## 4. 60 minutes before

### Instructor

- [ ] Sign in to the portal. Open the examination's Setup tab: status is **Published**.
- [ ] Confirm the staff list and that every invigilator can see the Monitor tab.

### Invigilators

- [ ] Arrive, sign in to the portal, open the Monitor tab for your group.
- [ ] Put the access-code and Wi-Fi instructions where you can show them, not yet visible.

### IT / administrator

- [ ] System page: database, Redis and at least two workers are healthy; each worker's sandbox is
      `isolate` and its self-test has passed. **If a worker shows `dev-unsafe`, stop it now.**
      (A production server gives such a worker no jobs, but it should not be connected at all.)
- [ ] Submit one test compile from a staff test account or the practice examination and confirm
      a result comes back.
- [ ] Watch the server log for errors while students begin to arrive.

---

## 5. 30 minutes before

### Instructor

- [ ] Let students in. Announce the access code in the room (write it on the board).
- [ ] Remind students: charger connected, close video-call, screen-sharing, recording and
      remote-access applications, disconnect second monitors.

### Invigilators

- [ ] Hand out credential slips if used, checking identity.
- [ ] Help students through sign-in, the access code and the **System checks** screen.
- [ ] For a failed mandatory check, first try the fix on the screen (close the application,
      unplug the display, set the clock to automatic, run the checks again).
- [ ] Grant a preflight exception only under your written rules, with a reason. It applies to
      that student and that check only, and it is recorded.
- [ ] A check shown as "Could not be verified" is not a pass. Note the student and keep an eye on
      that session.
- [ ] Watch the Monitor tab fill: students move from joined, to checks passed, to waiting room.

### IT / administrator

- [ ] Stay reachable. Watch queue depth, worker status and error rate.

---

## 6. 10 minutes before

### Instructor

- [ ] Count: students in the waiting room against students present. Chase the difference.
- [ ] Read out the rules: what is allowed, what Emergency exit does (the clock keeps running and
      an invigilator must re-admit), how to ask for help.
- [ ] Remind students that their work is submitted only when they see "Submission received".

### Invigilators

- [ ] Resolve the remaining preflight problems or move those students to the fallback procedure.
- [ ] Answer assistance requests that are waiting.

### IT / administrator

- [ ] Last look at the System page. Do not change anything now.

### Start

- [ ] Instructor presses **Start examination** and confirms. Every waiting student's paper opens
      and their clock begins. Note the actual start time.

---

## 7. During the examination

### Instructor

- [ ] Stay in the room or reachable. You decide extensions, pauses and finalisations.
- [ ] Use **Pause** only for a room-wide problem (power, network, fire alarm). The clock stops for
      everyone; resume when it is resolved.
- [ ] Grant an extension to a student who lost time for a technical reason. Record the reason.

### Invigilators

- [ ] Walk the room. The portal supplements supervision; it does not replace it.
- [ ] Watch the Monitor tab for: alerts, sessions suspended or waiting for authorisation,
      students disconnected for more than a minute, assistance requests.
- [ ] Treat an alert as a prompt to look, not as proof. A loss of focus can be a notification, a
      system dialog or an assistive tool. A "remote access" or "prohibited application" indicator
      means a listed program is running, not that it is being used. "Unusual code insertion" is
      advisory only.
- [ ] For a suspended session: go to the student, find out what happened, then resume it or
      escalate to the instructor. Record your decision and reason on the incident.
- [ ] For "Waiting for an invigilator" (after Emergency exit, a restart or a change of device):
      confirm the student's identity and the reason, then approve the recovery.
- [ ] For a late student after entry has closed: admit only under your rules.
- [ ] If a student's **Examination mode** indicator reads "Active, not full screen", the
      application could not confirm that its window entered full-screen mode. Look at that
      screen yourself and keep an eye on it; the focus and paste detectors still run.
- [ ] A student who disputes a flag can record an objection under **Session records**. Point
      them to it rather than arguing at the desk. If you are limited to one group, you can
      re-issue a credential only for students of that group.
- [ ] Never finalise a student's examination on an alert alone. Finalisation is the instructor's
      decision unless you have been given that permission.
- [ ] Use warnings sparingly and say why; the student must acknowledge them.

### IT / administrator

- [ ] Watch: compile queue depth, worker availability, API error rate, database connections.
- [ ] If compiling becomes unavailable, students can still write and save. Tell the instructor at
      once so they can decide on an extension.
- [ ] Do not restart the API or the database during the examination unless it is already down.

---

## 8. The last 10 minutes

### Instructor

- [ ] Announce the time remaining. Screen readers announce 10, 5 and 1 minutes automatically, but
      say it aloud as well.
- [ ] Remind students to press **Final submit** and to wait for "Submission received".
- [ ] Decide now about any pending extension. An extension moves the deadline of a session that
      is still open; it does not reopen one that has already been finalised (that needs a
      separate, recorded reinstatement).

### Invigilators

- [ ] Help any student who shows "Not submitted yet: the server could not be reached." Keep the
      laptop open and connected; the application retries by itself.
- [ ] Clear open assistance requests and pending authorisations so nobody is stuck at the deadline.

### IT / administrator

- [ ] Expect a burst of submissions and of evaluation jobs. Watch the queue; do not intervene
      unless it stops draining.

---

## 9. After the examination

### Instructor

- [ ] When the last deadline has passed (including extensions), press **End examination**. Open
      sessions are submitted with the work the server holds. ("End" is available only for a
      running or paused examination; an examination that never ran is cancelled instead.)
- [ ] Submissions tab: the number of submissions equals the number of students who started.
      Investigate every session without one.
- [ ] Wait for evaluation to finish (every file shows its test results), then review.
- [ ] Review every open incident and record a decision. Read any objection the student recorded
      with the incident, and hear the student before deciding on a contested flag. Remember that
      similarity results are advisory.
- [ ] Use an authorised technical recovery, with a reason, for a student whose final work
      demonstrably did not reach the server. The original submission is kept.
- [ ] Export submissions and, if needed, incident data. Store exports on institutional storage,
      never on a public repository or a public link.

### Invigilators

- [ ] Do not let a student leave while their screen shows "Not submitted yet". Wait for the
      receipt, or note the session code and call the instructor.
- [ ] Collect and destroy unused credential slips.
- [ ] Write up anything unusual while you remember it: time, session code, what you saw, what you
      did.

### IT / administrator

- [ ] Take a database backup now and label it with the examination.
- [ ] Save the server and worker logs for the examination period.
- [ ] Check that retention periods for this examination are what the institution's policy says.
      Audit-log entries are never deleted by the software, whatever the periods.
- [ ] Record problems and timings for the next run; update `docs/KNOWN_LIMITATIONS.md` if you
      found a new one.

---

## 10. If something goes wrong

| Situation | First response |
|---|---|
| One student loses the network | Their work is saved on the laptop and resent automatically. Help them reconnect. Consider an extension for the lost time. |
| The room loses the network | Instructor pauses the examination if the server is still reachable from the portal; otherwise note the time and extend afterwards. Students keep their local copies. |
| A student's application crashes | They restart, sign in and re-enter the access code. Approve the recovery. Their work is restored from the server and the local copy. |
| A student's laptop dies | Issue a new credential (a group-limited invigilator can do this only for their own group), move them to a spare laptop, approve the recovery. Only work that reached the server is available. Consider an extension. |
| A student uses Emergency exit | The clock keeps running. Find out why. Approve re-entry if appropriate. |
| Compiling is unavailable | Students continue to write and save. IT restores a worker. Instructor considers an extension. |
| A worker fails its self-test | It accepts no jobs. Do not bypass it and do not substitute the development runner. Use the remaining workers. |
| The server is down | Students see "Connection lost"; work is saved locally. IT restores service; sessions reconnect by themselves. Instructor extends for the outage. |
| Redis is down | Requests keep working: rate limits are counted per API process until it returns. With more than one API process, live updates reach only the process that produced them until Redis is back. IT restores it. |
| A student is flagged and disputes it | Do not argue at the desk. Resume or keep suspended according to your rules. Point the student to **Session records** to record an objection, or record what they say on the incident yourself, and let the instructor decide afterwards. |
| A student cannot pass a mandatory check | Fix, grant a documented exception under your rules, or use the fallback (laboratory machine or paper). |

Never ask a student to turn off their antivirus, install extra software, or change a system
setting to get through a check.

---

## 11. Quick reference

- Health check: `GET /api/v1/health` (alive), `GET /api/v1/health/ready` (ready; 503 when not).
- Configuration check: `python -m app.cli check-config`.
- Worker self-test line in the worker log: `self-test: passed (N probes, 0 failed, sandbox=isolate)`.
- Student-side recovery after a crash: restart, sign in, same access code.
- Student is submitted only when the screen says **Submission received** and shows a receipt code.
- Related documents: `docs/INSTRUCTOR_GUIDE.md`, `docs/INVIGILATOR_GUIDE.md`,
  `docs/ADMIN_GUIDE.md`, `docs/STUDENT_GUIDE.md`, `docs/TROUBLESHOOTING.md`,
  `docs/DEPLOYMENT.md`, `docs/BACKUP_AND_RECOVERY.md`, `docs/SECURITY_CAPABILITY_MATRIX.md`.
