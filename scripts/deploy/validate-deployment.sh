#!/usr/bin/env bash
#
# Validation run for the SecureC Exam server stack on an approved Linux
# container host. Every step records its commands, their output and their exit
# status in a time-stamped evidence file under docs/evidence/deployment/.
#
#   scripts/deploy/validate-deployment.sh                       # non-destructive steps only
#   scripts/deploy/validate-deployment.sh --allow-destructive   # the complete run
#   scripts/deploy/validate-deployment.sh --help
#
# STATUS: this script has not been run against a container runtime. It was
# written on a Windows machine that has no Docker, no WSL and no Linux host.
# Only its control flow (options, refusals, step selection, evidence writing)
# was exercised there, with a stand-in for the "docker" command; that proves
# nothing about the deployment. Treat the first real run as a test of this
# script as well as of the deployment files, and read docs/DEPLOYMENT_VALIDATION.md
# first.
#
# What it never does
#   - It never uses the production project name. Everything it creates belongs
#     to the Compose project "securec-validate" (containers, networks, volumes).
#   - It refuses to run on a host that has containers of the production
#     project (securec-exam) or of the worker project (securec-exam-worker).
#   - It never starts the execution worker. The worker is gated on validating
#     the isolate sandbox on its own virtual machine (docs/DEPLOYMENT.md,
#     section 9). This script only asks Compose to parse the worker file.
#   - Without --allow-destructive it never stops, kills, removes or restores
#     anything: it runs the steps that only read or add, and leaves the stack up.
#   - It never prints a secret: the resolved Compose configuration is not
#     written anywhere, and generated secrets are masked in the evidence file.
#
# What it changes on the host, all of it removed by the "teardown" step
#   - containers, networks and volumes of the project securec-validate;
#   - the images securec/backend:0.1.0 and securec/admin-web:0.1.0 (built
#     from this checkout; teardown leaves images in place);
#   - .env.securec-validate in the repository root (generated secrets, mode 600);
#   - four certificate files and validation-ca.pem in infrastructure/nginx/certs/,
#     issued by a throw-away authority, but only when that folder had none.
#
# Exit status: 0 no check failed, 1 at least one check failed, 2 usage error
# or a refusal before anything was done.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PROJECT="securec-validate"
PRODUCTION_PROJECT="securec-exam"
COMPOSE_FILE="infrastructure/deployment/docker-compose.prod.yml"
WORKER_COMPOSE="infrastructure/deployment/docker-compose.worker.yml"
DEV_COMPOSE="docker-compose.yml"
PUBLIC_HOST="exam.validation.test"
INTERNAL_HOST="exam-internal.validation.test"
INTERNAL_BIND="127.0.0.1"
EXTERNAL_IP=""
CA_FILE=""
ALLOW_DESTRUCTIVE=0
BUILD_WORKER_IMAGE=0
ONLY=""
HOST_OPTIONS_GIVEN=0

ALL_STEPS="config nginx build start migrate health routing websocket tls isolation prodconfig exam persistence restart scale backup second teardown"

usage() {
  cat <<'USAGE'
Usage: scripts/deploy/validate-deployment.sh [options]

  --allow-destructive     also run the steps that stop, kill, restore or remove
                          things inside the validation project: persistence,
                          restart, scale, backup and teardown
  --only LIST             run only these steps (comma-separated), in this order:
                          config nginx build start migrate health routing
                          websocket tls isolation prodconfig exam persistence
                          restart scale backup second teardown
  --project NAME          Compose project name; must begin with "securec-validate"
  --public-host NAME      host name of the public listener (default exam.validation.test)
  --internal-host NAME    host name of the worker listener (default exam-internal.validation.test)
  --internal-bind ADDR    host address the worker listener (8443) is bound to (default 127.0.0.1)
  --external-ip ADDR      this host's address as other machines see it
                          (default: the source address of the default route)
  --ca-file FILE          certificate authority to verify supplied certificates with
                          (default: the system trust store)
  --build-worker-image    also BUILD the worker image, to test its Dockerfile.
                          It is never started.
  --help                  this text

Steps that need the stack report "Not run" when it is not up.
The run is recorded in docs/evidence/deployment/validation-<UTC time>.txt
USAGE
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --allow-destructive) ALLOW_DESTRUCTIVE=1 ;;
    --build-worker-image) BUILD_WORKER_IMAGE=1 ;;
    --only) ONLY="${2:?--only needs a list}"; shift ;;
    --project) PROJECT="${2:?--project needs a name}"; shift ;;
    --public-host) PUBLIC_HOST="${2:?--public-host needs a name}"; HOST_OPTIONS_GIVEN=1; shift ;;
    --internal-host) INTERNAL_HOST="${2:?--internal-host needs a name}"; HOST_OPTIONS_GIVEN=1; shift ;;
    --internal-bind) INTERNAL_BIND="${2:?--internal-bind needs an address}"; HOST_OPTIONS_GIVEN=1; shift ;;
    --external-ip) EXTERNAL_IP="${2:?--external-ip needs an address}"; shift ;;
    --ca-file) CA_FILE="${2:?--ca-file needs a file}"; shift ;;
    --help|-h) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

# ----- refusals that need nothing but the options ----------------------------

if ! printf '%s' "${PROJECT}" | grep -Eq '^securec-validate[a-z0-9_-]*$'; then
  echo "refusing: the project name must begin with securec-validate (got '${PROJECT}')." >&2
  echo "This script must never act on the production project." >&2
  exit 2
fi
STEPS="${ALL_STEPS}"
if [ -n "${ONLY}" ]; then
  STEPS="$(printf '%s' "${ONLY}" | tr ',' ' ')"
  for step in ${STEPS}; do
    case " ${ALL_STEPS} " in
      *" ${step} "*) ;;
      *) echo "unknown step: ${step}" >&2; exit 2 ;;
    esac
  done
fi

SIMULATION="${SECUREC_VALIDATE_SIMULATION:-0}"
if [ "${SIMULATION}" = "1" ] && [ -z "${SECUREC_EVIDENCE_DIR:-}" ]; then
  echo "refusing: a simulation must write to its own directory; set SECUREC_EVIDENCE_DIR." >&2
  exit 2
fi
if [ "${SIMULATION}" != "1" ] && [ "$(uname -s)" != "Linux" ]; then
  echo "refusing: this script validates a Linux container host; this is $(uname -s)." >&2
  exit 2
fi

cd "${ROOT}" || exit 2

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
EVIDENCE_DIR="${SECUREC_EVIDENCE_DIR:-${ROOT}/docs/evidence/deployment}"
ENV_FILE="${ROOT}/.env.${PROJECT}"
CERT_DIR="${ROOT}/infrastructure/nginx/certs"
CERT_MARKER="${CERT_DIR}/.generated-by-validate-deployment"
CERT_KIND="none"
# Sign-in details of the synthetic examination (step "exam"). Secret; ignored by Git and by image builds.
EXAM_STATE="${ROOT}/.env.${PROJECT}.exam.json"
mkdir -p "${EVIDENCE_DIR}" || exit 2
if [ "${SIMULATION}" = "1" ]; then
  EVIDENCE="${EVIDENCE_DIR}/SIMULATION-validation-${STAMP}.txt"
else
  EVIDENCE="${EVIDENCE_DIR}/validation-${STAMP}.txt"
fi
WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/securec-validate.XXXXXX")" || exit 2
BACKUP_DIR="${WORK_DIR}/backups"

declare -a SECRETS=()
declare -a CA_ARGS=()
declare -A RAN=() PASSES=() FAILS=() UNABLES=() NOTRUN=()
CURRENT="preflight"
LAST_OUTPUT=""
WORKER_TOKEN=""

# ----- recording ---------------------------------------------------------------

# Masks generated secrets and one-time passwords in everything that is recorded.
redact() {
  local -a expressions=(-e 's/^(One-time password: ).*/\1[redacted]/')
  local secret
  for secret in ${SECRETS[@]+"${SECRETS[@]}"}; do
    [ -n "${secret}" ] && expressions+=(-e "s/${secret}/[redacted]/g")
  done
  sed -E "${expressions[@]}"
}

say() {
  printf '%s\n' "$*" | redact | tee -a "${EVIDENCE}"
}

# record "<what>" command...
# Writes the command, everything it prints and its exit status to the evidence
# file. Standard input is /dev/null so that "docker compose exec" cannot wait.
record() {
  local what="$1" status
  shift
  { printf '\n$'; printf ' %q' "$@"; printf '\n'; } | redact >> "${EVIDENCE}"
  LAST_OUTPUT="$("$@" 2>&1 < /dev/null)"
  status=$?
  printf '%s\n' "${LAST_OUTPUT}" | redact >> "${EVIDENCE}"
  printf '[exit status %s] %s\n' "${status}" "${what}" | redact >> "${EVIDENCE}"
  return "${status}"
}

begin() {
  CURRENT="$1"
  RAN[$1]=1
  PASSES[$1]=0
  FAILS[$1]=0
  UNABLES[$1]=0
  say ""
  say "=== ${1}: ${2}"
}
pass() { PASSES[${CURRENT}]=$(( ${PASSES[${CURRENT}]:-0} + 1 )); say "  PASS              $*"; }
fail() { FAILS[${CURRENT}]=$(( ${FAILS[${CURRENT}]:-0} + 1 )); say "  FAIL              $*"; }
unable() { UNABLES[${CURRENT}]=$(( ${UNABLES[${CURRENT}]:-0} + 1 )); say "  UNABLE_TO_VERIFY  $*"; }
note() { say "  note              $*"; }
not_run() {
  NOTRUN[${CURRENT}]="$*"
  say "  NOT RUN           $*"
}

expect_ok() {
  local what="$1"
  shift
  if record "${what}" "$@"; then pass "${what}"; else fail "${what} (exit status $?)"; fi
}
expect_fail() {
  local what="$1"
  shift
  if record "${what}" "$@"; then fail "${what}: the command succeeded"; else pass "${what} (exit status $?)"; fi
}
# expect_output "<what>" "<extended regular expression>" command...
expect_output() {
  local what="$1" pattern="$2" status
  shift 2
  record "${what}" "$@"
  status=$?
  if printf '%s' "${LAST_OUTPUT}" | grep -Eq -- "${pattern}"; then
    pass "${what}"
  else
    fail "${what} (exit status ${status}; no output matching: ${pattern})"
  fi
}
# expect_http "<what>" <status> <pcurl|icurl|curl> <url and curl options...>
expect_http() {
  local what="$1" expected="$2"
  shift 2
  record "${what}" "$@" --output /dev/null --write-out '%{http_code}'
  if [ "${LAST_OUTPUT}" = "${expected}" ]; then
    pass "${what} (HTTP ${expected})"
  else
    fail "${what}: expected HTTP ${expected}, got '${LAST_OUTPUT}'"
  fi
}

# ----- helpers -----------------------------------------------------------------

compose() {
  docker compose -p "${PROJECT}" --env-file "${ENV_FILE}" -f "${ROOT}/${COMPOSE_FILE}" "$@"
}

# curl to the public listener and to the worker listener. The names resolve to
# this host without DNS, and certificates are verified (no --insecure anywhere).
pcurl() {
  curl --silent --show-error --max-time 20 ${CA_ARGS[@]+"${CA_ARGS[@]}"} \
    --resolve "${PUBLIC_HOST}:443:127.0.0.1" --resolve "${PUBLIC_HOST}:80:127.0.0.1" "$@"
}
icurl() {
  curl --silent --show-error --max-time 20 ${CA_ARGS[@]+"${CA_ARGS[@]}"} \
    --resolve "${INTERNAL_HOST}:8443:${INTERNAL_BIND}" "$@"
}

env_value() {
  sed -n "s/^$1=//p" "${ENV_FILE}" | head -n 1
}

container_id() {
  compose ps --all --quiet "$1" 2> /dev/null | head -n 1
}

# "healthy running", "starting running", "no-healthcheck running", "missing", ...
state_of() {
  local id
  id="$(container_id "$1")"
  if [ -z "${id}" ]; then
    echo "missing"
    return
  fi
  docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}no-healthcheck{{end}} {{.State.Status}}' "${id}" 2> /dev/null || echo "unknown"
}

wait_healthy() {
  local service="$1" limit="$2" waited=0
  while [ "$(state_of "${service}")" != "healthy running" ]; do
    [ "${waited}" -ge "${limit}" ] && return 1
    sleep 3
    waited=$((waited + 3))
  done
  return 0
}

# wait_http <status> <seconds> <pcurl|icurl> <url...>
wait_http() {
  local expected="$1" limit="$2" waited=0 code
  shift 2
  while :; do
    code="$("$@" --output /dev/null --write-out '%{http_code}' 2> /dev/null < /dev/null)"
    [ "${code}" = "${expected}" ] && return 0
    [ "${waited}" -ge "${limit}" ] && return 1
    sleep 2
    waited=$((waited + 2))
  done
}

stack_is_up() {
  [ -f "${ENV_FILE}" ] && [ "$(state_of api | cut -d' ' -f2)" = "running" ]
}

need_stack() {
  if stack_is_up; then
    # Every step that talks to the stack needs to know which authority signed its certificates.
    # Only the 'start' step used to find that out, so a run of single steps ('--only health')
    # failed at the first request with a certificate error that had nothing to do with the stack.
    ensure_certificates || return 1
    return 0
  fi
  not_run "the stack is not running (run the 'start' step first)"
  return 1
}

# require_destructive <step> "<title>" "<what the step would do>"
# Opens the step, then refuses it unless --allow-destructive was given.
require_destructive() {
  begin "$1" "$2"
  if [ "${ALLOW_DESTRUCTIVE}" = "1" ]; then
    return 0
  fi
  not_run "$3 Give --allow-destructive to run this step."
  return 1
}

db_value() {
  compose exec -T db psql --username securec --dbname "$1" --no-psqlrc --quiet --tuples-only --no-align \
    --set ON_ERROR_STOP=1 --command "$2" < /dev/null | tr -d '[:space:]'
}

port_open() {
  timeout 4 bash -c "exec 3<>/dev/tcp/$1/$2" 2> /dev/null
}

# Sends SIGKILL to the first process of a service's container FROM THE HOST,
# which is what a crash looks like to Docker. ("docker kill" would not do: Docker
# treats it as a deliberate stop and does not apply the restart policy.)
# Returns 0 killed, 1 no permission, 2 no such process.
kill_main_process() {
  local id pid
  id="$(container_id "$1")"
  pid="$(docker inspect --format '{{.State.Pid}}' "${id}" 2> /dev/null)"
  if [ -z "${pid}" ] || [ "${pid}" = "0" ]; then
    return 2
  fi
  if kill -KILL "${pid}" 2> /dev/null; then
    return 0
  fi
  if command -v sudo > /dev/null 2>&1 && sudo -n kill -KILL "${pid}" 2> /dev/null; then
    return 0
  fi
  return 1
}

restart_count() {
  docker inspect --format '{{.RestartCount}}' "$(container_id "$1")" 2> /dev/null || echo 0
}

# crash <service> <signal used when the host kill is not permitted>
# Remembers the restart count in COUNT_BEFORE for expect_recovery.
COUNT_BEFORE=0
crash() {
  local service="$1" fallback_signal="$2"
  COUNT_BEFORE="$(restart_count "${service}")"
  kill_main_process "${service}"
  case $? in
    0) note "${service}: first process killed with SIGKILL from the host" ;;
    1)
      note "${service}: no permission to kill from the host; asking the process to exit instead (a clean exit, not a crash)"
      record "ask ${service} to exit" compose exec -T "${service}" sh -c "kill -${fallback_signal} 1"
      ;;
    *)
      fail "${service}: no running process to kill"
      return 1
      ;;
  esac
}

# expect_recovery <service>: the restart policy must bring it back, healthy.
expect_recovery() {
  local service="$1" before="${COUNT_BEFORE}" waited=0
  while [ "$(restart_count "${service}")" = "${before}" ] && [ "${waited}" -lt 60 ]; do
    sleep 2
    waited=$((waited + 2))
  done
  if [ "$(restart_count "${service}")" = "${before}" ]; then
    fail "${service} was not restarted by its restart policy within 60 s"
    return 1
  fi
  if wait_healthy "${service}" 180; then
    pass "${service} was restarted by its restart policy and is healthy again (restart count ${before} -> $(restart_count "${service}"))"
  else
    fail "${service} was restarted but did not become healthy within 180 s: $(state_of "${service}")"
    return 1
  fi
}

# ----- environment file and certificates ---------------------------------------

ensure_env() {
  if [ -f "${ENV_FILE}" ]; then
    if [ "${HOST_OPTIONS_GIVEN}" = "1" ]; then
      echo "refusing: ${ENV_FILE} exists from an earlier run, so host options cannot change now." >&2
      echo "Run the teardown step first (--allow-destructive --only teardown)." >&2
      exit 2
    fi
    PUBLIC_HOST="$(env_value SECUREC_PUBLIC_HOST)"
    INTERNAL_BIND="$(env_value SECUREC_INTERNAL_BIND)"
    INTERNAL_HOST="$(env_value VALIDATION_INTERNAL_HOST)"
  else
    (
      umask 077
      {
        echo "# Generated by scripts/deploy/validate-deployment.sh for the throw-away"
        echo "# Compose project ${PROJECT}. NOT a production file. The teardown step removes it."
        echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)"
        echo "SECUREC_SECRET_KEY=$(openssl rand -hex 32)"
        echo "SECUREC_WORKER_TOKEN=$(openssl rand -hex 32)"
        echo "SECUREC_INSTITUTION_NAME=Deployment Validation"
        echo "SECUREC_PUBLIC_HOST=${PUBLIC_HOST}"
        echo "SECUREC_ALLOWED_EMAIL_DOMAINS="
        echo "SECUREC_INTERNAL_BIND=${INTERNAL_BIND}"
        echo "VALIDATION_INTERNAL_HOST=${INTERNAL_HOST}"
      } > "${ENV_FILE}"
    ) || { echo "could not write ${ENV_FILE}" >&2; exit 2; }
  fi
  SECRETS=("$(env_value POSTGRES_PASSWORD)" "$(env_value SECUREC_SECRET_KEY)" "$(env_value SECUREC_WORKER_TOKEN)")
  WORKER_TOKEN="$(env_value SECUREC_WORKER_TOKEN)"
  if [ "${#WORKER_TOKEN}" -lt 32 ]; then
    echo "refusing: ${ENV_FILE} has no usable secrets (was openssl available when it was written?)." >&2
    exit 2
  fi
}

generate_certificates() {
  local work="${WORK_DIR}/certs" host prefix
  mkdir -p "${work}"
  cat > "${work}/ca.cnf" <<'CONFIG'
[req]
distinguished_name = dn
x509_extensions = v3_ca
prompt = no
[dn]
CN = SecureC deployment validation authority (throw-away)
[v3_ca]
basicConstraints = critical,CA:TRUE
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
CONFIG
  record "create a throw-away certificate authority" \
    openssl req -x509 -new -newkey rsa:2048 -nodes -days 30 -sha256 -config "${work}/ca.cnf" \
    -keyout "${work}/ca.key" -out "${work}/ca.pem" || return 1
  for prefix in "" "internal-"; do
    host="${PUBLIC_HOST}"
    [ -n "${prefix}" ] && host="${INTERNAL_HOST}"
    printf '[req]\ndistinguished_name = dn\nprompt = no\n[dn]\nCN = %s\n' "${host}" > "${work}/${prefix}leaf.cnf"
    printf 'basicConstraints = critical,CA:FALSE\nkeyUsage = critical,digitalSignature,keyEncipherment\nextendedKeyUsage = serverAuth\nsubjectAltName = DNS:%s\n' \
      "${host}" > "${work}/${prefix}leaf.ext"
    record "create a key and a signing request for ${host}" \
      openssl req -new -newkey rsa:2048 -nodes -config "${work}/${prefix}leaf.cnf" \
      -keyout "${work}/${prefix}privkey.pem" -out "${work}/${prefix}leaf.csr" || return 1
    record "issue a 30-day certificate for ${host}" \
      openssl x509 -req -in "${work}/${prefix}leaf.csr" -CA "${work}/ca.pem" -CAkey "${work}/ca.key" \
      -CAcreateserial -days 30 -sha256 -extfile "${work}/${prefix}leaf.ext" -out "${work}/${prefix}fullchain.pem" || return 1
  done
  (
    umask 077
    cp "${work}/fullchain.pem" "${work}/privkey.pem" "${work}/internal-fullchain.pem" "${work}/internal-privkey.pem" "${CERT_DIR}/" \
      && cp "${work}/ca.pem" "${CERT_DIR}/validation-ca.pem" \
      && echo "Created by scripts/deploy/validate-deployment.sh; the teardown step removes these files." > "${CERT_MARKER}"
  ) || return 1
  # nginx's worker processes do not read the keys (the master, root, does), but
  # the certificates must be readable for the curl commands of this script.
  chmod 644 "${CERT_DIR}/fullchain.pem" "${CERT_DIR}/internal-fullchain.pem" "${CERT_DIR}/validation-ca.pem"
  rm -f "${work}/ca.key"
}

# Decides which certificates the run uses. Never overwrites a file it did not create.
ensure_certificates() {
  local present=0 name
  for name in fullchain.pem privkey.pem internal-fullchain.pem internal-privkey.pem; do
    [ -f "${CERT_DIR}/${name}" ] && present=$((present + 1))
  done
  if [ "${present}" -eq 0 ]; then
    generate_certificates || { fail "could not generate validation certificates"; return 1; }
    present=4
  fi
  if [ "${present}" -ne 4 ]; then
    fail "infrastructure/nginx/certs holds ${present} of the 4 certificate files; supply all four or none"
    return 1
  fi
  if [ -f "${CERT_MARKER}" ]; then
    CERT_KIND="generated by this script (throw-away authority; says nothing about the real certificate)"
    CA_ARGS=(--cacert "${CERT_DIR}/validation-ca.pem")
  else
    CERT_KIND="supplied by the operator"
    CA_ARGS=()
    [ -n "${CA_FILE}" ] && CA_ARGS=(--cacert "${CA_FILE}")
  fi
  note "certificates: ${CERT_KIND}"
}

# ----- preflight (always runs) ---------------------------------------------------

preflight() {
  local tool missing="" containers name
  {
    if [ "${SIMULATION}" = "1" ]; then
      echo "SIMULATION. The docker command was a stand-in. This file is NOT evidence of a deployment."
    fi
    echo "SecureC Exam deployment validation"
    echo "started (UTC): ${STAMP}"
    echo "project: ${PROJECT}    steps: ${STEPS}    destructive steps allowed: ${ALLOW_DESTRUCTIVE}"
  } > "${EVIDENCE}"
  begin preflight "host, tools and refusals"
  for tool in docker curl openssl sed awk grep sha256sum timeout; do
    command -v "${tool}" > /dev/null 2>&1 || missing="${missing} ${tool}"
  done
  if [ -n "${missing}" ]; then
    say "refusing: required programs are missing:${missing}"
    exit 2
  fi
  record "operating system" uname -a
  record "distribution" sh -c 'cat /etc/os-release 2>/dev/null | head -n 4'
  record "processors" sh -c 'nproc 2>/dev/null || echo unknown'
  record "memory" sh -c 'free -m 2>/dev/null || echo unknown'
  record "disk space for Docker" sh -c 'df -h /var/lib/docker 2>/dev/null || df -h .'
  record "source revision" sh -c 'git rev-parse HEAD 2>/dev/null; echo "files changed since that revision: $(git status --porcelain 2>/dev/null | wc -l)"'
  if ! record "Docker Engine" docker version --format 'client {{.Client.Version}} server {{.Server.Version}}'; then
    say "refusing: the Docker daemon cannot be reached by this user."
    exit 2
  fi
  note "Docker: ${LAST_OUTPUT}"
  if ! record "Docker Compose" docker compose version --short; then
    say "refusing: 'docker compose' (Compose v2) is not available."
    exit 2
  fi
  note "Compose: ${LAST_OUTPUT}"
  case "${LAST_OUTPUT#v}" in
    1.*|2.[0-9].*|2.1[0-9].*)
      say "refusing: Compose ${LAST_OUTPUT} is older than 2.20; the files use features it lacks."
      exit 2
      ;;
  esac
  record "cgroup version" sh -c 'stat -fc %T /sys/fs/cgroup 2>/dev/null || echo unknown'
  # A host that runs the real thing is not a place to validate on: this run
  # rebuilds the image tags the production stack uses and binds ports 80 and 443.
  for name in "${PRODUCTION_PROJECT}" "${PRODUCTION_PROJECT}-worker"; do
    containers="$(docker ps --all --quiet --filter "label=com.docker.compose.project=${name}" 2> /dev/null)"
    if [ -n "${containers}" ]; then
      say "refusing: this host has containers of the Compose project '${name}'."
      say "Run the validation on a scratch host, never beside production or on a worker host."
      exit 2
    fi
  done
  record "production projects on this host (expected: none)" \
    docker ps --all --filter "label=com.docker.compose.project=securec-exam" --format '{{.Names}}'
  ensure_env
  if [ -z "${EXTERNAL_IP}" ]; then
    EXTERNAL_IP="$(ip -4 route get 1.1.1.1 2> /dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1)"
  fi
  note "public name ${PUBLIC_HOST}; worker listener name ${INTERNAL_HOST} bound to ${INTERNAL_BIND}; external address ${EXTERNAL_IP:-not determined}"
  pass "host accepted for a validation run"
}

# ----- 1. Compose configuration ---------------------------------------------------

step_config() {
  begin config "Validate Compose configuration"
  local worker_env="${WORK_DIR}/worker.env" empty_env="${WORK_DIR}/empty.env"
  # "config --quiet" resolves variables, merges anchors and validates against
  # the Compose schema without printing the result (which contains secrets).
  expect_ok "server stack: Compose accepts the file" compose config --quiet
  expect_output "server stack: the services are the expected seven" \
    '^admin-web api db internal proxy redis scheduler$' \
    sh -c "docker compose -p '${PROJECT}' --env-file '${ENV_FILE}' -f '${COMPOSE_FILE}' config --services | sort | tr '\n' ' ' | sed 's/ \$//'"
  expect_ok "server stack with the monitoring profile: Compose accepts the file" \
    docker compose -p "${PROJECT}" --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" --profile monitoring config --quiet
  : > "${empty_env}"
  expect_fail "server stack: Compose refuses an environment without the required secrets" \
    docker compose -p "${PROJECT}" --env-file "${empty_env}" -f "${COMPOSE_FILE}" config --quiet
  printf 'SECUREC_INTERNAL_API_URL=https://%s:8443\nSECUREC_WORKER_TOKEN=%s\nSECUREC_WORKER_ID=validation-parse-only\n' \
    "${INTERNAL_HOST}" "${WORKER_TOKEN}" > "${worker_env}"
  # Parsing only. Nothing in this script starts a service of the worker file.
  expect_ok "worker stack: Compose accepts the file (parsed only, never started)" \
    docker compose -p "${PROJECT}-worker" --env-file "${worker_env}" -f "${WORKER_COMPOSE}" config --quiet
  expect_ok "development stack: Compose accepts the file (parsed only)" \
    docker compose -p "${PROJECT}-dev" --env-file "${ENV_FILE}" -f "${DEV_COMPOSE}" config --quiet
}

# ----- nginx -t (extra; starts no service of the stack) ----------------------------

step_nginx() {
  begin nginx "nginx accepts its configuration files (nginx -t in a throw-away container)"
  local image
  ensure_certificates || return 0
  image="$(sed -n 's/^ *image: *\(nginx:[^ ]*\).*/\1/p' "${COMPOSE_FILE}" | head -n 1)"
  note "image: ${image}"
  # The --add-host entries let the names resolve if nginx looks them up while
  # testing; nothing is contacted and no port is published.
  expect_output "proxy: nginx -t accepts nginx.conf" 'test is successful' \
    docker run --rm --name "${PROJECT}-nginx-test" --network none \
    --add-host api:127.0.0.1 --add-host internal:127.0.0.1 --add-host admin-web:127.0.0.1 \
    --volume "${ROOT}/infrastructure/nginx/nginx.conf:/etc/nginx/nginx.conf:ro" \
    --volume "${CERT_DIR}:/etc/nginx/certs:ro" \
    "${image}" nginx -t
  expect_output "portal: nginx -t accepts admin-static.conf" 'test is successful' \
    docker run --rm --name "${PROJECT}-nginx-test" --network none \
    --volume "${ROOT}/infrastructure/nginx/admin-static.conf:/etc/nginx/conf.d/default.conf:ro" \
    "${image}" nginx -t
  expect_output "development proxy: nginx -t accepts admin-dev.conf" 'test is successful' \
    docker run --rm --name "${PROJECT}-nginx-test" --network none --add-host backend:127.0.0.1 \
    --volume "${ROOT}/infrastructure/nginx/admin-dev.conf:/etc/nginx/conf.d/default.conf:ro" \
    "${image}" nginx -t
}

# ----- 2. images -------------------------------------------------------------------

step_build() {
  begin build "Build the images"
  local log="${EVIDENCE%.txt}-build.txt" started
  started="$(date +%s)"
  note "the complete build output goes to ${log#"${ROOT}/"}"
  if BUILDKIT_PROGRESS=plain compose build > "${log}" 2>&1 < /dev/null; then
    pass "docker compose build (backend and portal images) in $(( $(date +%s) - started )) s"
  else
    fail "docker compose build failed; last lines follow"
    tail -n 40 "${log}" | redact | tee -a "${EVIDENCE}"
    return 0
  fi
  expect_output "the backend image runs as a non-root user" '^securec$' \
    docker image inspect --format '{{.Config.User}}' securec/backend:0.1.0
  expect_output "the backend image carries its health check" 'api/v1/health' \
    docker image inspect --format '{{json .Config.Healthcheck}}' securec/backend:0.1.0
  expect_ok "the backend image can import the application and list its commands" \
    docker run --rm --name "${PROJECT}-import-test" --network none securec/backend:0.1.0 python -m app.cli --help
  expect_output "the portal image contains the built portal" 'index.html' \
    docker run --rm --name "${PROJECT}-portal-test" --network none securec/admin-web:0.1.0 ls /usr/share/nginx/html
  record "image sizes" docker image ls --format '{{.Repository}}:{{.Tag}} {{.Size}}' securec/backend securec/admin-web
  if [ "${BUILD_WORKER_IMAGE}" = "1" ]; then
    # Built under another tag and never started: this tests the Dockerfile only.
    if BUILDKIT_PROGRESS=plain docker build --file infrastructure/docker/worker.Dockerfile \
      --tag "${PROJECT}/worker:build-only" . >> "${log}" 2>&1 < /dev/null; then
      pass "the worker image builds (isolate compiles at the pinned commit). It was NOT started."
    else
      fail "the worker image does not build; see ${log#"${ROOT}/"}"
    fi
  else
    note "the worker image was not built (--build-worker-image builds it without starting it)"
  fi
}

# ----- 3. start ----------------------------------------------------------------------

step_start() {
  begin start "Start the required services"
  local service port
  ensure_certificates || return 0
  if ! stack_is_up; then
    for port in 80 443; do
      if port_open 127.0.0.1 "${port}"; then
        fail "port ${port} is already in use on this host; the proxy could not bind it"
        return 0
      fi
    done
  fi
  if ! record "docker compose up -d" compose up -d; then
    fail "docker compose up -d failed"
    record "container states" compose ps --all
    return 0
  fi
  pass "docker compose up -d"
  for service in db redis api scheduler internal admin-web proxy; do
    if wait_healthy "${service}" 240; then
      pass "${service} is running and healthy"
    else
      fail "${service} is not healthy after 240 s: $(state_of "${service}")"
      record "last log lines of ${service}" compose logs --no-color --tail 40 "${service}"
    fi
  done
  record "container states" compose ps --all
  expect_output "the proxy accepts its configuration inside the stack" 'test is successful' compose exec -T proxy nginx -t
  expect_output "exactly the seven services run; none of them is a worker" \
    '^admin-web api db internal proxy redis scheduler$' \
    sh -c "docker compose -p '${PROJECT}' --env-file '${ENV_FILE}' -f '${COMPOSE_FILE}' ps --services --status running | sort | tr '\n' ' ' | sed 's/ \$//'"
}

# ----- 4. migrations ---------------------------------------------------------------------

step_migrate() {
  begin migrate "Apply database migrations"
  need_stack || return 0
  local revision triggers
  expect_output "python -m app.cli migrate" 'Database is at the latest revision' compose exec -T api python -m app.cli migrate
  expect_output "a second run changes nothing and succeeds" 'Database is at the latest revision' compose exec -T api python -m app.cli migrate
  revision="$(db_value securec "SELECT version_num FROM alembic_version")"
  if [ -n "${revision}" ]; then pass "schema revision recorded: ${revision}"; else fail "alembic_version is empty"; fi
  triggers="$(db_value securec "SELECT string_agg(tgname, ',' ORDER BY tgname) FROM pg_trigger WHERE NOT tgisinternal")"
  if [ "${triggers}" = "audit_logs_append_only,incident_reviews_no_update,security_events_no_update" ]; then
    pass "the three append-only triggers exist: ${triggers}"
  else
    fail "append-only triggers: expected audit_logs_append_only, incident_reviews_no_update, security_events_no_update; found '${triggers}'"
  fi
  expect_output "the roles table was filled" '^[1-9][0-9]*$' \
    compose exec -T db psql --username securec --dbname securec --tuples-only --no-align --command "SELECT count(*) FROM roles"
}

# ----- 5. health checks --------------------------------------------------------------------

step_health() {
  begin health "Verify all health checks"
  need_stack || return 0
  local service
  for service in db redis api scheduler internal admin-web proxy; do
    if [ "$(state_of "${service}")" = "healthy running" ]; then
      pass "container health check of ${service}: healthy"
    else
      fail "container health check of ${service}: $(state_of "${service}")"
    fi
  done
  expect_output "liveness through the proxy" '"status" *: *"ok"' pcurl "https://${PUBLIC_HOST}/api/v1/health"
  expect_http "readiness through the proxy" 200 pcurl "https://${PUBLIC_HOST}/api/v1/health/ready"
  expect_output "readiness reports the database" '"database" *: *"ok"' pcurl "https://${PUBLIC_HOST}/api/v1/health/ready"
  expect_output "readiness reports Redis" '"redis" *: *"ok"' pcurl "https://${PUBLIC_HOST}/api/v1/health/ready"
  # This script starts no worker. One validated on its own machine (validate-worker.sh) may have
  # been connected since; readiness then says so, and that is not a failure of the stack.
  expect_output "readiness reports the execution workers truthfully (none connected, or the connected ones)" \
    '"execution_workers" *: *"(none-connected|ok)"' pcurl "https://${PUBLIC_HOST}/api/v1/health/ready"
  expect_output "worker listener: liveness of the internal API" '"status" *: *"ok"' \
    icurl "https://${INTERNAL_HOST}:8443/internal/health"
  expect_output "the configuration check accepts the running configuration" 'acceptable for production' \
    compose exec -T api python -m app.cli check-config
}

# ----- 6. reverse proxy routing ---------------------------------------------------------------

step_routing() {
  begin routing "Verify reverse proxy routing"
  need_stack || return 0
  local base="https://${PUBLIC_HOST}" private="https://${INTERNAL_HOST}:8443"
  expect_output "/ is the portal" '<div id="root"|<!doctype html' pcurl "${base}/"
  expect_output "a portal route without a file falls back to the portal page" '<div id="root"|<!doctype html' pcurl "${base}/examinations/does-not-exist"
  expect_http "a missing asset is 404, not the portal page" 404 pcurl "${base}/assets/does-not-exist.js"
  record "response headers of /api/v1/health" pcurl --dump-header - --output /dev/null "${base}/api/v1/health"
  if printf '%s\n' "${LAST_OUTPUT}" | grep -qi '^x-request-id:'; then
    pass "/api/ reaches the API (its request identifier comes back)"
  else
    fail "/api/ did not reach the API: no X-Request-ID in the response"
  fi
  expect_http "/api/v1/auth/ reaches the API" 200 pcurl "${base}/api/v1/auth/config"
  expect_http "an unknown API path is the API's 404" 404 pcurl "${base}/api/v1/does-not-exist"
  expect_http "the worker API is not served by the public listener (GET)" 404 pcurl "${base}/internal/v1/worker/claim"
  expect_http "the worker API is not served by the public listener (POST with the worker token)" 404 \
    pcurl --request POST --header "Authorization: Bearer ${WORKER_TOKEN}" --header 'Content-Type: application/json' \
    --data '{"worker_id":"validation-probe","wait_seconds":0}' "${base}/internal/v1/worker/claim"
  expect_http "/internal/health is not served by the public listener" 404 pcurl "${base}/internal/health"
  # Sign-in redirects carry one-time codes in the query string, so no log may hold one.
  local canary="querycanary${STAMP,,}" service leaked=""
  record "a request with a marked query string" pcurl --output /dev/null --write-out '%{http_code}' \
    "${base}/api/v1/auth/config?code=${canary}&state=${canary}"
  sleep 2
  for service in proxy api internal scheduler admin-web; do
    if docker logs "$(container_id "${service}")" 2>&1 | grep -q "${canary}"; then leaked="${leaked} ${service}"; fi
  done
  if [ "${LAST_OUTPUT}" != "200" ]; then
    fail "the request with a query string was answered ${LAST_OUTPUT}, not 200"
  elif [ -z "${leaked}" ]; then
    pass "a query string sent through the proxy appears in no container's log"
  else
    fail "the query string of a request was written to the log of:${leaked}"
  fi
  expect_http "the interactive API documentation is off" 404 pcurl "${base}/api/v1/docs"
  expect_http "the OpenAPI document is off" 404 pcurl "${base}/api/v1/openapi.json"
  # The worker listener.
  expect_http "worker listener: /internal/health" 200 icurl "${private}/internal/health"
  expect_http "worker listener: nothing but /internal/ is served" 404 icurl "${private}/api/v1/health"
  expect_http "worker listener: the portal is not served" 404 icurl "${private}/"
  expect_http "worker listener: a request without the worker token is refused" 401 \
    icurl --request POST --header 'Content-Type: application/json' \
    --data '{"worker_id":"validation-probe","sandbox":"validation-probe","selftest_passed":true}' \
    "${private}/internal/v1/worker/heartbeat"
  expect_http "worker listener: a heartbeat with the worker token is accepted" 200 \
    icurl --request POST --header "Authorization: Bearer ${WORKER_TOKEN}" --header 'Content-Type: application/json' \
    --data '{"worker_id":"validation-probe","sandbox":"validation-probe","selftest_passed":true}' \
    "${private}/internal/v1/worker/heartbeat"
  # In production the server gives jobs only to a worker that reported the
  # isolate sandbox. This probe reported another one and must get nothing.
  expect_output "the server refuses jobs to a worker that did not report the isolate sandbox" 'WORKER_NOT_ACCEPTED' \
    icurl --request POST --header "Authorization: Bearer ${WORKER_TOKEN}" --header 'Content-Type: application/json' \
    --data '{"worker_id":"validation-probe","wait_seconds":0}' "${private}/internal/v1/worker/claim"
}

# ----- 7. WebSocket -------------------------------------------------------------------------------

write_websocket_client() {
  cat > "${WORK_DIR}/ws_client.py" <<'PYTHON'
"""Minimal WebSocket client (standard library only) for the validation run.

Opens a TLS connection, performs the upgrade, sends ONE text frame from the
client and waits for ONE frame from the server. Exit status: 0 the server
answered the frame by closing with the expected application code; 2 the
upgrade was refused (the status line is printed); 3 or 4 anything else.
"""
import base64, hashlib, json, os, socket, ssl, struct, sys

host, connect_host, port, cafile, path, origin = sys.argv[1:7]
context = ssl.create_default_context(cafile=cafile or None)
if os.environ.get("WS_NO_VERIFY") == "1":  # only for the in-container fallback, which has no CA file
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
connection = context.wrap_socket(socket.create_connection((connect_host, int(port)), timeout=15), server_hostname=host)
key = base64.b64encode(os.urandom(16)).decode()
connection.sendall((
    f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
    f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nOrigin: {origin}\r\n\r\n").encode())
data = b""
while b"\r\n\r\n" not in data:
    chunk = connection.recv(4096)
    if not chunk:
        break
    data += chunk
head, _, rest = data.partition(b"\r\n\r\n")
lines = head.decode("latin-1").split("\r\n")
print("handshake:", lines[0])
if " 101" not in lines[0]:
    sys.exit(2)
headers = {name.strip().lower(): value.strip() for name, _, value in (line.partition(":") for line in lines[1:])}
expected = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
print("Sec-WebSocket-Accept correct:", headers.get("sec-websocket-accept") == expected)
payload = json.dumps({"type": "auth", "token": "validation-not-a-token"}).encode()
mask = os.urandom(4)
connection.sendall(bytes([0x81, 0x80 | len(payload)]) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
print("client frame sent:", len(payload), "bytes")

def read_exact(count):
    global rest
    while len(rest) < count:
        chunk = connection.recv(4096)
        if not chunk:
            raise SystemExit("connection closed before a server frame arrived")
        rest += chunk
    out, rest = rest[:count], rest[count:]
    return out

first, second = read_exact(2)
length = second & 0x7F
if length == 126:
    length = struct.unpack(">H", read_exact(2))[0]
elif length == 127:
    length = struct.unpack(">Q", read_exact(8))[0]
body = read_exact(length)
if first & 0x0F == 8:
    code = struct.unpack(">H", body[:2])[0] if len(body) >= 2 else 0
    print("server frame received: close, code", code, "reason", body[2:].decode("utf-8", "replace"))
    sys.exit(0 if code == 4401 and headers.get("sec-websocket-accept") == expected else 3)
print("server frame received: opcode", first & 0x0F, body[:120])
sys.exit(4)
PYTHON
}

step_websocket() {
  begin websocket "Verify WebSocket forwarding"
  need_stack || return 0
  local path="/api/v1/ws/session/00000000-0000-4000-8000-000000000000" ca="${CA_ARGS[1]:-}"
  write_websocket_client
  note "the exchange: upgrade through the proxy, one frame client to server (an invalid token), one frame server to client (close 4401)"
  if command -v python3 > /dev/null 2>&1; then
    expect_output "upgrade and one frame in each direction through the published port 443" \
      'handshake: HTTP/1.1 101.*Sec-WebSocket-Accept correct: True.*close, code 4401' \
      sh -c "python3 '${WORK_DIR}/ws_client.py' '${PUBLIC_HOST}' 127.0.0.1 443 '${ca}' '${path}' 'https://${PUBLIC_HOST}' | tr '\n' ' '"
    expect_output "an origin that is not allowed is refused at the upgrade" 'handshake: HTTP/1.1 403' \
      python3 "${WORK_DIR}/ws_client.py" "${PUBLIC_HOST}" 127.0.0.1 443 "${ca}" "${path}" "https://not-allowed.invalid"
  else
    note "no python3 on this host: the client runs inside the api container and reaches the proxy over the Compose network, without certificate verification (the TLS step covers certificates)"
    expect_output "upgrade and one frame in each direction through the proxy (from inside the stack)" \
      'handshake: HTTP/1.1 101.*Sec-WebSocket-Accept correct: True.*close, code 4401' \
      sh -c "docker compose -p '${PROJECT}' --env-file '${ENV_FILE}' -f '${COMPOSE_FILE}' exec -T -e WS_NO_VERIFY=1 api python - '${PUBLIC_HOST}' proxy 443 '' '${path}' 'https://${PUBLIC_HOST}' < '${WORK_DIR}/ws_client.py' | tr '\n' ' '"
    unable "the published port 443 was not used for the WebSocket exchange (install python3 on the host to cover it)"
  fi
  expect_http "a plain request to a WebSocket path is not upgraded" 404 pcurl "https://${PUBLIC_HOST}${path}"
}

# ----- 8. TLS ----------------------------------------------------------------------------------------

# old_protocol_refused <what> <server name> <address> <port> <openssl option>
# PASS only when the SERVER refused (its "protocol version" alert was seen).
# A client that cannot even offer the old protocol proves nothing.
old_protocol_refused() {
  local what="$1" name="$2" address="$3" port="$4" option="$5"
  record "${what}" openssl s_client -connect "${address}:${port}" -servername "${name}" "${option}" -cipher 'ALL:@SECLEVEL=0'
  if printf '%s' "${LAST_OUTPUT}" | grep -Eq 'Cipher is [A-Z0-9]' && ! printf '%s' "${LAST_OUTPUT}" | grep -q 'Cipher is (NONE)'; then
    fail "${what}: the server completed a handshake"
  elif printf '%s' "${LAST_OUTPUT}" | grep -Eqi 'alert protocol version'; then
    pass "${what}: the server answered with a protocol-version alert"
  else
    unable "${what}: this openssl could not offer the protocol, so the server's answer was not seen"
  fi
}

step_tls() {
  begin tls "Verify TLS configuration"
  need_stack || return 0
  local base="https://${PUBLIC_HOST}" count path
  ensure_certificates || return 0
  expect_http "TLS 1.2 is accepted" 200 pcurl --tlsv1.2 --tls-max 1.2 "${base}/api/v1/health"
  expect_http "TLS 1.3 is accepted" 200 pcurl --tlsv1.3 "${base}/api/v1/health"
  old_protocol_refused "TLS 1.1 is refused" "${PUBLIC_HOST}" 127.0.0.1 443 -tls1_1
  old_protocol_refused "TLS 1.0 is refused" "${PUBLIC_HOST}" 127.0.0.1 443 -tls1
  record "TLS 1.2 offering only AES128-SHA (RSA key exchange, CBC)" \
    pcurl --tlsv1.2 --tls-max 1.2 --ciphers AES128-SHA --output /dev/null "${base}/api/v1/health"
  case $? in
    0) fail "a cipher suite without forward secrecy (AES128-SHA) was accepted" ;;
    35) pass "a cipher suite without forward secrecy (AES128-SHA) is refused in the handshake" ;;
    *) unable "this curl could not offer AES128-SHA, so the server's answer was not seen" ;;
  esac
  expect_output "the certificate names the public host" "DNS:${PUBLIC_HOST}" \
    sh -c "openssl s_client -connect 127.0.0.1:443 -servername '${PUBLIC_HOST}' 2>/dev/null | openssl x509 -noout -subject -issuer -enddate -ext subjectAltName"
  expect_ok "the certificate is valid for at least another 14 days" \
    sh -c "openssl s_client -connect 127.0.0.1:443 -servername '${PUBLIC_HOST}' 2>/dev/null | openssl x509 -noout -checkend 1209600"
  # curl verified chain and name in every request above; this is the control
  # that proves verification is really on.
  expect_fail "a name the certificate does not cover is rejected by the client" \
    curl --silent --show-error --max-time 20 ${CA_ARGS[@]+"${CA_ARGS[@]}"} \
    --resolve "wrong-name.validation.test:443:127.0.0.1" --output /dev/null "https://wrong-name.validation.test/"
  for path in / /api/v1/health; do
    record "response headers of ${path}" pcurl --dump-header - --output /dev/null "${base}${path}"
    count="$(printf '%s\n' "${LAST_OUTPUT}" | grep -ci '^strict-transport-security:')"
    if [ "${count}" = "1" ] && printf '%s\n' "${LAST_OUTPUT}" | grep -Eqi '^strict-transport-security: *max-age=31536000'; then
      pass "${path}: Strict-Transport-Security is sent exactly once, for a year"
    else
      fail "${path}: Strict-Transport-Security appears ${count} time(s)"
    fi
    count="$(printf '%s\n' "${LAST_OUTPUT}" | grep -ci '^x-content-type-options:')"
    if [ "${count}" = "1" ]; then pass "${path}: X-Content-Type-Options is sent exactly once"; else fail "${path}: X-Content-Type-Options appears ${count} time(s)"; fi
    if printf '%s\n' "${LAST_OUTPUT}" | grep -qi '^server: *nginx/'; then fail "${path}: the Server header gives the nginx version"; else pass "${path}: no nginx version in the Server header"; fi
  done
  expect_output "http:// redirects to https:// with path and query kept" "^301 https://${PUBLIC_HOST}/some/path\\?x=1\$" \
    pcurl --output /dev/null --write-out '%{http_code} %{redirect_url}' "http://${PUBLIC_HOST}/some/path?x=1"
  record "port 80 response headers" pcurl --dump-header - --output /dev/null "http://${PUBLIC_HOST}/"
  if printf '%s\n' "${LAST_OUTPUT}" | grep -qi '^strict-transport-security:'; then
    fail "Strict-Transport-Security is sent over plain HTTP"
  else
    pass "no Strict-Transport-Security over plain HTTP"
  fi
  expect_http "worker listener: TLS 1.2 is accepted and its certificate verifies" 200 \
    icurl --tlsv1.2 --tls-max 1.2 "https://${INTERNAL_HOST}:8443/internal/health"
  old_protocol_refused "worker listener: TLS 1.1 is refused" "${INTERNAL_HOST}" "${INTERNAL_BIND}" 8443 -tls1_1
}

# ----- 9. private network isolation ---------------------------------------------------------------------

step_isolation() {
  begin isolation "Verify private network isolation"
  need_stack || return 0
  local service id ports port network value
  for service in db redis api scheduler internal admin-web; do
    id="$(container_id "${service}")"
    ports="$(docker port "${id}" 2> /dev/null)"
    if [ -z "${ports}" ]; then pass "${service} publishes no port on the host"; else fail "${service} publishes: ${ports}"; fi
  done
  record "ports published by the proxy" docker port "$(container_id proxy)"
  if ! printf '%s\n' "${LAST_OUTPUT}" | grep -q '^443/tcp -> '; then
    fail "the published ports of the proxy could not be read"
  elif printf '%s\n' "${LAST_OUTPUT}" | grep -Ev "^(80|443)/tcp -> (0\\.0\\.0\\.0|\\[::\\]):(80|443)\$|^8443/tcp -> ${INTERNAL_BIND//./\\.}:8443\$" | grep -q .; then
    fail "the proxy publishes something other than 80, 443 and ${INTERNAL_BIND}:8443"
  else
    pass "the proxy publishes 80 and 443, and 8443 on ${INTERNAL_BIND} only"
  fi
  for network in app data; do
    expect_output "network ${network} is internal (no route out)" '^true$' \
      docker network inspect --format '{{.Internal}}' "${PROJECT}_${network}"
  done
  for service in db redis; do
    expect_output "${service} is attached to the data network only" "^${PROJECT}_data \$" \
      docker inspect --format '{{range $name, $settings := .NetworkSettings.Networks}}{{$name}} {{end}}' "$(container_id "${service}")"
  done
  expect_output "the proxy is not attached to the data network" "^${PROJECT}_app ${PROJECT}_edge \$" \
    docker inspect --format '{{range $name, $settings := .NetworkSettings.Networks}}{{$name}} {{end}}' "$(container_id proxy)"
  for service in proxy admin-web api scheduler internal db redis; do
    id="$(container_id "${service}")"
    value="$(docker inspect --format '{{.HostConfig.Privileged}} {{.HostConfig.NetworkMode}} {{.HostConfig.PidMode}} {{len .HostConfig.CapAdd}} {{range .Mounts}}{{.Source}} {{end}}' "${id}" 2> /dev/null)"
    case "${value}" in
      true*|*" host "*|*docker.sock*|*containerd.sock*) fail "${service}: privileged, host namespace or runtime socket: ${value}" ;;
      "false "*" 0 "*|"false "*" 0") pass "${service}: not privileged, no added capability, no host namespace, no runtime socket" ;;
      *) fail "${service}: unexpected container settings: ${value}" ;;
    esac
  done
  if [ -z "${EXTERNAL_IP}" ]; then
    unable "this host's external address could not be determined (give --external-ip); the checks from the external interface were not made"
    return 0
  fi
  note "probing ${EXTERNAL_IP}, the address other machines use for this host, from this host"
  if port_open "${EXTERNAL_IP}" 443 && port_open "${EXTERNAL_IP}" 80; then
    pass "control: 80 and 443 answer on ${EXTERNAL_IP}, so the probe can see a published port"
  else
    unable "control failed: 80 and 443 do not answer on ${EXTERNAL_IP}, so closed ports below prove nothing"
    return 0
  fi
  for port in 5432 6379 8000 8080 8100; do
    if port_open "${EXTERNAL_IP}" "${port}"; then
      if [ -n "$(docker ps --quiet --filter "label=com.docker.compose.project=${PROJECT}" --filter "publish=${port}")" ]; then
        fail "port ${port} answers on ${EXTERNAL_IP} and is published by this project"
      else
        unable "port ${port} answers on ${EXTERNAL_IP}, but from something outside this project"
      fi
    else
      pass "port ${port} does not answer on ${EXTERNAL_IP}"
    fi
  done
  if [ "${INTERNAL_BIND}" = "127.0.0.1" ]; then
    if port_open "${EXTERNAL_IP}" 8443; then fail "the worker listener (8443) answers on ${EXTERNAL_IP} although it is bound to 127.0.0.1"; else pass "the worker listener (8443) does not answer on ${EXTERNAL_IP}"; fi
    if port_open 127.0.0.1 8443; then pass "the worker listener (8443) answers on 127.0.0.1, where it is bound"; else fail "the worker listener (8443) does not answer on 127.0.0.1"; fi
  else
    note "the worker listener is bound to ${INTERNAL_BIND}; that it is reachable from the worker VM ONLY must be checked from other machines"
  fi
  # Route out. The control is the API, which is on the "egress" network and
  # must reach the host's external address; the others must not.
  if record "control: the API (egress network) reaches ${EXTERNAL_IP}:443" compose exec -T api python -c \
    "import socket,sys; s=socket.socket(); s.settimeout(5); sys.exit(0 if s.connect_ex(('${EXTERNAL_IP}', 443)) == 0 else 1)"; then
    pass "control: the API, which has a route out, reaches ${EXTERNAL_IP}:443"
    for service in internal scheduler; do
      expect_fail "${service} has no route out of its internal networks" compose exec -T "${service}" python -c \
        "import socket,sys; s=socket.socket(); s.settimeout(5); sys.exit(0 if s.connect_ex(('${EXTERNAL_IP}', 443)) == 0 else 1)"
    done
    for service in db redis; do
      record "${service} has no route out of its internal network" compose exec -T "${service}" nc -z -w 5 "${EXTERNAL_IP}" 443
      case $? in
        0) fail "${service} reached ${EXTERNAL_IP}:443" ;;
        126|127) unable "${service}: no usable nc in the image, so its route out was not probed" ;;
        *) pass "${service} has no route out of its internal network" ;;
      esac
    done
  else
    unable "the API could not reach ${EXTERNAL_IP}:443 either (host firewall?), so the route-out checks prove nothing"
  fi
}

# ----- 10. production configuration validation ----------------------------------------------------------------

# refused "<what>" "<message expected>" VARIABLE=value...
refused() {
  local what="$1" message="$2" variable
  local -a arguments=()
  shift 2
  for variable in "$@"; do arguments+=(-e "${variable}"); done
  record "check-config with ${what}" compose run --rm --no-deps -T "${arguments[@]}" api python -m app.cli check-config
  if [ "$?" = "1" ] && printf '%s' "${LAST_OUTPUT}" | grep -Fq -- "${message}"; then
    pass "check-config refuses ${what}"
  else
    fail "check-config did not refuse ${what} with: ${message}"
  fi
}
# will_not_start "<what>" VARIABLE=value...   The server process itself must exit, not only the checker.
will_not_start() {
  local what="$1" variable status
  local -a arguments=()
  shift
  for variable in "$@"; do arguments+=(-e "${variable}"); done
  record "start the API with ${what}" compose run --rm --no-deps -T "${arguments[@]}" api \
    timeout 40 uvicorn app.main:app --host 127.0.0.1 --port 8099
  status=$?
  if [ "${status}" != "0" ] && [ "${status}" != "124" ] && printf '%s' "${LAST_OUTPUT}" | grep -Fq 'Unsafe production configuration'; then
    pass "the API refuses to start with ${what}"
  elif [ "${status}" = "124" ]; then
    fail "the API STARTED with ${what} (it was stopped after 40 s)"
  else
    fail "the API exited with status ${status} with ${what}, but not with the production refusal"
  fi
}

step_prodconfig() {
  begin prodconfig "Verify production configuration validation"
  need_stack || return 0
  expect_output "control: the unmodified configuration is accepted" 'acceptable for production' \
    compose run --rm --no-deps -T api python -m app.cli check-config
  refused "the development secret key" 'SECUREC_SECRET_KEY must be' 'SECUREC_SECRET_KEY=dev-only-secret-key-not-for-production-use-0000'
  refused "a secret key shorter than 32 characters" 'SECUREC_SECRET_KEY must be' 'SECUREC_SECRET_KEY=too-short'
  refused "the development worker token" 'SECUREC_WORKER_TOKEN must be' 'SECUREC_WORKER_TOKEN=dev-only-worker-token'
  refused "demonstration mode" 'SECUREC_DEMO_MODE must be off' 'SECUREC_DEMO_MODE=1'
  refused "an SQLite database" 'SECUREC_DATABASE_URL must point to PostgreSQL' 'SECUREC_DATABASE_URL=sqlite:////tmp/validation.sqlite3'
  refused "no Redis" 'SECUREC_REDIS_URL is required' 'SECUREC_REDIS_URL='
  refused "a public address without https" 'SECUREC_PUBLIC_BASE_URL must use https' "SECUREC_PUBLIC_BASE_URL=http://${PUBLIC_HOST}"
  refused "a wildcard origin" 'must not contain a wildcard' 'SECUREC_ALLOWED_ORIGINS=*'
  refused "the worker API on the public application" 'SECUREC_SERVE_INTERNAL_API must be off' 'SECUREC_SERVE_INTERNAL_API=1'
  refused "automatic schema creation" 'SECUREC_AUTO_CREATE_SCHEMA must be off' 'SECUREC_AUTO_CREATE_SCHEMA=1'
  will_not_start "the development secret key" 'SECUREC_SECRET_KEY=dev-only-secret-key-not-for-production-use-0000'
  will_not_start "demonstration mode" 'SECUREC_DEMO_MODE=1'
  will_not_start "an SQLite database" 'SECUREC_DATABASE_URL=sqlite:////tmp/validation.sqlite3'
  will_not_start "no Redis" 'SECUREC_REDIS_URL='
  expect_fail "demonstration data cannot be created in production" compose run --rm --no-deps -T api python -m app.cli seed-demo
  expect_http "the stack still answers after these one-off containers" 200 pcurl "https://${PUBLIC_HOST}/api/v1/health/ready"
}

# ----- a synthetic examination (extra): sign-in, and one compile-and-run job when a worker is connected ----------------

step_exam() {
  begin exam "A synthetic examination: staff and student sign-in through the proxy, and a compile-and-run job"
  need_stack || return 0
  if ! command -v python3 > /dev/null 2>&1; then
    unable "python3 is needed on this host for the synthetic examination"
    return 0
  fi
  ensure_certificates || return 0
  local ca="${CA_ARGS[1]:-}" admin_email admin_password workers
  local -a ca_option=()
  [ -n "${ca}" ] && ca_option=(--ca "${ca}")
  if [ -f "${EXAM_STATE}" ]; then
    note "reusing the synthetic examination of an earlier run (${EXAM_STATE#"${ROOT}/"})"
  else
    admin_email="validation-admin-${STAMP,,}@validation.test"
    # Letters, digits and hyphens: nothing the shell quotes, so the masking of the evidence file matches it.
    admin_password="Val-$(openssl rand -hex 8)-Aa1"
    SECRETS+=("${admin_password}")
    expect_output "create an administrator with the command-line tool" 'Administrator .* created' \
      compose exec -T api python -m app.cli create-admin --email "${admin_email}" --name "Validation Administrator" \
      --password "${admin_password}"
    expect_output "an administrator, an instructor, a course, an examination and a roster, all through the proxy" \
      'ok: examination .* published with 3 synthetic students' \
      env "SYNTH_ADMIN_EMAIL=${admin_email}" "SYNTH_ADMIN_PASSWORD=${admin_password}" \
      python3 scripts/deploy/synthetic_exam.py setup --state "${EXAM_STATE}" \
      --base "https://${PUBLIC_HOST}" --connect 127.0.0.1 ${ca_option[@]+"${ca_option[@]}"} --students 3
    [ -f "${EXAM_STATE}" ] || return 0
  fi
  record "staff and student sign-in" python3 scripts/deploy/synthetic_exam.py signin --state "${EXAM_STATE}"
  if printf '%s' "${LAST_OUTPUT}" | grep -q '^ok: staff sign-in'; then pass "a staff account signs in through the proxy"; else fail "the staff sign-in failed"; fi
  if [ "$(printf '%s\n' "${LAST_OUTPUT}" | grep -c '^ok: student sign-in')" = "3" ]; then
    pass "three synthetic students sign in with their examination credentials"
  else
    fail "not every synthetic student could sign in"
  fi
  if printf '%s' "${LAST_OUTPUT}" | grep -q '^ok: a wrong credential is refused'; then pass "a wrong credential is refused"; else fail "a wrong credential was not refused"; fi
  record "accepted execution workers, as readiness reports them" pcurl "https://${PUBLIC_HOST}/api/v1/health/ready"
  workers="$(printf '%s' "${LAST_OUTPUT}" | sed -n 's/.*"workers" *: *\([0-9]*\).*/\1/p')"
  if [ "${workers:-0}" -ge 1 ] 2> /dev/null; then
    note "${workers} accepted execution worker(s) connected: running real jobs"
    record "one student compiles and runs three programs through the proxy" \
      python3 scripts/deploy/synthetic_exam.py run-job --state "${EXAM_STATE}" --timeout 240
    case $? in
      0) ;;
      3) unable "the job was never taken by a worker" ;;
      *) fail "the compile-and-run job did not end as expected (see the evidence file)" ;;
    esac
    if printf '%s' "${LAST_OUTPUT}" | grep -q '^ok: the correct program compiled, ran in the sandbox'; then pass "a correct program was compiled and run by the worker and passed the sample test"; else fail "the correct program did not pass"; fi
    if printf '%s' "${LAST_OUTPUT}" | grep -q '^ok: the broken program was reported as a compile error'; then pass "a program that does not compile comes back with the compiler's diagnostics"; else fail "the compile error was not reported as one"; fi
    if printf '%s' "${LAST_OUTPUT}" | grep -q '^ok: the endless program was stopped at its time limit'; then pass "a program that never ends is stopped at its time limit"; else fail "the endless program was not stopped at its time limit"; fi
  else
    unable "no accepted execution worker is connected (readiness reports ${workers:-none}), so no compile-and-run job was tried. This script never starts a worker."
  fi
  note "sign-in details for a person at a second computer: ${EXAM_STATE#"${ROOT}/"} on this host (mode 600; never copy it into the repository)"
}

# ----- synthetic records ----------------------------------------------------------------------------------------

# Creates one administrator account with a made-up address. The generated
# one-time password is masked in the evidence file. Prints nothing.
create_marker() {
  record "create synthetic account $1" compose exec -T api python -m app.cli create-admin --email "$1" --name "Validation Marker"
}
marker_count() {
  db_value "${2:-securec}" "SELECT count(*) FROM users WHERE email = '$1'"
}

# ----- 12. persistent storage --------------------------------------------------------------------------------------

step_persistence() {
  require_destructive persistence "Verify persistent storage" \
    "This step removes and recreates the containers of ${PROJECT}." || return 0
  need_stack || return 0
  local marker="persist-${STAMP,,}@validation.invalid" revision service
  create_marker "${marker}"
  if [ "$(marker_count "${marker}")" = "1" ]; then pass "a synthetic record was written"; else fail "the synthetic record could not be written"; return 0; fi
  revision="$(db_value securec "SELECT version_num FROM alembic_version")"
  expect_ok "docker compose down (containers and networks removed, volumes kept)" compose down
  expect_ok "the database volume still exists" docker volume inspect "${PROJECT}_db-data"
  expect_output "no container of the project is left" '^0$' \
    sh -c "docker ps --all --quiet --filter 'label=com.docker.compose.project=${PROJECT}' | wc -l | tr -d ' '"
  expect_ok "docker compose up -d" compose up -d
  for service in db redis api scheduler internal admin-web proxy; do
    wait_healthy "${service}" 240 || fail "${service} is not healthy after the restart: $(state_of "${service}")"
  done
  if [ "$(marker_count "${marker}")" = "1" ]; then pass "the synthetic record survived down and up"; else fail "the synthetic record is gone after down and up"; fi
  if [ "$(db_value securec "SELECT version_num FROM alembic_version")" = "${revision}" ]; then pass "the schema revision is unchanged (${revision})"; else fail "the schema revision changed"; fi
  if wait_http 200 60 pcurl "https://${PUBLIC_HOST}/api/v1/health/ready"; then pass "the stack is ready again through the proxy"; else fail "the stack is not ready through the proxy 60 s after the restart"; fi
}

# ----- 13. restart behaviour -----------------------------------------------------------------------------------------

step_restart() {
  require_destructive restart "Verify service restart behaviour" \
    "This step kills the API, the database and Redis of ${PROJECT} and restarts every service." || return 0
  need_stack || return 0
  local ready="https://${PUBLIC_HOST}/api/v1/health/ready" live="https://${PUBLIC_HOST}/api/v1/health" service seen="" code i
  # a. the API crashes
  crash api TERM && expect_recovery api
  if wait_http 200 60 pcurl "${live}"; then pass "after the API crash the proxy routes to it again without a reload"; else fail "60 s after the API crash the proxy still does not reach it"; fi
  # b. the database crashes while the API keeps running
  if crash db INT; then
    for i in 1 2 3 4 5 6 7 8 9 10; do
      code="$(pcurl --output /dev/null --write-out '%{http_code}' "${ready}" 2> /dev/null < /dev/null)"
      seen="${seen} ${code}"
      sleep 1
    done
    expect_recovery db
  fi
  note "readiness answers seen while the database was restarting:${seen}"
  case "${seen}" in *503*) pass "readiness reported 503 while the database was down" ;; *) note "no 503 was caught in the ten samples (the database may have come back too quickly); not counted" ;; esac
  if wait_http 200 120 pcurl "${ready}"; then pass "the API is ready again after the database crash, without being restarted"; else fail "120 s after the database crash the API is still not ready"; fi
  if [ "$(db_value securec "SELECT count(*) FROM alembic_version")" = "1" ]; then pass "the database answers queries after crash recovery"; else fail "the database does not answer after crash recovery"; fi
  # c. Redis goes away: saving and submitting must not depend on it
  record "stop redis" compose stop redis
  sleep 3
  expect_http "with Redis stopped, liveness still answers" 200 pcurl "${live}"
  expect_http "with Redis stopped, an API request still succeeds" 200 pcurl "https://${PUBLIC_HOST}/api/v1/auth/config"
  expect_http "with Redis stopped, readiness says 503" 503 pcurl "${ready}"
  record "start redis" compose start redis
  if wait_http 200 90 pcurl "${ready}"; then pass "readiness returns to 200 after Redis is back"; else fail "90 s after Redis came back readiness is not 200"; fi
  # d. the API container is REPLACED (as an upgrade or a restore does): its
  #    address may change, and the proxy must find it without being reloaded.
  expect_ok "recreate the api container" compose up -d --no-deps --force-recreate api
  wait_healthy api 180 || fail "the recreated api container is not healthy: $(state_of api)"
  if wait_http 200 60 pcurl "${live}"; then pass "the proxy reaches the recreated API without a reload (names are resolved again at run time)"; else fail "60 s after the API container was recreated the proxy does not reach it; 'nginx -s reload' would be needed"; fi
  # e. everything stops and starts: order
  expect_ok "docker compose stop" compose stop
  expect_ok "docker compose up -d" compose up -d
  for service in db redis api scheduler internal admin-web proxy; do
    wait_healthy "${service}" 240 || fail "${service} is not healthy after stop and up: $(state_of "${service}")"
  done
  record "start times" sh -c "for s in db redis api scheduler internal admin-web proxy; do printf '%s ' \"\$s\"; docker inspect --format '{{.State.StartedAt}}' \"\$(docker compose -p '${PROJECT}' --env-file '${ENV_FILE}' -f '${COMPOSE_FILE}' ps --all --quiet \"\$s\")\"; done"
  local db_started api_started
  db_started="$(docker inspect --format '{{.State.StartedAt}}' "$(container_id db)" | cut -c1-19)"
  api_started="$(docker inspect --format '{{.State.StartedAt}}' "$(container_id api)" | cut -c1-19)"
  if [[ "${db_started}" < "${api_started}" ]]; then
    pass "the API started after the database (${db_started} < ${api_started})"
  elif [ "${db_started}" = "${api_started}" ]; then
    unable "the API and the database started within the same second (${db_started}); the order cannot be told"
  else
    fail "the API (${api_started}) started before the database (${db_started})"
  fi
  if wait_http 200 90 pcurl "${ready}"; then pass "the stack is ready through the proxy after stop and up"; else fail "the stack is not ready through the proxy 90 s after stop and up"; fi
  expect_ok "docker compose restart (all services at once)" compose restart
  if wait_http 200 180 pcurl "${ready}"; then pass "the stack is ready through the proxy after a restart of everything"; else fail "the stack is not ready 180 s after a restart of everything"; fi
  note "not covered here: a reboot of the host and a restart of the Docker daemon (docs/DEPLOYMENT_VALIDATION.md, manual checks)"
}

# ----- scaling the API (extra) ------------------------------------------------------------------------------------------

api_containers() {
  compose ps --quiet api 2> /dev/null
}

healthy_api_count() {
  local id count=0
  for id in $(api_containers); do
    if [ "$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "${id}" 2> /dev/null)" = "healthy" ]; then
      count=$((count + 1))
    fi
  done
  echo "${count}"
}

# requests_through_proxy <count>: sends that many requests for a path the API
# writes an access-log line for (the health paths are not logged) and prints
# one status code per line (000 when the client gave up).
requests_through_proxy() {
  local count="$1" i
  for ((i = 0; i < count; i++)); do
    pcurl --output /dev/null --write-out '%{http_code}\n' "https://${PUBLIC_HOST}/api/v1/auth/config" 2> /dev/null < /dev/null
  done
}

# served_since <time>: one line per API container, "<name> <requests it logged since then>"
served_since() {
  local id name
  for id in $(api_containers); do
    name="$(docker inspect --format '{{.Name}}' "${id}" | sed 's#^/##')"
    printf '%s %s\n' "${name}" "$(docker logs --since "$1" "${id}" 2>&1 | grep -c '"path": "/api/v1/auth/config"')"
  done
}

step_scale() {
  require_destructive scale "Scale the API and see whether the proxy finds the replicas without a reload" \
    "This step adds and removes API containers of ${PROJECT}." || return 0
  need_stack || return 0
  local replicas waited since good served idle attempt sent codes
  note "the proxy is not reloaded or restarted anywhere in this step"
  record "nginx master process before scaling" compose exec -T proxy sh -c 'echo "pid $(cat /run/nginx.pid) started $(stat -c %y /run/nginx.pid)"'
  local master_before="${LAST_OUTPUT}"
  for replicas in 2 4 1; do
    expect_ok "scale the API to ${replicas} (docker compose up -d --no-deps --no-recreate --scale api=${replicas} api)" \
      compose up -d --no-deps --no-recreate --scale "api=${replicas}" api
    waited=0
    while [ "$(healthy_api_count)" != "${replicas}" ] && [ "${waited}" -lt 240 ]; do
      sleep 3
      waited=$((waited + 3))
    done
    if [ "$(healthy_api_count)" = "${replicas}" ]; then
      pass "${replicas} API container(s) healthy after ${waited} s"
    else
      fail "expected ${replicas} healthy API container(s), found $(healthy_api_count) after ${waited} s"
      continue
    fi
    record "what Docker's DNS answers for 'api' inside the proxy" compose exec -T proxy nslookup api 127.0.0.11
    # The proxy looks the name up again every ten seconds. Give it up to a
    # minute, sending requests all the while, and look at who served them.
    since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    sent=0
    codes=""
    idle="unknown"
    for attempt in 1 2 3 4 5 6; do
      codes="${codes}$(requests_through_proxy 40)"$'\n'
      sent=$((sent + 40))
      served="$(served_since "${since}")"
      idle="$(printf '%s\n' "${served}" | awk '$2 == 0' | wc -l | tr -d ' ')"
      [ "${idle}" = "0" ] && break
      sleep 10
    done
    say "    requests served per API container since ${since}:"
    printf '%s\n' "${served}" | sed 's/^/      /' | redact | tee -a "${EVIDENCE}"
    if [ "${idle}" = "0" ]; then
      pass "with ${replicas} replica(s), every API container served requests through the proxy, with no reload (${sent} requests sent)"
    else
      fail "with ${replicas} replica(s), ${idle} API container(s) served nothing after ${sent} requests and about a minute: the proxy did not pick them up"
    fi
    good="$(printf '%s' "${codes}" | grep -c '^200$')"
    say "    answers (count, status): $(printf '%s' "${codes}" | sort | uniq -c | tr -s ' ' | tr '\n' ';')"
    record "what the proxy logged since ${since}, other than requests answered 200" \
      sh -c "docker logs --since '${since}' '$(container_id proxy)' 2>&1 | grep -v '\" 200 ' | tail -n 30"
    if [ "${good}" = "${sent}" ]; then
      pass "all ${sent} requests were answered 200 while scaling to ${replicas}"
    else
      fail "$((sent - good)) of ${sent} requests were not answered 200 while scaling to ${replicas}"
    fi
  done
  record "nginx master process after scaling" compose exec -T proxy sh -c 'echo "pid $(cat /run/nginx.pid) started $(stat -c %y /run/nginx.pid)"'
  if [ "${LAST_OUTPUT}" = "${master_before}" ] && [ -n "${master_before}" ]; then
    pass "the proxy was neither restarted nor reloaded during the step (same master process, same pid file)"
  else
    fail "the proxy's master process changed during the step: before '${master_before}', after '${LAST_OUTPUT}'"
  fi
  note "database connections: each replica may open up to its pool size; four replicas at the default pool exceed PostgreSQL's default limit under load (docs/DEPLOYMENT.md, section 12)"
}

# ----- 14. backup and restoration -------------------------------------------------------------------------------------

step_backup() {
  require_destructive backup "Verify database backup and restoration (the repository's own scripts, synthetic records)" \
    "This step replaces the database of ${PROJECT} with a backup of itself." || return 0
  need_stack || return 0
  local before="backup-before-${STAMP,,}@validation.invalid" after="backup-after-${STAMP,,}@validation.invalid"
  local users revision dump damaged replaced
  local -a scripts_env=(env "SECUREC_COMPOSE_PROJECT=${PROJECT}" "SECUREC_ENV_FILE=${ENV_FILE}" "SECUREC_COMPOSE_FILE=${COMPOSE_FILE}")
  mkdir -p "${BACKUP_DIR}"
  create_marker "${before}"
  users="$(db_value securec "SELECT count(*) FROM users")"
  revision="$(db_value securec "SELECT version_num FROM alembic_version")"
  note "before the backup: ${users} user(s), schema revision ${revision}"

  expect_output "backup.sh writes a dump" 'backup written:' "${scripts_env[@]}" sh infrastructure/backup/backup.sh "${BACKUP_DIR}"
  dump="$(find "${BACKUP_DIR}" -maxdepth 1 -name 'securec-*.dump' | head -n 1)"
  if [ -z "${dump}" ]; then fail "no dump file was written"; return 0; fi
  expect_ok "the checksum file verifies from inside the backup directory" sh -c "cd '${BACKUP_DIR}' && sha256sum --check '$(basename "${dump}").sha256'"
  expect_output "the dump is readable by its owner only" '^600$' stat -c '%a' "${dump}"
  expect_output "no partial file is left behind" '^0$' sh -c "find '${BACKUP_DIR}' -name '*.partial' | wc -l | tr -d ' '"

  create_marker "${after}"
  if [ "$(marker_count "${after}")" = "1" ]; then pass "a second synthetic record was written after the backup"; else fail "the second synthetic record could not be written"; fi

  # Refusals: none of these may change the database.
  expect_fail "restore.sh refuses to run without a confirmation" "${scripts_env[@]}" sh infrastructure/backup/restore.sh "${dump}"
  damaged="${BACKUP_DIR}/damaged/$(basename "${dump}")"
  mkdir -p "${BACKUP_DIR}/damaged"
  head -c "$(( $(stat -c '%s' "${dump}") / 2 ))" "${dump}" > "${damaged}"
  cp "${dump}.sha256" "${damaged}.sha256"
  expect_output "restore.sh refuses a dump that does not match its checksum" 'checksum mismatch' \
    "${scripts_env[@]}" RESTORE_CONFIRM=RESTORE sh infrastructure/backup/restore.sh "${damaged}"
  rm -f "${damaged}.sha256"
  expect_fail "restore.sh fails on a truncated dump that has no checksum file" \
    "${scripts_env[@]}" RESTORE_CONFIRM=RESTORE sh infrastructure/backup/restore.sh "${damaged}"
  if [ "$(marker_count "${after}")" = "1" ] && [ "$(marker_count "${before}")" = "1" ]; then
    pass "after three refused or failed restores the database is unchanged"
  else
    fail "a refused or failed restore changed the database"
  fi
  wait_healthy api 180 && wait_healthy internal 180 && wait_healthy scheduler 180
  if [ "$(state_of api)" = "healthy running" ] && [ "$(state_of scheduler)" = "healthy running" ]; then
    pass "after the failed restore the services it had stopped are running again"
  else
    fail "after the failed restore: api '$(state_of api)', scheduler '$(state_of scheduler)'"
  fi

  # The restore.
  expect_output "restore.sh restores the dump" 'restore complete' \
    "${scripts_env[@]}" RESTORE_CONFIRM=RESTORE sh infrastructure/backup/restore.sh "${dump}"
  wait_healthy api 180 || fail "the API is not healthy after the restore: $(state_of api)"
  if [ "$(marker_count "${before}")" = "1" ]; then pass "the record written before the backup is present"; else fail "the record written before the backup is missing"; fi
  if [ "$(marker_count "${after}")" = "0" ]; then pass "the record written after the backup is absent, as it must be"; else fail "the record written after the backup is still present: nothing was restored"; fi
  if [ "$(db_value securec "SELECT count(*) FROM users")" = "${users}" ]; then pass "the number of users equals the number at the time of the backup (${users})"; else fail "the number of users differs from the time of the backup"; fi
  if [ "$(db_value securec "SELECT version_num FROM alembic_version")" = "${revision}" ]; then pass "the schema revision is ${revision}"; else fail "the schema revision differs after the restore"; fi
  if [ "$(db_value securec "SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal")" = "3" ]; then pass "the three append-only triggers exist after the restore"; else fail "the append-only triggers are missing after the restore"; fi
  replaced="$(db_value postgres "SELECT datname FROM pg_database WHERE datname LIKE 'securec_replaced_%' ORDER BY datname DESC LIMIT 1")"
  if [ -n "${replaced}" ] && [ "$(marker_count "${after}" "${replaced}")" = "1" ]; then
    pass "the replaced database was kept as ${replaced} and still holds the later record"
  else
    fail "the replaced database was not kept, or does not hold the later record"
  fi
  if [ "$(state_of scheduler | cut -d' ' -f2)" = "running" ]; then pass "the scheduler was started again (the restored data has no ACTIVE examination)"; else fail "the scheduler is not running after the restore"; fi
  if wait_http 200 90 pcurl "https://${PUBLIC_HOST}/api/v1/health/ready"; then pass "the stack is ready through the proxy after the restore"; else fail "the stack is not ready through the proxy 90 s after the restore"; fi
  note "the dump held synthetic records only; it is deleted with the working directory"
}

# ----- 15. second computer ---------------------------------------------------------------------------------------------

step_second() {
  begin second "Verify operation from a second computer"
  not_run "this script runs on the server only; a person does the following from another machine on the students' network"
  cat <<CHECKLIST | redact | tee -a "${EVIDENCE}"
  Replace <server> with this host's address (${EXTERNAL_IP:-not determined}) and, if the names below are not
  in DNS, add "<server> ${PUBLIC_HOST}" to the second computer's hosts file.
  With a certificate from the throw-away authority, copy infrastructure/nginx/certs/validation-ca.pem
  to the second computer and add  --cacert validation-ca.pem  to the curl commands.
    1. curl -sS https://${PUBLIC_HOST}/api/v1/health                 -> JSON with "status": "ok"
    2. curl -sS -o /dev/null -w '%{http_code}\n' https://${PUBLIC_HOST}/   -> 200 (the portal)
    3. curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' http://${PUBLIC_HOST}/  -> 301 https://${PUBLIC_HOST}/
    4. curl -sS -o /dev/null -w '%{http_code}\n' https://${PUBLIC_HOST}/internal/v1/worker/claim  -> 404
    5. for p in 5432 6379 8000 8080 8100 8443; do nc -vz -w 3 <server> \$p; done   -> every one refused or timed out
       (8443 must answer from the worker VM and from nowhere else, once it is bound to the worker-facing address)
    6. In a browser: open https://${PUBLIC_HOST}/ , sign in as an administrator, open an examination's
       monitoring page and confirm in the developer tools that the WebSocket to /api/v1/ws/monitor/... stays open.
    7. With the packaged student client: enter https://${PUBLIC_HOST}, sign in with an examination credential,
       join the examination and confirm that the timer runs (the session WebSocket is open).
CHECKLIST
}

# ----- teardown --------------------------------------------------------------------------------------------------------

step_teardown() {
  require_destructive teardown "Remove everything this run created" \
    "The stack is left as it is. Remove it later with: scripts/deploy/validate-deployment.sh --allow-destructive --only teardown." || return 0
  local name
  if [ -f "${ENV_FILE}" ]; then
    expect_ok "docker compose down --volumes --remove-orphans" compose down --volumes --remove-orphans
    expect_output "no container, network or volume of the project is left" '^0 0 0$' \
      sh -c "echo \"\$(docker ps --all --quiet --filter 'label=com.docker.compose.project=${PROJECT}' | wc -l | tr -d ' ') \$(docker network ls --quiet --filter 'label=com.docker.compose.project=${PROJECT}' | wc -l | tr -d ' ') \$(docker volume ls --quiet --filter 'label=com.docker.compose.project=${PROJECT}' | wc -l | tr -d ' ')\""
    rm -f "${ENV_FILE}" "${EXAM_STATE}"
    note "removed ${ENV_FILE#"${ROOT}/"} and the sign-in details of the synthetic examination"
  else
    note "there is no ${ENV_FILE#"${ROOT}/"}: nothing of this project to remove"
  fi
  if [ -f "${CERT_MARKER}" ]; then
    for name in fullchain.pem privkey.pem internal-fullchain.pem internal-privkey.pem validation-ca.pem; do
      rm -f "${CERT_DIR:?}/${name}"
    done
    rm -f "${CERT_MARKER}"
    note "removed the generated certificates"
  else
    note "the certificate files were not created by this script and were left alone"
  fi
  note "images were left in place (securec/backend:0.1.0, securec/admin-web:0.1.0 and the base images)"
}

# ----- summary ---------------------------------------------------------------------------------------------------------

# result_of <step>: one of the status words used in docs/DEPLOYMENT_VALIDATION.md
result_of() {
  local step="$1"
  if [ -z "${RAN[${step}]:-}" ]; then
    echo "Not run"
  elif [ "${FAILS[${step}]:-0}" -gt 0 ]; then
    echo "Failed (${FAILS[${step}]} of $(( ${PASSES[${step}]:-0} + ${FAILS[${step}]} + ${UNABLES[${step}]:-0} )) checks)"
  elif [ "${UNABLES[${step}]:-0}" -gt 0 ]; then
    echo "Blocked by external requirements (${UNABLES[${step}]} check(s) UNABLE_TO_VERIFY, ${PASSES[${step}]:-0} passed)"
  elif [ "${PASSES[${step}]:-0}" -gt 0 ]; then
    echo "Passed (${PASSES[${step}]} checks)"
  else
    echo "Not run (${NOTRUN[${step}]:-no check was made})"
  fi
}

summary() {
  local failed=0 step
  say ""
  say "=== results"
  say "  1  Validate Compose configuration               $(result_of config)"
  say "  2  Build the images                             $(result_of build)"
  say "  3  Start the required services                  $(result_of start)"
  say "  4  Apply database migrations                    $(result_of migrate)"
  say "  5  Verify all health checks                     $(result_of health)"
  say "  6  Verify reverse proxy routing                 $(result_of routing)"
  say "  7  Verify WebSocket forwarding                  $(result_of websocket)"
  say "  8  Verify TLS configuration                     $(result_of tls)"
  say "  9  Verify private network isolation             $(result_of isolation)"
  say " 10  Verify production configuration validation   $(result_of prodconfig)"
  say " 11  Verify execution-worker isolation            Not run (never part of this script: run the worker self-test on the worker VM)"
  say " 12  Verify persistent storage                    $(result_of persistence)"
  say " 13  Verify service restart behaviour             $(result_of restart)"
  say " 14  Verify database backup and restoration       $(result_of backup)"
  say " 15  Verify operation from a second computer      Not run (a person does it; the checklist is in the 'second' step above)"
  say "  -  extra: nginx -t on the three nginx files     $(result_of nginx)"
  say "  -  extra: scale the API to 2, 4 and back to 1   $(result_of scale)"
  say "  -  extra: synthetic examination, sign-in, job    $(result_of exam)"
  say ""
  for step in "${!FAILS[@]}"; do
    [ "${FAILS[${step}]}" -gt 0 ] && failed=1
  done
  if [ "${SIMULATION}" = "1" ]; then
    say "SIMULATION: none of the lines above describes a deployment."
  fi
  say "evidence file: ${EVIDENCE}"
  return "${failed}"
}

cleanup() {
  rm -rf "${WORK_DIR}"
}
trap cleanup EXIT

preflight
for step in ${STEPS}; do
  "step_${step}"
done
summary
exit $?
