# Redis and Multi-Process Validation

Phase P2 of the production-readiness cycle. Last updated: 2026-11-26.

**Status in one line.** Running several backend processes against PostgreSQL
has been tested and found correct for sessions, deadlines, the job queue and
duplicate prevention, none of which use Redis. **Nothing has been run against a
real Redis server**: the development machine has none and cannot have one
without a system-wide installation that needs the owner's approval. The tests
for a real Redis are written and are skipped until one exists.

Status words are those of `PRODUCTION_READINESS.md`.

## 1. What Redis is used for, and what it is not

Established by reading the code, not the documents.

| Function | Where | Uses Redis? |
| --- | --- | --- |
| Rate limits shared by all API processes | `app/security/ratelimit.py` (`RedisRateLimiter`: `INCR` and `EXPIRE` on `securec:rl:<key>:<window>`) | Yes |
| Live updates reaching a dashboard or student connected to another process | `app/services/realtime.py` (`Hub`: one publish/subscribe channel; every API process, the scheduler and the worker listener publish, every API process subscribes) | Yes |
| Readiness | `app/api/v1/health.py` (`/health/ready` pings Redis; 503 if it is configured and unreachable) | Yes |
| Compile and run queue | `compilation_jobs` table, claimed with a row lock that skips locked rows | **No: PostgreSQL** |
| Deadline sweep, heartbeat sweep, job reaper, retention | `app/services/scheduler.py`, each step under PostgreSQL row locks | **No: PostgreSQL** |
| Session state, single session per student | `examination_sessions`, unique constraint and row locks | **No: PostgreSQL** |
| An event or a job request sent twice | unique constraints on `(session_id, client_event_id)` and `(user_id, client_request_id)` | **No: PostgreSQL** |

So of the items listed for this phase, "background job queues", "job
scheduling", "duplicate event prevention", "deadline finalisation across
processes" and "prevention of duplicate background jobs" are PostgreSQL
questions. They were tested on PostgreSQL with several processes and are
reported in `docs/POSTGRESQL_VALIDATION.md`. Only the first three rows above
need Redis.

What happens without Redis, by design: each process counts rate limits on its
own, and a dashboard receives only what its own API process handled.
Production refuses to start without `SECUREC_REDIS_URL` for that reason
(`Settings.production_problems`).

What happens when Redis is configured and goes away, by design: the rate
limiter falls back to counting per process and tries Redis again after five
seconds; a publish that fails is delivered to the local process's sockets only;
saving, compiling and submitting do not touch Redis at all.

## 2. Status of each item

| Item | Status | Evidence |
| --- | --- | --- |
| Multiple backend processes (1, 2 and 4 API processes, plus scheduler and worker listener) | **Tested in development** (PostgreSQL, no Redis) | `tests/production/test_concurrency.py`, 15 tests on each of the three layouts: 45 passed |
| Cross-process session consistency | **Tested in development** | Every request of a student goes to the next process in turn; joins, saves, runs, events and submissions are checked in the database afterwards |
| Deadline finalisation across processes | **Tested in development** | `test_the_deadline_sweeper_racing_manual_submission` (scheduler in its own process); `test_three_schedulers_finalise_each_session_once_at_a_real_deadline` |
| Background job queue | **Tested in development** | `test_each_queued_job_goes_to_exactly_one_worker`: six workers on two worker listeners, every job claimed once, a second or foreign answer refused |
| Job scheduling with more than one scheduler | **Tested in development** | Three scheduler processes: each session finalised once, one evaluation job per file |
| Duplicate event prevention | **Tested in development** | `test_the_same_event_reported_several_times_at_once_is_recorded_once` |
| Prevention of duplicate background jobs | **Tested in development** | `test_saving_and_running_the_same_revision_at_once` (one job for one request id); evaluation jobs counted in the three-scheduler test |
| Redis connection handling | **Tested using mocks or simulation** | `services/backend/tests/test_redis_paths.py` (6 tests, `fakeredis`, inside one process) |
| Real-time event publication through Redis | **Tested using mocks or simulation**; real server: **Blocked by external requirements** | as above; `tests/production/test_redis.py` not run |
| WebSocket communication | **Tested in development** within one process (`test_monitoring.py`, the load test's dashboards); across processes: **Blocked by external requirements** | |
| Cross-process invigilator monitoring | **Blocked by external requirements** | `test_a_dashboard_on_one_process_sees_what_another_process_handled`, `test_a_dashboard_sees_the_deadline_sweep_done_by_the_scheduler_process`: written, never run |
| Rate limits shared between processes | **Blocked by external requirements** | `test_sign_in_attempts_are_counted_across_processes`: written, never run |
| Redis restart, Redis connection loss | **Tested using mocks or simulation** (failure injected into `fakeredis`); real server: **Blocked by external requirements** | `test_redis_going_away_does_not_stop_saving_or_submitting`: written, never run |

The four tests in `tests/production/test_redis.py` are **Implemented but
untested**. They were written without a Redis server to try them on; expect to
correct details the first time they run.

Command and result for the rows marked "Tested in development" (2026-11-26,
Windows 11, PostgreSQL 18.1, database `securec_dev`; log in
`docs/evidence/postgresql/production-tests.txt`):

```
$env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url -Database securec_dev)
.venv\Scripts\python.exe -m pytest tests/production --rootdir tests/production -p no:cacheprovider -v -rs
    50 passed, 4 skipped in 360.66s
```

The 4 skipped are the Redis tests, each with the reason "Blocked by external
requirements: needs SECUREC_TEST_REDIS_URL pointing at a real Redis server".

## 3. Why there is no Redis on the development machine

Redis is not published for Windows. The choices, and why one was not simply
taken:

| Way to run Redis | Assessment |
| --- | --- |
| **WSL 2 with Ubuntu, `redis-server` from the distribution or from Redis's own package repository** | The route Redis's installation guide gives for Windows. A maintained Redis on a real Linux kernel. **Recommended.** Needs Windows features enabled with administrator rights and a restart: a system-wide change, so it waits for the owner. The same Linux environment also allows a first run of the execution sandbox (`docs/SANDBOX_VALIDATION.md`). |
| A Linux virtual machine or the future server host | Equally good, and the only choice for measuring performance: the whole stack then runs on Linux. |
| Docker Desktop | Needs WSL 2 or Hyper-V as well, so it removes no obstacle; its licence terms must be checked for institutional use. |
| Memurai (a Redis-compatible server for Windows) | Maintained, but a different product. Passing on it would show compatibility with Memurai. |
| The archived Microsoft port (3.x) and unofficial 5.x builds for Windows | Abandoned. Excluded, as instructed. |

WSL was checked on 2026-11-26: `wsl.exe --status` and `wsl.exe -l -v` both fail
with "The system cannot find the file specified", so the feature is not
installed. `docker` and `podman` are not on the machine either.

## 4. What the owner runs to unblock this

In an **administrator** PowerShell:

```powershell
wsl --install -d Ubuntu-24.04
```

Restart Windows when asked, finish the Ubuntu first-run set-up (a user name and
password for the Linux side), then in the Ubuntu terminal:

```bash
sudo apt-get update
sudo apt-get install -y redis-server
sudo service redis-server start
redis-cli ping            # expect: PONG
redis-server --version    # record this line
```

Redis then listens on the loopback address inside WSL, which Windows reaches as
`127.0.0.1:6379`. It is not reachable from other machines. Back in PowerShell,
in the repository:

```powershell
pwsh scripts/setup/dev-postgres.ps1 -Action start
$env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url -Database securec_dev)
$env:SECUREC_TEST_REDIS_URL   = 'redis://127.0.0.1:6379/15'
$env:SECUREC_TEST_REDIS_STOP  = 'wsl -u root service redis-server stop'
$env:SECUREC_TEST_REDIS_START = 'wsl -u root service redis-server start'
.venv\Scripts\python.exe -m pytest tests/production --rootdir tests/production -p no:cacheprovider -v -rs
```

Expected: 54 passed, 0 skipped. Then the load experiments with Redis:

```powershell
pwsh tests/load/run_experiments.ps1 -RedisUrl 'redis://127.0.0.1:6379/14' `
  -DatabaseUrl (pwsh scripts/setup/dev-postgres.ps1 -Action url -Database securec_load)
```

Record the outputs in this document and in `docs/PRODUCTION_LOAD_TEST_REPORT.md`.
Removing it all again: `wsl --unregister Ubuntu-24.04`.

Limits of that arrangement, to state with the results: the backend would run on
Windows and reach Redis through WSL's network forwarding, which is not the
production arrangement. It settles correctness. Performance figures that are to
describe production need the whole stack on the Linux host.

## 5. Release gate

Gate 2 ("PostgreSQL and real Redis integration tests pass") is **half met**:
PostgreSQL yes, Redis no. Gate 3 ("multiprocess session and deadline handling
are validated") is met on PostgreSQL in development; cross-process live updates,
which are part of what an invigilator relies on, are not.
