# Security Model

How SecureC Exam is meant to protect an examination, what it relies on, and where
its protection stops. Read it with:

- `docs/THREAT_MODEL.md`: the threats considered and the response to each.
- `docs/SECURITY_CAPABILITY_MATRIX.md`: per platform, what is prevented, what is
  only detected, what is unsupported, and what evidence exists.
- `docs/KNOWN_LIMITATIONS.md`: what is not done, not verified, or not possible.

## Contents

1. [Position](#1-position)
2. [Trust boundaries](#2-trust-boundaries)
3. [Identity and access](#3-identity-and-access)
4. [The session state machine](#4-the-session-state-machine)
5. [Time and deadlines](#5-time-and-deadlines)
6. [Work, autosave and submission](#6-work-autosave-and-submission)
7. [The student client](#7-the-student-client)
8. [Events, policy and enforcement](#8-events-policy-and-enforcement)
9. [Running student programs](#9-running-student-programs)
10. [Evidence and audit](#10-evidence-and-audit)
11. [Privacy by design](#11-privacy-by-design)
12. [Deployment security](#12-deployment-security)
13. [What this model does not cover](#13-what-this-model-does-not-cover)

## 1. Position

SecureC Exam supports a **supervised** examination on **student-owned laptops**.
It is not a remote-proctoring product and does not try to be one. The security of
an examination comes from three things together:

1. **Invigilators in the room.** Software on a laptop the student controls cannot
   see a phone, a neighbour, or a second device.
2. **The server**, which the student does not control and which makes every
   decision that matters.
3. **The client application**, which makes the common ways of bringing outside
   material into the editor inconvenient and visible, and reports what it sees.

The client raises the cost of casual misconduct and gives invigilators
information. It is not a guarantee. A student-owned laptop is an endpoint the
institution does not administer; the application runs without administrator
rights, installs no drivers or services, and leaves the operating system as it
found it. Those are requirements, and they bound what the client can enforce.

Every statement of the form "the system prevents X" in this project is meant
literally and is listed with its evidence in the capability matrix. Where the
system only notices something, the documents say "detects".

## 2. Trust boundaries

| Component | Trusted? | Consequence |
| --- | --- | --- |
| API server and database | Trusted | Holds all authoritative state: identity, eligibility, session state, deadlines, questions, hidden tests, submissions, policy decisions |
| Execution worker | Trusted to report results; **its sandbox is the boundary for untrusted code** | Runs student programs. Never on the API server. Never on a student laptop |
| Staff browser | Authenticated user on an unmanaged device | Every request is authorised on the server by role, examination and group |
| Student client | **Untrusted** | Treated as possibly modified. Anything it says is a claim. Nothing it says can grant access, extend time or finalise work |
| Student programs | **Hostile** | Assumed to try to read files, use the network, exhaust resources and escape |

What "the client is untrusted" means concretely:

- The client never receives hidden test inputs or expected outputs, other
  students' data, or questions before the examination has started for that
  student. It cannot be tricked into revealing what it was never sent.
- The client's clock is never consulted for a deadline.
- Preflight results and security events from the client are **evidence**. A
  modified client can lie about them. The server cannot detect a well-made lie,
  and the design does not pretend otherwise: this is the main reason automatic
  penalties are restricted (section 8) and the reason invigilators are required.

## 3. Identity and access

**Sign-in.** Three routes, all ending in the same tokens:

- Institutional single sign-on (OpenID Connect, authorisation code with PKCE).
  The server is the confidential client; the desktop application uses a loopback
  redirect and receives a one-time hand-off code bound to its own PKCE verifier.
- Email and password for staff. Passwords are stored as Argon2id hashes.
- A one-time **examination credential** issued by the instructor for a student
  on a specific roster. It is bound to the first device that uses it; a second
  device is refused and the attempt is recorded, until staff issue a new one.

**Tokens.** Access tokens are signed, last 15 minutes and carry only the user's
identity. Roles are read from the database on every request, so removing a role
takes effect at once. Refresh tokens are opaque, stored only as hashes, rotated on
every use, and grouped in families: presenting an already-used token revokes the
whole family.

**Roster.** Signing in is not enough. A student can join an examination only if
they are on its roster, the examination is published or running, the access code
is correct and current, and the client version is acceptable.

**Authorisation.** Five roles: system administrator, instructor, invigilator,
teaching assistant, student. Staff access is per examination, through the course
or an explicit assignment, and an invigilator or assistant can be limited to one
group, in which case lists, live updates, counters and actions are all narrowed
to that group. A student can reach only their own session. Requests for another
user's object are answered "not found".

**Abuse limits.** Sign-in is rate limited per address and per identifier;
unknown accounts cost the same time as wrong passwords. Request bodies are size
limited. Compilation is rate limited per student with one job in flight.

## 4. The session state machine

One row represents one student's sitting of one examination. Its state changes
only through a table of permitted transitions, under a row lock, and every change
is recorded with actor and reason.

```
REGISTERED → AUTHENTICATED → PREFLIGHT_PENDING ⇄ PREFLIGHT_FAILED
                                   ↓
                              WAITING_ROOM
                                   ↓  (the examination starts)
                              EXAM_ACTIVE ⇄ TEMPORARILY_DISCONNECTED
                               ↓   ↓   ↓  ⇄ EXAM_SUSPENDED      (staff resume)
                               ↓   ↓   ↓  ⇄ RECOVERY_PENDING    (staff approve)
              SUBMISSION_PENDING   ↓   AUTO_FINALIZED
                       ↓           ↓
                   SUBMITTED   AUTO_SUBMITTED        EXAM_EXPIRED   EXAM_CANCELLED
```

Properties that follow:

- There is exactly one session per student per examination (a database
  constraint), and at most one live copy of the application attached to it.
- A student cannot leave `EXAM_SUSPENDED` or `RECOVERY_PENDING` by themselves.
  Only staff with the right capability can resume or approve recovery.
- Terminal states cannot be left. A finalised session accepts no further work
  into its submission.
- After a crash, a restart or an emergency exit the session goes to
  `RECOVERY_PENDING`; re-entry needs an invigilator's approval and does not
  restore lost time by itself.

## 5. Time and deadlines

The deadline of each session is computed and stored by the server when the
session starts: start time plus duration, plus that student's extensions, plus
any time the whole examination was paused. The client displays a countdown
derived from server time and a monotonic timer; changing the laptop clock changes
nothing.

A background sweep on the server finalises every session whose deadline has
passed, whether or not its client is connected. A manual submission that arrives
within a short grace period of the deadline is accepted; later than that, the
server finalises what it already holds and ignores the late sources.

## 6. Work, autosave and submission

- The editor saves continuously: to the server while connected, and always to an
  encrypted file on the laptop (operating-system keystore encryption where
  available; the application says so when it is not).
- Each saved revision carries a sequence number and a SHA-256 checksum. The
  server verifies the checksum and refuses duplicates and gaps; it stores every
  accepted revision, so the history of a file can be inspected.
- Work produced while offline is uploaded on reconnection and marked as offline
  work. In strict connectivity mode editing pauses while disconnected.
- **Final submission is idempotent.** It runs in one transaction under the
  session lock; repeating it, racing it against the deadline, or racing two
  copies returns the same receipt. The database allows one current submission
  per session.
- A submission is never edited. Revisions that arrive after finalisation are
  kept but quarantined; a member of staff may create a **technical recovery**
  submission from them, which supersedes the original while both remain on
  record with the reason.
- The student receives a receipt with a code and per-file checksums, and the
  client says "confirmed" only after the server has confirmed.

## 7. The student client

The client is an Electron application. Its hardening protects the *examination
content and the student* against the web content it renders, and limits what the
editor can be fed from outside.

**Application hardening.** The page runs sandboxed with context isolation and no
Node.js access; it talks to the main process through a small set of validated
messages. The page is served from a private scheme with a Content Security
Policy; requests to anything other than the examination server are cancelled;
navigation, new windows, external protocols and permission prompts are refused.
Packaged builds disable developer tools and the Electron features that would let
the binary be repurposed.

**Examination mode.** While the examination is active the window is full-screen
and always on top, with capture exclusion where the platform supports it. This
is deliberately *not* an operating-system lock: Alt+Tab, the Windows key and
Ctrl+Alt+Del keep working on Windows, and the mode is released unconditionally on
submission, emergency exit, crash or quit. The operating system is never left
inaccessible.

**Paste protection.** Paste, drop and middle-click insertion into the editor and
the input box are intercepted before the editor sees them. Text copied inside the
editor can be pasted back through an in-memory clipboard, recognised by a private
marker. The system clipboard's *content is never read*; when an outside paste is
blocked, only its length is reported.

**Focus.** Losing focus locks editing and is reported. The client then samples
which kind of thing is in front and classifies the loss. Only a clear switch to
another application is reported as confirmed; notifications, system dialogs,
assistive tools and unidentifiable cases are reported at lower confidence.

**Environment checks.** Before entry the client reports whether it appears to be
in a virtual machine or a remote session, whether listed remote-access or
screen-sharing tools are running, how many displays are attached, and whether it
can enforce the modes above. A check that cannot be determined is reported as
"unable to verify", never as a pass. The instructor decides which checks are
mandatory; staff can waive one check for one student, with a recorded reason.

**What it never does.** No keystroke logging outside its own editor, no
screenshots, no camera or microphone, no reading of files, browser history or
clipboard history, no list of the student's applications sent to the server, no
terminating other programs, no persistent change to the system, and nothing left
running after the examination.

## 8. Events, policy and enforcement

Security-relevant observations become **events**. Related events are grouped into
**incidents** that a person reviews. Each examination has a **policy** that maps
event categories to one of five responses:

| Action | Effect |
| --- | --- |
| `MONITOR_ONLY` | Recorded and shown to staff |
| `WARN_CONTINUE` | The student is warned and continues |
| `WARN_SUSPEND` | Warned; on repetition beyond the configured count, suspended |
| `SUSPEND_PENDING_REVIEW` | Editing stops until staff resume the session |
| `AUTO_FINALIZE` | The session is finalised with the work held by the server |

Three presets are provided (`MONITOR`, `STANDARD`, `STRICT`) and each category can
be adjusted.

Two rules are built into the decision function and cannot be configured away:

1. **Automatic finalisation requires a `CONFIRMED` condition.** If the policy asks
   for `AUTO_FINALIZE` and the evidence is anything less than confirmed, the
   action is downgraded to `SUSPEND_PENDING_REVIEW`. An irreversible penalty is
   never applied on an ambiguous signal.
2. **Advisory categories never enforce.** Unusual insertions, missed heartbeats,
   network loss, clock skew, offline synchronisation and crashes are information
   for reviewers and cannot suspend or finalise a session, whatever the policy
   says.

Suspension is reversible by staff and costs the student time only if staff
decide so. Students can contest an incident; reviews and contests are appended
to the incident and never overwrite it.

Similarity analysis after the examination is **advisory**. It reports token-level
overlap between submissions with the matching regions. It does not, and cannot,
establish misconduct.

## 9. Running student programs

Student code is compiled and run only by execution workers, on a host separate
from the API server.

- Workers have no inbound interface. They pull jobs from a private API with a
  dedicated token, and that API is served on a separate listener that is not
  exposed publicly.
- The compiler is invoked with a fixed argument list. Nothing from the student
  reaches a shell or a command line.
- Each run happens in an `isolate` sandbox: its own user, mount, process and
  network namespaces, no network interface, a private writable directory that is
  destroyed afterwards, and cgroup limits on memory and process count, with CPU,
  wall-clock, output-size and file-size limits.
- A container is not treated as a sufficient boundary. The intended deployment
  puts the worker in its own virtual machine, with the sandbox inside it.
- At start-up the worker runs a self-test that tries to break out (network,
  host files, fork bomb, memory, time, output). In production it refuses all
  jobs if any probe fails. The server, for its part, never gives jobs to a
  worker that reported a failed self-test, and in production gives them only to
  a worker that reported the `isolate` sandbox and a passed self-test. A worker
  without a passed self-test also does not count as "available", so students
  are told the compiler is unavailable instead of waiting.

**Verification status.** The `isolate` runner and its self-test have never been
executed, because no Linux host was available during development. Everything
else in this section was exercised only with a development runner that has **no
isolation**. Treat the sandbox as unverified until it has passed its self-test on
the real worker host. See the capability matrix.

## 10. Evidence and audit

- Session state changes, security events, incident reviews and administrative
  actions are recorded with time, actor and reason.
- Audit entries cannot be updated or deleted through the application; events and
  reviews cannot be updated. On PostgreSQL the migration adds triggers that
  enforce this for any client using the application's database role. (The
  triggers have not been executed; see the testing report.)
- Viewing a student's live code, exporting submissions and issuing credentials
  are themselves audited.
- Exports contain checksums so that a file can later be matched to its receipt.

## 11. Privacy by design

The system records what is needed to run and review an examination and no more:

- Event payloads are structured and minimal: a category, a time, a confidence,
  and a few fields such as the *length* of a blocked paste or the *label* of a
  listed application that was running. Never window titles, never clipboard
  content, never a process inventory.
- Monitoring exists only between entering and leaving the examination.
- Monitoring data and submission data have separate retention periods, applied
  by a server job that records each purge in the audit log.
- Access to incident data is limited to staff of that examination and group.

`docs/PRIVACY_POLICY_TEMPLATE.md` lists the data collected, for the institution
to adapt.

## 12. Deployment security

- Production configuration is checked at start-up, and the server refuses to
  start when it is unsafe: a default or short signing secret or worker token, a
  database that is not PostgreSQL, demonstration mode on, a public address or
  allowed origin that is not HTTPS, a wildcard origin, no Redis, the worker API
  mounted on the public application, or automatic schema creation. The same
  list is available from `python -m app.cli check-config`.
- The execution worker checks its own configuration the same way and refuses
  the development runner in production. Independently, a production server gives
  jobs only to a worker that has reported the `isolate` sandbox and a passed
  self-test, so a worker started with the wrong settings receives no student
  code.
- Demonstration accounts exist only in demonstration mode and cannot sign in
  otherwise.
- The database, Redis and the worker API are never exposed publicly; only the
  reverse proxy is. No public-facing service has access to the container
  runtime's control socket.
- TLS terminates at the reverse proxy. The desktop client accepts only an
  `https://` server address. Plain HTTP is accepted only for a loopback
  address, in an unpackaged development build with an explicit switch, or when
  the institution's provisioning file sets `allowInsecureHttp`. The last exists
  for an isolated LAN without certificates and gives up transport
  confidentiality and server authentication; prefer TLS with an internal
  certificate authority.

The deployment files that implement this were written but not run. See
`docs/DEPLOYMENT.md`.

## 13. What this model does not cover

Stated plainly, so that nobody relies on protection that is not there:

- **A second device or a person.** A phone, a tablet, a smartwatch, notes, a
  neighbour. This is the invigilators' job.
- **Typing in memorised or transcribed code.** Indistinguishable from honest
  work, apart from the advisory insertion and similarity signals.
- **A deliberately modified client.** It can suppress its own reports. It cannot
  obtain hidden tests, other students' data, extra time, or a second submission.
- **A compromised laptop** (malware, a hardware capture device, a kernel-level
  tool). Out of reach for an application without administrator rights.
- **Operating-system shortcuts and the task switcher.** Switching away is
  detected, not prevented, on every platform except, by design and unverified,
  macOS kiosk mode.
- **Screen capture** on Linux, and on macOS for some capture methods.
- **Collusion between staff and students**, beyond the audit trail.

The appropriate response to these limits is procedural: room layout,
invigilation, question design, and treating software signals as prompts for
human judgement rather than as verdicts.
