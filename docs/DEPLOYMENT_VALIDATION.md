# Deployment validation

What was run of the production deployment, where, what was observed, what that run exposed and
how it was fixed, and what is still unproven.

> **Run in one validation environment, on 2026-11-26, with a follow-up on 2026-12-01
> ([section 15](#15-follow-up-run-on-2026-12-01)).** The server stack ran in one KVM
> virtual machine and the worker container in another, on one workstation, with user-mode
> networking between them, certificates from a throw-away authority, no DNS name and no public
> address. That is a real Linux kernel, a real Docker Engine, real nginx, PostgreSQL, Redis and
> isolate, so the status used below is "Tested in production-like deployment". It is not the
> institution's server, network, certificate or load: [section 2](#2-the-environment-and-what-it-does-not-show)
> lists what it cannot show. Two things were not run on 2026-11-26 and were done in the follow-up:
> a compile-and-run job from a student through the proxy to the worker and back, and operation
> from a second computer (by scripts, with certificate verification; not yet with a browser or
> the student application).

Status words used here, and only these: *Not implemented*, *Implemented but untested*, *Tested
using mocks or simulation*, *Tested in development*, *Tested in production-like deployment*,
*Validated on physical hardware*, *Blocked by external requirements*, *Failed*, *Passed*.
"Tested in development" means: run on the Windows development machine, which has no container
runtime.

**Contents:** [1 Summary](#1-summary), [2 The environment](#2-the-environment-and-what-it-does-not-show),
[3 Results](#3-results), [4 What the run exposed](#4-defects-the-real-run-exposed-and-their-fixes),
[5 The earlier findings](#5-the-fifteen-defects-found-earlier-by-reading-confirmed-or-contradicted),
[6 Failed or not run](#6-what-is-failed-not-run-or-still-unproven),
[7 Versions and images](#7-versions-and-images), [8 Evidence](#8-evidence-files),
[9 Commands](#9-the-commands), [10 The worker](#10-the-execution-worker-what-it-is-given-and-why-it-has-its-own-vm),
[11 Second computer](#11-reaching-the-running-stack-from-a-second-computer),
[12 Static checks](#12-static-checks-on-the-development-machine),
[13 Inventory](#13-inventory-of-the-deployment-files), [14 Host requirements](#14-requirements-for-the-hosts)

## 1. Summary

| Question | Answer |
| --- | --- |
| Does the server stack work? | In the validation environment, yes: Compose accepts the files, the images build, the seven services start and become healthy, migrations apply, routing, WebSocket forwarding, TLS, network isolation, the production-configuration refusals, persistence, crash recovery of every service, and backup and restore with the repository's scripts all passed their checks in a complete run on the final files |
| Does the worker container work? | In the validation environment, yes: built on its own VM, its self-test passed 19 of 19 probes through the Compose file, and the sandbox host suite passed 47 of 47 inside the container. It connected to the server stack, was accepted, and has stayed connected |
| Was a student's program compiled and run end to end? | **Yes, in the follow-up on 2026-12-01** (section 15): a correct program printed its answer, one that does not compile came back with the compiler's diagnostics, and one that never ends was stopped at its time limit. The requests went through the public proxy; the worker ran them in isolate on the other VM. Run once from the server machine and once from a second computer |
| Did the real run expose defects that reading had not? | Yes, ten (section 4). Two matter beyond the validation: every request's query string, which can carry a one-time sign-in code, was being written to the API container's log; and the capability set written down by reading was wrong, in both directions |
| Did it contradict anything claimed earlier? | Yes: the worker does not need `privileged`; and removing API replicas is not free of failed requests (section 6) |
| What is still failed? | Removing API replicas while requests flow: about one request in forty was answered 504 |

## 2. The environment, and what it does not show

| | Server machine ("app") | Worker machine ("workerc") |
| --- | --- | --- |
| Kind | KVM guest (QEMU) on one workstation | the same |
| Operating system | Ubuntu 24.04.5 LTS, kernel 6.8.0-147-generic | the same |
| Size | 6 processors, 8 GB memory, 40 GB disk | 4 processors, 4 GB memory, 30 GB disk |
| Docker | Engine 29.10.1 (containerd image store, cgroup v2, systemd cgroup driver), Compose 5.8.0, installed with `scripts/deploy/install-docker.sh` | the same |
| Network | QEMU user-mode networking: the guest is 10.0.2.15, it sees its host as 10.0.2.2. Three ports of the workstation's loopback are forwarded to the guest: 8443 to 443, 8080 to 80, 9443 to 8443 | the same kind; no forward. It reaches the server machine through 10.0.2.2:9443 |
| Names and certificates | `exam.validation.test` and `exam-internal.validation.test`, in no DNS; certificates issued by the script from a throw-away authority, valid to 2026-12-26 | trusts that authority through `SECUREC_INTERNAL_CA_BUNDLE` |

What this environment therefore does **not** show:

- a publicly trusted certificate, its chain as students' computers see it, or its renewal;
- a real firewall. Nothing here has a public address; "unreachable from outside" was checked from
  the guest's own address and from the workstation through the three forwards. Whether `ufw` or a
  `DOCKER-USER` rule set closes a published port on your host is untested;
- the worker VM's outbound restriction. In this set-up the worker machine could also reach the
  public listener; a real worker VM must be firewalled to the worker listener alone;
- client addresses. Every request from outside the guest arrives from one address (10.0.2.2), so
  per-address limits, and what address nginx records for a student, were not exercised;
- load, capacity and the rate limits; a real class; a long examination;
- a reboot of the host or a restart of the Docker daemon;
- the monitoring profile (only parsed), institutional sign-in, IPv6;
- the packaged student client and a browser: no person has yet used the stack (section 11).

## 3. Results

One row per item asked for. "Checks" are the script's own `PASS` lines; the evidence file has
every command and its output. Rows 1 to 14 are from the last complete run on the final files
(`validation-20261126T173835Z.txt`, with `--allow-destructive`) unless another file is named.

| # | Item | Status | How and where it was run | Observed |
| --- | --- | --- | --- | --- |
| 1 | Validate Compose configuration | Tested in production-like deployment | `validate-deployment.sh`, step `config`, server machine. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | 6 of 6 checks. Compose 5.8.0 accepts the server file, the server file with the monitoring profile, the worker file and the development file; it refuses an environment without the required secrets |
| 2 | Build the images | Tested in production-like deployment | step `build`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | 5 of 5. Backend and portal images build (31 s the first time); the backend image runs as `securec`, carries its health check and imports the application. `docker compose build` built the backend image three times, once per service that uses it, without error |
| 3 | Start the required services | Tested in production-like deployment | step `start`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | 10 of 10. All seven services running and healthy; `nginx -t` inside the proxy succeeds; exactly seven services and no worker |
| 4 | Apply database migrations | Tested in production-like deployment | step `migrate`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | 5 of 5. `python -m app.cli migrate` twice; schema revision `0001`; the three append-only triggers exist; roles present. The run used the code as of 2026-11-26, which had one migration |
| 5 | Verify all health checks | Tested in production-like deployment | step `health`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | 14 of 14. Container health of all seven; liveness and readiness through the proxy (database ok, Redis ok); the internal API on 8443; `check-config` accepts the configuration |
| 6 | Verify reverse proxy routing | Tested in production-like deployment | step `routing`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | 18 of 18. Portal, portal fallback, API, sign-in location; 404 for `/internal/` and the API documentation on the public listener; the worker listener serves `/internal/` only, answers 401 without the worker token, and the server answers `WORKER_NOT_ACCEPTED` to a worker that did not report `isolate`; a query string appears in no container's log |
| 7 | Verify WebSocket forwarding | Tested in production-like deployment | step `websocket`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | 3 of 3. Upgrade through port 443 with the certificate verified (101), one frame from the client, one from the server (close 4401 `TOKEN_INVALID`); a disallowed origin is answered 403. No authenticated socket was held open |
| 8 | Verify TLS configuration | Tested in production-like deployment | step `tls`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | 18 of 18, with the throw-away certificates. TLS 1.2 and 1.3 accepted; 1.1 and 1.0 refused by the server's protocol-version alert; `AES128-SHA` refused; a wrong name rejected by the client; HSTS and `X-Content-Type-Options` exactly once; port 80 redirects with path and query |
| 9 | Verify private network isolation | Tested in production-like deployment | step `isolation` on the server machine, probing its own address 10.0.2.15; and `probe-from-outside.sh` run on the workstation through the forwards. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt, docs/evidence/deployment/outside-probe-20261126T153144Z.txt, docs/evidence/deployment/outside-probe-20261126T174753Z.txt | 32 of 32 on the machine: only the proxy publishes ports; `app` and `data` are internal; no privileged container, added capability or runtime socket; 5432, 6379, 8000, 8080, 8100 and 8443 do not answer on 10.0.2.15; `internal`, `scheduler`, `db` and `redis` have no route out while the API has one. From the workstation: with the worker listener bound to the guest's loopback it cannot be reached through the forward (TLS handshake fails); bound to 10.0.2.15 it answers, refuses a request without the token and serves nothing but `/internal/` |
| 10 | Verify production configuration validation | Tested in production-like deployment | step `prodconfig`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | 17 of 17. `check-config` refuses the development secret and token, a short secret, demonstration mode, SQLite, a missing Redis, plain HTTP, a wildcard origin, the worker API on the public application and automatic schema creation; the server process itself refuses to start in four of those cases; `seed-demo` is refused |
| 11 | Verify execution-worker isolation | Tested in production-like deployment | `validate-worker.sh --privileges` on the worker machine. Evidence: docs/evidence/deployment/worker-validation-20261126T175115Z.txt | 27 of 27. Self-test through the Compose file: 19 of 19 probes, nine of them isolation probes. Sandbox host suite inside the container: 47 passed. The entry point refuses a box directory that is not a tmpfs or not mode 0755, the host's cgroup namespace and a read-only cgroup tree. Each of the eight capabilities and two options is needed (section 10) |
| 12 | Verify persistent storage | Tested in production-like deployment | step `persistence`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | 8 of 8. A synthetic record survives `down` and `up`; the volume and the schema revision are unchanged |
| 13 | Verify service restart behaviour | Tested in production-like deployment | step `restart`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | 18 of 18. The API and the database, killed with SIGKILL from the host, are restarted by their policy and become healthy; readiness says 503 while the database is down and the API recovers without a restart; with Redis stopped liveness and an API request still succeed and readiness says 503; a recreated API container is found by the proxy without a reload; after stop and start the API starts after the database. Not covered: a host reboot, a daemon restart |
| 14 | Verify database backup and restoration | Tested in production-like deployment | step `backup`, with `infrastructure/backup/backup.sh` and `restore.sh`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | 19 of 19. The dump is written, read back, mode 600, its checksum verifies; `restore.sh` refuses without a confirmation, refuses a checksum mismatch, and fails on a truncated dump before touching the database and restarts what it stopped; after a restore the earlier record is present, the later one absent, the triggers exist, the replaced database is kept. Not exercised: a restore while an examination is `ACTIVE` |
| 15 | Verify operation from a second computer | Implemented but untested | A person with a browser and the packaged student application; the second computer must trust the validation authority. Section 11 | Not done by a person. What scripts can check from a second computer was done on 2026-12-01 and is row 21 |
| 16 | Scale the API to 2 and to 4 replicas; does the proxy find them without a reload? | Tested in production-like deployment | step `scale`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt | Yes. The second replica served requests from the proxy's next look-up (within ten seconds); with four, every replica served; all 120 requests were answered 200; the proxy's master process was the same before and after |
| 17 | Remove API replicas (4 to 1) while requests flow | Failed | step `scale`. Evidence: docs/evidence/deployment/validation-20261126T173835Z.txt, docs/evidence/deployment/validation-20261126T154752Z.txt | 1 of 40 requests was answered 504 after 6 s, in each of three runs after the fix of section 4 (R2); before it, one request hung until its client gave up at 20 s. Section 6 explains why and what to do |
| 18 | Staff and student sign-in through the proxy (synthetic examination) | Tested in production-like deployment | step `exam`. Evidence: docs/evidence/deployment/validation-20261126T174151Z.txt | 5 of 5. An administrator made with the command-line tool, an instructor, a course, a published examination and a roster were created through the proxy; the instructor and three students sign in; a wrong credential is refused |
| 19 | The worker connected to the server stack | Tested in production-like deployment | `validate-worker.sh --only connect` on the worker machine. Evidence: docs/evidence/deployment/worker-validation-20261126T175226Z.txt | The worker started with the deployed shape, passed its self-test (19 probes), verified the server's certificate with the private authority, and its requests for work are answered 200. Readiness on the server reported `workers: 1` when looked at on 2026-12-01; the container had then run for four days, healthy, with no restart. The evidence file itself says "Failed (1 of 4 checks)": that check counted the one 403 at start as a failure, which was the check's mistake (section 4: R9, and the worker's first request for work) |
| 20 | A compile-and-run job from a student, through the proxy, to the worker and back | Tested in production-like deployment | step `exam`, 2026-12-01, on the updated stack. Evidence: docs/evidence/deployment/validation-20261201T082223Z.txt | 6 of 6. Three students sign in, a wrong credential is refused, a correct program prints its answer, one that does not compile comes back with the compiler's diagnostics, one that never ends is stopped at its time limit. The worker was the container on the second guest, connected through the worker listener over TLS |
| 21 | Operation from a second computer, as far as scripts can check it | Tested in production-like deployment | 2026-12-01, from the Windows development laptop through an SSH tunnel to the public listener, every request verified against the validation authority. Evidence: docs/evidence/deployment/second-computer-20261201T082448Z.txt | Health; the portal (200); plain http redirected (301); the worker interface absent (404); a request without the authority fails verification; staff sign-in; a token renewal repeated with its retry key; the monitoring WebSocket, and a foreign origin refused (403); three students sign in; a bound credential refused from another device; a compile-and-run job. No browser, no student application |

## 4. Defects the real run exposed, and their fixes

None of these was found by reading.

| # | Where | What the run showed | Fix | Fix observed? |
| --- | --- | --- | --- | --- |
| R1 | `infrastructure/docker/backend.Dockerfile` (CMD), `docker-compose.prod.yml` (`internal` command) | **Query strings were logged.** uvicorn's own access log was on, beside the application's. It prints the whole request line: a request for `/api/v1/auth/config?code=...` put the code in the API container's log. Sign-in redirects carry one-time codes there, and the design says no log holds them | `--no-access-log` in both commands; the application's own access line, which omits the query string, remains | Yes: a new check sends a marked query string and finds it in no container's log |
| R2 | `infrastructure/nginx/nginx.conf` | When the API went from four replicas to one, one request hung until its client gave up after 20 s (nginx logged 499 after 20.001 s; that line was read from the proxy's log by hand, the evidence file of that run records only that one request was not answered 200). nginx still held the addresses of the removed containers, a connection to such an address is not refused but never answered, and nginx's connect time-out defaults to 60 s | `proxy_connect_timeout 3s` | Partly: the request now ends after 6 s, but with 504. See section 6 |
| R3 | `infrastructure/docker/worker-entrypoint.sh`, new `scripts/deploy/prepare-worker-host.sh` | A stock Ubuntu 24.04 host pipes core dumps to `apport` (`kernel.core_pattern = \|/usr/share/apport/apport ...`) and enables `apport.service`. A program crashing in the sandbox would have started that helper outside it. Nothing in the deployment files checked or set this | The entry point refuses, in every mode, a host whose core pattern is a pipe, that has swap on or hard-link protection off; the script sets them | Yes: on the unprepared worker machine the container refused with that message; after the script the self-test passed |
| R4 | `infrastructure/docker/worker-entrypoint.sh` | The entry point created the box directory if it was missing, so a container started without the tmpfs would have put boxes on the container's disk | It refuses unless the directory is a size-limited tmpfs owned by root, mode 0755, without `noexec` | Yes: four refusals in the worker evidence |
| R5 | `infrastructure/deployment/docker-compose.worker.yml`, `docker-compose.yml`, CI | **The worker does not need `privileged`**, and the capability list written down by reading was wrong both ways: it lacked `NET_ADMIN` (isolate brings up the loopback interface of each box: `SIOCSIFFLAGS on 'lo' failed`) and contained `KILL` and `SYS_RESOURCE`, which are not needed. Docker's system-call filter and masked paths can stay on; only AppArmor has to be off; and Docker 28 and later can make the cgroup tree writable without `privileged` | The Compose files give eight capabilities, `apparmor=unconfined` and `writable-cgroups=true`, and no longer `privileged: true` | Yes: self-test 19 of 19 and host suite 47 passed with that shape; each of the ten taken away makes the self-test fail |
| R6 | `infrastructure/docker/worker.Dockerfile` (target `validation`), entry point mode `host-suite` | The sandbox host suite could not run in the container at all: the deployed image has no pytest and no tests. With the tests first placed in `/app/tests` the suite could not even be collected (it works out the repository's location from its own path) | A `validation` build target adds pytest and the tests under a path shaped like the repository, linked to the deployed worker files; the entry point has a `host-suite` mode; the deployed image stays without either | Yes: 47 passed |
| R7 | `infrastructure/docker/worker.Dockerfile`, entry point mode `check-environment` | isolate's own `isolate-check-environment` was not in the image | Copied in; run read-only (never with `--execute`, which would change the host) | Yes: its cgroup, swap, core-pattern and hard-link checks pass. It also reports address-space randomisation and transparent huge pages as on; those are about repeatable timings, not isolation, and are left as they are |
| R8 | `infrastructure/docker/worker-entrypoint.sh`, `docker-compose.worker.yml` | A worker that fails its self-test exits with status 2, and the restart policy would have run the hostile probes again every half minute for ever | The entry point supervises the worker: on status 2 it keeps the container up with nothing in it, marks it unhealthy and says why; a crash still restarts | Not observed: no self-test failed in a started worker during the run. **Implemented but untested** |
| R9 | `scripts/deploy/validate-worker.sh`, `validate-deployment.sh` | Mistakes in the validation scripts that only a real run could show: pytest's summary was suppressed by a doubled `-q`, so a passing suite was reported as failed; `docker image ls` was given two repositories and recorded an error; the connect check counted any 403 in the worker's log as a failure; the scale step counted two log lines per request while uvicorn's access log was on | Corrected. The last two corrections (image identifiers, the connect check) were made after the run and have **not been run** | First and last: yes. The other two: no |
| R10 | `docs/DEPLOYMENT.md`, new `scripts/deploy/install-docker.sh` | The documents did not say how to install Docker | Step 0 of the server procedure, and a script with Docker's own installation commands | Yes: both machines were installed with it |

Two findings are in code this work does not own and were **not changed**:

- **The worker asks for work before its first heartbeat.** At start its first request is answered
  `403 WORKER_NOT_ACCEPTED`, because the server has not yet been told about its self-test; it
  retries a second later and is accepted. Harmless, but it is a refusal in the log of every start.
  `services/execution-worker/worker/scheduler/loop.py`: the slot threads and the heartbeat thread
  start together; one heartbeat before the slots start would remove it.
- **One test of the sandbox host suite depends on the speed of the machine.**
  `services/execution-worker/tests/test_isolate_host.py:784` requires a control compile to take
  more than 1.0 s. It took 0.97 to 1.00 s here, so the test failed in four of six extra runs, in
  every shape including `privileged`, and passed in the two scripted runs. It is not a sandbox
  failure.

Observed and left as they are: Redis warns at start that memory overcommit is off and that it
needs no password (it has no persistence here and is on the internal network only); the scheduler
logs an error every second from the first start until the migration has been applied.

## 5. The fifteen defects found earlier by reading: confirmed or contradicted

| # | Earlier finding and fix | What the run showed |
| --- | --- | --- |
| D1 | `nginx:1.27-alpine` replaced by `nginx:1.30-alpine` | Confirmed to work: pulled, accepts the configuration, serves |
| D2 | Upstream names re-resolved at run time (`resolve`) | Confirmed: a recreated API container and new replicas are reached without a reload. **Contradicted in one respect:** the claim that nothing fails when containers change. Removing replicas loses a request (row 17) |
| D3 | Duplicate security headers hidden | Confirmed: HSTS and `X-Content-Type-Options` arrive exactly once |
| D4 | Explicit TLS 1.2 cipher list | Confirmed: `AES128-SHA` is refused; TLS 1.2 and 1.3 connect |
| D5 | isolate `v2.0` replaced by `v2.7` | Confirmed to build on Debian bookworm at the pinned commit and to work with the worker: self-test and host suite pass; the system-call filter does not stop GCC. The 2.0 timing defect itself was not reproduced (2.0 was not run) |
| D6 | The entry point prepares control groups itself | Confirmed on kernel 6.8 with cgroup v2 |
| D7 | `SECUREC_INTERNAL_CA_BUNDLE` passed explicitly | Confirmed: the worker verified the server's certificate with a private authority given that way |
| D8 | `backup.sh` corrections | Confirmed on PostgreSQL 18: dump, read-back from standard input, checksum that verifies from its own directory, mode 600, no partial file |
| D9 | `restore.sh` rewritten | Confirmed on PostgreSQL 18: `DROP DATABASE ... WITH (FORCE)`, restore into a new database, the two renames in one transaction, migration before start, scheduler started when no examination is `ACTIVE`, safe failure on a truncated dump. Not exercised: the branch that holds the scheduler back |
| D10 | `.dockerignore` patterns | The images build with it. The case it guards against (an `.env` file inside a workspace) was not present, so not exercised |
| D11 | Redis health check | Works: the container becomes healthy |
| D12 | Quoted matrix names in `package.yml` | Not run: no workflow has ever executed |
| D13 | CI corrections | Not run. **One statement is contradicted:** a tmpfs without `mode=` was not 1777 on Docker 29.10.1 but 2755 at that path; the entry point refuses it either way |
| D14 | Database time-outs passed through | Compose accepts them; their effect was not exercised |
| D15 | Health checks for `proxy` and `admin-web`; longer stop time | The health checks work. The stop time was not measured |

Also listed as unverified before and now observed: the three services that build one image tag
(works; the image is built three times); the portal's `npm ci` limited to three workspaces under
Node 24 (works); the Debian package names (work); `docker exec` and health checks in a container
whose root control group has been rearranged (the worker's health check runs there every 30 s and
passes).

## 6. What is Failed, not run, or still unproven

**Failed: removing API replicas while requests flow (row 17).** When replicas are removed, nginx
holds their addresses until its next look-up, at most ten seconds. A request sent to such an
address waits for the connect time-out (3 s), then tries the next address. If the look-up happens
while a request is in that state and leaves a single address, nginx stops retrying and answers
with the last error, 504 (its round-robin code sets the number of tries to zero when the group has
become a single server). Observed: one request in forty, 6.002 s, two connect time-outs in the
proxy's log (`validation-20261126T154752Z.txt`). A shorter look-up interval or time-out moves the
window but does not close it, and no nginx setting was found that does. What to do: **change the
number of API replicas only outside examinations**, as for upgrades; clients retry a failed
request. Adding replicas, and replacing a container, lost nothing.

**Not run:**

| What | Why | How to run it |
| --- | --- | --- |
| A browser and the packaged student application from a second computer (rest of row 15) | Needs a person, and the second computer must trust the validation authority | Section 11 |
| The corrected connect check and image identifiers of `validate-worker.sh` (R9) | **Run on 2026-12-01**: build 4 of 4 checks, connected to a server 4 of 4 | Section 15 |
| A real certificate, DNS name, firewall and the institution's server | Not available in this environment | Section 2 |
| Parking of a worker that refuses to start (R8) | No self-test failed during the run | Start the worker with a wrong `SECUREC_INTERNAL_API_URL` scheme (`http://`): it must stay up, unhealthy, without restarting |
| A restore while an examination is `ACTIVE` (D9) | The synthetic examinations were never started before a restore | Start one, then run the `backup` step by hand |
| The monitoring profile | Only parsed | `docker compose ... --profile monitoring up -d`; `postgres-exporter:v0.17.1` predates PostgreSQL 18 |
| The CI workflows | The repository has no remote | First push |
| Everything in section 2 | The environment | The institution's own hosts |

**Still unproven by anything:** the reduced capability set on another kernel or Docker version
(it was run on kernel 6.8 and Docker 29.10.1 only; `writable-cgroups` needs Docker 28 or later);
capacity; the rate limits; Python's transitive dependencies are not pinned.

## 7. Versions and images

Server machine, as running on 2026-12-01. The images were built on 2026-11-26 from the Git tree
`fb38f6bdf18970176b102aebb2605c63a2a992a8`; the API image contains the migration `0001` only, so
the running stack is the code from **before** the second migration and
`SECUREC_REFRESH_RETRY_WINDOW_SECONDS`.

| Image | Identifier (as Docker reports it on that machine) |
| --- | --- |
| `nginx:1.30-alpine` | `sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3` |
| `postgres:18-alpine` | `sha256:0115267ab5a509022df9319c77be365cef335adb71556c75f60f5360ee247e71` |
| `redis:8-alpine` | `sha256:5af80107c1eeecb484a2269b80a26d12bfa6521787da4663bd9f19f60a163483` |
| `securec/backend:0.1.0`, built 2026-11-26T17:38:39Z | `sha256:d29ca34a6b526f52404f306aef953920dad79daf827e1f26f505cffdd3166ea7` |
| `securec/admin-web:0.1.0`, built 2026-11-26T15:28:34Z | `sha256:4d2229ae15cc442ca3e42597dcfc83198c812024205eee8bc57f53760bebca37` |
| base of the backend: `python:3.13-slim-bookworm` | `sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3` |
| base of the portal build: `node:24-bookworm-slim` | `sha256:873f586f3794f52281bd039bf02c048a0be08fde619338f9941bad1eb6b34530` |

Worker machine. Built on 2026-11-26 from the Git tree `cfab916a70878c7d57079da409c3b08ead8c1b13`.

| Image | Identifier |
| --- | --- |
| `securec/worker:0.1.0`, built 2026-11-26T17:51:18Z; the running container uses it | `sha256:7eb23fbe597a8295bddb6037a6f840a37336e3f75845f19d8f0e0814706683e2` |
| `securec/worker-validation:0.1.0` (never deployed) | `sha256:a290601512794e10aacdf747abbaa10b72efbe343df7b24d874ad0a5b4481961` |
| base: `debian:bookworm-slim` | `sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e` |
| isolate | 2.7, built from Git tag `v2.7`, commit `8f185bb37f3f23e29b33b0c7727c91c13429abe3` |

The monitoring images (`prom/prometheus:v3.5.0`, `prom/blackbox-exporter:v0.27.0`,
`quay.io/prometheuscommunity/postgres-exporter:v0.17.1`, `oliver006/redis_exporter:v1.74.0`) were
checked to exist in their registries on 2026-11-26 and were not pulled.

## 8. Evidence files

All in `docs/evidence/deployment/`, exactly as the scripts wrote them. Times are UTC, 2026-11-26.
Generated secrets, passwords and tokens are masked by the scripts.

| File | What it is |
| --- | --- |
| `validation-20261126T152802Z.txt` | First contact: `--only config,nginx` |
| `validation-20261126T152817Z.txt` (+ `-build`) | First complete non-destructive run. Everything it checked passed, with the files as they were before R1 and R2 |
| `validation-20261126T153149Z.txt` (+ `-build`) | First complete destructive run |
| `validation-20261126T153611Z.txt` | First scale run: the request that hung (R2) |
| `validation-20261126T154247Z.txt` (+ `-build`) | Complete destructive run after R1 and R2 |
| `validation-20261126T154752Z.txt` | Scale run that records the proxy's log: the 504 and its two connect time-outs |
| `validation-20261126T173833Z.txt` | Teardown before the final runs |
| `validation-20261126T173835Z.txt` (+ `-build`) | **The final complete destructive run** (rows 1 to 14, 16, 17) |
| `validation-20261126T174151Z.txt` (+ `-build`) | The final non-destructive run with the worker listener bound to 10.0.2.15; the stack it started is the one left running |
| `outside-probe-20261126T153144Z.txt` | Probe from the workstation, worker listener bound to the guest's loopback |
| `outside-probe-20261126T174753Z.txt` | Probe from the workstation, worker listener bound to 10.0.2.15 |
| `worker-validation-20261126T173808Z.txt` (+ `-build`) | First worker run, still `privileged`: self-test 19 of 19; the suite reported failed by the script's own mistake (R9); the first reduced sets fail for want of `NET_ADMIN` |
| `worker-validation-20261126T175115Z.txt` (+ `-build`) | **The final worker run** with the deployed shape (row 11) |
| `worker-validation-20261126T175226Z.txt` | The worker connected to the server stack (row 19) |

Not in any file, and run by hand on the worker machine: the search for the smallest capability set
(the host suite with eight and with ten capabilities, twice each, and once `privileged`). Its
outcome is repeated by the scripted `privileges` step of the final worker run, except for the
host-suite repetitions, which are reported in section 4 from the terminal output only.

## 9. The commands

On the server host, in a checkout of this repository:

```sh
sudo sh scripts/deploy/install-docker.sh --add-user          # then log out and in
scripts/deploy/validate-deployment.sh                        # non-destructive; leaves the stack up
scripts/deploy/validate-deployment.sh --allow-destructive    # the complete run; removes its stack at the end
scripts/deploy/validate-deployment.sh --only exam            # sign-in, and a compile-and-run job if a worker is connected
scripts/deploy/validate-deployment.sh --allow-destructive --only teardown
```

On the worker host:

```sh
sudo sh scripts/deploy/install-docker.sh --add-user
sudo sh scripts/deploy/prepare-worker-host.sh                # --check reports without changing anything
scripts/deploy/validate-worker.sh --privileges               # build, refusals, self-test, host suite, need of each privilege
scripts/deploy/validate-worker.sh --connect                  # needs .env; leaves the worker running
scripts/deploy/validate-worker.sh --only stop
```

From any other machine, with only bash and curl:

```sh
CA_PEM="$(cat validation-ca.pem)" bash scripts/deploy/probe-from-outside.sh --server <address> --public-host <name>
```

`validate-deployment.sh` uses only the Compose project `securec-validate`, refuses a host that has
containers of `securec-exam` or `securec-exam-worker`, never starts a worker, never prints a
resolved Compose configuration, and runs its destructive steps (`persistence`, `restart`, `scale`,
`backup`, `teardown`) only with `--allow-destructive`. `validate-worker.sh` uses only the project
`securec-validate-worker` and refuses a host that has containers of the server stack.

## 10. The execution worker: what it is given, and why it has its own VM

**What it is given** (`docker-compose.worker.yml`), each shown to be needed by taking it away and
running the self-test (`worker-validation-20261126T175115Z.txt`, step `privileges`):

| Given | Without it |
| --- | --- |
| `SYS_ADMIN` | `Cannot run proxy, clone failed`: no namespaces, no mounts |
| `NET_ADMIN` | `SIOCSIFFLAGS on 'lo' failed`: isolate brings up the loopback interface of each box |
| `SYS_CHROOT` | `Chroot failed` |
| `SETUID`, `SETGID` | the entry point cannot become the `worker` user; isolate cannot become the box user |
| `CHOWN` | `isolate --init failed: Cannot chown box` |
| `FOWNER` | `Cannot chmod ./tmp/tmp` |
| `DAC_OVERRIDE` | `Cannot open directory box` |
| `apparmor=unconfined` | `Cannot privatize mounts: Permission denied`: Docker's default profile forbids mounting |
| `writable-cgroups=true` (Docker 28 or later) | the entry point refuses: the cgroup tree is read-only |
| a private cgroup namespace, a size-limited tmpfs for the boxes | the entry point refuses |

**What `privileged: true` would add, and the worker runs without:** every other capability
(`SYS_MODULE`, `SYS_RAWIO`, `SYS_PTRACE`, `SYS_TIME`, `SYS_BOOT`, `KILL`, `SYS_RESOURCE`, ...);
access to all of the host's devices; no system-call filter; unmasked `/proc` and `/sys`. The
self-test passes in a privileged container too; it is simply more than is needed. This was run on
one kernel and one Docker version.

**Why its own VM all the same.** `SYS_ADMIN` without AppArmor is a great deal: a process with it
can mount file systems and create namespaces at will. The container is therefore not counted as a
security boundary. The boundary around student code is isolate; if a kernel bug or an isolate bug
lets a program out of its box, it is root in that container, which must be assumed to mean root on
that machine. So the machine holds nothing worth having: no database, no API, no signing key, no
other student's work at rest. Its only secret is the worker token, which can claim compile jobs
and post their results and nothing else. The server does not trust the worker either: in
production it gives jobs only to a worker that reports the `isolate` sandbox and a passed
self-test, which row 6 observed. This is ADR-005. It is also why no service that faces the
internet is privileged, adds a capability or mounts the Docker socket, and why the static suite
fails if one ever does.

**What the host must be like** is in `docs/DEPLOYMENT.md`, section 9, and checked by the entry
point: no piped core dumps, no swap, hard-link protection, cgroup v2.

## 11. Reaching the running stack from a second computer

The stack started by the final non-destructive run is still up on the server machine, with the
worker connected. Its only way in from outside is the workstation's loopback port 8443, which is
forwarded to the proxy's 443.

1. Tunnel that port to the second computer's port **443**:
   `ssh -L 443:127.0.0.1:8443 <the workstation>`. Use local port 443, not 8443: the stack allows
   the origin `https://exam.validation.test` only, so with another port in the address the
   portal's live WebSocket is refused and the redirect from port 80 leads nowhere.
2. Make the name resolve: add `127.0.0.1 exam.validation.test` to the second computer's hosts file.
3. Trust the authority: copy `infrastructure/nginx/certs/validation-ca.pem` from the server
   machine's checkout (it is a public certificate, valid to 2026-12-26) and either import it as a
   trusted root for the test and remove it afterwards, or give it to curl with `--cacert`.
4. Open `https://exam.validation.test/` (the portal). The API answers at
   `https://exam.validation.test/api/v1/health`. The student client takes
   `https://exam.validation.test` as its server address.
5. Sign-in details are in `.env.securec-validate.exam.json` in the server machine's checkout
   (mode 600): an administrator, an instructor, and three students with their credentials and the
   examination's access code. They are not in this repository and must not be put there. The
   examination they belong to is published and has not been started.

Then, as a person: sign in as the instructor, open the examination's monitoring page and confirm
in the developer tools that the WebSocket to `/api/v1/ws/monitor/...` opens and stays open; with
the student client, sign in with a roll number and credential, join with the access code, and
after the instructor starts the examination confirm that the timer runs and that "Run" returns a
result (that is also the first end-to-end job, row 20).

**To stop it.** On the server machine, `scripts/deploy/validate-deployment.sh --allow-destructive
--only teardown` removes the containers, networks, volumes, the generated environment file, the
sign-in details and the generated certificates. On the worker machine,
`scripts/deploy/validate-worker.sh --only stop` removes the worker container; its `.env` holds the
worker token and should be deleted with it.

## 12. Static checks on the development machine

```powershell
.venv\Scripts\python.exe -m pytest tests/deployment -p no:cacheprovider
```

Result on 2026-12-01, Windows 11, Python 3.13.5, with PyYAML installed: **183 passed,
0 failed, 0 skipped**. Status: **Tested in development**. The suite reads the files and starts
nothing. Besides what it asserted before the run (ports, privileges, structure, production
settings, secrets, nginx contexts and routing, script syntax and line endings, Dockerfiles,
workflows), it now also holds the findings of the run in place: no process writes query strings
to its log (R1); a vanished upstream address is given up within five seconds (R2); the entry point
checks the host and the box directory before preparing anything (R3, R4); no container is
privileged and the worker has exactly the eight capabilities and two options that were validated,
in the Compose files, the validation script and the CI job alike (R5); the validation build target
exists and the deployed image is the last stage (R6, R7); a refusing worker is parked (R8). It
also checks this document: a row of section 3 whose status claims a run must name evidence files
that exist.

The scripts were first exercised on Windows with stand-ins for `docker` and `curl` (**Tested using
mocks or simulation**). That found shell mistakes before the real run; it is superseded by the
real run for everything the real run covered.

## 13. Inventory of the deployment files

| File | What it is | Status |
| --- | --- | --- |
| `infrastructure/deployment/docker-compose.prod.yml` | Server stack; optional `monitoring` profile | Tested in production-like deployment (the monitoring profile: Implemented but untested) |
| `infrastructure/deployment/docker-compose.worker.yml` | Worker stack for the dedicated VM | Tested in production-like deployment |
| `docker-compose.yml` | Development stack on one machine | Implemented but untested (parsed by Compose only) |
| `infrastructure/deployment/prometheus.yml` | Scrape configuration | Implemented but untested |
| `infrastructure/docker/backend.Dockerfile`, `admin-web.Dockerfile` | Server images | Tested in production-like deployment |
| `infrastructure/docker/worker.Dockerfile`, `worker-entrypoint.sh`, `isolate.conf` | Worker image, entry point, isolate configuration | Tested in production-like deployment (parking of a refusing worker: Implemented but untested) |
| `infrastructure/nginx/nginx.conf`, `admin-static.conf` | Proxy and portal configuration | Tested in production-like deployment |
| `infrastructure/nginx/admin-dev.conf` | Development only | Implemented but untested (`nginx -t` accepts it) |
| `infrastructure/backup/backup.sh`, `restore.sh` | Backup and restore | Tested in production-like deployment |
| `scripts/deploy/install-docker.sh` | Docker from Docker's repository | Tested in production-like deployment (Ubuntu 24.04; not Debian) |
| `scripts/deploy/prepare-worker-host.sh` | Kernel settings the worker container requires | Tested in production-like deployment (the swap branch was not needed there: Implemented but untested) |
| `scripts/deploy/validate-deployment.sh`, `synthetic_exam.py`, `probe-from-outside.sh` | Server validation | Tested in production-like deployment (the job part of `synthetic_exam.py`: Implemented but untested) |
| `scripts/deploy/validate-worker.sh` | Worker validation | Tested in production-like deployment, except the two corrections of R9 |
| `.dockerignore`, `.env.example` | Build context exclusions; variables | Tested in production-like deployment as far as the builds and Compose used them |
| `.github/workflows/ci.yml`, `package.yml` | Continuous integration, installers | Implemented but untested |
| `tests/deployment/test_deployment_static.py` | Static checks | Tested in development |

## 14. Requirements for the hosts

Changed by the run where marked.

| Requirement | Value |
| --- | --- |
| Operating system | 64-bit Linux, x86-64. Run on Ubuntu Server 24.04.5 only |
| Docker Engine | From Docker's repository (`scripts/deploy/install-docker.sh`), rootful. **28 or later on the worker host** (for `writable-cgroups`); run with 29.10.1 |
| Docker Compose | The plugin, 2.20 or later; run with 5.8.0 |
| Server host | At least 2 processors, 4 GB memory, 20 GB free disk for a validation run (an estimate; memory use was not measured). The five images of the server stack take about 1.1 GB |
| Worker host | **A separate, dedicated virtual machine**: cgroup v2; core dumps not piped, `apport` off, swap off (`scripts/deploy/prepare-worker-host.sh`); outbound to the server's worker listener only; no inbound except administration; no credential other than its own `.env` |
| DNS and certificates | Two names and four certificate files (`infrastructure/nginx/certs/README.md`). Without them the validation script issues throw-away ones |
| Firewall, inbound on the server | 80 and 443 from clients; 8443 from the worker VM only; nothing else. `ufw` does not filter ports Docker publishes: use the `DOCKER-USER` chain or a firewall in front, and prove it from another machine |
| Network during builds | Docker Hub, `deb.debian.org`, `pypi.org`, `registry.npmjs.org`; on the worker host also `github.com` (isolate) |

## 15. Follow-up run on 2026-12-01

Five days after the first run the same two VMs were still up (the stack and the worker container
had run without a restart since 2026-11-26). The application had changed in between, so the
follow-up did what an operator does for an update, and then ran what had been left out.

**Update of a running deployment.** The current source was copied to the server VM and
`scripts/deploy/validate-deployment.sh --only build,start,migrate,health,exam` was run against the
running stack. The images were rebuilt, the services recreated, and **the second migration
(`0002`, one new column) was applied to the database that had been in use since 2026-11-26**:
"schema revision recorded: 0002". This is the first time an upgrade of an existing database, as
opposed to building a new one, has run.

**Then every non-destructive step again, on the updated stack**
(`--only migrate,health,routing,websocket,tls,isolation,prodconfig,exam`,
`docs/evidence/deployment/validation-20261201T082223Z.txt`):

| Step | Result |
| --- | --- |
| Apply database migrations | Passed (5 checks) |
| Verify all health checks | Passed (14) |
| Verify reverse proxy routing | Passed (18) |
| Verify WebSocket forwarding | Passed (3) |
| Verify TLS configuration | Passed (18) |
| Verify private network isolation | Passed (30) |
| Verify production configuration validation | Passed (17) |
| Synthetic examination, sign-in, compile-and-run job | Passed (6) |

The destructive steps (persistence, restart, scale, backup, teardown) were not repeated; their
results are those of 2026-11-26.

**The worker container, rebuilt from the final worker code** on its VM
(`worker-validation-20261201T082641Z.txt` and `...083021Z.txt`): refusals of a wrongly shaped
container 5 of 5, self-test as deployed 19 of 19 probes, isolate's own environment check 4 of 4,
connected to the server 4 of 4, sandbox host suite in the container 47 passed. The first of the
two runs had 46 passed and 1 failed: a control in one test required an undisturbed compile to
take more than 1.0 s and it took 0.99 s on this machine. That bound was a margin chosen by hand,
not a property of the sandbox; it is now 0.75 s (one and a half times the delay it guards), and
the suite passed in the container and, the same day, on the host route (47 passed).

**From a second computer** (the Windows development laptop, through an SSH tunnel to the public
listener; `second-computer-20261201T082448Z.txt`). Every request verified the certificate against
the validation authority, and a request without that authority failed verification, as it should.
Observed: health; the portal (200); plain http redirected (301); the worker interface absent from
the public listener (404); an instructor's sign-in; a token renewal repeated with its retry key
accepted by the deployed server; the monitoring WebSocket opened, sent its snapshot and answered a
ping; the same WebSocket from another origin refused (403); three students signed in with their
examination credentials; one of those credentials refused from another device; a wrong credential
refused; and a student's three programs compiled and run by the worker. **Not done:** a browser
and the packaged student application, which need that laptop to trust the validation authority.

**What the follow-up corrected in the scripts** (found by running them a second time):

| Where | What was wrong | Correction |
| --- | --- | --- |
| `validate-deployment.sh`, every step after `start` | Only the `start` step found out which authority signed the certificates, so a run of single steps failed at its first request with a certificate error | Every step that needs the stack now does |
| `validate-deployment.sh`, health step | It required that no execution worker be connected, which is no longer true once a validated worker has been attached | It accepts "none connected" or the connected ones |
| `synthetic_exam.py` | Each run signed the students in from a new random device. The server binds a credential to the first device, so the second run was refused, correctly (`CREDENTIAL_ALREADY_USED`) | The device of each synthetic student is kept with the sign-in details; for details from before that, new credentials are issued, as an invigilator would. The script now also checks that a bound credential is refused elsewhere |
| `services/execution-worker` | The worker asked for work before its first heartbeat, so every start logged one refused claim | The heartbeat goes first (unit test) |

**Still as on 2026-11-26:** the Failed item (removing API replicas loses a request), the parking
of a refusing worker (never observed), a restore while an examination is active by the scripts
themselves, the monitoring profile, the CI workflows, and everything section 2 says this
environment cannot show.
