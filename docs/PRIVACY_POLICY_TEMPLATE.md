# Privacy notice for examinations taken with SecureC Exam (template)

> **This is a template, not legal advice.** It describes what the software records, as built. It
> does not know your law, your institution's rules, or how you have configured and deployed the
> system. Before you give it to students, **[INSTITUTION]** must have it reviewed by its data
> protection officer or legal adviser, replace every bracketed placeholder, delete the sections
> that do not apply, and check each statement against your actual deployment (for example your
> reverse proxy's logs and your backup schedule, which this software does not control).
>
> Notes to the institution are in block quotes like this one. Remove them before publishing.

> **Verification status of the software.** The data inventory below was derived from the source
> code (the database models and the messages the student application sends). Only the Windows
> student application and a development server were run while this build was made; see
> `docs/TESTING_REPORT.md` and `docs/KNOWN_LIMITATIONS.md`. Where a protection has not yet been
> verified on real machines, this template says so. Do not promise students more than
> `docs/SECURITY_CAPABILITY_MATRIX.md` supports.

## Contents

1. [Who is responsible](#1-who-is-responsible)
2. [What this notice covers](#2-what-this-notice-covers)
3. [What is collected](#3-what-is-collected)
4. [What is not collected](#4-what-is-not-collected)
5. [What stays on your own computer](#5-what-stays-on-your-own-computer)
6. [Why it is collected, and the basis for doing so](#6-why-it-is-collected-and-the-basis-for-doing-so)
7. [Who can see it](#7-who-can-see-it)
8. [Automated decisions and human review](#8-automated-decisions-and-human-review)
9. [How long it is kept](#9-how-long-it-is-kept)
10. [Where it is stored and how it is protected](#10-where-it-is-stored-and-how-it-is-protected)
11. [Your rights](#11-your-rights)
12. [If you cannot or do not wish to use your own laptop](#12-if-you-cannot-or-do-not-wish-to-use-your-own-laptop)
13. [Changes to this notice](#13-changes-to-this-notice)
14. [Checklist for the institution](#14-checklist-for-the-institution)

---

## 1. Who is responsible

**[INSTITUTION]** ("we") decides why and how your personal data is used when you take an
examination with SecureC Exam, and is responsible for it.

- Contact for data protection questions: **[DATA PROTECTION CONTACT: name or office, email,
  postal address]**
- Contact for questions about a particular examination: your course instructor, or
  **[EXAMINATIONS OFFICE CONTACT]**

> If a third party hosts the server for you, name them here as a processor and say where the
> data is held: **[HOSTING PROVIDER AND LOCATION, or "on servers operated by [INSTITUTION] at
> [LOCATION]"]**.

## 2. What this notice covers

This notice covers programming examinations that you take on a laptop using the SecureC Exam
student application, supervised in a room by invigilators. It covers:

- the SecureC Exam student application on your laptop;
- the examination server operated by **[INSTITUTION]**;
- the staff web portal used by instructors, invigilators, teaching assistants and administrators.

The application shows a shorter version of this notice before every examination, together with
our support contact, our procedure for contesting a flag and the address of this notice. You
must confirm that you have read it before you can enter.

Monitoring starts when you enter the examination and stops when your session ends. Nothing
described here happens before you enter or after you leave.

## 3. What is collected

### 3.1 Identity and enrolment

| Data | Source |
|---|---|
| Full name, institutional email address | The examination roster uploaded by your instructor; your institutional sign-in, if used |
| Roll number; registration number, department, semester and section where your institution records them | The roster |
| The examinations you are registered for, your group, and any approved accommodation recorded for an examination | The roster and examination staff |
| The identifier your institution's sign-in service uses for you, if institutional sign-in is used | **[IDENTITY PROVIDER]** |
| Sign-in records: when you last signed in, and hashed, expiring sign-in tokens | The server |
| If you sign in with an examination credential: a one-way hash of that credential, when it was issued and first used, and the installation it was first used on | The server |

The server does not store your institutional password. If you sign in with an examination
credential, only a one-way hash of it is stored.

### 3.2 Your examination session

| Data | Detail |
|---|---|
| Session record | A session code, the state of your session and every change of state with its time, reason and who caused it (you, the system, or a named member of staff) |
| Timing | When you acknowledged the notice, passed the checks, started, your deadline, and when your session ended and why |
| Your device, in outline | Operating system and its version, the application version, a random identifier of the installation, and a random identifier of each launch |
| Connection | Whether the application is connected, when it last reported in, and when it was disconnected. A sample of these reports is kept (about one every 30 seconds) together with the time on your computer's clock |
| Activity summary | Which question is open; how long the editor has been in use and when you last interacted with it; when your code last changed and was last saved; how many saves are waiting to be sent |
| Counters | The number of compiles, compile errors, successful runs, blocked pastes, losses of focus, alerts and open incidents in your session |
| Extra time and exceptions | Any extension or check exception granted to you, with the reason and who granted it |
| Messages | Announcements sent to you, messages and warnings from invigilators, and any request for assistance you send, with the response |

### 3.3 Your work

| Data | Detail |
|---|---|
| Your code | Every saved revision of each answer (about every five seconds while you are changing it), with its time, size and checksum, and whether it arrived while you were online, was held on your laptop while offline, or arrived after your session had closed |
| Compiling and running | The code you compiled or ran, the input you supplied, the compiler's messages, your program's output, exit status and the processor time and memory it used |
| Your submission | The final version of each answer, the time, a receipt code, how it was submitted, and a copy of your name, roll number, email, group and section as they were at that moment |
| Evaluation | The results of running your submission against the examination's tests, and marks and notes entered by staff |
| Similarity analysis | If your instructor runs it: a score and matching line ranges between your submission and another student's. This is advisory and is reviewed by a person |

### 3.4 Monitoring records

These are recorded only while you are in the examination.

| Event | What is recorded | What is not |
|---|---|---|
| The examination window loses focus | The time, how long, and the kind of thing that took focus: the lock screen, sleep, a system dialog, an assistive tool, another application briefly, another application that stayed in front, or "unknown". Whether you appeared to initiate it (for example with the task switcher). **[IF ENABLED: the name of the program that took focus.]** | Window titles, window contents, what you did in the other application |
| Focus returns | The time and how long focus was away | |
| A paste or drag-and-drop into the examination is blocked | The time, how it was attempted (for example Ctrl+V), which field, how many times, and the **length** of the text | The text itself. It is not read beyond counting its length, and it is not stored or sent |
| A large edit | That a single edit inserted or replaced an unusually large amount of text, and how many characters. This is advisory only | The text (it is already part of your saved code) |
| A listed program is running | The name of a remote-access, screen-sharing or screen-recording product from the examination's prohibited list that is running, and whether a session appeared to be in progress | The list of programs on your computer. It is read on your laptop, compared with the list, and discarded |
| Virtual machine | Whether the system identifies itself as virtual hardware and, only if it does, the manufacturer and model names it reports | The serial number of your computer, which is not read at all. The manufacturer, model and BIOS vendor and version are read on your laptop to make the comparison and are not otherwise transmitted |
| Remote session | Whether the session is a Remote Desktop session | |
| Displays | The number of displays connected, when it exceeds the number permitted | What is on them |
| Power | That the computer resumed from sleep | |
| System checks | The result and a short description of each check before entry (for example "1 display connected", "4200 MB free", "Clock differs from the server by 0.4 s") | |
| Session events | Emergency exit and the reason you gave; a restart of the application; an attempt to open your session on a second installation; a long disconnection | |
| Incidents and reviews | When events are grouped into an incident: its category, severity, the action taken, every decision and note recorded by staff, and any objection you record (see section 8) | |

> The name of the program that takes focus is recorded only if the examination's policy has
> "record foreground process" turned on. **It is on by default.** Decide whether you need it, and
> make this section match your setting.

### 3.5 Records about staff

Every action a member of staff takes on your session, including each time they view your code or
a submission, is written to an audit log with their identity, the time, and the network address
they connected from.

> The application does not write students' network (IP) addresses to its database. **Your reverse
> proxy or load balancer almost certainly logs them.** State here how long those logs are kept:
> **[WEB SERVER LOG RETENTION]**. Rate limiting also holds addresses, in the server's memory or in
> its cache (Redis), for about a minute.

## 4. What is not collected

The SecureC Exam student application does **not**:

- record keystrokes;
- take screenshots or record your screen;
- use your camera or microphone;
- read, search or upload your files;
- read your browser history, your messages, or the contents of any other application;
- read your clipboard, other than to count the length of something it has just refused to paste;
- send a list of the programs installed or running on your computer;
- close, block or modify your other applications;
- install services or drivers, or change any setting of your operating system;
- run, or record anything, after your examination session has ended.

Your programs are compiled and run on **[INSTITUTION]**'s servers, not on your laptop.

> Some protections are attempts by the application to limit what leaves its own window. Do not
> describe them to students as guarantees. In particular: leaving the examination window is
> **detected, not prevented**; detection of remote-access and screen-sharing tools is limited to
> a fixed list of known products and shows only that a program is running; hiding the window
> from screen capture depends on the operating system and has **not yet been verified** on real
> machines; and the macOS and Linux applications have **not yet been run**.

## 5. What stays on your own computer

The application keeps a small data folder of its own in your user profile:

- its settings: a random identifier for the installation and the address of the examination
  server;
- during an examination, a safety copy of your answers and of any monitoring events not yet
  delivered to the server, so that they survive a crash. Where your operating system provides a
  key store, these files are encrypted with it; the system checks say so when it is not
  available on your computer.

No system setting is changed and no service or driver is installed.

The safety copy is deleted once the server has confirmed your submission. If your session ends
another way (for example the examination was cancelled, or work was written that the server did
not accept), the copy is kept in case staff authorise a recovery, and is then removed
automatically the next time the application is started after the copy has been untouched for 30
days. You can remove everything at any time by uninstalling the application and deleting its
data folder.

> The automatic removal runs only when the application is started. A student who never opens it
> again keeps the leftover copy until they delete the folder or uninstall. Say how to do that:
> **[INSTRUCTIONS OR SUPPORT CONTACT]**.

## 6. Why it is collected, and the basis for doing so

| Purpose | Data used |
|---|---|
| To identify you and confirm you are entitled to sit the examination | Identity and enrolment |
| To deliver the examination, keep your work safe against crashes and network failures, and give you a receipt | Session data and your work |
| To assess your work | Your submission, evaluation results, marks |
| To run a fair examination and to investigate suspected breaches of the examination rules | Monitoring records, incidents, similarity results |
| To answer your requests for help and to deal with technical problems fairly (for example by granting extra time) | Connection data, messages, assistance requests, extensions |
| To hold staff accountable for how they use these records | Audit log |
| To keep the service secure and working | Device outline, connection data, server logs |

**Legal basis: [LEGAL BASIS]**

> State your basis under your applicable law for each purpose (for example: performance of a
> task in the public interest or the educational contract for delivery and assessment; legitimate
> interests or a statutory duty for academic integrity). If you rely on consent for any part,
> remember that consent must be freely given, which is difficult where the alternative is not
> sitting the examination; see section 12. If any accommodation record reveals health
> information, identify the additional basis you rely on for that.

## 7. Who can see it

Access is limited by role and by examination. Staff see only the examinations they are assigned
to.

| Role | Can see |
|---|---|
| **Instructor** of the course or examination | Everything about that examination: roster, live monitoring, your code, incidents, submissions, evaluation, similarity results, the examination's audit log |
| **Invigilator** assigned to the examination | Live monitoring, your code during the examination, incidents and their review, messages. If assigned to one group, only students in that group. Invigilators do not see submissions or marks |
| **Teaching assistant** assigned to the examination | Submissions, evaluation results and marking. Teaching assistants do **not** see monitoring records, incidents or live code |
| **Administrator** | Everything, in order to operate the system, including the system-wide audit log |
| **Other students** | Nothing of yours |
| **You** | In the application: your own session, your own code, your receipt, and the incidents recorded against your session with what was done and their review status |

Exports of submissions or incident records are made only by staff with permission to do so, and
each export is logged.

We do not sell your data or use it for advertising. We share it outside **[INSTITUTION]** only:
**[LIST RECIPIENTS, for example an academic misconduct panel, an external examiner, a hosting
provider acting on our instructions, or "we do not share it"]**.

> Exports are files under your control once downloaded. Say where they are stored and who may
> hold them. Do not place them in public repositories or behind public links.

## 8. Automated decisions and human review

The software can act automatically on what it detects, according to the policy your instructor
chose for the examination. You are told the policy's effect in the notice before you enter.

- Under any policy, an event may simply be **recorded**.
- You may be shown a **warning**.
- Your session may be **suspended** until an invigilator has reviewed it. Your work is kept and
  the invigilator can let you continue.
- Under a strict policy, and **only for a condition detected with the highest confidence** (a
  confirmed switch to another application), your examination may be **finalised automatically**
  with the work saved up to that moment. Anything less certain is suspended for a person to
  review instead.
- "Advisory" signals (a large edit, a disconnection, a restart, a clock difference) never suspend
  or finalise an examination by themselves.

A flag raised by the software is **not** a finding of misconduct. Every incident is reviewed by a
member of staff, who records a decision. No academic penalty is applied by the software.

You have the right to give your account of what happened and to contest a flag or a decision.

- In the application, **Session records** (during the examination and on the final screen) lists
  the incidents recorded against your session, what was done and where the review stands.
  **Record an objection** stores your statement (5 to 2000 characters) with the incident for the
  person who reviews it. It cannot be edited afterwards, though you can add another.
- You can also tell the invigilator at the time, or use **[APPEALS OR MISCONDUCT PROCEDURE, with
  a link]**.

Recording an objection does not by itself undo a warning, a suspension or a finalisation. A
member of staff decides, and only staff can reverse an action.

> Enter your support contact, your contest procedure and the address of this notice in the
> portal's institution Settings: the student application then shows them in the notice before
> every examination. It cannot open web pages, so students must be given this notice in advance.
> The objection screen is recent; see `docs/TESTING_REPORT.md` for how far it has been verified.

## 9. How long it is kept

The software applies two retention periods to each examination, counted from the day the
examination ended. The period used is the examination's own, if its instructor set one;
otherwise the period our administrator has set for the institution; otherwise the software
default.

| Category | Our period | Software default | What is deleted when it expires |
|---|---|---|---|
| **Monitoring records** | **[INCIDENT RETENTION PERIOD]** | 180 days | Monitoring events; incidents with their reviews and your objections; connection samples; system-check results; personal messages and warnings sent to you; your requests for assistance; check exceptions granted to you. The session record's counts of blocked pastes, losses of focus, alerts, open incidents and warnings are reset to zero |
| **Submission data** | **[SUBMISSION RETENTION PERIOD]** | 365 days | Saved code revisions, compile and run records, submissions with their files and evaluation, and the history of session state changes |

Deletion is carried out automatically by the server, and each run is written to the audit log.

**The audit log is never deleted.** Entries recording what staff did (for example that a named
member of staff viewed your code, changed a session, or exported data, and when) are kept for as
long as the system's database exists, and the software does not allow them to be edited or
removed. They identify your session or your account by its internal identifier.

Some other records are **not** removed by those two periods:

| Record | Kept until |
|---|---|
| Your user account and profile, and the roster entries for each examination | **[ACCOUNT RETENTION, for example "one year after you leave the institution"]** |
| The session record itself: its timings, the outline of your device, and activity totals such as the number of compiles | **[SESSION RECORD RETENTION]** |
| Extensions with their reasons; announcements sent to everyone or to a group | **[RETENTION]** |
| The audit log of staff actions | Never deleted by the software (see above). **[STATE WHETHER AND WHEN YOU ARCHIVE OR DESTROY THE DATABASE]** |
| Marks transferred to **[STUDENT RECORDS SYSTEM]** | According to that system's rules |
| Exports downloaded by staff | **[EXPORT RETENTION AND LOCATION]** |
| Backups of the database | **[BACKUP RETENTION]**. Deleted data remains in backups until they expire |
| Web server and system logs | **[LOG RETENTION]** |

> The rows above describe what the software leaves in place, not a recommendation. If your
> policy requires the session record, extensions or accounts to be removed, you need an
> administrative procedure for it; an administrator can also delete an examination's monitoring
> or submission data on request, for one student or for all. Choose your periods deliberately:
> long enough to complete marking, appeals and misconduct proceedings, and no longer. The
> software does not hold back data that relates to an open case: if a case is still open when a
> period is about to expire, lengthen that examination's period first.

## 10. Where it is stored and how it is protected

- Data is stored on **[SERVER LOCATION AND OPERATOR]**.
- The student application talks only to the examination server, over an encrypted (HTTPS)
  connection.
- Passwords and examination credentials are stored only as one-way hashes.
- Access by staff requires sign-in, is limited by role and by examination, and is logged.
- Monitoring events and audit entries cannot be edited once written.
- Programs you submit are run in an isolated environment on separate servers that hold no
  student records.
- Backups: **[BACKUP ARRANGEMENTS AND ENCRYPTION]**.

> List only the measures you have actually deployed and checked. `docs/DEPLOYMENT.md` and
> `docs/SECURITY_CAPABILITY_MATRIX.md` describe what the software provides; several server
> components were not run during development and must be verified in your environment.

## 11. Your rights

Depending on the law that applies to **[INSTITUTION]**, you may have the right to:

- be told what data is held about you and receive a copy of it;
- have inaccurate data corrected (if your name or roll number is wrong, tell an invigilator
  before the examination; the application takes them from the roster and you cannot change them
  yourself);
- have data erased or its use restricted in some circumstances;
- object to some uses of your data;
- not be subject to a decision based solely on automated processing that significantly affects
  you, and to obtain human review of such a decision (see section 8);
- complain to **[SUPERVISORY AUTHORITY, with contact details]**.

To exercise a right, contact **[DATA PROTECTION CONTACT]**. We will respond within
**[RESPONSE PERIOD]**.

> The software has no self-service export or deletion for students. Requests are handled by
> staff: instructors can view and export a student's code, submissions and incident records for
> an examination, and an administrator can delete the monitoring data, the submission data, or
> both, of an examination for one student or for all of them (the deletion is audited). Some
> requests may be limited by law while an assessment or a misconduct case is in progress; say so
> if that applies.

## 12. If you cannot or do not wish to use your own laptop

**[DESCRIBE THE ALTERNATIVE: for example "You may sit the examination on an institution-owned
computer in the supervised laboratory. Tell [CONTACT] by [DEADLINE]."]**

The same applies if your laptop cannot pass the system checks, if you use an operating system
the application does not support, or if you need an accommodation that the application cannot
provide.

> Offer a real alternative. Requiring software on a personally owned device without one weakens
> any claim that students had a choice, and some students' devices will not be suitable.

## 13. Changes to this notice

This notice was last updated on **[DATE]** and applies to SecureC Exam version **[VERSION]**.
We will tell you about material changes before an examination by **[METHOD]**.

---

## 14. Checklist for the institution

> Remove this section before publishing.

- [ ] Reviewed by the data protection officer or legal adviser.
- [ ] Every bracketed placeholder replaced; every block-quoted note removed.
- [ ] Section 3.4 matches each examination's policy, in particular whether the name of the
      program that takes focus is recorded.
- [ ] Retention periods in section 9 match what is configured. The software uses, in this
      order: the examination's own policy value; the institution setting in the portal's
      Settings; the server default (`SECUREC_DEFAULT_SUBMISSION_RETENTION_DAYS`, 365, and
      `SECUREC_DEFAULT_INCIDENT_RETENTION_DAYS`, 180).
- [ ] Section 9 says plainly that audit-log entries are never deleted, and states what you do
      with the database in the long term.
- [ ] The support contact, contest procedure and privacy notice address are entered in the
      portal's Settings, so the student application shows them.
- [ ] A procedure exists for the records the automatic retention job does not remove.
- [ ] Reverse-proxy and system log retention is known and stated.
- [ ] Backup retention is known and stated.
- [ ] A data protection impact assessment has been carried out if your law requires one for
      monitoring of this kind.
- [ ] An alternative to using a personal laptop is offered and described.
- [ ] The procedure for contesting a flag is published. Students know they can record an
      objection under Session records, and staff know to read it, and to record a statement
      themselves for a student who gives one orally.
- [ ] Students receive this notice before the examination day, not only in the application.
- [ ] The statements in sections 4 and 10 have been checked against a pilot examination on real
      machines, not only against this template.
