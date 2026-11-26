# Performance Report

Release 0.1.0. What was measured, how, what the numbers mean, and what they do
not. Measured on 2026-11-26.

## Contents

1. [Summary](#1-summary)
2. [What was measured](#2-what-was-measured)
3. [Results](#3-results)
4. [What the load test found](#4-what-the-load-test-found)
5. [Capacity: what can and cannot be claimed](#5-capacity-what-can-and-cannot-be-claimed)
6. [The design measures the requirement asks for](#6-the-design-measures-the-requirement-asks-for)
7. [Storage](#7-storage)
8. [How to reproduce, and what to measure next](#8-how-to-reproduce-and-what-to-measure-next)

## 1. Summary

The requirement is to design for about 200 simultaneous students, to be scalable
to 500 or more, and to **report measured capacity rather than claim it**.

**Measured**, on one laptop, with **one server process**, **SQLite**, simulated
execution workers, and the simulated students running on the same machine:

| Simultaneous students | Result |
| ---: | --- |
| 50, 100, 200, 300 | Every save and every final submission acknowledged. No server error. 95th-percentile save under 70 ms, final submission under 85 ms |
| 200, all signing in within 10 seconds | The same; sign-in slowed to half a second at the 95th percentile |
| 400, 500 | **Saturated.** No server error and nothing lost: every save and every final submission was eventually acknowledged. But the median save took 3 to 4 seconds, the 95th percentile 14 to 19 seconds, and some requests more than 40 seconds. Not acceptable for an examination |

**So: in this configuration the measured capacity is 300 simultaneous students,
with the 200-student design point comfortably inside it. The 500-student target
was not met in this configuration.**

**Not measured:** the production configuration. PostgreSQL, Redis, several
server processes, and real compilation in the sandbox have never run. The
figures above come from a development stand-in whose database lets one
transaction run at a time, which is the limit that was reached at 400. Whether
production does better or worse than this is unknown until it is measured;
section 5 says what is reasonable to expect and why it is not a result.

The load test earned its keep: it found four defects, two of which would have
stopped an examination. All are fixed and have regression tests (section 4).

## 2. What was measured

### The workload

`tests/load/loadtest.py` starts a real server process, creates an examination
with two questions and a roster through the public API, and runs one simulated
client per student through the whole journey:

1. Sign in with an examination credential, join with the access code, send a
   preflight report, acknowledge the notice, enter the waiting room. Students
   arrive spread over a window of 0.3 seconds per student (60 seconds for 200),
   except in the burst run.
2. The instructor starts the examination with one request.
3. For 60 seconds each student: fetches the paper; sends a heartbeat every 5
   seconds; in 70% of those periods saves a changed source file; starts a compile
   and run once every 30 to 90 seconds and polls for its result; occasionally
   reports a security event.
4. All students submit within a 10-second window.

Three connections to the live monitoring channel stand in for invigilators.
Four simulated workers claim compile jobs through the real worker API and
answer after 300 ms.

This matches the stated assumptions (heartbeat every 5 seconds, autosave every
5 seconds when there are changes, compile bursts, several invigilators,
simultaneous final submissions). The save rate is deliberately high: a real
student does not change their code in 70% of all five-second periods.

### The configuration, and how it differs from production

| | This measurement | Production |
| --- | --- | --- |
| Server processes | 1 | several, behind a proxy |
| Database | SQLite, one transaction at a time, queued in the process | PostgreSQL, row-level locks, many transactions at once |
| Redis | none | required |
| Execution | simulated workers, fixed 300 ms | GCC inside `isolate`, on other machines |
| Network | loopback; clients and server share one machine | campus network |
| TLS, reverse proxy | none | both |
| Machine | laptop, 12 cores (20 logical), 16.8 GB of which about 2.3 GB was free at the start | to be chosen |
| Duration of steady activity | 60 seconds | hours |

Consequences for reading the numbers:

- **"Compile turnaround" is not compiler speed.** It is the time from asking for
  a compile to seeing the result with a 300 ms pretend compile and a 0.7 second
  polling interval. It shows whether the queue and the API keep up, nothing
  about GCC.
- **The clients compete with the server** for the same processor and memory.
  The machine was short of memory throughout (86 to 88% in use).
- **Sixty seconds says nothing about hours.** Memory growth, database growth
  over a real examination, and log volume were not observed.
- **SQLite is the bottleneck that was reached**, and production does not have
  that bottleneck. It has others, unmeasured.

## 3. Results

Final code, three runs: 50 to 200 students, 300 to 500, and the burst. Raw
results are in `tests/load/results/`; these tables are the output of
`tests/load/summarise.py`.

### Outcome

| Students | 50 | 100 | 200 (burst 10 s) | 200 | 300 | 400 | 500 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Arrival window (s) | 15 | 30 | 10 | 60 | 90 | 120 | 150 |
| Entered the waiting room | 50 | 100 | 200 | 200 | 300 | 400 | 500 |
| Failed to enter | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Requests sent | 1490 | 2972 | 3604 | 5920 | 8875 | 9950 | 11682 |
| Requests failed | 0 | 0 | 0 | 0 | 0 | 3 | 14 |
| Autosaves acknowledged / attempted | 425 / 425 | 849 / 849 | 842 / 842 | 1693 / 1693 | 2530 / 2530 | 2050 / 2050 | 2092 / 2092 |
| Submissions confirmed / attempted | 50 / 50 | 100 / 100 | 200 / 200 | 200 / 200 | 300 / 300 | 400 / 400 | 500 / 500 |
| Sessions the server holds as submitted | 50 | 100 | 200 | 200 | 300 | 400 | 500 |
| Compile jobs completed / failed | 50 / 0 | 97 / 0 | 67 / 0 | 189 / 0 | 290 / 0 | 440 / 0 | 529 / 0 |
| Monitoring messages per connection | 172 | 204 | 112 | 262 | 312 | 420 | 498 |
| Monitoring data per connection (MB) | 0.62 | 1.2 | 1.52 | 2.4 | 3.59 | 5.04 | 6.24 |
| Monitoring connections dropped | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Server log: "database is locked" | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Server log: unhandled errors | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

The failed requests at 400 and 500 are compile requests answered `409`: the
server had marked those sessions as temporarily disconnected because their
heartbeats were waiting in the queue, and compiling is refused in that state
until the next heartbeat is processed. Saving and submitting are not refused in
that state.

At 400 and 500 students fewer saves were *attempted* than at 300. The simulated
clients, like the real one, wait for a reply before sending the next request, so
a slow server slows its clients down. This is why saturation shows as latency
and not as an ever-growing backlog.

### Latency (milliseconds): median / 95th percentile / maximum

| Operation | 50 | 100 | 200 (burst 10 s) | 200 | 300 | 400 | 500 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Sign in | 104 / 121 / 134 | 99 / 119 / 126 | 277 / 499 / 568 | 96 / 126 / 159 | 98 / 125 / 244 | 99 / 126 / 154 | 97 / 123 / 158 |
| Join | 9 / 24 / 36 | 10 / 18 / 36 | 197 / 587 / 618 | 9 / 22 / 55 | 9 / 24 / 158 | 9 / 23 / 51 | 9 / 20 / 40 |
| Preflight | 9 / 26 / 32 | 10 / 18 / 29 | 132 / 417 / 470 | 10 / 19 / 48 | 10 / 20 / 66 | 10 / 24 / 59 | 10 / 19 / 57 |
| Enter waiting room | 8 / 28 / 40 | 8 / 14 / 20 | 175 / 525 / 626 | 8 / 16 / 39 | 8 / 18 / 54 | 8 / 19 / 54 | 8 / 17 / 57 |
| Start examination (one request) | 140 | 298 | 539 | 408 | 680 | 980 | 1165 |
| Fetch paper | 18 / 36 / 46 | 21 / 38 / 74 | 23 / 57 / 85 | 21 / 65 / 82 | 30 / 115 / 144 | 703 / 6997 / 19495 | 1144 / 13110 / 31212 |
| Heartbeat | 23 / 44 / 70 | 24 / 45 / 92 | 23 / 46 / 92 | 26 / 56 / 189 | 28 / 84 / 331 | 2966 / 14436 / 37738 | 3882 / 18456 / 43888 |
| Autosave | 15 / 32 / 55 | 17 / 34 / 66 | 18 / 46 / 96 | 20 / 46 / 153 | 24 / 66 / 230 | 3014 / 14456 / 40182 | 3943 / 18588 / 47491 |
| Compile/run request | 20 / 34 / 42 | 18 / 50 / 73 | 28 / 83 / 128 | 24 / 65 / 92 | 36 / 107 / 277 | 2588 / 13460 / 29476 | 3239 / 17562 / 33643 |
| Job status poll | 24 / 36 / 44 | 23 / 39 / 64 | 23 / 52 / 72 | 22 / 53 / 92 | 25 / 71 / 268 | 519 / 10520 / 31192 | 851 / 11246 / 35868 |
| Compile turnaround (request to result) | 755 / 776 / 784 | 749 / 782 / 801 | 757 / 814 / 851 | 756 / 805 / 841 | 772 / 866 / 1068 | 14969 / 29116 / 42129 | 21221 / 39111 / 54840 |
| Final submission | 33 / 51 / 57 | 34 / 61 / 74 | 33 / 70 / 123 | 36 / 76 / 102 | 35 / 83 / 140 | 230 / 6620 / 13387 | 954 / 7992 / 23484 |

Up to 300 students the latencies barely move. Between 300 and 400 they rise by
two orders of magnitude: that is the point where requests arrive faster than
one-at-a-time transactions can be served.

Sign-in stays at about 100 ms throughout because it is dominated by the
deliberate cost of verifying an Argon2id hash, which is done outside the
database queue on up to four threads. In the burst, 200 sign-ins in 10 seconds
exceed that and queue briefly.

### Resources

| Measure | 50 | 100 | 200 (burst 10 s) | 200 | 300 | 400 | 500 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Server process CPU, % of one core, mean / peak | 31 / 112 | 43 / 164 | 118 / 697 | 57 / 156 | 66 / 148 | 61 / 147 | 61 / 170 |
| Server process memory (MB), mean / peak | 128 / 254 | 129 / 188 | 171 / 399 | 134 / 256 | 141 / 296 | 147 / 257 | 152 / 299 |
| Whole machine CPU %, mean / peak (includes the simulated clients) | 5.8 / 14.5 | 6.4 / 37.5 | 9.7 / 42.5 | 6.7 / 19.1 | 7.5 / 22.9 | 9.0 / 26.4 | 7.8 / 19.2 |
| Whole machine memory %, mean / peak | 87 / 88 | 88 / 89 | 87 / 89 | 87 / 89 | 87 / 88 | 88 / 92 | 87 / 89 |
| Database file after the run (MB) | 1.4 | 2.5 | 4.0 | 4.6 | 6.5 | 8.4 | 10.5 |
| Issuing credentials and other preparation (s) | 3.6 | 5.4 | 9.4 | 9.4 | 12.5 | 16.0 | 19.5 |
| Wall time of the level (s) | 103 | 119 | 69 | 149 | 180 | 235 | 279 |

Two things stand out. The server process used about two thirds of one processor
core at 300 students **and no more at 400 and 500**: at saturation it was not
short of processor, it was waiting for its turn at the database. And memory is
modest and flat. The peaks above 100% of a core are sign-in hashing, which runs
on several threads.

## 4. What the load test found

The first run did not look like the tables above. In order:

**1. Password hashing inside database transactions.**
First run: at 100 students sign-in took 5.3 seconds at the 95th percentile and up
to 10; at 200 the examination could not be started at all. Verifying an Argon2id
hash takes about a tenth of a second by design, and it was being done while a
database transaction was open, so sign-ins queued behind each other. Fixed:
hashing happens outside any transaction, on a bounded number of threads; issuing
credentials for a whole class does the same. After the fix sign-in is flat at
about 100 ms at every level.

**2. The development database failed instead of queueing.**
Second run, 200 students arriving in 10 seconds: 248 "database is locked"
errors and failed sign-ins. SQLite makes competing writers retry with growing
pauses, and under load some never got through. Fixed for development: a queue
in the server process serves transactions in arrival order. This is a
development-only matter; production uses PostgreSQL.

**3. A transaction held open between authentication and the endpoint.**
Third run, 500 students: the server stalled. Saves took seconds, requests timed
out after a minute, and **no final submission was confirmed**. The web
framework runs the authentication step and the endpoint as separate steps on a
pool of forty worker threads. Authentication left its database transaction open,
so each request held a database connection while it waited for a thread to run
its endpoint; with more requests in flight than threads, every thread was taken
by a request waiting for a connection. Nothing moved until time-outs fired. This
defect is **not specific to SQLite** and would have occurred on PostgreSQL once
simultaneous requests exceeded the thread pool. Fixed: authentication ends its
transaction before returning. A test with 300 simultaneous requests reproduces
the stall without the fix (three minutes, then errors) and passes in about two
seconds with it.

**4. Submissions refused from sessions marked disconnected.**
Fourth run, 500 students: no stall, but 95 final submissions were answered
`409`. Heartbeats delayed by the saturated server had made it mark those
sessions as temporarily disconnected, and a submission in that state was
refused. Fixed: a submission from the session's owner is itself proof of
connection; the session resumes and the submission is processed.

The console output of the four earlier runs is kept in `tests/load/results/` as
`run1` to `run4`, and their result files in `tests/load/results/superseded/`.

One artefact, not a defect: in an earlier run a single heartbeat failed at the
transport level, because the client reused an idle connection at the moment the
server closed it (the server's five-second idle time-out equals the heartbeat
period). The real client's next heartbeat follows five seconds later.

## 5. Capacity: what can and cannot be claimed

**Can be claimed, because it was measured:**

- One server process on a laptop, with the development database, served 300
  simultaneous students at this workload with every save and submission
  acknowledged and latencies under a tenth of a second at the 95th percentile.
- The same process survived 400 and 500 without errors and without losing work,
  with latencies that are not usable.
- 200 students signing in within ten seconds is handled.
- Saving and submitting kept working when compile requests were being refused.

**Cannot be claimed:**

- That production serves 200 students. It is likely, given the above and that
  production's database is not limited to one transaction at a time, but
  production has never run. PostgreSQL adds a network round trip per statement
  that SQLite does not have; real row locking behaves differently from a queue;
  the proxy and TLS add work.
- That production serves 500. The measurement shows one process is not enough
  at this workload, which is by design: the architecture scales by adding API
  processes behind the proxy, with Redis carrying live updates and rate limits
  between them and PostgreSQL carrying the state. **None of that has been
  exercised.** A reasonable starting point is one API process per 200 to 250
  students, to be confirmed by measurement.
- Anything about real compile throughput. One worker slot runs one program at a
  time. The worst case for one job is the compile limit (10 seconds by default)
  plus the run limit (5 seconds by default) for each test case it runs. Plan
  worker slots from the size of the class and how often students compile, then
  measure.
- Anything about a three-hour run.

**What happens when capacity is exceeded**, as observed: the system slows down
and does not lose work. Clients wait for replies, so they slow down with it.
Delayed heartbeats make the server show students as "connection warning" or
"temporarily disconnected" although their network is fine; those are advisory
events, never penalties, and they clear on the next processed request. Compile
requests are the first thing refused. An instructor seeing a room full of
connection warnings should suspect the server, not the students.

## 6. The design measures the requirement asks for

| Measure | Status |
| --- | --- |
| Database connection pooling | Configured (10 + 10 per process). Not exercised on PostgreSQL |
| Efficient WebSocket updates, delta-based monitoring | Changed rows only, coalesced once a second. Measured: 2.4 MB per invigilator connection over the 200-student run |
| Background execution queue | Tested. Workers pull jobs; nothing compiles in the API process |
| Per-student execution quotas | Tested: one job in flight per student, and a per-student rate limit |
| Fair scheduling | Interactive jobs are served before post-submission evaluation (tested); within a priority the oldest job is served first (by construction). With one job in flight per student, no student can occupy more than one worker slot |
| Worker concurrency limits | Each worker runs `SECUREC_WORKER_CONCURRENCY` slots, one job and one sandbox box per slot; the configured bounds are tested. Never run under real load |
| Back-pressure | Tested: compile requests are refused with a retry hint once the queue is deep, or when no accepted worker is alive |
| Resource monitoring | Health and readiness endpoints; the load test samples the server process. The application exposes no metrics endpoint |
| Submission prioritised over non-essential work | By construction and tested: saving and submitting use no queue and no worker. Observed under saturation: all submissions confirmed while compiles were being refused |
| Compilation overload cannot prevent saving or submitting | Tested (`test_queue_backpressure_refuses_compiles_but_not_saves_or_submission`) |

There is no priority *between requests* inside the API: under saturation a
final submission waits in the same line as heartbeats. At 500 students in this
configuration the slowest submission took 23 seconds. It was not lost, and the
client keeps showing "not yet confirmed" until the server answers, but a real
deployment should be sized so that this never arises.

## 7. Storage

The server keeps every accepted revision of every answer.

In these runs the database grew by about 2 KB for each stored revision (4.6 MB
after roughly 2,300 revisions at 200 students, counting everything else the run
wrote), with very small sources of around 130 bytes. At the test's save rate (a
changed save in 70% of five-second periods, about 500 an hour per student) that
is roughly 1 MB per student per hour, or about 0.6 GB for 200 students over
three hours.
Real sources are larger and compress well; real students save changed code far
less often. Treat this as an upper bound of the right order of magnitude, and
measure it in the pilot. Submission data is removed by the retention job after
the configured period.

## 8. How to reproduce, and what to measure next

```powershell
.venv\Scripts\python.exe -m pip install -r tests\load\requirements.txt
.venv\Scripts\python.exe tests\load\loadtest.py --students 50,100,200 --steady 60
.venv\Scripts\python.exe tests\load\loadtest.py --students 300,400,500 --steady 60
.venv\Scripts\python.exe tests\load\loadtest.py --students 200 --ramp 10 --steady 30   # burst sign-in
.venv\Scripts\python.exe tests\load\summarise.py "tests\load\results\load-*.json"
```

The script starts and stops its own server on port 8766 with a temporary
database. It raises the per-account sign-in limit and the per-user request
limit so that they cannot interfere. The per-address sign-in limit stayed at its
default of 600 a minute, although all the simulated students share one address,
and was not reached.

To measure what matters, in this order:

1. **PostgreSQL**, same script, same machine:
   `--database-url postgresql+psycopg://...` (an empty database created for the
   purpose). This removes the one-transaction-at-a-time limit and shows the
   per-process limit of the application itself. The option exists in the script
   and has not been tried.
2. **Several API processes with Redis**, behind the proxy. The script starts a
   single process; point it at a running deployment by adapting `start_server`,
   or drive the deployment with the same client code.
3. **Real workers** on the worker host, to learn compile throughput per slot.
4. **A long run**: `--steady 3600` or more, watching memory and database size.
5. **The clients on other machines**, so that they stop competing with the
   server.
