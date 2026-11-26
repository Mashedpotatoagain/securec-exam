# Architecture

## Components

```mermaid
flowchart LR
  subgraph Student laptop [Student laptop: untrusted]
    R[Renderer: React + Monaco<br/>sandboxed, no Node]
    P[Preload bridge<br/>minimal IPC]
    M[Electron main<br/>kiosk, platform probes, encrypted recovery store]
    R <--> P <--> M
  end

  subgraph Staff browser
    A[Admin web portal<br/>React + Tailwind]
  end

  subgraph Server zone [Institution server: trusted]
    N[Reverse proxy<br/>TLS, rate limits]
    B[Backend API<br/>FastAPI]
    S[Scheduler<br/>deadlines, heartbeats, job reaper]
    I[Internal API<br/>worker claim and result]
    DB[(PostgreSQL)]
    RD[(Redis)]
    N --> B
    B --> DB
    B --> RD
    S --> DB
    I --> DB
  end

  subgraph Worker zone [Execution VM: isolated, holds no secrets]
    W[Execution worker]
    X[isolate sandbox<br/>gcc + student binary]
    W --> X
  end

  R -- HTTPS + WebSocket --> N
  A -- HTTPS + WebSocket --> N
  W -- HTTPS, worker token --> I
```

## Trust boundaries

| Boundary | Trusted side | Untrusted side | What crosses it |
| --- | --- | --- | --- |
| TB1 | Backend | Student desktop client | Authenticated requests; every one is authorised on the server |
| TB2 | Electron main process | Renderer | Validated IPC calls through the preload bridge |
| TB3 | Backend | Staff browser | Authenticated requests with role and examination scope |
| TB4 | Worker process | Student source and binary | Files in a sandbox box; results read from a metadata file |
| TB5 | Backend internal API | Worker virtual machine | Job claims and results under a worker token |

The student laptop is entirely on the untrusted side of TB1. Nothing the client
says changes a deadline, an assignment, or a finalised submission.

## Modules

The fourteen modules of the specification map to code as follows.

| Module | Location |
| --- | --- |
| Student Desktop IDE | `apps/student-desktop/src` |
| Examination Management Service | `services/backend/app/services/exams.py`, `questions.py`, `roster.py` |
| Authentication and Authorization Service | `services/backend/app/security`, `services/auth.py`, `services/oidc.py` |
| Examination Session Controller | `services/backend/app/services/state_machine.py`, `sessions.py` |
| Platform Capability and Security Monitor | `apps/student-desktop/platform`, `apps/student-desktop/security` |
| Code Compilation and Execution Service | `services/backend/app/services/jobs.py`, `services/execution-worker` |
| Autosave and Recovery Service | `apps/student-desktop/recovery`, `services/backend/app/services/revisions.py` |
| Real-Time Monitoring Service | `services/backend/app/services/realtime.py`, `monitoring.py` |
| Incident Management Service | `services/backend/app/services/incidents.py`, `policy.py` |
| Submission Management Service | `services/backend/app/services/submissions.py` |
| Instructor and Invigilator Dashboard | `apps/admin-web` |
| Reporting and Export Service | `services/backend/app/services/exports.py`, `similarity.py` |
| Audit Logging Service | `services/backend/app/services/audit.py` |
| Deployment and Administration Utilities | `infrastructure`, `scripts` |

## Session state machine

The server owns the state. The transition table in
`services/backend/app/services/state_machine.py` is the single source of truth;
this table mirrors it.

| From | To | Who may trigger |
| --- | --- | --- |
| (none) | REGISTERED | system, when a rostered student first joins |
| REGISTERED | AUTHENTICATED | student, by presenting the access code |
| AUTHENTICATED | PREFLIGHT_PENDING | student |
| PREFLIGHT_PENDING | PREFLIGHT_FAILED | system, on a failed mandatory check |
| PREFLIGHT_FAILED | PREFLIGHT_PENDING | student re-running checks, or staff granting an exception |
| PREFLIGHT_PENDING | WAITING_ROOM | student, after passing checks and acknowledging the policy |
| WAITING_ROOM | EXAM_ACTIVE | system, when the examination is running |
| EXAM_ACTIVE | TEMPORARILY_DISCONNECTED | system, on missed heartbeats |
| TEMPORARILY_DISCONNECTED | EXAM_ACTIVE | system, when the same client instance returns |
| TEMPORARILY_DISCONNECTED | RECOVERY_PENDING | system, when a different client instance returns or the grace period is exceeded |
| EXAM_ACTIVE | EXAM_SUSPENDED | system through policy, or staff |
| TEMPORARILY_DISCONNECTED | EXAM_SUSPENDED | staff |
| EXAM_SUSPENDED | EXAM_ACTIVE | staff |
| EXAM_ACTIVE | RECOVERY_PENDING | student (emergency exit, restart on another instance) |
| EXAM_SUSPENDED | RECOVERY_PENDING | student (emergency exit) |
| RECOVERY_PENDING | EXAM_ACTIVE | staff, or system when the policy allows self-resume on the same instance |
| EXAM_ACTIVE | SUBMISSION_PENDING | student |
| SUBMISSION_PENDING | SUBMITTED | system, in the same transaction |
| EXAM_ACTIVE, TEMPORARILY_DISCONNECTED, EXAM_SUSPENDED, RECOVERY_PENDING | AUTO_SUBMITTED | system, at the deadline |
| EXAM_ACTIVE, TEMPORARILY_DISCONNECTED, EXAM_SUSPENDED, RECOVERY_PENDING | AUTO_FINALIZED | system through policy on a confirmed violation, or authorised staff |
| AUTHENTICATED, PREFLIGHT_PENDING, PREFLIGHT_FAILED, WAITING_ROOM | EXAM_EXPIRED | system, when the examination ends |
| any non-terminal state | EXAM_CANCELLED | staff cancelling the examination |
| SUBMITTED, AUTO_SUBMITTED, AUTO_FINALIZED | EXAM_ACTIVE | instructor or administrator only (reinstatement), while time remains; the earlier submission is kept |

Terminal states are SUBMITTED, AUTO_SUBMITTED, AUTO_FINALIZED, EXAM_EXPIRED and
EXAM_CANCELLED. A student can never leave a terminal or suspended state unaided.

### Clock

`deadline_at` for a session is

```
examination actual start + duration + total paused time
  + extensions granted to that student
```

It is stored on the session and recomputed when an extension is granted or the
examination is paused and resumed. The client receives `server_time` and
`deadline_at` on every heartbeat and renders a countdown from the offset between
its monotonic clock and the server's. Changing the local clock or restarting the
application has no effect on the deadline.

## Request flows

### Autosave

1. The editor changes; the renderer debounces for the local interval (2 s) and
   asks the main process to write an encrypted recovery record.
2. While unsynchronised revisions exist, the renderer posts them every sync
   interval (5 s). Each revision carries a per-question number and a SHA-256.
3. The server verifies the checksum, stores the revision if it is new, and
   acknowledges. Re-sending the same revision number is harmless.
4. The header shows "Saved" only after the acknowledgement.

### Compile and run

1. The renderer posts the source. The server stores it as a revision first.
2. The server checks the session state and the per-student rate limit, refuses if
   the queue is beyond its backpressure threshold, then inserts a job row.
3. A worker claims the job through the internal API, compiles and runs in the
   sandbox, and posts the result.
4. The server evaluates test cases (expected output never leaves the server),
   stores results and pushes a notification over the student's WebSocket. The
   client also polls as a fallback.

### Security event

1. A detector in the client raises an event with a category, a detection source
   and a confidence.
2. The client flushes the latest code revision, then posts the event with a
   client-generated identifier so retries are idempotent.
3. The policy engine maps category and confidence to an enforcement action,
   records the event, opens or updates an incident, and applies the action
   through the state machine.
4. The dashboard receives the change over the monitoring WebSocket.

### Final submission

1. The client posts an idempotency key and its final sources.
2. In one transaction the server locks the session row, re-checks the state and
   the deadline, stores any newer revisions, writes the submission and its files,
   and moves the session to SUBMITTED.
3. The receipt is returned from the committed data. A retry with the same key
   returns the same receipt. If the deadline sweeper won the lock first, the
   client receives the automatic submission's receipt instead.

## Real-time channels

| Channel | Audience | Content |
| --- | --- | --- |
| `/api/v1/ws/session/{session_id}` | The student who owns the session | Session state, examination state, deadline changes, announcements, job completion |
| `/api/v1/ws/monitor/{exam_id}` | Staff assigned to the examination | Initial snapshot, then coalesced deltas of changed sessions, incidents, assistance requests and counters |

Both authenticate with a first message carrying an access token, so tokens never
appear in URLs. Deltas are coalesced on a one-second tick so that 200 heartbeats
every five seconds do not become 200 messages to every invigilator.

## Background work

A scheduler loop runs inside the backend process when `SECUREC_RUN_SCHEDULER=1`
(enable it in exactly one process in production):

| Task | Interval | Effect |
| --- | --- | --- |
| Deadline sweeper | 1 s | Auto-submits sessions whose deadline has passed |
| Heartbeat monitor | 2 s | Marks connection warning or disconnected, records events, moves sessions to TEMPORARILY_DISCONNECTED |
| Job reaper | 5 s | Fails or re-queues jobs whose worker went silent |
| Examination closer | 5 s | Ends examinations past their end time and expires sessions that never started |
| Retention | daily | Deletes data past the configured retention periods |

Every task is safe to run twice: each acts inside a transaction that re-checks
state under a row lock.

## Load shedding

Under load the order of protection is: submission, revision saving, heartbeats,
monitoring, compile and run. Compile requests are refused with a retry hint once
the queue passes its threshold; saving and submitting use no queue and no worker.
