# Backup and recovery

What to back up, how the provided scripts work, how to rehearse a restore, and what to do when
something fails during a live examination.

> **Run once, with synthetic records, in a validation environment.** On 2026-11-26
> `infrastructure/backup/backup.sh` and `restore.sh` were run against the deployed stack in a
> virtual machine (PostgreSQL 18 in its container): a backup, three refusals (no confirmation, a
> checksum mismatch, a truncated dump, which failed before the database was touched) and a
> restore, after which the record written before the backup was present, the one written after
> it absent, and the replaced database kept. The same run killed the API and the database and
> stopped Redis and watched the stack recover. [DEPLOYMENT_VALIDATION.md](DEPLOYMENT_VALIDATION.md)
> has the observations. **Not exercised:** a restore while an examination is running (the branch
> that holds the scheduler back), a database of realistic size, real data, and any outage during
> a real examination. Rehearse every procedure here on your own hosts before you depend on it:
> `scripts/deploy/validate-deployment.sh --allow-destructive` runs the backup and the restore
> with synthetic records on a scratch host.

Contents

1. [What holds data](#1-what-holds-data)
2. [What must be backed up](#2-what-must-be-backed-up)
3. [Recovery objectives](#3-recovery-objectives)
4. [The backup script](#4-the-backup-script)
5. [The restore script and the restore drill](#5-the-restore-script-and-the-restore-drill)
6. [Failures during a live examination](#6-failures-during-a-live-examination)
7. [Restoring during or after an examination](#7-restoring-during-or-after-an-examination)
8. [Retention](#8-retention)

---

## 1. What holds data

| Place | Holds | Durable |
| --- | --- | --- |
| PostgreSQL (`db`, volume `db-data`) | Everything authoritative: accounts, examinations, rosters, questions and test cases, sessions and their deadlines, every saved code revision, the compile-job queue and results, security events and incidents, the audit log, submissions and receipts | Yes; the only durable store on the server |
| Redis | Rate-limit counters and in-flight publish/subscribe messages | No; persistence is switched off on purpose |
| API, scheduler, internal API containers | Nothing; read-only file systems | No |
| Execution worker VM | Nothing between jobs; sandbox boxes live in memory | No |
| Admin portal container | Static files rebuilt from the repository | No |
| Each student laptop | A recovery copy of that student's own code and unsent events, inside the client's user-data folder; encrypted with the operating system's credential storage where available | Until synchronised; outside the institution's control |

Sessions, deadlines and state transitions are rows in the database, not memory in a process. That is
what makes a restart of any server process survivable (section 6).

## 2. What must be backed up

| Item | Why | How |
| --- | --- | --- |
| The PostgreSQL database | It is the examination record | `backup.sh` (section 4), plus whatever continuous protection your recovery objective needs (section 3) |
| `.env` on the server host and on each worker host | `POSTGRES_PASSWORD`, `SECUREC_WORKER_TOKEN`, `SECUREC_SECRET_KEY`, identity-provider secret; the worker's name and address settings | Your secrets store. Never beside the database dumps unencrypted |
| TLS certificates and keys (`infrastructure/nginx/certs/`) | The service cannot start without them | Your certificate management |
| Local edits to `infrastructure/nginx/nginx.conf` and the Compose files | Worker address restriction, limits, pool sizes | Version control (a private repository) |
| The exact source revision deployed, and the installers you distributed with their checksums | To rebuild the same server and to verify a student's client | Tagged release in a private repository; institution-controlled storage |
| The provisioning file used for the installers (`securec.config.json`) | Reproducible client builds | With the release |

Not needed: Redis, the worker VM, container images (rebuildable), Prometheus data.

About the secrets: `SECUREC_SECRET_KEY` signs access tokens only. If it is lost and replaced,
signed-in users obtain new access tokens with their refresh tokens (which are stored, hashed, in the
database) and carry on; nothing in the database becomes unreadable. Losing `POSTGRES_PASSWORD` is
recoverable by an administrator of the database. A leaked `SECUREC_WORKER_TOKEN` must be replaced on
the server and every worker.

A database dump contains student work, personal data, password hashes and incident records. Encrypt
it at rest, restrict who can read the backup directory (the script creates files with mode 600), and
keep a copy off the server host. The script does not encrypt and does not copy off-host.

## 3. Recovery objectives

The institution must set these; the software does not choose them for you.

| Question | Guidance |
| --- | --- |
| **RPO**: how much recorded work may be lost | `backup.sh` produces a point-in-time dump, so the RPO it gives is the interval between runs. Outside examinations a daily dump is usually acceptable. **During an examination a dump every few minutes is still not zero**: anything submitted after the last dump would be lost by a restore (section 7). If that is unacceptable, add PostgreSQL's own continuous protection (write-ahead-log archiving or a streaming replica). Neither is configured or provided here |
| **RTO**: how long the service may be down | Decide before the first examination, per failure type (process, host, database). It determines whether you need a standby host. Whatever the number, pair it with a paper fallback and a rule for when the examination is abandoned or rescheduled |
| Who decides during an examination | Name the person who may pause, extend, cancel or move to paper. Write it in [EXAM_DAY_CHECKLIST.md](EXAM_DAY_CHECKLIST.md) |
| How long backups are kept | Must not exceed your data-retention commitments (section 8) |

A reasonable starting schedule to adapt: a dump every night; an extra dump immediately before each
examination starts and immediately after it ends; dumps at a short interval while an examination is
running, sized so that a dump finishes well inside the interval; one verified off-host copy per day.

## 4. The backup script

```sh
./infrastructure/backup/backup.sh /srv/securec-backups
RETENTION_DAYS=14 ./infrastructure/backup/backup.sh /srv/securec-backups
```

Run it from the repository root on the server host, with the production stack up. It:

1. runs `pg_dump` inside the `db` container (custom format, which is compressed) and writes
   `securec-<UTC timestamp>.dump.partial` in the target directory. If the script stops for any
   reason, the partial file is removed;
2. reads the **whole** dump back with `pg_restore --file=/dev/null`, which converts the archive to
   SQL and discards the result. That reads and decompresses every data block, so a truncated or
   damaged dump stops the script here. (Listing the archive with `pg_restore --list`, which an
   earlier version did, reads only the table of contents at the front of the file.) This is still
   not a restore: only the restore drill in section 5 proves that a dump can be restored;
3. renames it to `securec-<UTC timestamp>.dump` and writes `securec-<UTC timestamp>.dump.sha256`
   beside it. The checksum file names the dump without a directory, so the two files can be copied
   to another host and still verify with `sha256sum --check`;
4. only then deletes dumps, checksum files and stale partial files in that directory older than
   `RETENTION_DAYS` (default 30). When a backup fails, nothing is deleted.

The two database commands it runs, inside the `db` container through `docker compose exec -T db`:

```sh
pg_dump --username securec --dbname securec --format custom --no-owner   > securec-<time>.dump.partial
pg_restore --file=/dev/null                                              < securec-<time>.dump.partial
```

(`--no-owner` has no effect on a custom-format archive; ownership is dropped by the same option of
`pg_restore` at restore time. It is there so that both commands read alike.)

| Variable | Default | Meaning |
| --- | --- | --- |
| `RETENTION_DAYS` | `30` | Days to keep dumps. A whole number; anything else stops the script before it does anything |
| `SECUREC_ENV_FILE` | `.env` | The Compose environment file |
| `SECUREC_COMPOSE_FILE` | `infrastructure/deployment/docker-compose.prod.yml` | The Compose file |
| `SECUREC_COMPOSE_PROJECT` | the `name:` in the Compose file | The Compose project; the validation script uses it to point the scripts at its own throw-away project |

It takes no lock that blocks the application; `pg_dump` reads a consistent snapshot. It does add
load, and reading the dump back roughly doubles the time a backup takes, so measure how long a
backup takes on your data before choosing an interval during examinations.

Scheduling is yours to set up. An example cron entry, to adapt:

```
15 2 * * *  cd /srv/securec && ./infrastructure/backup/backup.sh /srv/securec-backups >> /var/log/securec-backup.log 2>&1
```

Monitor it: alert when the newest file in the backup directory is older than expected, and when the
script exits non-zero. A backup job that fails silently is the common way to have no backup.

## 5. The restore script and the restore drill

```sh
./infrastructure/backup/restore.sh /srv/securec-backups/securec-20270115T101500Z.dump
```

**It replaces the database the application uses.** Run it from the repository root on the server
host. It never restores into the live database: it restores into a new, empty one and swaps the two
names only when the restore has succeeded. Until that swap the current database is not touched, so
a restore that fails (a damaged dump, a full disk, the wrong file) leaves the service as it was.

Checks that change nothing:

1. verifies the checksum if the `.sha256` file is beside the dump, by comparing the digests (and
   warns if there is no checksum file);
2. checks that the `db` service accepts connections;
3. counts the examinations that are `ACTIVE` or `PAUSED`. It refuses to continue while there is one,
   **and also when it cannot find out** (it reports `UNABLE_TO_VERIFY`), unless `FORCE=1` is set. A
   database that has never been migrated has no examinations and counts as none;
4. asks you to type `RESTORE`. Without a terminal it refuses, unless `RESTORE_CONFIRM=RESTORE` is
   set.

Then:

5. stops `api`, `scheduler` and `internal`, the services that write to the database;
6. creates an empty database `securec_restore` (discarding one left by an earlier failed attempt)
   and restores the dump into it with `pg_restore --no-owner --exit-on-error`. If this fails, the
   scratch database is dropped, the services that were running are started again, and the script
   ends with an error. Nothing else has changed;
7. checks that the restored data has a schema revision (`alembic_version`), so that a file that is
   not a SecureC Exam backup is never swapped in;
8. disconnects whatever is still connected and renames, in one transaction,
   `securec` to `securec_replaced_<UTC time>` and `securec_restore` to `securec`;
9. runs `python -m app.cli migrate` in a one-off container, so a dump from an older version is
   brought to the current schema before any service uses it;
10. starts `api` and `internal`. It starts the **scheduler only when the restored data has no
    `ACTIVE` examination**: a scheduler that starts after deadlines have passed submits those
    sessions within about a second (section 6). Otherwise it prints how to start it once you have
    paused the examination and given time back. `START_SCHEDULER=yes` or `no` overrides the choice.

**The replaced database is kept**, under the name the script prints. That is what lets you go back,
and what you would examine after a restore that turns out to be the wrong one. It holds personal
data and takes disk space: drop it, with the command the script prints, once the restore has been
accepted, and count it when you honour a deletion request (section 8). The server needs free disk
space for a second copy of the database while both exist.

The database commands it runs, inside the `db` container through `docker compose exec -T db`
(`<stamp>` is the UTC time in lower case, for example `20270115t101500z`):

```sh
pg_isready --username securec --dbname postgres --quiet
# every psql below: --username securec --no-psqlrc --quiet --tuples-only --no-align --set ON_ERROR_STOP=1
psql --dbname postgres --command "SELECT count(*) FROM pg_database WHERE datname = 'securec'"
psql --dbname securec  --command "SELECT to_regclass('public.examinations') IS NOT NULL"
psql --dbname securec  --command "SELECT count(*) FROM examinations WHERE status IN ('ACTIVE','PAUSED')"
psql --dbname postgres --command "DROP DATABASE IF EXISTS securec_restore WITH (FORCE)"
psql --dbname postgres --command "CREATE DATABASE securec_restore TEMPLATE template0"
pg_restore --username securec --dbname securec_restore --no-owner --exit-on-error < securec-<time>.dump
psql --dbname securec_restore --command "SELECT version_num FROM alembic_version"
psql --dbname postgres --single-transaction \
     --command "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname IN ('securec', 'securec_restore') AND pid <> pg_backend_pid()" \
     --command "ALTER DATABASE securec RENAME TO securec_replaced_<stamp>" \
     --command "ALTER DATABASE securec_restore RENAME TO securec"
psql --dbname securec  --command "SELECT count(*) FROM examinations WHERE status = 'ACTIVE'"
```

| Variable | Default | Meaning |
| --- | --- | --- |
| `FORCE` | unset | `1`: restore although an examination is `ACTIVE` or `PAUSED`, or although that could not be determined |
| `RESTORE_CONFIRM` | unset | `RESTORE`: answer the confirmation without a terminal |
| `START_SCHEDULER` | `auto` | `auto`: start the scheduler only when the restored data has no `ACTIVE` examination. `yes` or `no`: always or never |
| `SECUREC_ENV_FILE`, `SECUREC_COMPOSE_FILE`, `SECUREC_COMPOSE_PROJECT` | as for `backup.sh` | As for `backup.sh` |

If the script fails **after** the swap (during the migration, or when starting the services), it
says so: `securec` then holds the restored data, the previous database exists under its new name,
and `api`, `scheduler` and `internal` are stopped. Fix the cause and finish by hand (migrate, start
`api` and `internal`, then the scheduler), or swap the names back with two `ALTER DATABASE ...
RENAME TO` statements issued from the `postgres` database while those services are stopped.

### Restore drill

Do this before go-live and at a regular interval afterwards (each term is a sensible minimum). A
backup that has never been restored is an assumption.

1. On a **scratch host**, never the production one, bring up the production stack from the same
   source revision with its own throw-away `.env`.
2. Copy the newest dump and its `.sha256` file to the scratch host.
3. Run `restore.sh` there. Time it; that time is part of your RTO. Note how much disk the restore
   needed: the replaced database is kept beside the restored one until you drop it.
4. Verify:
   - `https://<scratch host>/api/v1/health/ready` reports `database: ok`;
   - an administrator can sign in with a production account;
   - a finished examination shows the expected number of submissions, a submission's code opens, and
     its receipt code matches one a student was given;
   - the audit log's newest entry is close to the time of the dump;
   - row counts for `submissions`, `code_revisions`, `security_events` and `audit_logs` match what
     the production database held at the time of the dump.
5. Destroy the scratch databases (the restored one and the one the script kept as
   `securec_replaced_<time>`) and their volume afterwards; they contain real personal data.
6. Record the date, the dump used, the duration and any problem.

A drill with synthetic records only, which needs no production data, is part of
`scripts/deploy/validate-deployment.sh --allow-destructive`: it writes a record, takes a backup with
`backup.sh`, writes a second record, checks that `restore.sh` refuses without a confirmation and
fails safely on a damaged dump, restores, and then checks that the first record is present, the
second absent, and the replaced database kept. It does not replace the drill above, which uses your
data and your sizes.

## 6. Failures during a live examination

General rules for staff: tell students to **leave the client open and not restart their laptops**;
note the time the problem started and ended; do not restore a backup as a first reaction.

### What the design guarantees, and what it does not

- A session's state and deadline are stored in the database when they change. Restarting a server
  process loses no session.
- Every accepted autosave is a row. Unsaved keystrokes exist only on the student's laptop, where the
  client keeps a local recovery copy and sends unsynchronised revisions when the connection
  returns.
- **Time lost to an outage is not given back automatically.** A deadline is a stored instant.
  Staff give time back by pausing the examination (the paused duration is added to every running
  session's deadline on resume) or by granting an extension to individual students.
- The deadline sweeper only acts while an examination is `ACTIVE`. A paused examination is never
  auto-submitted.

### API process or container restarts

Clients see failed requests and a dropped WebSocket, retry with back-off and reconnect. The
dashboard reconnects and reloads its snapshot. No staff action is needed beyond watching for
students who do not come back.

### The whole server host restarts, or the outage lasts minutes

If the scheduler starts while deadlines have already passed, it auto-submits those sessions within
about a second, using the last code the server holds. To avoid that when an outage has eaten into
examination time:

1. Start everything **except** the scheduler:
   `docker compose --env-file .env -f infrastructure/deployment/docker-compose.prod.yml up -d db redis api internal admin-web proxy`
2. In the portal, **pause** the examination.
3. Decide how much time to give back. Grant extensions for it (extensions are per student), or keep
   the examination paused for as long as you want to add for everyone.
4. Start the scheduler: `... up -d scheduler`.
5. **Resume** the examination. Deadlines are recalculated and pushed to connected clients.
6. Record the outage, the decision and who took it. The pause, the extensions and the resume are in
   the audit log.

When the server returns, students whose client stayed open are picked up again automatically: a
session that was marked temporarily disconnected returns to active on the next heartbeat from the
same application instance, and the offline duration is recorded for staff. A network interruption is
not treated as misconduct.

### A student's client or laptop restarts

The server notices the new launch. Depending on the examination's policy the same installation
either resumes by itself or the session waits in *recovery pending* until an invigilator approves it
in the portal. A different device is refused while the original one is still sending heartbeats and
otherwise also waits for approval. The student's code is restored from the server's last revision
and the local recovery copy. See [INVIGILATOR_GUIDE.md](INVIGILATOR_GUIDE.md).

### The execution worker or its VM fails

Compiling and running stop; **saving and submitting do not depend on a worker**. Jobs a dead worker
had claimed are re-queued or failed by the scheduler after
`SECUREC_JOB_RUNNING_TIMEOUT_SECONDS`. Tell students to keep writing. Restart the worker; it
re-runs its self-test before taking jobs, and in production the server hands jobs only to a worker
that reports the `isolate` sandbox and a passed self-test, so do not bring up a substitute worker
with a different sandbox: it will be refused (`403 WORKER_NOT_ACCEPTED`). If no worker can be
restored, the examination can finish without compilation; decide in advance whether that is
acceptable for your course.

### Redis fails

Production configuration requires Redis, but **saving and submitting do not depend on it**. Every
authenticated request is counted by the rate limiter (`app/security/ratelimit.py`); if Redis does
not answer, the limiter logs the error and counts in a per-process in-memory limiter until Redis is
back, and the request goes ahead. While Redis is down:

- limits are counted per API process instead of being shared;
- realtime messages reach only the sockets held by the process that produced them, so invigilators'
  dashboards and pushed compile results lag (clients also poll for results, so none is lost);
- the readiness endpoint reports 503.

Redis holds nothing durable, so the remedy is to restart it (`docker compose ... restart redis`).
Counters start from zero and live updates resume. This behaviour is covered by automated tests
against a fake Redis only; a real outage has not been rehearsed, so include one in your rehearsal.

### The network between the room and the server fails

Clients keep the student's work locally. What the student can do while offline depends on the
examination's offline policy and grace period; see [INSTRUCTOR_GUIDE.md](INSTRUCTOR_GUIDE.md). When
the network returns, clients resynchronise by themselves. Give time back as above.

### The database is lost or corrupted

This is the only case that needs a restore, and during an examination it is the case where a paper
fallback matters. Read section 7 before deciding.

## 7. Restoring during or after an examination

A restore returns the server to the moment of the dump. For an examination that was running after
that moment:

- **Submissions made after the dump no longer exist on the server.** Those sessions are active again
  and the receipt codes those students hold match nothing. This is the serious loss; it is why a
  dump-based RPO must be judged against submissions, not against typing.
- Code revisions saved after the dump are gone from the server. A student whose client is still open
  holds their current code; it reaches the server again with their next save or with their final
  submission, which carries the full final sources. A student who had already closed the client has
  only the local recovery copy on their laptop, if any.
- Refresh tokens issued after the dump are unknown to the restored database. Students and staff
  must sign in again.
- Events, incidents and audit entries after the dump are gone.
- Deadlines return to their values at the dump; extensions and pauses made afterwards must be
  repeated.

Procedure if you must restore while an examination is open:

1. Pause the examination if the server still answers. Tell students to keep their clients open.
2. Take a dump of the damaged database anyway, if it can be read; keep it aside. (`restore.sh` also
   keeps the replaced database on the server under a new name, but a copy off the server is what
   survives a failing disk.)
3. Restore with `FORCE=1`. The script holds the scheduler back by itself: it does not start it when
   the restored data has an `ACTIVE` examination, and says so. `START_SCHEDULER=no` forces that
   whatever the data says. Do not start the scheduler yet.
4. Pause the examination again (the restored state may show it as active), ask students to sign in
   and continue, and wait for clients to resynchronise.
5. Identify students who had submitted after the dump (from invigilators' notes and the receipts
   students hold) and have them submit again from their still-open clients.
6. Give time back, start the scheduler, resume.
7. Write an incident report. Expect to offer a re-sit to anyone whose work could not be recovered.

After an examination has ended, restoring an older dump silently removes later evaluation marks,
incident reviews and audit entries. Restore to a scratch host and copy across what you need instead
of restoring in place.

## 8. Retention

- Data is removed by the application's retention task (`app/services/retention.py`), which the
  scheduler runs daily and an administrator can trigger from the portal
  (`POST /api/v1/admin/retention/run`).
- Two periods apply, counted from the end of an examination. Each is taken from the first of these
  that gives a value: the examination's own policy; the institution setting on the administrator's
  Settings page (`incident_retention_days`, `submission_retention_days`); the environment default.
  - **Monitoring data** (`SECUREC_DEFAULT_INCIDENT_RETENTION_DAYS`, default 180): incident reviews,
    security events, incidents, heartbeats, reported platform capabilities, personal messages and
    warnings sent to a student, assistance requests and preflight waivers. The per-session
    monitoring counters are reset.
  - **Submission data** (`SECUREC_DEFAULT_SUBMISSION_RETENTION_DAYS`, default 365): compile jobs,
    submissions and their files, code revisions and session state history.
- Every purge writes an audit entry (`retention.purge`) with the counts removed. **Audit-log entries
  are never deleted**, by this task or by any other part of the application; decide separately how
  long your institution keeps the audit log and who may read it.
- An administrator can also delete one examination's, or one student's, monitoring or submission
  data on request (`POST /api/v1/admin/data-deletion`). It works only after the examination has
  ended, requires an explicit confirmation, is irreversible, and is audited with the reason given.
- **Backups outlive deletion.** A dump taken before a purge still contains the purged data until
  that dump expires (`RETENTION_DAYS`, default 30 days, in `backup.sh`). State the combined period
  in your privacy notice ([PRIVACY_POLICY_TEMPLATE.md](PRIVACY_POLICY_TEMPLATE.md)), and remember
  off-host copies when honouring a deletion request.
- **So does a database that `restore.sh` kept.** After a restore the previous database stays on the
  server as `securec_replaced_<time>` until someone drops it. The retention task does not look
  inside it. Drop it when the restore has been accepted (section 5).
- After restoring an old dump, run the retention task before returning the system to service, so
  that data already due for deletion does not reappear.

See also [DEPLOYMENT.md](DEPLOYMENT.md) for the stack, [TROUBLESHOOTING.md](TROUBLESHOOTING.md) for
symptoms, and [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) for what has not been tested.
