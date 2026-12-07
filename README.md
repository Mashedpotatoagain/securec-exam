# SecureC Exam

A supervised examination environment for undergraduate C programming, for use
on laptops the students own. Students write, compile and run C in a restricted
desktop application; the server holds everything that matters (questions, time,
submissions); invigilators see the room live in a web portal.

> **Status: release 0.1.0 plus the production-readiness work; not ready for a graded examination.**
> The server, PostgreSQL, Redis, the `isolate` sandbox and the container
> deployment have been run for real on Linux, in development and in throwaway
> virtual machines. The student application has been run by hand on Windows only
> in a first trial, the macOS and Linux clients have never been run, no
> independent security review and no pilot with real students has taken place.
> [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) is the record, gate by gate;
> read [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) before planning anything.

## What it is, and what it is not

It is a tool for a **supervised** room. The software makes it inconvenient and
visible to bring outside material into the editor, keeps time and submissions
on the server where a student cannot alter them, and gives invigilators
information. It does not replace invigilators, and it is not remote proctoring:
no camera, no microphone, no screenshots, no keylogging, no scanning of files.

Every protection is documented as one of **prevented**, **detected** or **not
supported**, per platform, with the evidence for it:
[docs/SECURITY_CAPABILITY_MATRIX.md](docs/SECURITY_CAPABILITY_MATRIX.md).

## Components

| Component                    | Location                                | Technology                                                                                                              |
| ---------------------------- | --------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| Student desktop client       | `apps/student-desktop`                  | Electron, React, TypeScript, Monaco editor                                                                              |
| Admin and invigilator portal | `apps/admin-web`                        | React, TypeScript, Vite, Tailwind                                                                                       |
| API server                   | `services/backend`                      | Python, FastAPI, SQLAlchemy, Alembic; PostgreSQL and Redis in production                                                |
| Execution worker             | `services/execution-worker`             | Python; GCC inside the `isolate` sandbox, on its own Linux VM                                                           |
| Shared types and validation  | `packages/`                             | TypeScript                                                                                                              |
| Deployment                   | `infrastructure/`, `docker-compose.yml` | Docker Compose, nginx (run in a validation environment: [docs/DEPLOYMENT_VALIDATION.md](docs/DEPLOYMENT_VALIDATION.md)) |
| Sample examination           | `sample-data/`                          | Five questions with reference solutions                                                                                 |

Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Decisions and their
reasons: [ARCHITECTURAL_DECISIONS.md](ARCHITECTURAL_DECISIONS.md).

## Run a demonstration on Windows

Requires Windows 10 or 11, Python 3.12 or later, Node.js 22 or later and
PowerShell 7 (`pwsh`). Everything runs on your own machine; nothing is installed
outside the repository folder.

**0. Verify prerequisites and network mirrors (recommended).**

On Windows (PowerShell 7):

```powershell
pwsh scripts/setup/pre-setup.ps
```

Note:Windows PowerShell's default execution policy (Restricted or AllSigned) blocks unsigned .ps1 files downloaded from the internet. Run this command once in your PowerShell 7 window to allow local scripts to run and unblock all .ps1 files in the repository:

```
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned -Force
Get-ChildItem -Recurse -Filter "*.ps1" | Unblock-File
```

**1. Set up, once.**

```powershell
git clone <this repository> ; cd <its folder>
pwsh scripts/setup/setup-dev.ps1                          # virtual environment, packages, Electron, a C compiler
npm run package:win -w @securec/student-desktop           # builds the student application (a few minutes)
```

**2. Start the server, a worker and the staff portal.** Three windows open;
closing them stops everything.

```powershell
pwsh scripts/testing/start-manual-test.ps1 -Reset
```

`-Reset` creates the demonstration data afresh: a published **Practice
Examination** (90 minutes, access code `DEMO26`), staff accounts with the
password `Demo-Password-2026!`, and students `CS001` to `CS020` whose
examination credential is `DEMO-<roll number>`, for example `DEMO-CS001`.

**3. Staff.** Open <http://127.0.0.1:5173/signin> and sign in as
`instructor@college.edu`. Open **Practice Examination**. For the live view, sign
in as `invigilator1@college.edu` in a private browser window and open **Monitor**.

**4. Student.** Start the application (no installation needed):

```powershell
& "apps\student-desktop
elease\win-unpacked\SecureC Exam.exe"
```

Examination server `http://127.0.0.1:8000`; sign in with `CS001` and
`DEMO-CS001`; access code `DEMO26`; let the checks run and enter the waiting room.

**5. Start the examination** as the instructor: **Setup**, **Start**. The
student window fills the screen and stays on top. Write C, run the sample tests,
submit. To leave without submitting: **Emergency exit**, **Leave now**. If the
window ever fails to let go, press Win+R, type
`taskkill /IM "SecureC Exam.exe" /F /T` and press Enter.

### Your own examination and your own students

In the portal, as the instructor:

1. **Examinations**, **Create examination**: choose the course, a name and a duration.
2. Questions: add them on the **Questions** tab, or load a paper file into the
   examination (its id is the identifier in its portal address). In a terminal,
   with the same settings the server window uses:

   ```powershell
   cd servicesackend
   $env:SECUREC_ENV = 'development'; $env:SECUREC_DATABASE_URL = 'sqlite:///./.data/securec-manual.sqlite3'
   ..\..\.venv\Scripts\python.exe -m app.cli import-questions --exam <examination id> --file ..\..\sample-data\practice_exam.json
   ```

3. **Roster** tab, **Import a roster**: choose a CSV file.
   [`sample-data/demo_roster.csv`](sample-data/demo_roster.csv) has five made-up
   students and shows the columns; only `roll_number`, `name` and `email` are
   required, and `group` decides which invigilator sees the student.
4. On the same tab issue the examination credentials. Each student gets a
   one-time code, shown once and downloadable as a file; hand each student theirs.
   A credential belongs to the first device that uses it.
5. **Publish**, give the students the access code shown on the examination, and **Start**.

### Read this before inviting anyone

- The worker started above compiles and runs programs **directly on your
  machine, as you, with no isolation**. Use it only with your own programs.
  With other people's code the worker must be the sandboxed one on Linux
  ([docs/SANDBOX_VALIDATION.md](docs/SANDBOX_VALIDATION.md)).
- The application built above accepts a plain `http` server only on the same
  machine. Students on their own laptops need a server with `https` and an
  application built for its address
  ([apps/student-desktop/provisioning/README.md](apps/student-desktop/provisioning/README.md),
  [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)).
- Close remote-access and screen-recording tools first: the examination policy
  suspends a session when it sees one.
- Afterwards, delete `%APPDATA%\SecureC Exam` to remove what the application stored.

Developers: [docs/DEVELOPMENT_SETUP.md](docs/DEVELOPMENT_SETUP.md).

## Tests

```powershell
pwsh scripts/testing/run-all-tests.ps1
```

runs every suite in turn: server, worker, server and worker together, shared
code, both clients' unit tests, both end-to-end suites, and a mutation check that
removes security guards and expects the tests to notice. Results and exactly
what they do and do not show: [docs/TESTING_REPORT.md](docs/TESTING_REPORT.md)
(the 0.1.0 baseline) and [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) (what
has been run since, and where).

## Documentation

**Using it**

- [Student guide](docs/STUDENT_GUIDE.md)
- [Instructor guide](docs/INSTRUCTOR_GUIDE.md)
- [Invigilator guide](docs/INVIGILATOR_GUIDE.md)
- [Administrator guide](docs/ADMIN_GUIDE.md)
- [Examination-day checklist](docs/EXAM_DAY_CHECKLIST.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)

**Running it**

- [Installation](docs/INSTALLATION.md)
- [Deployment](docs/DEPLOYMENT.md)
- [Backup and recovery](docs/BACKUP_AND_RECOVERY.md)
- [Packaging the client](docs/PACKAGING_GUIDE.md)
- [Platform compatibility](docs/PLATFORM_COMPATIBILITY.md)

**Understanding it**

- [Architecture](docs/ARCHITECTURE.md)
- [Security model](docs/SECURITY_MODEL.md)
- [Threat model](docs/THREAT_MODEL.md)
- [Security capability matrix](docs/SECURITY_CAPABILITY_MATRIX.md)
- [Privacy policy template](docs/PRIVACY_POLICY_TEMPLATE.md)
- [API](docs/API_DOCUMENTATION.md) and [`docs/openapi.json`](docs/openapi.json)
- [Database schema](docs/DATABASE_SCHEMA.md)

**Where it stands**

- [Testing report](docs/TESTING_REPORT.md)
- [Performance report](docs/PERFORMANCE_REPORT.md)
- [Known limitations](docs/KNOWN_LIMITATIONS.md)
- [Security review](SECURITY_REVIEW.md)
- [Progress and acceptance status](PROGRESS.md)
- [Changelog](CHANGELOG.md)

## Repository layout

```
apps/
  student-desktop/      Electron client: electron/ (main process), src/ (interface),
                        platform/ (per-OS probes), security/, recovery/, tests/
  admin-web/            staff portal: src/, tests/ (end-to-end)
packages/
  shared-types/         types shared by both clients
  shared-validation/    validation shared by both clients
services/
  backend/              app/ (API, services, models), migrations/, tests/
  execution-worker/     worker/ (compiler, sandbox, scheduler), tests/
infrastructure/         docker/, deployment/, nginx/, backup/
sample-data/            practice examination and reference solutions
scripts/                setup/, testing/, docs/
tests/                  integration/, load/, security/
docs/                   everything listed above
```

## Licence

No licence has been chosen yet. See [LICENSE](LICENSE).
