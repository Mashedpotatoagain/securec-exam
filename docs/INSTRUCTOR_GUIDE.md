# Instructor guide

This guide is for an **Instructor** who prepares, runs and marks a C programming examination in
SecureC Exam. It follows the order in which you will do things: create the examination, add
questions, import the roster, set the policy, assign staff, run the examination, and work with the
submissions afterwards.

Three words are used with a fixed meaning. **Prevented**: the application stops the action from
happening. **Detected**: the action can happen; the application reports it. **Not supported**: the
application can neither stop nor reliably report it on that platform. Which of these applies to each
protection on each operating system is set out in the [Security capability
matrix](SECURITY_CAPABILITY_MATRIX.md). This guide does not repeat that table. Read it before
choosing a policy: many protections are detection only, and some were not verified on every
platform.

Related documents: [Invigilator guide](INVIGILATOR_GUIDE.md), [Administrator guide](ADMIN_GUIDE.md),
[Student guide](STUDENT_GUIDE.md), [Examination-day checklist](EXAM_DAY_CHECKLIST.md),
[Troubleshooting](TROUBLESHOOTING.md), [Known limitations](KNOWN_LIMITATIONS.md), [Testing
report](TESTING_REPORT.md).

**Contents:** [1 Before you start](#1-before-you-start) · [2 Create an
examination](#2-create-an-examination) · [3 The examination page](#3-the-examination-page) · [4
Questions and test cases](#4-questions-and-test-cases) · [5 Roster, groups and
credentials](#5-roster-groups-and-credentials) · [6 Policy](#6-policy) · [7 Staff](#7-staff) · [8
Running the examination](#8-running-the-examination) · [9 Additional time and preflight
waivers](#9-additional-time-and-preflight-waivers) · [10 Submissions, marks and
exports](#10-submissions-marks-and-exports) · [11 Similarity analysis](#11-similarity-analysis) ·
[12 Reopening and recovery after finalisation](#12-reopening-and-recovery-after-finalisation) · [13
Audit trail](#13-audit-trail) · [14 When something goes wrong](#14-when-something-goes-wrong)

---

## 1. Before you start

You need two things from a system administrator: an account with the **Instructor** role, and an
assignment as instructor of the **course** the examination belongs to. You have full control of
every examination of a course you are instructor of, including those created by a colleague, and of
every examination you created.

Sign in with your **Email** and **Password** (or **Sign in with …** if your institution's sign-in is
configured); the first page is **Examinations**. Plan a **mock examination** in the real rooms, on
real laptops, before one that counts: the system has not yet been used in a supervised pilot, and
the [Testing report](TESTING_REPORT.md) says what was and was not exercised.

## 2. Create an examination

On **Examinations**, press **Create examination** and fill in the dialog:

| Field | Notes |
|---|---|
| **Course** | Only courses you are instructor of are listed. If the list is empty you will see *You are not an instructor on any course. Ask a system administrator.* |
| **Name** | Shown to students. |
| **Duration in minutes** | 1 to 720. |
| **Compiler standard** | C99, C11 or C17. |
| **Scheduled start**, **Scheduled end** | Optional, in your local time. They are information only; the clock starts when you press **Start**. |
| **Question mode** | See below. |
| **Late entry allowed for (minutes)** | Minutes after the start during which students may still begin by themselves. Empty means no cut-off. |
| **Policy preset** | **Monitor: record only**, **Standard: warn, suspend on serious events**, or **Strict: suspend or finalise**. Everything can be changed later on the **Policy** tab. |
| **Shuffle the order of questions for each student** | Each student gets their own order. |
| **Mock examination** | For practice and equipment checks. Shown to students as a mock. |

Press **Create examination**. It opens on its **Setup** tab with the status **Draft**. The question
mode, the compiler standard and shuffling cannot be changed once the examination has started.

| Question mode | Who gets which questions |
|---|---|
| **Same questions for everyone** | Every student gets every question. |
| **Multiple sets** | Questions carry a **Set label**; each student is given one set. Questions without a label go to every set. |
| **One set per group** | Questions carry a **Group**; a student gets their group's questions and those for every group. |
| **Random draw from a pool** | Each student gets a random draw from the questions marked **Part of the random pool**, plus those outside the pool. **Questions drawn per student** sets how many; empty means all. |
| **Assigned individually** | You choose the questions for each student under **Assignment preview**. |

## 3. The examination page

The heading shows the name, the status (**Draft**, **Published**, **Running**, **Paused**, **Ended**
or **Cancelled**), the course, the duration and the numbers of questions and students. As instructor
you see every tab: **Setup**, **Questions**, **Roster**, **Staff**, **Policy**, **Monitor**,
**Incidents**, **Submissions**, **Similarity**, **Extensions and exceptions**, **Audit**.

On **Setup**:

- **Details** lists the settings. **Edit details** changes them, including **Semester**, **Maximum
  marks** and **Minimum client version**. After the start, changing the duration moves every
  student's deadline.
- **Access code** shows the code students type to join. Share it in the room, not in advance.
  **Regenerate** makes a new one, optionally with **Expires after (minutes)**; the old code stops
  working at once and students who have already joined are not affected.
- **Lifecycle** holds the buttons described in [section 8](#8-running-the-examination).

## 4. Questions and test cases

**Add a question.** On the **Questions** tab, press **Add question**. Fill in **Title**, **Marks**,
**Statement** (shown to students as plain text) and, as needed, **Input format**, **Output format**,
**Constraints** and **Starter code**. In any mode other than *Same questions for everyone*, the
section **Who receives this question** offers **Set label**, **Group** and **Part of the random
pool**. Under **Limits for this question (optional)** you may set **CPU time (ms)** and **Memory
(KB)**; empty means the examination policy applies. Use **Move up**, **Move down**, **Edit** and
**Delete** on a question's card.

**Add test cases.** In the question's card press **Add test case** and choose:

- **Kind**: **Sample: students see it and can run it**, or **Hidden: used for evaluation only**.
- **Output comparison**: **Ignore differences in whitespace**, or **Exact, character for
  character**; then **Standard input** and **Expected standard output**.
- Optionally **CPU time limit (ms)** (100 to 10000), **Memory limit (KB)** (8192 to 524288),
  **Weight** (0 to 100) and an **Explanation**. A sample's explanation is shown to students; a
  hidden case's is for staff only.

**Hidden test cases are never sent to the student application**: not their input, not their expected
output. The server leaves them out of the paper it sends, and when a student runs the tests only the
sample cases are run. An automated test fails if this filter is removed (see the [Testing
report](TESTING_REPORT.md)). Hidden cases are used after finalisation, when each submitted file is
compiled and run against every test case. Give every question at least one sample case, so students
can check their work.

**Check who gets what.** In **Assignment preview**, choose a student to see the questions they will
receive. Before the start it is a forecast; once the examination starts the assignment is fixed and
never recomputed. In *Assigned individually* mode, tick the questions in the order the student
should receive them and press **Save assignment**; this is possible only before the start.

**While the examination is running**, questions that have been issued to students can no longer be
changed or deleted. Correct a mistake by an announcement, not by editing.

## 5. Roster, groups and credentials

Open the **Roster** tab. Upload a CSV or XLSX file (at most 5 MB and 2000 students) with a header
row:

| Column | Required | Notes |
|---|---|---|
| `roll_number` | yes | Letters, digits and `/ _ . -`, at most 40 characters. Stored in upper case. Unique. |
| `name` | yes | At most 200 characters. |
| `email` | yes | Unique. If your installation restricts email domains, it must be in an approved domain. |
| `group` | no | A room or batch. Groups are created from this column. |
| `section`, `department`, `semester`, `registration_number` | no | |
| `extra_time_minutes` | no | Whole minutes, at most 600. An accommodation for this examination. |

Header names are matched without regard to case, and common variants are accepted, for example `Roll
No`, `Student Name`, `Email Address`, `Dept`, `Sem`, `Sec`, `Grp`. A small example:

```csv
roll_number,name,email,group,section,extra_time_minutes
CS001,Asha Rao,cs001@college.edu,A,1,
CS002,Bilal Khan,cs002@college.edu,A,1,
CS003,Chen Li,cs003@college.edu,B,2,30
CS004,Divya Nair,cs004@college.edu,B,2,
```

To import it:

1. Under **Import a roster**, choose the file in **Roster file**. It is checked first; nothing is
   saved yet.
2. The **Preview** shows **Rows**, **Valid**, **With errors**, **With warnings** and **Groups**, and
   one line per student with its **Result** and **Problems**.
3. If you see **The file is valid**, press **Import N students** (or **Discard**). If you see **The
   file cannot be imported**, correct the file and upload it again. Nothing is imported until
   **every** row is valid.

Typical problems: a missing or duplicate roll number or email, an invalid address, *Email is outside
the institution's approved domains*, *This email belongs to a staff account*, *This roll number is
already registered with a different email*. Importing creates student accounts for new addresses.
Uploading a corrected file again updates students already on the roster.

The **Students** table has the columns **Roll number**, **Name**, **Email**, **Group**, **Section**,
**Set**, **Extra time**, **Credential** and **Actions**. **Remove** works only for a student who has
not joined; their account is kept.

### Examination credentials

A student signs in to the desktop application either with their institution account (when
institutional sign-in is configured) or with their roll number or email **and an examination
credential** that you issue here.

Press **Issue missing credentials**; students who already have one keep it. The dialog **N
credentials issued** lists them: press **Download as CSV**, because **these credentials cannot be
shown again** (only a hash is stored). Give each student their own credential in person, keep the
file private and delete it after the examination.

The **Credential** column shows **Not issued**, **Issued** or **Used**. A credential is bound to the
first installation of the application that uses it. Presented from another device, it is refused and
a *Duplicate session attempt* incident is recorded. To let a student change device, press **New
credential** on their row: the earlier credential stops working and the binding is released.
Invigilators who may authorise recovery can do this for one student at a time; one who is limited to
a group, only for a student of that group. **Regenerate all credentials** invalidates every
credential, including those already handed out; use it only if the list has leaked.

## 6. Policy

Open the **Policy** tab. Press **Save policy** when done; **Discard changes** restores what is
saved. While the examination is running, changes apply from the next event and the next time each
student's application fetches the policy; avoid changing enforcement while students are writing.

### Enforcement

The **Preset** fills in the table of actions. Changing any row makes the policy **Custom**.

| Event category | Monitor | Standard | Strict |
|---|---|---|---|
| Exam focus lost | Record only | Warn and continue | Suspend for review |
| Application switch confirmed | Record only | Warn, then suspend | Finalise automatically |
| External paste blocked | Record only | Warn and continue | Warn, then suspend |
| Unusual code insertion | Record only | Record only | Record only |
| Remote access indicator | Record only | Suspend for review | Suspend for review |
| Virtualization indicator | Record only | Suspend for review | Suspend for review |
| Prohibited application indicator | Record only | Warn, then suspend | Suspend for review |
| Display configuration changed | Record only | Warn and continue | Suspend for review |
| Screen locked | Record only | Record only | Suspend for review |
| System sleep | Record only | Record only | Suspend for review |

| Action | Effect |
|---|---|
| **Record only** | The event is stored for review. No warning is issued. |
| **Warn and continue** | The student sees a warning and carries on. |
| **Warn, then suspend** | A warning each time; once the student already has **Warnings before suspension** warnings for that category (2 by default), the session is suspended for review. |
| **Suspend for review** | Editing, compiling and submitting are blocked until staff resume the session. The clock keeps running. |
| **Finalise automatically** | The session ends and the latest saved work is submitted. |

The server applies these rules **whatever the policy says**. You cannot switch them off:

- **Automatic finalisation happens only for a CONFIRMED condition.** If the detection is anything
  less than confirmed, the session is **suspended pending a human decision** instead. On platforms
  where the application cannot tell which program is in the foreground, a focus loss is never
  confirmed.
- **Suspend for review** with *low* confidence becomes a warning, and a *low* confidence event never
  triggers the suspension step of **Warn, then suspend**.
- **Unusual code insertion** is advisory: recorded for reviewers, never enforced. The form offers
  only **Record only** for it and says so, and the server rejects anything else. Network, heartbeat
  and clock events likewise never suspend or finalise anyone.

Every event is evidence for a person to review. No category is a finding of misconduct by itself.
Students can see what was recorded against their own session: the **Session records** button in
their application, during the examination and on the final screen, lists the incidents, and they can
record an objection there. You see it on the incident as *Contested by student*. The other fields
here are **Displays allowed**, **Focus loss confirmed after (ms)**, **Large insertion threshold
(characters)** and **Compile and run requests per minute**.

### The other sections

**Autosave and heartbeat** sets how often work is saved to the student's disk and sent to the
server, how often the application reports that it is alive, and after how long without a report a
student is shown as **Unstable** and then **Disconnected**. **Connectivity** is **Strict: editing
needs a live connection** or **Limited offline: keep working during the grace period**.

**Student application** holds six tick boxes:

- **Allow copy and paste inside the editor.** Text copied inside the examination editor may be
  pasted there. Pasting from other applications is blocked by the application in every case, and the
  attempt is reported.
- **Allow code completion**; **Allow marking single questions as submitted** (students can still
  change them until the final submission); and **Protect the examination window from screen
  capture**, where the operating system supports it.
- **Allow students to resume on the same device without approval**, after a crash or restart. A
  different device always needs staff approval.
- **Record the name of the application that took focus.** Only that one name is recorded, with the
  focus-loss event; the application does not send a list of the student's other programs.

**Prohibited application categories** is a comma-separated list, by default `remote_access,
screen_sharing, screen_capture`. The application looks for known programs of these kinds and reports
a match. It **detects**; it does not close anyone's programs.

**Compile and run limits** apply to every compile, run and evaluation; each field shows its default
and the maximum the server accepts. **Retention** sets **Keep submissions for (days)** and **Keep
monitoring and incident data for (days)**, counted from the end of the examination. The order is:
the value here, then the institution's setting, then the server default. After these periods the
data is deleted automatically by a daily job, which an administrator can also run by hand (**Run
retention now**); audit entries are never deleted.

**Pre-examination checks** lists what each student's application and the server check before entry.
**Mandatory** means the check blocks entry when it detects a problem. **Must be verified** means it
must also be positively confirmed; some platforms cannot confirm every check, and a mandatory check
that is not marked as verified blocks only on a detected problem. Checks **reported by** the student
application come from a machine the student controls: the server treats them as claims, not proof. A
check that could not be verified is recorded and shown as *Unable to verify* or *Unsupported*, never
as a pass.

## 7. Staff

Open the **Staff** tab. The instructor who created the examination and the instructors of its course
already have full control and are not listed. Press **Assign staff** and choose the **Duty**:

| Duty | What it allows | Account needs the role |
|---|---|---|
| **Invigilator** | Monitors students live, reviews incidents, sends messages and suspends. Recovery and finalising only if granted. | Invigilator or Instructor |
| **Teaching assistant** | Sees submissions and results, records marks and exports. No live monitoring, incidents or code in progress. | Teaching assistant or Instructor |
| **Co-instructor** | Full control of this examination, the same as its instructor. | Instructor or System administrator |

Type in **Find a staff account** and choose the person under **Staff member**. Only accounts with a
fitting role are listed; if someone is missing, a system administrator must create the account or
add the role. Then:

- **Limit to one group** (optional). A group-limited member sees and acts on that group's students
  only: the monitoring table, counters, alerts, incidents, assistance requests, credential re-issue,
  submissions and exports are narrowed, and their announcements reach only that group.
- For an invigilator, **May authorise recovery** (approve a student's return after a crash or
  disconnection, admit late students, re-issue one credential) and **May finalise a session** (end
  one student's examination with their latest saved work).

Press **Assign**. **Change** edits an assignment; **Remove** takes away access at once. Assign
invigilators before the start, and make sure at least one person in each room may authorise
recovery, otherwise a student whose laptop restarts has to wait for you.

## 8. Running the examination

The lifecycle steps are on the **Setup** tab under **Lifecycle**. Each asks for confirmation.

| Status | Buttons offered |
|---|---|
| Draft | **Publish**, **Cancel examination** |
| Published | **Start**, **Cancel examination** |
| Running | **Pause**, **End**, **Cancel examination** |
| Paused | **Resume**, **End**, **Cancel examination** |
| Ended, Cancelled | none |

1. **Publish.** Students on the roster can sign in, type the access code, run the pre-examination
   checks and wait in the waiting room. The clock does not start. Publishing needs at least one
   question.
2. **Start.** The clock starts for everyone, and students in the waiting room receive their
   questions. A student who arrives later starts when they enter, within the remaining time; after
   the late-entry cut-off they stay in the waiting room until staff **Admit** them.
3. **Pause** stops the clock for every student and blocks editing. **Resume** restarts it, and the
   paused time is added back to every deadline. Use it for a fire alarm or a server problem.
4. Each session is submitted automatically, with the latest work the server holds, when that
   student's own time runs out. Students with additional time keep working until their own deadline.
5. **End** ends the examination for everyone at once: every student still writing is submitted with
   their latest saved work, and students who never started are marked as expired. **End is offered
   only for a running or paused examination**, and it cannot be undone. You need not press it: the
   server ends a running examination by itself once its time is over and nobody is still writing.
6. **Cancel examination** abandons it: every open session is cancelled **without a submission**. A
   reason of at least 3 characters is required and is recorded on every session. This is also how
   you withdraw a draft or published examination that will not take place. It cannot be undone.

The server decides deadlines, accepts or refuses submissions and finalises sessions; the student
application only displays what the server tells it. Work on the **Monitor** and **Incidents** tabs
during the examination is described in the [Invigilator guide](INVIGILATOR_GUIDE.md), and everything
there applies to you as well.

## 9. Additional time and preflight waivers

**Additional time.** On the **Extensions and exceptions** tab, under **Grant additional time**,
choose the student, enter **Additional minutes** (1 to 600) and a **Reason** of at least 3
characters, and press **Grant additional time**. The minutes are added on top of the duration and of
any `extra_time_minutes` from the roster. Several grants add up. If the student has already started,
their deadline moves at once and their application shows the new time.

**Preflight waivers.** A waiver lets **one** student pass **one** pre-examination check that their
device cannot satisfy. It never relaxes the policy for anyone else. Under **Grant a waiver**, choose
the student and the **Check to waive**, give a **Reason**, press **Grant waiver**, then ask the
student to run the checks again. Only checks performed by the student application can be waived;
checks the server performs cannot.

A waiver removes a safeguard for that student. Grant one only for a documented reason, such as an
approved accessibility need or a device the institution has inspected, and consider seating that
student where an invigilator can see the screen. Both grants are recorded in the audit log.

## 10. Submissions, marks and exports

Open the **Submissions** tab. **Responses** has one row for each submitted file, with the columns
**Timestamp**, **Name**, **Roll number**, **Email**, **Group**, **Question**, **Compilation**,
**Submission**, **Marks** and **Actions**. Click a heading to sort; filter with **Search**,
**Group**, **Question**, **Compilation result** and **Submission status**.

The **Submission** column says how the work was finalised: **Submitted by student**,
**Auto-submitted at deadline**, **Finalised by policy**, **Finalised by staff** or **Recovery
submission**. A **Not verified** badge marks a file whose checksum could not be confirmed when it
was saved (saved offline or recovered). A finalised submission is never edited; a later authorised
one replaces it and both are kept. Tick **Include superseded submissions** to see the earlier ones,
marked **Superseded**.

After finalisation the server compiles each file and runs it against every test case, sample and
hidden. The result appears as, for example, *7/8 tests*. This needs an execution worker that the
server accepts: one with a passed self-test and, in production, the isolating sandbox. If none is
connected, the evaluation waits. Treat it as an aid to marking, not as the mark.

**Marks.** Press **View code and mark** on a row; opening a file is recorded in the audit log. The
dialog shows the source, the file details, the **Automatic evaluation** and **Marks and notes**.
Enter **Marks awarded** and, if you wish, **Evaluator notes**, and press **Save marks**. The server
rejects more marks than the question carries; leaving the marks empty clears them. Teaching
assistants assigned to the examination can do the same.

**Exports.** Under **Exports**: **All submissions (ZIP)**, the ZIP of the group chosen in the
filters, **Summary (CSV)**, **Summary (XLSX)** and **Incident report (CSV)**. Each row also offers
**Download source** and **Student ZIP**. Every download is recorded in the audit log. The ZIP is
laid out as `<Course>_<Examination>/Group_<group>/<roll number>/Q1.c …`, with a `submission.json`
beside each student's files and a manifest and summary at the top. Submissions contain personal
data. Store exports where your institution keeps examination scripts. Do not put them in a public
repository or behind a public link.

## 11. Similarity analysis

Open the **Similarity** tab. Under **Run an analysis**, choose the **Question**, set **Report pairs
scoring at least (%)** (10 to 100; 50 to begin with) and press **Run analysis**.

The analysis compares the current submissions for that question. It ignores comments, layout,
identifier names, literal values, the starter code, and fragments that appear in most submissions.
**Reports** keeps every run. **Candidate pairs** lists the pairs with their **Score**, a
**Reliability** note and the number of **Matching regions**. **Compare side by side** opens both
files, an audited view of each. The table **Corresponding regions** pairs each block of lines in the
first program with the block it corresponds to in the second, and the same lines are marked in both
listings. A region shows where to read; it does not show that anything was copied.

**Similarity results are advisory and are never a verdict.** A high score means two programs share
structure; short tasks, common idioms and a shared starter produce similar programs honestly. A pair
marked *Unreliable: a program is very short* should not be relied on at all, and a low score proves
nothing either. The system derives no penalty, mark or incident from a score. Read both programs,
consider the question, and follow your institution's procedure before drawing any conclusion.

## 12. Reopening and recovery after finalisation

Both actions are on the student's record (**Monitor** tab, click the roll number). Both need
instructor rights and a reason, and both are audited.

**Reinstate** reopens a submitted or finalised session so the student can continue. It works only
while the examination is running or paused and the student has time left; otherwise you are told *No
examination time remains. Grant an extension first.* The earlier submission is kept and the next one
supersedes it. Use it when a session was finalised by mistake.

**Recovery submission** is for work that reached the server but is not in the final submission. Code
that arrives while a session is suspended, awaiting recovery or already ended is stored but
**quarantined**: kept apart and not used automatically.

Press **Recovery submission**, then **Load stored revisions** (this reads the student's code and is
audited). For each question choose **Keep the file from the current submission** or one of the
stored revisions; **Show code** displays a revision. Give a **Reason** and press **Create recovery
submission**.

A new submission is created with a new receipt; the original is kept and marked superseded. Whether
to accept late work is an academic decision, and it is yours.

## 13. Audit trail

The **Audit** tab lists every staff action on this examination, newest first, each with the name of
the person who did it: lifecycle, policy and roster changes, code and submission views, exports,
incident reviews and actions on students' sessions. Entries cannot be edited or removed.

## 14. When something goes wrong

| What you see | What to do |
|---|---|
| A student cannot join: *This examination is not open for entry* | The examination is still a draft, or has ended. |
| A student is told their access code has expired | **Setup → Access code → Regenerate**, and announce the new code in the room. |
| A student is told the credential *has already been used on another device* | **Roster → New credential** for that student, after checking who they are. |
| A student is told their application version is too old | They need the current installer; or lower **Minimum client version** under **Edit details**, if that is acceptable. |
| A student is told to wait before signing in again | Their own account exceeded 10 attempts in a minute; wait a minute. A class signing in from one network address is not blocked: that limit is separate and much higher (600 a minute by default). |
| A student fails a check their device cannot satisfy | Decide whether a waiver is justified ([section 9](#9-additional-time-and-preflight-waivers)). |
| Saving the policy fails with *The policy is not valid* | Read the problems the server lists and correct them. The form checks most values before sending, so this is rare. |
| Students report that compile and run are unavailable, or **Submissions** shows no test results | No execution worker that the server accepts is connected. Students' code is saved and they can submit; evaluation waits. Tell a system administrator; consider **Pause** if compiling is essential to the paper. |
| A session was finalised automatically and the student disputes it | Open the incident, read the events and their confidence, then decide: **Reinstate** if time remains, a recovery submission, or no change. Record your review. |

More cases are in [Troubleshooting](TROUBLESHOOTING.md). What the system does not do, and what has
not been verified, is in [Known limitations](KNOWN_LIMITATIONS.md).
