# PostgreSQL Validation

Phase P1 of the production-readiness cycle. Last updated: 2026-11-26.

**Status in one line.** The backend now runs on PostgreSQL: the migration
applies, the whole backend suite passes, and a new set of tests that drive real
server processes with truly simultaneous requests passes on 1, 2 and 4 API
processes. Getting there exposed four product defects that SQLite had hidden;
all are fixed and each fix has a test that fails without it. This is **Tested
in development** (one Windows machine, PostgreSQL 18.1 for Windows). PostgreSQL
on the Linux production host, inside the deployment, is not tested.

Status words are those of `PRODUCTION_READINESS.md`.

## 1. Environment

| | |
| --- | --- |
| Machine | Windows 11 Pro 10.0.26200, Intel Core i7-12700T (12 cores, 20 threads), 15.7 GB RAM |
| PostgreSQL | 18.1, `x86_64-windows, compiled by msvc-19.44.35219, 64-bit` |
| Driver and ORM | psycopg 3.3.9 (binary), SQLAlchemy 2.1.9, Alembic 1.20.1 |
| Python | 3.13.5 |
| Instance | `.tools\pgsql` (programs), `.tools\pgdata` (data); `127.0.0.1:54329` only; `scram-sha-256`; `max_connections = 300`; UTF8; locale C |
| Databases | `securec_test` (backend suite), `securec_dev` (process tests), `securec_load` (load tests) |

### The archive

`scripts/setup/dev-postgres.ps1` uses the "zip archive" distribution that
postgresql.org links to for Windows, built by EnterpriseDB. The copy in
`.tools\_dl\pg.zip` was downloaded on 2026-11-25 and examined on 2026-11-26
before anything was unpacked:

| Check | Result |
| --- | --- |
| Source address | `https://get.enterprisedb.com/postgresql/postgresql-18.1-1-windows-x64-binaries.zip` |
| Size | 334,929,717 bytes; the server's `Content-Length` for that address is the same |
| SHA-256 | `B2A7302ECB78088209EDD96A936EC360FC12C58EC27DC8CC4E8CE5AEFB9F8D3B` |
| Identity with the publisher's file | The server's `ETag` is `2da60998c82fa8e0797264b041d679cd-40`, the checksum S3 gives a file uploaded in 40 parts. Recomputed from the local file (MD5 of the MD5s of forty 8 MiB parts): identical. The local file is byte for byte what the publisher serves today. |
| Publisher's checksum or signature | **None available.** EnterpriseDB publishes no checksum for the zip archives, and `postgres.exe` carries no Authenticode signature (`Get-AuthenticodeSignature`: NotSigned). Identity with the served file is the strongest check there is. |
| Contents | 23,235 entries. Only `pgsql/bin`, `pgsql/lib` and `pgsql/share` are unpacked (1,582 files); pgAdmin, StackBuilder, documentation and headers are not. No entry among those unpacked contains a `..` segment or a backslash. |
| Version | 18.1; the programs are dated 12 November 2025. This is not the newest minor release of the 18 series. It is a development instance on the loopback interface. **Production must run the current minor release of a supported major version**, from the operating system's packages or the official container image. |

The setup script now refuses an archive whose SHA-256 differs from the one
recorded above, and refuses to write any file outside `.tools\pgsql`.

### What starting it changes on the machine

Nothing outside the repository folder. No Windows service is registered
(`Get-Service *postgres*` returns nothing), no registry entry, no `PATH` change,
no firewall rule. The server runs as the signed-in user, listens on the
loopback address only, and stops at sign-out. No other PostgreSQL was present
on the machine (no service, no process, ports 5432 and 54329 free). To remove
it: `pwsh scripts/setup/dev-postgres.ps1 -Action stop`, then delete
`.tools\pgsql` and `.tools\pgdata`.

Commands and their output:

```
> pwsh scripts/setup/dev-postgres.ps1 -Action setup
Archive verified (SHA-256 B2A7302ECB78088209EDD96A936EC360FC12C58EC27DC8CC4E8CE5AEFB9F8D3B)
The data directory already exists; keeping it.
PostgreSQL is running on 127.0.0.1:54329
Created database securec_test
Created database securec_dev
Created database securec_load
Databases securec_test, securec_dev and securec_load are ready.

> psql ... -c "select version()" -c "show listen_addresses" -c "show port" -c "show password_encryption"
PostgreSQL 18.1 on x86_64-windows, compiled by msvc-19.44.35219, 64-bit
127.0.0.1
54329
scram-sha-256
```

("The data directory already exists" because the first attempt had created it
and then hung; see defect T1 below.)

## 2. The thirteen steps

| # | Step | Result | Evidence |
| --- | --- | --- | --- |
| 1 | Start the development instance | **Passed** | Section 1 |
| 2 | Isolated development and test databases | **Passed** | `securec_dev`, `securec_test`, `securec_load`, owned by a role that exists only in this instance |
| 3 | Configure the backend for PostgreSQL | **Passed** | `SECUREC_DATABASE_URL` (the suites take it from `SECUREC_TEST_DATABASE_URL`); nothing else changes |
| 4 | Apply every migration | **Passed** | `python -m app.cli migrate` builds the schema before every process test (there is one migration, `0001_initial_schema`); `test_postgres_migration_and_append_only_triggers` upgrades, compares the result with the models (no difference), and downgrades to nothing |
| 5 | The previously skipped test | **Passed** | `tests/test_migrations.py::test_postgres_migration_and_append_only_triggers`, at the first run |
| 6 | All backend tests on PostgreSQL | **Passed**: 221 passed, 2 skipped | Section 3 |
| 7 | Unique constraints, transactions, row locks | **Passed** | Section 4, group "the database itself" |
| 8 | Concurrent session creation | **Passed** after a fix | Section 4, defect D1 |
| 9 | Concurrent saves, revisions preserved | **Passed** (and a fix on the compile path) | Section 4, defect D2 |
| 10 | Simultaneous manual and automatic finalisation | **Passed** after a fix | Section 4, defect D3 |
| 11 | Database restart and application recovery | **Passed** after a fix | Section 5, defect D4 |
| 12 | Data persistence | **Passed** | Section 5 |
| 13 | Backup and restoration with synthetic records | **Passed** for the dump and restore commands; the backup *scripts* themselves have not run | Section 6 |

## 3. The backend suite on PostgreSQL

```
$env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url)
cd services/backend
..\..\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -rs --durations=5
```

| Run | Result | Log |
| --- | --- | --- |
| First, before any change | 220 passed, **1 failed**, 2 skipped in 366 s | `docs/evidence/postgresql/backend-suite-first-run.txt` |
| After the changes of this cycle | **221 passed, 2 skipped** in 302 s | `docs/evidence/postgresql/backend-suite.txt` |

The failure was in a test, not in the product:
`test_production_refuses_unsafe_configuration` expected the "must be
PostgreSQL" complaint from a configuration that, on this run, had been given a
PostgreSQL address by the environment. The test now names SQLite explicitly.

The two skipped tests exist only for SQLite: the SQLite half of the migration
test, and the test of the SQLite transaction queue. Each has a PostgreSQL
counterpart that ran.

The same suite on SQLite is unchanged by this cycle's fixes (re-run after
them: all passed, 1 skipped, as at the baseline).

This suite shows that the logic is right on PostgreSQL when requests arrive one
at a time. It cannot show what happens when they arrive together, because it
drives the application in-process, one request after another. That is what the
next section is for.

## 4. Real processes, simultaneous requests

`tests/production` starts the backend the way production runs it: N API
processes with the scheduler off, one scheduler process, the worker listener in
its own process, all on one PostgreSQL database whose schema is built by the
migration. A request goes to the next API process in turn, so consecutive
requests of one student reach different processes. Requests that must collide
are released by a barrier at the same instant. After each test the database is
read directly, and any error logged by any server process fails the test even
if every response looked right.

Every test in `test_concurrency.py` runs against **1, 2 and 4** API processes.

```
$env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url -Database securec_dev)
.venv\Scripts\python.exe -m pytest tests/production --rootdir tests/production -p no:cacheprovider -v -rs
    50 passed, 4 skipped in 360.66s        (log: docs/evidence/postgresql/production-tests.txt)
```

The 4 skipped need a real Redis server (`docs/REDIS_VALIDATION.md`).

| Group | Test (each on 1, 2 and 4 processes) | What it establishes |
| --- | --- | --- |
| Entering | `test_simultaneous_first_joins_create_exactly_one_session` | 6 students each send 8 joins at once: all answered 200 with one session each; one row per student |
| | `test_one_credential_presented_by_two_devices_at_once_is_bound_to_one` | One device wins; every attempt from the other is refused 403 |
| | `test_a_second_instance_cannot_take_over_a_session_in_use` | Six simultaneous attempts from another instance: all 409; the session stays bound |
| | `test_starting_the_examination_from_several_places_at_once_starts_it_once` | One 200, three 409; one start per session; one deadline |
| | `test_a_start_that_waited_behind_another_does_not_start_the_examination_again` | Two starts held behind a row lock: the second is refused once it gets the lock |
| Saving | `test_concurrent_saves_keep_every_acknowledged_revision` | 6 students, 33 saves each, out of order and with repeats, 48 at a time: the database holds exactly the acknowledged revisions, and the newest is the highest number |
| | `test_saving_and_running_the_same_revision_at_once` | A save and three copies of one run request together: one revision, one job, no error |
| | `test_the_same_event_reported_several_times_at_once_is_recorded_once` | Six copies: one row |
| Finalising | `test_simultaneous_final_submissions_produce_one_submission` | A double click and a second window, 5 submissions per student at once: one submission, one receipt, the final sources stored |
| | `test_submission_racing_staff_finalisation_and_the_end_of_the_examination` | Every student submits while staff finalise each session and end the examination: no error; one submission per session, never a second that supersedes it; the student holds the receipt of the one kept |
| | `test_a_finalisation_that_waited_behind_another_does_not_finalise_again` | Two finalisations held behind a row lock: 200 and 409, one submission |
| | `test_the_deadline_sweeper_racing_manual_submission` | Ten students submit within a second either side of the moment the sweeper (another process) acts: one submission each, manual or automatic, one ending per session |
| The job queue | `test_each_queued_job_goes_to_exactly_one_worker` | Six workers on two worker listeners drain twelve jobs: none handed out twice; a second or a foreign answer is refused |
| The database itself | `test_a_request_waits_for_a_row_lock_and_then_succeeds` | A save waits for a lock held elsewhere and completes when it is released |
| | `test_the_migrated_schema_refuses_duplicates_and_changes_to_evidence` | Direct inserts of a second session, a duplicate revision, a second current submission and a duplicate event are refused by the named constraints; updating or deleting audit rows and updating events is refused by the triggers |

### Defects this found

All four are in the product and none can occur on SQLite, which runs one
transaction at a time. The first complete run on 1 and 2 processes, before any
fix: **5 failed, 20 passed, 7 errors**
(`docs/evidence/postgresql/concurrency-tests-before-fixes.txt`).

**D1. Simultaneous first joins returned HTTP 500.** Two joins by one student
(a double click, a client retry, two windows) both found no session and both
inserted one. The unique constraint stopped the duplicate, so no second session
ever existed, but the loser was answered "An unexpected error occurred". It
happened with a single API process too. *Fix:* a join first locks the student's
registration row, which always exists; the second join waits and then finds the
session the first created (`sessions.join`).

**D2. A compile or run colliding with a save, or with its own retry, returned
HTTP 500.** The compile path stored a revision and looked for an existing job
without holding the session's lock (`uq_code_revisions_session_id`,
`uq_compilation_jobs_user_id` violations). *Fix:* compile and run take the
session row lock as a save does; because the save is committed first, on
purpose, the lock is taken again before the job is queued and the earlier
checks are repeated (`jobs.create_interactive_job`).

**D3. Ending an examination while students submitted deadlocked.** "End" locks
the examination row and then every session row. A submission locks its session
row and then inserts rows that refer to the examination, which needs a
key-share lock on the examination row. `FOR UPDATE` conflicts with that lock,
so each waited for the other until PostgreSQL killed one
(`deadlock detected ... while locking tuple in relation "examination_sessions"`);
the instructor's "End examination" failed with a 500. *Fix:* every row lock is
now `FOR NO KEY UPDATE`, which excludes other writers of the row but not
inserts that refer to it, taken through one helper (`app.db.locked`); the
helper also re-reads the row after the wait; and operations that lock many
sessions lock them in a fixed order.

**D4. With the database down, every request hung for 130 seconds.** See
section 5.

Also found and fixed, in tools rather than the product:

- **T1.** `dev-postgres.ps1` never returned after starting the server: run
  through a pipeline, `pg_ctl`'s child inherits the pipe and holds it open.
- **T2.** `tests/security/mutation_check.py` rewrote line endings of the files
  it restored.

One suspicion that turned out to be unfounded, recorded so that it is not
looked for again: a second "start examination" that had waited for the row lock
was expected to act on what it had read before waiting. It does not, on this
path, because nothing keeps the first-read object alive and the locked read
loads a fresh one. The staff finalisation path does keep it alive, and there
the re-read (`populate_existing`) is what prevents a second submission.

### Do these tests have teeth?

`tests/production/mutation_check.py` removes each fix in turn, runs the test
meant to notice, and restores the file:

```
CAUGHT a locked row is read again after the wait (populate_existing)
CAUGHT row locks do not block inserts that refer to the row (FOR NO KEY UPDATE)
CAUGHT a student's joins queue on the registration row
CAUGHT a compile takes the session lock, like a save
4/4 mutations caught
```

## 5. Restarts and persistence

`tests/production/test_recovery.py`, each test with its own processes
(5 passed; part of the 50 above).

**The database restarts under a running examination**
(`test_the_database_restarting_loses_nothing_and_needs_no_application_restart`).
Six students are writing; PostgreSQL is stopped with `pg_ctl -m fast stop`.
While it is down: `/health` answers 200; `/health/ready` answers 503 naming the
database; heartbeats and saves are answered `503 DATABASE_UNAVAILABLE` with
`Retry-After`, all within 15 seconds. PostgreSQL is started again: the same
server processes (same process ids) serve requests again without being
restarted; every revision acknowledged before the outage is still the latest;
the saves that were refused are accepted when the client sends them again;
no deadline moved; all six submit.

This test first failed, and measurement showed why
(**defect D4**): with PostgreSQL stopped, a heartbeat took **130.1 s** to be
answered and `/health/ready` did not answer within 150 s. The driver waits 130
seconds for a connection by default, and each waiting request holds one of the
application's 40 worker threads. In an outage the whole API would have stopped
answering within seconds, and a health check would have hung instead of
failing. *Fix:* a connection time-out (5 s by default,
`SECUREC_DB_CONNECT_TIMEOUT_SECONDS`); the readiness check no longer asks a
database it already knows is down for the worker list; a database error is
answered 503 with `Retry-After`, not 500. After the fix the test's bound of 15 s
for the readiness check and for twelve simultaneous requests is met. (On Linux
a refused connection fails at once; the time-out matters there when the
database host is unreachable rather than refusing.)

**A request stuck behind a lock is answered, not left hanging**
(`test_a_request_stuck_behind_a_row_lock_is_answered_instead_of_hanging`).
Related hardening added with D4: `lock_timeout` (20 s by default,
`SECUREC_DB_LOCK_TIMEOUT_SECONDS`) and `idle_in_transaction_session_timeout`
(120 s, `SECUREC_DB_IDLE_IN_TRANSACTION_TIMEOUT_SECONDS`). With the time-out
set to 2 s and the session row locked from outside, a save is answered 503 after
about 2 s and succeeds when retried after the lock is gone.

**The application is killed under a running examination**
(`test_killed_application_processes_come_back_with_sessions_time_and_code_intact`).
Every server process is killed without warning. New processes on the same
database serve the same students with the same tokens: sessions are active,
saved code is the latest, deadlines are identical (the clock did not restart),
new saves and the final submissions work.

**Three schedulers at a real deadline**
(`test_three_schedulers_finalise_each_session_once_at_a_real_deadline`). A
one-minute examination runs to its real deadline with three scheduler
processes sweeping (production runs one; this is the worst case of running more
by mistake). Each of eight sessions is auto-submitted exactly once, with one
submission holding the last saved code and one evaluation job per answered
file, and no scheduler logged an error.

## 6. Backup and restoration

`test_a_backup_restores_to_an_identical_working_database`, with synthetic
records only: an examination with four students, saved revisions, two final
submissions, two students still writing, and audited staff actions.

1. `pg_dump --format=custom --no-owner --no-privileges` of the database.
2. A new empty database; `pg_restore --no-owner --no-privileges --exit-on-error
   --single-transaction` into it.
3. **Every table** (37 and `alembic_version`) has the same number of rows and
   the same content hash in the copy as in the original.
4. The copy has the append-only triggers (an update of `audit_logs` is refused)
   and the partial unique index on current submissions.
5. A backend started on the copy serves it: staff see the submitted files, a
   student who had submitted gets the same receipt, a student who was still
   writing sends a heartbeat, saves, and submits.

**What this does and does not cover.** It establishes that a dump made with
these options restores to an identical, working database on PostgreSQL 18.1.
`infrastructure/backup/backup.sh` and `restore.sh` wrap the same two programs
in a container and add checksums, retention and a rename of databases; **those
scripts have never run** (no container host), and their options are compared
with the ones tested here in `docs/DEPLOYMENT_VALIDATION.md`. Restoring across
PostgreSQL versions, and restoring a backup onto a different host, are not
tested.

## 7. What is still not known about PostgreSQL

- **Linux.** Everything here ran on the Windows build. Locking and transaction
  behaviour are the same code in PostgreSQL; file system, memory and
  connection behaviour differ. Re-run both suites on the production host; the
  commands above work unchanged apart from the address.
- **The deployment.** The official container image, its configuration, the
  volume and the connection limits in `docker-compose.prod.yml` have not run.
- **Capacity.** See `docs/PRODUCTION_LOAD_TEST_REPORT.md`; measured on this
  machine only.
- **High availability.** One database, no replica, no fail-over. A database
  restart interrupts the examination for its duration; work is kept by the
  clients and nothing acknowledged is lost (section 5).
- **Version.** 18.1 only.
- **Long transactions under load.** The lock time-out converts an indefinite
  wait into a 503 after 20 s. Whether 20 s is the right value for "End
  examination" with several hundred open sessions has not been measured under
  load on a slow disk.

## 8. Running it again

```powershell
pwsh scripts/setup/dev-postgres.ps1 -Action start

# the backend suite
$env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url)
cd services/backend; ..\..\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -rs; cd ..\..

# real processes (use a different database: this set restarts PostgreSQL, so run nothing else on it meanwhile)
$env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url -Database securec_dev)
.venv\Scripts\python.exe -m pytest tests/production --rootdir tests/production -p no:cacheprovider -v -rs
.venv\Scripts\python.exe tests/production/mutation_check.py

pwsh scripts/setup/dev-postgres.ps1 -Action stop
```

On another PostgreSQL (the production host, for instance) set
`SECUREC_TEST_DATABASE_URL` to a database **kept for tests: it is emptied**.
The restart and backup tests need `SECUREC_TEST_PG_BIN` (the directory of
`pg_dump`) and, for the restart test, `SECUREC_TEST_PG_DATA`; without them
those tests are skipped and say so.
