# SecureC Exam

A supervised examination environment for undergraduate C programming, for use
on laptops the students own. Students write, compile and run C in a restricted
desktop application; the server holds everything that matters (questions, time,
submissions); invigilators see the room live in a web portal.

> **Status: release 0.1.0, not ready for a graded examination.**
> The system is built and passes its automated tests on one Windows 11
> development machine. The execution sandbox, PostgreSQL, Redis, the container
> deployment, and the macOS and Linux clients have **never been run**, and no
> pilot with real students has taken place. Read
> [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) before planning anything.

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

| Component | Location | Technology |
| --- | --- | --- |
| Student desktop client | `apps/student-desktop` | Electron, React, TypeScript, Monaco editor |
| Admin and invigilator portal | `apps/admin-web` | React, TypeScript, Vite, Tailwind |
| API server | `services/backend` | Python, FastAPI, SQLAlchemy, Alembic; PostgreSQL and Redis in production |
| Execution worker | `services/execution-worker` | Python; GCC inside the `isolate` sandbox, on its own Linux VM |
| Shared types and validation | `packages/` | TypeScript |
| Deployment | `infrastructure/`, `docker-compose.yml` | Docker Compose, nginx (written, not run) |
| Sample examination | `sample-data/` | Five questions with reference solutions |

Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Decisions and their
reasons: [ARCHITECTURAL_DECISIONS.md](ARCHITECTURAL_DECISIONS.md).

## Try it on Windows (development)

Requires Python 3.12 or later and Node.js 22 or later.

```powershell
pwsh scripts/setup/setup-dev.ps1          # virtual environment, packages, Electron, a C compiler
pwsh scripts/setup/start-dev.ps1 -Reset   # backend with demonstration data, and one worker

# then, each in its own terminal
npm run dev -w @securec/admin-web         # portal on http://localhost:5173
$env:SECUREC_SERVER_URL = 'http://127.0.0.1:8000'
npm run build -w @securec/student-desktop
npm run start -w @securec/student-desktop
```

The seeding step prints the demonstration sign-ins: one administrator, one
instructor, two invigilators, two teaching assistants and twenty students in two
groups, with a five-question practice examination.

The development worker runs C programs **directly on your machine with no
isolation**. Use it only with code you trust. Demonstration mode and the
development runner are both refused by production configuration.

Full instructions: [docs/DEVELOPMENT_SETUP.md](docs/DEVELOPMENT_SETUP.md).

## Tests

```powershell
pwsh scripts/testing/run-all-tests.ps1
```

runs every suite in turn: server, worker, server and worker together, shared
code, both clients' unit tests, both end-to-end suites, and a mutation check that
removes security guards and expects the tests to notice. Results and exactly
what they do and do not show: [docs/TESTING_REPORT.md](docs/TESTING_REPORT.md).
Load measurements: [docs/PERFORMANCE_REPORT.md](docs/PERFORMANCE_REPORT.md).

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
