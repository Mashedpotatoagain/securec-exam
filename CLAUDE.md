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
and `ARCHITECTURAL_DECISIONS.md`.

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
```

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
- **Tests.** `tests/helpers.py` provides `World` and `Actor`; tests read as
  scenarios and assert on what a user could observe. A new guard gets a test
  that fails without it; consider adding it to the mutation check.
- **Desktop.** Everything privileged is in `electron/` behind validated IPC
  (`channels.ts`, `ipc.ts`). Test hooks are gated on `!app.isPackaged`. Pure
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
- The desktop application refuses to close during examination mode, so
  end-to-end tests kill its process tree.

## What has not been run

Read `KNOWN_LIMITATIONS.md` before changing anything in these areas, because
there is no test evidence to protect you: the `isolate` sandbox, PostgreSQL and
Redis, every container and deployment file, the macOS and Linux adapters, real
kiosk mode.

## Do not

- Commit or push unless asked. The repository is local, with no remote; never
  add a public remote, and never commit submissions, rosters of real students,
  credentials, database files or installers (see `.gitignore`).
- Start services, install software, or change settings on the developer's
  machine beyond the repository and its `.venv` without asking. In particular,
  a PostgreSQL archive was downloaded to `.tools/_dl/` and never unpacked or
  started, because that step was blocked pending the owner's approval; ask
  before running `scripts/setup/dev-postgres.ps1`.
- Delete or overwrite files you did not create without looking at them first.
