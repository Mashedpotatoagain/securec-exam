# Installation

For the institution's IT staff. This document says what SecureC Exam consists of, what each part
needs, how the parts must be placed on the network, and how to bring a new installation to the point
where a first mock examination can be run. The detailed production procedure is in
[DEPLOYMENT.md](DEPLOYMENT.md); building the student installers is in
[PACKAGING_GUIDE.md](PACKAGING_GUIDE.md).

Contents

1. [What has and has not been verified](#1-what-has-and-has-not-been-verified)
2. [Components](#2-components)
3. [Prerequisites](#3-prerequisites)
4. [Topologies and network rules](#4-topologies-and-network-rules)
5. [First-run steps](#5-first-run-steps)
6. [Installing the student client](#6-installing-the-student-client)
7. [Staff access](#7-staff-access)
8. [Post-install verification](#8-post-install-verification)
9. [Removing an installation](#9-removing-an-installation)

---

## 1. What has and has not been verified

Read this before planning a date.

**Run during development, on one Windows 11 machine:**

- the backend, on SQLite, with its automated tests;
- the execution worker with the *development runner* (no isolation, `zig cc` as the C compiler);
- the student desktop client and the admin portal in development and test mode, with their automated
  tests, including end-to-end runs against a real backend process.

**Run once, in a validation environment (2026-11-26).** The server stack and the worker container
were built and run in two KVM virtual machines on one workstation (Ubuntu 24.04.5, Docker Engine
29.10.1, Compose 5.8.0), with throw-away certificates, no DNS name and no public address.
[DEPLOYMENT_VALIDATION.md](DEPLOYMENT_VALIDATION.md) has every observation and what that
environment cannot show:

| Item | Files | What was observed |
| --- | --- | --- |
| Container images | `infrastructure/docker/*.Dockerfile`, `infrastructure/docker/worker-entrypoint.sh`, `.dockerignore` | All build; the stack and the worker run from them |
| Compose stacks | `infrastructure/deployment/docker-compose.prod.yml`, `infrastructure/deployment/docker-compose.worker.yml` | Started, health checks, restarts, scaling |
| Reverse proxy | `infrastructure/nginx/nginx.conf`, `infrastructure/nginx/admin-static.conf` | Routing, WebSocket forwarding, TLS settings |
| Backup and restore | `infrastructure/backup/backup.sh`, `infrastructure/backup/restore.sh` | A backup and a restore on PostgreSQL 18 with synthetic records, and three refusals |
| The `isolate` sandbox in the worker container | `infrastructure/docker/isolate.conf`, `services/execution-worker/worker/sandbox/isolate.py` | Self-test 19 of 19 and the sandbox host suite, inside the container |

Not run there: a compile-and-run job from a student through the proxy to the worker and back, and
any use by a person from a second computer.

**Written but not run.** None of the following has been executed. Treat the first run of each as a
test of the files themselves, on a machine that holds no real data:

| Item | Files |
| --- | --- |
| The development Compose stack | `docker-compose.yml`, `infrastructure/nginx/admin-dev.conf` (parsed by Compose and by nginx only) |
| Monitoring | `infrastructure/deployment/prometheus.yml` and the `monitoring` profile |
| CI and packaging workflows | `.github/workflows/ci.yml`, `.github/workflows/package.yml` |
| macOS and Linux clients | the platform adapters and the DMG, AppImage and DEB installers |
| Code signing and notarisation | not configured |

The images `postgres:18-alpine`, `redis:8-alpine`, `nginx:1.30-alpine`,
`python:3.13-slim-bookworm`, `node:24-bookworm-slim` and `debian:bookworm-slim` were pulled, and
`isolate` was built at tag `v2.7` (also pinned by commit), in that run;
`docs/DEPLOYMENT_VALIDATION.md` lists their digests. The Prometheus exporter tags were only
checked to exist upstream on 2026-11-26. PostgreSQL and Redis outside the deployment are covered
by their own documents (`docs/POSTGRESQL_VALIDATION.md`).

Test results are in [TESTING_REPORT.md](TESTING_REPORT.md), measured load in
[PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md), and everything that is missing or unproven in
[KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## 2. Components

| Component | What it is | Where it runs | Listens on |
| --- | --- | --- | --- |
| Reverse proxy | nginx; terminates TLS, applies per-address limits | Server host | 443 (public), 80 (redirect to 443), 8443 (private, workers only) |
| Admin portal | Static files (React build) served by nginx | Server host, behind the proxy | 8080 inside the container network |
| Public API | `uvicorn app.main:app`; REST under `/api/v1`, WebSockets under `/api/v1/ws` | Server host, behind the proxy | 8000 inside the container network |
| Scheduler | The same image with `SECUREC_RUN_SCHEDULER=1`; deadlines, heartbeat ageing, job recovery, examination closing, retention | Server host; exactly one | nothing published |
| Internal API | `uvicorn app.internal_main:app`; serves `/internal/v1/worker/*` and `/internal/health` only | Server host, behind the proxy's private listener | 8100 inside the container network |
| PostgreSQL | All authoritative state; also the compile-job queue | Server host | 5432 inside the container network only |
| Redis | WebSocket fan-out between API processes and shared rate-limit counters; holds nothing durable. Required by the production configuration; if it stops answering, requests still succeed with per-process limits and delayed live updates | Server host | 6379 inside the container network only |
| Execution worker | `python -m worker`; compiles and runs student C code inside `isolate` | A **separate, dedicated Linux virtual machine** | nothing; outbound only |
| Student client | Electron desktop application | Each student's own laptop | nothing (a short-lived loopback listener during institutional sign-in only) |

The student laptop is untrusted: every authorisation, deadline and submission decision is made by the
server. See [ARCHITECTURE.md](ARCHITECTURE.md) and [THREAT_MODEL.md](THREAT_MODEL.md).

Student programs are never compiled or run on the API host or on the student's laptop. A container
is not treated as a sufficient boundary around student code: the worker's virtual machine is the outer
boundary (ADR-005 in [ARCHITECTURAL_DECISIONS.md](../ARCHITECTURAL_DECISIONS.md)).

## 3. Prerequisites

### Server host

- A 64-bit Linux host with Docker Engine and the Compose plugin, 2.20 or later, installed from
  Docker's own repository: `sudo sh scripts/deploy/install-docker.sh --add-user` does that on
  Ubuntu and Debian ([DEPLOYMENT.md](DEPLOYMENT.md), section 6, step 0). Run on Ubuntu 24.04
  with Docker Engine 29.10.1 and Compose 5.8.0.
- A DNS name for the service, for example `exam.example.edu`, and a TLS certificate for it that the
  students' operating systems already trust (see [section 4.3](#43-certificates)).
- A second name and certificate for the private worker listener, for example
  `exam-internal.example.edu`.
- Disk for the database volume and for backups. Capacity planning inputs are in
  [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md); do not size from guesses.
- Memory: each API process may hold `SECUREC_ARGON2_MAX_CONCURRENCY` x `SECUREC_ARGON2_MEMORY_KIB`
  for password hashing at peak (4 x 64 MiB with the defaults), in addition to its normal footprint.
  That peak is reached when a class signs in together and when an instructor issues examination
  credentials for a whole roster.
- PostgreSQL connections: every backend process opens at most 20 by default. See "Scaling" in
  [DEPLOYMENT.md](DEPLOYMENT.md) for the arithmetic against `max_connections`.

### Worker host

- A dedicated Linux virtual machine. It must run nothing else of value: no database, no API, no
  other secrets.
- A kernel with **cgroup v2** (the unified hierarchy). `isolate` is used in control-group mode.
- **Docker Engine 28 or later**, installed the same way. The worker container is not
  `privileged`, but it is given eight capabilities, no AppArmor profile and a writable cgroup
  tree (`writable-cgroups=true`, which older engines do not have), with a private cgroup
  namespace. That is still a great deal, and it is why the host is dedicated.
- Kernel settings the container requires and checks at every start, set by
  `sudo sh scripts/deploy/prepare-worker-host.sh`: core dumps not piped to a helper (a stock
  Ubuntu pipes them to `apport`; the script also disables `apport.service`), swap off, hard-link
  protection on. The container refuses to start on a host without them.
- Outbound network access to the server host's private listener (8443) and nothing else.

### Staff workstations

- A current desktop browser. The portal's end-to-end tests were run in Microsoft Edge only; see
  [PLATFORM_COMPATIBILITY.md](PLATFORM_COMPATIBILITY.md).

### Student laptops

- Windows 10 or 11 (64-bit) is the only platform on which the client has been executed. macOS and
  Linux builds exist as configuration only.
- The client needs no administrator rights to install on Windows (per-user installer) and makes no
  persistent change to operating-system security settings.

### Optional: institutional sign-in

- An OpenID Connect provider and a confidential client registration for it. Without one the system
  works with instructor-issued examination credentials and needs no internet access.

## 4. Topologies and network rules

Two layouts are supported. They use the same software and the same rules; they differ only in who
can reach the public listener.

### 4.1 LAN-only

```
 examination room(s)                server zone                      worker zone
 +------------------+   443   +-----------------------+   8443   +------------------+
 | student laptops  | ------> | proxy -> api, portal  | <------- | execution worker |
 | staff browsers   |         | scheduler, internal   |          | (dedicated VM)   |
 +------------------+         | PostgreSQL, Redis     |          +------------------+
                              +-----------------------+
```

- The server is reachable only from the campus network or the examination VLAN.
- No internet access is required during an examination if examination credentials are used for
  sign-in. Institutional sign-in needs the identity provider to be reachable from both the server and
  the students.
- Each laptop normally has its own address, so the per-address limits in the proxy behave as intended.

### 4.2 Internet-facing

- The proxy's ports 443 and 80 are reachable from the internet. Nothing else is.
- Students behind one shared address (campus NAT, a hostel gateway) count as **one client address**
  for every per-address limit. The proxy's limits and the application's per-address sign-in limit
  are sized for at least 500 students behind one address; password guessing is limited per
  identifier instead. For a larger group behind one address, raise them as described under "Rate
  limits and shared addresses" in [DEPLOYMENT.md](DEPLOYMENT.md). The sizing is arithmetic, not a
  measurement: prove it with the load test from the network students will use.

### 4.3 Certificates

- The packaged student client accepts only `https://` server addresses. The single exception is an
  installer provisioned with `"allowInsecureHttp": true` (see [PACKAGING_GUIDE.md](PACKAGING_GUIDE.md)),
  intended for a pilot on an isolated network. The server itself refuses to start in production mode
  unless its public URL is `https`, so plain HTTP is not a supported production configuration.
- The client does no certificate pinning and installs no certificate authority. The server
  certificate must chain to an authority that the student's operating system already trusts. For a
  LAN-only server the practical route is a publicly trusted certificate for an internal DNS name
  (issued by DNS validation). Installing a private root certificate on student-owned laptops is a
  persistent change to those machines; the application will not do it, and the institution should
  avoid requiring it.
- The worker verifies the private listener's certificate against public authorities by default. If
  that certificate comes from the institution's own authority, give the worker the authority's PEM
  bundle with `SECUREC_INTERNAL_CA_BUNDLE` (`infrastructure/deployment/worker-ca/README.md`). This
  concerns the worker VM only; it changes nothing on student laptops.

### 4.4 Network rules (both topologies)

These follow from the design and are not optional.

| Rule | Reason |
| --- | --- |
| PostgreSQL and Redis are never published on a host port | They hold everything; the Compose file puts them on an internal network |
| The internal API is served by its own process on its own listener (8443 through the proxy), and `/internal/` returns 404 on the public listener | The worker token must be useless from the public side |
| Port 8443 is bound to the worker-facing interface and firewalled to the worker VM's address | Only workers may claim jobs and post results |
| The worker VM accepts no inbound connections other than your own administration access | Nothing needs to call it |
| The worker VM's only permitted outbound connection is to the private listener | A program that escaped the sandbox must find nothing else to reach |
| The Docker socket is not mounted into any service | A compromised public service must not control the runtime |
| Only the public API has a route out of the server zone (Compose network `egress`), and it publishes no port there. The database, Redis, the scheduler and the internal API have none | Institutional sign-in must reach the identity provider; nothing else needs to call out. Restrict it in the host firewall to the provider's addresses, or remove it if you use examination credentials only |
| The public API runs with `SECUREC_SERVE_INTERNAL_API=0` and `SECUREC_DOCS_ENABLED=0` | The worker API and the interactive documentation are not for the public listener |
| Only the proxy publishes ports on the server host | One place to apply TLS and limits |

## 5. First-run steps

The commands are the ones in the header of each Compose file. They are run from the repository root
on the server host unless stated otherwise. They were run once, in a validation environment: see
section 1. `scripts/deploy/validate-deployment.sh` rehearses them on a scratch host.

1. **Get the code** onto the server host and onto the worker host (the worker image is built from the
   same repository).

2. **Create the configuration.** Copy `.env.example` to `.env` and fill it in. Never commit `.env`.

   ```sh
   cp .env.example .env
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # run three times
   ```

   Use one generated value each for `POSTGRES_PASSWORD`, `SECUREC_SECRET_KEY` and
   `SECUREC_WORKER_TOKEN`. The database password is placed inside a connection URL by the Compose
   file, so keep to the URL-safe characters that command produces. Set `SECUREC_INSTITUTION_NAME`,
   `SECUREC_PUBLIC_HOST` and `SECUREC_ALLOWED_EMAIL_DOMAINS`. Leave the `SECUREC_OIDC_*` values empty
   unless you are configuring institutional sign-in. Every setting is described in
   [DEPLOYMENT.md](DEPLOYMENT.md).

3. **Place the certificates.** Put four files in `infrastructure/nginx/certs/`: `fullchain.pem` and
   `privkey.pem` for the public name, `internal-fullchain.pem` and `internal-privkey.pem` for the
   worker listener. The folder's `README.md` describes each. Restrict the folder to root. Git
   ignores everything in it except that README, and `.dockerignore` keeps it out of image builds;
   never commit a key.

4. **Restrict the private listener.** In `infrastructure/nginx/nginx.conf`, add `allow <worker
   address>; deny all;` to the 8443 server block (a commented example is there), and set
   `SECUREC_INTERNAL_BIND` in `.env` to the server address on the worker-facing network. The value
   in `.env.example`, `127.0.0.1`, is deliberately one that no worker can reach.

5. **Start the server stack.**

   ```sh
   docker compose --env-file .env -f infrastructure/deployment/docker-compose.prod.yml up -d --build
   ```

6. **Create the schema.**

   ```sh
   docker compose --env-file .env -f infrastructure/deployment/docker-compose.prod.yml exec api python -m app.cli migrate
   ```

7. **Check the configuration.** In production mode this exits non-zero and lists every unsafe
   setting. The public API also refuses to start with any of them.

   ```sh
   docker compose --env-file .env -f infrastructure/deployment/docker-compose.prod.yml exec api python -m app.cli check-config
   ```

8. **Create the first administrator.**

   ```sh
   docker compose --env-file .env -f infrastructure/deployment/docker-compose.prod.yml exec api \
       python -m app.cli create-admin --email admin@example.edu --name "Site Administrator"
   ```

   With a terminal attached you are asked for a password. If you give none, or there is no terminal,
   a one-time password is generated and printed once; it must be changed at first sign-in.
   `SECUREC_ALLOWED_EMAIL_DOMAINS` restricts institutional sign-in and roster imports; it is not
   applied to this command, so check the address you type.

9. **Bring up the worker**, on the worker host. Its `.env` needs `SECUREC_INTERNAL_API_URL` (for
   example `https://exam-internal.example.edu:8443`), `SECUREC_WORKER_TOKEN` (the same value as on
   the server) and `SECUREC_WORKER_ID` (a name that differs on every worker host; the default is
   `worker-1`). Optional: `SECUREC_WORKER_CONCURRENCY`, and `SECUREC_INTERNAL_CA_BUNDLE` for a
   private certificate authority.

   ```sh
   docker compose --env-file .env -f infrastructure/deployment/docker-compose.worker.yml build
   docker compose --env-file .env -f infrastructure/deployment/docker-compose.worker.yml run --rm worker selftest
   docker compose --env-file .env -f infrastructure/deployment/docker-compose.worker.yml up -d
   ```

   Do not continue past a failed self-test. See [section 8](#8-post-install-verification).

Demonstration accounts (`python -m app.cli seed-demo`) exist for development only. The command
refuses to run in production, production refuses `SECUREC_DEMO_MODE`, and accounts created by it are
refused at sign-in when demonstration mode is off.

## 6. Installing the student client

- Build the installer yourself from this repository ([PACKAGING_GUIDE.md](PACKAGING_GUIDE.md)), with
  the server address provisioned into it. A provisioned address is locked: the student cannot point
  the client at another server.
- Distribute the installer and its SHA-256 checksum through an institution-controlled channel (the
  learning-management system, an internal file share). Do not publish examination builds on a public
  repository.
- **Windows:** the NSIS installer installs for the current user only and does not ask for elevation.
  An unsigned build triggers a SmartScreen warning; sign builds before real use.
- **macOS and Linux:** installers have not been built. Do not promise these platforms to students
  until someone has built, signed and run them; see
  [PLATFORM_COMPATIBILITY.md](PLATFORM_COMPATIBILITY.md).
- There is no automatic update. A new version is installed over the old one. The server refuses
  clients older than `SECUREC_MIN_CLIENT_VERSION` (or an examination's own minimum) when they try to
  join, with a message that names the required version.
- Ask students to install and run the practice (mock) examination before the real one. The client's
  preflight screen reports what it can and cannot enforce on that machine; an "unknown" result is
  never presented as a pass.

What the client keeps on the laptop: an installation identifier, the server address, and a recovery
copy of the student's own unsynchronised code, all inside the application's own user-data folder.
The recovery copy is encrypted with the operating system's credential storage where that is
available; where it is not (for example Linux without a keyring) it is stored unencrypted and the
preflight screen says so. The client does not read other files, record the screen, use the camera
or microphone, log keystrokes outside its own window, or keep running after the examination ends. See
[SECURITY_MODEL.md](SECURITY_MODEL.md) and [PRIVACY_POLICY_TEMPLATE.md](PRIVACY_POLICY_TEMPLATE.md).

## 7. Staff access

- Staff use the portal at `https://<SECUREC_PUBLIC_HOST>/`.
- The administrator created in step 8 creates the other accounts and courses, or enables
  institutional sign-in. Roles and duties are described in [ADMIN_GUIDE.md](ADMIN_GUIDE.md).
- The interactive API documentation is disabled in production. The static description is
  [API_DOCUMENTATION.md](API_DOCUMENTATION.md) and [openapi.json](openapi.json).

## 8. Post-install verification

Work through this list on every new installation and after every change to the proxy, the Compose
files or the firewall. Record who did it and when.

**Service**

- [ ] `https://<host>/api/v1/health` returns `status: ok`, the expected `version` and your
      institution name.
- [ ] `https://<host>/api/v1/health/ready` returns `ready: true` with `database: ok`, `redis: ok`,
      `execution_workers: ok` and a worker count of at least one. Readiness is decided by the
      database and Redis alone; a missing worker shows as `none-connected` and must be treated as a
      failure of this checklist even though the endpoint still answers 200.
- [ ] `python -m app.cli check-config` (step 7) prints "acceptable for production".
- [ ] `http://<host>/` redirects to `https://`.

**Exposure**

- [ ] `https://<host>/internal/v1/worker/claim` returns 404 from the public side.
- [ ] `https://<host>/api/v1/docs` returns 404.
- [ ] From a machine outside the server zone, ports 5432, 6379, 8000, 8080 and 8100 are closed.
- [ ] Port 8443 answers from the worker VM and from nowhere else.
- [ ] From the worker VM, nothing other than the private listener is reachable.
- [ ] No service in `docker compose ... config` mounts `/var/run/docker.sock`.

**Sandbox**

- [ ] `... run --rm worker selftest` prints `PASS` for every probe: ten functional probes and nine
      isolation probes (wall-clock limit, memory exhaustion, fork bomb, network access, host file
      access, environment and identity, visibility of other processes, compile-time inclusion of
      host files, compile bomb). The summary line reports the sandbox as `isolate`.
- [ ] The line "this sandbox does not isolate" does **not** appear.
- [ ] The portal's system page shows the worker under its own name, with sandbox `isolate` and a
      passed self-test. In production the server gives jobs only to such a worker and counts only
      such workers as available; any other is answered `403 WORKER_NOT_ACCEPTED`.
- [ ] Each worker host has a different `SECUREC_WORKER_ID`.

**Accounts**

- [ ] The administrator can sign in and was made to change a generated password.
- [ ] Signing in as `admin@college.edu` (a demonstration account name) fails.
- [ ] A roster row whose email is outside `SECUREC_ALLOWED_EMAIL_DOMAINS` is rejected in the import
      preview ("outside the institution's approved domains").

**End to end**

- [ ] The backend test suite has been run against your PostgreSQL version and the PostgreSQL
      migration test passes (see the pre-go-live checklist in [DEPLOYMENT.md](DEPLOYMENT.md)).
- [ ] A backup has been taken and restored on a scratch host
      ([BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md)).
- [ ] A mock examination with real student laptops has been run from sign-in to receipt, including
      one compile-and-run, one deliberate network interruption and one forced client restart
      ([EXAM_DAY_CHECKLIST.md](EXAM_DAY_CHECKLIST.md)).

No supervised pilot examination was conducted during development. The first one is yours.

## 9. Removing an installation

- **Server:** stop the stack with `docker compose ... down`. The database lives in the `db-data`
  volume; removing that volume destroys all examination data, so take and verify a final backup
  first and check your retention obligations.
- **Worker:** `docker compose ... down` on the worker host. The worker holds no data.
- **Student client:** uninstall through the operating system. The Windows uninstaller leaves the
  application's user-data folder in place (`deleteAppDataOnUninstall` is off) so that an accidental
  uninstall during an examination period does not destroy an unsynchronised recovery copy; it can be
  deleted by hand afterwards. The client installs no services, drivers or scheduled tasks.
