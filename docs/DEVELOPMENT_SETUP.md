# Development setup

For a developer working on SecureC Exam. Windows comes first because it is the only platform this
repository has been developed and run on; the macOS and Linux notes at the end are unverified.

Contents

1. [What you get](#1-what-you-get)
2. [Verified toolchain](#2-verified-toolchain)
3. [Repository layout](#3-repository-layout)
4. [Setup on Windows](#4-setup-on-windows)
5. [Running a local demonstration](#5-running-a-local-demonstration)
6. [Test suites](#6-test-suites)
7. [End-to-end suites](#7-end-to-end-suites)
8. [Mutation check](#8-mutation-check)
9. [Load test](#9-load-test)
10. [Generated documents](#10-generated-documents)
11. [Database migrations](#11-database-migrations)
12. [Toolchain quirks](#12-toolchain-quirks)
13. [Optional: a local PostgreSQL](#13-optional-a-local-postgresql)
14. [Optional: the container stack](#14-optional-the-container-stack)
15. [macOS and Linux (unverified)](#15-macos-and-linux-unverified)

---

## 1. What you get

A development checkout runs the whole system on one machine:

- the backend on SQLite (`services/backend/.data/securec-dev.sqlite3`), with tables created at
  start-up instead of by migration;
- one execution worker using the **development runner**, which has **no isolation**: it compiles and
  runs C programs as your own user. Use it only with code you trust. It is refused in production;
- the admin portal from the Vite development server;
- the student client from an unpackaged Electron build.

PostgreSQL, Redis, the `isolate` sandbox and the container files are not part of this loop and were
not run during development. Results are recorded in [TESTING_REPORT.md](TESTING_REPORT.md); do not
read anything in this file as a statement that a suite passes today.

## 2. Verified toolchain

These are the versions installed on the development machine (Windows 11 Pro). Other versions may
work; none were tried.

| Tool | Version used | Notes |
| --- | --- | --- |
| Python | 3.13.5 | Virtual environment at `.venv` in the repository root. `setup-dev.ps1` asks for 3.12 or later |
| Node.js | 24.18.1 | `package.json` requires 22 or later |
| npm | 12.0.2 | Workspaces: `apps/*`, `packages/*` |
| TypeScript | 7.0.2 | The native `tsc`; used for type checking only |
| Vite | 8.3.8 | Bundler for the portal and the client's renderer |
| Vitest | 5.1.2 | Unit tests for the JavaScript workspaces |
| Playwright | 1.65.1 | End-to-end tests; no browser download is used |
| Electron | 45.5.0 | Student client |
| electron-builder | 26.18.0 | Installers; see [PACKAGING_GUIDE.md](PACKAGING_GUIDE.md) |
| esbuild | 0.28.2 | Bundles the Electron main process and preload |
| pytest | 9.2.0 | Backend, worker and integration tests |
| ruff | 0.17.6 | Python lint |
| fakeredis | 2.41.0 | In-process Redis for tests |
| ziglang | 0.17.1 | `zig cc`, the C compiler for the development runner when no `gcc` or `clang` is on `PATH` |

Exact Python pins are in `services/backend/requirements.txt`,
`services/backend/requirements-dev.txt` and `services/execution-worker/requirements.txt`; exact
JavaScript pins are in each workspace's `package.json` and in `package-lock.json`.

## 3. Repository layout

| Path | Contents |
| --- | --- |
| `apps/student-desktop` | Electron client: `electron/` (main process), `src/` (renderer), `platform/` (per-OS probes), `security/`, `recovery/`, `tests/` |
| `apps/admin-web` | Staff portal (React, Tailwind) and its tests |
| `packages/shared-types`, `packages/shared-validation` | Types and validation shared by both applications |
| `services/backend` | FastAPI application (`app/`), Alembic migrations, tests |
| `services/execution-worker` | The worker (`worker/`) and its tests |
| `tests/integration` | Backend and worker together, in one process |
| `tests/security` | `mutation_check.py` |
| `tests/load` | `loadtest.py` and its results |
| `sample-data` | The practice examination and reference solutions |
| `infrastructure` | Dockerfiles, Compose files, nginx, backup scripts (written but not run) |
| `scripts/setup`, `scripts/testing`, `scripts/docs` | Developer scripts |
| `docs` | This documentation |

## 4. Setup on Windows

Requirements: Python and Node.js on `PATH`, and PowerShell 7 (`pwsh`).

```powershell
pwsh scripts/setup/setup-dev.ps1
```

The script installs everything inside the repository and nothing system-wide. It:

1. creates `.venv` and installs `services/backend/requirements-dev.txt` and
   `services/execution-worker/requirements.txt`;
2. installs `ziglang==0.17.1` into `.venv` if neither `gcc` nor `clang` is on `PATH`;
3. runs `npm install` for all workspaces with `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1`;
4. downloads the Electron runtime with `node node_modules\electron\install.js` if it is missing
   (see [quirks](#12-toolchain-quirks)).

The load test needs two more packages: `.venv\Scripts\python.exe -m pip install -r
tests\load\requirements.txt`.

## 5. Running a local demonstration

```powershell
pwsh scripts/setup/start-dev.ps1          # add -Reset to wipe the demonstration database first
```

This seeds demonstration data and opens two windows: the backend on `http://127.0.0.1:8000`
(SQLite, demonstration mode, schema created automatically) and a development worker. Then start the
clients yourself, each in its own terminal:

```powershell
npm run dev -w @securec/admin-web                      # portal on http://localhost:5173

$env:SECUREC_SERVER_URL = "http://127.0.0.1:8000"
npm run build -w @securec/student-desktop
npm run start -w @securec/student-desktop              # or: npm run dev -w @securec/student-desktop
```

`npm run dev` for the client starts a Vite server for the renderer on port 5174, rebuilds the main
process and launches Electron; it defaults `SECUREC_SERVER_URL` to `http://127.0.0.1:8000`.

Interactive API documentation is at `http://127.0.0.1:8000/api/v1/docs`.

**Demonstration sign-ins.** The seeding step prints them. They are published values, work only while
`SECUREC_DEMO_MODE=1`, and are refused in production.

| Who | Sign-in |
| --- | --- |
| Staff: `admin@`, `instructor@`, `invigilator1@`, `invigilator2@`, `ta1@`, `ta2@college.edu` | password `Demo-Password-2026!` |
| Students: roll numbers `CS001` to `CS020` | examination credential `DEMO-<roll>`, for example `DEMO-CS001` |
| Practice examination | access code `DEMO26` |

**Environment variables read by an unpackaged client** (all ignored by a packaged build):

| Variable | Effect |
| --- | --- |
| `SECUREC_SERVER_URL` | Server address, instead of asking |
| `SECUREC_ALLOW_INSECURE_HTTP=1` | Permit plain HTTP to a non-loopback address (a LAN test server) |
| `SECUREC_DEV_SERVER_URL` | Load the renderer from a Vite development server (set by `npm run dev`) |
| `SECUREC_USER_DATA_DIR` | Use a throw-away profile directory |
| `SECUREC_E2E=1` | Test mode: hidden window and a dry-run examination mode that does not take over the screen |

**Worker variables for development:** `SECUREC_SANDBOX=dev-unsafe` together with
`SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1`, `SECUREC_INTERNAL_API_URL`, and optionally
`SECUREC_DEV_COMPILER` (a command prefix such as `gcc` or `python -m ziglang cc`; detected
automatically when empty).

## 6. Test suites

All of them, in sequence, with a summary:

```powershell
pwsh scripts/testing/run-all-tests.ps1                    # everything it knows about
pwsh scripts/testing/run-all-tests.ps1 -Skip desktop-e2e  # leave out a suite by name
```

The script does **not** run the admin portal's end-to-end suite, the mutation check or the load
test; run those separately (sections 7 to 9).

Individually:

| Suite | Directory | Command |
| --- | --- | --- |
| Backend | `services\backend` | `..\..\.venv\Scripts\python.exe -m pytest -p no:cacheprovider` |
| Backend lint | `services\backend` | `..\..\.venv\Scripts\python.exe -m ruff check app tests` |
| Worker | `services\execution-worker` | `..\..\.venv\Scripts\python.exe -m pytest -p no:cacheprovider` |
| Integration | repository root | `.venv\Scripts\python.exe -m pytest tests/integration --rootdir tests/integration -p no:cacheprovider` |
| Shared validation | `packages\shared-validation` | `npx vitest run` |
| Desktop unit | `apps\student-desktop` | `npx tsc --noEmit -p tsconfig.json` then `npx vitest run` |
| Admin unit | `apps\admin-web` | `npx tsc --noEmit -p tsconfig.json` then `npx vitest run` |
| All JavaScript type checks | repository root | `npm run typecheck` |
| All JavaScript unit tests | repository root | `npm run test` |

Notes:

- The backend suite runs on a temporary SQLite database and in-memory stand-ins for Redis. Set
  `SECUREC_TEST_DATABASE_URL` to a PostgreSQL URL to run the same tests there; without it (unset or
  empty) the PostgreSQL migration test is skipped. This has not been done during development. **The suite drops
  and recreates every table in that database**: point it at an empty scratch database, never at one
  that holds data.
- The worker suite has two files: `test_units.py` needs no compiler; `test_compile_and_run.py` runs
  real compilations through the development runner and needs `gcc`, `clang` or `ziglang`.
- The integration suite wires the real FastAPI application to a real `Worker` in one process and
  compiles the reference solutions in `sample-data/reference_solutions`.
- `-p no:cacheprovider` only stops pytest writing `.pytest_cache`; it is optional.

## 7. End-to-end suites

Both suites start their own servers and must not run at the same time as each other or as a local
demonstration on the same ports.

### Student client

```powershell
cd apps\student-desktop
npm run build
npx playwright test          # or from the root: npm run test:e2e -w @securec/student-desktop
```

`tests/e2e/global-setup.ts` starts, and `global-teardown.ts` stops:

- a backend on `127.0.0.1:8765` with a throw-away SQLite database under `%TEMP%\securec-e2e-*`,
  reset to the demonstration data;
- a real worker with the development runner. It runs its self-test before reporting itself
  available, so the first start can take a few minutes while the compiler warms up.

The client is launched with `SECUREC_E2E=1`: the window stays hidden and examination mode is a dry
run. Consequently these tests do **not** exercise real kiosk mode or content protection, and paste
protection is tested with synthetic clipboard events so your own clipboard is never touched. Those
behaviours need a manual check; see [TESTING_REPORT.md](TESTING_REPORT.md).

The client refuses to close while in examination mode, so the test helpers end it by killing the
process tree. If a run is interrupted, look for leftover `electron.exe` and `python.exe` processes
and delete `%TEMP%\securec-e2e-*`; a surviving process holds the single-instance lock and makes the
next launch exit immediately.

### Admin portal

```powershell
npm run test:e2e -w @securec/admin-web
```

`playwright.config.ts` starts a backend on `127.0.0.1:8000` (database
`services/backend/.data/e2e-admin.sqlite3`, reset every run and left behind for inspection) and a
production build of the portal served by `vite preview` on `127.0.0.1:5173`, so the tests run under
the deployment Content Security Policy. It drives the installed **Microsoft Edge**
(`channel: 'msedge'`); no browser is downloaded. Ports 8000 and 5173 must be free: stop
`start-dev.ps1`'s backend and the portal's development server first.

## 8. Mutation check

```powershell
.venv\Scripts\python.exe tests\security\mutation_check.py
```

For each listed security guard in the backend, the script removes the guard from the source, runs
the test that is supposed to protect it, expects that test to **fail**, and restores the file. Exit
status 0 means every mutation was caught; a `MISSED` line means a test passes without its guard and
is protecting nothing; `STALE` means the guard's text has changed and the script needs updating.

It edits source files in place for a few seconds each. Run it only on a clean working tree and never
while another test run is in progress.

## 9. Load test

```powershell
.venv\Scripts\python.exe tests\load\loadtest.py --students 50,100,200,500 --steady 60
```

The script starts a real server process on port 8766 (`--port`), prepares an examination through
the public API, and drives simulated students through sign-in, join, preflight, the waiting room, a
steady state of heartbeats, autosaves, compile requests and occasional events, and a rush of final
submissions. Monitoring WebSockets stand in for invigilators (`--invigilators`). Compile jobs are
answered by **simulated** workers (`--workers`, `--service-ms`) through the real internal API; no C
code is compiled, so its "compile turnaround" measures queueing in the backend only.

By default each level uses a temporary SQLite file; `--database-url` points it at PostgreSQL, which
is what production uses and what has not been measured. Results are printed and written to
`tests/load/results/load-<timestamp>.json`. What the numbers do and do not show is in
[PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md).

Nothing else should be running on the machine during a measurement.

## 10. Generated documents

```powershell
# docs/DATABASE_SCHEMA.md, from the SQLAlchemy models
.venv\Scripts\python.exe scripts\docs\generate_schema_doc.py
.venv\Scripts\python.exe scripts\docs\generate_schema_doc.py --check    # exit 1 if out of date

# docs/openapi.json, from the application
cd services\backend
..\..\.venv\Scripts\python.exe -m app.cli export-openapi ..\..\docs\openapi.json
```

Regenerate both whenever models or routes change. Do not edit either file by hand.

## 11. Database migrations

Development and tests create tables directly from the models (`SECUREC_AUTO_CREATE_SCHEMA=1`, or
automatically for SQLite in `seed-demo`). Production uses Alembic only.

```powershell
cd services\backend
..\..\.venv\Scripts\python.exe -m app.cli migrate                      # upgrade to head
..\..\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "describe the change"
```

- Alembic reads the database URL from the application settings (`SECUREC_DATABASE_URL`), or from
  `-x url=...` on the command line.
- Review every generated file. Autogenerate has previously emitted `astext_type=Text()` without the
  `sa.` prefix, which fails at import.
- The PostgreSQL-only append-only triggers at the end of `0001_initial_schema.py` are hand-written
  and are lost if that file is regenerated; re-apply them.
- `tests/test_migrations.py` applies the migration and compares the result with the models. Its
  PostgreSQL half runs only with `SECUREC_TEST_DATABASE_URL` set.

## 12. Toolchain quirks

Each of these cost time once.

- **npm 12 does not run Electron's install script.** After `npm install`, run
  `node node_modules\electron\install.js` or Electron fails to start with a missing binary.
  `setup-dev.ps1` does this.
- **Vitest 5 removed `environmentMatchGlobs`.** A test file that needs a DOM starts with
  `// @vitest-environment jsdom`.
- **TypeScript 7 is the native compiler.** It is used with `--noEmit` only; Vite and esbuild produce
  the output.
- **Vite 8 bundles with Rolldown.** Monaco is imported feature by feature
  (`monaco-editor/editor`, `monaco-editor/features/<name>/register`, the C/C++ language
  definition, and the editor worker with `?worker`). Clipboard, drag-and-drop, suggestion,
  context-menu and command-palette features are deliberately not imported.
- **`zig cc` is slow the first time.** The first compilation after installation populates a cache and
  took well over half a minute on the development machine; later ones are fast. Tests and the
  worker's self-test allow for it.
- **`zig cc` is a clang.** It rejects GCC's `-fmax-errors=`; the development runner substitutes
  `-ferror-limit=` for clang-family compilers. The production worker always uses GCC with the fixed
  argument list in `worker/compiler/__init__.py`.
- **The client's `app://` pages are read from disk by the protocol handler**, not fetched through
  `net.fetch`, because the client's own request allow-list would cancel a `file://` fetch.
- **Offline simulation on loopback.** Chromium's network emulation does not cut loopback
  connections, so the end-to-end suite uses a test-only switch available only with `SECUREC_E2E=1`.
- **PowerShell pipelines buffer.** Piping a long test run through `Select-Object -Last N` shows
  nothing until it ends; write to a file and read its tail instead.
- **SQLite serialises every transaction** (`BEGIN IMMEDIATE`, to emulate row locks). Within one
  backend process transactions now wait their turn in an in-process queue
  (`services/backend/app/db.py`) instead of relying on SQLite's own retry, which under load let some
  requests be overtaken until they failed with "database is locked". A transaction that cannot get
  its turn within a minute fails with a timeout. Other processes using the same file still rely on
  SQLite's retry. None of this applies to PostgreSQL, and timings taken on SQLite say little about
  it. For the same reason password and credential hashing is done outside any open database
  transaction, on at most `SECUREC_ARGON2_MAX_CONCURRENCY` threads.
- **Redis is optional here.** Without `SECUREC_REDIS_URL` the rate limiter and the realtime hub are
  in-process. With it, a Redis error does not fail a request: the limiter logs the error and counts
  in memory until Redis answers again.
- **Workers are checked by the server too.** A worker that reports a failed self-test is refused
  jobs even in development; in production only a worker reporting the `isolate` sandbox is accepted.
  The development runner therefore works only against a non-production backend.
- **No lock file for Python.** `requirements.txt` pins direct dependencies only.

## 13. Optional: a local PostgreSQL

> **Written but not run.** `scripts/setup/dev-postgres.ps1` has never been executed. The backend
> suite has not been run against PostgreSQL.

The script runs a private PostgreSQL from portable binaries without installing anything: programs
in `.tools\pgsql`, data in `.tools\pgdata`, listening on `127.0.0.1:54329` only, password
authentication (`scram-sha-256`) with a generated password in `.tools\pg-password.txt`. Deleting
`.tools\pgsql` and `.tools\pgdata` removes it. Read the script before running it: it downloads a
large archive from EnterpriseDB if `.tools\_dl\pg.zip` is not already present.

```powershell
pwsh scripts/setup/dev-postgres.ps1 -Action setup
$env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url)
cd services\backend; ..\..\.venv\Scripts\python.exe -m pytest
pwsh scripts/setup/dev-postgres.ps1 -Action stop
```

Running this suite on PostgreSQL is the single most valuable check still missing: it is the first
time the row locks, `FOR UPDATE SKIP LOCKED`, `JSONB` columns, the partial unique index and the
append-only triggers would execute for real.

## 14. Optional: the container stack

> **Written but not run.** `docker-compose.yml` and the Dockerfiles have never been built or started.

`docker-compose.yml` at the repository root describes PostgreSQL, Redis, the backend (demonstration
mode, serving the internal API and the scheduler in one process), a privileged worker using
`isolate`, and the portal:

```sh
cp .env.example .env        # fill in POSTGRES_PASSWORD, SECUREC_SECRET_KEY, SECUREC_WORKER_TOKEN
docker compose up --build
docker compose exec backend python -m app.cli migrate
docker compose exec backend python -m app.cli seed-demo
```

How the portal reaches the API in this stack: the portal image is always built for a same-origin
API (`VITE_API_BASE_URL` is empty, which `apps/admin-web/src/services/config.ts` reads as "my own
origin"). In production the reverse proxy forwards `/api`. This stack has no reverse proxy, so it
mounts `infrastructure/nginx/admin-dev.conf` over the portal container's nginx configuration; that
file forwards `/api/`, WebSocket upgrades included, to the `backend` service. Open the portal at
`http://localhost:8080`; the API documentation stays at `http://localhost:8000/api/v1/docs`.

The portal image's build copies every workspace manifest, including the desktop application's
`package.json` but not its sources, so that `npm ci` sees the workspaces `package-lock.json` was
generated from, and installs only the portal and the shared packages. `.dockerignore` keeps
`node_modules`, build output, local databases, `.env`, certificates and the documentation out of
the build context.

None of this has been built or started. If the portal shows connection errors on first use, check
the browser console for a Content Security Policy message about `ws://localhost:8080`: the built
page allows connections to `'self'` only, and whether your browser treats a same-origin WebSocket
as `'self'` is the first thing to confirm.

This file is for development only: its worker is privileged and shares a machine with the database,
which production must never do.

## 15. macOS and Linux (unverified)

Nothing in this section has been tried.

- The setup, start and test scripts are PowerShell. On macOS or Linux either install PowerShell 7 or
  do the same steps by hand: `python3 -m venv .venv`, `.venv/bin/pip install -r
  services/backend/requirements-dev.txt -r services/execution-worker/requirements.txt`,
  `npm install`, `node node_modules/electron/install.js`. The scripts hard-code
  `.venv\Scripts\python.exe`; the test configurations already select `.venv/bin/python` on other
  platforms.
- With `gcc` or `clang` installed, `ziglang` is not needed.
- The client's platform adapters `platform/macos.ts` and `platform/linux.ts` have never executed.
  Their parsers are unit-tested against sample command output only. Expect the first run to find
  defects.
- On Linux the client's end-to-end suite needs a display server (the CI file wraps it in
  `xvfb-run`), and encrypted recovery storage needs a keyring: without one the client does not use
  Electron's fixed fallback key but stores recovery copies unencrypted, and says so in the preflight
  result.
- The admin portal's end-to-end suite asks for Microsoft Edge; change `channel` in
  `apps/admin-web/playwright.config.ts` to a browser you have.
- A Linux machine with cgroup v2 is the only place the `isolate` sandbox can be tried: build
  `infrastructure/docker/worker.Dockerfile` and run its `selftest` command
  ([DEPLOYMENT.md](DEPLOYMENT.md)).
