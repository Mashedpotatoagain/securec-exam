# SecureC Exam: Implementation Plan

This plan follows the phases of the master development prompt. `PROGRESS.md` records
what has actually been built and verified; this file records intent and order.

## Development environment (inspected 2026-11-25)

| Item | Finding | Consequence |
| --- | --- | --- |
| OS | Windows 11 Pro 10.0.26200, x64 | Windows desktop behaviour can be exercised here; macOS and Linux cannot |
| Node.js / npm | 24.18.1 / 12.0.2 | npm workspaces used; no pnpm or yarn |
| Python | 3.13.5 | Backend and worker run and are tested here |
| Git | 2.49 | Available |
| Docker / Podman | Not installed | Compose files and Dockerfiles are written but cannot be executed here |
| WSL | No distribution installed | No Linux kernel available, so the production sandbox cannot be executed here |
| GCC | Not installed | Production compile path cannot be executed here |
| PostgreSQL | Not installed | Tests default to SQLite; the same suite accepts a PostgreSQL URL |
| Redis | Not installed | Redis code paths are exercised with `fakeredis` only |
| Free RAM | About 1 GB of 16 GB | Builds and tests run sequentially; load-test figures reflect this machine |

No system-wide software is installed by this project. Everything lives in the
repository (`.venv/`, `node_modules/`, `.tools/`).

## Guiding decisions

1. The server is authoritative. The desktop client is an untrusted endpoint: it
   reports, the server decides.
2. Every security control is labelled as prevention, detection, or unsupported,
   per platform, in `docs/SECURITY_CAPABILITY_MATRIX.md`. Nothing is called
   operational until a test has exercised it.
3. Student code is compiled and run only by the execution worker inside a sandbox.
   The worker refuses jobs in production until its sandbox self-test passes.
4. Preserving student work outranks every other concern at runtime: saving and
   submission never depend on the compile queue.
5. Monitoring is examination-scoped, disclosed before it begins, and stops when the
   session ends.

## Phases

### Phase 0: Planning and threat modelling
- [x] Inspect repository and environment
- [x] `IMPLEMENTATION_PLAN.md`, `PROGRESS.md`, `ARCHITECTURAL_DECISIONS.md`, `CONTRIBUTING.md`
- [x] `docs/ARCHITECTURE.md` (modules, trust boundaries, session state machine)
- [x] `docs/THREAT_MODEL.md`
- [x] `docs/SECURITY_CAPABILITY_MATRIX.md` (design-time; test status filled in later)
- [ ] `docs/DATABASE_SCHEMA.md` (generated from the ORM metadata once models exist)

### Phase 1: Backend foundation
- FastAPI application, settings with production validation, response envelope
- SQLAlchemy models for every table in the schema, Alembic migration
- Authentication: staff passwords (Argon2id), examination credentials, OIDC with PKCE
- Short-lived access tokens, rotating refresh tokens with reuse detection
- Roles and examination-scoped permissions
- Courses, examinations, policies, questions, test cases
- Roster import (CSV and XLSX) with preview, validation and duplicate detection

### Phase 2: Student IDE
- Electron main process, preload bridge, React renderer
- Login, access code, preflight, policy acknowledgement, waiting room
- Monaco editor restricted to C, question navigator, countdown from server time
- Local encrypted autosave and server synchronisation

### Phase 3: C execution service
- Job queue with per-student quota, backpressure and priorities
- Worker: fixed compile command, sandboxed compile and run, limits, outcome classification
- Test-case evaluation with hidden cases kept server-side
- Sandbox self-test that gates production start-up

### Phase 4: Examination security
- Kiosk window, navigation and window-creation lock-down, request allow-list
- Paste and drop blocking at the editor input level, internal clipboard
- Focus-loss classification and policy enforcement
- Platform adapters: virtualisation, remote access, displays, prohibited applications
- Capability reporting with the six mandated statuses
- Incident generation and review workflow

### Phase 5: Invigilator dashboard
- WebSocket monitoring with coalesced deltas
- Overview counters, monitoring table, student detail view
- Incident review, announcements, messages, suspension, recovery

### Phase 6: Submission management
- Idempotent final submission, deadline auto-submission, policy finalisation
- Receipts, submission table, source downloads
- CSV, XLSX and ZIP exports with sanitised paths

### Phase 7: Reliability and security hardening
- Offline buffering, reconnection with exponential backoff
- Transactional finalisation, race tests (submit against deadline)
- Security regression tests, rate limits, request-size limits

### Phase 8: Packaging
- electron-builder configuration for NSIS, DMG, AppImage and DEB
- Client version enforcement
- Signing and notarisation requirements documented
- Only the Windows build can be attempted on this machine

### Phase 9: Final testing and deployment
- Integration and end-to-end tests, load test at 50/100/200/500 simulated students
- Reports: testing, performance, capability matrix, known limitations
- Deployment guides for campus LAN and internet-facing installs

## Acceptance

The criteria in section 37 of the prompt are tracked one by one in `PROGRESS.md`
with the evidence (test name or manual step) for each. Criteria that need hardware,
credentials or infrastructure not present here are marked pending with the reason.
