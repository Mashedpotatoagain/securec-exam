# Administrator guide

This guide is for the **System administrator** of a SecureC Exam installation: the person who
creates staff accounts and courses, watches the health of the system, and answers for its audit log
and data retention.

It describes what the portal does today. Where something is not implemented, not connected, or was
not exercised during development, this guide says so.

Related documents:

- [Instructor guide](INSTRUCTOR_GUIDE.md) and [Invigilator guide](INVIGILATOR_GUIDE.md)
- [Installation](INSTALLATION.md), [Deployment](DEPLOYMENT.md), [Backup and
  recovery](BACKUP_AND_RECOVERY.md)
- [Security capability matrix](SECURITY_CAPABILITY_MATRIX.md): what is Prevented, Detected or Not
  supported on each platform
- [Testing report](TESTING_REPORT.md), [Performance report](PERFORMANCE_REPORT.md), [Known
  limitations](KNOWN_LIMITATIONS.md)
- [Troubleshooting](TROUBLESHOOTING.md), [Examination-day checklist](EXAM_DAY_CHECKLIST.md)

**Contents:** [1 What an administrator can and cannot
do](#1-what-an-administrator-can-and-cannot-do) · [2 Creating the first
administrator](#2-creating-the-first-administrator) · [3 Signing in and your own
password](#3-signing-in-and-your-own-password) · [4 Users and roles](#4-users-and-roles) · [5
Courses and their instructors](#5-courses-and-their-instructors) · [6 Institution
settings](#6-institution-settings) · [7 System status and the execution
workers](#7-system-status-and-the-execution-workers) · [8 Audit log](#8-audit-log) · [9 Data
retention and deletion](#9-data-retention-and-deletion) · [10 Demonstration
mode](#10-demonstration-mode) · [11 Checking a configuration before
production](#11-checking-a-configuration-before-production) · [12 What was not exercised during
development](#12-what-was-not-exercised-during-development) · [13 When something goes
wrong](#13-when-something-goes-wrong)

---

## 1. What an administrator can and cannot do

There are five roles. The portal shows them with these names:

| Role | What it is for |
|---|---|
| **System administrator** | Accounts, courses, institution settings, system status, the system-wide audit log. Has full rights on every examination. |
| **Instructor** | Creates and runs examinations for the courses they are assigned to. |
| **Invigilator** | Supervises an examination they are assigned to: live monitoring, incidents, messages, suspension. |
| **Teaching assistant** | Sees submissions of an examination they are assigned to, records marks, exports. No live monitoring. |
| **Student** | Sits examinations in the desktop application. Students never use this portal. |

A person may hold several staff roles. A student account cannot hold a staff role.

Roles are read from the database on every request, so a change of role takes effect immediately; the
portal also signs the user out so they sign in again with the new role.

Two things an administrator **cannot** do from the portal:

- Edit or delete an audit entry. The portal has no such function.
- Read a student's password or examination credential. Only hashes are stored.

## 2. Creating the first administrator

The first account is created on the server, from the command line, because there is nobody yet who
could create it in the portal. Run this on the machine that hosts the backend, in the
`services/backend` folder, with the Python virtual environment active:

```
python -m app.cli migrate
python -m app.cli create-admin --email admin@college.edu --name "Ada Admin"
```

1. `migrate` brings the database to the latest revision and creates the five roles. It prints
   `Database is at the latest revision.`
2. `create-admin` asks for a password. You have two choices:
   - Type a password twice. It must be at least 12 characters and mix at least three of: lower case,
     upper case, digits, symbols.
   - Press Enter without typing anything. A one-time password is generated and printed once. It must
     be changed at the first sign-in.
3. The command prints `Administrator admin@college.edu created.`

If the command prints `An account with this email already exists.`, use a different address or sign
in with the existing account. If it rejects the password, it says which rule was not met.

A generated one-time password is not stored anywhere in readable form, and there is no "forgot
password" function. If the only administrator loses their password, create a second administrator
with the same command and a different email address, then reset the first one from the portal.
Better: create **two** administrator accounts for different people from the start, so that one can
reset the other's password.

## 3. Signing in and your own password

1. Open the portal address your installation uses.
2. On **Sign in to SecureC Exam**, type your **Email** and **Password** and press **Sign in**.
3. If your institution's sign-in is configured, the page also shows **Sign in with …** below the
   form. It takes you to your institution's sign-in page and returns you to the portal.

If you signed in with a one-time password you will see **A new password is required**. Fill in
**One-time password**, **New password** and **Repeat new password**; you cannot do anything else
until this is done. To change your password later, use **Change password** at the top right.
Changing it signs out your other sessions.

Sign-in attempts are limited in two ways. Each **account** is limited to 10 attempts a minute, which
is what slows down password guessing; after that the server asks you to wait. Each **client
address** has its own, much higher limit (600 a minute by default), so that a whole class signing in
from behind one network address is not blocked. Both are server settings (see
[Deployment](DEPLOYMENT.md)).

At the top of every page you will see **Examinations** and, for administrators only,
**Administration**, with the sections **Users**, **Courses**, **Institution settings**, **System
status** and **Audit log**.

## 4. Users and roles

Open **Administration → Users**.

The table lists every account with these columns: **Name**, **Email**, **Roles**, **Status**,
**Sign-in**, **Last sign-in**, **Actions**. Use **Search users** (name, email or roll number) and
the **Role** filter to narrow it.

### Create a staff account

1. Press **Create staff account**.
2. Fill in **Email** and **Full name**.
3. Under **Roles**, tick one or more of **System administrator**, **Instructor**, **Invigilator**,
   **Teaching assistant**.
4. Press **Create account**.

What happens next depends on how your installation signs staff in:

- **With institutional sign-in configured:** the dialog says *The user signs in with their
  institution account. No password is issued.*
- **Without it:** a dialog titled **Account created for …** shows a **One-time password**. Press
  **Copy password**, pass it to the person over a channel you trust, then press **I have noted it**.
  The warning **This password cannot be shown again** is literal: only its hash is stored.

The user must choose a new password at their first sign-in. Until they do, the **Status** column
shows **Must change password**.

Student accounts are **not** created here. They are created when an instructor imports a roster into
an examination (see the [Instructor guide](INSTRUCTOR_GUIDE.md#5-roster-groups-and-credentials)).

### Change a name or roles

1. Press **Edit** on the user's row.
2. Change **Full name** or the **Roles** ticks.
3. Press **Save changes**.

Things to know:

- **Changing roles signs the user out.** They must sign in again.
- Assignments to examinations are not removed, but a duty stops working if the role it needs is
  removed. For example, an invigilator duty needs the Invigilator or Instructor role.
- You cannot remove your own administrator role. The tick is disabled with the note *You cannot
  remove your own administrator role.*
- A student account shows **Student account** instead of the role ticks.

### Reset a password, deactivate an account

**Reset password** on a staff account's row stops the current password working, signs the user out
everywhere and shows you a one-time password once; pass it on as above. There is no **Reset
password** for students: they sign in with their institution account or with an examination
credential, and a lost credential is replaced on the examination's **Roster** tab.

**Deactivate** signs the user out everywhere; they cannot sign in until you press **Reactivate**.
Their records are kept. You cannot deactivate your own account. Deactivate rather than repurpose an
account when someone leaves: the audit log refers to accounts, and a reused account would attribute
old actions to a new person.

## 5. Courses and their instructors

An examination always belongs to a course. An instructor can create examinations only for a course
you have assigned them to. If an instructor tells you the **Course** list is empty when they create
an examination, with the hint *You are not an instructor on any course. Ask a system administrator*,
this section is the fix.

Open **Administration → Courses**.

**Create a course.** Press **Create course**, fill in **Course code** (for example `CS101`; it is
stored in upper case), **Name** and optionally **Semester**, and press **Create course**. The code
may contain letters, digits, spaces, dots, hyphens and underscores, and must start with a letter or
digit.

**Assign an instructor.** Press **Assign instructor** on the course's row, choose the person under
**Instructor** and press **Assign instructor**. Only active accounts with the Instructor role are
listed; create the account on the **Users** page first. An instructor of a course can create
examinations for it **and has full control of every examination of that course**, including those
created by other instructors. Assign accordingly.

**Remove an instructor.** Press **Remove** next to their name and confirm. They lose control of that
course's examinations unless they created them or are assigned to them as co-instructor.

## 6. Institution settings

Open **Administration → Institution settings**. The page lists six values:

| Setting shown | What it does |
|---|---|
| **Institution name** | Sent to the student application, which shows it. |
| **Support contact** | How students report technical issues during an examination. Sent to the student application. |
| **Contest procedure** | How students contest an incident classification. Sent to the student application. |
| **Privacy notice URL** | Link to your institution's approved examination privacy notice. Sent to the student application, which shows it as a link. Must start with `https://`. |
| **Submission retention days** | Days to keep submissions after an examination ends, for every examination that does not set its own value. |
| **Incident retention days** | Days to keep monitoring and incident data after an examination ends, for every examination that does not set its own value. |

Each has a badge, **Set here** or **Server default**, and **Save** and **Reset** buttons. Day values
must be between 1 and 3650; text is limited to 2000 characters. Every change is written to the audit
log and takes effect without a restart.

The first four are sent to the student application together with its sign-in configuration (`GET
/auth/config`), so they are public to anyone who can reach the server: do not put anything
confidential in them. Until you set an institution name here, the one in the server configuration is
used.

The two retention values are used by the retention job in this order: the examination's own value on
its **Policy** tab, then the value on this page, then the server default (365 and 180 days unless
the server configuration says otherwise). Fill in **Support contact**, **Contest procedure** and
**Privacy notice URL** before the first real examination; a template for the notice is in [Privacy
policy template](PRIVACY_POLICY_TEMPLATE.md).

## 7. System status and the execution workers

Open **Administration → System status**. Press **Refresh** to read it again; the page does not
refresh by itself.

### Readiness

A badge shows **Ready** or **Not ready**, followed by one line per check:

| Check | Values you may see | Meaning |
|---|---|---|
| **Database** | Ok, or an error | The server can reach its database. |
| **Redis** | Ok, Not configured, or an error | Shared rate limits and live updates across several server processes. *Not configured* is normal on a single development machine and is refused in production. |
| **Execution workers** | Ok, None connected | Whether a worker the server accepts is available to compile and run code. |

**Ready** depends on the database and Redis only. The service is still *Ready* with no worker
connected, because students can write, save and submit without one.

### Configuration

Shows **Environment**, **Database**, **Redis configured**, **Institutional sign-in** and
**Background scheduler in this process**.

If the environment is production and a setting is unsafe, a red notice titled **This configuration
is not safe for production** lists every problem. A production server refuses to start in that
state, so in normal operation you should never see this notice; if you do, treat it as an incident.

**Background scheduler in this process** must be *Yes* in exactly one server process. The scheduler
is what auto-submits sessions at their deadline, marks students as disconnected, and applies
retention. If it is *No* everywhere, sessions are not submitted automatically when their time runs
out.

### Execution queue and workers

**Jobs waiting** is the number of compile, run and evaluation jobs not yet taken by a worker. The
table below it lists every worker that has ever registered:

| Column | Meaning |
|---|---|
| **Worker** | The worker's identifier. |
| **State** | **Connected**, or **Not responding** when it has been silent for about 30 seconds. |
| **Sandbox** | How it isolates student programs: `isolate`, or `dev-unsafe`. |
| **Self-test** | **Passed**, **Failed** or **Not reported**. |
| **Last seen** | When it last reported. |

How to read it:

- A worker counts as **available** only when it is connected **and** its self-test has passed. In
  production it must **also** report the `isolate` sandbox: the server gives jobs to no other kind
  of worker there, whatever the worker itself is configured to do. A worker that is listed but not
  accepted takes no job and does not count.
- With **no available worker**, a student who presses compile or run is told *The compile service is
  not available right now. Your code has been saved.* The request is refused, not queued. Their code
  is saved first in every case. The page says the same under **No execution worker is connected**.
- Writing, autosave and final submission **never** depend on a worker.
- Automatic evaluation of submitted files (compiling each file and running all test cases) waits in
  the queue until a worker is available.
- If the queue is full, students are told the compile service is busy and to try again shortly.

> **The `dev-unsafe` sandbox has no isolation at all.** It runs student programs directly on the
> worker machine with that machine's privileges. It exists so the system can be developed on a
> laptop. **Never use it for a real examination.** The worker refuses to start with it when its
> environment is `production`, and elsewhere only with an explicit
> `SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1`. If the **Sandbox** column shows `dev-unsafe` on a server that
> students will use, stop and fix the deployment.

The production sandbox is `isolate` on a dedicated Linux machine. It is written but **was not
executed during development**; see [section 12](#12-what-was-not-exercised-during-development) and
the [Testing report](TESTING_REPORT.md) before relying on it.

Only administrators see this page. The portal does not show worker status to instructors or
invigilators (the server offers it to them through the API, but no screen uses it), so on an
examination day somebody with the administrator role should be reachable to check it.

## 8. Audit log

Open **Administration → Audit log**. It lists every recorded action across the system, newest first,
with these columns: **Time**, **Action**, **By**, **Object**, **Examination**, **Address**,
**Details**.

Filters:

- **Action starts with**: for example `session.` for actions on a student's session, `export.` for
  downloads, `exam.` for lifecycle and configuration.
- **Examination**: one examination.
- **User identifier**: the internal identifier (a UUID) of the acting user. On this page the **By**
  column shows it in small type under each person's name, roles and email. Select it there, paste it
  into the field and press **Apply filters** to see everything that person did.

Press **Apply filters**, or **Clear** to remove them.

What is recorded includes: account administration (account creation, role changes, password resets),
course changes, setting changes, every examination lifecycle step, roster imports and credential
issue, policy changes, every view of a student's code or submitted file, every export, every action
on a student's session, every incident review, retention runs and data deletion.

Entries written by the server itself show **System** in the **By** column.

Entries cannot be edited or removed from the portal. On PostgreSQL the database additionally refuses
updates and deletes on the audit table for the application's own database account; this trigger was
written but not executed during development (see [Database schema](DATABASE_SCHEMA.md)).

Each examination also has its own **Audit** tab, visible to its instructors, with the entries for
that examination only.

## 9. Data retention and deletion

Two kinds of data have separate retention periods, counted from the moment an examination ends or is
cancelled:

| Data | What it contains | Default |
|---|---|---|
| Monitoring and incident data | Everything recorded about the sitting rather than the answers: security events, incidents and their reviews, heartbeats, pre-examination check results, personal messages and warnings sent to a student, assistance requests and preflight waivers. The monitoring counters kept on each session (pastes blocked, focus losses, warnings, open incidents) are reset to zero. Announcements to everyone or to a group are kept. | 180 days |
| Submission data | Submissions and their files, saved code revisions, compile jobs, session history | 365 days |

How it works:

1. A background task runs about a minute after the server starts and then once a day, in the process
   that runs the scheduler.
2. For each finished examination it compares the time since the end with the two periods. The period
   is the examination's own value (its **Policy** tab, under **Retention**), then the value on the
   **Institution settings** page, then the server default.
3. Data past its period is deleted. Each deletion is written to the audit log as `retention.purge`,
   with the counts removed.

**Audit entries are never deleted**, by this job or by anything else in the application.

**Run retention now.** On **Administration → Institution settings**, the section **Data retention**
has the button **Run retention now**. It asks for confirmation (**Apply the retention periods
now?**), then does at once what the daily task would do, and shows a table of what was removed from
each examination, or **Nothing was due for deletion**. Deleted data cannot be restored from the
portal, so take a backup first ([Backup and recovery](BACKUP_AND_RECOVERY.md)). The run is recorded
in the audit log with your name.

**Deleting one student's data on request has no screen in the portal. It is an API call only**,
deliberately: `POST /api/v1/admin/data-deletion` deletes the incident data, the submission data, or
both, for one finished examination or for one student of it. It needs a reason of at least 10
characters and the literal text `DELETE` in the `confirm` field, works only after the examination
has ended, cannot be undone, and is audited. See the [API documentation](API_DOCUMENTATION.md).

## 10. Demonstration mode

Demonstration mode lets you try the whole system with ready-made accounts and a practice
examination.

```
python -m app.cli seed-demo
```

This works only with `SECUREC_DEMO_MODE=1` and outside production. It creates one administrator, one
instructor, two invigilators, two teaching assistants, twenty students (`CS001` to `CS020`) in two
groups, and a published practice examination with five questions. The command prints the accounts,
the staff password they share, the access code and the pattern of the student credentials.

`python -m app.cli reset-demo --yes` **deletes everything in the configured database** and recreates
the demonstration data. Without `--yes` it only prints which database it would wipe.

Why this is refused in production:

- The demonstration passwords and credentials are published in the source code. Anyone can read
  them.
- A production server will not start with `SECUREC_DEMO_MODE` on.
- Demonstration accounts are marked as such, and the server refuses their sign-in whenever
  demonstration mode is off, even if the rows are still in the database.

Never import a real roster into a database that holds demonstration data, and never point
demonstration mode at a database that holds real data.

## 11. Checking a configuration before production

```
python -m app.cli check-config
```

It prints the environment and either *This configuration is acceptable for production.* or the list
of what would have to change. The same list is enforced at start-up in production. It requires:

- a random secret key and a random worker token of at least 32 characters (the development values
  are refused);
- a PostgreSQL database (SQLite is refused);
- demonstration mode off;
- `https` for the public address and for every allowed origin, with no wildcard origin;
- Redis configured;
- the worker-facing internal API on its own private listener, not served from the public
  application;
- database tables created by migrations, not automatically at start-up.

Passing this check means the configuration is not obviously unsafe. It does not mean the deployment
has been tested. See [Deployment](DEPLOYMENT.md).

## 12. What was not exercised during development

Read this before promising anything to your institution. The details and the evidence are in the
[Testing report](TESTING_REPORT.md) and [Known limitations](KNOWN_LIMITATIONS.md).

- **PostgreSQL.** All server tests ran on SQLite. The PostgreSQL-specific parts (row locking, the
  job queue's locking, the append-only triggers) were written but not run.
- **Redis.** The Redis-backed rate limiter and live-update fan-out were tested against an in-process
  imitation of Redis, not a real Redis server.
- **The `isolate` sandbox.** Never executed. Compiling and running were exercised only with the
  development runner, which has no isolation.
- **Container images, the production compose files, the reverse proxy configuration, the backup
  scripts and the CI workflows.** Written, not run.
- **macOS and Linux student applications.** The platform code exists; it was not run on those
  systems. Only the Windows client was exercised.
- **Institutional sign-in.** Tested against a simulated identity provider only.
- **A supervised pilot examination with real students** has not been held.

Hold a mock examination (tick **Mock examination** when creating it) on your real deployment, with
real laptops, before any examination that counts.

## 13. When something goes wrong

| What you see | What to check |
|---|---|
| An instructor cannot create an examination: the **Course** list is empty | Assign them to a course ([section 5](#5-courses-and-their-instructors)). They also need the Instructor role. |
| An instructor cannot find a colleague under **Assign staff** | The colleague needs an active account with a role that fits the duty: Invigilator or Instructor for invigilating, Teaching assistant or Instructor for assisting. |
| A user says they were signed out unexpectedly | Their roles or password were changed, their account was deactivated, or they opened the portal in a duplicated browser tab (see [Known limitations](KNOWN_LIMITATIONS.md)). Ask them to sign in again in one tab. |
| Students report *The compile service is not available right now* | **System status → Execution queue**. No worker is connected with a passed self-test. Start or repair a worker. Students can keep writing and can submit. |
| **Self-test: Failed** on a worker | That worker takes no jobs, by design. Read the worker's log for the failed probe. Do not work around it. |
| **Sandbox: dev-unsafe** on a real server | Stop. See [section 7](#7-system-status-and-the-execution-workers). |
| **Not ready** | The database or Redis check failed. See [Troubleshooting](TROUBLESHOOTING.md). |
| Sessions are not auto-submitted at their deadline | **Background scheduler in this process** is *No* in every server process. Enable it in exactly one. |
| You need to remove one student's data on request | Use the data-deletion API call after the examination has ended ([section 9](#9-data-retention-and-deletion)). |

During an examination the staff in the room follow the [Invigilator guide](INVIGILATOR_GUIDE.md);
your part is to keep the server and the workers running.
