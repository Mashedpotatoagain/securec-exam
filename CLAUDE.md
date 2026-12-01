# CLAUDE.md

Guidance for an AI assistant (or a new developer) working in this repository.

## What this is

SecureC Exam: a supervised C programming examination system for student-owned
laptops. Four deployable parts and two shared packages:

- `services/backend`: FastAPI + SQLAlchemy (sync). The only authority.
- `services/execution-worker`: pulls compile/run jobs, runs them in a sandbox.
- `apps/student-desktop`: Electron + React client. **Untrusted by design.**
- `apps/admin-web`: React staff portal.
- `packages/shared-types`, `packages/shared-validation`: TypeScript shared by both clients.

Start with `README.md`, then `docs/ARCHITECTURE.md`, `docs/SECURITY_MODEL.md`
and `ARCHITECTURAL_DECISIONS.md`. `PRODUCTION_READINESS.md` says what stands
between the current state and a graded examination, gate by gate.

## Rules that are not negotiable

1. **The client is untrusted.** Access, deadlines, finalisation and every
   authorisation decision are made on the server. Never move one to a client.
2. **Hidden test inputs and expected outputs never go to a student client.**
3. **Student code runs only on the execution worker**, never on the API server
   and never on a student's laptop. The development runner has no isolation and
   must stay refused in production.
4. **Say what is true.** Every protection is "prevented", "detected" or "not
   supported". A check that cannot be determined reports `UNABLE_TO_VERIFY`,
   never a pass. Do not write "verified" for anything that was not run; say
   where it was run.
5. **Privacy limits.** No keylogging, screenshots, camera, microphone, file or
   browser-history scanning, clipboard reading, or process inventory sent to the
   server. Event payloads carry lengths and labels, not content. Nothing
   persistent on the student's machine; nothing running after the examination.
6. **Never leave a student locked in.** Examination mode must be released on
   every exit path, including crashes.
7. **Automatic finalisation needs a CONFIRMED condition.** Anything less is a
   suspension for a person to review. Advisory categories never enforce.
8. **Evidence is append-only.** Audit entries are never updated or deleted;
   events and reviews are never updated.
9. **Do not weaken a security check to make a test pass.** Fix the code or the
   test's setup.
10. **No secrets in source.** Production refuses default secrets, demonstration
    mode and SQLite.

## Working here

Environment (Windows is the verified path; see `docs/DEVELOPMENT_SETUP.md`):

```powershell
pwsh scripts/setup/setup-dev.ps1
pwsh scripts/testing/run-all-tests.ps1            # everything, sequentially
```

Individual suites:

```powershell
# backend (from services/backend)
..\..\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
..\..\.venv\Scripts\python.exe -m ruff check app tests
# worker (from services/execution-worker)
..\..\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
# backend + worker (from the repository root)
.venv\Scripts\python.exe -m pytest tests/integration -p no:cacheprovider
# clients
npm run typecheck -w @securec/student-desktop ; npm test -w @securec/student-desktop
npm run typecheck -w @securec/admin-web       ; npm test -w @securec/admin-web
# end-to-end (each starts its own server; do not run two at once)
cd apps/student-desktop ; npm run build ; npx playwright test
cd apps/admin-web ; npx playwright test
# do the security tests have teeth?
.venv\Scripts\python.exe tests/security/mutation_check.py
# deployment files (reads them; runs nothing) and the pilot material
.venv\Scripts\python.exe -m pytest tests/deployment -p no:cacheprovider
.venv\Scripts\python.exe scripts/pilot/verify_pilot_data.py
```

On PostgreSQL (a private instance under `.tools`, loopback only, no service):

```powershell
pwsh scripts/setup/dev-postgres.ps1 -Action start      # -Action setup the first time
# the backend suite on PostgreSQL
$env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url)
cd services/backend ; ..\..\.venv\Scripts\python.exe -m pytest -p no:cacheprovider ; cd ..\..
# real server processes, truly simultaneous requests, restarts, backup and restore
$env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url -Database securec_dev)
.venv\Scripts\python.exe -m pytest tests/production --rootdir tests/production -p no:cacheprovider -rs
.venv\Scripts\python.exe tests/production/mutation_check.py
# load: experiments E1 to E8 and friends
pwsh tests/load/run_experiments.ps1 -DatabaseUrl (pwsh scripts/setup/dev-postgres.ps1 -Action url -Database securec_load)
```

`tests/production` restarts that PostgreSQL instance, and every database named
in these commands is emptied: never run two of them at once, and never point
them at a database you want to keep.

On an Ubuntu host, without root (PostgreSQL and a real Redis, loopback only):

```sh
scripts/setup/dev-linux-services.sh setup      # once; then: start | stop | status
python3 -m venv .venv && .venv/bin/pip install -r services/backend/requirements-dev.txt -r services/execution-worker/requirements.txt
eval "$(scripts/setup/dev-linux-services.sh env securec_dev)"    # database, Redis and the commands the outage tests use
.venv/bin/python -m pytest tests/production --rootdir tests/production -p no:cacheprovider -rs   # 55 tests, none skipped
bash tests/load/run_experiments.sh --python .venv/bin/python     # database from: env securec_load
```

The sandbox and the container deployment need root and a host that may be
reconfigured. `scripts/sandbox/dev-vm.sh` makes a throwaway Ubuntu virtual
machine on an Ubuntu host with KVM, without root on that host; inside it,
`scripts/sandbox/setup-worker-host.sh` and `run-sandbox-validation.sh` (the
sandbox), or `scripts/deploy/install-docker.sh`, `validate-deployment.sh` and
`validate-worker.sh` (the deployment). `docs/SANDBOX_VALIDATION.md` and
`docs/DEPLOYMENT_VALIDATION.md` give the sequence.

After changing models: update `services/backend/migrations/versions/` and run
`python scripts/docs/generate_schema_doc.py`. After changing the API: run
`python -m app.cli export-openapi ../../docs/openapi.json` from
`services/backend`, and update `docs/API_DOCUMENTATION.md`.

## Conventions

- **Backend.** Sync route handlers and sync SQLAlchemy sessions. Routes are thin;
  logic lives in `app/services/`. State changes go through
  `services/state_machine.py` under `lock_session`. Staff endpoints call
  `exam_access(...)` and, when a specific student is involved,
  `access.require_group(...)`; list endpoints filter by `access.group_id`.
  Errors are `ApiError` with a stable code. Do not do slow work (password
  hashing, compression of large inputs) inside an open transaction. A
  dependency that touches the database must end its transaction before it
  returns (`get_principal` commits): the framework runs dependencies and the
  endpoint as separate steps on a limited thread pool, and a transaction held
  between them deadlocks the pool under load.
- **Row locks.** Never call `with_for_update()`. Use `app.db.locked(select(...))`:
  it takes `FOR NO KEY UPDATE` (plain `FOR UPDATE` deadlocks against inserts
  that refer to the row) and re-reads the locked row. Lock many rows in order
  of id. A row that may not exist yet cannot be locked: queue on one that
  does (a join locks the registration row). A commit releases the lock; if
  the function goes on, take it again and repeat the checks (ADR-023, 024).
- **SQLite proves logic, not concurrency.** It runs one transaction at a time,
  so races, deadlocks and stale reads cannot happen there. Anything about
  simultaneous requests is tested in `tests/production` on PostgreSQL, and a
  new concurrency guard goes into `tests/production/mutation_check.py`.
- **Outside services never hold a request.** Every call on PostgreSQL or Redis
  has a time-out; a database error is answered 503 with `Retry-After`; Redis
  failing means doing without it for a few seconds (ADR-025, ADR-027). Saving
  and submitting must work with Redis and the workers gone.
- **Sign-in tokens.** A refresh token is single-use and its reuse revokes the
  session. The one exception is the client's own repeat of a renewal, carried
  by `retry_key` (ADR-028). Do not add a grace period without a key.
- **Tests.** `tests/helpers.py` provides `World` and `Actor`; tests read as
  scenarios and assert on what a user could observe. A new guard gets a test
  that fails without it; consider adding it to the mutation check.
- **Validation documents are tested.** `tests/deployment` checks that every
  row of the results table in `docs/DEPLOYMENT_VALIDATION.md` has one of the
  nine status words and, if it claims a run, names an evidence file that
  exists. Keep to that when editing it.
- **Desktop.** Everything privileged is in `electron/` behind validated IPC
  (`channels.ts`, `ipc.ts`). The page must be listening (`listen()`) before it
  asks for examination mode: the main process reports during the entry. Test
  hooks are gated on `!app.isPackaged`. Pure
  logic (classifiers, parsers, the paste guard) lives outside `electron/` so it
  can be unit-tested. Platform probes return `ProbeResult` and say
  `UNABLE_TO_VERIFY` when they do not know.
- **Portal.** Capabilities come from the server (`lib/capabilities.ts`); hide
  what the user cannot do, but never rely on hiding. Components are accessible
  by construction; the end-to-end suite checks it.
- **Writing.** Interface text and documents are plain, specific and honest
  about limits. No claims the tests do not support.

## Toolchain quirks (as of this release)

- TypeScript 7 (native compiler), Vite 8, Vitest 5: use
  `// @vitest-environment jsdom` per file; `environmentMatchGlobs` is gone.
- npm 12 does not run Electron's postinstall:
  `node node_modules/electron/install.js`.
- The development C compiler is `zig cc` (`pip install ziglang`); its first
  compile takes tens of seconds while it builds a cache.
- SQLite is the development database. Transactions are serialised in process
  (`app/db.py`); production is PostgreSQL.
- On Windows, never start PostgreSQL (`pg_ctl start`) through a pipeline or
  with captured output: the server inherits the pipe and the call never
  returns. `dev-postgres.ps1` and `tests/production/test_recovery.py` show how.
- psycopg waits 130 s for a database that does not answer unless
  `connect_timeout` is set; `build_engine` sets it. On Windows a refused
  local connection takes the whole time-out; on Linux it fails at once.
- The desktop application refuses to close during examination mode, so
  end-to-end tests kill its process tree.

## What has and has not been run

`PRODUCTION_READINESS.md` is the record, gate by gate; `docs/PRODUCTION_TEST_REPORT.md`
has the counts. In short:

- **Run for real, on Linux:** PostgreSQL and a real Redis with several server
  processes (a development workstation); the `isolate` sandbox by the host
  route, and the container deployment with the worker container, in throwaway
  virtual machines. Real programs have been compiled and run end to end
  through the deployed stack.
- **Never run by a person on a real machine:** the student application's real
  examination window on any platform (kiosk mode, capture exclusion, a paste
  from another application, the installer). `docs/MANUAL_PLATFORM_TESTS.md` is
  the sequence; every result in it says "Not run". The unit and end-to-end
  tests use a stand-in window.
- **Never run at all:** the macOS and Linux clients; the CI workflows; the
  monitoring profile; anything on the institution's server.

Read `PRODUCTION_READINESS.md` and `KNOWN_LIMITATIONS.md` before changing code
in an area with no run-time evidence. When you change the worker, the sandbox
or a deployment file, the unit tests are not enough: the evidence in
`docs/evidence/` belongs to the code it was produced from, and a claim in a
validation document must be re-earned.

## Do not

- Commit or push unless asked. The repository is local, with no remote; never
  add a public remote, and never commit submissions, rosters of real students,
  credentials, database files or installers (see `.gitignore`).
- Start services, install software, or change settings on the developer's
  machine beyond the repository and its `.venv` without asking. The owner has
  approved one thing: the private PostgreSQL under `.tools` (unpacked from the
  archive in `.tools/_dl/`, loopback only, no Windows service), started and
  stopped with `scripts/setup/dev-postgres.ps1`. Installing WSL, Docker,
  Redis or the student application itself on the Windows machine has **not**
  been approved: ask. The owner has also allowed the use of their Ubuntu
  workstations (2026-11-26); there, work without root, keep everything in one
  directory, install nothing system-wide, and leave their other work alone.
- Delete or overwrite files you did not create without looking at them first.
