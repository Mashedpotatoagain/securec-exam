#!/usr/bin/env bash
# PostgreSQL and Redis for development and validation on Ubuntu, without root.
#
#   scripts/setup/dev-linux-services.sh setup    download, verify, unpack, build, initialise
#   scripts/setup/dev-linux-services.sh start    start both servers
#   scripts/setup/dev-linux-services.sh stop     stop both servers
#   scripts/setup/dev-linux-services.sh status
#   scripts/setup/dev-linux-services.sh env [database]   print the variables the tests read
#
# Nothing is installed on the system: no package is installed, no service is
# created, no file is written outside $SECUREC_HOME (default ~/securec). Both
# servers listen on 127.0.0.1 only and need a password.
#
# PostgreSQL: the PostgreSQL project's own packages for this Ubuntu release,
# unpacked into a directory instead of installed. Each package is checked against
# the repository's signed index (key fingerprint pinned below).
# Redis: built from the release tarball, checked against the published hash.
#
# This is the counterpart of dev-postgres.ps1 for a Linux host. It is not the
# production arrangement (see docs/DEPLOYMENT.md); it exists so that the suites
# that need a real PostgreSQL and a real Redis can run on Linux.

set -euo pipefail

ROOT="${SECUREC_HOME:-$HOME/securec}"
DL="$ROOT/dl"
TOOLS="$ROOT/tools"
RUN="$ROOT/run"

PG_MAJOR=18
PG_PORT="${SECUREC_PG_PORT:-54329}"
PG_USER=securec
PG_KEY_URL="https://www.postgresql.org/media/keys/ACCC4CF8.asc"
PG_KEY_FINGERPRINT="B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8"
PG_REPO="https://apt.postgresql.org/pub/repos/apt"
PG_PREFIX="$TOOLS/pgdeb"
PG_BIN="$PG_PREFIX/usr/lib/postgresql/$PG_MAJOR/bin"
PG_DATA="$RUN/pgdata"
PG_LIBS="$PG_PREFIX/usr/lib/x86_64-linux-gnu:$TOOLS/extralibs/usr/lib/x86_64-linux-gnu"
DATABASES=(securec_test securec_dev securec_load)

REDIS_VERSION="${SECUREC_REDIS_VERSION:-8.12.0}"
REDIS_SHA256="${SECUREC_REDIS_SHA256:-b0100a879b2d45dc97d8fda941127609d648f8913008db1b65a2f72a8ae36c8b}"
REDIS_PORT="${SECUREC_REDIS_PORT:-56379}"
REDIS_BIN="$TOOLS/redis/bin"

say() { printf '%s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
pg() { LD_LIBRARY_PATH="$PG_LIBS${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$PG_BIN/$1" "${@:2}"; }

need() { for tool in "$@"; do command -v "$tool" >/dev/null || die "$tool is required and was not found"; done; }

fetch() {  # fetch URL FILE
  [ -s "$2" ] || curl --fail --silent --show-error --location --max-time 600 --output "$2.partial" "$1"
  [ -s "$2" ] || mv "$2.partial" "$2"
}

check_sha256() {  # check_sha256 FILE EXPECTED
  local actual
  actual="$(sha256sum "$1" | cut -d' ' -f1)"
  [ "$actual" = "$2" ] || die "$(basename "$1"): SHA-256 is $actual, expected $2"
}

# ----- PostgreSQL -------------------------------------------------------------

setup_postgres() {
  if [ -x "$PG_BIN/postgres" ]; then say "PostgreSQL already unpacked: $(pg postgres --version)"; return; fi
  need curl gpg gpgv dpkg-deb sha256sum awk
  . /etc/os-release
  local suite="${VERSION_CODENAME}-pgdg" arch work="$DL/pgdg"
  arch="$(dpkg --print-architecture)"
  [ "$arch" = amd64 ] || die "this script knows the amd64 layout only (found $arch)"
  mkdir -p "$work" && chmod 700 "$work"

  # The repository key, pinned by fingerprint.
  fetch "$PG_KEY_URL" "$work/pgdg.asc"
  local fingerprint
  fingerprint="$(gpg --homedir "$work" --show-keys --with-colons "$work/pgdg.asc" 2>/dev/null | awk -F: '$1 == "fpr" { print $10; exit }')"
  [ "$fingerprint" = "$PG_KEY_FINGERPRINT" ] || die "repository key fingerprint is '$fingerprint', expected $PG_KEY_FINGERPRINT"
  gpg --homedir "$work" --dearmor < "$work/pgdg.asc" > "$work/pgdg.gpg"

  # The signed index of the suite, then the package list it names, then the packages it names.
  rm -f "$work/InRelease" "$work/Release" "$work/Packages.gz"
  fetch "$PG_REPO/dists/$suite/InRelease" "$work/InRelease"
  gpgv --keyring "$work/pgdg.gpg" --output "$work/Release" "$work/InRelease" 2>"$work/gpgv.log" \
    || die "the repository index is not signed by the pinned key (see $work/gpgv.log)"
  local list="main/binary-$arch/Packages.gz" expected
  expected="$(awk -v f="$list" '/^SHA256:/ { on = 1; next } /^[^ ]/ { on = 0 } on && $3 == f { print $1 }' "$work/Release")"
  [ -n "$expected" ] || die "the signed index does not list $list"
  fetch "$PG_REPO/dists/$suite/$list" "$work/Packages.gz"
  check_sha256 "$work/Packages.gz" "$expected"

  mkdir -p "$PG_PREFIX"
  local package
  for package in "postgresql-$PG_MAJOR" "postgresql-client-$PG_MAJOR" libpq5; do
    # The newest version of the package in the index.
    local entry
    entry="$(gzip -dc "$work/Packages.gz" | awk -v p="$package" '
      BEGIN { RS = ""; FS = "\n" }
      { name = ""; version = ""; file = ""; sum = ""
        for (i = 1; i <= NF; i++) {
          if ($i ~ /^Package: /) name = substr($i, 10)
          else if ($i ~ /^Version: /) version = substr($i, 10)
          else if ($i ~ /^Filename: /) file = substr($i, 11)
          else if ($i ~ /^SHA256: /) sum = substr($i, 9)
        }
        if (name == p) print version "\t" file "\t" sum }' | sort -V | tail -n 1)"
    [ -n "$entry" ] || die "the index has no package $package"
    local version file sum
    IFS=$'\t' read -r version file sum <<<"$entry"
    fetch "$PG_REPO/$file" "$work/$(basename "$file")"
    check_sha256 "$work/$(basename "$file")" "$sum"
    dpkg-deb -x "$work/$(basename "$file")" "$PG_PREFIX"
    say "unpacked $package $version (SHA-256 $sum, from the signed index)"
  done

  # Shared libraries the server wants and this machine lacks: the Ubuntu archive's
  # own packages, downloaded by apt (which verifies them) and unpacked, not installed.
  local missing
  missing="$(LD_LIBRARY_PATH="$PG_LIBS" ldd "$PG_BIN/postgres" | awk '/not found/ { print $1 }' | sort -u)"
  if [ -n "$missing" ]; then
    mkdir -p "$TOOLS/extralibs" "$DL/extralibs"
    local library
    for library in $missing; do
      case "$library" in
        liburing.so.2) package=liburing2 ;;
        libnuma.so.1) package=libnuma1 ;;
        *) die "the server needs $library, which is not on this machine and which this script does not know how to obtain" ;;
      esac
      (cd "$DL/extralibs" && apt-get download "$package" >/dev/null) || die "could not download $package"
      dpkg-deb -x "$DL/extralibs/$package"_*.deb "$TOOLS/extralibs"
      say "unpacked $package for $library"
    done
    missing="$(LD_LIBRARY_PATH="$PG_LIBS" ldd "$PG_BIN/postgres" | awk '/not found/ { print $1 }' | sort -u)"
    [ -z "$missing" ] || die "still missing after unpacking: $missing"
  fi
  say "PostgreSQL ready: $(pg postgres --version)"
}

init_postgres() {
  if [ -f "$PG_DATA/PG_VERSION" ]; then say "PostgreSQL data directory already exists: $PG_DATA"; return; fi
  mkdir -p "$RUN" && chmod 700 "$RUN"
  if [ ! -s "$RUN/pg-password.txt" ]; then
    (umask 077 && head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 28 > "$RUN/pg-password.txt")
  fi
  pg initdb --pgdata "$PG_DATA" --username "$PG_USER" --pwfile "$RUN/pg-password.txt" \
    --auth-host scram-sha-256 --auth-local scram-sha-256 --encoding UTF8 --locale C.UTF-8 >"$RUN/initdb.log" 2>&1 \
    || die "initdb failed (see $RUN/initdb.log)"
  cat >> "$PG_DATA/postgresql.conf" <<EOF

# --- SecureC Exam development instance (dev-linux-services.sh) ---
listen_addresses = '127.0.0.1'
port = $PG_PORT
unix_socket_directories = '$RUN'
max_connections = 300
EOF
  say "PostgreSQL data directory initialised: $PG_DATA"
}

postgres_running() { pg pg_ctl --pgdata "$PG_DATA" status >/dev/null 2>&1; }

start_postgres() {
  if postgres_running; then say "PostgreSQL already running on 127.0.0.1:$PG_PORT"; return; fi
  pg pg_ctl --pgdata "$PG_DATA" --log "$RUN/pg-server-log.txt" --wait start >/dev/null || die "PostgreSQL did not start (see $RUN/pg-server-log.txt)"
  local database
  for database in "${DATABASES[@]}"; do
    if [ "$(PGPASSWORD="$(cat "$RUN/pg-password.txt")" pg psql -h 127.0.0.1 -p "$PG_PORT" -U "$PG_USER" -d postgres -Atc "select 1 from pg_database where datname = '$database'")" != 1 ]; then
      PGPASSWORD="$(cat "$RUN/pg-password.txt")" pg psql -h 127.0.0.1 -p "$PG_PORT" -U "$PG_USER" -d postgres -qc "create database $database" >/dev/null
    fi
  done
  say "PostgreSQL running on 127.0.0.1:$PG_PORT"
}

stop_postgres() {
  if postgres_running; then pg pg_ctl --pgdata "$PG_DATA" --mode fast --wait stop >/dev/null; say "PostgreSQL stopped"; else say "PostgreSQL is not running"; fi
}

# ----- Redis ------------------------------------------------------------------

setup_redis() {
  if [ -x "$REDIS_BIN/redis-server" ]; then say "Redis already built: $("$REDIS_BIN/redis-server" --version)"; return; fi
  need curl gcc g++ make sha256sum tar
  local archive="$DL/redis-$REDIS_VERSION.tar.gz" build="$ROOT/build"
  mkdir -p "$DL" "$build" "$REDIS_BIN"
  fetch "https://download.redis.io/releases/redis-$REDIS_VERSION.tar.gz" "$archive"
  check_sha256 "$archive" "$REDIS_SHA256"
  rm -rf "$build/redis-$REDIS_VERSION"
  tar -xzf "$archive" -C "$build"
  # The server only: no TLS (loopback) and none of the optional modules, which the
  # top-level Makefile of Redis 8 builds by default and which need more tools.
  make -C "$build/redis-$REDIS_VERSION/src" -j"$(nproc)" BUILD_TLS=no >"$build/redis-build.log" 2>&1 || die "the Redis build failed (see $build/redis-build.log)"
  cp "$build/redis-$REDIS_VERSION/src/redis-server" "$build/redis-$REDIS_VERSION/src/redis-cli" "$REDIS_BIN/"
  say "Redis ready: $("$REDIS_BIN/redis-server" --version)"
}

init_redis() {
  mkdir -p "$RUN/redis" && chmod 700 "$RUN"
  if [ ! -s "$RUN/redis-password.txt" ]; then
    (umask 077 && head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 28 > "$RUN/redis-password.txt")
  fi
  (umask 077 && cat > "$RUN/redis.conf" <<EOF
# SecureC Exam development instance (dev-linux-services.sh). Loopback only.
bind 127.0.0.1
port $REDIS_PORT
protected-mode yes
requirepass $(cat "$RUN/redis-password.txt")
daemonize yes
pidfile $RUN/redis/redis.pid
logfile $RUN/redis/redis.log
dir $RUN/redis
# As the deployment runs it: nothing kept on disk (rate limits and fan-out only).
save ""
appendonly no
maxmemory 256mb
maxmemory-policy allkeys-lru
EOF
  )
}

redis_cli() { REDISCLI_AUTH="$(cat "$RUN/redis-password.txt")" "$REDIS_BIN/redis-cli" -h 127.0.0.1 -p "$REDIS_PORT" "$@"; }
redis_running() { [ "$(redis_cli ping 2>/dev/null)" = PONG ]; }

start_redis() {
  if redis_running; then say "Redis already running on 127.0.0.1:$REDIS_PORT"; return; fi
  "$REDIS_BIN/redis-server" "$RUN/redis.conf" >/dev/null
  local tries=0
  until redis_running; do tries=$((tries + 1)); [ "$tries" -lt 50 ] || die "Redis did not start (see $RUN/redis/redis.log)"; sleep 0.2; done
  say "Redis running on 127.0.0.1:$REDIS_PORT"
}

stop_redis() {
  if redis_running; then redis_cli shutdown nosave >/dev/null 2>&1 || true; say "Redis stopped"; else say "Redis is not running"; fi
}

# Suspend the server: its port stays open and connections are accepted, but nothing is
# answered. This is what a hung or unreachable Redis looks like to the application.
signal_redis() {
  local pid
  pid="$(cat "$RUN/redis/redis.pid" 2>/dev/null)" || die "Redis is not running (no pid file)"
  kill "-$1" "$pid" || die "could not signal Redis (pid $pid)"
}

# ----- actions ----------------------------------------------------------------

print_env() {
  local database="${1:-securec_test}" password redis_password
  password="$(cat "$RUN/pg-password.txt")"
  redis_password="$(cat "$RUN/redis-password.txt")"
  cat <<EOF
export SECUREC_TEST_DATABASE_URL='postgresql+psycopg://$PG_USER:$password@127.0.0.1:$PG_PORT/$database'
export SECUREC_TEST_REDIS_URL='redis://:$redis_password@127.0.0.1:$REDIS_PORT/0'
export SECUREC_TEST_PG_BIN='$PG_BIN'
export SECUREC_TEST_PG_DATA='$PG_DATA'
export SECUREC_TEST_REDIS_STOP='$(readlink -f "$0") stop-redis'
export SECUREC_TEST_REDIS_START='$(readlink -f "$0") start-redis'
export SECUREC_TEST_REDIS_PAUSE='$(readlink -f "$0") pause-redis'
export SECUREC_TEST_REDIS_RESUME='$(readlink -f "$0") resume-redis'
export LD_LIBRARY_PATH='$PG_LIBS'\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}
EOF
}

case "${1:-}" in
  setup)
    [ "$(uname -s)" = Linux ] || die "this script is for Linux"
    [ "$(id -u)" -ne 0 ] || die "do not run this as root: it is meant to change nothing outside $ROOT"
    mkdir -p "$DL" "$TOOLS" "$RUN"
    setup_postgres; init_postgres; setup_redis; init_redis
    say "done. Next: $0 start" ;;
  start) start_postgres; start_redis ;;
  stop) stop_redis; stop_postgres ;;
  start-redis) start_redis ;;
  stop-redis) stop_redis ;;
  pause-redis) signal_redis STOP; say "Redis suspended" ;;
  resume-redis) signal_redis CONT; say "Redis continued" ;;
  status)
    if postgres_running; then say "PostgreSQL: running on 127.0.0.1:$PG_PORT ($(pg postgres --version))"; else say "PostgreSQL: stopped"; fi
    if redis_running; then say "Redis: running on 127.0.0.1:$REDIS_PORT ($(redis_cli info server | awk -F: '/^redis_version/ { print $2 }' | tr -d '\r'))"; else say "Redis: stopped"; fi ;;
  env) print_env "${2:-securec_test}" ;;
  *) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
