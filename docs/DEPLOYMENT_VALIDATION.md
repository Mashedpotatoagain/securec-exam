# Deployment validation

What has been checked about the production deployment files, what was wrong with them, what is
still unproven, and the exact procedure for proving it on a container host.

> **Nothing in this document was run in a container.** The development machine is Windows 11 with no
> Docker, no WSL, no nginx and no Linux host. Every deployment file was written without being
> executed. This document records (a) checks made by **reading** the files, with automated static
> checks where possible, and (b) a scripted validation run that **has not been run**. All fifteen
> results in [section 10](#10-results) are "Not run".

Status words used here, and only these: *Not implemented*, *Implemented but untested*, *Tested
using mocks or simulation*, *Tested in development*, *Tested in production-like deployment*,
*Validated on physical hardware*, *Blocked by external requirements*, *Failed*, *Passed*.
"Tested in development" means: run on the Windows development machine, which has no container
runtime.

**Contents:** [1 Summary](#1-summary), [2 Inventory](#2-inventory-of-the-deployment-files),
[3 What was checked here](#3-what-was-checked-on-the-development-machine),
[4 Defects found and fixed](#4-defects-found-by-reading-and-their-fixes),
[5 Other changes](#5-changes-that-are-not-defect-fixes),
[6 Still unproven](#6-what-remains-implemented-but-untested),
[7 Image references](#7-image-references),
[8 Host requirements](#8-requirements-for-the-container-host),
[9 Commands](#9-the-commands-to-run), [10 Results](#10-results),
[11 Worker privileges](#11-the-execution-worker-minimum-privileges-and-why-it-has-its-own-vm),
[12 Second computer and manual checks](#12-checks-from-a-second-computer-and-checks-no-script-makes),
[13 Other documents](#13-what-other-documents-and-code-need)

## 1. Summary

| Question | Answer |
| --- | --- |
| Do the deployment files work? | Unknown. None has been run. Status: **Implemented but untested** |
| What was done instead? | The files were read against the documented behaviour of Docker, Compose, nginx, PostgreSQL, Redis and isolate (including isolate's source code), and a static test suite now checks them on every run |
| Did reading find defects? | Yes: fifteen groups, listed in section 4. Several would have stopped the stack or the worker from working at all; two concerned exam integrity (the sandbox version, and a restore that started the scheduler). All are fixed in the files; **none of the fixes has been run** |
| What proves the deployment? | `scripts/deploy/validate-deployment.sh` on an approved Linux container host (section 9), then the worker self-test on the worker VM, then the checks from a second computer |
| Has that script been run? | No. Its control flow was exercised with stand-in commands on the development machine (**Tested using mocks or simulation**), which says nothing about the deployment |

## 2. Inventory of the deployment files

| File | What it is | Status |
| --- | --- | --- |
| `infrastructure/deployment/docker-compose.prod.yml` | Server stack: `proxy`, `admin-web`, `api`, `scheduler`, `internal`, `db`, `redis`; optional `monitoring` profile | Implemented but untested |
| `infrastructure/deployment/docker-compose.worker.yml` | Execution worker stack for the dedicated worker VM: one privileged `worker` service | Implemented but untested |
| `docker-compose.yml` | Development stack on one machine, worker included. Not for production | Implemented but untested |
| `infrastructure/deployment/prometheus.yml` | Scrape configuration for the optional monitoring profile | Implemented but untested |
| `infrastructure/deployment/worker-ca/README.md` | Where a private certificate authority for the worker goes | Documentation |
| `infrastructure/docker/backend.Dockerfile` | Image for `api`, `scheduler` and `internal` (runs as user `securec`) | Implemented but untested |
| `infrastructure/docker/admin-web.Dockerfile` | Builds the portal and serves it with nginx on 8080 | Implemented but untested |
| `infrastructure/docker/worker.Dockerfile` | GCC, the worker and `isolate` built from source | Implemented but untested |
| `infrastructure/docker/worker-entrypoint.sh` | Prepares control groups, then runs the worker as user `worker` | Implemented but untested |
| `infrastructure/docker/isolate.conf` | `isolate` configuration inside the worker image | Implemented but untested |
| `infrastructure/nginx/nginx.conf` | Reverse proxy: public listener 443 (and 80 redirecting), worker listener 8443 | Implemented but untested |
| `infrastructure/nginx/admin-static.conf` | nginx configuration inside the portal container | Implemented but untested |
| `infrastructure/nginx/admin-dev.conf` | Development only: portal container that also forwards `/api` | Implemented but untested |
| `infrastructure/nginx/certs/README.md` | The four certificate files the proxy expects | Documentation |
| `infrastructure/backup/backup.sh` | Database dump, verification, checksum, retention | Tested using mocks or simulation (shell logic only; see 3.6) |
| `infrastructure/backup/restore.sh` | Restore into a new database, then swap | Tested using mocks or simulation (shell logic only; see 3.6) |
| `.dockerignore` | Keeps secrets, data and local state out of image builds | Tested in development (pattern matching only, by the static suite's own matcher) |
| `.env.example` | Variables the Compose files substitute | Tested in development (consistency with the Compose files and the backend's settings) |
| `.github/workflows/ci.yml` | Continuous integration, including the sandbox self-test and a new `deployment` job | Implemented but untested (never executed: the repository has no remote) |
| `.github/workflows/package.yml` | Builds the student installers | Implemented but untested |
| `tests/deployment/test_deployment_static.py` | Static checks of everything above | Tested in development (section 3.1) |
| `scripts/deploy/validate-deployment.sh` | The validation run for a container host | Tested using mocks or simulation (section 3.6) |

## 3. What was checked on the development machine

Windows 11, Python 3.13.5 from the repository's `.venv`, Git Bash (GNU bash 5.2) for shell syntax.
Date of all checks: 2026-11-26.

### 3.1 The static suite

```powershell
.venv\Scripts\python.exe -m pytest tests/deployment -p no:cacheprovider
```

Result on 2026-11-26: **155 passed, 6 skipped, 0 failed**. Status: **Tested in development**.

The six skips are one test with six parameters, `test_conservative_reader_agrees_with_pyyaml`.
PyYAML is not installed in `.venv` and nothing was installed. The suite therefore reads YAML with
its own small reader, which accepts only the subset of YAML these files use and raises an error on
anything else instead of guessing. Where PyYAML is present (the new CI job installs it) those six
tests compare the two readers on every YAML file; that comparison has **not been run**.

What the suite asserts, by reading files only:

- **Ports.** In the server stack only `proxy` publishes ports that other machines can reach: 80 and
  443, plus 8443 on an address that defaults to 127.0.0.1. Anything else published is bound to
  127.0.0.1. PostgreSQL and Redis publish nothing. `api`, `scheduler`, `internal` and `admin-web`
  publish nothing. The worker stack publishes nothing. The development stack publishes on 127.0.0.1
  only.
- **Privileges.** No service in any Compose file mounts the Docker or containerd socket or a host
  system directory. No service of the server stack is privileged, adds a capability, uses a host
  namespace, adds devices or switches a confinement off. The only privileged service is `worker` in
  the worker file, alone there, with a private cgroup namespace. The backend services are read-only
  with every capability dropped.
- **Structure.** Every `depends_on` target exists; a `service_healthy` condition has a health check
  behind it; every network and named volume used is declared; `app` and `data` are `internal`;
  `db` and `redis` are on `data` only; the proxy is not on `data`; only `api` is on `egress`; health
  checks exist for `db`, `redis`, `api`, `internal`, `proxy` and `admin-web`, call programs known to
  be in those images, and probe URLs that exist in the application; the database volume is mounted
  where PostgreSQL 18 images keep their data; every path a Compose file names exists.
- **Production settings.** The environment of `api`, `scheduler` and `internal`, with sample secrets
  substituted, is fed to the backend's own `Settings.production_problems()` and must produce no
  problem; the development stack's environment must be refused by the same check; the worker's
  environment is fed to `WorkerConfig.problems()`; exactly one service runs the scheduler; every
  default in the Compose file equals the backend's own default.
- **Secrets.** No secret has a literal value or a default in a Compose file; required variables use
  `:?`; every `${VAR}` in a Compose file is documented in `.env.example` and every variable in
  `.env.example` is used by a Compose file; `.env.example` holds no secret value; `.env` files are
  ignored by Git and by image builds, also inside workspaces.
- **nginx.** The three files parse; every directive is in a context nginx allows (checked against a
  table taken from the nginx reference, which fails on a directive it does not know); the WebSocket
  location sets `Upgrade` and `Connection` and covers every WebSocket route of the application; TLS
  1.2 and 1.3 only, with forward-secret AEAD suites; port 80 only redirects; HSTS is set once;
  headers set by both proxy and application are hidden so they are not sent twice; every API
  location replaces `X-Forwarded-For` with `$remote_addr`, matching `SECUREC_TRUSTED_PROXY_COUNT=1`
  and the backend's reading of that header; the public listener never routes to the `internal`
  upstream and answers 404 for `/internal/`; the worker listener serves `/internal/` only; every
  upstream is a Compose service on a network the proxy shares, on the port that service listens on;
  upstream names are re-resolved at run time; the proxy listens on exactly the ports Compose
  publishes; the access log omits query strings; body limits admit the backend's largest upload.
- **Scripts.** The four shell scripts have a shebang, LF line endings and pass `sh -n` / `bash -n`;
  every file that is read on Linux has LF endings; `backup.sh` and `restore.sh` contain the reviewed
  `pg_dump` / `pg_restore` invocations and the safety properties of section 4 (D8, D9); the
  validation script never starts the worker, keeps to its own project name, gates its destructive
  steps and never prints a resolved Compose configuration.
- **Dockerfiles.** Every `COPY` source exists and is not excluded by `.dockerignore`; no Dockerfile
  copies an environment file, a key, a certificate folder or the whole context; `.dockerignore`
  excludes secrets, dumps and local state; the backend image runs as `securec`; the two images
  whose first process is root are listed with the reason (reported, not forced: section 6); every
  image reference is one that was checked against its registry (section 7); the worker image pins
  isolate by tag and commit; `isolate.conf`, the entry point and the Compose files agree; the worker
  sources are valid Python 3.11, which is what the worker image runs.
- **Workflows.** Jobs are well formed; actions are pinned to a major version; files, scripts and npm
  scripts named in commands exist; CI runs this suite and the sandbox self-test.
- **This document.** The results table has the fifteen items, and a result other than "Not run"
  must name an evidence file that exists and is not a simulation.

**Do the tests notice a broken file?** 58 deliberate faults (a published database port, a mounted
Docker socket, a privileged service, a literal password, a removed `Upgrade` header, TLS 1.0, an
appended `X-Forwarded-For`, `/internal/` routed from the public listener, `--clean` put back into
`restore.sh`, isolate back at 2.0, and so on) were each applied to an in-memory copy of one file and
the matching test run against it. All 58 were noticed. One was not noticed at first (a health check
emptied but not removed) and the test was tightened. This was a one-off check with a throw-away
script; it is not part of the repository's `tests/security/mutation_check.py`.

### 3.2 Shell syntax

```sh
sh -n infrastructure/backup/backup.sh
sh -n infrastructure/backup/restore.sh
sh -n infrastructure/docker/worker-entrypoint.sh
bash -n scripts/deploy/validate-deployment.sh
```

All four: exit status 0, in Git Bash. Limits: `sh` in Git Bash is bash in POSIX mode, not the
`dash` that Debian uses for `/bin/sh`; a syntax check executes nothing; ShellCheck is not installed
here (the new CI job runs it).

### 3.3 Image references (registries queried, nothing pulled)

Each tag was looked up through the registry's public interface (Docker Hub and Quay) on
2026-11-26. Section 7 has the table. All tags exist. That query is what found D1: `nginx:1.27-alpine`
exists but was last pushed in April 2025.

### 3.4 Upstream sources and documentation read

| What | Read | Used for |
| --- | --- | --- |
| isolate, tags `v2.0` and `v2.7` (`github.com/ioi/isolate`): `isolate-cg-keeper.c`, `cg.c`, `config.c`, `isolate.c`, `rules.c`, `Makefile`, `default.cf`, `isolate.1.txt`, `NEWS` | Source and manual | D5, D6, section 11 |
| isolate tags, by `git ls-remote --tags` | `refs/tags/v2.7` is commit `8f185bb37f3f23e29b33b0c7727c91c13429abe3`; `refs/tags/v2.0` is `303b958521369fb237b4a48262341c7c1cebdcd8` | The pin in `worker.Dockerfile` |
| nginx change log for the 1.30 branch (`nginx.org/en/CHANGES-1.30`) and the reference page of the upstream module | Changes from 1.27 to 1.30.8; the `resolve` parameter | D1, D2 |
| Official image sources: `postgres` 18 (Alpine), `redis` 8.0 (Alpine), `nginx` stable (Alpine) | `PGDATA` and `VOLUME` of PostgreSQL 18; Redis protected mode is off in the image; nginx's `-alpine` image carries curl | Volume path, health checks, D11 |
| PyPI | `ziglang==0.17.1` exists | The desktop end-to-end job |

### 3.5 The worker sources under Python 3.11

The worker image runs Debian bookworm's `python3`, which is 3.11; development used 3.13.
`ast.parse(..., feature_version=(3, 11))` accepts every file under
`services/execution-worker/worker/` (now part of the static suite), and
`ruff check services/execution-worker --target-version py311 --select E9,F,UP` reported no problem.
Status: **Tested in development** for syntax; the worker has not been run on Python 3.11.

### 3.6 The validation script and the backup scripts, with stand-in commands

`scripts/deploy/validate-deployment.sh` refuses to run on anything but Linux. To exercise its own
logic it was run in Git Bash with `SECUREC_VALIDATE_SIMULATION=1`, with stand-ins for `docker`,
`curl` and `timeout` first on the `PATH` and an `openssl` wrapper that answers `s_client` from a
file. The stand-ins return fixed, plausible answers and keep a little state (which accounts exist,
which database is which). The evidence file of such a run begins with the word `SIMULATION`, has
that word in its name, must be written outside `docs/evidence/deployment/`, and is rejected by the
static suite as evidence.

What that showed, and all that it showed:

- option handling and every refusal: not Linux; a project name that does not begin with
  `securec-validate`; an unknown step; containers of the production project on the host; a Compose
  version older than 2.20; ports 80 or 443 already in use;
- that every step runs to its end in bash without a shell error, with and without
  `--allow-destructive`, and that without the flag the four destructive steps report "Not run";
- that the real `backup.sh` and `restore.sh` run to their end against the stand-in, including the
  three refusals the script provokes (no confirmation, a checksum mismatch, a truncated dump), the
  restart of the services after a failed restore, the swap and the kept database;
- that generated secrets and a one-time password do not appear in the evidence file;
- that the teardown step removes the environment file and the certificates it generated.

The last simulated run, with `--allow-destructive --build-worker-image`, printed 176 `PASS` lines,
one `FAIL` and one `UNABLE_TO_VERIFY`. The `FAIL` is the check that the dump is readable by its
owner only: a Windows file system does not carry POSIX modes, so `stat` showed 644 where a Linux
host shows the 600 that `umask 077` produces. The `UNABLE_TO_VERIFY` is the WebSocket step's
fallback branch, taken because the simulated host had no `python3`. Those numbers describe the
stand-ins, not a deployment.

One part was real: the script's certificate generation ran with the real OpenSSL 3 of Git Bash, and
`openssl verify` accepted both certificates against the generated authority, with the expected
subject alternative names. Status of that part: **Tested in development**.

Status of the scripts' control flow: **Tested using mocks or simulation**. No PostgreSQL, no Docker,
no nginx and no Linux kernel was involved, and no `pg_dump`, `pg_restore` or `psql` command was
executed by this work.

## 4. Defects found by reading, and their fixes

Every fix below is **Implemented but untested**. Line numbers refer to the files as they are now.

| # | Where | What was wrong | How it was established | Fix |
| --- | --- | --- | --- | --- |
| D1 | `docker-compose.prod.yml:94`, `admin-web.Dockerfile:42` | The internet-facing proxy and the portal used `nginx:1.27-alpine`. The tag exists, but 1.27 was a mainline branch that ended in April 2025 | Docker Hub: last pushed 2025-04-16. The nginx change log lists security fixes in every release from 1.30.1 to 1.30.8 (HTTP/2, TLS session tickets, buffer overflows) | `nginx:1.30-alpine`, the stable branch (last pushed 2026-11-25). The configuration was read against the changes from 1.27 to 1.30; the one that matters (1.29.7 makes HTTP/1.1 the default towards upstreams) is harmless because every location sets its headers explicitly |
| D2 | `nginx.conf:92-107` | nginx looked the names `api`, `internal` and `admin-web` up once, when it started. A container that is recreated (an upgrade, a restore, a change of replicas) can come back at another address, and the proxy then answers 502 until it is reloaded. Neither the upgrade procedure nor `restore.sh` reloaded it | nginx reference: names are resolved when the configuration is loaded unless `resolve` is used; Compose gives a recreated container a new address | `resolver 127.0.0.11 valid=10s ipv6=off` (Docker's embedded DNS) and `server ... resolve` with a shared-memory zone in each upstream. `resolve` is in open-source nginx from 1.27.3. Zone names differ from the limit zones on purpose: nginx refuses one name for two kinds of zone |
| D3 | `nginx.conf:135-137` | `Strict-Transport-Security`, `X-Content-Type-Options` and `Referrer-Policy` were sent twice on every response: once by the proxy and once by the API (`app/core/middleware.py:74-82`) or by the portal container | Both set the header; `add_header` adds, it does not replace | `proxy_hide_header` for the three in the public server; the proxy's copy is the one sent |
| D4 | `nginx.conf:78` | No `ssl_ciphers`: nginx's default list still offers TLS 1.2 suites without forward secrecy and CBC suites | nginx reference (default `HIGH:!aNULL:!MD5`) | ECDHE with AES-GCM or ChaCha20-Poly1305 only, for both listeners. TLS 1.3 is not affected by the directive |
| D5 | `worker.Dockerfile:44-51, 66` | The sandbox was pinned to isolate `v2.0`. (a) In 2.0 the CPU time of a box is read from its control group and never reset; the worker compiles and then runs every test case in one box, so the compiler's CPU time, and each earlier run's, counted against the program's time limit: correct programs would be reported as exceeding it. (b) 2.4 to 2.6 close channels between boxes, that is between two students' programs: a system-call filter (keyrings, vsock, file locks, io_uring) and a `/dev/shm` that was shared by every box. (c) 2.5 fixes privilege-boundary bugs in isolate itself | isolate `cg.c` at `v2.0` (`cg_get_run_time_ms`) against `v2.7` (the offset added in 2.1); isolate's `NEWS` file; `worker/sandbox/isolate.py` (`compile` then `run` on one box) | `ISOLATE_REF=v2.7`, pinned also by commit so that a moved tag fails the build; `libseccomp-dev` to build and `libseccomp2` to run. Every option and every meta-file key the worker uses exists unchanged in the 2.7 manual. Upstream's latest tag on 2026-11-26 is `v2.7` |
| D6 | `worker-entrypoint.sh` (whole file), `isolate.conf:19`, `worker.Dockerfile` | The entry point started `isolate-cg-keeper` and waited for a file. In a container that cannot work: the keeper moves only itself out of its control group and then enables the memory controller for children, which cgroup v2 refuses (`EBUSY`) while the container's first process is still a member. The keeper wrote its file before failing, so the entry point carried on, and every sandbox run would then fail for want of `memory.max`. The file also survived a restart of the container, so the check could pass with no keeper at all | `isolate-cg-keeper.c` (both tags); the kernel's "no internal processes" rule; isolate's manual from 2.1: in containers "you are on your own" | The entry point prepares the control groups itself, the way Docker's own nested-Docker script does: move every process into `<root>/worker`, enable `memory` for the children of `<root>`, then of `<root>/isolate`; `cg_root` is that explicit path; each step is verified by reading the file back. It refuses to start without cgroup v2, without a private cgroup namespace (it would otherwise rearrange the host's groups) or read-only. The keeper is no longer built |
| D7 | `docker-compose.worker.yml:69` | `SECUREC_INTERNAL_CA_BUNDLE:` with no value relied on Compose passing the variable through from wherever it found it; `docs/DEPLOYMENT.md` listed "confirm that it reaches the worker" as an open item | Compose documentation on pass-through variables; `worker/config.py:69` treats an empty value as unset | An explicit `${SECUREC_INTERNAL_CA_BUNDLE:-}` |
| D8 | `backup.sh:57-83` | (a) The checksum file recorded the dump's path as given, so `restore.sh`'s check failed as soon as both files were copied elsewhere, which is exactly what the restore drill does. (b) A dump that failed half-way stayed as a `.partial` file for ever. (c) Verification listed the archive, which reads only its table of contents. (d) A non-numeric `RETENTION_DAYS` was discovered only after the backup, by `find` | `sha256sum` writes the name it is given; `pg_restore --list` documentation | The checksum names the bare file; a trap removes the partial file; the dump is read to its end with `pg_restore --file=/dev/null`; `RETENTION_DAYS` is validated first; old backups are deleted only after a verified new one; `docker compose exec` no longer reads the caller's standard input |
| D9 | `restore.sh` (rewritten) | (a) The check for a running examination ended in `2>/dev/null \|\| echo 0`: any failure of the query was read as "no examination is running". (b) `pg_restore --clean` ran against the live database, without a transaction: a restore that failed half-way left it half dropped, with no way back; objects that were not in the dump stayed and broke the migration that followed. (c) It started the scheduler unconditionally. The scheduler submits every session whose deadline has passed within about a second, which is what `BACKUP_AND_RECOVERY.md` section 7 tells the operator to prevent. (d) The services were started before the migration. (e) The checksum check depended on the recorded path (D8a). (f) `docker compose exec` could swallow a confirmation piped to the script | `pg_restore` documentation; `app/services/scheduler.py` and `BACKUP_AND_RECOVERY.md` sections 6 and 7; the script itself | Restores into a new database `securec_restore`, checks it, then swaps the names in one transaction and keeps the replaced database; "could not be determined" is `UNABLE_TO_VERIFY` and refuses unless `FORCE=1`; migrates in a one-off container before anything starts; starts the scheduler only when the restored data has no `ACTIVE` examination; a failed restore restarts what it stopped and changes nothing else; unattended confirmation is `RESTORE_CONFIRM=RESTORE` |
| D10 | `.dockerignore:34-36` and below | `.env` and `.env.*` matched at the repository root only. `admin-web.Dockerfile` copies `apps/admin-web` whole, and Vite reads `.env*` files there at build time: a developer's `apps/admin-web/.env.local` would have been baked into the published JavaScript. Dumps and exports were not excluded either | Docker's `.dockerignore` rules: a pattern without `**/` is anchored at the root | `**/.env`, `**/.env.*`, `!**/.env.example`; dumps, credentials files and the data folders of `.gitignore` are excluded too |
| D11 | `docker-compose.prod.yml:208`, `docker-compose.yml:45` | The Redis health check was `redis-cli ping`, which exits 0 for an error reply as well | `redis-cli` documentation (`-e` exists for this reason) | `redis-cli ping \| grep -q PONG` |
| D12 | `.github/workflows/package.yml:39-41` | `{ name: macOS (DMG, Intel and Apple Silicon), ... }`: inside braces a comma ends an unquoted value, so the name was `macOS (DMG` and a stray key followed | YAML flow-mapping syntax; the static suite's reader refused the line | The names are quoted |
| D13 | `.github/workflows/ci.yml:70, 84-90, 92-125, 182-190` | (a) The sandbox job mounted the box directory without `mode=0755`; Docker's default for a tmpfs is 1777 and isolate wants it writable by root only. (b) The worker job installed an unpinned linter. (c) On `ubuntu-24.04` an Electron installed by npm cannot start: AppArmor denies its sandbox the user namespace. (d) No job parsed a Compose file or the nginx configuration | Docker `--tmpfs` documentation; Ubuntu 24.04 release notes on unprivileged user namespaces | `mode=0755`; versions pinned to those of the backend; the restriction is lifted on the runner (the application is not started with `--no-sandbox`); a `deployment` job runs the static suite, ShellCheck, and the `config` and `nginx` steps of the validation script. (c) is **unverified**: the workflow has never run |
| D14 | `docker-compose.prod.yml:72-74`, `.env.example` | The backend reads three database time-outs (`app/core/config.py:39-44`) that the deployment gave no way to set: a value in `.env` reaches a container only when the Compose file passes it on | The Compose file | The three variables are passed on with the backend's own defaults and documented, commented out, in `.env.example` |
| D15 | `docker-compose.prod.yml:100-105, 133-138, 186`, `docker-compose.worker.yml:43` | `proxy` and `admin-web` had no health check, so "all health checks" could not be said of the stack. `db` and `worker` had Docker's ten-second stop time: PostgreSQL killed during its shutdown checkpoint, the worker killed during a job | Docker documentation on stop time-outs; PostgreSQL image (`STOPSIGNAL SIGINT`) | Health checks with `curl` (present in nginx's `-alpine` image); `stop_grace_period: 1m` for both |

## 5. Changes that are not defect fixes

- `proxy` and `admin-web` have `no-new-privileges` (`docker-compose.prod.yml:97, 132`).
- `.env.example` says which characters `POSTGRES_PASSWORD` may contain, because the Compose file
  puts it inside a URL.
- `backup.sh` and `restore.sh` take `SECUREC_ENV_FILE`, `SECUREC_COMPOSE_FILE` and
  `SECUREC_COMPOSE_PROJECT`, so that the validation script can point them at its own project.
- `.dockerignore` excludes `scripts` and `.claude`, which no image needs.

## 6. What remains Implemented but untested

Everything. In particular, the following are known to be unproven or could not be checked by
reading:

| Item | Why it could not be settled here |
| --- | --- |
| Compose accepts the three files | Needs Compose. Step 1 of the script |
| nginx accepts the three configuration files, including `resolve`, the zones and the cipher list | Needs nginx. The `nginx` step of the script runs `nginx -t` in the image |
| How `resolve` behaves with Docker's DNS: start-up before the names exist, and the address of a recreated container being picked up within about ten seconds | Read from the nginx reference only. Step 13 recreates the API container and checks it |
| The images build: Debian package names, `npm ci` limited to three workspaces with the npm of Node 24 against a lock file written by npm 12, isolate 2.7 compiling on Debian bookworm | Needs a build. Step 2; `--build-worker-image` for the worker |
| Three services (`api`, `scheduler`, `internal`) build the same image tag | A common pattern, but its behaviour with the containerd image store was not checked. If the build reports that the tag already exists, build `api` first |
| The entry point's control-group sequence on a real kernel, and `docker exec` into the worker container afterwards | Needs Linux with cgroup v2. The worker self-test |
| isolate 2.7 with `worker/sandbox/isolate.py`: the options and meta keys match the manual, but the system-call filter (file locks are refused) has never met GCC | Needs the worker self-test. Do not work around a failing probe |
| The backup and restore commands against PostgreSQL 18: `pg_restore --file=/dev/null` from standard input, `DROP DATABASE ... WITH (FORCE)`, two renames in one transaction | Not executed by this work. Step 14, and section 5 of `BACKUP_AND_RECOVERY.md` lists the commands |
| `postgres-exporter:v0.17.1` with PostgreSQL 18 | The image predates PostgreSQL 18 (February 2025). Releases up to v0.21.1 exist. Optional profile; check before relying on it |
| `prom/prometheus:v3.5.0`, `blackbox-exporter:v0.27.0`, `redis_exporter:v1.74.0` | They exist, and are from mid-2025. Optional profile, bound to 127.0.0.1 |
| The address nginx sees for a client | With Docker's default (rootful, IPv4) it is the client's. With rootless Docker, or for IPv6 clients without IPv6 NAT rules, every client arrives from one internal address and all per-address limits apply to everybody together. Check `$remote_addr` in the access log from a second computer |
| The host firewall | Docker publishes ports with its own packet-filter rules, ahead of `ufw`. A `ufw deny 8443` does not close a published 8443. Restrict published ports in the `DOCKER-USER` chain or on a firewall in front of the host, and prove it from another machine |
| Images whose first process is root | **Reported, not changed.** `admin-web`: the official nginx image starts as root and runs its workers as `nginx`; the container is read-only and only the proxy reaches it. An unprivileged nginx image would avoid it and has not been evaluated. `proxy`: the same image, and it must bind 80 and 443. `worker`: the entry point needs root for control groups and then runs the worker as `worker`; isolate is setuid root by design. `db`, `redis`: official images that start as root and step down themselves. `backend`: runs as `securec` |
| Python's transitive dependencies are not pinned | `requirements.txt` says so; a lock file needs an install on the target platform |
| The CI workflows | Never executed; the repository has no remote |
| Capacity | Nothing here measures it. See `PERFORMANCE_REPORT.md` |

## 7. Image references

Queried on 2026-11-26. "Last pushed" is what the registry reported. Nothing was pulled.

| Reference | Used by | Exists | Last pushed | Note |
| --- | --- | --- | --- | --- |
| `nginx:1.30-alpine` | `proxy`, portal image | yes | 2026-11-25 | Stable branch; nginx 1.30.8. Replaces `1.27-alpine` (D1) |
| `postgres:18-alpine` | `db`, CI | yes | 2026-11-21 | PostgreSQL 18.7; data in `/var/lib/postgresql/18/docker`, volume `/var/lib/postgresql` |
| `redis:8-alpine` | `redis` | yes | 2026-11-24 | Protected mode is off in the image, so the backend connects without a password over the internal network |
| `python:3.13-slim-bookworm` | backend image | yes | 2026-11-24 | |
| `node:24-bookworm-slim` | portal build stage | yes | 2026-11-24 | |
| `debian:bookworm-slim` | worker image | yes | 2026-11-24 | python3 there is 3.11 |
| `prom/prometheus:v3.5.0` | optional monitoring | yes | 2025-07-14 | Old; current is 3.16 |
| `prom/blackbox-exporter:v0.27.0` | optional monitoring | yes | 2025-06-30 | |
| `quay.io/prometheuscommunity/postgres-exporter:v0.17.1` | optional monitoring | yes | 2025-02-26 | Predates PostgreSQL 18; unverified with it |
| `oliver006/redis_exporter:v1.74.0` | optional monitoring | yes | 2025-06-08 | |
| isolate `v2.7`, commit `8f185bb37f3f23e29b33b0c7727c91c13429abe3` | worker image | yes | released 2026-08-24 | Upstream's latest tag |

A tag that exists can still fail to pull on the host (rate limits, a proxy, an architecture
without an image). Step 2 of the script is the proof.

## 8. Requirements for the container host

A **scratch host**: not the production server, not a worker VM, and with nothing else on ports 80
and 443. The script refuses a host that has containers of the projects `securec-exam` or
`securec-exam-worker`.

| Requirement | Value | Where it comes from |
| --- | --- | --- |
| Operating system | 64-bit Linux, x86-64. Ubuntu Server 24.04 LTS or Debian 12 or 13 are the intended ones | No other architecture or system has been considered. The script needs bash 4.4 or later, GNU coreutils, `curl`, `openssl` 1.1.1 or later, `sed`, `awk`, `grep`; `python3` and `ip` are used when present |
| Docker Engine | 24.0 or later, **rootful**, from Docker's own repository | 20.10 is the oldest with `--cgroupns`; releases before 24 are no longer maintained. Rootless Docker cannot run the layout as written (privileged ports, client addresses) |
| Docker Compose | The v2 plugin, 2.20 or later (`docker compose version`) | The files use `name:`, profiles, `depends_on` conditions and `cgroup:`; the script refuses anything older |
| User | Member of the `docker` group, or root. For the crash test of step 13 the script must be able to send SIGKILL to a container's process: run it as root, or allow `sudo -n kill` | Otherwise step 13 simulates a clean exit and says so |
| CPU and memory | At least 2 CPUs and 4 GB of memory for the validation run | An estimate, not a measurement: the portal build (Node) and the image builds are the peak. It says nothing about examination capacity |
| Disk | At least 20 GB free under `/var/lib/docker` | An estimate: base images, build layers and build cache |
| Network during the build | Outbound HTTPS to Docker Hub, `deb.debian.org`, `pypi.org`, `registry.npmjs.org`; with `--build-worker-image` also `github.com` | The Dockerfiles |
| DNS name | None for the script itself: it uses the names `exam.validation.test` and `exam-internal.validation.test` and resolves them to the host with `curl --resolve`. For the checks from a second computer, either real names (`--public-host`, `--internal-host`) or a hosts-file entry on that computer | |
| Certificate | None: with an empty `infrastructure/nginx/certs/` the script issues four files from a throw-away authority and removes them at teardown. To validate the real certificate, place the four files of `infrastructure/nginx/certs/README.md` there first and give the real names; pass `--ca-file` if they come from a private authority | A run with the throw-away authority proves nginx's TLS settings, not your certificate |
| Firewall, inbound | 80 and 443 from the network the second computer is on; 22 (or your administration access) from administrators; **nothing else**: 5432, 6379, 8000, 8080, 8100, 9090 closed. 8443 closed, or open to the worker VM's address only once `SECUREC_INTERNAL_BIND` is set to the worker-facing address | `INSTALLATION.md` section 4.4. Remember that `ufw` does not filter ports Docker publishes (section 6) |
| Firewall, outbound | After the build: none needed. With institutional sign-in: the identity provider on 443, from the `egress` network only | `DEPLOYMENT.md` section 10 |
| The worker | **A separate, dedicated virtual machine**, not this host: Linux with cgroup v2, a Docker Engine able to start a privileged container with a private cgroup namespace, swap off (isolate's memory limit does not cover swap), outbound to the server's 8443 only, no inbound except administration, no credential other than its own `.env` | Section 11; `DEPLOYMENT.md` section 9. Not used by the validation script, which never starts a worker |

## 9. The commands to run

On the scratch host, in a checkout of this repository, as a user who can use Docker.

```sh
# 1. Read what it will do.
scripts/deploy/validate-deployment.sh --help

# 2. The non-destructive part: parse, build, start, migrate, health, routing,
#    WebSocket, TLS, isolation, production-configuration refusals. Leaves the stack up.
scripts/deploy/validate-deployment.sh

# 3. The complete run, including persistence, crash and restart behaviour,
#    backup and restore, and removal of everything it created.
scripts/deploy/validate-deployment.sh --allow-destructive

# Variants
scripts/deploy/validate-deployment.sh --only config,nginx           # starts no service of the stack
scripts/deploy/validate-deployment.sh --build-worker-image          # also BUILD the worker image; never started
scripts/deploy/validate-deployment.sh --allow-destructive --only teardown
scripts/deploy/validate-deployment.sh --public-host exam.example.edu --internal-host exam-internal.example.edu \
    --internal-bind 10.20.0.5 --external-ip 203.0.113.10             # real names and a worker-facing address
```

Each run writes `docs/evidence/deployment/validation-<UTC time>.txt` (and
`...-build.txt` for the build output): every command, everything it printed, its exit status, and
a line `PASS`, `FAIL`, `UNABLE_TO_VERIFY` or `NOT RUN` per check, with a results list at the end in
the order of section 10. Generated secrets are masked. The script exits 0 when no check failed.

What the script will never do: use the production project name, run beside the production stack,
start the execution worker, or stop, kill, restore or remove anything without `--allow-destructive`.
Everything it creates belongs to the Compose project `securec-validate`.

Then, in this order:

1. **On the worker VM** (not the scratch host), the gate for the worker:

   ```sh
   W="docker compose --env-file .env -f infrastructure/deployment/docker-compose.worker.yml"
   $W build
   $W run --rm worker selftest        # all nineteen probes must print PASS
   ```

2. **From a second computer**, the list in section 12.
3. Fill in section 10: the result of each row and the name of the evidence file. The static suite
   refuses a result other than "Not run" that names no evidence file.

## 10. Results

No row has been run. "Status" describes the means of checking, not the deployment.

| # | Item | Result | Checked by | Status |
| --- | --- | --- | --- | --- |
| 1 | Validate Compose configuration | Not run | Script step `config`: `docker compose config --quiet` for the server, worker and development files, the monitoring profile, and a refusal when the required secrets are missing | Implemented but untested |
| 2 | Build the images | Not run | Script step `build`: `docker compose build`; the backend image's user and health check; `--build-worker-image` for the worker Dockerfile | Implemented but untested |
| 3 | Start the required services | Not run | Script step `start`: `up -d`, every service healthy, `nginx -t` inside the proxy, exactly seven services and no worker | Implemented but untested |
| 4 | Apply database migrations | Not run | Script step `migrate`: `python -m app.cli migrate` twice, the schema revision, the three append-only triggers, the roles | Implemented but untested |
| 5 | Verify all health checks | Not run | Script step `health`: container health of all seven services; liveness and readiness through the proxy (database, Redis); the internal API on 8443; `check-config` | Implemented but untested |
| 6 | Verify reverse proxy routing | Not run | Script step `routing`: portal, portal fallback, API, sign-in location, 404 for `/internal/` and the documentation on the public listener; the worker listener serves `/internal/` only, refuses a missing token, and the server refuses jobs to a worker that did not report `isolate` | Implemented but untested |
| 7 | Verify WebSocket forwarding | Not run | Script step `websocket`: an upgrade through port 443, one frame from the client, one from the server (close code 4401 for an invalid token), and a refused origin. It does not hold an authenticated socket open; item 15 does | Implemented but untested |
| 8 | Verify TLS configuration | Not run | Script step `tls`: TLS 1.2 and 1.3 accepted; 1.1 and 1.0 refused by the server's alert; a suite without forward secrecy refused; the certificate's names and validity; a wrong name rejected; HSTS exactly once; the redirect from port 80; the worker listener | Implemented but untested |
| 9 | Verify private network isolation | Not run | Script step `isolation`: published ports per container; `app` and `data` internal; `db` and `redis` on `data` only; no privileged container or runtime socket; 5432, 6379, 8000, 8080, 8100 and 8443 do not answer on the host's external address; `internal`, `scheduler`, `db` and `redis` have no route out while the API has one. From the host itself only: item 15 repeats it from outside | Implemented but untested |
| 10 | Verify production configuration validation | Not run | Script step `prodconfig`: `check-config` refuses the development secret and token, a short secret, demonstration mode, SQLite, a missing Redis, plain HTTP, a wildcard origin, the worker API on the public application and automatic schema creation; the server process itself refuses to start in four of those cases; `seed-demo` is refused | Implemented but untested |
| 11 | Verify execution-worker isolation | Not run | **Not by the script.** The worker self-test on the dedicated worker VM (section 9), then the system page showing the worker as accepted | Blocked by external requirements |
| 12 | Verify persistent storage | Not run | Script step `persistence` (destructive): a synthetic record survives `down` and `up`; the volume and the schema revision are unchanged | Implemented but untested |
| 13 | Verify service restart behaviour | Not run | Script step `restart` (destructive): the API and the database are killed and come back by their restart policy; the API recovers without a restart; Redis stopped and started; the API container recreated and found by the proxy without a reload; stop and start in order; a restart of everything | Implemented but untested |
| 14 | Verify database backup and restoration | Not run | Script step `backup` (destructive): `backup.sh`, its checksum and file mode; `restore.sh` refuses without a confirmation, refuses a checksum mismatch and fails safely on a truncated dump; after a restore the record written before the backup is present, the one written after is absent, the triggers exist and the replaced database is kept | Implemented but untested |
| 15 | Verify operation from a second computer | Not run | **Not by the script.** The list in section 12, by a person | Blocked by external requirements |

## 11. The execution worker: minimum privileges, and why it has its own VM

**Derived from isolate 2.7's source; not run.** isolate is a setuid-root program. For every
compile and every run it:

| What isolate does (source) | What that needs from the container |
| --- | --- |
| Creates new mount, PID, IPC and network namespaces (`isolate.c`, `clone` flags) | `CAP_SYS_ADMIN`; a seccomp profile that allows `clone` with namespace flags, `clone3`, `unshare` |
| Makes mounts private, mounts a tmpfs root, bind-mounts the system directories, mounts a fresh `/proc` (`isolate.c`, `rules.c`) | `CAP_SYS_ADMIN`; no AppArmor profile that denies `mount` (Docker's default profile does); `/proc` not masked by the runtime, or the fresh `/proc` is refused |
| `chroot` into the new root | `CAP_SYS_CHROOT` |
| Switches to the box's own UID and GID and drops groups (`setresuid`, `setresgid`, `setgroups`) | `CAP_SETUID`, `CAP_SETGID` |
| Gives the box directory to the box user and takes it back (`chown`) | `CAP_CHOWN`, `CAP_FOWNER`, `CAP_DAC_OVERRIDE` |
| Kills every process of the box, which run under another UID | `CAP_KILL` |
| Sets resource limits for the program | `CAP_SYS_RESOURCE` when a limit is above the container's own |
| Creates `box-N` under its control group, moves the program in, writes `memory.max`, reads `cpu.stat` and `memory.events` (`cg.c`) | A **writable** cgroup v2 file system with a subtree of its own in which the memory controller is enabled. An unprivileged container gets `/sys/fs/cgroup` read-only |
| Installs a system-call filter on the program (2.4 and later) | Nothing extra |

So the least that could work is roughly: `cap_add` of `SYS_ADMIN`, `SYS_CHROOT`, `SETUID`, `SETGID`,
`CHOWN`, `FOWNER`, `DAC_OVERRIDE`, `KILL`, `SYS_RESOURCE`; `security_opt` of `seccomp=unconfined`,
`apparmor=unconfined` and `systempaths=unconfined`; a private cgroup namespace with a writable
cgroup mount; no `no-new-privileges` (isolate is setuid). What `privileged: true` grants beyond
that list is every other capability (`SYS_MODULE`, `SYS_RAWIO`, `NET_ADMIN`, `SYS_TIME`, ...) and
access to every device of the host.

**The Compose file keeps `privileged: true`.** The reduced set has never been run, so writing it
into the file would replace something untested and documented upstream ("you probably have to make
them privileged") with something untested and undocumented. It would also promise more than it
gives: `CAP_SYS_ADMIN` without seccomp or AppArmor is, for practical purposes, root on the host's
kernel. Trying the reduced set is a sensible experiment **after** the self-test passes with
`privileged: true`, with the self-test as the judge. It is not a change to make blind.

**Why its own VM.** A container with those privileges is not a security boundary. The boundary
around student code is isolate; if a kernel bug or an isolate bug lets a program out of its box, it
is root in a container that can reach the kernel almost without restriction, which means root on
that machine. Therefore that machine must hold nothing worth having: no database, no API, no
signing key, no other student's work at rest. Its only secret is the worker token, which can claim
compile jobs and post their results and nothing else, and its only permitted connection is to the
server's worker listener. The server does not trust the worker either: in production it hands jobs
only to a worker that reports the `isolate` sandbox and a passed self-test. This is ADR-005; the
virtual machine is the second boundary and the container is not counted as one. It is also why no
service that faces the internet is privileged or mounts the Docker socket, and why the static suite
fails if one ever is.

The worker stays **gated**: nothing in this work started it, the validation script cannot start it,
and the first thing to happen on the worker VM is `selftest`.

## 12. Checks from a second computer, and checks no script makes

From a computer on the network students will use, with the stack up (`<server>` is the scratch
host's address; add a hosts-file entry for the names if they are not in DNS; with the throw-away
authority copy `infrastructure/nginx/certs/validation-ca.pem` over and add `--cacert`):

1. `curl -sS https://<public name>/api/v1/health` returns JSON with `"status": "ok"`.
2. `curl -sS -o /dev/null -w '%{http_code}\n' https://<public name>/` prints 200.
3. `curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' http://<public name>/` prints
   `301 https://<public name>/`.
4. `curl -sS -o /dev/null -w '%{http_code}\n' https://<public name>/internal/v1/worker/claim`
   prints 404.
5. `for p in 5432 6379 8000 8080 8100 8443; do nc -vz -w 3 <server> $p; done`: every port refused
   or timed out. (Once 8443 is bound to the worker-facing address it must answer from the worker VM
   and from nowhere else.)
6. In a browser: open the portal, sign in as an administrator, open an examination's monitoring
   page, and confirm in the developer tools that the WebSocket to `/api/v1/ws/monitor/...` opens and
   stays open for several minutes.
7. With the packaged student client: enter the server address, sign in with an examination
   credential, join, and confirm that the timer runs.
8. In the proxy's access log, the address recorded for those requests is the second computer's, not
   an address of a Docker network (section 6).

Checks that need a person and are in no script:

- a reboot of the host, and `systemctl restart docker`: every service returns without help;
- the real certificate and its renewal;
- the rate limits under load (`tests/load/loadtest.py` through the proxy; `DEPLOYMENT.md` section 11);
- the monitoring profile;
- institutional sign-in against the real provider.

## 13. What other documents and code need

This work owned `infrastructure/**`, the root Compose file, `.dockerignore`, `.env.example`,
`.github/workflows/**`, the static suite, the validation script, this document and
`docs/BACKUP_AND_RECOVERY.md`. It changed nothing else. These statements elsewhere are now out of
date:

| Where | Says | Now |
| --- | --- | --- |
| `docs/DEPLOYMENT.md:31` | `proxy` is `nginx:1.27-alpine` | `nginx:1.30-alpine` |
| `docs/DEPLOYMENT.md:240-242` | isolate is built at tag `v2.0`; the entry point starts `isolate-cg-keeper` | Tag `v2.7`, pinned by commit; the entry point prepares the control groups itself and there is no keeper |
| `docs/DEPLOYMENT.md:324-326` | After scaling, restart or reload the proxy, because nginx resolves `api` when it loads | The names are looked up again every ten seconds; a reload should not be needed (unproven) |
| `docs/DEPLOYMENT.md`, section 2 | The table of `.env` variables | Add `SECUREC_DB_CONNECT_TIMEOUT_SECONDS`, `SECUREC_DB_LOCK_TIMEOUT_SECONDS`, `SECUREC_DB_IDLE_IN_TRANSACTION_TIMEOUT_SECONDS` |
| `docs/DEPLOYMENT.md`, section 15, "Still open" | Confirm that `SECUREC_INTERNAL_CA_BUNDLE` reaches the worker | Now an explicit substitution (D7); still to be seen in a run |
| `docs/INSTALLATION.md:52` | `nginx:1.27-alpine` and isolate `v2.0` among the unverified versions | `nginx:1.30-alpine`, isolate `v2.7` |

Nothing in `services/**` or `apps/**` has to change for the deployment files as they stand: the
health endpoints, the command-line commands and the settings the files rely on all exist. Two
notes for whoever owns that code:

- `services/execution-worker/worker/sandbox/isolate.py` was written from isolate 2.0's manual. Its
  options and meta keys are unchanged in 2.7, but 2.7 refuses file locks and a few other system
  calls inside a box. If a probe of the self-test fails for that reason, the cause is to be
  understood, not switched off.
- `services/backend/app/core/config.py:32-33` counts database connections as "(N + 1) x" the pool;
  the Compose file and `DEPLOYMENT.md` count the scheduler as well, "(N + 2) x". The second is
  right for this layout.
