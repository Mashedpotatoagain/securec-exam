# Architectural Decisions

Each entry records a decision, the reason, and what was given up.

## ADR-001: Server-authoritative design with an untrusted client

The desktop application runs on a laptop the student owns and administers. Any
check performed there can be bypassed by a determined owner. Therefore
authorisation, the examination clock, deadlines, question assignment, state
transitions and finalisation are decided on the server. Client-reported security
events are treated as evidence with a stated confidence, never as proof.

Cost: some controls can only detect, not prevent. This is documented rather than
hidden.

## ADR-002: Synchronous SQLAlchemy with a thread pool

REST handlers are plain functions using synchronous SQLAlchemy sessions (psycopg 3
on PostgreSQL). WebSocket handlers are asynchronous and hand database work to the
thread pool.

Reason: the workload is small (200 clients produce roughly 80 requests per second)
and synchronous sessions make transaction boundaries and row locking easy to read
and test. Asynchronous ORM usage adds failure modes (implicit lazy loads) for no
measurable gain at this scale.

## ADR-003: PostgreSQL is the queue for compile jobs

Jobs are rows in `compilation_jobs`. Workers claim with
`SELECT ... FOR UPDATE SKIP LOCKED`, ordered by priority then age.

Reason: job state must be in the database anyway for audit and recovery. A second
queue would need reconciliation after a crash. At a few hundred jobs per burst a
table queue is well within PostgreSQL's capacity.

Cost: claim latency is bounded by the poll interval (200 ms) rather than being
push-driven.

## ADR-004: Workers pull jobs over an internal HTTP API

The execution worker holds exactly one credential: a worker token accepted only by
`/internal/v1/worker/*`, which is served on a separate listener that the reverse
proxy does not publish. The worker has no database or Redis access.

Reason: if a sandbox escape happens, the attacker gains a host that can claim
compile jobs and post results, and nothing else. Giving workers a Redis or
database connection would widen that.

## ADR-005: `isolate` on a dedicated virtual machine for untrusted code

Each compile and each run executes inside `isolate` (IOI, cgroup v2 mode): new
PID, mount, IPC and network namespaces, a dedicated unprivileged UID, cgroup
memory and process limits, CPU and wall-clock limits, and a file-size limit.
Compilation is sandboxed exactly like execution because the compiler processes
attacker-controlled input.

The worker must run on its own virtual machine or host, separate from the API and
database. The virtual machine is the second boundary; a container is not treated
as one.

Alternatives assessed:

| Option | Assessment |
| --- | --- |
| Plain Docker container per job | Shared kernel, large attack surface; rejected as a sole boundary |
| gVisor (`runsc`) per job | Strong syscall interception; start-up cost of roughly 100 to 200 ms per job and no built-in judging metadata; a valid replacement for `isolate` behind the same `Sandbox` interface |
| Firecracker microVM per job | Strongest isolation; needs KVM and a snapshot pool to meet latency targets; recommended if the institution has the operational capacity |
| Judge0 | Uses `isolate` too; three sandbox-escape CVEs in 2024 (CVE-2024-28185, CVE-2024-28189, CVE-2024-29021) arose in its wrapper, not in `isolate`. A smaller purpose-built wrapper was preferred |
| nsjail | Comparable isolation; lacks the per-run metadata file that makes outcome classification unambiguous |

Status: implemented but not executed on the development machine, which has no
Linux kernel. The worker runs a self-test at start-up and refuses jobs in
production if any probe fails.

## ADR-006: A development-only runner without isolation

`DevUnsafeRunner` executes the compiler and the program as ordinary subprocesses
so the pipeline can be exercised on a developer machine. It starts only when
`SECUREC_ENV` is `development` or `test` and `SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1`.
Production settings validation rejects that flag.

## ADR-007: Redis is optional in development, required for multiple API processes

Redis provides publish/subscribe for WebSocket fan-out and shared rate-limit
counters. A single-process in-memory implementation of the same interfaces is used
in development and tests. Redis paths are tested with `fakeredis`.

## ADR-008: Bearer tokens rather than cookies

The API authenticates with `Authorization: Bearer`. Access tokens live 15 minutes;
refresh tokens are opaque, stored hashed, rotated on use, and a reused token
revokes its whole family.

Reason: one mechanism serves the Electron client and the web portal, and
cross-site request forgery does not apply to header-borne credentials.

Cost: the web portal keeps the refresh token in `sessionStorage`, which is
readable by script. This is mitigated with a strict Content Security Policy and no
third-party scripts.

## ADR-009: OIDC through a PKCE-bound hand-off

The server is the confidential OIDC client. The desktop application opens the
system browser, the server completes the code exchange, then redirects to a
loopback address with a one-time code bound to the PKCE challenge the desktop
supplied. Only the holder of the verifier can redeem it.

Reason: the identity provider's client secret never ships inside the desktop
application, and the embedded renderer never sees the identity provider's pages.

## ADR-010: Paste is blocked at the input layer, with an in-memory clipboard

The editor intercepts `paste`, `beforeinput`, `drop`, key chords and middle-click
before Monaco sees them. Copy and cut inside the editor fill an application
clipboard held in renderer memory; paste inserts only from that clipboard. The
system clipboard is never read, so there is nothing to collect.

## ADR-011: Focus loss is classified before any penalty

On blur the client samples the foreground window twice (to ignore transient
focus steals) and reports a category with a confidence. Only a confirmed switch to
another application can trigger automatic finalisation, and only when the policy
says so. Anything ambiguous suspends the session for human review.

## ADR-012: No native Node modules in the desktop application

Platform probes use tools that ship with the operating system (PowerShell and CIM
on Windows, `sysctl` and `lsappinfo` on macOS, `systemd-detect-virt` and `xprop`
on Linux) through `execFile` with fixed arguments.

Reason: native modules complicate signing and cross-platform builds and would need
compiling on three operating systems, two of which are not available here.

Cost: probes are slower than native calls, and macOS Automatic Assessment
Configuration (which needs a native module and an Apple entitlement) is not
implemented.

## ADR-013: Code revisions are stored whole, compressed and de-duplicated

Each acknowledged revision stores zlib-compressed source and its SHA-256. A
revision identical to the previous one is acknowledged without a new row.

Reason: C sources are small and compress well. Whole snapshots make recovery and
audit trivial, where deltas would need replay.

## ADR-014: One session row per student per examination

Recovery, device changes and reinstatement are transitions on the same row,
recorded in `session_state_transitions`. A unique constraint on
(examination, student) makes concurrent sessions structurally impossible.

## ADR-015: Finalised submissions are immutable

A finalised submission is never updated. Authorised recovery or reinstatement
produces a new submission that references the one it supersedes; both remain.

## ADR-016: Slow hashing never runs inside a database transaction

Argon2id verification and hashing take about a tenth of a second and tens of
megabytes each, by design. Sign-in reads what it needs, ends the transaction,
hashes, then opens a new transaction and re-reads the row (under a lock where
the result is written back, as when a credential is bound to a device). A
semaphore bounds how many hashes run at once (`SECUREC_ARGON2_MAX_CONCURRENCY`).

Reason: found by the load test. A class signing in together was queueing behind
transactions held open for the duration of each hash. Cost: one extra read per
sign-in, and the possibility that the row changed in between, which is handled
by refusing the sign-in.

## ADR-017: The server decides which workers may receive student code

A worker checks its own configuration and refuses to start unsafely. The server
does not rely on that: in production it gives jobs only to a worker whose
heartbeat reports the `isolate` sandbox and a passed self-test, and counts only
such workers as available.

Reason: the worker token proves a worker is ours, not that it is configured
correctly. A worker started with development settings against a production
server would otherwise run student code without isolation.

## ADR-018: Rate limiting fails open to a local limiter

If Redis cannot be reached, requests are counted by a per-process limiter until
Redis answers again.

Reason: saving and submitting must not depend on the availability of the rate
limiter. Cost: during a Redis outage the limits are per process, so weaker by
the number of API processes.

## ADR-019: Announcements carry their audience

An announcement is addressed to everyone, to one group, or to one session. Staff
limited to a group can address only that group, and the audience is stored with
the announcement.

Reason: scoping by the sender's permissions at read time would change the
audience retroactively when staff assignments change.

## ADR-020: SQLite transactions queue in process (development only)

On SQLite every transaction begins with `BEGIN IMMEDIATE`, and a lock in the
server process makes transactions wait their turn before reaching SQLite.

Reason: SQLite has one writer and makes the others retry with growing pauses,
which under load starves some requests until they fail with "database is
locked". Queueing makes a development server slow but correct under load.
Production uses PostgreSQL row locks and none of this applies.

## ADR-021: A student's objection is part of the incident record

Students can read the incidents recorded against their own session and append
an objection, during the examination and afterwards. It is stored as a review
entry on the incident and cannot be edited.

Reason: the privacy notice promises a way to contest a flag, and a reviewer
should see the student's account next to the evidence. An objection does not
change any enforcement action; only staff can.

## ADR-022: No transaction is held between authentication and the endpoint

The authentication dependency loads the account and its roles and then commits,
so the request holds no database connection while it waits for a worker thread
to run the endpoint. Sessions are created with `expire_on_commit=False`, so the
loaded account remains usable without another query.

Reason: found by the load test at 500 students. The web framework runs each
synchronous dependency and the endpoint as separate steps on a pool of forty
worker threads. A transaction opened in a dependency keeps a pooled connection
(on SQLite, the single writer's turn) until the endpoint finishes; when more
requests are in flight than there are threads, the threads are all taken by
requests waiting for a connection while the requests holding connections wait
for a thread. Nothing moves until a time-out fires. The framework protects the
clean-up step against exactly this, but not the step in between.

Consequence for new code: a dependency may read from the database, and must
end its transaction before returning.


## ADR-023: Row locks are FOR NO KEY UPDATE, taken through one helper

Every read-then-write on a row that concurrent requests also change (a
session, an examination, a job, a candidate, a refresh token) takes its lock
through `app.db.locked`. The helper issues `FOR NO KEY UPDATE`, re-reads the
row into any object the database session had already loaded
(`populate_existing`), and operations that lock many sessions lock them in
order of id.

Reason: found on PostgreSQL in the production-readiness cycle. Inserting a row
that refers to another takes a key-share lock on the row referred to, and
`FOR UPDATE` conflicts with it. "End the examination" locks the examination and
then its sessions; a submission locks its session and then inserts rows that
refer to the examination. Each waited for the other until PostgreSQL killed
one. Nothing in the system changes a primary key, so the weaker lock excludes
exactly the writers it should. SQLite ignores row locks and runs one
transaction at a time, so none of this is visible there.

Consequence for new code: never call `with_for_update()` directly.

## ADR-024: One student's requests queue on rows that already exist

A join locks the student's registration row before looking for the session. A
compile or run takes the session row lock, as a save does, and because the save
it contains is committed first (saving never depends on the queue) it takes the
lock again before queueing the job and repeats the checks made before the
commit.

Reason: a session that does not exist yet cannot be locked, so two
simultaneous first joins both inserted one and the loser was answered with a
server error; a compile racing a save of the same revision, or its own retry,
failed the same way. The unique constraints had prevented any duplicate data;
what was wrong was the answer to the student.

## ADR-025: The database may be slow to fail; requests may not be

PostgreSQL connections are opened with a connection time-out (5 s), a lock
time-out (20 s) and an idle-in-transaction time-out (120 s), each a setting. A
database error that reaches the web layer is answered `503 DATABASE_UNAVAILABLE`
with `Retry-After`, not 500. The readiness check does not ask a database it
already knows is down for a second answer.

Reason: measured. With PostgreSQL stopped, each request waited 130 s (the
driver's default) holding one of forty worker threads, and the readiness check
did not answer at all. A client that is told "temporarily unavailable" keeps
the student's work and tries again, which is what the student application does.

## ADR-026: Concurrency is tested with real processes on PostgreSQL

`tests/production` starts the backend in the production layout (several API
processes, a scheduler process, the worker listener) on PostgreSQL with the
schema built by the migration, releases colliding requests at the same instant,
reads the database directly afterwards, and fails a test if any server process
logged an error. `tests/production/mutation_check.py` removes each concurrency
fix and expects a failure.

Reason: the backend suite drives the application in-process, one request after
another, on a database that runs one transaction at a time. It passed while
four concurrency defects were present. It remains the test of the logic; it is
not evidence about simultaneous requests and must not be cited as such.

## ADR-027: Redis is a convenience; it never holds a request, and its loss heals by itself

Every call on Redis has a short time-out (one second for publishing and for
rate limits). After a failure the caller does without Redis for five seconds:
rate limits are counted per process, live updates are delivered to the
process's own sockets. The subscription that carries live updates between
processes is made again whenever it is lost, with a pause that grows from 0.5 s
to 5 s. Saving, compiling and submitting do not touch Redis.

Reason: found by the first run against a real Redis. After Redis had been
restarted no process received live updates until the application was restarted
too, because the listener ended with its connection; and publishing had no
time-out, so a Redis that accepted connections without answering would have
held request threads, the fault ADR-025 describes for the database. Both are
now tested against a real server that is stopped, and one that is suspended
(`tests/production/test_redis.py`).

## ADR-028: A token renewal can be repeated by the client that made it

A renewal request may carry a retry key, chosen at random by the client for
that renewal. If the client gets no answer it sends the same request again. The
server keeps the hash of the key with the token it replaced; when that token
arrives again with the same key, within ten minutes, and the replacement issued
the first time has not been used, the server withdraws that replacement and
issues another. In every other case a replaced token presented again is what it
was before: evidence of a copy, and the whole session is revoked.

Reason: refresh tokens are single-use, and reuse revokes the session; that is
the control against a copied token and it stays. But a client whose renewal was
answered into a dropped connection, or after its own time-out on a slow server,
cannot know the token was replaced. Its next attempt looked like a copy, and
the student was signed out and released from examination mode in the middle of
an examination, by a network fault. Under a slow server this would have
happened to many students at once. Alternatives considered: a plain grace
period in which any holder of the old token may repeat the renewal (simpler, no
schema change, but it weakens the detection of a copy for that period); and
leaving it, with the sign-out documented. The key keeps the control intact: a
copy of the token alone is still detected at once. A thief who also holds the
key (taken from the client's memory together with the token) can use the
window, and is detected at the client's next renewal, as before.

The key is optional. A client that does not send one gets the previous
behaviour exactly.
