# Deployment

Step-by-step production deployment of SecureC Exam using the files in `infrastructure/`. Read
[INSTALLATION.md](INSTALLATION.md) first for the components, prerequisites and network rules.

> **Run once, in a validation environment; not yet where it will be used.** The files described
> here were written without a container runtime. On 2026-11-26 they were run for the first time:
> the server stack in one KVM virtual machine and the worker container in another (Ubuntu 24.04.5,
> kernel 6.8, Docker Engine 29.10.1, Compose 5.8.0), on one workstation, with user-mode networking
> between them, certificates from a throw-away authority, no DNS name and no public address.
> [DEPLOYMENT_VALIDATION.md](DEPLOYMENT_VALIDATION.md) has every observation, the defects that run
> exposed and their fixes, and what that environment cannot show: a real certificate and its
> renewal, a firewall, students' networks, load, a host reboot, the monitoring profile and
> institutional sign-in. The steps below are the ones that were run; the commands quoted are the
> scripts' own. Do a complete rehearsal on your own hosts with
> `scripts/deploy/validate-deployment.sh` and `scripts/deploy/validate-worker.sh`, and the
> [pre-go-live checklist](#14-pre-go-live-checklist), before any real examination.

**Contents:** [1 Target layout](#1-target-layout),
[2 Variables in `.env`](#2-variables-in-env), [3 Backend settings](#3-backend-settings),
[4 Worker settings](#4-worker-settings), [5 What production refuses](#5-what-production-refuses),
[6 Server host, step by step](#6-server-host-step-by-step), [7 TLS](#7-tls-termination),
[8 Private listener](#8-the-private-listener), [9 Worker VM](#9-worker-virtual-machine),
[10 Institutional sign-in](#10-institutional-sign-in), [11 Rate limits](#11-rate-limits-and-shared-addresses),
[12 Scaling](#12-scaling), [13 Monitoring, upgrade, rollback](#13-monitoring-logs-upgrade-and-rollback),
[14 Pre-go-live checklist](#14-pre-go-live-checklist),
[15 Corrections and open items](#15-corrections-made-after-review-and-what-remains-open)

## 1. Target layout

`infrastructure/deployment/docker-compose.prod.yml` (server host):

| Service | Image | Networks | Purpose |
| --- | --- | --- | --- |
| `proxy` | `nginx:1.30-alpine` | `edge`, `app` | TLS; publishes 443, 80 and `${SECUREC_INTERNAL_BIND:-127.0.0.1}:8443` |
| `admin-web` | built from `admin-web.Dockerfile` | `app` | Static portal on 8080 |
| `api` | built from `backend.Dockerfile` | `app`, `data`, `egress` | Public API on 8000, `SECUREC_RUN_SCHEDULER=0` |
| `scheduler` | same image | `data` | The one process with `SECUREC_RUN_SCHEDULER=1` |
| `internal` | same image, `uvicorn app.internal_main:app` | `app`, `data` | Worker API on 8100 |
| `db` | `postgres:18-alpine` | `data` | Volume `db-data` |
| `redis` | `redis:8-alpine` | `data` | No persistence, 256 MB, `allkeys-lru` |
| `prometheus`, `blackbox`, `postgres-exporter`, `redis-exporter` | profile `monitoring` | `app` and/or `data`; `prometheus` also `monitor` | Optional |

| Network | Kind | Who is on it | Why |
| --- | --- | --- | --- |
| `edge` | normal | `proxy` | The only published ports of the stack: 443, 80 and the bound 8443 |
| `app` | `internal: true` | `proxy`, `api`, `internal`, `admin-web` | Proxy to application traffic; no route out |
| `data` | `internal: true` | `api`, `scheduler`, `internal`, `db`, `redis`, exporters | Database and Redis; no route out |
| `egress` | normal | `api` only | Outbound access for institutional sign-in. Nothing on it publishes a port |
| `monitor` | normal | `prometheus` only (optional profile) | Lets Prometheus publish `127.0.0.1:9090`; a port cannot be published from an internal network |

The database, Redis, the scheduler and the internal API therefore have no route to the outside.
The backend containers run as a non-root user with a read-only root file system, all capabilities
dropped and `no-new-privileges`. The Docker socket is mounted nowhere. On the worker host,
`docker-compose.worker.yml` runs one `worker` service with eight capabilities, a writable cgroup
tree and a private cgroup namespace (not `privileged`; section 9), a 1 GB `tmpfs` for sandbox boxes
and a read-only mount of `worker-ca/` for an optional private authority.

## 2. Variables in `.env`

These are substituted into the Compose files. Start from `.env.example`.

| Variable | Used by | Required | Meaning |
| --- | --- | --- | --- |
| `POSTGRES_PASSWORD` | server | yes | Database password; also embedded in the backend's connection URL, so use URL-safe characters |
| `SECUREC_SECRET_KEY` | server | yes | Signs access tokens. At least 32 random characters |
| `SECUREC_WORKER_TOKEN` | server and worker | yes | Shared secret for the worker API. At least 32 random characters |
| `SECUREC_INSTITUTION_NAME` | server | yes | Shown in the client and on receipts |
| `SECUREC_PUBLIC_HOST` | server | yes | Host name only, for example `exam.example.edu`. The Compose file derives the public URL, the portal URL and the allowed origins from it |
| `SECUREC_ALLOWED_EMAIL_DOMAINS` | server | no | Comma-separated. Applied to institutional sign-in and roster imports. Empty means any domain |
| `SECUREC_OIDC_ISSUER`, `SECUREC_OIDC_CLIENT_ID`, `SECUREC_OIDC_CLIENT_SECRET`, `SECUREC_OIDC_PROVIDER_NAME` | server | no | Institutional sign-in; all three of issuer, client id and secret must be set to enable it |
| `SECUREC_MIN_CLIENT_VERSION` | server | no | Oldest student client allowed to join (default `0.1.0`) |
| `SECUREC_DEFAULT_SUBMISSION_RETENTION_DAYS`, `SECUREC_DEFAULT_INCIDENT_RETENTION_DAYS` | server | no | Defaults 365 and 180; an examination's policy may override |
| `SECUREC_INTERNAL_BIND` | server | in practice yes | Host address the private listener (8443) is bound to. `.env.example` sets `127.0.0.1`, which no worker can reach; change it to the server's address on the worker-facing network |
| `SECUREC_LOGIN_RATE_PER_MINUTE` | server | no | Sign-in attempts per minute for one identifier (default 10). The brute-force control |
| `SECUREC_LOGIN_RATE_PER_ADDRESS_PER_MINUTE` | server | no | Sign-in attempts per minute from one client address (default 600). Must exceed the largest group behind one address. See section 11 |
| `SECUREC_DB_POOL_SIZE`, `SECUREC_DB_MAX_OVERFLOW` | server | no | Database connections per backend process (defaults 10 and 10). See section 12 |
| `SECUREC_DB_CONNECT_TIMEOUT_SECONDS` | server | no | Seconds to wait for a database that is down or unreachable before answering 503 (default 5). Without a limit the driver waits 130 s and every request thread waits with it |
| `SECUREC_DB_LOCK_TIMEOUT_SECONDS` | server | no | Longest wait for a row lock before answering 503 (default 20; 0 = no limit) |
| `SECUREC_DB_IDLE_IN_TRANSACTION_TIMEOUT_SECONDS` | server | no | PostgreSQL closes a connection that is idle inside a transaction this long, so a stuck request cannot hold a lock for ever (default 120; 0 = never) |
| `SECUREC_INTERNAL_API_URL` | worker | yes | For example `https://exam-internal.example.edu:8443`. Must be `https` |
| `SECUREC_WORKER_ID` | worker | yes when there is more than one worker host | Name the worker reports (Compose default `worker-1`). Must be different on every worker host |
| `SECUREC_WORKER_CONCURRENCY` | worker | no | Parallel sandbox slots, 1 to 64 (Compose default 4) |
| `SECUREC_INTERNAL_CA_BUNDLE` | worker | no | Path inside the worker container of a PEM bundle for verifying the internal API's certificate, for example `/etc/securec/ca/internal-ca.pem`. Only for a private certificate authority. Passed through only when set |

Generate each secret separately: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.
Keep `.env` readable by root only and out of version control and backups that are not encrypted.

## 3. Backend settings

Every setting is an environment variable with the prefix `SECUREC_`
(`services/backend/app/core/config.py`). The production Compose file sets the ones marked *set*;
add others under `x-backend.environment` if you need them.

| Variable | Default | Production Compose | Meaning |
| --- | --- | --- | --- |
| `SECUREC_ENV` | `development` | *set* `production` | `production` enables the start-up refusal in section 5 and HSTS |
| `SECUREC_DATABASE_URL` | SQLite file | *set* | `postgresql+psycopg://...` |
| `SECUREC_DB_POOL_SIZE`, `SECUREC_DB_MAX_OVERFLOW` | 10, 10 | *set* from `.env` | Connections per process: at most the sum, 20 by default. See section 12 |
| `SECUREC_DB_CONNECT_TIMEOUT_SECONDS`, `SECUREC_DB_LOCK_TIMEOUT_SECONDS`, `SECUREC_DB_IDLE_IN_TRANSACTION_TIMEOUT_SECONDS` | 5, 20, 120 | *set* from `.env` | How long a request may wait for the database, for a row lock, and how long a transaction may sit idle. A request that waits longer is answered `503 DATABASE_UNAVAILABLE` with `Retry-After` |
| `SECUREC_REDIS_URL` | none | *set* | Required in production |
| `SECUREC_SECRET_KEY`, `SECUREC_WORKER_TOKEN` | development values | *set* | See section 2 |
| `SECUREC_ACCESS_TOKEN_TTL_SECONDS` | 900 | | Access token lifetime |
| `SECUREC_REFRESH_TOKEN_TTL_SECONDS` | 43200 | | Refresh token lifetime (12 hours) |
| `SECUREC_REFRESH_RETRY_WINDOW_SECONDS` | 600 | | How long a client may repeat a token renewal whose answer was lost, using the retry key it sent the first time (0 = never). See ADR-028 |
| `SECUREC_PUBLIC_BASE_URL` | `http://127.0.0.1:8000` | *set* `https://<host>` | Used to build the identity provider callback URL |
| `SECUREC_ADMIN_WEB_URL` | `http://localhost:5173` | *set* `https://<host>` | Where the portal lives; the only accepted portal redirect after sign-in |
| `SECUREC_ALLOWED_ORIGINS` | development origins | *set* `https://<host>,app://securec` | CORS. `app://securec` is the student client's origin and must stay |
| `SECUREC_TRUSTED_PROXY_COUNT` | 0 | *set* 1 | How many proxies' `X-Forwarded-For` entries to trust |
| `SECUREC_MAX_REQUEST_BYTES`, `SECUREC_MAX_UPLOAD_BYTES` | 1 MiB, 5 MiB | | Body limits; roster uploads use the larger one |
| `SECUREC_ALLOWED_EMAIL_DOMAINS` | empty | *set* | See section 2 |
| `SECUREC_OIDC_*` | none | *set* | See section 10 |
| `SECUREC_MIN_CLIENT_VERSION` | `0.1.0` | *set* | See [PACKAGING_GUIDE.md](PACKAGING_GUIDE.md) |
| `SECUREC_SUBMISSION_GRACE_SECONDS` | 5 | | A final submission this late is still accepted; the deadline sweeper waits the same time |
| `SECUREC_PREFLIGHT_VALIDITY_SECONDS` | 900 | | A preflight older than this must be repeated before entry |
| `SECUREC_LOGIN_RATE_PER_MINUTE` | 10 | *set* from `.env` | Sign-in attempts per identifier (account or roll number). The brute-force control |
| `SECUREC_LOGIN_RATE_PER_ADDRESS_PER_MINUTE` | 600 | *set* from `.env` | Sign-in attempts per client address. A class behind one address shares it. See section 11 |
| `SECUREC_API_RATE_PER_MINUTE` | 1200 | | Per signed-in user |
| `SECUREC_QUEUE_MAX_DEPTH` | 400 | | Compile requests are refused with a retry hint beyond this |
| `SECUREC_JOB_RUNNING_TIMEOUT_SECONDS`, `SECUREC_JOB_MAX_ATTEMPTS` | 90, 2 | | When a silent worker's job is re-queued or failed |
| `SECUREC_WORKER_STALE_SECONDS` | 30 | | A worker not heard from for this long is not counted |
| `SECUREC_ARGON2_TIME_COST`, `SECUREC_ARGON2_MEMORY_KIB`, `SECUREC_ARGON2_MAX_CONCURRENCY` | 3, 65536, 4 | | Password and credential hashing cost. At most the given number of hashes run at once per process, so peak memory is concurrency x memory (256 MiB by default). Hashing happens outside any database transaction; issuing credentials for a whole roster uses the same number of threads |
| `SECUREC_RUN_SCHEDULER` | on | *set* per service | On in exactly one process |
| `SECUREC_SERVE_INTERNAL_API` | on | *set* off | Must be off in production |
| `SECUREC_AUTO_CREATE_SCHEMA` | off | *set* off | Must be off in production |
| `SECUREC_DOCS_ENABLED` | on | *set* off | Interactive documentation at `/api/v1/docs` |
| `SECUREC_DEMO_MODE` | off | *set* off | Must be off in production |
| `SECUREC_DEFAULT_SUBMISSION_RETENTION_DAYS`, `SECUREC_DEFAULT_INCIDENT_RETENTION_DAYS` | 365, 180 | *set* | Used when neither the examination's policy nor the administrator's Settings page gives a value. See [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md) |
| `SECUREC_HEARTBEAT_SAMPLE_SECONDS` | 30 | | How often a heartbeat is stored as a row |
| `SECUREC_LOG_LEVEL` | `INFO` | | |
| `SECUREC_EXTRA_DEV_ORIGINS` | empty | | Development only; leave unset |

## 4. Worker settings

Read by `services/execution-worker/worker/config.py`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `SECUREC_ENV` | `development` | The worker Compose file sets `production` |
| `SECUREC_INTERNAL_API_URL` | `http://127.0.0.1:8000` | The private listener |
| `SECUREC_WORKER_TOKEN` | development value | Same value as on the server |
| `SECUREC_SANDBOX` | `isolate` | `isolate`, or `dev-unsafe` (development only) |
| `SECUREC_WORKER_CONCURRENCY` | 2 | Parallel slots; each uses its own sandbox box |
| `SECUREC_WORKER_ID` | host name and process id | Name shown on the system page; must be unique per worker. The worker Compose file sets it from `.env`, default `worker-1` |
| `SECUREC_ISOLATE_PATH`, `SECUREC_GCC_PATH` | `/usr/local/bin/isolate`, `/usr/bin/gcc` | Set by the image |
| `SECUREC_FIRST_BOX_ID` | 0 | First box number; change only when two workers share one host |
| `SECUREC_VERIFY_TLS` | on | Leave on |
| `SECUREC_INTERNAL_CA_BUNDLE` | empty | Path of a PEM bundle used to verify the internal API's certificate. When set, that bundle alone is trusted for this connection. The worker refuses to start if the path is not a readable file |
| `SECUREC_ALLOW_UNSAFE_DEV_RUNNER`, `SECUREC_DEV_COMPILER` | off, empty | Development only |

## 5. What production refuses

**Public API.** With `SECUREC_ENV=production`, `app.main` refuses to start, and
`python -m app.cli check-config` exits with status 1, if any of these is true:

1. `SECUREC_SECRET_KEY` is the development value or shorter than 32 characters.
2. `SECUREC_WORKER_TOKEN` is the development value or shorter than 32 characters.
3. `SECUREC_DATABASE_URL` points to SQLite.
4. `SECUREC_DEMO_MODE` is on.
5. `SECUREC_PUBLIC_BASE_URL` does not start with `https://`.
6. `SECUREC_ALLOWED_ORIGINS` contains `*` or any `http://` origin.
7. `SECUREC_REDIS_URL` is not set.
8. `SECUREC_SERVE_INTERNAL_API` is on.
9. `SECUREC_AUTO_CREATE_SCHEMA` is on.

Outside production `check-config` lists the same points as "would have to change" and exits 0.
Demonstration data has further guards: `seed-demo` and `reset-demo` exit unless `SECUREC_DEMO_MODE=1`
outside production, and an account they created is refused at sign-in when demonstration mode is off.

**Worker.** `python -m worker` exits with status 2 if the sandbox name is unknown, the concurrency is
outside 1 to 64, `SECUREC_INTERNAL_CA_BUNDLE` is set but is not a readable file, or, in production:
the token is the development value or shorter than 32 characters, the API URL is not `https`,
`SECUREC_ALLOW_UNSAFE_DEV_RUNNER` is set, or the sandbox is `dev-unsafe`. A production worker also
exits before claiming any job if its self-test fails or its sandbox does not isolate (section 9).

**Server, about workers.** The worker's own refusal is not relied on. In production the server
hands a job only to a worker whose latest heartbeat reports the sandbox `isolate` **and** a passed
self-test (`403 WORKER_NOT_ACCEPTED` otherwise), and only such workers count as available. Outside
production a worker that reported a failed self-test is refused as well. The server checks what the
worker reports: this guards against a misconfigured or broken worker, not against a holder of the
worker token who lies, which is why the private listener is firewalled to the worker VM.

## 6. Server host, step by step

Run from the repository root. `COMPOSE` below stands for
`docker compose --env-file .env -f infrastructure/deployment/docker-compose.prod.yml`.

0. **Install Docker Engine and the Compose plugin** from Docker's own package repository, not
   from the distribution's `docker.io` package (the files need Compose 2.20 or later; the worker
   needs Docker Engine 28 or later). On Ubuntu or Debian:

   ```sh
   sudo sh scripts/deploy/install-docker.sh --add-user
   ```

   The script runs the commands of Docker's installation instructions: it adds Docker's signing
   key (`/etc/apt/keyrings/docker.asc`) and repository (`/etc/apt/sources.list.d/docker.list`),
   installs `docker-ce`, `docker-ce-cli`, `containerd.io`, `docker-buildx-plugin` and
   `docker-compose-plugin`, and enables the service. `--add-user` puts the account that called
   `sudo` in the `docker` group; log out and in again afterwards. Membership of that group is
   equivalent to root on the host: give it to the operating account only. Use the ordinary
   ("rootful") engine: rootless Docker cannot bind ports 80 and 443 as the Compose file does, and
   hides clients' addresses from the proxy. Docker publishes ports with its own packet-filter
   rules, ahead of `ufw`: a `ufw deny` does not close a published port. Restrict published ports
   in the `DOCKER-USER` chain or on a firewall in front of the host.

   In the validation run this installed Docker Engine 29.10.1 and Compose 5.8.0 on Ubuntu 24.04.5.
   The whole procedure below can then be rehearsed with one command, which uses a project of its
   own and never the production name: `scripts/deploy/validate-deployment.sh` (add
   `--allow-destructive` for the complete run).
1. Create `.env` (section 2) with mode 600.
2. Place the four certificate files in `infrastructure/nginx/certs/` (its `README.md` lists them).
3. Edit `infrastructure/nginx/nginx.conf`: add the worker's address to the 8443 server block
   (section 8) and check the per-address limits against the largest group behind one address
   (section 11). Without institutional sign-in, remove `egress` from the `api` service (section 10).
4. Check that every image tag referenced by the Compose file and Dockerfiles exists.
5. Validate before starting anything: `$COMPOSE config >/dev/null` fails if `.env` lacks a variable.
6. Build and start: `$COMPOSE up -d --build`. Then check the proxy accepted its configuration:
   `$COMPOSE ps` shows `proxy` running and `$COMPOSE exec proxy nginx -t` reports no error. If the
   proxy keeps restarting, read `$COMPOSE logs proxy`; a missing certificate file is the usual cause.
7. Apply migrations: `$COMPOSE exec api python -m app.cli migrate`. The API starts before the schema
   exists and logs "could not verify roles; has the database been migrated?" until this is done.
8. Check the configuration: `$COMPOSE exec api python -m app.cli check-config`.
9. Create the administrator: `$COMPOSE exec api python -m app.cli create-admin --email <address> --name "<name>"`.
10. Bring up the worker (section 9), then do the [post-install verification](INSTALLATION.md#8-post-install-verification).

## 7. TLS termination

- TLS ends at `proxy`; traffic from the proxy to the application containers is plain HTTP on the
  internal `app` network.
- `nginx.conf` reads `fullchain.pem` and `privkey.pem` (public listener) and
  `internal-fullchain.pem` and `internal-privkey.pem` (private listener) from `/etc/nginx/certs`,
  enables TLS 1.2 and 1.3 only, and sends HSTS. Port 80 only redirects.
- The backend trusts exactly one proxy hop (`SECUREC_TRUSTED_PROXY_COUNT=1`), and the proxy sets
  `X-Forwarded-For` to the connecting address instead of appending to it, so a client cannot forge
  its address. Another proxy in front means changing both together.
- Renewal is not automated: replace the files and run `$COMPOSE exec proxy nginx -s reload`.
- The access log omits query strings, because sign-in redirects carry one-time codes in them.

## 8. The private listener

Workers reach the backend only through `https://<internal name>:8443`, which the proxy forwards to
the `internal` service (`app.internal_main`). It serves `/internal/v1/worker/*` (heartbeat, claim,
job result, cancellation check) and `/internal/health`, and nothing else; every call needs the
worker token; the public listener answers 404 for `/internal/`. It starts the realtime hub, so a
job's completion is pushed through Redis to the API process holding the student's WebSocket. The
client also polls, so a missed push delays a result and never loses it.

- Bind it to the worker-facing interface: `SECUREC_INTERNAL_BIND=<address>` in `.env`.
- Restrict it twice: in the host firewall, and with `allow <worker address>; deny all;` in the 8443
  server block.
- **Certificate trust.** By default the worker verifies the certificate against public certificate
  authorities. For a private authority, copy its PEM bundle into
  `infrastructure/deployment/worker-ca/` on the worker host (world-readable), set
  `SECUREC_INTERNAL_CA_BUNDLE=/etc/securec/ca/<file>.pem` in the worker's `.env` and restart the
  worker. That bundle alone is then trusted for this connection, and the worker refuses to start if
  the file is missing. Never set `SECUREC_VERIFY_TLS=0` instead: this link carries the worker
  token. In the validation run the worker verified the listener's certificate this way, with
  the bundle of a throw-away authority.

## 9. Worker virtual machine

Provision one dedicated Linux VM per worker host (see [INSTALLATION.md](INSTALLATION.md#3-prerequisites)):
cgroup v2, Docker Engine 28 or later, outbound access to the private listener only, no inbound
access except administration. Give it no credentials other than its own `.env`.

```sh
sudo sh scripts/deploy/install-docker.sh --add-user      # section 6, step 0
sudo sh scripts/deploy/prepare-worker-host.sh            # the host requirements below
scripts/deploy/validate-worker.sh                        # build, refusals, self-test, host suite
W="docker compose --env-file .env -f infrastructure/deployment/docker-compose.worker.yml"
$W run --rm worker selftest
$W up -d
```

**What the host must be like.** These are settings of the host's kernel, shared by every container
on it; the container cannot give them to itself and must not change them. The worker's entry
point checks each one and refuses to start if it does not hold, and
`scripts/deploy/prepare-worker-host.sh` sets them (`--check` only reports):

| Requirement | Why | A stock Ubuntu 24.04 server |
| --- | --- | --- |
| `kernel.core_pattern` is not a pipe | A program that crashes in the sandbox would start the host's core-dump helper outside the sandbox, as root, on data the program controls. `isolate`'s limit on core files does not apply to a pipe | Fails: it pipes to `apport` |
| `apport.service` disabled | It sets the pipe again at every boot | Fails: enabled |
| Swap off, also in `/etc/fstab` | A box's memory limit does not cover swapped-out data | Depends on the image; off in the cloud image |
| `fs.protected_hardlinks = 1` (and `protected_symlinks`) | `isolate` relies on it when it changes the owner of files in a box | Holds |
| `kernel.dmesg_restrict = 1` | The kernel log is not for student programs | Holds |
| cgroup v2 with the memory controller | `isolate` 2 needs the unified hierarchy | Holds |

**What the image is.** `worker.Dockerfile` builds `isolate` from source at git tag `v2.7` (build
arguments `ISOLATE_REF` and `ISOLATE_COMMIT`; the build fails if the tag no longer points at that
commit), installs it setuid root as its documentation requires, and adds GCC, `isolate`'s own
`isolate-check-environment` and the worker. A second build target, `validation`, adds pytest and
the worker's tests so that the sandbox host suite can run in the container; it is never deployed.

**What the entry point does.** It checks the host (table above) and that the box directory is a
size-limited tmpfs owned by root with mode 0755. It prepares the control groups `isolate` needs
(upstream's `isolate-cg-keeper` cannot do it inside a container), refusing without cgroup v2, a
private cgroup namespace or a writable cgroup tree. Then it runs the worker as the unprivileged
`worker` user. Its modes are `run` (default), `selftest`, `check-environment` (`isolate`'s own
read-only check) and, in the validation image only, `host-suite`.

**The container is not privileged.** `docker-compose.worker.yml` gives it eight capabilities
(`SYS_ADMIN`, `NET_ADMIN`, `SYS_CHROOT`, `SETUID`, `SETGID`, `CHOWN`, `FOWNER`, `DAC_OVERRIDE`),
switches Docker's AppArmor profile off (it forbids mounting) and makes the cgroup tree writable
(`writable-cgroups=true`, which needs Docker Engine 28 or later). In the validation run the
self-test and the host suite passed with exactly that, and the self-test failed when any one of
the ten was taken away. Docker's system-call filter, its masked `/proc` and `/sys` paths and its
device restrictions stay in force, which `privileged: true` would have removed. `SYS_ADMIN`
without AppArmor is still a great deal: the VM, not the container, is the outer boundary.

**A worker that refuses to start is not restarted for ever.** The worker exits with status 2 when
its configuration is unacceptable or its self-test fails. The entry point then keeps the container
up with nothing running in it: the container is `unhealthy`, its log says why, the server sees no
worker, and the hostile probes are not run again every half minute. Fix the cause and recreate the
container (`$W up -d --force-recreate worker`). A worker that crashes is restarted as usual.

**The mandatory self-test.** `selftest` runs ten functional probes and nine isolation probes. The
isolation probes are hostile programs: a sleep past the wall-clock limit, memory exhaustion, a fork
bomb, network connections (including a cloud metadata address), reading and writing host files,
looking for the worker's token and for root, counting visible processes, including host files at
compile time, and a compile bomb. Every line must say `PASS`.

- The worker runs the same probes at every start. In production it exits without claiming a job if
  any probe fails, or if the sandbox does not claim to enforce network, file-system, memory and
  process limits. It reports the failure in its heartbeat so the system page shows it.
- The server enforces the same from its side: in production only a worker whose latest heartbeat
  is recent, names the sandbox `isolate` and reports a passed self-test is given jobs (section 5).
- Give every worker host its own `SECUREC_WORKER_ID` in `.env`. Workers that share a name overwrite
  each other's status row, and the system page then shows one worker where there are two.
- A passing self-test proves the listed probes were defeated on that kernel and configuration, not
  that no escape exists. Keep the VM dedicated and firewalled, and re-run the self-test after every
  kernel, container-runtime or `isolate` change.

In the validation run the self-test passed 19 of 19 probes in the container on Ubuntu 24.04.5
(kernel 6.8) with `isolate` 2.7, and the sandbox host suite passed inside the container as well
([DEPLOYMENT_VALIDATION.md](DEPLOYMENT_VALIDATION.md), section 3, row 11). That is one kernel and
one Docker version: run `scripts/deploy/validate-worker.sh` on your own worker host. If a probe
fails there, fix the cause; do not work around it.

## 10. Institutional sign-in

Optional. The backend is a confidential OpenID Connect client; clients never see its secret.

1. Register a client with your provider. Redirect URI:
   `https://<SECUREC_PUBLIC_HOST>/api/v1/auth/oidc/callback`. Scopes: `openid email profile`.
2. Set `SECUREC_OIDC_ISSUER` (the issuer URL whose `/.well-known/openid-configuration` is fetched),
   `SECUREC_OIDC_CLIENT_ID`, `SECUREC_OIDC_CLIENT_SECRET` and `SECUREC_OIDC_PROVIDER_NAME`.
3. The provider must return a verified email in one of `SECUREC_ALLOWED_EMAIL_DOMAINS`.

The API must reach the provider (discovery document, token endpoint, signing keys). The Compose
file gives the `api` service, and no other, an outbound route through the `egress` network, which
publishes no port. Narrow it in the host firewall to the provider's addresses and port 443, or
delete `egress` from the `api` service's `networks` if you do not use institutional sign-in.

It has been tested only against a fake provider inside the test suite, never a real one. Issue
examination credentials as a fallback in case the provider is unreachable on examination day.

## 11. Rate limits and shared addresses

A whole examination room often reaches the server through **one shared address** (campus NAT, a
hostel gateway). Any limit counted per client address then applies to the class as a whole, so
per-address limits here are a flood guard only and are sized generously. What protects accounts
against password guessing is counted **per identifier** and per signed-in user, and is unaffected
by how many students share an address.

| Layer | Limit | Counted per | Value | Role |
| --- | --- | --- | --- | --- |
| Application | `SECUREC_LOGIN_RATE_PER_MINUTE` | identifier (account or roll number) | 10 a minute | **The brute-force control.** Keep it low |
| Application | `SECUREC_LOGIN_RATE_PER_ADDRESS_PER_MINUTE` | client address | 600 a minute | Flood guard on sign-in; must exceed the class size |
| Application | `SECUREC_API_RATE_PER_MINUTE` | signed-in user | 1200 a minute | One runaway client cannot crowd out the rest |
| nginx | zone `auth` on `/api/v1/auth/` | client address | 100 requests a second, burst 1000 | Flood guard |
| nginx | zone `api` on `/api/` | client address | 1500 requests a second, burst 3000 | Flood guard |
| nginx | `limit_conn perip` | client address | 4000 connections | Flood guard |

In addition every guess costs an Argon2id computation, and at most
`SECUREC_ARGON2_MAX_CONCURRENCY` of those run at once per process.

**Sizing.** The nginx values are arithmetic for at least 500 students behind one address; the
reasoning is written out in the comment above the zones in `nginx.conf`.

**Tuning.** With N the largest number of students behind one address:

| Setting | Rule of thumb |
| --- | --- |
| `limit_conn perip` | about 8 x N |
| zone `api` rate | about 3 x N requests a second, burst twice the rate |
| zone `auth` rate | about N / 5 requests a second, burst 2 x N |
| `SECUREC_LOGIN_RATE_PER_ADDRESS_PER_MINUTE` | above N |

A request refused by nginx is answered 429. These numbers have not been exercised: no nginx has
run, and the load test ran without a proxy. Before an examination, run `tests/load/loadtest.py`
through the proxy from the students' network at the expected class size and confirm there are no
429 responses.

## 12. Scaling

- **API processes.** Each `api` container is one process. Add replicas with
  `$COMPOSE up -d --no-deps --no-recreate --scale api=N api`. The proxy looks the name `api` up
  again every ten seconds (`resolver` and `resolve` in `nginx.conf`) and needs no reload. In the
  validation run, going to two and to four replicas, every replica was serving within that
  time and no request failed.
- **Remove replicas only outside examinations.** Going from four replicas to one, about one
  request in forty was answered 504 after six seconds: until its next look-up the proxy still
  holds the addresses of the removed containers, and a request caught on one of them when the
  look-up happens is not retried. Clients retry, but do not do this while students are working.
- **Redis is what makes more than one API process correct.** WebSocket messages published in one
  process reach sockets held by another through Redis publish/subscribe, and rate-limit counters are
  shared through Redis. Production refuses to start without it. Redis holds nothing durable; if it
  restarts, counters reset and dashboards refresh on the next update.
- **If Redis is down, requests still succeed.** A Redis error in the rate limiter does not fail the
  request: the limiter logs it and counts in a per-process in-memory limiter until Redis answers
  again, so saving and submitting continue. Meanwhile limits are per process, realtime messages
  reach only sockets held by the process that produced them (dashboards and pushed job results
  lag; clients poll for results anyway), and readiness reports 503. A real outage has not been
  rehearsed.
- **Exactly one scheduler.** Deadlines, heartbeat ageing, job recovery, examination closing and
  retention run in the `scheduler` service. Each task re-checks state under a row lock, so a second
  scheduler wastes work rather than corrupting data, but run one. Each API process additionally
  flushes its own dashboard updates once a second.
- **Database connections.** Every backend process opens at most `SECUREC_DB_POOL_SIZE` +
  `SECUREC_DB_MAX_OVERFLOW` connections: 10 + 10 = 20 by default. The processes are N API
  replicas, the internal listener and the scheduler (a separate service here; leave it out if you
  run the scheduler inside an API process). The total, (N + 2) x 20, must stay below PostgreSQL's
  `max_connections` (100 by default, a few of them reserved for administrators):

  | API replicas (N) | Processes | Connections at most | Against 100 |
  | --- | --- | --- | --- |
  | 1 | 3 | 60 | fits |
  | 2 | 4 | 80 | fits, with little room for backups, the exporter and `psql` |
  | 3 | 5 | 100 | does not fit |

  From three replicas on, lower the pool settings in `.env` or raise `max_connections`; the Compose
  file does not set it. The pool sizes have not been tuned against a real load on PostgreSQL.

  Each API process serves requests on 40 worker threads, so with the default pool up to 20 requests
  use the database at once and the rest wait for a connection (30 s at most, then the request
  fails). A request holds a connection only while its own thread is running, or while its clean-up
  is pending, never while it waits for a thread; that property is what keeps the two pools from
  deadlocking (`ARCHITECTURAL_DECISIONS.md`, ADR-022) and is covered by a test. More API processes,
  not a larger pool, are the way to serve more students: see `docs/PERFORMANCE_REPORT.md`.
- **Workers.** Add slots with `SECUREC_WORKER_CONCURRENCY` or add worker VMs, each with its own
  `SECUREC_WORKER_ID`. Compile requests beyond `SECUREC_QUEUE_MAX_DEPTH` are refused with a retry
  hint. Saving and submitting never depend on a worker.
- **Evidence.** The only measurements are from one process on SQLite with simulated workers on a
  laptop ([PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md)); they do not establish capacity for this
  layout. Run `tests/load/loadtest.py --database-url ...` against a staging copy of your deployment.

## 13. Monitoring, logs, upgrade and rollback

**Endpoints**

| Endpoint | Meaning |
| --- | --- |
| `GET /api/v1/health` | Liveness and identity: version, institution, minimum client version, server time. Unauthenticated |
| `GET /api/v1/health/time` | Server time, used by clients to measure clock offset |
| `GET /api/v1/health/ready` | 200 when the database (and Redis, when configured) answer; 503 otherwise. Also reports how many accepted execution workers are connected, without letting that decide readiness |
| `GET /internal/health` | Liveness of the internal API (private listener only) |
| `GET /api/v1/admin/system` | Administrators only: queue and worker status; the portal's system page shows it |

**Prometheus (optional).** `$COMPOSE --profile monitoring up -d` adds Prometheus
(`prometheus.yml`): blackbox probes of the two health endpoints and scrapes of the PostgreSQL and
Redis exporters. The application exposes no `/metrics` endpoint; no alert rules are provided.

**Logs.** The backend writes one JSON object per request to standard output with a request id, path,
status and duration; the id is also returned in `X-Request-ID` and in every error body, so a
student's error message can be matched to a log line. Student program output is never logged.
Query strings are never logged, by the proxy or by the backend: sign-in redirects carry one-time
codes there. The web server inside the backend containers is therefore started with
`--no-access-log`; its own access log would print them, as the first validation run showed. Keep
that option if you change the command.

**Upgrade.** Never during an examination.

1. Take a backup and verify it ([BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md)); read
   `CHANGELOG.md` for migrations and for a raised minimum client version.
2. Build the new images (`$COMPOSE build`) and stop the writers (`$COMPOSE stop api scheduler internal`).
3. Migrate with the new image, then start: `$COMPOSE run --rm api python -m app.cli migrate` and
   `$COMPOSE up -d`.
4. Rebuild and restart the worker, re-run its self-test, and repeat the post-install verification.

**Rollback.** Image tags in the Compose file are fixed at `0.1.0`; tag each build you deploy so the
previous one stays available. Rolling back across a migration means restoring the backup from
step 1 (discarding everything written since) or an Alembic downgrade tested on a copy first. The
initial migration's downgrade drops every table.

## 14. Pre-go-live checklist

Nothing below was done during development. Each item closes a specific gap.

- [ ] Every image tag and pinned version in the Dockerfiles and Compose files resolves.
- [ ] The backend suite passes on the PostgreSQL version you deploy, including
      `test_postgres_migration_and_append_only_triggers`, with `SECUREC_TEST_DATABASE_URL` pointing
      at an **empty scratch database** (the suite drops and recreates every table in it).
- [ ] Redis paths exercised on a real Redis: two API replicas, a dashboard receiving updates produced
      through the other replica; Redis stopped and started during a mock examination while saving
      and submitting continued.
- [ ] The worker `selftest` passes on the production worker VM, all nineteen probes; the system page
      shows each worker under its own name; a worker with a failing probe is refused by the server.
- [ ] A compile-and-run from a real student client returns a result through the production path.
- [ ] `check-config` accepts the configuration, and the exposure checks in
      [INSTALLATION.md](INSTALLATION.md#8-post-install-verification) pass from outside the server zone.
- [ ] Rate limits sized for the largest group behind one address and proven with the load test
      through the proxy from the examination network, with no 429 responses (section 11).
- [ ] (API replicas + 2) x (pool + overflow) is below `max_connections`, with headroom (section 12).
- [ ] The public API's outbound route is firewalled to the identity provider, or removed. If
      institutional sign-in is used, it was tested against the real provider.
- [ ] A backup has been restored on a scratch host, and the restore drill is scheduled.
- [ ] Signed installers built for each supported platform and run on real student hardware; real
      kiosk mode, content protection and paste blocking checked by hand
      ([PLATFORM_COMPATIBILITY.md](PLATFORM_COMPATIBILITY.md)).
- [ ] A **supervised pilot** with a real class, real laptops and a mock examination, with
      invigilators on the dashboard, a deliberate network interruption, a client crash and recovery,
      and an extension. Findings recorded and resolved.
- [ ] Staff have read [EXAM_DAY_CHECKLIST.md](EXAM_DAY_CHECKLIST.md) and know the paper fallback;
      students have the privacy notice ([PRIVACY_POLICY_TEMPLATE.md](PRIVACY_POLICY_TEMPLATE.md)).

## 15. Corrections made after review, and what remains open

A review of the deployment files by reading them found the defects below. Each has been corrected.
These, a second review and the first real run of the deployment are accounted for one by one in
[DEPLOYMENT_VALIDATION.md](DEPLOYMENT_VALIDATION.md): what the run confirmed, what it contradicted,
and the ten further defects only the run could show.

| Where | What was wrong | What it does now |
| --- | --- | --- |
| `app/security/ratelimit.py` | A Redis error failed every authenticated request, including saving and submitting | Logs the error and counts in a per-process in-memory limiter until Redis answers again (section 12) |
| `app/internal_main.py` | Started no realtime hub, so job-completion pushes from the internal listener were not published | Starts the hub; pushes reach students through Redis. Clients also poll, so results were delayed before, never lost (section 8) |
| `docker-compose.prod.yml`, `api` | No outbound route, so institutional sign-in could not reach the provider | `api` alone is on the `egress` network, which publishes no port (section 10) |
| `nginx.conf`; sign-in limit | Per-address limits would have locked out a class behind one address | Sized for at least 500 students behind one address; new `SECUREC_LOGIN_RATE_PER_ADDRESS_PER_MINUTE`; the per-identifier limit stays the brute-force control (section 11) |
| Database pool defaults | Three backend processes could exceed PostgreSQL's default connection limit | 10 + 10 per process, settable from `.env` (section 12) |
| `.env.example`, `nginx/certs/` | `SECUREC_INTERNAL_BIND` missing; certificate folder absent | Variable listed; folder present with a `README.md`, everything else in it ignored by Git and by image builds |
| `docker-compose.worker.yml` | Worker name depended on `${HOSTNAME}`, which most shells do not export; no way to trust a private certificate authority | `SECUREC_WORKER_ID` from `.env`; `SECUREC_INTERNAL_CA_BUNDLE` and the `worker-ca/` folder (section 8) |
| Worker acceptance | Only the worker decided whether it was fit to run jobs | The server also refuses a worker that did not report `isolate` and a passed self-test (section 5) |
| `admin-web.Dockerfile` | A stub manifest for the desktop workspace could make `npm ci` reject the lock file | The real manifest is copied, the install is limited to the portal and shared packages, and a `.dockerignore` was added |
| `docker-compose.prod.yml`, `prometheus` | Published a port from internal-only networks | Also attached to a `monitor` network |

**Still open:** everything in the notice at the top of this document; Python transitive
dependencies are not pinned (`requirements.txt` says so); PostgreSQL's `max_connections` is not set
by the Compose file; `SECUREC_INTERNAL_CA_BUNDLE` is now passed to the worker explicitly, which
`docker compose ... config` should confirm; and check in your staff's browsers that the dashboard's live updates
work, because the portal's end-to-end tests ran with the API on another origin, not same-origin
under the deployment Content Security Policy.
