# Redis and Multi-Process Validation

Phase P2 of the production-readiness cycle. Last updated: 2026-11-26.

**Status in one line.** Several backend processes sharing one PostgreSQL and one
**real Redis server** have now been run together, on Linux: 55 tests passed,
none skipped. The first run against a real Redis found one defect in the
application (live updates never resumed after a Redis restart) and a second
weakness (no time-outs on publishing); both are fixed and the tests that found
them now pass. This is **Tested in development**: one workstation, the
application started directly as processes, not the container deployment.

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
questions (`docs/POSTGRESQL_VALIDATION.md`). Only the first three rows need
Redis.

Without Redis, by design: each process counts rate limits on its own, and a
dashboard receives only what its own API process handled. Production refuses to
start without `SECUREC_REDIS_URL` for that reason
(`Settings.production_problems`).

When Redis is configured and goes away, as the code now stands: the rate limiter
counts per process and tries Redis again after five seconds; a publish that
fails, or times out after one second, is delivered to the process's own sockets
and Redis is left alone for five seconds; the listener subscribes again by
itself, waiting 0.5 s and then up to 5 s between attempts; saving, compiling and
submitting do not touch Redis at all.

## 2. The environment

| | |
| --- | --- |
| Machine | An Ubuntu workstation the owner made available (HP Z840, one Xeon E5-2630 v4, 10 cores / 20 threads, 15 GB) |
| Operating system | Ubuntu 24.04.5 LTS, kernel 7.0.0-38-generic |
| Redis | **8.12.0**, built from the release tarball of `download.redis.io` (SHA-256 `b0100a87…ae36c8b`, the value published in `redis/redis-hashes`), server only: no TLS, no modules |
| PostgreSQL | 18.7 (the PostgreSQL project's package for Ubuntu 24.04, checked against the repository's signed index; unpacked into a directory, not installed) |
| Python | 3.12.3; redis-py 8.2.0; psycopg 3.3.9; SQLAlchemy 2.1.9 |
| How it was set up | `scripts/setup/dev-linux-services.sh setup` and `start`: no root, no package installed, no service; both servers on 127.0.0.1 only, with generated passwords; Redis without persistence, as the deployment runs it |
| Layout under test | N API processes with the scheduler off, one scheduler process, one or two worker listeners: the layout of `docker-compose.prod.yml` without the reverse proxy (`tests/production/harness.py`) |

Redis is a maintained upstream release on a real Linux kernel. No Windows port
was used.

## 3. Results

Commands (on the workstation, in a copy of the repository at the state
committed as `9cedde1` plus one corrected test):

```sh
scripts/setup/dev-linux-services.sh start
eval "$(scripts/setup/dev-linux-services.sh env securec_dev)"   # database, Redis, and the stop/start/pause commands
python -m pytest tests/production --rootdir tests/production -p no:cacheprovider -rs
    55 passed, 4 warnings in 397.80s
python tests/production/mutation_check.py
    4/4 mutations caught
```

Logs: `docs/evidence/linux-host/production.txt`,
`production-mutation.txt`. The 4 warnings are a deprecation notice from the
WebSocket test client.

| Item | Status | Evidence (all in `tests/production`) |
| --- | --- | --- |
| Multiple backend processes (1, 2 and 4 API processes, plus scheduler and worker listener) | **Tested in development** (PostgreSQL 18.7 and Redis 8.12.0 on Linux; earlier also PostgreSQL 18.1 on Windows without Redis) | `test_concurrency.py`: 15 tests on each of the three layouts, 45 passed |
| Cross-process session consistency | **Tested in development** | Every request of a student goes to the next process in turn; joins, saves, runs, events and submissions are checked in the database afterwards |
| Deadline finalisation across processes | **Tested in development** | `test_the_deadline_sweeper_racing_manual_submission`; `test_three_schedulers_finalise_each_session_once_at_a_real_deadline` |
| Background job queue | **Tested in development** | `test_each_queued_job_goes_to_exactly_one_worker` |
| Job scheduling with more than one scheduler | **Tested in development** | Three scheduler processes: each session finalised once, one evaluation job per file |
| Duplicate event prevention | **Tested in development** | `test_the_same_event_reported_several_times_at_once_is_recorded_once` |
| Prevention of duplicate background jobs | **Tested in development** | `test_saving_and_running_the_same_revision_at_once` |
| Redis connection handling | **Tested in development** against the real server; failure paths also **Tested using mocks or simulation** | `test_redis.py` (5 tests); `services/backend/tests/test_redis_paths.py` (9 tests, 3 of them new) |
| Real-time event publication through Redis | **Tested in development** | `test_a_dashboard_on_one_process_sees_what_another_process_handled`: the student's requests go to processes 1 and 2, the dashboard's socket is on process 0, and it shows the submission |
| WebSocket communication across processes | **Tested in development** (direct to the API processes; not through the reverse proxy, which is `docs/DEPLOYMENT_VALIDATION.md`) | as above |
| Cross-process invigilator monitoring | **Tested in development** | the test above, and `test_a_dashboard_sees_the_deadline_sweep_done_by_the_scheduler_process`: the scheduler, a separate process, finalises two sessions and the dashboard on an API process shows both |
| Rate limits shared between processes | **Tested in development** | `test_sign_in_attempts_are_counted_across_processes`: twelve wrong attempts spread over three processes, five answered 401 and seven 429 |
| Redis restart | **Tested in development** | `test_redis_going_away_does_not_stop_saving_or_submitting`: Redis is shut down; readiness says so; every student saves, sends a heartbeat and one submits; Redis is started again; without anything else being restarted a dashboard again sees what another process handled |
| Redis connection loss without a refusal (the server stops answering) | **Tested in development** | `test_a_redis_that_stops_answering_does_not_hold_up_saving_or_submitting`: the Redis process is suspended (`SIGSTOP`), so its port accepts connections and nothing answers; saves, heartbeats and a submission all succeed, the slowest request under 5 s; readiness answers 503 within 5 s; after `SIGCONT` live updates resume |

Not covered here: Redis behind TLS or on another host; a Redis that loses
packets rather than stopping; memory pressure and eviction in Redis; the same
behaviour inside the container deployment.

## 4. What the first real run found

The four tests had been written on a machine with no Redis and had never run.
The first run (2026-11-26) gave **3 failed, 51 passed**
(`docs/evidence/linux-host/production-first-run-with-redis-failures.txt`).

| # | Finding | Kind | What was done |
| --- | --- | --- | --- |
| 1 | **After Redis was restarted, no process received live updates any more.** The listener task ended when its connection was lost and nothing started it again; every process went on publishing to a channel nobody subscribed to. Dashboards and students' sockets stayed silent until the application itself was restarted. (Students would still have been served by the five-second heartbeat; invigilators would have watched a dashboard that no longer changed.) | Defect in the application | `Hub._listen` now subscribes again after a lost connection, with a pause that grows from 0.5 s to 5 s, and logs the loss and the return once each. While a process is not subscribed it also delivers what it publishes to its own sockets. `Hub.listening` says which state it is in |
| 2 | **Publishing had no time-outs.** `redis.Redis.from_url(url)` waits without limit for a server that accepts a connection and does not answer; publishing happens in request threads and in the one-second monitoring tick. This is the same class of fault as the database connection time-out found in phase P1 | Weakness, found by reading while fixing 1, then demonstrated by the new suspended-server test | One-second connect and read time-outs on the publishing client; after a failure Redis is not tried again for five seconds; the listener's client has a two-second connect time-out and a ten-second health check; the readiness probe has a connect time-out as well |
| 3 | The tests looked for `session_id` in a monitoring row; the server calls it `id` | Wrong expectation in two tests | Tests corrected |
| 4 | One test waited for each of two sessions in turn, but the server sends both in one batch | Wrong logic in one test | Test corrected to collect across messages |

Tests that fail without the fixes: three in
`services/backend/tests/test_redis_paths.py` (stand-in clients that lose their
connection on purpose) and the two outage tests in `tests/production`. Two of
the guards are in `tests/security/mutation_check.py` (17 of 17 caught).

## 5. Running it again

On a Linux host (no root needed):

```sh
scripts/setup/dev-linux-services.sh setup     # once: downloads, verifies, unpacks PostgreSQL, builds Redis
scripts/setup/dev-linux-services.sh start
python3 -m venv .venv && .venv/bin/pip install -r services/backend/requirements-dev.txt -r services/execution-worker/requirements.txt
eval "$(scripts/setup/dev-linux-services.sh env securec_dev)"
.venv/bin/python -m pytest tests/production --rootdir tests/production -p no:cacheprovider -rs
scripts/setup/dev-linux-services.sh stop
```

**Every database named by these commands is emptied, and the suite restarts
that PostgreSQL instance and stops, starts and suspends that Redis.** Never run
two of these suites at once.

On the Windows development machine there is still no Redis (it is not
published for Windows; WSL is not installed, and installing it is a
system-wide change the owner has not approved). The suite there runs without
Redis and skips the five Redis tests: 50 passed, 5 skipped.

## 6. Release gates

Gate 2 ("PostgreSQL and real Redis integration tests pass"): **Passed in
development** on Linux. Gate 3 ("multiprocess session and deadline handling
are validated"): **Passed in development**, now including cross-process live
updates. Neither has been repeated inside the container deployment; see
`docs/DEPLOYMENT_VALIDATION.md` for what that run covers.
