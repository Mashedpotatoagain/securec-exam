# Invigilator guide

This guide is for an **Invigilator** supervising an examination in SecureC Exam. It explains what
the monitoring screen shows, what you can do for and about a student, how to review an incident, and
what to do when the network or the server fails.

The most important thing to carry into the room:

> The system gives you **indicators**, not verdicts. An alert or an incident is evidence for a
> person to assess. You are that person. Nothing on the screen is a finding of misconduct until a
> reviewer has looked at it and recorded a decision.

Three words are used with a fixed meaning. **Prevented**: the application stops the action from
happening. **Detected**: the action can happen; the application reports it. **Not supported**: the
application can neither stop nor reliably report it on that platform. Which applies to each
protection on Windows, macOS and Linux is in the [Security capability
matrix](SECURITY_CAPABILITY_MATRIX.md). Many protections are detection only. Your presence in the
room is part of the design, not a backup for it.

Related documents: [Examination-day checklist](EXAM_DAY_CHECKLIST.md), [Instructor
guide](INSTRUCTOR_GUIDE.md), [Student guide](STUDENT_GUIDE.md),
[Troubleshooting](TROUBLESHOOTING.md), [Known limitations](KNOWN_LIMITATIONS.md).

**Contents:** [1 What you can see and do](#1-what-you-can-see-and-do) · [2 Before the
start](#2-before-the-start) · [3 The Monitor tab](#3-the-monitor-tab) · [4 A student's
record](#4-a-students-record) · [5 Assistance requests](#5-assistance-requests) · [6 Messages,
warnings and announcements](#6-messages-warnings-and-announcements) · [7 Suspending and
resuming](#7-suspending-and-resuming) · [8 Crashes, restarts and changes of
device](#8-crashes-restarts-and-changes-of-device) · [9 Late students](#9-late-students) · [10
Emergency exit](#10-emergency-exit) · [11 Finalising one student](#11-finalising-one-student) · [12
Reviewing incidents](#12-reviewing-incidents) · [13 What not to conclude from a single
event](#13-what-not-to-conclude-from-a-single-event) · [14 When the network or the server
fails](#14-when-the-network-or-the-server-fails) · [15 Quick reference](#15-quick-reference)

---

## 1. What you can see and do

The instructor assigns you to an examination on its **Staff** tab. Sign in to the portal; the
examination appears under **Examinations**, and opening it takes you straight to the **Monitor**
tab. You see the tabs **Setup**, **Roster**, **Policy**, **Monitor**, **Incidents** and **Extensions
and exceptions**. You do not see the questions, the submissions, the similarity analysis or the
audit trail.

| You can always | Only if the instructor ticked it for you |
|---|---|
| Watch the live monitoring table, counters and alerts | **May authorise recovery**: approve a student's return after a crash, restart or emergency exit; admit a late student; issue a new credential to one student at a time (of your own group, if you are limited to one) |
| Open a student's record and view their code (each view is recorded) | **May finalise a session**: end one student's examination with their latest saved work |
| Answer assistance requests; send messages, warnings and announcements | |
| Suspend a session and resume a suspended one; review incidents | |

You cannot start, pause or end the examination, change the policy, grant additional time or a
waiver, or reopen a finalised session. Those belong to the instructor. The **Policy** tab is read
only for you; read it before the start so you know what the application will do by itself.

**If you are assigned to one group** (usually one room) you see the notice **You are assigned to one
group**, and:

- the counters and the table show that group's students only;
- you receive alerts, incidents and assistance requests for that group only, and the server refuses
  an action on a student outside it, including a new credential (*This student is outside your
  assigned group*);
- your announcements reach only that group;
- a student who is in **no** group is not yours, and you do not see them.

If a student sitting in your room is missing from your table, they are probably in another group on
the roster. Tell the instructor; do not assume they are absent.

## 2. Before the start

1. Read the **Policy** tab: which events only record, which warn, which suspend, and whether
   students may resume by themselves after a restart.
2. On the **Setup** tab, note the **Access code**. Students type it to join. Announce it when the
   instructor says so, not before.
3. On the **Roster** tab, check that the students you expect are listed.
4. Open the **Monitor** tab and check that the connection badge says **Live**.
5. As students arrive, watch them move from **Not joined** to **Running checks** to **Waiting
   room**.

A student stuck at **Checks failed** has a pre-examination check that blocks entry. Open their
record and look at **Pre-examination checks** for the failed line and its detail. Common causes are
a second display, a wrong system clock, or a remote-access or screen-sharing program that is
running. The student fixes the cause and runs the checks again. If their device cannot satisfy a
check, only the instructor can grant a waiver.

A student who is told to wait before signing in again has made more than 10 attempts in a minute on
their own account; a minute later they can try again. A whole room signing in from one network
address is not blocked: that limit is separate and much higher (600 a minute by default).

## 3. The Monitor tab

### Is the page live?

At the top is the connection badge of **your** page. **Live** means updates arrive as they happen.
**Reconnecting** means the live connection was lost and the page refreshes every 5 seconds until it
returns (**Reconnect now** tries at once). **Live updates unavailable** means the server refused the
live connection and the page refreshes every 5 seconds instead (**Refresh now**). **Stopped** means
the connection is closed: reload the page. **Last update …** tells you how fresh the data is.

When the page is not **Live**, the table and counters are still correct but a few seconds behind.
Alerts raised meanwhile do **not** appear in the alert list, even after it reconnects; they are on
the **Incidents** tab and in each student's record.

### Counters

| Counter | Counts students who |
|---|---|
| **Registered** | are on the roster |
| **Not joined** | have not opened the examination yet |
| **Running checks** | have signed in and are in, or have failed, the pre-examination checks |
| **Waiting room** | have passed the checks and are waiting for the start or for admission |
| **Writing** | are working and have interacted in the last five minutes |
| **Inactive** | are in the examination but have not touched the application for more than five minutes |
| **Disconnected** | have stopped reporting to the server |
| **Suspended** | are blocked from editing until staff resume them |
| **Awaiting recovery** | need staff approval to continue |
| **Pending incidents** | have at least one incident awaiting a decision |
| **Submitted** | submitted by themselves |
| **Auto-submitted** | were submitted by the server at their deadline or when the examination ended |
| **Auto-finalised** | were finalised by policy or by staff |
| **Expired** | never started before the end, or whose session was cancelled |

A counter that needs attention is highlighted and marked with ▲: **Inactive**, **Disconnected**,
**Suspended**, **Awaiting recovery**, **Pending incidents** and **Auto-finalised**. **Inactive** is
not an offence: a student may be thinking, reading the paper, or writing on rough paper. Walk past
and look.

### The student table

Filter with **Search** (name, roll number or session code), **Group**, **Session status**,
**Connection** and **Incidents**. Click a column heading to sort.

| Column | What it shows |
|---|---|
| **Roll number** | A link to the student's record, once they have joined. |
| **Platform** | The operating system of their laptop. What the application can prevent or detect differs by platform. |
| **Session** | Where the student is: see the next table. |
| **Last activity** | Time since the student last did something in the application. |
| **Connection** | **Online**, **Unstable**, **Disconnected** or **Unknown**. |
| **Autosave** | Time since work was last saved on the server. A badge such as **3 unsynced** means work is saved on the laptop but has not reached the server yet. |
| **Compiles** | How often they compiled, and how many failed. |
| **Incidents** | **N open** incidents, and the number of alerts. |
| **Submission** | **Not submitted**, **Submitting**, **Submitted**, **Auto-submitted** or **Auto-finalised**. |

| Session shown as | Meaning | Usually needs you? |
|---|---|---|
| **Not joined** | Has not opened the examination. | Check attendance. |
| **Signed in**, **Running checks** | Entering. | No. |
| **Checks failed** | A mandatory check blocks entry. | Yes: section 2. |
| **Waiting room** | Ready. After the start: arrived after late entry closed. | After the start, yes: section 9. |
| **Writing** | Working. | No. |
| **Disconnected** | The server has not heard from the application for a while. | Look at the laptop: section 14. |
| **Suspended** | Blocked by policy or by staff until resumed. | Yes: section 7. |
| **Awaiting recovery** | Restarted, changed device or used the emergency exit. | Yes: sections 8 and 10. |
| **Submitting**, **Submitted**, **Auto-submitted** | Finished, by the student or by the server at the deadline. | No. |
| **Auto-finalised** | Ended by policy or by staff. | Review the incident. |
| **Expired**, **Cancelled** | Never started, or the examination was cancelled. | No. |

**Connection** follows the application's regular reports to the server: **Unstable** after a short
silence, **Disconnected** after a longer one (the thresholds are on the **Policy** tab). A missing
report is an operational signal, most often Wi-Fi, a closed lid or a flat battery. It is not
evidence of anything else.

### Alerts

The **Alerts** panel lists security events as they are reported, newest first. Each shows the
category, the time, the student (a link to their record), **Severity**, **Confidence**, the **Action
taken** by the policy and, where there is one, **Open the incident**.

- The list starts empty when you open the page and holds what arrived since. **Clear list** empties
  your own view only. Nothing is deleted.
- **Severity** says how serious the event would be if it is what it appears to be. **Confidence**
  says how sure the detection is. Read them separately.
- **Action taken** tells you what has already happened: **Record only**, **Warn and continue**,
  **Warn, then suspend**, **Suspend for review** or **Finalise automatically**.

## 4. A student's record

Click a roll number. The record refreshes every 10 seconds; **Refresh** reads it at once.

| Section | Use it to |
|---|---|
| **Actions** | Act on the session. Only actions that are possible in the current state, and that you are allowed to take, are shown. Every action is recorded in the audit log with your name. |
| **Identity** | Check name, roll number, group, **Session code**, platform and application version against the person in front of you. |
| **Activity summary** | See start, deadline, last heartbeat, last autosave, unsynced revisions, compiles, **Pastes blocked**, **Focus losses**, alerts and open incidents. |
| **Timeline**, **Connection history** | Every change of state with who caused it and why, and when the connection was lost. |
| **Pre-examination checks** | Each check with its **Status**, whether it is **Mandatory**, and its **Outcome**: **Passed**, **Failed**, **Waived** or **Not decided**. |
| **Incidents**, **Security events** | What was reported for this student, with severity, confidence, the action applied and the details. |
| **Compilations**, **Submissions** | Recent compile and run requests, and receipts once the session has ended. |
| **Code** | The latest code the server holds. |

A check whose status is **Unable to verify**, **Unsupported** or **Permission unavailable** has
**not** been confirmed on that laptop. It is shown as such, never as a pass. For that student, your
own eyes count for more.

**Viewing code is recorded.** Under **Code**, press **View code** only when you have a reason, for
example to assess an incident. Each load writes an audit entry with your name. **Include quarantined
revisions** also shows work that arrived while the session was suspended, awaiting recovery or
ended.

## 5. Assistance requests

A student can ask for help from inside the application. The request appears in **Assistance
requests** on the Monitor tab, with the number waiting for a reply.

1. Go to the student if you can. Most requests are quicker to settle in person.
2. Press **Respond** and, if useful, type a **Reply**. It is shown in the student's application. Do
   not include hints about the questions.
3. Press **Acknowledge** to tell the student you have seen it, or **Resolve** when it is dealt with.

**Show resolved** lists earlier requests. If you are limited to a group you see, and can answer,
only that group's requests. A request about the wording of a question goes to the instructor; do not
interpret the paper yourself.

## 6. Messages, warnings and announcements

**To one student**, open their record and use **Actions**:

- **Send message** appears in the student's application. It is not a warning and has no effect on
  the session.
- **Send warning** is shown as a formal warning, separately from ordinary messages. Say what was
  observed and what the student must do. A warning you send does not count towards the policy's
  automatic "warn, then suspend" limit; it is your own, recorded, act.

**To everyone**, use the **Announcement** panel on the Monitor tab: type the **Message**, press
**Send announcement** and confirm. The confirmation names the audience: **every student**, or
**every student in your group** if you are limited to one. An announcement appears immediately and
cannot be recalled, so read it once more before confirming. Use announcements for corrections to the
paper (on the instructor's instruction), time warnings and room instructions.

## 7. Suspending and resuming

**Suspend** blocks editing, compiling and submitting for one student until staff resume the session.
**The examination clock keeps running** while a student is suspended. A session becomes
**Suspended** in two ways:

- **By the policy**, when an event's configured action is to suspend, or when the policy asked for
  automatic finalisation but the detection was not confirmed. **Automatic finalisation happens only
  for a CONFIRMED condition; anything less certain is suspended and waits for a human decision.**
  That decision is yours or the instructor's.
- **By you**: on the student's record press **Suspend** and give a **Reason** of at least 3
  characters. It is shown to the student and recorded on the timeline.

When a student is suspended:

1. Go to the student. Look at the screen and the desk.
2. Open their record and read the **Timeline** reason, the **Security events** and the incident.
3. Decide. If there is no reason to keep them stopped, press **Resume**; the student can edit again
   immediately.
4. Record what you found as a review on the incident ([section 12](#12-reviewing-incidents)).
5. If the suspension cost the student time through no fault of theirs, tell the instructor, who can
   grant additional time.

Do not leave a student suspended while you deal with something else. Every suspended minute is a
minute of their examination.

## 8. Crashes, restarts and changes of device

Laptops crash, batteries run out, and students close lids. Work that has reached the server is safe,
and the application also keeps an encrypted copy of recent work on the laptop and sends it when it
reconnects. What happens when the student opens the application again depends on the policy and on
the device:

| Situation | What the student sees | What you do |
|---|---|---|
| Same laptop, application restarted, and the policy allows resuming on the same device | They continue. An *Application crashed* event is recorded for information. | Nothing, unless it keeps happening. |
| Same laptop, application restarted, and the policy requires approval | **Awaiting recovery** | Check who they are, then **Approve recovery**. |
| A different laptop | **Awaiting recovery** | Check who they are and why, then **Approve recovery**. If they sign in with an examination credential, they first need a new one: **Roster → New credential**. |
| The examination is still open and reporting on another device or window | Refused: *Your examination is open on another device or window.* A *Duplicate session attempt* incident is recorded. | Find out which device is the real one. Close the other. Review the incident. |

**Approve recovery** and **New credential** need the *May authorise recovery* permission. If you do
not have it, call the instructor or a colleague who does. **New credential** is for one student at a
time, and if you are limited to a group, only for a student of your group. Before approving, look at
the student's ID and at the **Session code** and platform in **Identity**: approval lets whoever is
at that laptop continue the examination. The clock does not stop while a student waits; if the wait
was long, tell the instructor.

## 9. Late students

A student who arrives after the start signs in and runs the checks like everyone else. If the
instructor allows late entry and the cut-off has not passed, the student starts at once, **within
the remaining time**; they do not get the full duration. After the cut-off, the student stays in the
**Waiting room**: on their record press **Admit** and give a **Reason** (at least 3 characters).
Admitting starts their examination now, again within the remaining time. **Admit** needs the *May
authorise recovery* permission and works only while the examination is running.

Whether a late student should be admitted at all is your institution's rule, not the system's. If in
doubt, ask the instructor first.

## 10. Emergency exit

The student application always offers a way out of examination mode: for a medical problem, a fire
alarm, or a laptop that must be handed over. It is designed never to lock a student into their
computer. (How far the full-screen examination mode itself was exercised on each platform is stated
in the [Testing report](TESTING_REPORT.md).)

When a student uses it, you receive an **Emergency exit** alert with confidence **Confirmed** and an
incident is opened; the session becomes **Awaiting recovery**; everything already saved is kept; and
the clock keeps running.

1. Attend to the student first. The alert tells you that something happened, not what.
2. Note the time and the reason they give.
3. If they are to continue, check who they are and press **Approve recovery** on their record.
4. Record a review on the incident saying what happened. **No action needed** is the usual decision
   for a genuine emergency.
5. Tell the instructor if time was lost.

An emergency exit is not misconduct. It is recorded so that the gap in the session has an
explanation.

## 11. Finalising one student

**Finalise** ends one student's session now and submits their latest saved work. It needs the *May
finalise a session* permission and a **Reason** of at least 3 characters, which is stored with the
submission. Use it when a student must stop: they are leaving for good, or the instructor has
decided so. It is not a way to hand in early; a student who has finished submits by themselves. Only
an instructor can reopen a finalised session, and only while time remains. Be sure before you
confirm.

## 12. Reviewing incidents

Open the **Incidents** tab. An incident groups the security events of one kind for one student. *An
incident is not a finding of misconduct until a reviewer confirms it.* Filter by **Status**,
**Category** and **Severity**, or tick **Only incidents awaiting a decision**. Click a category to
open **Incident detail** beside the list.

The detail shows the student, the session, **Severity**, **Confidence**, **Status**, the **Action
applied**, and every event with:

- **Action applied** and **Policy action**: what was done, and what the policy asked for. They
  differ when the server downgraded the action because the detection was not certain enough.
- **Detected by** and **Reported by**: which part of the system noticed it. Events reported by the
  student application come from a machine the student controls.
- **Capability**: whether the check behind the event was fully working on that laptop.
- **Details**: the raw facts, for example how long focus was lost.

To record a review, choose the **Decision** under **Record a review**, write **Notes** (what you
checked and why you decided this) and press **Record review**.

| Decision | Use it when | The incident becomes |
|---|---|---|
| **Note only** | You want to add an observation without deciding. | **Under review** (if it was open) |
| **No action needed** | It happened, and it does not matter: a notification, an emergency, a network drop. | **Resolved** |
| **False positive** | It did not happen as reported. Notes of at least 10 characters are required. | **Dismissed** |
| **Warning issued** | You warned the student and that settles it. | **Resolved** |
| **Confirmed violation** | The events and what you saw support a finding. Notes of at least 10 characters are required. | **Confirmed** |
| **Escalated** | Someone more senior must decide. | **Escalated** |

Reviews are added to the **Review history** and are never edited or deleted. If you change your
mind, record another review.

**Confirmed violation is a formal finding.** Record it only if the events support it and your
institution's procedure has been followed; in many institutions that decision is not an
invigilator's to make. When unsure, write a careful **Note only** or choose **Escalated**.

**Students can see and contest what is recorded.** The **Session records** button in the student
application, during the examination and on the final screen, lists the incidents recorded against
that student's own session, and lets them record an objection. You see the objection on the
incident, in its **Review history**, as *Contested by student*, and the incident returns to **Under
review**. So write notes as if the student will read them: the time, what the screen showed, what
you saw at the desk, what the student said.

Incident and monitoring data is kept for the retention period the institution or the examination
sets and is then deleted; entries in the audit log, including the record that you reviewed an
incident, are never deleted.

## 13. What not to conclude from a single event

- **One low-confidence event proves nothing.** *Low* means the application could not tell what
  happened. On some platforms it cannot see which program is in front, so every focus loss there is
  uncertain. The server never suspends or finalises on low confidence alone.
- **Exam focus lost** has many innocent causes: a system notification, a battery warning, an
  accidental key combination, an input-method window. Look at how long it lasted and whether it
  repeats.
- **External paste blocked** means a paste from outside the editor was attempted and stopped.
  Nothing was inserted. A single one is often a habit of the fingers.
- **Unusual code insertion** is advisory: recorded for reviewers, never enforced. The policy offers
  only **Record only** for it. A student who types fast, or restores a block they cut a moment ago,
  can trigger it.
- **Virtualization indicator**, **Remote access indicator** and **Prohibited application indicator**
  mean a known sign was found, for example an installed program or a system setting. A sign is not
  the same as use. Look at the laptop.
- **Disconnected**, **Heartbeat missing** and **Network disconnected** are about Wi-Fi and batteries
  far more often than about students. **Inactive** is thinking.
- A **pattern** matters more than an event: the same thing repeatedly, at the same point in each
  question, together with what you see in the room.
- The absence of alerts proves nothing either. The application detects some things and cannot detect
  others; see the capability matrix. Keep walking the room.

## 14. When the network or the server fails

### One student is disconnected

1. Go to the laptop. The application tells the student that the connection is lost.
2. Their work is not lost. The application keeps saving to an encrypted store on the laptop and
   sends everything when the connection returns; in the table you will then see the **unsynced**
   badge count down.
3. Whether they can keep typing while offline depends on the policy (**Connectivity** on the Policy
   tab): strict mode blocks editing until the connection returns; limited-offline mode allows it for
   a grace period.
4. Help them reconnect to the network. **Do not tell the student to close or reinstall the
   application to "fix" it.** Closing it turns a network problem into a recovery case, and
   reinstalling it risks losing the local copy of anything not yet sent.
5. If the laptop itself has failed, follow [section 8](#8-crashes-restarts-and-changes-of-device).
   Write down the time lost and tell the instructor.

If a student does have to leave the application, they use its emergency exit, which is recorded
([section 10](#10-emergency-exit)). Never have a student end the application any other way without
writing down who, when and why.

### Many students, or your own page, are disconnected

If your badge shows **Reconnecting** and many students turn **Disconnected** together, the problem
is the network or the server, not the students.

1. Tell the room to keep calm, leave the application open and wait. Work already typed is on their
   laptops.
2. Tell the instructor and whoever looks after the server at once. Note when the problem started and
   when it ended.
3. When the server is back, students' applications reconnect by themselves and send their saved
   work. Watch **Disconnected** fall and the **unsynced** badges clear.
4. The instructor decides how to make up the time: a pause, or additional time afterwards. The
   server's clock, not the laptop's, decides every deadline.

If the outage runs past the deadline, work that reaches the server late is kept but set aside
(quarantined). The instructor can accept it afterwards through a recovery submission. Tell students
their work is not lost, and write down which students were affected.

**If the compile service is unavailable**, students see *The compile service is not available right
now. Your code has been saved.* The request is refused, not queued, because no execution worker that
the server accepts is connected (in production, only one with the isolating sandbox and a passed
self-test is accepted). Students can go on writing and can submit. Tell the instructor and the
administrator; whether to pause is the instructor's decision.

## 15. Quick reference

| I see | I do |
|---|---|
| **Checks failed** | Open the record, read the failed check, help the student fix the cause. Waivers: instructor. |
| **Waiting room** after the start | **Admit**, if your institution's rule allows it. |
| **Disconnected** | Go to the laptop. Do not close the application. |
| **Awaiting recovery** | Check identity, then **Approve recovery**. |
| *Open on another device or window* | Find the real device. Review the incident. |
| **Suspended** | Go to the student, read the events, **Resume** or call the instructor. Record a review. |
| An alert with low confidence | Look. Usually nothing more. |
| **Emergency exit**, or an assistance request | Attend to the student. Approve recovery if they continue; **Respond** without hints. |
| My badge says **Reconnecting** | The table is a few seconds behind. If it lasts, tell the instructor. |
| A student wants more time, or a session ended that should not have | Instructor only. Pass on the reason and the minutes lost. |

The steps for the day, in order, are in the [Examination-day checklist](EXAM_DAY_CHECKLIST.md).
